"""The option right of each position, taken from IB's contract."""

import pytest
from ib_async import Option, PortfolioItem


@pytest.mark.parametrize("right", ["C", "P"])
async def test_an_option_position_carries_its_right(client, ib, right):
    contract = Option("AAPL", "20270115", 200.0, right, "SMART", conId=7)
    ib.portfolio_items.append(
        PortfolioItem(contract, 1, 2.5, 250.0, 250.0, 0.0, 0.0, "DU1")
    )
    updates = []
    client.on_positions_update = updates.append

    await client.update_positions()

    [[position]] = updates
    assert position.right == right
