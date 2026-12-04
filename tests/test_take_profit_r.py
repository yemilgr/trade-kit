"""ORDER_TP_R: a stock Open's Take Profit as a multiple of its stop distance."""

from conftest import make_opt, messages
from src.models import Direction, LogLevel


def legs(ib) -> dict:
    """The placed orders keyed by type: MKT/LMT parent, STP stop, LMT target."""
    [(_, parent), *exits] = ib.placed
    return {"parent": parent, **{o.orderType: o for _, o in exits}}


async def test_long_target_sits_two_stop_distances_above_entry(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_TP_R", "2")
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=10, stop_price=198.0
    )

    target = legs(ib)["LMT"]
    assert (target.action, target.lmtPrice, target.totalQuantity) == (
        "SELL",
        204.0,
        10,
    )


async def test_short_target_sits_two_stop_distances_below_entry(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_TP_R", "2")
    ib.set_quote("TSLA", bid=300.0, ask=300.2)

    await client.open_equity_position(
        "TSLA", Direction.SHORT, quantity=3, stop_price=306.25
    )

    target = legs(ib)["LMT"]
    assert (target.action, target.lmtPrice) == ("BUY", 287.5)


async def test_r_target_overrides_the_percent_target_from_a_percent_stop(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_TP_R", "2")
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    monkeypatch.setenv("ORDER_TP_PERCENT", "50")
    ib.set_quote("AMD", bid=49.9, ask=50.0)

    await client.open_equity_position("AMD", Direction.LONG, quantity=20)

    exits = legs(ib)
    assert exits["STP"].auxPrice == 45.0
    assert exits["LMT"].lmtPrice == 60.0  # 50 + 2 × 5, not 50% above (75)


async def test_short_r_target_from_a_percent_stop(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_TP_R", "2")
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    ib.set_quote("TSLA", bid=300.0, ask=300.2)

    await client.open_equity_position("TSLA", Direction.SHORT, quantity=3)

    exits = legs(ib)
    assert exits["STP"].auxPrice == 330.0
    assert exits["LMT"].lmtPrice == 240.0


async def test_fractional_r_target_is_rounded_to_cents(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_TP_R", "1.3")
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=10, stop_price=198.33
    )

    assert legs(ib)["LMT"].lmtPrice == 202.17  # 200 + 1.3 × 1.67 = 202.171


async def test_without_a_stop_the_percent_target_applies(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_TP_R", "2")
    monkeypatch.setenv("ORDER_TP_PERCENT", "20")
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=10)

    exits = legs(ib)
    assert "STP" not in exits
    assert exits["LMT"].lmtPrice == 240.0


async def test_without_a_stop_or_percent_target_no_target_is_placed(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_TP_R", "2")
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=10)

    assert len(ib.placed) == 1


async def test_option_opens_keep_the_percent_target(client, ib, monkeypatch):
    monkeypatch.setenv("ORDER_TP_R", "2")
    monkeypatch.setenv("ORDER_SL_PERCENT", "50")
    monkeypatch.setenv("ORDER_TP_PERCENT", "50")

    await client.open_option_position([make_opt()], action="BUY")

    exits = legs(ib)
    assert exits["STP"].auxPrice == 0.51  # midpoint 1.02
    assert exits["LMT"].lmtPrice == 1.53  # 50% above, not 2R (2.04)


async def test_r_target_is_measured_from_the_rounded_typed_stop(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_TP_R", "2")
    ib.set_quote("AAPL", bid=199.9, ask=200.0)

    await client.open_equity_position(
        "AAPL", Direction.LONG, quantity=10, stop_price=198.004
    )

    exits = legs(ib)
    assert exits["STP"].auxPrice == 198.0
    assert exits["LMT"].lmtPrice == 204.0  # 2 × $2.00, not 2 × $1.996 (203.99)


async def test_short_r_target_at_or_below_zero_is_refused(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_TP_R", "2")
    ib.set_quote("XYZ", bid=5.0, ask=5.1)

    trades = await client.open_equity_position(
        "XYZ", Direction.SHORT, quantity=10, stop_price=8.0
    )

    assert trades == {}
    assert ib.placed == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "target $-1.00" in warning
    assert "order not sent" in warning
