"""Stop Loss / Take Profit on a held position, through IBClient and the t key."""

from ib_async import LimitOrder, Order, Stock, StopOrder
from textual.widgets import Input

from app import SetBracketScreen
from conftest import messages
from src.models import LogLevel, Position

AAPL = Stock("AAPL", "SMART", "USD", conId=265598)
UNSET = Order().auxPrice


def held(quantity=10, avg_cost=100.0, market_price=110.0, multiplier=1.0):
    return Position(
        symbol="AAPL",
        localSymbol="AAPL",
        quantity=quantity,
        avg_cost=avg_cost,
        con_id=265598,
        market_price=market_price,
        multiplier=multiplier,
    )


def hold(ib, quantity=10, market=110.0):
    ib.hold("AAPL", quantity, con_id=265598)
    ib.set_quote("AAPL", bid=market, ask=market)


def pair(ib, stop=90.0, target=130.0, quantity=10, group="g1"):
    return [
        ib.resting_order(AAPL, StopOrder("SELL", quantity, stop, ocaGroup=group)),
        ib.resting_order(AAPL, LimitOrder("SELL", quantity, target, ocaGroup=group)),
    ]


def sent(orders):
    return [
        (o.action, o.orderType, o.totalQuantity, o.auxPrice, o.lmtPrice)
        for o in orders
    ]


async def test_places_an_oca_pair_when_nothing_rests(client, ib):
    hold(ib)

    assert await client.set_bracket(held(), 95.0, 120.0)

    stop, target = [order for _, order in ib.placed]
    assert sent([stop, target]) == [
        ("SELL", "STP", 10, 95.0, UNSET),
        ("SELL", "LMT", 10, UNSET, 120.0),
    ]
    assert stop.ocaGroup and stop.ocaGroup == target.ocaGroup
    assert [(o.ocaType, o.tif, o.transmit) for o in (stop, target)] == [
        (2, "GTC", True)
    ] * 2


async def test_short_buys_back(client, ib):
    hold(ib, -10, market=90.0)

    assert await client.set_bracket(held(-10, market_price=90.0), 105.0, 80.0)

    assert [(o.action, o.orderType) for _, o in ib.placed] == [
        ("BUY", "STP"),
        ("BUY", "LMT"),
    ]


async def test_places_the_stop_alone(client, ib):
    hold(ib)

    assert await client.set_bracket(held(), 95.0, None)

    [(_, order)] = ib.placed
    assert (order.orderType, order.ocaGroup) == ("STP", "")


async def test_moves_resting_legs_in_place(client, ib):
    hold(ib)
    stop, target = pair(ib)

    assert await client.set_bracket(held(), 95.0, 140.0)

    assert [kind for kind, _, _ in ib.events] == ["modify", "modify"]
    assert (stop.order.auxPrice, target.order.lmtPrice) == (95.0, 140.0)


async def test_unchanged_prices_send_nothing(client, ib):
    hold(ib)
    pair(ib)

    assert await client.set_bracket(held(), 90.0, 130.0)

    assert ib.events == []


async def test_adds_a_pair_for_the_uncovered_part(client, ib):
    hold(ib)
    pair(ib, quantity=4)

    assert await client.set_bracket(held(), 95.0, 130.0)

    assert [kind for kind, _, _ in ib.events] == ["modify", "place", "place"]
    assert [o.totalQuantity for _, o in ib.placed] == [6, 6]


async def test_replaces_a_lone_stop_when_a_target_is_added(client, ib):
    hold(ib)
    lone = ib.resting_order(AAPL, StopOrder("SELL", 10, 100.0))

    assert await client.set_bracket(held(), 100.0, 120.0)

    assert [kind for kind, _, _ in ib.events] == ["cancel", "place", "place"]
    assert ib.cancelled == [lone.order]
    assert sent([o for _, o in ib.placed]) == [
        ("SELL", "STP", 10, 100.0, UNSET),
        ("SELL", "LMT", 10, UNSET, 120.0),
    ]


async def test_a_blank_stop_is_carried_over_to_the_new_pair(client, ib):
    hold(ib)
    ib.resting_order(AAPL, StopOrder("SELL", 10, 100.0))

    assert await client.set_bracket(held(), None, 120.0)

    assert [(o.orderType, o.auxPrice, o.lmtPrice) for _, o in ib.placed] == [
        ("STP", 100.0, UNSET),
        ("LMT", UNSET, 120.0),
    ]


async def test_places_nothing_if_the_cancel_is_not_confirmed(client, ib, logs):
    hold(ib)
    ib.resting_order(AAPL, StopOrder("SELL", 10, 100.0))
    ib.confirms_cancels = False

    assert not await client.set_bracket(held(), 100.0, 120.0)

    assert ib.placed == []
    assert any("did not confirm" in m for m in messages(logs, LogLevel.ERROR))


async def test_refuses_prices_on_the_wrong_side_of_the_market(client, ib, logs):
    hold(ib)

    assert not await client.set_bracket(held(), 115.0, None)
    assert not await client.set_bracket(held(), None, 105.0)

    assert ib.events == []
    assert len(messages(logs, LogLevel.WARNING)) == 2


async def test_refuses_with_orders_placed_outside_trade_kit(client, ib):
    hold(ib)
    ib.tws_order(AAPL, StopOrder("SELL", 10, 90.0), visible=True)

    assert not await client.set_bracket(held(), 95.0, 120.0)

    assert ib.events == []


async def test_refuses_a_changed_position(client, ib):
    hold(ib, 5)

    assert not await client.set_bracket(held(10), 95.0, 120.0)

    assert ib.events == []


async def test_refuses_with_a_trailing_stop_resting(client, ib):
    hold(ib)
    ib.resting_order(AAPL, Order(action="SELL", orderType="TRAIL", totalQuantity=10))

    assert not await client.set_bracket(held(), 95.0, 120.0)

    assert ib.events == []


def test_default_prices_come_from_the_entry():
    assert held().bracket_prices(10, 50) == (90.0, 150.0)
    assert held(-10).bracket_prices(10, 50) == (110.0, 50.0)
    option = held(2, avg_cost=250.0, multiplier=100.0)
    assert option.bracket_prices(20, None) == (2.0, None)


def test_resting_prices_are_the_tightest_and_nearest(client, ib):
    pair(ib, stop=90.0, target=130.0, quantity=5, group="g1")
    pair(ib, stop=95.0, target=140.0, quantity=5, group="g2")

    assert client.resting_bracket_prices(held()) == (95.0, 130.0, True)


async def test_t_prefills_from_the_env_and_validates(app, monkeypatch):
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    sent_prices = []

    async def record(position, stop, target):
        sent_prices.append((stop, target))

    app.client.set_bracket = record

    async with app.run_test() as pilot:
        app.on_positions_update([held()])
        await pilot.press("t")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, SetBracketScreen)
        stop = screen.query_one("#bracket_stop", Input)
        assert stop.value == "90.00"
        assert screen.query_one("#bracket_target", Input).value == ""

        stop.value = ""
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is screen

        stop.value = "95"
        await pilot.press("enter")
        await pilot.pause()
        assert sent_prices == [(95.0, None)]
