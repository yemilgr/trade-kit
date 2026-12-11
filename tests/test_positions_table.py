"""Positions table: P&L split into UNREALIZED(%) and REALIZED(%), P&L cells colored by
their own sign, selection kept across live updates."""

import pytest
from textual.widgets import DataTable

from src.models import Position

GREEN = "green"
RED = "red"
# Wide enough that the table shows every column without scrolling
SIZE = (200, 50)


def position(
    symbol,
    con_id,
    pnl,
    *,
    quantity=10,
    avg_cost=100.0,
    realized=0.0,
    closed_value=0.0,
    closed_commission=0.0,
):
    return Position(
        symbol=symbol,
        localSymbol=symbol,
        quantity=quantity,
        avg_cost=avg_cost,
        con_id=con_id,
        unrealized_pnl=pnl,
        realized_pnl=realized,
        closed_value=closed_value,
        closed_commission=closed_commission,
    )


def table(app) -> DataTable:
    return app.query_one("#positions_table", DataTable)


def cell(app, row, column) -> str:
    """A cell's text, inside the Align that centers it in its row."""
    return str(table(app).get_row_at(row)[column].renderable)


def unreal(app, row) -> str:
    return cell(app, row, 4)


def real(app, row) -> str:
    return cell(app, row, 5)


def selected_symbol(app) -> str:
    return cell(app, table(app).cursor_row, 0)


def text_line(app, row) -> int:
    """The line a row's text is drawn on: the middle of the row."""
    rows = table(app).ordered_rows
    # line 0 is the header; each row above takes its height in lines
    return 1 + sum(r.height for r in rows[:row]) + rows[row].height // 2


def rendered_cells(app, row) -> list:
    """Styled segments of a row's text line as drawn on screen, one per cell."""
    strip = table(app).render_line(text_line(app, row))
    return [s for s in strip if s.text.strip()]


def colors(app, row) -> list[str | None]:
    """Foreground color of each rendered cell in a row, as drawn on screen."""
    return [
        s.style.color.name if s.style and s.style.color else None
        for s in rendered_cells(app, row)
    ]


def bold(app, row) -> list[bool]:
    return [bool(s.style and s.style.bold) for s in rendered_cells(app, row)]


async def test_pnl_is_split_into_unrealized_and_realized_columns(app):
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        labels = [str(column.label) for column in table(app).ordered_columns]
        assert labels == [
            "SYMBOL", "QTY", "COST", "MKT VALUE", "UNREALIZED(%)", "REALIZED(%)",
            "SL", "TP",
        ]


async def test_unrealized_column_leaves_out_what_a_close_half_realized(app):
    # Open Long 10 @ 100, Close Half @ 130: 5 closed (+150 realized), 5 kept
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [position("AAPL", 1, 150.0, quantity=5, realized=150.0)]
        )
        await pilot.pause()
        assert unreal(app, 0) == "+150.00 [+30%]"


async def test_realized_column_measures_the_close_half_against_what_the_closed_part_cost(
    app,
):
    # Open Long 10 @ 100, Close Half @ 130.20 with a $1 commission: the 5
    # closed cost 500 and brought in 651 (+150 realized), 5 kept
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [
                position(
                    "AAPL", 1, 150.0, quantity=5, realized=150.0,
                    closed_value=651.0, closed_commission=1.0,
                )
            ]
        )
        await pilot.pause()
        assert real(app, 0) == "+150.00 [+30%]"


# 5 of 10 @ 100 closed: what the closed part cost is 500 in every case
@pytest.mark.parametrize(
    "quantity, realized, closed_value, shown",
    [
        (5, -50.0, 450.0, "-50.00 [-10%]"),  # Long closed @ 90
        (-5, 150.0, 350.0, "+150.00 [+30%]"),  # Short closed @ 70
        (-5, -50.0, 550.0, "-50.00 [-10%]"),  # Short closed @ 110
    ],
)
async def test_realized_percentage_is_signed_like_the_pnl(
    app, quantity, realized, closed_value, shown
):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [
                position(
                    "AAPL", 1, 0.0, quantity=quantity, realized=realized,
                    closed_value=closed_value,
                )
            ]
        )
        await pilot.pause()
        assert real(app, 0) == shown


async def test_option_pnl_percentages_are_measured_per_contract(app):
    # Open Long 4 contracts @ 2.50 (avg_cost 250 per contract), 2 closed
    # @ 3.00 (600 for 2 x 100 shares, +100 realized), 2 kept @ 3.00
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [
                position(
                    "AAPL", 1, 100.0, quantity=2, avg_cost=250.0,
                    realized=100.0, closed_value=600.0,
                )
            ]
        )
        await pilot.pause()
        assert (unreal(app, 0), real(app, 0)) == (
            "+100.00 [+20%]",
            "+100.00 [+20%]",
        )


