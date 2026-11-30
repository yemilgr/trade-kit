"""STOP LOSS / TAKE PROFIT of each position, read from the working orders."""

import pytest
from ib_async import LimitOrder, Order, Stock, StopOrder

from app import TradingApp

AAPL = Stock("AAPL", "SMART", "USD", conId=265598)


@pytest.fixture
def seen(client):
    """The positions of each on_positions_update call."""
    seen = []
    client.on_positions_update = seen.append
    return seen


async def exits(client, seen):
    await client.update_positions()
    [position] = seen[-1]
    return position.stop_prices, position.target_prices, position.trailing_stops


@pytest.mark.parametrize(
    "quantity, action, stops, targets",
    [
        (10, "SELL", (95.0, 90.0), (120.0, 130.0)),
        (-10, "BUY", (90.0, 95.0), (130.0, 120.0)),
    ],
)
async def test_tightest_stop_and_nearest_target_come_first(
    client, ib, seen, quantity, action, stops, targets
):
    ib.hold("AAPL", quantity, con_id=265598)
    for stop, target in ((90.0, 120.0), (95.0, 130.0)):
        ib.resting_order(AAPL, StopOrder(action, 5, stop))
        ib.resting_order(AAPL, LimitOrder(action, 5, target))

    assert await exits(client, seen) == (stops, targets, 0)


async def test_legs_of_an_unfilled_open_are_left_out(client, ib, seen):
    ib.hold("AAPL", 10, con_id=265598)
    parent = ib.resting_order(AAPL, LimitOrder("BUY", 5, 100.0))
    ib.resting_order(
        AAPL, StopOrder("SELL", 5, 90.0, parentId=parent.order.orderId)
    )

    assert await exits(client, seen) == ((), (), 0)


async def test_counts_tws_orders_even_unbound_ones(client, ib, seen):
    ib.hold("AAPL", 10, con_id=265598)
    ib.tws_order(AAPL, StopOrder("SELL", 10, 90.0), visible=True)
    ib.tws_order(AAPL, LimitOrder("SELL", 10, 120.0), visible=True)

    assert await exits(client, seen) == ((90.0,), (120.0,), 0)


async def test_counts_a_trailing_stop_without_a_price(client, ib, seen):
    ib.hold("AAPL", 10, con_id=265598)
    ib.resting_order(AAPL, Order(action="SELL", orderType="TRAIL", totalQuantity=10))

    assert await exits(client, seen) == ((), (), 1)


async def test_order_events_refresh_the_positions(client, ib, seen):
    ib.hold("AAPL", 10, con_id=265598)
    await client.update_positions()
    stop = ib.resting_order(AAPL, StopOrder("SELL", 10, 90.0))

    client._on_order_status(stop)
    assert seen[-1][0].stop_prices == (90.0,)

    stop.order.auxPrice = 95.0
    client._on_order_status(stop)
    assert seen[-1][0].stop_prices == (95.0,)

    stop.orderStatus.status = "Cancelled"
    client._on_order_status(stop)
    assert seen[-1][0].stop_prices == ()

    updates = len(seen)
    client._on_order_status(stop)
    assert len(seen) == updates  # nothing changed


def test_cells():
    cell = TradingApp.exit_cell
    assert str(cell(())) == "--"
    assert str(cell((1095.0,))) == "1,095.00"
    assert str(cell((95.0, 90.0))) == "95.00 +1"
    assert str(cell((95.0,), 1)) == "95.00 +1"
    assert str(cell((), 1)) == "TRAIL"
