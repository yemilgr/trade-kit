"""Telegram Signal feed: reads Watched Chats in real time and reports Signals.

Uses Telethon with the trader's own user account (MTProto). Each short text
message is classified (see signal_classifier.py); trade announcements become
Signals, reported through `on_signal` and shown as a desktop toast. Ported
from tradeul-feed-reader's listener.py.

Set the three callback attributes (`on_log`, `on_signal`, `on_status`) before
calling `start()`. Logging in happens outside the TUI (`login()`), because
Telegram asks for the phone number and code on the terminal.
"""

import asyncio
import logging
from datetime import datetime
from typing import Callable, Optional

from telethon import TelegramClient, events

from .ib_config import IBConfig
from .models import LogLevel, LogLevelValue, LogMessage, Signal, SignalFeedStatus
from .notifier import DesktopNotifier, NotificationError
from .signal_classifier import ClassificationError, SignalClassifier
from .telegram_config import TelegramConfig

# Longer messages are commentary, not trade announcements: not worth classifying.
MAX_TEXT_LENGTH = 100


def use_lazy_tasks(loop: asyncio.AbstractEventLoop) -> None:
    """Switch the loop back to plain (lazy) tasks; Textual's eager ones break the feed.

    Textual's App.run_async() installs asyncio.eager_task_factory, a speed-up
    that Textual itself doesn't need (run_test() never uses it). Two of the
    feed's libraries break under it:

    - Telethon spawns its send/recv loops *before* flagging itself connected;
      run eagerly they see "not connected", exit at once, and connect() waits
      forever.
    - anyio (under the TypeSafe SDK's httpx2) only copes with the stock eager
      factory, which it recognises and bypasses; any other eager factory
      fails every request with "Attempted to exit a cancel scope that isn't
      the current task's current cancel scope".

    So the factory is reset for the whole loop rather than wrapped.
    """
    loop.set_task_factory(None)


class _LogBridge(logging.Handler):
    """Routes Telethon's warnings to the activity log instead of stderr (which would garble the TUI)."""

    def __init__(self, feed: "TelegramFeed"):
        super().__init__(level=logging.WARNING)
        self.feed = feed

    def emit(self, record: logging.LogRecord) -> None:
        level = LogLevel.ERROR if record.levelno >= logging.ERROR else LogLevel.WARNING
        message = record.getMessage()
        # Telethon logs handler crashes with exc_info; without it the log only
        # says "Unhandled exception on _on_new_message".
        if record.exc_info and record.exc_info[1] is not None:
            exc = record.exc_info[1]
            message += f": {type(exc).__name__}: {exc}"
        self.feed._log(level, f"Telegram: {message}")


