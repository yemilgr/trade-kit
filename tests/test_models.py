"""Position: the Close Part and Close Half quantities.

The P&L percentages are tested through the positions table
(tests/test_positions_table.py).
"""

import pytest

from src.models import Position, display_symbol


def position(quantity):
    return Position(
        symbol="AAPL",
        localSymbol="AAPL",
        quantity=quantity,
        avg_cost=100.0,
    )


def test_half_quantity_rounds_up_so_a_single_unit_closes_fully():
    halves = {q: position(q).half_quantity() for q in (4, 5, 1, -5)}
    assert halves == {4: 2, 5: 3, 1: 1, -5: 3}


@pytest.mark.parametrize(
    "quantity, tenths, closed",
    [(10, 3, 3), (5, 1, 1), (5, 3, 2), (5, 9, 5), (3, 9, 3), (1, 1, 1), (-10, 7, 7)],
)
def test_part_quantity_rounds_up(quantity, tenths, closed):
    assert position(quantity).part_quantity(tenths) == closed


@pytest.mark.parametrize(
    "local_symbol, shown",
    [
        ("QQQ   261130C00658000", "QQQ 30 Nov 26 658 C"),
        ("SPXW  261204P06012500", "SPXW 04 Dec 26 6012.5 P"),
        ("AAPL", "AAPL"),
        ("BRK B", "BRK B"),
    ],
)
def test_option_local_symbols_are_shown_readable(local_symbol, shown):
    assert display_symbol(local_symbol) == shown
