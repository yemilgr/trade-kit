"""The positions and orders tables take the whole width of their panels."""

import pytest
from textual.widgets import DataTable

from src.models import Order, OrderSide, Position

TABLES = ["#positions_table", "#orders_table"]


def position(con_id, pnl=50.0):
    return Position(
        symbol="AAPL",
        localSymbol="AAPL",
        quantity=10,
        avg_cost=100.0,
        con_id=con_id,
        unrealized_pnl=pnl,
    )


def order(order_id):
    return Order(
        order_id=order_id,
        symbol="AAPL",
        side=OrderSide.BUY,
        quantity=10,
        order_type="LMT",
        limit_price=100.0,
        tif="GTC",
        status="Submitted",
    )


def widths(app, selector) -> tuple[int, int]:
    """(width the columns take, width the table has for them)"""
    table = app.query_one(selector, DataTable)
    taken = sum(c.get_render_width(table) for c in table.ordered_columns)
    return taken, table.scrollable_content_region.width


def assert_full_width(app):
    for selector in TABLES:
        taken, available = widths(app, selector)
        assert taken == available > 0, selector
        assert app.query_one(selector, DataTable).max_scroll_x == 0, selector


def fill(app, count):
    app.on_positions_update([position(i) for i in range(count)])
    app.on_orders_update([order(i) for i in range(count)])


@pytest.mark.parametrize("count", [0, 2, 60])  # 60: with a vertical scrollbar
async def test_columns_fill_the_table(app, count):
    async with app.run_test(size=(200, 50)) as pilot:
        fill(app, count)
        await pilot.pause()
        assert_full_width(app)


async def test_columns_follow_a_terminal_resize_and_maximize(app):
    async with app.run_test(size=(200, 50)) as pilot:
        fill(app, 2)
        await pilot.pause()
        for size in [(240, 50), (180, 40)]:
            await pilot.resize_terminal(*size)
            await pilot.pause()
            assert_full_width(app)
        await pilot.press("m")
        await pilot.pause()
        taken, available = widths(app, "#positions_table")
        assert taken == available > 150
        await pilot.press("m")
        await pilot.pause()
        assert_full_width(app)


async def test_columns_still_fill_the_table_after_live_updates(app):
    async with app.run_test(size=(200, 50)) as pilot:
        fill(app, 2)
        await pilot.pause()
        app.on_positions_update([position(0, 123456.0), position(1)])  # in place
        await pilot.pause()
        assert_full_width(app)
        app.on_positions_update([position(1)])  # rebuilt
        await pilot.pause()
        assert_full_width(app)


async def test_a_narrow_terminal_scrolls_instead_of_clipping_columns(app):
    async with app.run_test(size=(60, 40)) as pilot:
        fill(app, 2)
        await pilot.pause()
        for selector in TABLES:
            table = app.query_one(selector, DataTable)
            assert all(c.auto_width for c in table.ordered_columns), selector
            assert table.max_scroll_x > 0, selector
