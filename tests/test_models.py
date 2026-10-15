"""Position P&L percentage: signed like the P&L itself, for longs and shorts."""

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
