"""Break-even stop through IBClient and the b key."""

from ib_async import Stock, StopOrder

from conftest import messages
from src.models import LogLevel, Position

AAPL = Stock("AAPL", "SMART", "USD", conId=265598)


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


def stop_leg(ib, action, price, quantity=10):
    return ib.resting_order(AAPL, StopOrder(action, quantity, price))


async def test_moves_an_existing_stop_up_to_entry(client, ib):
    ib.hold("AAPL", 10, con_id=265598)
    stop = stop_leg(ib, "SELL", 90.0)

    assert await client.set_break_even_stop(held())

    [(kind, _, order)] = ib.events
    assert (kind, order.auxPrice, order.transmit) == ("modify", 100.0, True)
    assert stop.order.auxPrice == 100.0


async def test_places_a_stop_when_none_rests(client, ib):
    ib.hold("AAPL", 10, con_id=265598)

    assert await client.set_break_even_stop(held())

    [(_, order)] = ib.placed
    assert (order.action, order.orderType, order.totalQuantity, order.auxPrice) == (
        "SELL",
        "STP",
        10,
        100.0,
    )


async def test_short_mirrors_long(client, ib):
    ib.hold("AAPL", -10, con_id=265598)
    stop_leg(ib, "BUY", 110.0)

    assert await client.set_break_even_stop(held(-10, market_price=90.0))

    [(kind, _, order)] = ib.events
    assert (kind, order.action, order.auxPrice) == ("modify", "BUY", 100.0)


async def test_never_lowers_a_stop_already_past_entry(client, ib):
    ib.hold("AAPL", 10, con_id=265598)
    stop_leg(ib, "SELL", 105.0)

    assert await client.set_break_even_stop(held())

    assert ib.events == []


async def test_refuses_when_not_in_profit(client, ib, logs):
    ib.hold("AAPL", 10, con_id=265598)

    assert not await client.set_break_even_stop(held(market_price=95.0))

    assert ib.events == []
    assert any("not in profit" in m for m in messages(logs, LogLevel.WARNING))


async def test_option_entry_is_avg_cost_over_the_multiplier(client, ib):
    ib.hold("AAPL", 2, con_id=265598)

    await client.set_break_even_stop(
        held(2, avg_cost=250.0, market_price=3.0, multiplier=100.0)
    )

    [(_, order)] = ib.placed
    assert order.auxPrice == 2.5


async def test_refuses_with_stops_placed_outside_trade_kit(client, ib):
    ib.hold("AAPL", 10, con_id=265598)
    ib.tws_order(AAPL, StopOrder("SELL", 10, 90.0), visible=True)

    assert not await client.set_break_even_stop(held())

    assert ib.events == []


async def test_b_asks_to_confirm_a_stop_at_entry(app):
    from textual.widgets import Label

    from app import ConfirmClosePositionScreen

    async with app.run_test() as pilot:
        app.on_positions_update([held()])
        await pilot.press("b")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmClosePositionScreen)
        lines = [str(label.content) for label in app.screen.query(Label)]
        assert "ACTION:   SELL 10 STP @ 100.00" in lines
