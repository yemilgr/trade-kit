"""Closing fills: what IBClient reports as closed today on each position,
derived from the session's fills (IB's portfolio doesn't report them), and
the REAL(%) percentage they price."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from ib_async import PnLSingle
from ib_async.util import UNSET_DOUBLE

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


async def test_close_half_measures_realized_pnl_against_what_the_closed_half_cost(
    client, ib
):
    # Open Long 10 @ 100, Close Half @ 130: the 5 closed cost 500
    ib.fill(AAPL, "BOT", 10, 100.0)
    ib.fill(AAPL, "SLD", 5, 130.0)
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=150.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() == 30.0


async def test_the_commission_on_the_closing_fills_is_taken_out_of_the_closed_cost(
    client, ib
):
    # Open Long 10 @ 99.90 + $1 commission (avg_cost 100), Close Half
    # @ 130.20 - $1 commission: the 5 closed cost 500 and realized 150
    ib.fill(AAPL, "BOT", 10, 99.90, commission=1.0)
    ib.fill(AAPL, "SLD", 5, 130.20, commission=1.0)
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=150.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() == pytest.approx(30.0)


@pytest.mark.parametrize("unreported", [float("nan"), UNSET_DOUBLE])
async def test_a_commission_not_yet_reported_counts_as_zero(client, ib, unreported):
    ib.fill(AAPL, "SLD", 5, 130.0, commission=unreported)
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=150.0)

    position = (await reported(client))[AAPL]

    assert position.closed_commission == 0.0
    assert position.realized_pnl_percentage() == 30.0


async def test_an_options_closing_fills_are_scaled_by_the_contract_multiplier(
    client, ib
):
    # Open Long 4 contracts @ 2.50 (avg_cost 250 per contract), 2 closed
    # @ 3.00: they cost 500 and realized 100
    ib.fill(AAPL, "BOT", 4, 2.50, multiplier="100")
    ib.fill(AAPL, "SLD", 2, 3.00, multiplier="100")
    ib.hold("AAPL", 2, con_id=AAPL, avg_cost=250.0, realized_pnl=100.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() == 20.0


async def test_a_long_counts_its_closing_fills_and_not_opens_that_add_to_it(
    client, ib
):
    ib.fill(AAPL, "BOT", 10, 100.0)  # the Open Long
    ib.fill(AAPL, "SLD", 6, 110.0)  # 6 closed: they cost 600, realized 60
    ib.fill(AAPL, "BOT", 2, 105.0)  # an Open adding back after reducing
    ib.hold("AAPL", 6, con_id=AAPL, avg_cost=100.0, realized_pnl=60.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() == 10.0


async def test_a_short_counts_its_closing_fills_and_not_its_open(client, ib):
    ib.fill(AAPL, "SLD", 10, 100.0)  # the Open Short
    ib.fill(AAPL, "BOT", 4, 80.0)  # 4 closed: they cost 400, realized 80
    ib.hold("AAPL", -6, con_id=AAPL, avg_cost=100.0, realized_pnl=80.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() == 20.0


async def test_fills_from_yesterday_dont_count(client, ib):
    # A session left running across midnight still holds yesterday's fills
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    ib.fill(AAPL, "SLD", 5, 90.0, time=yesterday)
    ib.fill(AAPL, "SLD", 2, 120.0)  # today's 2 closed cost 200, realized 40
    ib.hold("AAPL", 3, con_id=AAPL, avg_cost=100.0, realized_pnl=40.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() == 20.0


async def test_fills_on_another_position_dont_count(client, ib):
    msft = 272093
    ib.fill(msft, "SLD", 3, 390.0)  # 3 closed: they cost 1200, realized -30
    ib.fill(AAPL, "SLD", 1, 110.0)  # 1 closed: it cost 100, realized 10
    ib.hold("AAPL", 4, con_id=AAPL, avg_cost=100.0, realized_pnl=10.0)
    ib.hold("MSFT", 3, con_id=msft, avg_cost=400.0, realized_pnl=-30.0)

    positions = await reported(client)

    assert {
        con_id: p.realized_pnl_percentage() for con_id, p in positions.items()
    } == {AAPL: pytest.approx(10.0), msft: pytest.approx(-2.5)}


async def test_no_closing_fills_leaves_the_closed_cost_unknown(client, ib):
    # IB reports Realized P&L, but the session holds no fill that closed it
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=50.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() is None


async def test_a_close_placed_by_hand_in_tws_counts(client, ib):
    ib.fill(AAPL, "SLD", 5, 110.0, client_id=0)
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=50.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() == 10.0


async def test_a_same_day_reentry_measures_realized_pnl_against_what_was_closed(
    client, ib
):
    # Open Long 10 @ 100, Close @ 110 (+100 realized), Open Long 10 @ 120:
    # IB resets avg_cost to 120 but keeps the day's Realized P&L, which the
    # 10 closed earned on the 1000 they cost
    ib.fill(AAPL, "BOT", 10, 100.0)
    ib.fill(AAPL, "SLD", 10, 110.0)
    ib.fill(AAPL, "BOT", 10, 120.0)
    ib.hold("AAPL", 10, con_id=AAPL, avg_cost=120.0, realized_pnl=100.0)

    position = (await reported(client))[AAPL]

    assert position.realized_pnl_percentage() == 10.0


async def test_a_fill_reported_by_ib_counts_in_the_next_update(online, ib):
    ib.fill(AAPL, "BOT", 10, 100.0)
    ib.hold("AAPL", 10, con_id=AAPL, avg_cost=100.0)
    await online.update_positions()
    updates = []
    online.on_positions_update = updates.append

    # A Close Half fills; IB follows every fill with a portfolio update
    ib.fill(AAPL, "SLD", 5, 130.0)
    ib.portfolio_items.clear()
    ib.hold("AAPL", 5, con_id=AAPL, avg_cost=100.0, realized_pnl=150.0)
    ib.updatePortfolioEvent.emit(ib.portfolio_items[0])
    await asyncio.sleep(0)

    [[position]] = updates
    assert position.realized_pnl_percentage() == 30.0


async def test_a_pnl_tick_before_the_portfolio_update_uses_the_new_closing_fills(
    online, ib
):
    ib.fill(AAPL, "BOT", 10, 100.0)
    ib.hold("AAPL", 10, con_id=AAPL, avg_cost=100.0)
    await online.update_positions()
    updates = []
    online.on_positions_update = updates.append

    # A Close Half fills, and IB streams its Realized P&L ahead of the
    # portfolio update
    ib.fill(AAPL, "SLD", 5, 130.0)
    ib.pnlSingleEvent.emit(
        PnLSingle(conId=AAPL, realizedPnL=150.0, unrealizedPnL=150.0, value=650.0)
    )

    [[position]] = updates
    assert position.realized_pnl_percentage() == 30.0
