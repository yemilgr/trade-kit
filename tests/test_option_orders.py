"""Building an option chain and choosing its contract through IBClient."""

from conftest import make_opt, messages
from src.models import LogLevel


async def test_option_chain_releases_its_market_data_lines(client, ib):
    ib.set_quote("SPY", bid=499.9, ask=500.1, last=500.0)
    ib.set_option_chain(
        "SPY", strikes=[490, 495, 500, 505, 510, 515], expirations=["20261009"]
    )

    chain = await client.get_opt_chain("SPY", right="C", num_options=3)

    assert [opt.strike for opt in chain] == [505, 510, 515]
    assert len(ib.subscribed) == 3
    assert ib.unsubscribed == ib.subscribed


async def test_no_eligible_option_logs_why_each_strike_was_skipped(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    chain = [
        make_opt(local_symbol="A", volume=10),
        make_opt(local_symbol="B", volume=20),
        make_opt(local_symbol="C", delta=0.10),
    ]

    trades = await client.open_option_position(chain, action="BUY")

    assert trades == {}
    assert ib.placed == []
    assert messages(logs, LogLevel.WARNING) == [
        "No suitable option among 3 strikes (2 volume, 1 delta)"
    ]
    skipped = [m for m in messages(logs, LogLevel.DEBUG) if m.startswith("Skipped")]
    assert skipped == [
        "Skipped A: volume 10 < 500",
        "Skipped B: volume 20 < 500",
        "Skipped C: delta 0.10 < 0.25",
    ]


async def test_daily_loss_limit_reached_refuses_option_opens(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "2")  # 2% of $100,000 net liq
    client.daily_pnl = -2_000

    trades = await client.open_option_position([make_opt()], action="BUY")

    assert trades == {}
    assert ib.placed == []
    assert messages(logs, LogLevel.WARNING) == [
        "Daily loss limit reached (day P&L -2000.00); blocking new option open"
    ]
