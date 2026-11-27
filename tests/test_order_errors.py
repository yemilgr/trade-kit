"""IB's messages about orders reach the activity log with their code."""

import pytest
from ib_async import MarketOrder, Stock

from conftest import messages
from src.models import LogLevel, TradingMode

AAPL = Stock("AAPL", "SMART", "USD", conId=265598)
PRESET = "Order TIF was set to DAY based on order preset."


@pytest.fixture
async def connected(client, ib, ports):
    client.connected = False
    paper = await ports.listen()
    client.ports = {paper: TradingMode.PAPER}
    assert await client.connect()
    return client


async def test_an_ib_error_on_an_order_is_logged_with_its_code(connected, ib, logs):
    order = ib.resting_order(AAPL, MarketOrder("SELL", 5)).order

    ib.errorEvent.emit(order.orderId, 10349, PRESET, AAPL)

    [warning] = messages(logs, LogLevel.WARNING)
    assert "10349" in warning and PRESET in warning
    assert "AAPL" in warning and str(order.orderId) in warning


async def test_an_ib_error_not_about_an_order_is_not_logged(connected, ib, logs):
    ib.errorEvent.emit(-1, 2104, "Market data farm connection is OK", None)

    assert messages(logs, LogLevel.WARNING) == []


async def test_an_order_error_is_logged_once_after_reconnecting(connected, ib, logs):
    await connected.connect()
    order = ib.resting_order(AAPL, MarketOrder("SELL", 5)).order

    ib.errorEvent.emit(order.orderId, 10349, PRESET, AAPL)

    assert len(messages(logs, LogLevel.WARNING)) == 1
