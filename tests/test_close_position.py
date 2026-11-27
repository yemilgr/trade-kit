"""Closing positions through IBClient."""

from ib_async import LimitOrder, Stock, StopOrder

from conftest import messages
from src.models import LogLevel, Position

AAPL_LONG_50 = Position(symbol="AAPL", localSymbol="AAPL", quantity=50, avg_cost=100.0)


async def test_close_cancels_the_positions_bracket_before_flattening(client, ib):
    ib.hold("AAPL", 50, con_id=265598)
    aapl = Stock("AAPL", "SMART", "USD", conId=265598)
    stop = ib.resting_order(aapl, StopOrder("SELL", 50, 90.0)).order
    target = ib.resting_order(aapl, LimitOrder("SELL", 50, 120.0)).order
    other = ib.resting_order(
        Stock("MSFT", "SMART", "USD", conId=272093), StopOrder("SELL", 5, 380.0)
    ).order

    await client.close_position(AAPL_LONG_50)

    assert [kind for kind, _, _ in ib.events] == ["cancel", "cancel", "place"]
    assert ib.cancelled == [stop, target]
    assert other not in ib.cancelled
    [(_, close)] = ib.placed
    assert (close.action, close.orderType, close.totalQuantity) == ("SELL", "MKT", 50)


async def test_close_is_sent_only_after_ib_confirms_the_bracket_is_cancelled(client, ib):
    ib.hold("AAPL", 50, con_id=265598)
    stop = ib.resting_order(
        Stock("AAPL", "SMART", "USD", conId=265598), StopOrder("SELL", 50, 90.0)
    )
    place = ib.placeOrder
    statuses_when_closing = []

    def recording_place(contract, order):
        statuses_when_closing.append(stop.orderStatus.status)
        return place(contract, order)

    ib.placeOrder = recording_place

    await client.close_position(AAPL_LONG_50)

    assert statuses_when_closing == ["Cancelled"]


async def test_close_is_not_sent_when_the_bracket_cancel_is_never_confirmed(
    client, ib, logs
):
    ib.confirms_cancels = False
    ib.hold("AAPL", 50, con_id=265598)
    ib.resting_order(
        Stock("AAPL", "SMART", "USD", conId=265598), StopOrder("SELL", 50, 90.0)
    )

    await client.close_position(AAPL_LONG_50)

    assert ib.placed == []
    assert any("AAPL" in m for m in messages(logs, LogLevel.ERROR))


async def test_close_sends_nothing_while_a_tws_placed_stop_exists(client, ib, logs):
    # Client 1 can't cancel a stop placed by hand in TWS; for shares, closing
    # anyway would leave it to reverse the position when triggered
    ib.hold("AAPL", 50, con_id=265598)
    aapl = Stock("AAPL", "SMART", "USD", conId=265598)
    ib.resting_order(aapl, LimitOrder("SELL", 50, 120.0))
    ib.tws_order(aapl, StopOrder("SELL", 50, 90.0))

    await client.close_position(AAPL_LONG_50)

    assert ib.events == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "AAPL" in warning and "IB_CLIENT_ID=0" in warning


async def test_closing_orders_state_their_time_in_force(client, ib):
    # Left blank, TWS answers with error 10349 as it applies its order preset
    ib.hold("AAPL", 50, con_id=265598)

    await client.close_position(AAPL_LONG_50)
    await client.close_half_position(
        Position(
            symbol="AAPL",
            localSymbol="AAPL",
            quantity=50,
            avg_cost=100.0,
            con_id=265598,
        )
    )

    assert [order.tif for _, order in ib.placed] == ["DAY", "DAY"]
