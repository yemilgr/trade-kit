"""Configuration loader for Interactive Brokers connection settings."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv


def config_dir() -> Path:
    """User config directory for trade-kit (honors XDG_CONFIG_HOME)."""
    base = os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "trade-kit"


def load_env() -> Path | None:
    """Load the first .env found into the environment.

    Search order: project root .env (source runs only), then
    ~/.config/trade-kit/.env (used by the installed binary). Real environment
    variables always take precedence over the file.

    Returns:
        Path | None: The loaded file, or None if no .env was found.
    """
    candidates = []
    # PyInstaller sets sys.frozen; __file__ then points inside the bundle.
    if not getattr(sys, "frozen", False):
        candidates.append(Path(__file__).resolve().parent.parent / ".env")
    candidates.append(config_dir() / ".env")

    for path in candidates:
        # is_file() follows symlinks, so a broken link counts as missing.
        if path.is_file():
            load_dotenv(path)
            return path
    return None


# Load environment variables from .env file
ENV_FILE = load_env()


@dataclass
class IBConfig:
    """Interactive Brokers connection configuration."""

    host: str
    port: int
    client_id: int

    @classmethod
    def from_env(cls) -> "IBConfig":
        """Load configuration from environment variables.

        Returns:
            IBConfig: Configuration instance with values from environment.

        Raises:
            ValueError: If required environment variables are missing or invalid.
        """
        host = os.getenv("IB_HOST", "127.0.0.1")

        try:
            port = int(os.getenv("IB_PORT", 4002))
        except ValueError:
            raise ValueError("IB_PORT must be a valid integer")

        try:
            client_id = int(os.getenv("IB_CLIENT_ID", 1))
        except ValueError:
            raise ValueError("IB_CLIENT_ID must be a valid integer")

        return cls(host=host, port=port, client_id=client_id)

    @property
    def is_paper_trading(self) -> bool:
        """Check if this is a paper trading configuration.

        Returns:
            bool: True if port is 4002 or 7496 (paper trading), False otherwise.
        """
        return self.port == 4002 or self.port == 7497

    @classmethod
    def sl_percent(cls) -> int | None:
        """Load stop loss percentage from environment variables.

        Returns:
            float: Stop loss percentage.
        """
        try:
            return int(os.getenv("SL_PERCENT"))
        except TypeError or ValueError:
            return None

    @classmethod
    def tp_percent(cls) -> int | None:
        """Load take profit percentage from environment variables.

        Returns:
            float: Take profit percentage.
        """
        try:
            return int(os.getenv("TP_PERCENT"))
        except TypeError or ValueError:
            return None

    @classmethod
    def budget_percent(cls) -> int | None:
        """Load budget percentage from environment variables.

        Returns:
            float: Budget percentage.
        """
        try:
            return int(os.getenv("BUDGET_PERCENT"))
        except TypeError or ValueError:
            return None

    @classmethod
    def daily_loss_percent(cls) -> int | None:
        """Load daily loss limit percentage (% of net liquidation) from env.

        Returns:
            int | None: Daily loss limit percentage, or None if unset/invalid
                (in which case the daily loss guard is disabled).
        """
        try:
            return int(os.getenv("DAILY_LOSS_PERCENT"))
        except TypeError or ValueError:
            return None

    def order_type(self) -> str:
        """Load order type from environment variables.

        Returns:
            str: Order type string.
        """
        return os.getenv("ORDER_TYPE", "LMT").upper()

    def number_of_strikes(self) -> int:
        """Load number of strikes from environment variables.

        Returns:
            int: Number of strikes.
        """
        try:
            return int(os.getenv("NUM_STRIKES", 20))
        except TypeError or ValueError:
            return 20

    def allow_0dte(self) -> bool:
        """Whether same-day expiration (0DTE) options are allowed.

        Returns:
            bool: True if 0DTE options may be selected (default), False to skip
                today's expiration and use the next available one.
        """
        value = os.getenv("ALLOW_0DTE")
        if value is None:
            return True
        return value.strip().lower() in ("true", "1", "yes", "on")

    @classmethod
    def log_level(cls) -> str:
        """Load log level from environment variables.

        Returns:
            str: Log level string.
        """
        return os.getenv("LOG_LEVEL", "INFO").upper()

    def __str__(self) -> str:
        """String representation of configuration."""
        mode = "PAPER" if self.is_paper_trading else "LIVE"
        return (
            f"IBConfig({self.host}:{self.port}, client={self.client_id}, mode={mode})"
        )
