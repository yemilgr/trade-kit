"""Activity log panel: newest first, capped at max_logs."""

from datetime import datetime

import pytest
from textual.containers import ScrollableContainer
from textual.widgets import Static

from app import TradingApp
from src.models import LogLevel, LogMessage


@pytest.fixture
def app(monkeypatch):
    # Keep on_mount from probing IB ports or starting Telegram
    monkeypatch.setattr(TradingApp, "connect_to_ib", lambda self: None)
    monkeypatch.setattr(TradingApp, "start_signal_feed", lambda self: None)
    return TradingApp()


def log(app, message, level=LogLevel.INFO):
    app.on_log(LogMessage(timestamp=datetime.now(), level=level, message=message))


def shown(app) -> list[str]:
    return str(app.query_one("#logs_content", Static).content).splitlines()


async def test_newest_log_is_shown_first(app):
    async with app.run_test():
        app.action_clear_logs()
        log(app, "first")
        log(app, "second", LogLevel.WARNING)
        assert [line[9:] for line in shown(app)] == ["WARN second", "INFO first"]


async def test_oldest_logs_drop_past_the_cap(app):
    async with app.run_test():
        app.action_clear_logs()
        for i in range(app.max_logs + 1):
            log(app, f"msg {i}")
        lines = shown(app)
        assert len(lines) == app.max_logs
        assert lines[0].endswith(f"msg {app.max_logs}")
        assert lines[-1].endswith("msg 1")


async def test_markup_in_messages_is_shown_verbatim(app):
    async with app.run_test():
        app.action_clear_logs()
        log(app, "[bold]AAPL[/bold] rejected")
        assert shown(app)[0].endswith("INFO [bold]AAPL[/bold] rejected")


async def test_clear_scrolls_back_to_top(app):
    async with app.run_test() as pilot:
        for i in range(app.max_logs):
            log(app, f"msg {i}")
        await pilot.pause()
        scroll = app.query_one("#logs_scroll", ScrollableContainer)
        scroll.scroll_end(animate=False)
        await pilot.pause()
        assert scroll.scroll_y > 0
        await pilot.press("l")
        await pilot.pause()
        assert shown(app) == []
        assert scroll.scroll_y == 0
