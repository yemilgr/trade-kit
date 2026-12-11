"""Open orders panel: one row per working order; x / space cancel it."""

from ib_async import LimitOrder, MarketOrder, Stock, StopOrder
from textual.widgets import DataTable

from app import ConfirmClosePositionScreen
from src.models import Order, OrderSide, Position

AAPL = Stock("AAPL", "SMART", "USD", conId=265598, localSymbol="AAPL")


def order(order_id, **overrides) -> Order:
    fields = dict(
        symbol="AAPL",
        side=OrderSide.BUY,
        quantity=10,
        order_type="LMT",
        order_id=order_id,
        status="Submitted",
        limit_price=100.0,
        tif="GTC",
    )
    fields.update(overrides)
    return Order(**fields)


def cells(app) -> list[list[str]]:
    table = app.query_one("#orders_table", DataTable)
    return [[str(c) for c in table.get_row_at(i)] for i in range(table.row_count)]


async def test_shows_symbol_side_qty_type_price_tif_status(app):
    async with app.run_test():
        app.on_orders_update([order(1)])
        table = app.query_one("#orders_table", DataTable)
        assert [str(c.label) for c in table.ordered_columns] == [
            "SYMBOL", "SIDE", "QTY", "TYPE", "PRICE", "TIF", "STATUS",
        ]
        assert cells(app) == [["AAPL", "BUY", "10", "LMT", "100.00", "GTC", "Submitted"]]


async def test_market_shows_no_price_and_stop_shows_its_stop_price():
    assert order(1, order_type="MKT", limit_price=None).display_price == "--"
    assert order(2, order_type="STP", limit_price=None, stop_price=90.0).display_price == "90.00"


async def test_status_change_updates_the_row_and_done_orders_leave(app):
    async with app.run_test():
        app.on_orders_update([order(1, status="PreSubmitted")])
        app.on_orders_update([order(1, status="Submitted")])
        assert cells(app)[0][-1] == "Submitted" and len(cells(app)) == 1
        app.on_orders_update([])
        assert cells(app) == []


async def test_client_snapshot_lists_only_working_orders(client, ib):
    ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0, tif="GTC"))
    done = ib.resting_order(AAPL, MarketOrder("BUY", 1))
    done.orderStatus.status = "Filled"
    seen = []
    client.on_orders_update = seen.append
    client._on_order_status(done)
    assert [(o.order_type, o.limit_price, o.tif) for o in seen[-1]] == [
        ("LMT", 100.0, "GTC")
    ]


async def test_x_and_space_cancel_the_selected_order_from_the_orders_table(app):
    cancelled = []

    async def cancel_order(selected):
        cancelled.append(selected.order_id)

    app.client.cancel_order = cancel_order
    async with app.run_test() as pilot:
        app.on_orders_update([order(7), order(8)])
        app.query_one("#orders_table", DataTable).focus()
        await pilot.press("x")
        await pilot.pause()
        await pilot.press("space")
        await pilot.pause()
        assert cancelled == [7, 7]


async def test_x_still_closes_the_position_from_the_positions_table(app):
    app.client.cancel_order = lambda order_id: None
    async with app.run_test() as pilot:
        app.on_positions_update(
            [Position(symbol="AAPL", localSymbol="AAPL", quantity=5, avg_cost=1.0, con_id=1)]
        )
        app.on_orders_update([order(7)])
        app.query_one("#positions_table", DataTable).focus()
        await pilot.press("x")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmClosePositionScreen)


def marks(client) -> list[tuple[str, str, str]]:
    return [(o.order_type, o.tree, o.leg) for o in client.active_orders()]


def child(order, parent):
    order.parentId = parent.order.orderId
    return order


async def test_legs_of_a_filled_open_are_marked_stop_first(client, ib):
    ib.resting_order(AAPL, LimitOrder("SELL", 10, 120.0, parentId=5))
    ib.resting_order(AAPL, StopOrder("SELL", 10, 90.0, parentId=5))
    assert marks(client) == [("STP", "├", "SL"), ("LMT", "└", "TP")]


async def test_a_working_open_heads_its_bracket_unmarked(client, ib):
    parent = ib.resting_order(AAPL, LimitOrder("BUY", 10, 100.0))
    ib.resting_order(AAPL, child(StopOrder("SELL", 10, 90.0), parent))
    ib.resting_order(AAPL, child(LimitOrder("SELL", 10, 120.0), parent))
    assert marks(client) == [("LMT", "", ""), ("STP", "├", "SL"), ("LMT", "└", "TP")]


async def test_an_oca_pair_is_a_bracket_and_a_lone_order_is_not(client, ib):
    ib.resting_order(AAPL, StopOrder("SELL", 10, 90.0, ocaGroup="tk-1"))
    ib.resting_order(AAPL, LimitOrder("SELL", 10, 120.0, ocaGroup="tk-1"))
    ib.resting_order(AAPL, StopOrder("SELL", 5, 80.0))
    assert marks(client) == [
        ("STP", "├", "SL"),
        ("LMT", "└", "TP"),
        ("STP", "", ""),
    ]


async def test_interleaved_brackets_are_listed_together(client, ib):
    for group, price in (("a", 90.0), ("b", 80.0)):
        ib.resting_order(AAPL, StopOrder("SELL", 1, price, ocaGroup=group))
    for group, price in (("a", 120.0), ("b", 130.0)):
        ib.resting_order(AAPL, LimitOrder("SELL", 1, price, ocaGroup=group))
    assert [o.stop_price or o.limit_price for o in client.active_orders()] == [
        90.0, 120.0, 80.0, 130.0,
    ]


async def test_unbound_tws_bracket_shows_both_rows_with_its_marks(app):
    stop = order(0, perm_id=11, order_type="STP", tree="├", leg="SL")
    target = order(0, perm_id=12, tree="└", leg="TP")
    async with app.run_test():
        app.on_orders_update([stop, target])
        assert [row[0] for row in cells(app)] == ["├ ◂ AAPL", "└ ◂ AAPL"]
        table = app.query_one("#orders_table", DataTable)
        colors = [str(table.get_row_at(i)[0].spans[0].style) for i in range(2)]
        assert colors == ["red", "green"]


async def test_refresh_lists_other_clients_orders_until_ib_drops_them(client, ib):
    trade = ib.resting_order(AAPL, StopOrder("SELL", 1, 90.0, permId=77), client_id=0)
    seen = []
    client.on_orders_update = seen.append
    await client.refresh_orders()
    assert [o.stop_price for o in seen[-1]] == [90.0]

    # Cancelled elsewhere: IB just stops listing it, with no status update
    async def nothing_open():
        return []

    ib.reqAllOpenOrdersAsync = nothing_open
    await client.refresh_orders()
    assert seen[-1] == []
