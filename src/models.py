"""Data models for the trading TUI application."""

import re
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional


# OCC local symbol: root padded with spaces, yymmdd, right, strike x 1000
OCC_SYMBOL = re.compile(r"^(\S+)\s*(\d{6})([CP])(\d{8})$")


def display_symbol(local_symbol: str) -> str:
    """An option's local symbol as `QQQ 30 Nov 26 658 C`; anything else (a
    stock) unchanged. For display only: IB is addressed by the local symbol."""
    match = OCC_SYMBOL.match(local_symbol)
    if not match:
        return local_symbol
    root, expiration, right, strike = match.groups()
    try:
        date = datetime.strptime(expiration, "%y%m%d")
    except ValueError:
        return local_symbol
    price = f"{int(strike) / 1000:.3f}".rstrip("0").rstrip(".")
    return f"{root} {date:%d %b %y} {price} {right}"


class OrderType(Enum):
    """Order type enumeration."""

    MARKET = "MKT"
    LIMIT = "LMT"
    STOP = "STP"
    STOP_LIMIT = "STP LMT"


class OrderSide(Enum):
    """Order side enumeration."""

    BUY = "BUY"
    SELL = "SELL"


class Direction(Enum):
    """Direction of a position: Long profits when price rises, Short when it falls."""

    LONG = "LONG"
    SHORT = "SHORT"

    @property
    def open_action(self) -> str:
        """IB order action that opens a position in this direction."""
        return "BUY" if self is Direction.LONG else "SELL"


class TradingMode(Enum):
    """Whether the connected TWS/Gateway trades a paper or a live account."""

    PAPER = "PAPER"
    LIVE = "LIVE"


