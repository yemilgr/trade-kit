"""Opening stock positions (Open Long / Open Short) through IBClient."""

from conftest import messages
from src.models import Direction, LogLevel


async def test_open_long_with_quantity_sends_limit_buy_at_ask(client, ib):
    ib.set_quote("AAPL", bid=99.9, ask=100.0, last=99.95)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=10)

    [(contract, order)] = ib.placed
    assert contract.symbol == "AAPL"
    assert contract.secType == "STK"
    assert order.action == "BUY"
    assert order.orderType == "LMT"
    assert order.totalQuantity == 10
    assert order.lmtPrice == 100.0
    assert order.transmit is True


async def test_blank_quantity_buys_as_many_whole_shares_as_the_budget_affords(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")  # 10% of $10,000 cash = $1,000
    ib.set_quote("AMD", bid=30.4, ask=30.5)

    await client.open_equity_position("AMD", Direction.LONG)

    [(_, order)] = ib.placed
    assert order.totalQuantity == 32  # $1,000 / $30.50 = 32.8


async def test_open_long_attaches_stop_below_and_take_profit_above_entry(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    monkeypatch.setenv("ORDER_TP_PERCENT", "20")
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=5)

    [(_, parent), (_, stop), (_, target)] = ib.placed
    assert (stop.action, stop.orderType, stop.auxPrice) == ("SELL", "STP", 90.0)
    assert (target.action, target.orderType, target.lmtPrice) == ("SELL", "LMT", 120.0)
    assert stop.totalQuantity == target.totalQuantity == 5
    assert stop.parentId == target.parentId == parent.orderId
    # Only the last leg transmits, so IB activates the bracket atomically.
    assert [parent.transmit, stop.transmit, target.transmit] == [False, False, True]


async def test_open_short_sells_at_bid_with_stop_above_and_take_profit_below(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_SL_PERCENT", "10")
    monkeypatch.setenv("ORDER_TP_PERCENT", "20")
    ib.set_quote("TSLA", bid=200.0, ask=200.2)

    await client.open_equity_position("TSLA", Direction.SHORT, quantity=3)

    [(_, parent), (_, stop), (_, target)] = ib.placed
    assert (parent.action, parent.lmtPrice, parent.totalQuantity) == ("SELL", 200.0, 3)
    assert (stop.action, stop.auxPrice) == ("BUY", 220.0)
    assert (target.action, target.lmtPrice) == ("BUY", 160.0)


async def test_market_order_type_sends_market_open_with_bracket_off_entry_quote(
    client, ib, monkeypatch
):
    monkeypatch.setenv("ORDER_TYPE", "MKT")
    monkeypatch.setenv("ORDER_SL_PERCENT", "5")
    ib.set_quote("MSFT", bid=399.0, ask=400.0)

    await client.open_equity_position("MSFT", Direction.LONG, quantity=1)

    [(_, parent), (_, stop)] = ib.placed
    assert parent.orderType == "MKT"
    assert stop.auxPrice == 380.0
    assert [parent.transmit, stop.transmit] == [False, True]


async def test_entry_price_falls_back_to_last_when_there_is_no_bid_or_ask(client, ib):
    ib.set_quote("AAPL", last=150.0)

    await client.open_equity_position("AAPL", Direction.SHORT, quantity=2)

    [(_, order)] = ib.placed
    assert order.lmtPrice == 150.0


async def test_open_is_rejected_when_the_symbol_has_no_price(client, ib, logs):
    ib.set_quote("ZZZZ")

    await client.open_equity_position("ZZZZ", Direction.LONG, quantity=2)

    assert ib.placed == []
    assert any("ZZZZ" in m for m in messages(logs, LogLevel.ERROR))


async def test_blank_quantity_without_a_budget_is_rejected(client, ib, logs):
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position("AAPL", Direction.LONG)

    assert ib.placed == []
    assert any("ORDER_BUDGET_PERCENT" in m for m in messages(logs, LogLevel.ERROR))


async def test_budget_too_small_for_one_share_is_rejected(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "2")  # $200 of $10,000 cash
    ib.set_quote("AVGO", bid=499.0, ask=500.0)

    await client.open_equity_position("AVGO", Direction.LONG)

    assert ib.placed == []
    assert any("AVGO" in m for m in messages(logs, LogLevel.WARNING))


async def test_daily_loss_limit_blocks_short_opens_too(client, ib, logs, monkeypatch):
    monkeypatch.setenv("DAILY_LOSS_PERCENT", "2")  # 2% of $100,000 net liq
    client.daily_pnl = -2_000
    ib.set_quote("TSLA", bid=200.0, ask=200.2)

    await client.open_equity_position("TSLA", Direction.SHORT, quantity=1)
    await client.open_equity_position("TSLA", Direction.LONG, quantity=1)

    assert ib.placed == []
    assert messages(logs, LogLevel.WARNING) == [
        "Daily loss limit reached (day P&L -2000.00); blocking new SHORT open on TSLA",
        "Daily loss limit reached (day P&L -2000.00); blocking new LONG open on TSLA",
    ]


async def test_open_against_an_opposite_position_is_blocked(client, ib, logs):
    ib.hold("TSLA", -100, con_id=76792991)
    ib.set_quote("TSLA", bid=200.0, ask=200.2)

    await client.open_equity_position("TSLA", Direction.LONG, quantity=10)

    assert ib.placed == []
    assert any("TSLA" in m for m in messages(logs, LogLevel.WARNING))


async def test_open_in_the_same_direction_adds_to_the_position(client, ib):
    ib.hold("AAPL", 50, con_id=265598)
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=10)

    [(_, order)] = ib.placed
    assert (order.action, order.totalQuantity) == ("BUY", 10)


async def test_non_positive_quantity_is_rejected_rather_than_auto_sized(
    client, ib, logs, monkeypatch
):
    monkeypatch.setenv("ORDER_BUDGET_PERCENT", "10")
    ib.set_quote("AAPL", bid=99.9, ask=100.0)

    await client.open_equity_position("AAPL", Direction.LONG, quantity=0)
    await client.open_equity_position("AAPL", Direction.LONG, quantity=-5)

    assert ib.placed == []
    assert len(messages(logs, LogLevel.ERROR)) == 2


async def test_open_of_an_unknown_symbol_is_rejected_before_quoting(client, ib, logs):
    ib.unknown_symbols.add("ZZZZ")

    await client.open_equity_position("ZZZZ", Direction.LONG, quantity=2)

    assert ib.placed == []
    assert ib.subscribed == []
    assert any("Unknown stock ZZZZ" in m for m in messages(logs, LogLevel.ERROR))
