"""Position: the Close Half quantity.

The P&L percentages are tested through the positions table
(tests/test_positions_table.py).
"""

from src.models import Position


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