class LogLevel(Enum):
    """Log message severity levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class LogLevelValue(Enum):
    """Log level numeric values for filtering."""

    DEBUG = 10
    INFO = 20
    WARNING = 30
    ERROR = 40


class OptRight(Enum):
    """Option right types."""

    CALL = "C"
    PUT = "P"


@dataclass
class Account:
    """Account information data model.

    None in cash, net liquidation or buying power means IB didn't send the
    value: unknown, not zero. An empty account_id is unknown too.
    """

    account_id: str
    cash_balance: Optional[float] = None
    net_liquidation: Optional[float] = None
    buying_power: Optional[float] = None
    daily_pnl: float = 0.0
    currency: str = "N/A"

    def daily_pnl_percentage(self) -> float | None:
        """Today's P&L as a percentage of start-of-day equity, or None while
        net liquidation is unknown.

        Matches IBKR's "Since prior Close": start-of-day equity is the
        current net liquidation less today's P&L (0% if that comes out 0).
        """
        if self.net_liquidation is None:
            return None
        prior_equity = self.net_liquidation - self.daily_pnl
        return self.daily_pnl / prior_equity * 100 if prior_equity else 0.0

    def __str__(self) -> str:
        """Formatted string representation; -- for an unknown value."""

        def money(value: Optional[float]) -> str:
            return "--" if value is None else f"${value:,.2f}"

        return (
            f"Account: {self.account_id or '--'} | "
            f"Currency: {self.currency} | "
            f"Cash: {money(self.cash_balance)} | "
            f"Net Liq: {money(self.net_liquidation)} | "
            f"Buying Power: {money(self.buying_power)} | "
            f"Daily P&L: ${self.daily_pnl:,.2f}"
        )


@dataclass
class Position:
    """Open position data model."""

    symbol: str
    localSymbol: str
    quantity: float
    avg_cost: float
    con_id: int = 0
    market_price: float = 0.0
    market_value: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    # Today's closing fills on this position, unsigned: what they traded for
    # (price x shares x multiplier) and the commissions paid on them. 0 when
    # nothing was closed today or the fills are unknown
    closed_value: float = 0.0
    closed_commission: float = 0.0
    # Shares per contract (100 for an equity option, 1 for a stock): IB's
    # avg_cost is per contract
    multiplier: float = 1.0
    # The contract's option right ("C" / "P"), empty for a stock
    right: str = ""
    # Prices of the resting orders that would exit the held position: distinct
    # stops tightest first, take profits nearest first. A trailing stop has no
    # price here (ib_async doesn't keep it current), only its count
    stop_prices: tuple[float, ...] = ()
    target_prices: tuple[float, ...] = ()
    trailing_stops: int = 0

    @property
    def is_bullish(self) -> bool:
        """Whether the position gains when the underlying rises: a Long,
        unless it is a put, whose direction is the other way round."""
        return (self.quantity > 0) != self.right.startswith("P")

    @property
    def total_pnl(self) -> float:
        """Total profit/loss (realized + unrealized)."""
        return self.realized_pnl + self.unrealized_pnl

    def unrealized_pnl_percentage(self) -> float:
        """Unrealized P&L as a percentage of what the held part cost.

        Shorts carry a negative quantity, so the cost basis is taken as an
        absolute value to keep the sign of the percentage that of the P&L.
        """
        cost_basis = abs(self.avg_cost * self.quantity)
        if cost_basis != 0:
            return (self.unrealized_pnl / cost_basis) * 100
        return 0.0

    def realized_pnl_percentage(self) -> float | None:
        """Realized P&L as a percentage of what the part closed today cost,
        or None when that cost is unknown (no closing fills) or comes out
        <= 0.

        The cost is worked back from the closing fills and IB's Realized
        P&L, not from avg_cost: IB resets avg_cost when a position is closed
        in full and reopened the same day, while the day's Realized P&L
        carries over. A Long realizes value - commission - cost, a Short
        cost - value - commission.
        """
        if self.closed_value == 0:
            return None
        direction = 1 if self.quantity > 0 else -1
        cost_basis = self.closed_value - direction * (
            self.closed_commission + self.realized_pnl
        )
        if cost_basis <= 0:
            return None
        return (self.realized_pnl / cost_basis) * 100

    def break_even_price(self) -> float:
        """The entry price per share, rounded to cents: IB's avg_cost is per
        contract, so an option's is its price times the multiplier."""
        return round(self.avg_cost / (self.multiplier or 1.0), 2)

    def in_profit(self) -> bool:
        """Whether the market price is beyond the entry price in the
        position's direction (above for a Long, below for a Short)."""
        if self.market_price <= 0:
            return False
        entry = self.break_even_price()
        if self.quantity > 0:
            return self.market_price > entry
        return self.market_price < entry

    def bracket_prices(
        self, sl_pct: float | None, tp_pct: float | None
    ) -> tuple[float | None, float | None]:
        """Default Stop Loss and Take Profit prices, those percentages away
        from the entry price: below / above it for a Long, above / below for
        a Short. None for a percentage that isn't set."""
        sign = 1 if self.quantity > 0 else -1
        entry = self.break_even_price()
        stop = round(entry * (1 - sign * sl_pct / 100), 2) if sl_pct else None
        target = round(entry * (1 + sign * tp_pct / 100), 2) if tp_pct else None
        return stop, target

    def part_quantity(self, tenths: int) -> int:
        """What a Close Part of `tenths` x 10% sells, rounded up, so a small
        position may close fully."""
        return (abs(int(self.quantity)) * tenths + 9) // 10

    def half_quantity(self) -> int:
        """What a Close Half sells: half the position, rounded up, so a
        single share or contract closes fully."""
        return self.part_quantity(5)

    def __str__(self) -> str:
        """Formatted string representation."""
        return (
            f"{self.symbol}: {self.quantity:,.0f} @ ${self.avg_cost:.2f} | "
            f"Mkt: ${self.market_price:.2f} | "
            f"P&L: ${self.unrealized_pnl:,.2f}"
        )


@dataclass
class Quote:
    """Real-time market quote data model."""

    symbol: str
    last_price: float = 0.0
    bid: float = 0.0
    ask: float = 0.0
    bid_size: int = 0
    ask_size: int = 0
    volume: int = 0
    last_update: Optional[datetime] = None

    @property
    def spread(self) -> float:
        """Bid-ask spread."""
        if self.bid > 0 and self.ask > 0:
            return self.ask - self.bid
        return 0.0

    @property
    def mid_price(self) -> float:
        """Mid-point between bid and ask."""
        if self.bid > 0 and self.ask > 0:
            return (self.bid + self.ask) / 2
        return self.last_price

    def __str__(self) -> str:
        """Formatted string representation."""
        return (
            f"{self.symbol}: Last ${self.last_price:.2f} | "
            f"Bid ${self.bid:.2f} x {self.bid_size} | "
            f"Ask ${self.ask:.2f} x {self.ask_size} | "
            f"Vol {self.volume:,}"
        )


