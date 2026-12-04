"""Stock Opens allowed to fill outside regular trading hours (Extended Hours)."""

from textual.widgets import Checkbox, Input

from app import ConfirmStockOrderScreen
from conftest import messages
from src.models import Direction, LogLevel


async def test_extended_hours_open_and_target_fill_outside_rth_but_stop_does_not(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    monkeypatch.setenv("ORDER_TP_PERCENT", "20")
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=5, outside_rth=True
    )

    [(_, parent), (_, stop), (_, target)] = ib.placed
    assert (parent.orderType, parent.lmtPrice, parent.outsideRth) == (
        "LMT",
        100.0,
        True,
    )
    assert target.outsideRth is True
    assert (stop.orderType, stop.outsideRth) == ("STP", False)


async def test_extended_hours_turns_a_market_open_into_a_limit_at_the_quote(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_TYPE", "MKT")
    ib.set_quote("TSLA", bid=200.0, ask=200.2)

    await client.open_equity_position(
        "TSLA", Direction.SHORT, quantity=3, outside_rth=True
    )

    [(_, parent)] = ib.placed
    assert (parent.orderType, parent.lmtPrice, parent.outsideRth) == (
        "LMT",
        200.0,
        True,
    )
    assert "TSLA: Extended Hours takes no MKT orders; sending LMT @ $200.00" in (
        messages(logs, LogLevel.INFO)
    )


async def test_regular_hours_is_the_default(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    monkeypatch.setenv("ORDER_TP_PERCENT", "20")
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=5)

    assert [order.outsideRth for _, order in ib.placed] == [False, False, False]


async def test_dialog_sends_the_extended_hours_checkbox(app):
    sent = []

    async def record(
        symbol, direction, quantity=None, stop_price=None, outside_rth=False
    ):
        sent.append((symbol, outside_rth))

    app.client.open_equity_position = record

    async with app.run_test() as pilot:
        for symbol, extended in (("AAPL", False), ("MSFT", True)):
            await pilot.press("l")
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, ConfirmStockOrderScreen)
            screen.query_one("#stock_symbol", Input).value = symbol
            screen.query_one("#stock_quantity", Input).value = "1"
            screen.query_one("#stock_outside_rth", Checkbox).value = extended
            await pilot.press("enter")
            await pilot.pause()

    assert sent == [("AAPL", False), ("MSFT", True)]
