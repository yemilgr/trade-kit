"""Account bar: each cell shows its value, or -- while IB hasn't sent it."""

import dataclasses

import pytest
from textual.widgets import Static

from src.models import Account

# The cells IB's account values fill directly
VALUES = ("account_id", "account_cash", "account_netliq", "account_bp")
CELLS = (*VALUES, "account_loss_limit", "account_daily_pnl")
# Day P&L of $200 on $20,000 start-of-day equity
KNOWN = Account(
    account_id="DU1",
    cash_balance=10_000,
    net_liquidation=20_200,
    buying_power=40_000,
    daily_pnl=200,
)


def show(app, account):
    """What IBClient does with each account update: keep it as its account,
    then pass it to the bar."""
    app.client.account = account
    app.on_account_update(account)


def cells(app) -> dict[str, str]:
    return {cell: str(app.query_one(f"#{cell}", Static).content) for cell in CELLS}


async def test_known_values_render_in_whole_dollars(app, monkeypatch):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "5")
    async with app.run_test():
        show(app, KNOWN)

        assert cells(app) == {
            "account_id": "DU1",
            "account_cash": "$10,000",
            "account_netliq": "$20,200",
            "account_bp": "$40,000",
            "account_loss_limit": "$1,010 (5%)",
            "account_daily_pnl": "+$200.00 (+1.00%)",
        }


@pytest.mark.parametrize(
    "field, unknown, cell",
    [
        ("account_id", "", "account_id"),
        ("cash_balance", None, "account_cash"),
        ("net_liquidation", None, "account_netliq"),
        ("buying_power", None, "account_bp"),
    ],
)
async def test_an_unknown_value_renders_dashes_and_the_rest_still_show(
    app, field, unknown, cell
):
    async with app.run_test():
        show(app, KNOWN)
        before = cells(app)

        # e.g. after a reconnect on which IB didn't send it
        show(app, dataclasses.replace(KNOWN, **{field: unknown}))

        after = cells(app)
        assert after[cell] == "--"
        others = [other for other in VALUES if other != cell]
        assert [after[other] for other in others] == [before[o] for o in others]


@pytest.mark.parametrize(
    "loss_percent, net_liquidation, shown",
    [
        ("5", None, "--"),  # never a limit computed from nothing
        (None, None, "OFF"),
        (None, 20_200, "OFF"),
    ],
)
async def test_loss_limit_is_unknown_without_net_liquidation_unless_it_is_off(
    app, monkeypatch, loss_percent, net_liquidation, shown
):
    if loss_percent:
        monkeypatch.setenv("DAILY_LOSS_PERCENT", loss_percent)
    async with app.run_test():
        show(app, KNOWN)

        show(app, dataclasses.replace(KNOWN, net_liquidation=net_liquidation))

        assert cells(app)["account_loss_limit"] == shown


async def test_daily_pnl_shows_no_percentage_while_net_liquidation_is_unknown(app):
    async with app.run_test():
        show(app, dataclasses.replace(KNOWN, net_liquidation=None))

        assert cells(app)["account_daily_pnl"] == "+$200.00"


# "red" and "white" as Textual draws them in a Static
RED = "#ff0000"
WHITE = "#ffffff"


def loss_limit_style(app) -> tuple[str | None, bool]:
    """Foreground color LOSS LIMIT's text is drawn in, and whether it's bold."""
    strip = app.query_one("#account_loss_limit", Static).render_line(0)
    [segment] = [s for s in strip if s.text.strip()]
    style = segment.style
    color = style.color.name if style and style.color else None
    return color, bool(style and style.bold)


async def test_loss_limit_is_red_dashes_while_it_cant_be_checked(app, monkeypatch):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "5")
    async with app.run_test() as pilot:
        show(app, dataclasses.replace(KNOWN, net_liquidation=None))
        await pilot.pause()

        assert cells(app)["account_loss_limit"] == "--"
        assert loss_limit_style(app) == (RED, True)

        # Net liquidation arrives: Opens are allowed again
        show(app, KNOWN)
        await pilot.pause()

        assert cells(app)["account_loss_limit"] == "$1,010 (5%)"
        assert loss_limit_style(app) == (WHITE, True)


@pytest.mark.parametrize(
    "loss_percent, daily_pnl, shown, color",
    [
        ("5", -1_500, "$1,010 (5%)", RED),  # reached: Opens refused
        ("5", 200, "$1,010 (5%)", WHITE),
        (None, -1_500, "OFF", None),
    ],
    ids=["reached", "not_reached", "off"],
)
async def test_loss_limit_is_red_only_while_it_refuses_opens(
    app, monkeypatch, loss_percent, daily_pnl, shown, color
):
    if loss_percent:
        monkeypatch.setenv("DAILY_LOSS_PERCENT", loss_percent)
    async with app.run_test() as pilot:
        app.client.daily_pnl = daily_pnl
        show(app, dataclasses.replace(KNOWN, daily_pnl=daily_pnl))
        await pilot.pause()

        assert cells(app)["account_loss_limit"] == shown
        if color:
            assert loss_limit_style(app) == (color, True)
        else:
            assert loss_limit_style(app)[0] != RED