@pytest.mark.parametrize(
    "quantity, realized, closed_value",
    [
        (10, -20.0, 0.0),  # no closing fills
        (-10, 20.0, 0.0),  # no closing fills on a Short
        (10, 150.0, 100.0),  # fills that can't account for the Realized P&L
    ],
)
async def test_realized_column_shows_only_the_amount_when_the_closed_part_is_unknown(
    app, quantity, realized, closed_value
):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [
                position(
                    "AAPL", 1, 0.0, quantity=quantity, realized=realized,
                    closed_value=closed_value,
                )
            ]
        )
        await pilot.pause()
        assert real(app, 0) == f"{realized:+,.2f}"


async def test_realized_column_shows_dashes_when_nothing_was_realized_today(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, 50.0)])
        await pilot.pause()
        assert real(app, 0) == "--"


@pytest.mark.parametrize(
    "quantity, pnl, shown",
    [
        (10, 50.0, "+50.00 [+5%]"),  # winning Long
        (-10, 50.0, "+50.00 [+5%]"),  # winning Short
        (-10, -50.0, "-50.00 [-5%]"),  # losing Short
    ],
)
async def test_unrealized_percentage_is_signed_like_the_pnl(app, quantity, pnl, shown):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, pnl, quantity=quantity)])
        await pilot.pause()
        assert unreal(app, 0) == shown


async def test_each_pnl_cell_is_colored_by_its_own_sign(app):
    # The half closed at a gain, the half kept now losing. Row 1, as the
    # cursor row draws every cell bold
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [
                position("MSFT", 1, 50.0),
                position(
                    "AAPL", 2, -50.0, quantity=5, realized=150.0,
                    closed_value=650.0,
                ),
            ]
        )
        await pilot.pause()
        assert colors(app, 1)[4:6] == [RED, GREEN]
        assert bold(app, 1) == [False] * 4 + [True, True] + [False] * 2


async def test_a_pnl_cell_at_zero_is_uncolored(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [
                position(
                    "AAPL", 1, 0.0, quantity=5, realized=-20.0,
                    closed_value=480.0,
                )
            ]
        )
        await pilot.pause()
        row = colors(app, 0)
        assert row[4] not in (GREEN, RED)
        assert row[5] == RED


async def test_selected_row_keeps_its_pnl_color(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, -50.0)])
        await pilot.pause()
        assert table(app).cursor_row == 0
        row = colors(app, 0)
        assert row[4] == RED
        assert real(app, 0) == "--" and row[5] not in (GREEN, RED)


async def test_only_the_pnl_cells_are_green_or_red(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update(
            [position("AAPL", 1, 50.0), position("MSFT", 2, -50.0)]
        )
        await pilot.pause()
        winning, losing = colors(app, 0), colors(app, 1)
        assert (winning[4], losing[4]) == (GREEN, RED)
        assert not {GREEN, RED} & set(winning[:4] + losing[:4])
        assert [real(app, 0), real(app, 1)] == ["--", "--"]
        assert not {winning[5], losing[5]} & {GREEN, RED}


async def test_break_even_row_is_uncolored_and_unsigned(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, 0.0)])
        await pilot.pause()
        assert not {GREEN, RED} & set(colors(app, 0))
        assert (unreal(app, 0), real(app, 0)) == ("0.00 [0%]", "--")


async def test_pnl_cell_turns_red_when_its_position_starts_losing(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, 50.0)])
        await pilot.pause()
        app.on_positions_update([position("AAPL", 1, -50.0)])
        await pilot.pause()
        row = colors(app, 0)
        assert row[4] == RED
        assert (unreal(app, 0), real(app, 0)) == ("-50.00 [-5%]", "--")
        assert row[5] not in (GREEN, RED)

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


async def test_rows_take_three_lines_with_the_text_centered(app):
    async with app.run_test(size=SIZE) as pilot:
        app.on_positions_update([position("AAPL", 1, 50.0), position("MSFT", 2, 50.0)])
        await pilot.pause()
        assert [row.height for row in table(app).ordered_rows] == [3, 3]
        lines = [table(app).render_line(y).text.strip() for y in (1, 2, 3)]
        assert lines[0] == lines[2] == ""  # above and below AAPL
        assert lines[1].startswith("AAPL")
        app.on_positions_update([position("AAPL", 1, 60.0), position("MSFT", 2, 60.0)])
        await pilot.pause()  # a live tick updates in place: rows keep their height
        assert [row.height for row in table(app).ordered_rows] == [3, 3]
        assert "+60.00" in table(app).render_line(2).text


BLUE = "#5fafff"
LILAC = "#b48cff"


# Row 0 is the selected one, row 1 isn't
@pytest.mark.parametrize("row", [0, 1])
@pytest.mark.parametrize(
    "right, quantity, color",
    [
        ("", 10, BLUE),  # Long stock
        ("", -10, LILAC),  # Short stock
        ("C", 2, BLUE),  # bought call
        ("P", 2, LILAC),  # bought put
        ("C", -2, LILAC),  # sold call
        ("P", -2, BLUE),  # sold put
    ],
)
async def test_symbol_is_colored_by_market_direction(app, row, right, quantity, color):
    async with app.run_test(size=SIZE) as pilot:
        positions = [position("AAPL", i, 0.0, quantity=quantity) for i in (1, 2)]
        for pos in positions:
            pos.right = right
        app.on_positions_update(positions)
        await pilot.pause()
        assert colors(app, row)[0] == color
