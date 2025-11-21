"""Data models for the trading TUI application."""
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional


class OrderSide(Enum):
    """Order side enumeration."""
    BUY = "BUY"
    SELL = "SELL"

class LogLevel(Enum):
    """Log message severity levels."""
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    SUCCESS = "SUCCESS"

@dataclass
class Account:
    """Account information data model."""
    
    account_id: str
    cash_balance: float = 0.0
    net_liquidation: float = 0.0
    buying_power: float = 0.0
    
    def __str__(self) -> str:
        """Formatted string representation."""
        return (
            f"Account: {self.account_id}\n"
            f"Cash: ${self.cash_balance:,.2f}\n"
            f"Net Liq: ${self.net_liquidation:,.2f}\n"
            f"Buying Power: ${self.buying_power:,.2f}"
        )

@dataclass
class Position:
    """Open position data model."""
    
    symbol: str
    localSymbol: str
    quantity: float
    avg_cost: float
    market_price: float = 0.0
    market_value: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    
    @property
    def total_pnl(self) -> float:
        """Total profit/loss (realized + unrealized)."""
        return self.realized_pnl + self.unrealized_pnl
    
    def total_pnl_percentage(self) -> float:
        """Total P&L as a percentage of the invested amount."""
        if self.avg_cost * self.quantity != 0:
            return (self.total_pnl / (self.avg_cost * self.quantity)) * 100
        return 0.0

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
    
    @property
    def is_filled(self) -> bool:
        """Check if order is completely filled."""
        return self.status == "Filled" and self.filled_quantity == self.quantity
    
    @property
    def is_active(self) -> bool:
        """Check if order is still active (not filled or cancelled)."""
        return self.status in ("PreSubmit", "Submitted", "PartiallyFilled")
    
    def __str__(self) -> str:
        """Formatted string representation."""
        return (
            f"{self.side.value} {self.quantity} {self.symbol} @ {self.order_type} | "
            f"Status: {self.status}"
        )

@dataclass
class Opt:
    """Option contract data model."""
    
    symbol: str
    contract: object
    close: float
    bid: float
    ask: float
    volume: int
    greeks: object

    @property
    def localSymbol(self) -> str:
        """Local symbol of the option contract."""
        return self.contract.localSymbol if hasattr(self.contract, 'localSymbol') else ""

    @property
    def strike(self) -> float:
        """Strike price of the option."""
        return self.contract.strike if hasattr(self.contract, 'strike') else 0.0
    
    @property
    def expiration(self) -> str:
        """Expiration date of the option."""
        return self.contract.lastTradeDateOrContractMonth if hasattr(self.contract, 'lastTradeDateOrContractMonth') else ""
    
    @property
    def right(self) -> str:
        """Right type of the option (C/P)."""
        return self.contract.right if hasattr(self.contract, 'right') else ""

    @property
    def mid(self) -> float:
        """Mid-point between bid and ask."""
        if self.bid > 0 and self.ask > 0:
            return (self.bid + self.ask) / 2
        return self.close

    @property
    def spread(self) -> float:
        """Bid-ask spread."""
        if self.bid > 0 and self.ask > 0:
            return self.ask - self.bid
        return 0.0

    @property
    def implied_volatility(self) -> float:
        """Implied volatility from greeks."""
        if self.greeks and hasattr(self.greeks, 'impliedVol'):
            return self.greeks.impliedVol
        return 0.0

    @property
    def delta(self) -> float:
        """Delta from greeks."""
        if self.greeks and hasattr(self.greeks, 'delta'):
            return self.greeks.delta
        return 0.0

    @property
    def theta(self) -> float:
        """Theta from greeks."""
        if self.greeks and hasattr(self.greeks, 'theta'):
            return self.greeks.theta
        return 0.0
    
    @property
    def gamma(self) -> float:
        """Gamma from greeks."""
        if self.greeks and hasattr(self.greeks, 'gamma'):
            return self.greeks.gamma
        return 0.0

    @property
    def open_interest(self) -> int:
        pass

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
