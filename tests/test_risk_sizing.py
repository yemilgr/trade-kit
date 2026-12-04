"""Risk-based sizing for stock Opens: the stop price and the sizing it drives."""

import pytest
from textual.widgets import Input, Label

from app import ConfirmStockOrderScreen
from conftest import messages
from src.models import Account, Direction, LogLevel


async def test_stop_price_becomes_the_stop_loss_leg(client, ib):
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=10, stop_price=198.0
    )

    [(_, parent), (_, stop)] = ib.placed
    assert (stop.action, stop.orderType, stop.auxPrice) == ("SELL", "STP", 198.0)
    assert stop.totalQuantity == 10
    assert stop.parentId == parent.orderId


async def test_stop_price_overrides_the_percent_stop_on_a_budget_sized_open(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # $1,000 of $10,000 cash
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    ib.set_quote("AMD", bid=49.9, ask=50.0)

    await client.open_equity_position("AMD", Direction.LONG, stop_price=48.5)

    [(_, parent), (_, stop)] = ib.placed
    assert parent.totalQuantity == 20  # Budget sizing as without a stop price
    assert stop.auxPrice == 48.5


async def test_short_stop_price_buys_back_above_entry(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    ib.set_quote("TSLA", bid=300.0, ask=300.2)

    await client.open_equity_position(
        "TSLA", Direction.SHORT, quantity=3, stop_price=306.25
    )

    [(_, _), (_, stop)] = ib.placed
    assert (stop.action, stop.auxPrice) == ("BUY", 306.25)


async def test_long_stop_at_or_above_entry_is_refused(client, ib, logs):
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=10, stop_price=200.0
    )

    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "stop $200.00" in warning.lower()
    assert "entry $200.00" in warning.lower()


async def test_short_stop_at_or_below_entry_is_refused(client, ib, logs):
    ib.set_quote("TSLA", bid=300.0, ask=300.2)

    await client.open_equity_position(
        "TSLA", Direction.SHORT, quantity=3, stop_price=299.0
    )

    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "stop $299.00" in warning.lower()


async def test_stop_price_of_zero_or_less_is_refused_like_a_bad_quantity(
    client, ib, logs
):
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.SHORT, quantity=10, stop_price=0
    )

    assert ib.placed == []
    assert messages(logs, LogLevel.ERROR) == ["Stop price must be positive (got 0)"]


async def open_long_from_the_dialog(app, pilot, symbol, quantity, stop):
    await pilot.press("l")
    await pilot.pause()
    screen = app.screen
    assert isinstance(screen, ConfirmStockOrderScreen)
    screen.query_one("#stock_symbol", Input).value = symbol
    screen.query_one("#stock_quantity", Input).value = quantity
    screen.query_one("#stock_stop", Input).value = stop
    await pilot.press("enter")
    await pilot.pause()


async def test_dialog_sends_the_typed_stop_price_and_none_when_blank(app):
    sent = []

    async def record(
        symbol, direction, quantity=None, stop_price=None, outside_rth=False
    ):
        sent.append((symbol, direction, quantity, stop_price))

    app.client.open_equity_position = record

    async with app.run_test() as pilot:
        await open_long_from_the_dialog(app, pilot, "AAPL", "10", "198.5")
        await open_long_from_the_dialog(app, pilot, "MSFT", "", "")
        await open_long_from_the_dialog(app, pilot, "AMD", "", "abc")
        await open_long_from_the_dialog(app, pilot, "NVDA", "", "nan")

    assert sent == [
        ("AAPL", Direction.LONG, 10, 198.5),
        ("MSFT", Direction.LONG, None, None),
        # Unparsable, like a bad quantity: 0, which the Open refuses.
        ("AMD", Direction.LONG, None, 0.0),
        ("NVDA", Direction.LONG, None, 0.0),
    ]


# Risk sizing. The client fixture's account: net liquidation $100,000, cash
# $10,000, so ORDER_RISK_PERCENT=1 is a $1,000 Risk.


