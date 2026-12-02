"""m maximizes the positions table: the status and account bars stay, orders,
log and signals hide; m again or Escape restores it."""

from app import ConfirmClosePositionScreen
from src.models import Position

AAPL_LONG_5 = Position(
    symbol="AAPL", localSymbol="AAPL", quantity=5, avg_cost=100.0, con_id=1
)
MSFT_LONG_5 = Position(
    symbol="MSFT", localSymbol="MSFT", quantity=5, avg_cost=400.0, con_id=2
)
SECTIONS = (
    "#statusbar",
    "#account_bar",
    "#positions_panel",
    "#orders_panel",
    "#log_panel",
)
SHOWN_WHILE_MAXIMIZED = {"#statusbar", "#account_bar", "#positions_panel"}


def shown(app) -> set[str]:
    return {s for s in SECTIONS if app.query_one(s).is_on_screen}


def top_to_bottom(app) -> list[str]:
    return sorted(shown(app), key=lambda s: app.query_one(s).region.y)


def footer_label(app) -> str:
    [m] = [key for key in app.query("FooterKey") if key.key == "m"]
    return m.description


async def test_m_maximizes_the_positions_table_keeping_the_account_bar(app):
    async with app.run_test() as pilot:
        assert shown(app) == set(SECTIONS)
        await pilot.press("m")
        await pilot.pause()
        assert shown(app) == SHOWN_WHILE_MAXIMIZED
        assert top_to_bottom(app) == ["#statusbar", "#account_bar", "#positions_panel"]
        panel = app.query_one("#positions_panel")
        assert panel.region.width == app.screen.size.width


async def test_activity_log_fills_the_right_column_without_a_signals_panel(app):
    async with app.run_test() as pilot:
        await pilot.pause()
        assert not app.query("#signals_panel")
        log = app.query_one("#log_panel")
        assert log.region.height == app.query_one("#right_col").region.height


async def test_the_signal_feed_is_not_started(app, monkeypatch):
    started = []
    monkeypatch.setattr(app, "start_signal_feed", lambda: started.append(True))
    async with app.run_test() as pilot:
        await pilot.pause()
        assert started == []


async def test_m_again_restores_the_full_dashboard(app):
    async with app.run_test() as pilot:
        await pilot.press("m")
        await pilot.press("m")
        await pilot.pause()
        assert shown(app) == set(SECTIONS)


async def test_escape_restores_the_full_dashboard(app):
    async with app.run_test() as pilot:
        await pilot.press("m")
        await pilot.press("escape")
        await pilot.pause()
        assert shown(app) == set(SECTIONS)


async def test_x_asks_to_confirm_from_the_maximized_table_and_cancel_returns_to_it(app):
    async with app.run_test() as pilot:
        app.on_positions_update([AAPL_LONG_5])
        await pilot.press("m")
        await pilot.press("x")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmClosePositionScreen)
        await pilot.press("escape")  # cancels the dialog, not the maximized view
        await pilot.pause()
        assert shown(app) == SHOWN_WHILE_MAXIMIZED


async def test_arrows_move_the_maximized_table_even_after_tabbing_away(app):
    async with app.run_test() as pilot:
        app.on_positions_update([AAPL_LONG_5, MSFT_LONG_5])
        await pilot.press("tab")  # focus to the orders table
        await pilot.press("m")
        await pilot.press("down")
        await pilot.pause()
        assert app.selected_position() == MSFT_LONG_5


async def test_footer_offers_restore_while_maximized(app):
    async with app.run_test() as pilot:
        await pilot.pause()
        assert footer_label(app) == "Maximize"
        await pilot.press("m")
        await pilot.pause()
        assert footer_label(app) == "Restore"
        await pilot.press("escape")
        await pilot.pause()
        assert footer_label(app) == "Maximize"
