"""IBClient.cancel_order: cancels trade-kit's own orders only."""

from ib_async import LimitOrder, Stock

from conftest import messages
from src.models import LogLevel

AAPL = Stock("AAPL", "SMART", "USD", conId=265598, localSymbol="AAPL")


async def test_cancels_an_own_order(client, ib, logs):
    order = ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0)).order
    assert await client.cancel_order(order.orderId)
    assert ib.cancelled == [order]


async def test_refuses_an_order_placed_outside_trade_kit(client, ib, logs):
    order = ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0), client_id=7).order
    assert not await client.cancel_order(order.orderId)
    assert ib.cancelled == []
    assert any("outside trade-kit" in m for m in messages(logs, LogLevel.WARNING))


async def test_errors_when_ib_does_not_confirm(client, ib, logs):
    ib.confirms_cancels = False
    order = ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0)).order
    assert not await client.cancel_order(order.orderId)
    assert any("did not confirm" in m for m in messages(logs, LogLevel.ERROR))
