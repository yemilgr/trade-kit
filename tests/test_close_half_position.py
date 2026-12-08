"""Close Half through IBClient: half the position, rounded up, at market."""

import asyncio

from ib_async import LimitOrder, Stock, StopOrder

from conftest import messages
from src.ib_config import IBConfig
from src.models import LogLevel, Position

AAPL = Stock("AAPL", "SMART", "USD", conId=265598)


def bracket(ib, parent_id, quantity):
    """A resting SL/TP pair on a long whose Open (parent_id) has filled."""
    stop = StopOrder("SELL", quantity, 90.0, orderId=parent_id + 1)
    target = LimitOrder("SELL", quantity, 120.0, orderId=parent_id + 2)
    for leg in (stop, target):
        leg.parentId = parent_id
        leg.transmit = False  # only the last leg of the bracket transmitted
    return ib.resting_order(AAPL, stop), ib.resting_order(AAPL, target)


def held(symbol, quantity, con_id=265598, local_symbol=None):
    return Position(
        symbol=symbol,
        localSymbol=local_symbol or symbol,
        quantity=quantity,
        avg_cost=100.0,
        con_id=con_id,
    )


async def test_close_half_sells_half_a_long_rounded_up(client, ib):
    ib.hold("AAPL", 5, con_id=265598)

    await client.close_half_position(held("AAPL", 5))

    [(_, close)] = ib.placed
    assert (close.action, close.orderType, close.totalQuantity) == ("SELL", "MKT", 3)


async def test_close_half_buys_back_half_a_short_rounded_up(client, ib):
    ib.hold("AAPL", -5, con_id=265598)

    await client.close_half_position(held("AAPL", -5))

    [(_, close)] = ib.placed
    assert (close.action, close.orderType, close.totalQuantity) == ("BUY", "MKT", 3)


async def test_close_half_of_a_single_contract_closes_it_like_close(client, ib):
    ib.hold("AAPL", 1, con_id=265598)
    stop = ib.resting_order(AAPL, StopOrder("SELL", 1, 90.0)).order
    pending_add = ib.resting_order(AAPL, LimitOrder("BUY", 1, 95.0)).order

    await client.close_half_position(held("AAPL", 1))

    assert [kind for kind, _, _ in ib.events] == ["cancel", "cancel", "place"]
    assert ib.cancelled == [stop, pending_add]
    [(_, close)] = ib.placed
    assert (close.action, close.totalQuantity) == ("SELL", 1)


async def test_close_half_sends_nothing_when_the_position_changed_since_confirming(
    client, ib, logs
):
    ib.hold("AAPL", 6, con_id=265598)  # a stop filled 4 while the modal was up

    await client.close_half_position(held("AAPL", 10))

    assert ib.events == []
    assert any("AAPL" in m for m in messages(logs, LogLevel.WARNING))


async def test_close_half_shrinks_the_bracket_to_what_remains_before_selling(
    client, ib
):
    ib.hold("AAPL", 10, con_id=265598)
    bracket(ib, parent_id=10, quantity=10)

    await client.close_half_position(held("AAPL", 10))

    assert [kind for kind, _, _ in ib.events] == ["modify", "modify", "place"]
    assert [(o.orderId, o.totalQuantity, o.transmit) for o in ib.modified] == [
        (11, 5, True),
        (12, 5, True),
    ]
    [(_, close)] = ib.placed
    assert (close.action, close.orderType, close.totalQuantity) == ("SELL", "MKT", 5)


async def test_close_half_sells_only_after_ib_confirms_the_smaller_bracket(
    client, ib
):
    ib.hold("AAPL", 10, con_id=265598)
    stop, target = bracket(ib, parent_id=10, quantity=10)
    place = ib.placeOrder
    bracket_when_selling = []

    def recording_place(contract, order):
        if order.orderType == "MKT":
            bracket_when_selling.append(
                (stop.order.totalQuantity, target.order.totalQuantity)
            )
        return place(contract, order)

    ib.placeOrder = recording_place

    await client.close_half_position(held("AAPL", 10))

    assert bracket_when_selling == [(5, 5)]


