"""Positions table: rows colored by P&L, selection kept across live updates."""

from textual.widgets import DataTable

from src.models import Position

GREEN = "#00ff00"
RED = "red"
# Wide enough that the table shows every column without scrolling
SIZE = (200, 50)


def position(symbol, con_id, pnl):
    return Position(
        symbol=symbol,
        localSymbol=symbol,
        quantity=10,
        avg_cost=100.0,
        con_id=con_id,
        unrealized_pnl=pnl,
    )


def table(app) -> DataTable:
    return app.query_one("#positions_table", DataTable)


def selected_symbol(app) -> str:
    return str(table(app).get_row_at(table(app).cursor_row)[0])


def colors(app, row) -> list[str | None]:
    """Foreground color of each rendered cell in a row, as drawn on screen."""
    strip = table(app).render_line(row + 1)  # line 0 is the header
    return [
        s.style.color.name if s.style and s.style.color else None
        for s in strip
        if s.text.strip()
    ]


async def test_selected_row_keeps_its_pnl_color(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, -50.0)])
        await pilot.pause()
        assert table(app).cursor_row == 0
        assert colors(app, 0)[-2:] == [RED, RED]


async def test_winning_row_is_green_and_losing_row_is_red(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [position("AAPL", 1, 50.0), position("MSFT", 2, -50.0)]
        )
        await pilot.pause()
        assert colors(app, 0) == [GREEN] * 7
        assert colors(app, 1) == [RED] * 7


async def test_break_even_row_is_uncolored_and_unsigned(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, 0.0)])
        await pilot.pause()
        assert not {GREEN, RED} & set(colors(app, 0))
        pnl, pnl_pct = table(app).get_row_at(0)[-2:]
        assert (str(pnl), str(pnl_pct)) == ("0.00", "0.00%")


async def test_row_turns_red_when_its_position_starts_losing(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, 50.0)])
        await pilot.pause()
        app.on_positions_update([position("AAPL", 1, -50.0)])
        await pilot.pause()
        assert colors(app, 0) == [RED] * 7
        assert str(table(app).get_row_at(0)[-2]) == "-50.00"

async def test_selection_survives_a_positions_update(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [position("AAPL", 1, 50.0), position("MSFT", 2, -50.0)]
        )
        table(app).move_cursor(row=1)
        await pilot.pause()
        app.on_positions_update(
            [position("AAPL", 1, 60.0), position("MSFT", 2, -40.0)]
        )
        await pilot.pause()
        assert table(app).cursor_row == 1


async def test_selection_moves_to_the_next_row_when_its_position_closes(app):
    async with app.run_test(size=SIZE) as pilot:
        aapl = position("AAPL", 1, 50.0)
        msft = position("MSFT", 2, 50.0)
        tsla = position("TSLA", 3, 50.0)
        app.on_positions_update([aapl, msft, tsla])
        table(app).move_cursor(row=1)
        await pilot.pause()
        app.on_positions_update([aapl, tsla])
        await pilot.pause()
        assert table(app).cursor_row == 1


async def test_selection_follows_its_position_when_a_row_above_closes(app):
    async with app.run_test(size=SIZE) as pilot:
        aapl = position("AAPL", 1, 50.0)
        msft = position("MSFT", 2, 50.0)
        tsla = position("TSLA", 3, 50.0)
        app.on_positions_update([aapl, msft, tsla])
        table(app).move_cursor(row=2)
        await pilot.pause()
        app.on_positions_update([msft, tsla])
        await pilot.pause()
        assert selected_symbol(app) == "TSLA"


async def test_selection_falls_back_to_the_last_row_when_the_last_position_closes(app):
    async with app.run_test(size=SIZE) as pilot:
        aapl = position("AAPL", 1, 50.0)
        msft = position("MSFT", 2, 50.0)
        tsla = position("TSLA", 3, 50.0)
        app.on_positions_update([aapl, msft, tsla])
        table(app).move_cursor(row=2)
        await pilot.pause()
        app.on_positions_update([aapl, msft])
        await pilot.pause()
        assert selected_symbol(app) == "MSFT"

async def test_scroll_stays_put_when_a_position_closes(app):
    async with app.run_test(size=SIZE) as pilot:
        positions = [position(f"S{i}", i, 50.0) for i in range(60)]
        app.on_positions_update(positions)
        table(app).move_cursor(row=40)
        await pilot.pause()
        table(app).move_cursor(row=35)  # back up: the view doesn't scroll
        await pilot.pause()
        scroll_y = table(app).scroll_y
        assert scroll_y > 0
        app.on_positions_update(positions[:-1])
        await pilot.pause()
        assert (table(app).cursor_row, table(app).scroll_y) == (35, scroll_y)


async def test_scroll_stays_put_with_the_selection_out_of_view(app):
    async with app.run_test(size=SIZE) as pilot:
        positions = [position(f"S{i}", i, 50.0) for i in range(60)]
        app.on_positions_update(positions)
        table(app).move_cursor(row=3)
        await pilot.pause()
        table(app).scroll_to(y=30, animate=False)  # mouse wheel, cursor stays
        await pilot.pause()
        app.on_positions_update([position(f"S{i}", i, 60.0) for i in range(60)])
        await pilot.pause()
        assert (table(app).cursor_row, table(app).scroll_y) == (3, 30)
