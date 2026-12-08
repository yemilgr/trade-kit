"""Closing from the positions table: x confirms all of it, h half rounded up."""

from dataclasses import replace

import pytest
from textual.widgets import Label, Static

from app import ConfirmClosePositionScreen
from src.models import Position

AAPL_LONG_5 = Position(
    symbol="AAPL", localSymbol="AAPL", quantity=5, avg_cost=100.0, con_id=1
)


def dialog_lines(app) -> list[str]:
    screen = app.screen
    assert isinstance(screen, ConfirmClosePositionScreen)
    title = str(screen.query_one("#close_pos_title", Static).content)
    return [title, *(str(label.content) for label in screen.query(Label))]


async def test_x_asks_to_confirm_selling_all_of_it(app):
    async with app.run_test() as pilot:
        app.on_positions_update([AAPL_LONG_5])
        await pilot.press("x")
        await pilot.pause()
        lines = dialog_lines(app)
        assert "-- CLOSE POSITION --" in lines
        assert "ACTION:   SELL 5 @ MKT" in lines


async def test_h_asks_to_confirm_selling_half_rounded_up(app):
    async with app.run_test() as pilot:
        app.on_positions_update([AAPL_LONG_5])
        await pilot.press("h")
        await pilot.pause()
        lines = dialog_lines(app)
        assert "-- CLOSE HALF --" in lines
        assert "POSITION: LONG 5" in lines
        assert "ACTION:   SELL 3 @ MKT" in lines


async def test_confirming_h_sends_close_half_for_the_selected_position(app):
    halved = []

    async def close_half_position(position):
        halved.append(position)

    app.client.close_half_position = close_half_position
    async with app.run_test() as pilot:
        app.on_positions_update([AAPL_LONG_5])
        await pilot.press("h")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert halved == [AAPL_LONG_5]


@pytest.mark.parametrize(
    "key, tenths, quantity",
    [
        ("exclamation_mark", 1, 1),
        ("at", 2, 2),
        ("number_sign", 3, 3),
        ("dollar_sign", 4, 4),
        ("percent_sign", 5, 5),
        ("circumflex_accent", 6, 6),
        ("ampersand", 7, 7),
        ("asterisk", 8, 8),
        ("left_parenthesis", 9, 9),
    ],
)
async def test_shift_number_confirms_and_closes_that_many_tenths(
    app, key, tenths, quantity
):
    closed = []

    async def close_part_position(position, tenths):
        closed.append((position, tenths))

    app.client.close_part_position = close_part_position
    long_10 = replace(AAPL_LONG_5, quantity=10)
    async with app.run_test() as pilot:
        app.on_positions_update([long_10])
        await pilot.press(key)
        await pilot.pause()
        lines = dialog_lines(app)
        assert f"-- CLOSE {tenths * 10}% --" in lines
        assert f"ACTION:   SELL {quantity} @ MKT" in lines
        await pilot.press("enter")
        await pilot.pause()
        assert closed == [(long_10, tenths)]


async def test_shift_number_does_nothing_from_the_orders_table(app):
    async with app.run_test() as pilot:
        app.on_positions_update([AAPL_LONG_5])
        app.query_one("#orders_table").focus()
        await pilot.press("number_sign")
        await pilot.pause()
        assert not isinstance(app.screen, ConfirmClosePositionScreen)
