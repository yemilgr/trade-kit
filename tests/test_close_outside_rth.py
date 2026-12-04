"""Close and Close Half outside regular trading hours: IB holds a MKT order
until the open, so a stock is closed with a LMT allowed to fill outside RTH."""

from datetime import datetime

from ib_async import Option, PortfolioItem, Stock, StopOrder

from conftest import messages
from src import ib_client
from src.models import LogLevel, Position

AAPL = Stock("AAPL", "SMART", "USD", conId=265598)


def held(quantity):
    return Position(
        symbol="AAPL",
        localSymbol="AAPL",
        quantity=quantity,
        avg_cost=100.0,
        con_id=265598,
    )


async def test_close_outside_rth_sells_at_the_bid_as_an_extended_hours_limit(
    client, ib, logs
):
    ib.market_open = False
    ib.hold("AAPL", 50, con_id=265598)
    ib.set_quote("AAPL", bid=101.5, ask=101.9)

    await client.close_position(held(50))

    [(_, close)] = ib.placed
    assert (close.action, close.orderType, close.lmtPrice, close.totalQuantity) == (
        "SELL",
        "LMT",
        101.5,
        50,
    )
    assert (close.outsideRth, close.tif) == (True, "DAY")
    assert any("LMT $101.50 [EXT HRS]" in m for m in messages(logs, LogLevel.INFO))


async def test_close_half_outside_rth_buys_back_a_short_at_the_ask(client, ib):
    ib.market_open = False
    ib.hold("AAPL", -6, con_id=265598)
    ib.set_quote("AAPL", bid=101.5, ask=101.9)

    await client.close_half_position(held(-6))

    [(_, close)] = ib.placed
    assert (close.action, close.orderType, close.lmtPrice, close.totalQuantity) == (
        "BUY",
        "LMT",
        101.9,
        3,
    )
    assert close.outsideRth is True


async def test_close_half_outside_rth_still_shrinks_the_bracket_first(client, ib):
    ib.market_open = False
    ib.hold("AAPL", 10, con_id=265598)
    ib.set_quote("AAPL", bid=101.5, ask=101.9)
    stop = StopOrder("SELL", 10, 90.0, orderId=2)
    stop.parentId = 1
    ib.resting_order(AAPL, stop)

    await client.close_half_position(held(10))

    assert [kind for kind, _, _ in ib.events] == ["modify", "place"]
    [shrunk] = ib.modified
    assert shrunk.totalQuantity == 5


async def test_close_outside_rth_falls_back_to_the_last_price(client, ib):
    ib.market_open = False
    ib.hold("AAPL", 50, con_id=265598)
    ib.set_quote("AAPL", last=100.25)

    await client.close_position(held(50))

    [(_, close)] = ib.placed
    assert (close.orderType, close.lmtPrice) == ("LMT", 100.25)


async def test_close_outside_rth_without_a_price_touches_nothing(client, ib, logs):
    ib.market_open = False
    ib.hold("AAPL", 50, con_id=265598)
    ib.resting_order(AAPL, StopOrder("SELL", 50, 90.0))

    await client.close_position(held(50))

    assert ib.events == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "AAPL" in warning and "Close not sent" in warning


async def test_close_in_rth_stays_a_market_order(client, ib):
    ib.hold("AAPL", 50, con_id=265598)
    ib.set_quote("AAPL", bid=101.5, ask=101.9)

    await client.close_position(held(50))

    [(_, close)] = ib.placed
    assert (close.orderType, close.outsideRth) == ("MKT", False)


async def test_an_option_close_stays_a_market_order_outside_rth(client, ib):
    # Options trade in regular hours only
    ib.market_open = False
    contract = Option(
        "SPY", "20261218", 600.0, "C", "SMART", conId=777, localSymbol="SPY C600"
    )
    ib.portfolio_items.append(
        PortfolioItem(contract, 2, 0.0, 0.0, 100.0, 0.0, 0.0, "DU1")
    )

    await client.close_position(
        Position(symbol="SPY", localSymbol="SPY C600", quantity=2, avg_cost=100.0, con_id=777)
    )

    [(_, close)] = ib.placed
    assert close.orderType == "MKT"


async def test_without_liquid_hours_rth_is_new_york_9_30_to_16(
    client, ib, monkeypatch
):
    ib.market_open = None  # IB sent no contract details
    ib.hold("AAPL", 50, con_id=265598)
    ib.set_quote("AAPL", bid=101.5, ask=101.9)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            # Friday 2026-12-04 08:50 New York (pre-market)
            return datetime(2026, 12, 4, 13, 50, tzinfo=tz)

    monkeypatch.setattr(ib_client, "datetime", Clock)

    await client.close_position(held(50))

    [(_, close)] = ib.placed
    assert (close.orderType, close.outsideRth) == ("LMT", True)
