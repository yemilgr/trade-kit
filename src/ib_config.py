"""Configuration loader for Interactive Brokers connection settings."""

import math
import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from dotenv import load_dotenv

from .opt_utils import DEFAULT_CRITERIA, OptCriteria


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


def _env_number(name: str, cast: type, default=None):
    """Parse env var `name` with `cast`, or `default` if it is unset or invalid."""
    try:
        return cast(os.getenv(name))
    except (TypeError, ValueError):
        return default


# Load environment variables from .env file
ENV_FILE = load_env()


@dataclass
class IBConfig:
    """Interactive Brokers connection configuration."""

    host: str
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
            client_id = int(os.getenv("IB_CLIENT_ID", 1))
        except ValueError:
            raise ValueError("IB_CLIENT_ID must be a valid integer")

        return cls(host=host, client_id=client_id)

    @classmethod
    def port_is_set(cls) -> bool:
        """Whether IB_PORT is still set; it's ignored since the port is discovered."""
        return bool(os.getenv("IB_PORT"))

    @classmethod
    def sl_percent(cls) -> int | None:
        """Load stop loss percentage from environment variables.

        Returns:
            float: Stop loss percentage.
        """
        return _env_number("ORDER_SL_PERCENT", int)

    @classmethod
    def tp_percent(cls) -> int | None:
        """Load take profit percentage from environment variables.

        Returns:
            float: Take profit percentage.
        """
        return _env_number("ORDER_TP_PERCENT", int)

    @classmethod
    def tp_r(cls) -> float | None:
        """Take Profit distance as a multiple of the stop distance (ORDER_TP_R).

        Returns:
            float | None: The multiple, or None when unset, unparsable, not finite or ≤ 0.
        """
        tp_r = _env_number("ORDER_TP_R", float)
        if tp_r is None or not math.isfinite(tp_r) or tp_r <= 0:
            return None
        return tp_r

    @classmethod
    def budget_percent(cls) -> int | None:
        """Load budget percentage from environment variables.

        Returns:
            float: Budget percentage.
        """
        return _env_number("ORDER_BUDGET_PERCENT", int)

    @classmethod
    def risk_percent(cls) -> float | None:
        """The Risk per Open (ORDER_RISK_PERCENT), as a % of net liquidation.

        Returns:
            float | None: The percentage, or None (Risk sizing off) when it is
                unset, unparsable, not finite or <= 0.
        """
        pct = _env_number("ORDER_RISK_PERCENT", float)
        if pct is None or not math.isfinite(pct) or pct <= 0:
            return None
        return pct

    @classmethod
    def daily_loss_percent(cls) -> int | None:
        """Load daily loss limit percentage (% of net liquidation) from env.

        Returns:
            int | None: Daily loss limit percentage, or None if unset/invalid
                (in which case the daily loss guard is disabled).
        """
        return _env_number("DAILY_LOSS_PERCENT", int)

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
        return _env_number("OPT_NUM_STRIKES", int, 20)  # type: ignore

    def allow_0dte(self) -> bool:
        """Whether same-day expiration (0DTE) options are allowed.

        Returns:
            bool: True if 0DTE options may be selected (default), False to skip
                today's expiration and use the next available one.
        """
        value = os.getenv("OPT_ALLOW_0DTE")
        if value is None:
            return True
        return value.strip().lower() in ("true", "1", "yes", "on")

    def opt_criteria(self) -> OptCriteria:
        """Option selection criteria, with overrides from the environment.

        OPT_MIN_VOLUME, OPT_MIN_DELTA and OPT_TARGET_DELTA; an unset or invalid
        value keeps its default. The two deltas fall back together unless
        0 < OPT_MIN_DELTA < OPT_TARGET_DELTA < 1.

        Returns:
            OptCriteria: Thresholds for best_opt() / rank_opts().
        """
        spread_pct = _env_number(
            "OPT_MAX_SPREAD_PCT", float, DEFAULT_CRITERIA.max_spread_pct
        )
        spread_abs = _env_number(
            "OPT_MAX_SPREAD_ABS", float, DEFAULT_CRITERIA.max_spread_abs
        )

        min_volume = _env_number("OPT_MIN_VOLUME", int, DEFAULT_CRITERIA.min_volume)
        if min_volume < 0:  # type: ignore
            min_volume = DEFAULT_CRITERIA.min_volume
        min_delta = _env_number("OPT_MIN_DELTA", float, DEFAULT_CRITERIA.min_abs_delta)
        target_delta = _env_number(
            "OPT_TARGET_DELTA", float, DEFAULT_CRITERIA.target_delta
        )
        if not 0 < min_delta < target_delta < 1:  # type: ignore
            min_delta = DEFAULT_CRITERIA.min_abs_delta
            target_delta = DEFAULT_CRITERIA.target_delta
        return replace(
            DEFAULT_CRITERIA,
            max_spread_pct=spread_pct,
            max_spread_abs=spread_abs,
            min_volume=min_volume,
            min_abs_delta=min_delta,
            target_delta=target_delta,
        )

    @classmethod
    def log_level(cls) -> str:
        """Load log level from environment variables.

        Returns:
            str: Log level string.
        """
        return os.getenv("LOG_LEVEL", "INFO").upper()

    def __str__(self) -> str:
        """String representation of configuration."""
        return f"IBConfig({self.host}, client={self.client_id})"
