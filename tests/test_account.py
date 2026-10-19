"""The Account IBClient reports on connecting, whether TWS or IB Gateway
sends the values (they label net liquidation and cash differently)."""

import pytest
from ib_async import PnL

from conftest import messages
from src.models import Account, LogLevel, TradingMode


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


@pytest.mark.parametrize("order", [list, reversed], ids=["base_first", "usd_first"])
async def test_gateway_values_are_read_in_the_base_currency(client, ib, ports, order):
    ib.gateway_account(
        net_liquidation="25000",
        cash="10000",
        usd_net_liquidation="27000",
        usd_cash="11000",
    )
    ib.account_values = list(order(ib.account_values))

    account = await reported_account(client, ports)

    assert (account.net_liquidation, account.cash_balance) == (25_000, 10_000)


async def test_daily_loss_limit_is_enforced_on_gateway(client, ib, ports, monkeypatch):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "5")
    ib.gateway_account(net_liquidation="10000")
    await reported_account(client, ports)

    ib.pnlEvent.emit(PnL(account="DU1", dailyPnL=-600))

    assert client.daily_loss_limit_reached()


async def test_gateway_values_log_no_error(client, ib, ports, logs):
    ib.gateway_account()

    await reported_account(client, ports)

    assert messages(logs, LogLevel.ERROR) == []
