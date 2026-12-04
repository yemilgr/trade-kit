"""Risk-based sizing for stock Opens: the stop price and the sizing it drives."""

from textual.widgets import Input

from app import ConfirmStockOrderScreen
from conftest import messages
from src.models import Direction, LogLevel


async def test_stop_price_becomes_the_stop_loss_leg(client, ib):
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=10, stop_price=198.0
    )

    [(_, parent), (_, stop)] = ib.placed
    assert (stop.action, stop.orderType, stop.auxPrice) == ("SELL", "STP", 198.0)
    assert stop.totalQuantity == 10
    assert stop.parentId == parent.orderId


async def test_stop_price_overrides_the_percent_stop_on_a_budget_sized_open(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # $1,000 of $10,000 cash
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    ib.set_quote("AMD", bid=49.9, ask=50.0)

    await client.open_equity_position("AMD", Direction.LONG, stop_price=48.5)

    [(_, parent), (_, stop)] = ib.placed
    assert parent.totalQuantity == 20  # Budget sizing as without a stop price
    assert stop.auxPrice == 48.5


async def test_short_stop_price_buys_back_above_entry(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    ib.set_quote("TSLA", bid=300.0, ask=300.2)

    await client.open_equity_position(
        "TSLA", Direction.SHORT, quantity=3, stop_price=306.25
    )

    [(_, _), (_, stop)] = ib.placed
    assert (stop.action, stop.auxPrice) == ("BUY", 306.25)


async def test_long_stop_at_or_above_entry_is_refused(client, ib, logs):
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=10, stop_price=200.0
    )

    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "stop $200.00" in warning.lower()
    assert "entry $200.00" in warning.lower()


async def test_short_stop_at_or_below_entry_is_refused(client, ib, logs):
    ib.set_quote("TSLA", bid=300.0, ask=300.2)

    await client.open_equity_position(
        "TSLA", Direction.SHORT, quantity=3, stop_price=299.0
    )

    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "stop $299.00" in warning.lower()


async def test_stop_price_of_zero_or_less_is_refused_like_a_bad_quantity(
    client, ib, logs
):
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.SHORT, quantity=10, stop_price=0
    )

    assert ib.placed == []
    assert messages(logs, LogLevel.ERROR) == ["Stop price must be positive (got 0)"]


async def open_long_from_the_dialog(app, pilot, symbol, quantity, stop):
    await pilot.press("l")
    await pilot.pause()
    screen = app.screen
    assert isinstance(screen, ConfirmStockOrderScreen)
    screen.query_one("#stock_symbol", Input).value = symbol
    screen.query_one("#stock_quantity", Input).value = quantity
    screen.query_one("#stock_stop", Input).value = stop
    await pilot.press("enter")
    await pilot.pause()


async def test_dialog_sends_the_typed_stop_price_and_none_when_blank(app):
    sent = []

    async def record(symbol, direction, quantity=None, stop_price=None):
        sent.append((symbol, direction, quantity, stop_price))

    app.client.open_equity_position = record

    async with app.run_test() as pilot:
        await open_long_from_the_dialog(app, pilot, "AAPL", "10", "198.5")
        await open_long_from_the_dialog(app, pilot, "MSFT", "", "")
        await open_long_from_the_dialog(app, pilot, "AMD", "", "abc")
        await open_long_from_the_dialog(app, pilot, "NVDA", "", "nan")

    assert sent == [
        ("AAPL", Direction.LONG, 10, 198.5),
        ("MSFT", Direction.LONG, None, None),
        # Unparsable, like a bad quantity: 0, which the Open refuses.
        ("AMD", Direction.LONG, None, 0.0),
        ("NVDA", Direction.LONG, None, 0.0),
    ]
