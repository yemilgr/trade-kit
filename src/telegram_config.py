"""Configuration for the Telegram Signal feed (optional feature)."""

import os
from dataclasses import dataclass
from pathlib import Path

from .ib_config import ENV_FILE, config_dir

DEFAULT_THRESHOLD = 0.7
# Read by typesafe_sdk itself; checked here only to decide if the feed can run.
TYPESAFE_API_KEY_ENV = "TYPESAFE_API_KEY"


def _session_path(value: str | None) -> Path:
    """Resolve TG_SESSION: relative paths (and the default) live next to the loaded .env."""
    base = ENV_FILE.parent if ENV_FILE else config_dir()
    path = Path(value or "telegram.session").expanduser()
    return path if path.is_absolute() else base / path


def _parse_chats(value: str) -> list[int | str]:
    """TG_CHATS is comma separated: numeric IDs become ints, usernames stay strings."""
    return [
        int(c) if c.lstrip("-").isdigit() else c
        for c in (c.strip() for c in value.split(","))
        if c
    ]


@dataclass
class TelegramConfig:
    """Telegram Signal feed configuration, loaded from the trade-kit .env."""

    api_id: int | None
    api_hash: str | None
    session: Path
    chats: list[int | str]
    action_threshold: float
    desktop_notify: bool

    @classmethod
    def from_env(cls) -> "TelegramConfig":
        try:
            api_id = int(os.getenv("TG_API_ID", ""))
        except ValueError:
            api_id = None

        try:
            threshold = float(os.getenv("TRADE_ACTION_THRESHOLD", DEFAULT_THRESHOLD))
        except ValueError:
            threshold = DEFAULT_THRESHOLD

        flag = os.getenv("DESKTOP_NOTIFY", "1").strip().lower()

        return cls(
            api_id=api_id,
            api_hash=os.getenv("TG_API_HASH") or None,
            session=_session_path(os.getenv("TG_SESSION")),
            chats=_parse_chats(os.getenv("TG_CHATS", "")),
            action_threshold=threshold,
            desktop_notify=flag not in ("0", "false", "no", "off"),
        )

    def missing(self) -> str | None:
        """Why the feed can't run, or None if it can.

        An empty TG_CHATS disables the feed: listening to every chat would send
        private conversations to the paid classifier.
        """
        if self.api_id is None or not self.api_hash:
            return "TG_API_ID / TG_API_HASH not set"
        if not os.getenv(TYPESAFE_API_KEY_ENV):
            return f"{TYPESAFE_API_KEY_ENV} not set"
        if not self.chats:
            return "TG_CHATS is empty (run with --telegram-chats to list chat IDs)"
        return None
