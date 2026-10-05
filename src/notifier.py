"""Desktop toast notifications for Signals (macOS Notification Center).

Uses `osascript`, so no extra dependencies are needed. Other platforms are a
no-op. Ported from tradeul-feed-reader's notifier.py.
"""

import asyncio
import sys

from .models import Signal, SignalAction

TITLES = {
    SignalAction.OPEN: "🟢 OPEN",
    SignalAction.CLOSE: "🔴 CLOSE",
    SignalAction.PARTIAL_CLOSE: "🟡 PARTIAL CLOSE",
}
SOUNDS = {
    SignalAction.OPEN: "Glass",
    SignalAction.CLOSE: "Basso",
    SignalAction.PARTIAL_CLOSE: "Pop",
}

# Texts are passed as argv instead of being interpolated into the script, so
# quotes or backslashes in chat messages can't break (or inject) AppleScript.
SCRIPT = """
on run argv
    display notification (item 1 of argv) with title (item 2 of argv) \
subtitle (item 3 of argv) sound name (item 4 of argv)
end run
"""


class NotificationError(Exception):
    """The desktop notification could not be shown."""


class DesktopNotifier:
    """Shows a toast per Signal. Disabled by DESKTOP_NOTIFY=0 or off macOS."""

    def __init__(self, enabled: bool):
        self.enabled = enabled and sys.platform == "darwin"

    async def notify(self, signal: Signal) -> None:
        """Show the Signal as a toast.

        Raises:
            NotificationError: If osascript fails.
        """
        if not self.enabled:
            return

        title = f"{TITLES[signal.action]} · {signal.instrument.upper() or '?'}"  # type: ignore
        subtitle = f"[{signal.chat_title}]"
        try:
            proc = await asyncio.create_subprocess_exec(
                "osascript",
                "-e",
                SCRIPT,
                signal.text,
                title,
                subtitle,
                SOUNDS[signal.action],
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
        except OSError as exc:
            raise NotificationError(str(exc)) from exc
        if proc.returncode:
            raise NotificationError(stderr.decode().strip())