async def test_risk_sizes_a_blank_quantity_long_from_the_stop_distance(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    [(_, parent), (_, stop)] = ib.placed
    assert parent.totalQuantity == 500  # $1,000 / $2.00 per share
    assert stop.totalQuantity == 500
    assert stop.auxPrice == 198.0
    assert "Risk $1,000.00 (1%) / $2.00 per share = 500 sh" in messages(
        logs, LogLevel.INFO
    )


async def test_risk_sizes_a_blank_quantity_short_from_the_stop_distance(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    ib.set_quote("TSLA", bid=300.0, ask=300.2)

    await client.open_equity_position("TSLA", Direction.SHORT, stop_price=306.25)

    [(_, parent), (_, stop)] = ib.placed
    assert (parent.action, parent.totalQuantity) == ("SELL", 160)  # $1,000 / $6.25
    assert (stop.action, stop.totalQuantity, stop.auxPrice) == ("BUY", 160, 306.25)


async def test_risk_sizes_from_the_percent_stop_without_a_stop_price(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "0.5")  # $500
    monkeypatch.setenv("ORDER_SL_PERCENT", "2")
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG)

    [(_, parent), (_, stop)] = ib.placed
    assert stop.auxPrice == 196.0
    assert parent.totalQuantity == 125  # $500 / $4.00
    assert "Risk $500.00 (0.5%) / $4.00 per share = 125 sh" in messages(
        logs, LogLevel.INFO
    )


async def test_risk_sizing_without_any_stop_is_refused(client, ib, logs, monkeypatch):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    trades = await client.open_equity_position("AAPL", Direction.LONG)

    assert trades == {}
    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "STOP PRICE" in warning and "ORDER_SL_PERCENT" in warning


async def test_budget_caps_the_risk_quantity_and_says_so(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # $1,000 of $10,000 cash
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    [(_, parent), (_, stop)] = ib.placed
    assert parent.totalQuantity == stop.totalQuantity == 5
    assert (
        "Risk $1,000.00 (1%) / $2.00 per share = 500 sh; "
        "capped by Budget $1,000.00 to 5 sh"
    ) in messages(logs, LogLevel.INFO)


async def test_risk_quantity_under_the_budget_cap_is_kept(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "50")  # $5,000 buys 250 XYZ
    ib.set_quote("XYZ", bid=19.9, ask=20.0)

    await client.open_equity_position("XYZ", Direction.LONG, stop_price=10.0)

    [(_, parent), _] = ib.placed
    assert parent.totalQuantity == 100  # $1,000 / $10.00
    assert "Risk $1,000.00 (1%) / $10.00 per share = 100 sh" in messages(
        logs, LogLevel.INFO
    )


async def test_budget_cap_of_zero_shares_is_refused(client, ib, logs, monkeypatch):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # $1,000
    ib.set_quote("BRK", bid=1999.0, ask=2000.0)

    trades = await client.open_equity_position("BRK", Direction.LONG, stop_price=1990.0)

    assert trades == {}
    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "cannot afford one share of BRK" in warning


async def test_risk_with_budget_percent_set_and_cash_unknown_is_refused(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")
    client.account = Account(account_id="DU1", net_liquidation=100_000)
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    trades = await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    assert trades == {}
    assert ib.placed == []
    [error] = messages(logs, LogLevel.ERROR)
    assert "account cash is unavailable" in error


@pytest.mark.parametrize(
    "account, why",
    [
        (
            Account(account_id="DU1", cash_balance=10_000),
            "net liquidation is unavailable",
        ),
        (
            Account(account_id="DU1", cash_balance=10_000, net_liquidation=0),
            "net liquidation is 0.00",
        ),
        (
            Account(account_id="DU1", cash_balance=10_000, net_liquidation=-500),
            "net liquidation is -500.00",
        ),
        (None, "net liquidation is unavailable"),
    ],
    ids=["unknown", "zero", "negative", "no_account"],
)
async def test_risk_sizing_is_refused_while_net_liquidation_is_unknown_or_not_positive(
    client, ib, logs, monkeypatch, account, why
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    client.account = account
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    trades = await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    assert trades == {}
    assert ib.placed == []
    assert messages(logs, LogLevel.WARNING) == [
        f"Risk can't be computed: {why}; blocking new LONG open on AAPL"
    ]


async def test_risk_smaller_than_one_shares_distance_is_refused(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "0.01")  # $10
    ib.set_quote("TSLA", bid=300.0, ask=300.2)

    trades = await client.open_equity_position("TSLA", Direction.LONG, stop_price=285.0)

    assert trades == {}
    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "Risk $10.00 (0.01%)" in warning
    assert "$15.20 per share" in warning


async def test_typed_quantity_is_used_as_is_with_risk_on(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # would cap at 5
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=40, stop_price=198.0
    )

    [(_, parent), (_, stop)] = ib.placed
    assert parent.totalQuantity == stop.totalQuantity == 40
    assert not any(m.startswith("Risk ") for m in messages(logs, LogLevel.INFO))


async def test_risk_off_sizes_from_the_budget_even_with_a_stop(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # $1,000
    client.account = Account(account_id="DU1", cash_balance=10_000)  # no net liq
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    [(_, parent), _] = ib.placed
    assert parent.totalQuantity == 5
    assert not any(m.startswith("Risk ") for m in messages(logs, LogLevel.INFO))


@pytest.mark.parametrize(
    "risk_percent, account, risk_line, placeholder",
    [
        (
            "1",
            Account(account_id="DU1", net_liquidation=100_000),
            "RISK: $1,000 (1%)",
            "auto (risk)",
        ),
        (
            "0.5",
            Account(account_id="DU1"),
            "RISK: N/A (0.5%, no net liq data)",
            "required (no net liq)",
        ),
        (None, Account(account_id="DU1", net_liquidation=100_000), "RISK: OFF", None),
    ],
    ids=["on", "no_net_liq", "off"],
)
async def test_dialog_shows_the_risk_and_its_placeholder(
    app, monkeypatch, risk_percent, account, risk_line, placeholder
):
    if risk_percent:
        monkeypatch.setenv("ORDER_RISK_PERCENT", risk_percent)
    app.client.account = account

    async with app.run_test() as pilot:
        await pilot.press("l")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConfirmStockOrderScreen)
        assert str(screen.query_one("#stock_risk", Label).content) == risk_line
        shown = screen.query_one("#stock_quantity", Input).placeholder
        if placeholder:
            assert shown == placeholder
        else:
            assert shown != "auto (risk)"


# Code-review fixes (branch risk-sizing-stocks-review).


async def test_typed_stop_is_rounded_to_cents_before_sizing(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")  # $1,000
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.004)

    [(_, parent), (_, stop)] = ib.placed
    assert stop.auxPrice == 198.0
    assert parent.totalQuantity == 500  # $1,000 / $2.00, not / $1.996 (501)
    assert "Risk $1,000.00 (1%) / $2.00 per share = 500 sh" in messages(
        logs, LogLevel.INFO
    )


async def test_typed_stop_that_rounds_onto_the_entry_is_refused(client, ib, logs):
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    trades = await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=10, stop_price=199.996
    )

    assert trades == {}
    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "stop $200.00" in warning and "entry $200.00" in warning


async def test_buying_power_caps_the_risk_quantity_without_a_budget(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")  # $1,000; no Budget set
    client.account = Account(
        account_id="DU1", net_liquidation=100_000, buying_power=50_000
    )
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    # A typo'd stop one cent away would size 100,000 shares.
    await client.open_equity_position("AAPL", Direction.LONG, stop_price=199.99)

    [(_, parent), (_, stop)] = ib.placed
    assert parent.totalQuantity == stop.totalQuantity == 250  # $50,000 / $200
    assert (
        "Risk $1,000.00 (1%) / $0.01 per share = 100000 sh; "
        "capped by buying power $50,000.00 to 250 sh"
    ) in messages(logs, LogLevel.INFO)


async def test_the_tighter_of_budget_and_buying_power_caps_the_risk_quantity(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "50")  # $5,000 buys 25 AAPL
    client.account = Account(
        account_id="DU1",
        net_liquidation=100_000,
        cash_balance=10_000,
        buying_power=2_000,  # buys 10 AAPL
    )
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    [(_, parent), _] = ib.placed
    assert parent.totalQuantity == 10
    assert (
        "Risk $1,000.00 (1%) / $2.00 per share = 500 sh; "
        "capped by buying power $2,000.00 to 10 sh"
    ) in messages(logs, LogLevel.INFO)


async def test_budget_cap_wins_when_tighter_than_buying_power(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # $1,000 buys 5 AAPL
    client.account = Account(
        account_id="DU1",
        net_liquidation=100_000,
        cash_balance=10_000,
        buying_power=50_000,
    )
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    [(_, parent), _] = ib.placed
    assert parent.totalQuantity == 5
    assert (
        "Risk $1,000.00 (1%) / $2.00 per share = 500 sh; "
        "capped by Budget $1,000.00 to 5 sh"
    ) in messages(logs, LogLevel.INFO)


async def test_buying_power_that_affords_no_share_is_refused(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    client.account = Account(account_id="DU1", net_liquidation=100_000, buying_power=0)
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    trades = await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    assert trades == {}
    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "Buying power $0.00 cannot afford one share of AAPL" in warning


async def test_stop_distance_that_rounds_to_zero_is_refused(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    ib.set_quote("AAPL", bid=199.9, ask=200.00004)

    trades = await client.open_equity_position("AAPL", Direction.LONG, stop_price=200.0)

    assert trades == {}
    assert ib.placed == []
    assert messages(logs, LogLevel.ERROR) == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "stop $200.00" in warning and "too close" in warning


async def test_risk_quantity_is_not_lost_to_float_division(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")  # $1,000
    ib.set_quote("XYZ", bid=19.9, ask=20.0)

    await client.open_equity_position("XYZ", Direction.LONG, stop_price=19.9)

    [(_, parent), _] = ib.placed
    assert parent.totalQuantity == 10_000  # $1,000 / $0.10; 1000 // 0.1 is 9999


async def test_budget_cap_is_not_lost_to_float_division(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")  # $1,000 / $0.05 = 20,000
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # $1,000 buys 10,000 @ 0.10
    ib.set_quote("PENNY", bid=0.09, ask=0.1)

    await client.open_equity_position("PENNY", Direction.LONG, stop_price=0.05)

    [(_, parent), _] = ib.placed
    assert parent.totalQuantity == 10_000


@pytest.mark.parametrize("cash", [0, -2_000])
async def test_risk_with_a_budget_of_zero_says_so_not_that_cash_is_unknown(
    client, ib, logs, monkeypatch, cash
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", "1")
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")
    client.account = Account(
        account_id="DU1", net_liquidation=100_000, cash_balance=cash
    )
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    trades = await client.open_equity_position("AAPL", Direction.LONG, stop_price=198.0)

    assert trades == {}
    assert ib.placed == []
    [refusal] = messages(logs, LogLevel.ERROR) + messages(logs, LogLevel.WARNING)
    assert "unavailable" not in refusal
    assert f"Budget is ${cash * 0.1:,.2f}" in refusal