class TelegramFeed:
    """Listens to the Watched Chats and turns trade announcements into Signals."""

    def __init__(
        self,
        config: TelegramConfig,
        classifier: Optional[SignalClassifier] = None,
        notifier: Optional[DesktopNotifier] = None,
    ):
        self.config = config
        self.classifier = classifier or SignalClassifier(config.action_threshold)
        self.notifier = notifier or DesktopNotifier(config.desktop_notify)
        self.status = SignalFeedStatus.DISABLED
        self._client: Optional[TelegramClient] = None
        self._stopping = False

        self.on_log: Optional[Callable[[LogMessage], None]] = None
        self.on_signal: Optional[Callable[[Signal], None]] = None
        self.on_status: Optional[Callable[[SignalFeedStatus], None]] = None

    def _log(self, level: LogLevel, message: str):
        if LogLevelValue[level.name].value < LogLevelValue[IBConfig.log_level()].value:
            return
        if self.on_log:
            self.on_log(
                LogMessage(timestamp=datetime.now(), level=level, message=message)
            )

    def _set_status(self, status: SignalFeedStatus):
        self.status = status
        if self.on_status:
            self.on_status(status)

    async def start(self) -> None:
        """Connect with the saved session and start listening. Never raises."""
        reason = self.config.missing()
        if reason:
            self._log(LogLevel.WARNING, f"Telegram disabled: {reason}")
            self._set_status(SignalFeedStatus.DISABLED)
            return

        telethon_log = logging.getLogger("telethon")
        telethon_log.addHandler(_LogBridge(self))
        telethon_log.propagate = False

        self._set_status(SignalFeedStatus.CONNECTING)
        use_lazy_tasks(asyncio.get_running_loop())
        try:
            self._client = TelegramClient(
                str(self.config.session), self.config.api_id, self.config.api_hash
            )
            await self._client.connect()
            if not await self._client.is_user_authorized():
                await self._client.disconnect()
                self._log(
                    LogLevel.WARNING,
                    f"Telegram session not logged in ({self.config.session}): "
                    "run with --telegram-login first",
                )
                self._set_status(SignalFeedStatus.NOT_LOGGED_IN)
                return
            me = await self._client.get_me()
        except Exception as exc:  # session locked, network, bad API credentials...
            self._log(LogLevel.WARNING, f"Telegram connection failed: {exc}")
            self._set_status(SignalFeedStatus.OFFLINE)
            return

        self._client.add_event_handler(
            self._on_new_message, events.NewMessage(chats=self.config.chats)
        )
        self._client.disconnected.add_done_callback(self._on_disconnected)
        self._log(
            LogLevel.INFO,
            f"Telegram: logged in as {me.username or me.first_name}, "
            f"watching {len(self.config.chats)} chat(s)",
        )
        self._set_status(SignalFeedStatus.LISTENING)

    async def stop(self) -> None:
        self._stopping = True
        if self._client is not None:
            await self._client.disconnect()
        await self.classifier.aclose()

    def _on_disconnected(self, future) -> None:
        # Telethon reconnects on its own; this fires only once it has given up.
        error = None if future.cancelled() else future.exception()
        if self._stopping:
            return
        detail = f": {error}" if error else ""
        self._log(LogLevel.WARNING, f"Telegram disconnected{detail}")
        self._set_status(SignalFeedStatus.OFFLINE)

    async def _on_new_message(self, event: events.NewMessage.Event) -> None:
        msg = event.message
        chat = await event.get_chat()
        sender = await event.get_sender()
        await self.handle_message(
            text=msg.message,
            chat_title=getattr(chat, "title", None) or "?",
            sender_name=getattr(sender, "username", None)
            or getattr(sender, "first_name", None)
            or "?",
            timestamp=msg.date.astimezone(),
        )

    async def handle_message(
        self,
        text: str | None,
        chat_title: str,
        sender_name: str,
        timestamp: Optional[datetime] = None,
    ) -> Optional[Signal]:
        """Classify one Watched Chat message; report and return it if it is a Signal."""
        # Media without a caption, or too long to be a trade announcement.
        if not text or len(text) > MAX_TEXT_LENGTH:
            return None

        prefix = f"[{chat_title}]: {text}"
        try:
            result = await self.classifier.classify(text)
        except ClassificationError as exc:
            self._log(
                LogLevel.WARNING, f"Signal classification failed: {exc} ({prefix})"
            )
            return None

        if result.action is None:
            self._log(LogLevel.DEBUG, f"{prefix} -> other (p={result.probability:.2f})")
            return None

        signal = Signal(
            timestamp=timestamp or datetime.now(),
            chat_title=chat_title,
            sender_name=sender_name,
            text=text,
            action=result.action,
            instrument=result.instrument,
            probability=result.probability,
        )
        self._log(
            LogLevel.INFO,
            f"SIGNAL {signal.action.label} {signal.instrument or '?'} "
            f"(p={signal.probability:.2f}) {prefix}",
        )
        if self.on_signal:
            self.on_signal(signal)

        try:
            await self.notifier.notify(signal)
        except NotificationError as exc:
            self._log(LogLevel.WARNING, f"Notification failed: {exc}")
        return signal


def _cli_client(config: TelegramConfig) -> TelegramClient:
    if config.api_id is None or not config.api_hash:
        raise SystemExit("TG_API_ID and TG_API_HASH must be set in .env")
    config.session.parent.mkdir(parents=True, exist_ok=True)
    return TelegramClient(str(config.session), config.api_id, config.api_hash)


async def login(config: TelegramConfig) -> None:
    """Interactive login on the terminal (phone number + code); saves the session."""
    client = _cli_client(config)
    # start() prompts for phone, code and 2FA password when not yet logged in.
    await client.start()
    me = await client.get_me()
    print(f"Logged in as {me.username or me.first_name}. Session: {config.session}")
    await client.disconnect()


async def list_chats(config: TelegramConfig) -> None:
    """Print every dialog with its ID, to fill in TG_CHATS."""
    client = _cli_client(config)
    await client.start()
    async for dialog in client.iter_dialogs():
        kind = (
            "channel" if dialog.is_channel else "group" if dialog.is_group else "user"
        )
        print(f"{dialog.id:>16}  {kind:<8}  {dialog.name}")
    await client.disconnect()