async def test_close_half_is_not_sent_when_the_smaller_bracket_is_never_confirmed(
    client, ib, logs
):
    ib.confirms_modifies = False
    ib.hold("AAPL", 10, con_id=265598)
    bracket(ib, parent_id=10, quantity=10)

    await client.close_half_position(held("AAPL", 10))

    assert ib.placed == []
    assert any("AAPL" in m for m in messages(logs, LogLevel.ERROR))


async def test_close_half_shrinks_the_newest_bracket_first(client, ib):
    ib.hold("AAPL", 10, con_id=265598)
    older = bracket(ib, parent_id=1, quantity=4)
    newer = bracket(ib, parent_id=10, quantity=6)

    await client.close_half_position(held("AAPL", 10))

    assert [(o.orderId, o.totalQuantity) for o in ib.modified] == [(11, 1), (12, 1)]
    assert [leg.order.totalQuantity for leg in older + newer] == [4, 4, 1, 1]


async def test_close_half_cancels_a_bracket_shrunk_to_nothing(client, ib):
    ib.hold("AAPL", 10, con_id=265598)
    bracket(ib, parent_id=1, quantity=6)
    newer = bracket(ib, parent_id=10, quantity=4)
    place = ib.placeOrder
    newer_done_when_selling = []

    def recording_place(contract, order):
        if order.orderType == "MKT":
            newer_done_when_selling.append(all(leg.isDone() for leg in newer))
        return place(contract, order)

    ib.placeOrder = recording_place

    await client.close_half_position(held("AAPL", 10))

    assert ib.cancelled == [leg.order for leg in newer]
    assert [(o.orderId, o.totalQuantity) for o in ib.modified] == [(2, 5), (3, 5)]
    assert newer_done_when_selling == [True]


async def test_close_half_leaves_a_pending_open_and_its_bracket_alone(client, ib):
    ib.hold("AAPL", 10, con_id=265598)
    bracket(ib, parent_id=10, quantity=10)
    pending_add = ib.resting_order(AAPL, LimitOrder("BUY", 5, 95.0, orderId=20))
    pending_legs = bracket(ib, parent_id=20, quantity=5)

    await client.close_half_position(held("AAPL", 10))

    assert ib.cancelled == []
    assert [(o.orderId, o.totalQuantity) for o in ib.modified] == [(11, 5), (12, 5)]
    assert pending_add.order.totalQuantity == 5
    assert [leg.order.totalQuantity for leg in pending_legs] == [5, 5]


async def test_close_half_cancelled_by_ib_says_the_rest_is_underprotected(
    client, ib, logs
):
    ib.hold("AAPL", 10, con_id=265598)
    bracket(ib, parent_id=10, quantity=10)
    place = ib.placeOrder
    sales = []

    def recording_place(contract, order):
        trade = place(contract, order)
        if order.orderType == "MKT":
            sales.append(trade)
        return trade

    ib.placeOrder = recording_place
    await client.close_half_position(held("AAPL", 10))

    [sale] = sales
    sale.orderStatus.filled = 2
    sale.orderStatus.status = "Cancelled"  # IB cancelled the rest
    sale.statusEvent.emit(sale)
    await asyncio.sleep(client.reject_grace * 3)

    [error] = messages(logs, LogLevel.ERROR)
    assert "AAPL" in error and "holding 8" in error and "at most 5" in error


