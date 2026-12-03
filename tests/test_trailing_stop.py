"""Trailing stop on a held position, through IBClient and the T key."""

from ib_async import Order, StopOrder

from textual.widgets import Input

from app import SetTrailScreen
from conftest import messages
from src.models import LogLevel
from test_set_bracket import AAPL, UNSET, held, hold, pair


async def test_places_a_percent_trail_alone(client, ib):
    hold(ib)

    assert await client.set_trailing_stop(held(), percent=5.0)

    [(_, order)] = ib.placed
    assert (order.action, order.orderType, order.totalQuantity) == ("SELL", "TRAIL", 10)
    assert (order.trailingPercent, order.auxPrice, order.tif) == (5.0, UNSET, "GTC")
    assert order.ocaGroup == ""


async def test_places_an_amount_trail(client, ib):
    hold(ib)

    assert await client.set_trailing_stop(held(), amount=2.5)

    [(_, order)] = ib.placed
    assert (order.orderType, order.auxPrice, order.trailingPercent) == (
        "TRAIL",
        2.5,
        UNSET,
    )


async def test_replaces_the_stop_and_keeps_the_target(client, ib):
    hold(ib)
    stop, target = pair(ib)

    assert await client.set_trailing_stop(held(), percent=5.0)

    assert set(ib.cancelled) == {stop.order, target.order}
    trail, tp = [o for _, o in ib.placed]
    assert (trail.orderType, tp.orderType, tp.lmtPrice) == ("TRAIL", "LMT", 130.0)
    assert trail.ocaGroup and trail.ocaGroup == tp.ocaGroup
    assert trail.ocaGroup != "g1"


async def test_short_buys_back(client, ib):
    hold(ib, -10, market=90.0)

    assert await client.set_trailing_stop(held(-10, market_price=90.0), percent=5.0)

    [(_, order)] = ib.placed
    assert (order.action, order.orderType) == ("BUY", "TRAIL")


async def test_places_nothing_if_the_cancel_is_not_confirmed(client, ib):
    hold(ib)
    ib.resting_order(AAPL, StopOrder("SELL", 10, 100.0))
    ib.confirms_cancels = False

    assert not await client.set_trailing_stop(held(), percent=5.0)

    assert ib.placed == []


async def test_same_trail_sends_nothing(client, ib):
    hold(ib)
    ib.resting_order(
        AAPL,
        Order(action="SELL", orderType="TRAIL", totalQuantity=10, trailingPercent=5.0),
    )

    assert await client.set_trailing_stop(held(), percent=5.0)

    assert ib.events == []


async def test_refuses_a_bad_distance(client, ib, logs):
    hold(ib)

    assert not await client.set_trailing_stop(held())
    assert not await client.set_trailing_stop(held(), percent=0)
    assert not await client.set_trailing_stop(held(), percent=100)
    assert not await client.set_trailing_stop(held(), amount=-1)

    assert ib.events == []
    assert len(messages(logs, LogLevel.ERROR)) == 4


async def test_refuses_a_changed_position(client, ib):
    hold(ib, 5)

    assert not await client.set_trailing_stop(held(10), percent=5.0)

    assert ib.events == []


async def test_refuses_with_orders_placed_outside_trade_kit(client, ib):
    hold(ib)
    ib.tws_order(AAPL, StopOrder("SELL", 10, 90.0), visible=True)

    assert not await client.set_trailing_stop(held(), percent=5.0)

    assert ib.events == []


async def test_refuses_with_other_order_types_resting(client, ib):
    hold(ib)
    ib.resting_order(AAPL, Order(action="SELL", orderType="STP LMT", totalQuantity=10))

    assert not await client.set_trailing_stop(held(), percent=5.0)

    assert ib.events == []


async def test_T_prefills_from_the_env_and_validates(app, monkeypatch):
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    calls = []

    async def record(position, amount=None, percent=None):
        calls.append((amount, percent))

    app.client.set_trailing_stop = record

    async with app.run_test() as pilot:
        app.on_positions_update([held()])
        await pilot.press("T")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, SetTrailScreen)
        distance = screen.query_one("#trail_distance", Input)
        assert distance.value == "10"

        distance.value = "100"  # 100% is not a valid trail
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is screen

        distance.value = "5"
        await pilot.press("enter")
        await pilot.pause()
        assert calls == [(None, 5.0)]


async def test_T_sends_an_amount_when_dollars_are_picked(app):
    calls = []

    async def record(position, amount=None, percent=None):
        calls.append((amount, percent))

    app.client.set_trailing_stop = record

    async with app.run_test() as pilot:
        app.on_positions_update([held()])
        await pilot.press("T")
        await pilot.pause()
        screen = app.screen
        screen.query_one("#trail_amount").value = True
        screen.query_one("#trail_distance", Input).value = "2.5"
        await pilot.press("enter")
        await pilot.pause()
        assert calls == [(2.5, None)]
