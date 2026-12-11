"""IBClient.cancel_order: cancels trade-kit's own orders only."""

from ib_async import LimitOrder, Stock

from conftest import messages
from src.models import LogLevel

AAPL = Stock("AAPL", "SMART", "USD", conId=265598, localSymbol="AAPL")


async def test_cancels_an_own_order(client, ib, logs):
    trade = ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0))
    assert await client.cancel_order(client._to_order(trade))
    assert ib.cancelled == [trade.order]


async def test_refuses_an_order_placed_outside_trade_kit(client, ib, logs):
    trade = ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0), client_id=7)
    assert not await client.cancel_order(client._to_order(trade))
    assert ib.cancelled == []
    assert any("outside trade-kit" in m for m in messages(logs, LogLevel.WARNING))


async def test_errors_when_ib_does_not_confirm(client, ib, logs):
    ib.confirms_cancels = False
    trade = ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0))
    assert not await client.cancel_order(client._to_order(trade))
    assert any("did not confirm" in m for m in messages(logs, LogLevel.ERROR))


async def test_cancels_the_selected_order_when_another_client_shares_its_id(
    client, ib, logs
):
    other = ib.resting_order(AAPL, LimitOrder("BUY", 1, 90.0, orderId=5), client_id=7)
    ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0, orderId=5))
    assert not await client.cancel_order(client._to_order(other))
    assert ib.cancelled == []
