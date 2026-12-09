"""c / p end to end: symbol dialog -> contract picker -> bracket order."""

from types import SimpleNamespace

import pytest
from textual.widgets import DataTable, Input

from app import ContractPickerScreen
from src.models import Account, LogLevel


@pytest.fixture
def wired(app, ib):
    """The app on the fake IB, with an SPY chain whose options all quote."""
    client = app.client
    client.ib = ib
    client.connected = True
    client.greeks_wait = 0
    client.account = Account(
        account_id="DU1", cash_balance=10_000, net_liquidation=100_000
    )
    ib.set_quote("SPY", bid=499.9, ask=500.1, last=500.0)
    ib.set_option_chain(
        "SPY", strikes=[490, 500, 505, 510, 515], expirations=["20261009"]
    )
    real_req = ib.reqMktData

    def quoting(contract, *args, **kwargs):
        ticker = real_req(contract, *args, **kwargs)
        if contract.secType == "OPT":
            ticker.bid, ticker.ask, ticker.volume = 1.00, 1.04, 2000
            ticker.modelGreeks = SimpleNamespace(
                delta=0.40, gamma=0.05, theta=0.0, vega=0.0, impliedVol=0.25
            )
        return ticker

    ib.reqMktData = quoting
    return app


def option_lines(ib) -> list:
    return [c for c in ib.subscribed if c.secType == "OPT"]


async def open_picker(app, pilot, key="c"):
    await pilot.press(key)
    await pilot.pause()
    app.screen.query_one("#symbol", Input).value = "spy"
    await pilot.press("enter")
    for _ in range(20):
        await pilot.pause(0.05)
        if isinstance(app.screen, ContractPickerScreen):
            return
    raise AssertionError(f"picker never opened, on {app.screen}")


async def test_enter_in_the_picker_places_the_bracket_and_releases_every_line(
    wired, ib
):
    async with wired.run_test() as pilot:
        await open_picker(wired, pilot)
        assert wired.screen.query_one(DataTable).row_count == 3  # 505, 510, 515
        assert ib.unsubscribed == []  # streaming while the picker is open

        await pilot.press("down", "enter")
        await pilot.pause(2.5)

    assert [c.secType for c, _ in ib.placed] == ["OPT"]  # no SL/TP configured
    assert {c.strike for c, _ in ib.placed} == {510.0}  # the strike picked with down
    assert ib.unsubscribed == option_lines(ib)


async def test_escape_in_the_picker_sends_nothing_and_releases_every_line(wired, ib):
    async with wired.run_test() as pilot:
        await open_picker(wired, pilot, key="p")
        await pilot.press("escape")
        await pilot.pause(0.2)

    assert ib.placed == []
    assert len(option_lines(ib)) == 1  # the only OTM put: 490
    assert ib.unsubscribed == option_lines(ib)


async def test_losing_ib_in_the_picker_logs_an_error_and_sends_nothing(wired, ib):
    async with wired.run_test() as pilot:
        await open_picker(wired, pilot)
        wired.client.connected = False
        await pilot.pause(0.8)

        assert not isinstance(wired.screen, ContractPickerScreen)
        errors = [m.message for m in wired.log_messages if m.level == LogLevel.ERROR]
        assert any("disconnected" in e for e in errors)

    assert ib.placed == []
    assert ib.unsubscribed == option_lines(ib)
