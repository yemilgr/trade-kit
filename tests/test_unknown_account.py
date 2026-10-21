"""Opens while a risk rule can't be checked: with DAILY_LOSS_PERCENT set and
no net liquidation to compute the limit from, or ORDER_BUDGET_PERCENT set and
no cash to compute the Budget from, the Open is refused. Closes never are."""

import pytest

from conftest import make_opt, messages
from src.models import Account, Direction, LogLevel, Position

NO_NET_LIQUIDATION = Account(account_id="DU1", cash_balance=10_000)
NO_CASH = Account(account_id="DU1", net_liquidation=100_000)

# Accounts the Daily Loss Limit can't be computed from
UNCHECKABLE = pytest.mark.parametrize(
    "account",
    [
        NO_NET_LIQUIDATION,
        Account(account_id="DU1", cash_balance=10_000, net_liquidation=0),
        Account(account_id="DU1", cash_balance=10_000, net_liquidation=-500),
        None,  # before the first account update
    ],
    ids=["unknown", "zero", "negative", "no_account"],
)


def assert_refused_as_unchecked(ib, logs):
    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "Daily loss limit can't be checked" in warning
    assert "net liquidation is unavailable" in warning


@UNCHECKABLE
@pytest.mark.parametrize("direction", [Direction.LONG, Direction.SHORT])
@pytest.mark.parametrize("quantity", [10, None], ids=["quantity", "blank"])
async def test_stock_open_is_refused_while_the_daily_loss_limit_cant_be_checked(
    client, ib, logs, monkeypatch, account, direction, quantity
):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "2")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")
    client.account = account
    ib.set_quote("TSLA", bid=200.0, ask=200.2)

    trades = await client.open_equity_position("TSLA", direction, quantity)

    assert trades == {}
    assert_refused_as_unchecked(ib, logs)
    assert messages(logs, LogLevel.ERROR) == []


@UNCHECKABLE
async def test_option_open_is_refused_while_the_daily_loss_limit_cant_be_checked(
    client, ib, logs, monkeypatch, account
):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "2")
    client.account = account

    trades = await client.open_option_position([make_opt()], action="BUY")

    assert trades == {}
    assert_refused_as_unchecked(ib, logs)
    # Only the real reason: no per-strike skips, no "No suitable option"
    assert messages(logs, LogLevel.DEBUG) == []


async def test_option_open_is_refused_while_cash_leaves_no_budget(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")
    client.account = NO_CASH

    trades = await client.open_option_position([make_opt()], action="BUY")

    assert trades == {}
    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "account cash is unavailable" in warning
    assert messages(logs, LogLevel.DEBUG) == []


async def test_option_open_is_sized_from_the_budget_it_computes(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # 10% of $10,000 cash = $1,000

    await client.open_option_position([make_opt()], action="BUY")

    [(_, order)] = ib.placed
    assert order.totalQuantity == 9  # $1,000 / ($1.02 mid x 100) = 9.8


async def test_option_open_buys_one_contract_without_a_budget_percent(client, ib):
    client.account = NO_CASH

    await client.open_option_position([make_opt()], action="BUY")

    [(_, order)] = ib.placed
    assert order.totalQuantity == 1


async def test_stock_open_with_a_quantity_needs_no_budget(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")
    client.account = NO_CASH
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=10)

    [(_, order)] = ib.placed
    assert order.totalQuantity == 10


async def test_opens_go_out_without_net_liquidation_when_the_limit_is_off(
    client, ib, logs
):
    client.account = NO_NET_LIQUIDATION
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position("AAPL", Direction.SHORT, quantity=10)
    await client.open_option_position([make_opt()], action="BUY")

    assert [contract.secType for contract, _ in ib.placed] == ["STK", "OPT"]
    assert messages(logs, LogLevel.WARNING) == []


async def test_a_reached_limit_is_still_reported_as_reached(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "2")  # 2% of $100,000 net liq
    client.daily_pnl = -2_000
    ib.set_quote("TSLA", bid=200.0, ask=200.2)

    await client.open_equity_position("TSLA", Direction.LONG, quantity=1)
    await client.open_option_position([make_opt()], action="BUY")

    assert ib.placed == []
    assert messages(logs, LogLevel.WARNING) == [
        "Daily loss limit reached (day P&L -2000.00); blocking new LONG open on TSLA",
        "Daily loss limit reached (day P&L -2000.00); blocking new BUY orders",
    ]


@pytest.mark.parametrize("half", [False, True], ids=["close", "close_half"])
async def test_closes_go_out_while_the_account_is_unknown(
    client, ib, monkeypatch, half
):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "2")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")
    client.account = Account(account_id="DU1")
    ib.hold("AAPL", 10, con_id=265598)
    position = Position(
        symbol="AAPL", localSymbol="AAPL", quantity=10, avg_cost=100.0, con_id=265598
    )

    if half:
        await client.close_half_position(position)
    else:
        await client.close_position(position)

    [(_, close)] = ib.placed
    assert (close.action, close.totalQuantity) == ("SELL", 5 if half else 10)
