"""The Account IBClient reports on connecting, whether TWS or IB Gateway
sends the values (they label net liquidation and cash differently), and
what it reports when IB doesn't send one."""

import pytest
from ib_async import PnL

from conftest import messages
from src.models import Account, Direction, LogLevel, TradingMode


def drop(ib, name):
    """Leave out the value IB labels name, with or without Gateway's $LEDGER-."""
    ib.account_values = [
        value
        for value in ib.account_values
        if value.tag.removeprefix("$LEDGER-") != name
    ]


def send(ib, name, text):
    """Send text as the value IB labels name, with or without $LEDGER-."""
    ib.account_values = [
        value._replace(value=text)
        if value.tag.removeprefix("$LEDGER-") == name
        else value
        for value in ib.account_values
    ]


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


@pytest.mark.parametrize("sender", ["tws_account", "gateway_account"])
async def test_missing_cash_is_unknown_and_the_rest_still_arrives(
    client, ib, ports, logs, sender
):
    getattr(ib, sender)(net_liquidation="25000", cash="10000", buying_power="40000")
    drop(ib, "CashBalance")

    assert await reported_account(client, ports) == Account(
        account_id="DU1",
        cash_balance=None,
        net_liquidation=25_000,
        buying_power=40_000,
        currency="USD",
    )
    [warning] = messages(logs, LogLevel.WARNING)
    assert "CashBalance" in warning and "$LEDGER-" not in warning
    assert messages(logs, LogLevel.ERROR) == []


@pytest.mark.parametrize(
    "name, field, unknown",
    [
        ("BuyingPower", "buying_power", None),
        ("NetLiquidationByCurrency", "net_liquidation", None),
        ("AccountCode", "account_id", ""),
    ],
)
async def test_a_missing_value_is_unknown_not_zero(
    client, ib, ports, logs, name, field, unknown
):
    drop(ib, name)

    account = await reported_account(client, ports)

    assert getattr(account, field) == unknown
    [warning] = messages(logs, LogLevel.WARNING)
    assert name in warning


@pytest.mark.parametrize(
    "name, field, unknown",
    [
        ("AccountCode", "account_id", ""),
        ("NetLiquidationByCurrency", "net_liquidation", None),
        ("CashBalance", "cash_balance", None),
        ("BuyingPower", "buying_power", None),
    ],
)
async def test_an_empty_value_counts_as_not_sent(
    client, ib, ports, logs, name, field, unknown
):
    send(ib, name, "")

    account = await reported_account(client, ports)

    assert getattr(account, field) == unknown
    [warning] = messages(logs, LogLevel.WARNING)
    assert name in warning
    assert messages(logs, LogLevel.ERROR) == []


async def test_a_value_that_is_not_a_number_is_an_error(client, ib, ports, logs):
    send(ib, "CashBalance", "n/a")
    client.ports = {await ports.listen(): TradingMode.PAPER}

    assert await client.connect()

    [error] = messages(logs, LogLevel.ERROR)
    assert "Failed to update account" in error


async def test_missing_cash_leaves_no_budget_to_size_a_blank_quantity_open(
    client, ib, ports, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")
    drop(ib, "CashBalance")
    await reported_account(client, ports)
    ib.set_quote("AMD", bid=30.4, ask=30.5)

    await client.open_equity_position("AMD", Direction.LONG)

    assert client.budget() is None
    assert ib.placed == []
    [error] = messages(logs, LogLevel.ERROR)
    assert "account cash is unavailable" in error


@pytest.mark.parametrize("sender", ["tws_account", "gateway_account"])
async def test_missing_net_liquidation_refuses_opens_while_the_limit_is_set(
    client, ib, ports, logs, monkeypatch, sender
):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "5")
    getattr(ib, sender)()
    drop(ib, "NetLiquidationByCurrency")
    await reported_account(client, ports)
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=10)

    assert ib.placed == []
    assert any(
        "Daily loss limit can't be checked" in m
        for m in messages(logs, LogLevel.WARNING)
    )


async def test_a_value_still_missing_is_warned_once_per_connection(
    client, ib, ports, logs
):
    drop(ib, "CashBalance")
    client.ports = {await ports.listen(): TradingMode.PAPER}

    for _ in range(2):  # connect, then reconnect with r
        assert await client.connect()
        await client.update_account()  # a later refresh on the same connection
        await client.disconnect()

    warnings = messages(logs, LogLevel.WARNING)
    assert len(warnings) == 2 and all("CashBalance" in w for w in warnings)
