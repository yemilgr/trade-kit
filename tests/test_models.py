"""Position: P&L percentage signed like the P&L, and the Close Half quantity."""

from src.models import Position


def position(quantity, avg_cost, pnl):
    return Position(
        symbol="AAPL",
        localSymbol="AAPL",
        quantity=quantity,
        avg_cost=avg_cost,
        unrealized_pnl=pnl,
    )


def test_winning_long_shows_positive_percentage():
    assert position(10, 100.0, 50.0).total_pnl_percentage() == 5.0


def test_winning_short_shows_positive_percentage():
    assert position(-10, 100.0, 50.0).total_pnl_percentage() == 5.0


def test_losing_short_shows_negative_percentage():
    assert position(-10, 100.0, -50.0).total_pnl_percentage() == -5.0


def test_half_quantity_rounds_up_so_a_single_unit_closes_fully():
    halves = {q: position(q, 100.0, 0.0).half_quantity() for q in (4, 5, 1, -5)}
    assert halves == {4: 2, 5: 3, 1: 1, -5: 3}