async def test_close_half_is_not_sent_when_a_leg_fills_instead_of_cancelling(
    client, ib, logs
):
    ib.hold("AAPL", 10, con_id=265598)
    bracket(ib, parent_id=1, quantity=6)
    newer_stop, _ = bracket(ib, parent_id=10, quantity=4)
    cancel = ib.cancelOrder

    def stop_fills_first(order):
        if order is newer_stop.order:
            # The stop triggered before IB got the cancel: 4 sold, 6 held
            ib.events.append(("cancel", None, order))
            newer_stop.orderStatus.status = "Filled"
            newer_stop.orderStatus.filled = 4
        else:
            cancel(order)

    ib.cancelOrder = stop_fills_first

    await client.close_half_position(held("AAPL", 10))

    assert ib.placed == []
    assert any("AAPL" in m for m in messages(logs, LogLevel.ERROR))


async def test_close_half_sends_nothing_when_only_another_contract_matches(
    client, ib, logs
):
    # The confirmed AAPL call was stopped out; another AAPL contract of the
    # same size is still held and matches by symbol
    ib.hold("AAPL", 10, con_id=272093)
    call = held("AAPL", 10, con_id=265598, local_symbol="AAPL  261120C00150000")

    await client.close_half_position(call)

    assert ib.events == []
    assert any("AAPL" in m for m in messages(logs, LogLevel.WARNING))


async def test_close_half_sends_nothing_while_an_open_is_partly_filled(
    client, ib, logs
):
    ib.hold("AAPL", 10, con_id=265598)
    bracket(ib, parent_id=10, quantity=6)
    add = ib.resting_order(AAPL, LimitOrder("BUY", 8, 95.0, orderId=20))
    add.orderStatus.filled = 4  # its legs already protect those 4
    bracket(ib, parent_id=20, quantity=8)

    await client.close_half_position(held("AAPL", 10))

    assert ib.events == []
    assert any("AAPL" in m for m in messages(logs, LogLevel.WARNING))


async def test_close_half_sends_nothing_while_tws_placed_legs_exist(client, ib, logs):
    # The SL/TP were placed by hand in TWS: client 1 can't shrink them, and
    # selling on top of them would sell more than is held
    ib.hold("AAPL", 3, con_id=265598)
    ib.tws_order(AAPL, StopOrder("SELL", 3, 90.0))
    ib.tws_order(AAPL, LimitOrder("SELL", 3, 120.0))

    await client.close_half_position(held("AAPL", 3))

    assert ib.events == []
    [warning] = messages(logs, LogLevel.WARNING)
    assert "AAPL" in warning and "IB_CLIENT_ID=0" in warning


async def test_close_half_as_client_0_shrinks_legs_bound_from_tws(client, ib):
    client.config = IBConfig(host="127.0.0.1", client_id=0)
    ib.hold("AAPL", 10, con_id=265598)
    # Bound to client 0, manual TWS orders get negative ids; a TWS bracket's
    # SL and TP share an OCA group
    for leg in (
        StopOrder("SELL", 10, 90.0, orderId=-1, permId=501, ocaGroup="tws"),
        LimitOrder("SELL", 10, 120.0, orderId=-2, permId=502, ocaGroup="tws"),
    ):
        ib.resting_order(AAPL, leg, client_id=0)

    await client.close_half_position(held("AAPL", 10))

    assert [(o.orderId, o.totalQuantity) for o in ib.modified] == [(-1, 5), (-2, 5)]
    [(_, close)] = ib.placed
    assert (close.action, close.totalQuantity) == ("SELL", 5)


async def test_close_half_as_client_0_never_copies_an_unbound_tws_order(
    client, ib, logs
):
    # Without TWS's "Use negative numbers to bind automatic orders", a manual
    # order has no id: a modify would go out as a new order
    client.config = IBConfig(host="127.0.0.1", client_id=0)
    ib.hold("AAPL", 10, con_id=265598)
    ib.tws_order(AAPL, StopOrder("SELL", 10, 90.0), visible=True)

    await client.close_half_position(held("AAPL", 10))

    assert ib.events == []
    assert any("AAPL" in m for m in messages(logs, LogLevel.WARNING))