@dataclass
class Order:
    """Order data model for trade requests."""

    symbol: str
    side: OrderSide
    quantity: int
    order_type: str = "MKT"  # Market order only for now
    order_id: Optional[int] = None
    status: str = "PreSubmit"
    filled_quantity: int = 0
    avg_fill_price: float = 0.0
    submit_time: Optional[datetime] = None
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    tif: str = ""
    client_id: int = 0
    perm_id: int = 0
    # Bracket marks, set on the protective legs shown with other orders of
    # their Bracket: the tree connector and "SL" / "TP"
    tree: str = ""
    leg: str = ""

    @property
    def row_key(self) -> str:
        """Identifies the order in the table. Order ids are per client, and
        unbound TWS orders all have id 0."""
        if self.order_id:
            return f"{self.client_id}:{self.order_id}"
        return f"p{self.perm_id}"

    @property
    def display_price(self) -> str:
        """Price column: the limit and/or stop price, `--` for a market order."""
        prices = [
            f"{price:,.2f}"
            for price in (self.limit_price, self.stop_price)
            if price is not None
        ]
        return " / ".join(prices) if prices else "--"

    @property
    def is_filled(self) -> bool:
        """Check if order is completely filled."""
        return self.status == "Filled" and self.filled_quantity == self.quantity

    @property
    def is_active(self) -> bool:
        """Check if order is still active (not filled or cancelled)."""
        return self.status in (
            "ApiPending",
            "PendingSubmit",
            "PreSubmitted",
            "PreSubmit",
            "Submitted",
            "PartiallyFilled",
        )

    def __str__(self) -> str:
        """Formatted string representation."""
        return (
            f"{self.side.value} {self.quantity} {self.symbol} @ {self.order_type} | "
            f"Status: {self.status}"
        )


@dataclass
class Opt:
    """Option contract data model."""

    local_symbol: str
    symbol: str
    strike: float
    right: str
    expiration: str
    close: float = 0.0
    bid: float = 0.0
    ask: float = 0.0
    volume: float = 0
    delta: float = 0.0
    gamma: float = 0.0
    theta: float = 0.0
    vega: float = 0.0
    implied_volatility: float = 0.0
    open_interest: float = 0

    @property
    def mid(self) -> float:
        """Mid-point between bid and ask."""
        if self.bid > 0 and self.ask > 0:
            return (self.bid + self.ask) / 2
        return 0.0

    @property
    def spread(self) -> float:
        """Bid-ask spread."""
        if self.bid > 0 and self.ask > 0:
            return self.ask - self.bid
        return 0.0

    def __str__(self) -> str:
        """Formatted string representation."""
        return (
            f"{self.local_symbol} | {self.expiration} | "
            f"Strike: {self.strike} | Right: {self.right} | "
            f"Bid: {self.bid} | Ask: {self.ask} | "
            f"IV: {self.implied_volatility:.2%} | "
            f"Delta: {self.delta:.2f} | Gamma: {self.gamma:.2f} | "
            f"Theta: {self.theta:.2f} | "
            f"Vol: {self.volume:,} | OI: {self.open_interest:,}"
        )


@dataclass
class LogMessage:
    """Log message for the activity panel."""

    timestamp: datetime
    level: LogLevel
    message: str

    def __str__(self) -> str:
        """Formatted string representation."""
        time_str = self.timestamp.strftime("%H:%M:%S")
        return f"[{time_str}] [{self.level.value}] {self.message}"

    @property
    def style_class(self) -> str:
        """CSS class name for styling based on log level."""
        return f"log-{self.level.value.lower()}"


class SignalAction(Enum):
    """What a Signal announces about someone else's trade (never our own Open/Close)."""

    OPEN = "open"
    PARTIAL = "partial"
    CLOSE = "close"

    @property
    def label(self) -> str:
        """Upper-case display label, e.g. "PARTIAL CLOSE"."""
        return self.value.replace("_", " ").upper()


class SignalFeedStatus(Enum):
    """State of the Telegram Signal feed, shown in the Signals panel title."""

    CONNECTING = "CONNECTING"
    LISTENING = "LISTENING"
    DISABLED = "DISABLED"
    NOT_LOGGED_IN = "NOT LOGGED IN"
    OFFLINE = "OFFLINE"


@dataclass
class Signal:
    """A Watched Chat message classified as a trade announcement. Information only."""

    timestamp: datetime
    chat_title: str
    sender_name: str
    text: str
    action: SignalAction
    instrument: Optional[str]  # "options", "shares" or None if unknown
    probability: float
