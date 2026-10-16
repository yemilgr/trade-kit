"""Closed quantity: what IBClient reports as closed today on each position,
derived from the session's fills (IB's portfolio doesn't report it)."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from ib_async import PnLSingle

from src.models import Position, TradingMode

AAPL = 265598


@pytest.fixture
async def online(client, ports):
    """The client connected, so IB's events reach it."""
    client.ports = {await ports.listen(): TradingMode.PAPER}
    assert await client.connect()
    return client


async def reported(client) -> dict[int, Position]:
    """The positions update_positions() passes to on_positions_update."""
    updates = []
    client.on_positions_update = updates.append
    await client.update_positions()
    [positions] = updates
    return {position.con_id: position for position in positions}


async def test_close_half_today_counts_the_half_sold_as_closed(client, ib):
    ib.fill(AAPL, "BOT", 10)
    ib.fill(AAPL, "SLD", 5)
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=150.0)

    position = (await reported(client))[AAPL]

    assert position.closed_quantity == 5
    assert position.realized_pnl_percentage() == 30.0


async def test_a_short_counts_buys_as_closed_and_not_sells(client, ib):
    ib.fill(AAPL, "SLD", 10)  # the Open Short
    ib.fill(AAPL, "BOT", 4)
    ib.hold("AAPL", -6, con_id=AAPL, avg_cost=100.0, realized_pnl=80.0)

    position = (await reported(client))[AAPL]

    assert position.closed_quantity == 4
    assert position.realized_pnl_percentage() == 20.0


async def test_fills_from_yesterday_dont_count(client, ib):
    # A session left running across midnight still holds yesterday's fills
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    ib.fill(AAPL, "SLD", 5, time=yesterday)
    ib.fill(AAPL, "SLD", 2)
    ib.hold("AAPL", 3, con_id=AAPL, avg_cost=100.0, realized_pnl=40.0)

    position = (await reported(client))[AAPL]

    assert position.closed_quantity == 2


async def test_a_long_counts_sells_as_closed_and_not_buys_that_add(client, ib):
    ib.fill(AAPL, "BOT", 10)  # the Open Long
    ib.fill(AAPL, "SLD", 6)
    ib.fill(AAPL, "BOT", 2)  # added back after reducing
    ib.hold("AAPL", 6, con_id=AAPL, avg_cost=100.0, realized_pnl=60.0)

    position = (await reported(client))[AAPL]

    assert position.closed_quantity == 6


async def test_fills_on_another_position_dont_count(client, ib):
    msft = 272093
    ib.fill(msft, "SLD", 3)
    ib.fill(AAPL, "SLD", 1)
    ib.hold("AAPL", 4, con_id=AAPL, avg_cost=100.0, realized_pnl=10.0)
    ib.hold("MSFT", 3, con_id=msft, avg_cost=400.0, realized_pnl=-30.0)

    positions = await reported(client)

    assert {con_id: p.closed_quantity for con_id, p in positions.items()} == {
        AAPL: 1,
        msft: 3,
    }


async def test_no_fills_today_leaves_nothing_closed(client, ib):
    ib.hold("AAPL", 10, con_id=AAPL, avg_cost=100.0)

    position = (await reported(client))[AAPL]

    assert position.closed_quantity == 0
    assert position.realized_pnl_percentage() is None


async def test_a_close_placed_by_hand_in_tws_counts(client, ib):
    ib.fill(AAPL, "SLD", 5, client_id=0)
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=50.0)

    position = (await reported(client))[AAPL]

    assert position.closed_quantity == 5


async def test_a_fill_reported_by_ib_counts_in_the_next_update(online, ib):
    ib.fill(AAPL, "BOT", 10)
    ib.hold("AAPL", 10, con_id=AAPL, avg_cost=100.0)
    await online.update_positions()
    updates = []
    online.on_positions_update = updates.append

    # A Close Half fills; IB follows every fill with a portfolio update
    ib.fill(AAPL, "SLD", 5)
    ib.portfolio_items.clear()
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=150.0)
    ib.updatePortfolioEvent.emit(ib.portfolio_items[0])
    await asyncio.sleep(0)

    [[position]] = updates
    assert position.closed_quantity == 5


async def test_live_pnl_between_portfolio_updates_keeps_the_closed_quantity(
    online, ib
):
    ib.fill(AAPL, "SLD", 5)
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=100.0)
    await online.update_positions()
    updates = []
    online.on_positions_update = updates.append

    ib.pnlSingleEvent.emit(
        PnLSingle(conId=AAPL, realizedPnL=150.0, unrealizedPnL=-20.0, value=480.0)
    )

    [[position]] = updates
    assert (position.closed_quantity, position.realized_pnl) == (5, 150.0)
    assert position.realized_pnl_percentage() == 30.0