async def test_close_half_as_client_0_shrinks_the_newest_tws_bracket_first(
    client, ib
):
    client.config = IBConfig(host="127.0.0.1", client_id=0)
    ib.hold("AAPL", 10, con_id=265598)
    # Bound ids count down, so the newer bracket has the lower ids
    for leg in (
        StopOrder("SELL", 4, 90.0, orderId=-1, permId=501, ocaGroup="older"),
        LimitOrder("SELL", 4, 120.0, orderId=-2, permId=502, ocaGroup="older"),
        StopOrder("SELL", 6, 90.0, orderId=-3, permId=601, ocaGroup="newer"),
        LimitOrder("SELL", 6, 120.0, orderId=-4, permId=602, ocaGroup="newer"),
    ):
        ib.resting_order(AAPL, leg, client_id=0)

    await client.close_half_position(held("AAPL", 10))

    assert [(o.orderId, o.totalQuantity) for o in ib.modified] == [(-3, 1), (-4, 1)]


async def test_close_half_rejected_by_ib_is_reported_once(client, ib, logs):
    ib.hold("AAPL", 10, con_id=265598)
    place = ib.placeOrder
    sales = []

    def recording_place(contract, order):
        trade = place(contract, order)
        sales.append(trade)
        return trade

    ib.placeOrder = recording_place
    await client.close_half_position(held("AAPL", 10))

    [sale] = sales
    for status in ("Cancelled", "Inactive"):  # as IB reports a rejection
        sale.orderStatus.status = status
        sale.statusEvent.emit(sale)
    await asyncio.sleep(client.reject_grace * 3)

    assert len(messages(logs, LogLevel.ERROR)) == 1


async def test_close_half_filled_after_a_spurious_cancel_is_not_an_error(
    client, ib, logs
):
    # ib_async marks the order Cancelled on any IB error code it doesn't list
    # as a warning, although the order is still live and then fills
    ib.hold("AAPL", 10, con_id=265598)
    place = ib.placeOrder
    sales = []

    def recording_place(contract, order):
        trade = place(contract, order)
        sales.append(trade)
        return trade

    ib.placeOrder = recording_place
    await client.close_half_position(held("AAPL", 10))

    [sale] = sales
    sale.orderStatus.status = "Cancelled"
    sale.statusEvent.emit(sale)
    sale.orderStatus.filled = 5
    sale.orderStatus.status = "Filled"
    sale.statusEvent.emit(sale)
    await asyncio.sleep(client.reject_grace * 3)

    assert messages(logs, LogLevel.ERROR) == []


async def test_close_part_shrinks_the_bracket_then_sells_that_part(client, ib, logs):
    ib.hold("AAPL", 10, con_id=265598)
    bracket(ib, parent_id=10, quantity=10)

    await client.close_part_position(held("AAPL", 10), 3)

    assert [kind for kind, _, _ in ib.events] == ["modify", "modify", "place"]
    assert [o.totalQuantity for o in ib.modified] == [7, 7]
    [(_, close)] = ib.placed
    assert (close.action, close.orderType, close.totalQuantity) == ("SELL", "MKT", 3)
    assert any(m.startswith("Close 30%: SELL 3 AAPL") for m in messages(logs, LogLevel.INFO))


async def test_close_part_that_rounds_up_to_everything_closes_like_close(client, ib):
    ib.hold("AAPL", 5, con_id=265598)
    stop = ib.resting_order(AAPL, StopOrder("SELL", 5, 90.0)).order

    await client.close_part_position(held("AAPL", 5), 9)

    assert ib.cancelled == [stop]
    [(_, close)] = ib.placed
    assert (close.action, close.totalQuantity) == ("SELL", 5)


async def test_close_part_names_its_shortcut_when_it_sends_nothing(client, ib, logs):
    ib.hold("AAPL", 6, con_id=265598)

    await client.close_part_position(held("AAPL", 10), 3)

    assert ib.events == []
    assert any(
        "Close 30% not sent, press Shift+3 again" in m
        for m in messages(logs, LogLevel.WARNING)
    )
