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

    async def cancel_order(order_id):
        cancelled.append(order_id)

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
