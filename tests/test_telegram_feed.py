"""TelegramFeed turns Watched Chat messages into Signals.

Driven through `handle_message` with a fake classifier and notifier; Telethon
and TypeSafe are never touched.
"""

import asyncio
import logging
from pathlib import Path

import anyio
import pytest

from conftest import messages
from src.models import LogLevel, SignalAction, SignalFeedStatus
from src.notifier import NotificationError
from src.signal_classifier import Classification, ClassificationError
from src.telegram_config import TelegramConfig
from src.telegram_feed import TelegramFeed, _LogBridge, use_lazy_tasks



class FakeClassifier:
    def __init__(self, result=None, error=None):
        self.result = result or Classification(action=None, probability=0.9)
        self.error = error
        self.texts: list[str] = []

    async def classify(self, text):
        self.texts.append(text)
        if self.error:
            raise self.error
        return self.result

    async def aclose(self):
        pass


class FakeNotifier:
    def __init__(self, error=None):
        self.error = error
        self.notified = []

    async def notify(self, signal):
        self.notified.append(signal)
        if self.error:
            raise self.error


def make_config(**overrides) -> TelegramConfig:
    values = dict(
        api_id=1,
        api_hash="hash",
        session=Path("/tmp/test.session"),
        chats=[-100123],
        action_threshold=0.7,
        desktop_notify=False,
    )
    values.update(overrides)
    return TelegramConfig(**values)


@pytest.fixture(autouse=True)
def debug_logs(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")


def make_feed(logs, classifier=None, notifier=None):
    feed = TelegramFeed(
        make_config(),
        classifier=classifier or FakeClassifier(),
        notifier=notifier or FakeNotifier(),
    )
    feed.on_log = logs.append
    feed.signals = []
    feed.on_signal = feed.signals.append
    return feed


OPEN_OPTIONS = Classification(
    action=SignalAction.OPEN, probability=0.93, instrument="options", instrument_confidence=0.88
)


async def test_trade_message_becomes_signal_shown_and_notified(logs):
    notifier = FakeNotifier()
    feed = make_feed(logs, FakeClassifier(OPEN_OPTIONS), notifier)

    signal = await feed.handle_message("QQQ 744P a 1.1 Grado: C", "VIP", "juan")

    assert signal.action is SignalAction.OPEN
    assert signal.instrument == "options"
    assert (signal.chat_title, signal.sender_name) == ("VIP", "juan")
    assert feed.signals == [signal]
    assert notifier.notified == [signal]
    assert any("SIGNAL OPEN options" in m for m in messages(logs, LogLevel.INFO))


async def test_other_is_logged_at_debug_only(logs):
    notifier = FakeNotifier()
    feed = make_feed(logs, FakeClassifier(), notifier)

    assert await feed.handle_message("moved stop to BE", "VIP", "juan") is None

    assert feed.signals == []
    assert notifier.notified == []
    assert any("-> other" in m for m in messages(logs, LogLevel.DEBUG))
    assert messages(logs, LogLevel.INFO) == []


@pytest.mark.parametrize("text", [None, "", "x" * 101])
async def test_empty_or_long_messages_are_not_classified(logs, text):
    classifier = FakeClassifier(OPEN_OPTIONS)
    feed = make_feed(logs, classifier)

    assert await feed.handle_message(text, "VIP", "juan") is None

    assert classifier.texts == []
    assert feed.signals == []


async def test_classification_failure_is_a_warning(logs):
    feed = make_feed(logs, FakeClassifier(error=ClassificationError("timeout")))

    assert await feed.handle_message("long TSLA", "VIP", "juan") is None

    assert feed.signals == []
    assert any("classification failed: timeout" in m for m in messages(logs, LogLevel.WARNING))


async def test_notification_failure_still_shows_signal(logs):
    feed = make_feed(
        logs, FakeClassifier(OPEN_OPTIONS), FakeNotifier(error=NotificationError("denied"))
    )

    signal = await feed.handle_message("long TSLA", "VIP", "juan")

    assert feed.signals == [signal]
    assert any("Notification failed: denied" in m for m in messages(logs, LogLevel.WARNING))


@pytest.mark.parametrize(
    "overrides, reason",
    [
        (dict(api_id=None), "TG_API_ID"),
        (dict(chats=[]), "TG_CHATS is empty"),
    ],
)
async def test_feed_is_disabled_without_config(logs, monkeypatch, overrides, reason):
    monkeypatch.setenv("TYPESAFE_API_KEY", "key")
    feed = TelegramFeed(make_config(**overrides), FakeClassifier(), FakeNotifier())
    feed.on_log = logs.append
    statuses = []
    feed.on_status = statuses.append

    await feed.start()

    assert statuses == [SignalFeedStatus.DISABLED]
    assert any(reason in m for m in messages(logs, LogLevel.WARNING))


async def test_feed_is_disabled_without_typesafe_key(logs, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    feed = TelegramFeed(make_config(), FakeClassifier(), FakeNotifier())
    feed.on_log = logs.append

    await feed.start()

    assert feed.status is SignalFeedStatus.DISABLED
    assert any("TYPESAFE_API_KEY" in m for m in messages(logs, LogLevel.WARNING))


def test_chats_parse_ids_and_usernames(monkeypatch):
    monkeypatch.setenv("TG_CHATS", "-1001234, somegroup ,")
    assert TelegramConfig.from_env().chats == [-1001234, "somegroup"]


class TelethonLikeSender:
    connected = False

    async def recv_loop(self):
        return self.connected

    def connect(self, loop):
        # Telethon's MTProtoSender spawns its loops, then flags itself connected.
        task = loop.create_task(self.recv_loop())
        self.connected = True
        return task


@pytest.fixture
async def textual_eager_loop():
    # Textual's App.run_async() installs asyncio.eager_task_factory; run_test()
    # doesn't, so headless app tests never exercise it.
    loop = asyncio.get_running_loop()
    loop.set_task_factory(asyncio.eager_task_factory)
    yield loop
    loop.set_task_factory(None)


async def test_telethon_connects_on_textual_loop(textual_eager_loop):
    # Eager tasks: Telethon's send/recv loops would see "not connected", exit
    # at once, and connect() would hang (panel stuck CONNECTING).
    use_lazy_tasks(textual_eager_loop)
    assert await TelethonLikeSender().connect(textual_eager_loop) is True


async def test_anyio_task_groups_work_on_textual_loop(textual_eager_loop):
    # The TypeSafe SDK (httpx2) runs on anyio task groups. A wrapped eager
    # factory makes them fail with "Attempted to exit a cancel scope that
    # isn't the current task's current cancel scope" on every classification.
    async def child():
        with anyio.CancelScope():
            await asyncio.sleep(0)

    use_lazy_tasks(textual_eager_loop)
    async with anyio.create_task_group() as tg:
        tg.start_soon(child)


def test_telethon_handler_crash_is_logged_with_its_exception(logs):
    feed = make_feed(logs)
    telethon_log = logging.getLogger("telethon.test")
    bridge = _LogBridge(feed)
    telethon_log.addHandler(bridge)
    try:
        try:
            raise RuntimeError("cancel scope mismatch")
        except RuntimeError:
            telethon_log.exception("Unhandled exception on %s", "_on_new_message")
    finally:
        telethon_log.removeHandler(bridge)

    assert messages(logs, LogLevel.ERROR) == [
        "Telegram: Unhandled exception on _on_new_message: RuntimeError: cancel scope mismatch"
    ]
