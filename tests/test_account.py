"""The Account IBClient reports on connecting, whether TWS or IB Gateway
sends the values (they label net liquidation and cash differently)."""

import pytest

from src.models import Account, TradingMode


async def reported_account(client, ports) -> Account:
    """The Account connect() passes to on_account_update."""
    updates = []
    client.on_account_update = updates.append
    client.ports = {await ports.listen(): TradingMode.PAPER}
    assert await client.connect()
    [account] = updates
    return account


@pytest.mark.parametrize("sender", ["tws_account", "gateway_account"])
async def test_tws_and_gateway_values_fill_the_same_account(client, ib, ports, sender):
    getattr(ib, sender)(net_liquidation="25000", cash="10000", buying_power="40000")

    assert await reported_account(client, ports) == Account(
        account_id="DU1",
        cash_balance=10_000,
        net_liquidation=25_000,
        buying_power=40_000,
        currency="USD",
    )
