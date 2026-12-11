"""Interactive Brokers client wrapper using ib_async."""

import asyncio
import copy
import math
from dataclasses import dataclass, field
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo
from typing import Callable, Optional, List, Dict
from ib_async import (
    IB,
    Stock,
    Index,
    MarketOrder,
    LimitOrder,
    StopOrder,
    AccountValue,
    PortfolioItem,
    PnL,
    PnLSingle,
    Ticker,
    Trade,
    Option,
    OptionChain,
    Order as IBOrder,
    OrderStatus,
)

from ib_async.util import UNSET_DOUBLE

from .ib_config import IBConfig
from .models import (
    Account,
    Position,
    Quote,
    Order,
    Opt,
    Direction,
    OrderSide,
    LogMessage,
    LogLevel,
    LogLevelValue,
    TradingMode,
)
from .opt_utils import CONTRACT_MULTIPLIER, num, rank_option_chain, reject_reason

# API ports probed on connect (TWS, then IB Gateway) and the mode each serves.
IB_PORTS: Dict[int, TradingMode] = {
    7497: TradingMode.PAPER,
    7496: TradingMode.LIVE,
    4002: TradingMode.PAPER,
    4001: TradingMode.LIVE,
}

# Labels of the ledger values the account bar reads: TWS's first, then IB
# Gateway's, which prefixes them with $LEDGER-. Add a future rename here.
NET_LIQUIDATION_TAGS = ("NetLiquidationByCurrency", "$LEDGER-NetLiquidationByCurrency")
CASH_BALANCE_TAGS = ("CashBalance", "$LEDGER-CashBalance")

# US stock regular trading hours, used when IB sends no liquid hours.
RTH_ZONE = ZoneInfo("America/New_York")
RTH_OPEN, RTH_CLOSE = time(9, 30), time(16, 0)


async def port_listening(host: str, port: int, timeout: float) -> bool:
    """Whether something accepts TCP connections on host:port."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout
        )
    except (OSError, asyncio.TimeoutError):
        return False
    writer.close()
    return True


def account_mode(accounts: List[str]) -> Optional[TradingMode]:
    """The mode IB account IDs belong to: paper IDs start with D (DU…, DF…).

    None when there are no accounts or they disagree.
    """
    paper = [account.startswith("D") for account in accounts]
    if paper and all(paper):
        return TradingMode.PAPER
    if paper and not any(paper):
        return TradingMode.LIVE
    return None


def ledger_value(
    account_values: List[AccountValue], tags: tuple[str, ...]
) -> Optional[str]:
    """The BASE-currency value under the first of tags IB sent, or None."""
    for tag in tags:
        for value in account_values:
            if value.tag == tag and value.currency == "BASE":
                return value.value
    return None


def to_float(value: Optional[str]) -> Optional[float]:
    """An account value as a number, None (unknown) if IB didn't send it."""
    return None if value is None else float(value)


def whole_units(dollars: float, per_unit: float) -> int:
    """How many whole units `dollars` pays for at `per_unit` each. The epsilon
    keeps float division from dropping one (1000 // 0.1 is 9999)."""
    return math.floor(dollars / per_unit + 1e-9)


def is_set(value: float) -> bool:
    """Whether IB populated a numeric field.

    IB marks fields it hasn't populated either as NaN or as the UNSET_DOUBLE
    sentinel (sys.float_info.max) rather than omitting them.
    """
    return value == value and value != UNSET_DOUBLE


@dataclass
class OptChain:
    """An option chain with the market data lines still streaming it.

    `options[i]` is the snapshot of `tickers[i]`. Whoever holds the chain owns
    the lines (they count against IB's ~100-line limit) and must `release()`.
    """

    options: List[Opt] = field(default_factory=list)
    tickers: List[Ticker] = field(default_factory=list)
    _cancel: Optional[Callable] = None
    _released: bool = False

    def live(self, option: Opt) -> Opt:
        """`option` re-read from its streaming ticker (itself if it has none)."""
        for ticker in self.tickers:
            if ticker.contract.strike == option.strike:  # one expiry, one right
                return IBClient._to_opt(ticker, option.right)
        return option

    def release(self) -> None:
        """Cancel every market data line; safe to call more than once."""
        if self._released:
            return
        self._released = True
        if self._cancel:
            for ticker in self.tickers:
                self._cancel(ticker.contract)


class IBClient:
    """Wrapper for Interactive Brokers API using ib_async.

    Provides simplified interface for connecting to IB, retrieving account data,
    positions, market quotes, and placing simple market orders.
    """

    def __init__(self, config: IBConfig):
        """Initialize the IB client.

        Args:
            config: IBConfig instance with connection settings.
        """
        self.config = config
        self.ib = IB()
        self.connected = False
        # Candidate API ports; connect() uses the one that is listening
        self.ports: Dict[int, TradingMode] = dict(IB_PORTS)
        # Seconds to wait for each port to accept a connection
        self.probe_timeout: float = 1.0
        # Mode of the current connection, None while disconnected
        self.mode: Optional[TradingMode] = None
        self._last_mode: Optional[TradingMode] = None
        # Seconds to let a market-data snapshot populate before reading it
        self.quote_wait: float = 1.0
        # Seconds to let option greeks populate before reading the chain
        self.greeks_wait: float = 2.0
        # Seconds to wait for IB to confirm bracket cancels before a Close
        self.cancel_timeout: float = 3.0
        # Seconds to wait for IB's list of every client's open orders
        self.orders_timeout: float = 5.0
        # Seconds a cancelled Close Half has to show up filled or live again
        # before it is reported (see close_half_position)
        self.reject_grace: float = 5.0

        # Callbacks for UI updates
        self.on_log: Optional[Callable[[LogMessage], None]] = None
        self.on_account_update: Optional[Callable[[Account], None]] = None
        self.on_positions_update: Optional[Callable[[List[Position]], None]] = None
        self.on_quote_update: Optional[Callable[[Quote], None]] = None
        self.on_orders_update: Optional[Callable[[List[Order]], None]] = None

        # State
        self.account: Optional[Account] = None
        self.daily_pnl: float = 0.0
        self.positions: Dict[int, Position] = {}
        self.quotes: Dict[str, Quote] = {}
        # Streamed symbols and the qualified contracts their lines were opened with
        self.subscriptions: Dict[str, Stock] = {}
        self._pnl_single_conids: set = set()
        # Whether this connection already warned of account values IB didn't send
        self._warned_missing = False
        # ib_async allows one open-orders request at a time
        self._orders_lock = asyncio.Lock()
        # permIds of other clients' orders IB no longer lists as open
        self._gone_orders: set[int] = set()

    def log(self, level: LogLevel, message: str):
        """Write to the activity log, for callers outside the client."""
        self._log(level, message)

    def _log(self, level: LogLevel, message: str):
        """Internal logging method.

        Args:
            level: Log severity level.
            message: Log message content.
        """
        app_level = LogLevelValue[self.config.log_level()]
        log_level = LogLevelValue[level.name]

        if log_level.value < app_level.value:
            return

        log_msg = LogMessage(timestamp=datetime.now(), level=level, message=message)

        if self.on_log:
            self.on_log(log_msg)

    async def connect(self) -> bool:
        """Connect to Interactive Brokers TWS/Gateway on whichever port listens.

        Probes every candidate port in `ports` (rediscovered on each call) and
        refuses the connection if the account IDs contradict the port's mode.

        Returns:
            bool: True if connection successful, False otherwise.
        """
        # Whatever happened since the last connect (e.g. TWS closed on its own),
        # nothing is connected until this one succeeds.
        self.connected = False
        self.mode = None
        try:
            port = await self._discover_port()
            if port is None:
                return False
            mode = self.ports[port]
            self._log(LogLevel.INFO, f"Connecting to {self.config} on port {port}...")
            await self.ib.connectAsync(
                host=self.config.host,
                port=port,
                clientId=self.config.client_id,
                timeout=10,
            )

            # The port's mode is only a convention (TWS lets you change it);
            # the account IDs are IB's own word on paper vs live.
            accounts = self.ib.managedAccounts()
            if account_mode(accounts) is not mode:
                self.ib.disconnect()
                self._log(
                    LogLevel.ERROR,
                    f"Port {port} should serve a {mode.value} account but serves "
                    f"{', '.join(accounts) or 'none'}; disconnected",
                )
                return False

            self.connected = True
            self.mode = mode
            self._log(LogLevel.INFO, f"Connected to IB ({mode.value} mode)")
            if self._last_mode and self._last_mode is not mode:
                self._log(
                    LogLevel.WARNING,
                    f"Mode changed: {self._last_mode.value} -> {mode.value}",
                )
                # The other account's day P&L must not gate this one's Opens.
                # Kept on a same-mode reconnect: a flat account may not stream
                # P&L again until its next trade.
                self.daily_pnl = 0.0
            self._last_mode = mode

            self.ib.reqMarketDataType(1)  # 1 = Live (Real) Market Data

            # IB's disconnect() clears all wrapper-side subscription state, so
            # our own PnLSingle bookkeeping must be reset too or a reconnect
            # will hit "assert key not in pnlSingleKey2ReqId" in reqPnLSingle.
            self._pnl_single_conids = set()
            # A value still missing on this connection is reported again
            self._warned_missing = False
            self._gone_orders = set()

            # Set up event handlers
            self.ib.accountSummaryEvent += self._on_account_summary
            self.ib.updatePortfolioEvent += self._on_portfolio_update
            self.ib.positionEvent += self._on_position
            self.ib.orderStatusEvent += self._on_order_status
            self.ib.newOrderEvent += self._on_order_status
            self.ib.openOrderEvent += self._on_order_status
            self.ib.pnlEvent += self._on_pnl
            self.ib.pnlSingleEvent += self._on_pnl_single
            # r reconnects on the same IB: don't log each error twice
            self.ib.errorEvent -= self._on_ib_error
            self.ib.errorEvent += self._on_ib_error

            # Request initial data
            # self.ib.managedAccounts()
            await self.update_account()
            await self.update_positions()
            await self.refresh_orders()

            # Subscribe to real-time daily P&L for the account
            if accounts:
                self.ib.reqPnL(accounts[0])

            return True
        except Exception as e:
            self.connected = False
            self.mode = None
            self._log(LogLevel.ERROR, f"Connection failed: {str(e)}")
            return False

    async def _discover_port(self) -> Optional[int]:
        """The first listening candidate API port, or None (logged) if there isn't one.

        Paper and live ports open at once is refused rather than guessed: picking
        the wrong one could send real orders to a live account.
        """
        host = self.config.host
        is_listening = await asyncio.gather(
            *(port_listening(host, port, self.probe_timeout) for port in self.ports)
        )
        listening = [port for port, ok in zip(self.ports, is_listening) if ok]
        if not listening:
            tried = ", ".join(str(port) for port in self.ports)
            self._log(
                LogLevel.ERROR,
                f"No TWS/Gateway API port listening on {host} (tried {tried})",
            )
            return None
        if len({self.ports[port] for port in listening}) > 1:
            listed = ", ".join(f"{p} ({self.ports[p].value})" for p in listening)
            self._log(
                LogLevel.ERROR,
                f"Paper and live API ports are both listening on {host}: "
                f"{listed}. Close one and reconnect",
            )
            return None
        return listening[0]

    async def disconnect(self):
        """Disconnect from Interactive Brokers."""
        self.connected = False
        self.mode = None
        if self.ib.isConnected():
            self.ib.disconnect()
            self._log(LogLevel.INFO, "Disconnected from IB")
        if self.on_orders_update:
            self.on_orders_update([])

    async def update_account(self):
        """Request and update account information."""
        if not self.connected:
            return

        try:
            # Request account summary; an empty value counts as not sent
            account_values = [av for av in self.ib.accountValues() if av.value]
            account_dict: Dict[str, str] = {av.tag: av.value for av in account_values}
            # The bar's values by TWS label, which names a missing one whichever
            # application sent the rest. None if IB didn't send it: shown as
            # unknown, never as 0
            values_by_tws_label: Dict[str, Optional[str]] = {
                "AccountCode": account_dict.get("AccountCode"),
                "NetLiquidationByCurrency": ledger_value(
                    account_values, NET_LIQUIDATION_TAGS
                ),
                "CashBalance": ledger_value(account_values, CASH_BALANCE_TAGS),
                "BuyingPower": account_dict.get("BuyingPower"),
            }
            account_id, net_liquidation, cash_balance, buying_power = (
                values_by_tws_label.values()
            )

            self.account = Account(
                account_id=account_id or "",
                net_liquidation=to_float(net_liquidation),
                cash_balance=to_float(cash_balance),
                buying_power=to_float(buying_power),
                daily_pnl=self.daily_pnl,
                currency=account_dict.get("Currency", "USD"),
            )

            if self.on_account_update:
                self.on_account_update(self.account)

            missing = [
                tag for tag, value in values_by_tws_label.items() if value is None
            ]
            if missing and not self._warned_missing:
                self._warned_missing = True
                self._log(
                    LogLevel.WARNING,
                    f"IB didn't send {', '.join(missing)}; shown as --",
                )

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to update account: {str(e)}")

    async def update_positions(self):
        """Request and update positions."""
        if not self.connected:
            return

        try:
            portfolio_items: List[PortfolioItem] = self.ib.portfolio()

            accounts = self.ib.managedAccounts()
            account = accounts[0] if accounts else ""
            current_con_ids = {item.contract.conId for item in portfolio_items}

            # Account Updates (which feeds ib.portfolio()) is throttled by
            # TWS/Gateway and only refreshes market value every few minutes
            # unless a fill happens. reqPnLSingle is a dedicated live P&L
            # stream per position (like reqPnL is for the whole account), so
            # subscribe/unsubscribe it here to keep position P&L real-time.
            if account:
                for con_id in current_con_ids - self._pnl_single_conids:
                    self.ib.reqPnLSingle(account, "", con_id)
                    self._pnl_single_conids.add(con_id)

                for con_id in self._pnl_single_conids - current_con_ids:
                    self.ib.cancelPnLSingle(account, "", con_id)
                    self._pnl_single_conids.discard(con_id)

            self.positions.clear()
            positions_list = []
            filled = self._filled_today()

            for item in portfolio_items:
                closed_value, closed_commission = self._closing_fills(
                    filled, item.contract.conId, item.position
                )
                position = Position(
                    symbol=item.contract.symbol,
                    localSymbol=item.contract.localSymbol,
                    con_id=item.contract.conId,
                    quantity=item.position,
                    avg_cost=item.averageCost,
                    market_price=item.marketPrice,
                    market_value=item.marketValue,
                    unrealized_pnl=item.unrealizedPNL,
                    realized_pnl=item.realizedPNL,
                    closed_value=closed_value,
                    closed_commission=closed_commission,
                    multiplier=float(item.contract.multiplier or 1),
                    right=item.contract.right,
                )
                self._set_exits(position)
                self.positions[position.con_id] = position
                positions_list.append(position)

            if self.on_positions_update:
                self.on_positions_update(positions_list)

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to update positions: {str(e)}")

    def _filled_today(self) -> dict[tuple[int, str], tuple[float, float]]:
        """What today's fills traded for (price x shares x multiplier) and
        the commissions paid on them, by (con_id, side).

        ib.fills() holds the day's executions (fetched on connect, so a
        reconnect keeps them) plus each live fill since. Only the local
        calendar date counts, so a session left running overnight resets
        with IB's daily Realized P&L.
        """
        today = datetime.now().date()
        filled: dict[tuple[int, str], tuple[float, float]] = {}
        for fill in self.ib.fills():
            if fill.time.astimezone().date() != today:
                continue
            execution = fill.execution
            # An option's price is per share; a stock's multiplier is blank
            multiplier = float(fill.contract.multiplier or 1)
            # A commission IB hasn't reported yet counts as 0
            reported = fill.commissionReport.commission
            key = (fill.contract.conId, execution.side)
            value, commission = filled.get(key, (0.0, 0.0))
            filled[key] = (
                value + execution.price * execution.shares * multiplier,
                commission + (reported if is_set(reported) else 0.0),
            )
        return filled

    @staticmethod
    def _closing_fills(
        filled: dict[tuple[int, str], tuple[float, float]],
        con_id: int,
        quantity: float,
    ) -> tuple[float, float]:
        """Value and commission of today's fills on a position's closing
        side (SLD for a Long, BOT for a Short): only those reduce it."""
        closing_side = "SLD" if quantity > 0 else "BOT"
        return filled.get((con_id, closing_side), (0.0, 0.0))

    async def subscribe_market_data(self, symbol: str):
        """Subscribe to real-time market data for a symbol.

        Args:
            symbol: Stock symbol to subscribe to (e.g., "AAPL").
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return

        if symbol in self.subscriptions:
            self._log(LogLevel.WARNING, f"Already subscribed to {symbol}")
            return

        try:
            # Market data needs a qualified contract: ib_async keys it by conId
            [contract] = await self.ib.qualifyContractsAsync(
                Stock(symbol, "SMART", "USD")
            )
            if not contract:
                self._log(LogLevel.ERROR, f"Unknown stock {symbol}; not subscribed")
                return

            # Request market data
            ticker = self.ib.reqMktData(contract, "", False, False)

            # Set up callback for updates
            ticker.updateEvent += lambda t: self._on_ticker_update(t, symbol)

            self.subscriptions[symbol] = contract
            self._log(LogLevel.INFO, f"Subscribed to market data for {symbol}")

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to subscribe to {symbol}: {str(e)}")

    async def unsubscribe_market_data(self, symbol: str):
        """Unsubscribe from market data for a symbol.

        Args:
            symbol: Stock symbol to unsubscribe from.
        """
        contract = self.subscriptions.get(symbol)
        if not contract:
            return

        try:
            self.ib.cancelMktData(contract)
            del self.subscriptions[symbol]
            self.quotes.pop(symbol, None)
            self._log(LogLevel.INFO, f"Unsubscribed from {symbol}")

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to unsubscribe from {symbol}: {str(e)}")

    async def get_stock(self, symbol: str) -> Optional[Stock]:
        """Retrieve the Ticker object for a given stock symbol.
        Args:
            symbol: Stock symbol to get ticker for.
        """
        try:
            contract = Stock(symbol, "SMART", "USD")
            await self.ib.qualifyContractsAsync(contract)
            return contract
        except Exception as e:
            self._log(
                LogLevel.ERROR, f"Failed to retrieve ticker for {symbol}: {str(e)}"
            )
            return None

    async def get_index(self, symbol: str) -> Optional[Index]:
        """Retrieve the Ticker object for a given index symbol.
        Args:
            symbol: Index symbol to get ticker for.
        """
        try:
            contract = Index(symbol, "SMART", "USD")
            await self.ib.qualifyContractsAsync(contract)
            return contract
        except Exception as e:
            self._log(
                LogLevel.ERROR, f"Failed to retrieve ticker for {symbol}: {str(e)}"
            )
            return None

    async def get_quote(self, contract: Stock) -> Optional[Quote]:
        """Retrieve real-time market quote for a stock.
        Args:
            contract: Qualified stock contract. ib_async keys market data by
                conId and raises for a contract without one.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return None

        symbol = contract.symbol
        try:
            ticker = self.ib.reqMktData(contract, "", False, False)

            # Wait briefly for data to populate
            await asyncio.sleep(self.quote_wait)
            self.ib.cancelMktData(contract)

            quote = Quote(
                symbol=symbol,
                last_price=ticker.last if ticker.last and ticker.last > 0 else 0.0,
                bid=ticker.bid if ticker.bid and ticker.bid > 0 else 0.0,
                ask=ticker.ask if ticker.ask and ticker.ask > 0 else 0.0,
                bid_size=ticker.bidSize if ticker.bidSize else 0,
                ask_size=ticker.askSize if ticker.askSize else 0,
                volume=ticker.volume if ticker.volume else 0,
                last_update=datetime.now(),
            )

            return quote
        except Exception as e:
            self._log(
                LogLevel.ERROR, f"Failed to retrieve quote for {symbol}: {str(e)}"
            )
            return None

    async def open_equity_position(
        self,
        symbol: str,
        direction: Direction,
        quantity: Optional[int] = None,
        stop_price: Optional[float] = None,
        outside_rth: bool = False,
    ) -> Dict[str, Trade]:
        """Open a Long or Short stock position.

        Args:
            symbol: Stock symbol to trade.
            direction: Direction.LONG (buy) or Direction.SHORT (sell short).
            quantity: Number of shares. When omitted, the Auto Quantity: as many
                whole shares as the Budget affords at the entry price.
            stop_price: The Stop Loss price, overriding ORDER_SL_PERCENT. When
                omitted, the stop is ORDER_SL_PERCENT from the entry, or none.
            outside_rth: Let the Open (and its Take Profit) fill outside regular
                trading hours. IB takes no MKT orders there, so the Open is a
                LMT at the entry price whatever ORDER_TYPE says; the Stop Loss
                stays RTH-only, so it protects from the next open.

        Returns:
            The placed trades keyed by leg ("main", "stop_loss", "take_profit"),
            empty if the Open was refused or failed.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return {}

        refusal = self.daily_loss_refusal()
        if refusal:
            self._log(
                LogLevel.WARNING,
                f"{refusal}; blocking new {direction.value} open on {symbol}",
            )
            return {}

        held = sum(
            item.position
            for item in self.ib.portfolio()
            if item.contract.secType == "STK" and item.contract.symbol == symbol
        )
        if held and (held > 0) != (direction is Direction.LONG):
            self._log(
                LogLevel.WARNING,
                f"{symbol}: already {'long' if held > 0 else 'short'} "
                f"{abs(held):,.0f}; close it before opening {direction.value}",
            )
            return {}

        if quantity is not None and quantity <= 0:
            self._log(LogLevel.ERROR, f"Quantity must be positive (got {quantity})")
            return {}
        # Rounded to cents like the ORDER_SL_PERCENT stop, so the side check,
        # the Risk Quantity and the ORDER_TP_R target all use the price placed.
        if stop_price is not None:
            stop_price = round(stop_price, 2)
        if stop_price is not None and stop_price <= 0:
            self._log(
                LogLevel.ERROR, f"Stop price must be positive (got {stop_price:g})"
            )
            return {}

        action = direction.open_action
        known_budget = self.budget()  # None while cash is unknown
        budget = known_budget or 0.0
        by_risk = quantity is None and self.config.risk_percent() is not None
        if by_risk:
            refusal = self._risk_refusal()
            if refusal:
                self._log(
                    LogLevel.WARNING,
                    f"{refusal}; blocking new {direction.value} open on {symbol}",
                )
                return {}
            if self.config.budget_percent() and budget <= 0:
                reason = (
                    "account cash is unavailable"
                    if known_budget is None
                    else f"the Budget is ${budget:,.2f} "
                    f"(cash ${self.account.cash_balance:,.2f})"
                )
                self._log(
                    LogLevel.ERROR, f"Quantity is blank and {reason}; order not sent"
                )
                return {}
        elif quantity is None and not budget:
            reason = (
                "account cash is unavailable"
                if self.config.budget_percent()
                else "ORDER_BUDGET_PERCENT is not set"
            )
            self._log(LogLevel.ERROR, f"Quantity is blank and {reason}; order not sent")
            return {}

        try:
            [contract] = await self.ib.qualifyContractsAsync(
                Stock(symbol, "SMART", "USD")
            )
            if not contract:
                self._log(LogLevel.ERROR, f"Unknown stock {symbol}; order not sent")
                return {}

            quote = await self.get_quote(contract)
            if not quote:
                return {}
            side_price = quote.ask if direction is Direction.LONG else quote.bid
            entry_price = side_price or quote.last_price
            if entry_price <= 0:
                self._log(
                    LogLevel.ERROR, f"No price available for {symbol}; order not sent"
                )
                return {}

            sign = 1 if direction is Direction.LONG else -1
            sl_pct = self.config.sl_percent()
            if stop_price is None and sl_pct:
                stop_price = round(entry_price * (1 - sign * sl_pct / 100), 2)
            if stop_price is not None and sign * (entry_price - stop_price) <= 0:
                side = "below" if direction is Direction.LONG else "above"
                self._log(
                    LogLevel.WARNING,
                    f"{symbol}: stop ${stop_price:.2f} must be {side} the entry "
                    f"${entry_price:.2f} for a {direction.value}; order not sent",
                )
                return {}

            # ORDER_TP_R puts the target that many stop distances away; with
            # no stop (or it unset), None lets ORDER_TP_PERCENT apply.
            tp_r = self.config.tp_r()
            target_price = None
            if tp_r and stop_price is not None:
                distance = abs(entry_price - stop_price)
                target_price = round(entry_price + sign * tp_r * distance, 2)
                if target_price <= 0:
                    self._log(
                        LogLevel.WARNING,
                        f"{symbol}: ORDER_TP_R target ${target_price:.2f} "
                        f"({tp_r:g}R from entry ${entry_price:.2f}) is not a "
                        "valid price; order not sent",
                    )
                    return {}

            if by_risk:
                quantity = self._risk_quantity(
                    symbol, entry_price, stop_price, budget
                )
                if not quantity:
                    return {}
            quantity = quantity or int(budget // entry_price)
            if quantity <= 0:
                self._log(
                    LogLevel.WARNING,
                    f"Budget ${budget:,.2f} cannot afford one share of {symbol} "
                    f"@ ${entry_price:.2f}; order not sent",
                )
                return {}

            order_type = self.config.order_type()
            if outside_rth and order_type.upper() != "LMT":
                self._log(
                    LogLevel.INFO,
                    f"{symbol}: Extended Hours takes no {order_type} orders; "
                    f"sending LMT @ ${entry_price:.2f}",
                )
                order_type = "LMT"
            return self._place_bracket(
                contract,
                action,
                quantity,
                order_type,
                entry_price,
                stop_price=stop_price,
                target_price=target_price,
                outside_rth=outside_rth,
            )
        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to open {symbol}: {str(e)}")
            return {}

    def _option_open_refusal(self, action: str, quantity: Optional[int]) -> bool:
        """Log and return True when an option Open must not go out now."""
        refusal = self.daily_loss_refusal() if action.upper() == "BUY" else None
        if refusal:
            self._log(LogLevel.WARNING, f"{refusal}; blocking new option open")
            return True

        if (
            quantity is None
            and self.budget() is None
            and self.config.budget_percent()
        ):
            # Never 1 contract that may cost more than the Budget allows
            self._log(
                LogLevel.WARNING,
                "Budget can't be computed: account cash is unavailable; "
                "option order not sent",
            )
            return True
        return False

    def option_quantity(self, mid: float) -> int:
        """Contracts the Budget buys at `mid` (1 with no Budget)."""
        budget = self.budget()
        cost = mid * CONTRACT_MULTIPLIER
        return int(budget // cost) if budget and cost > 0 else 1

    def rank_option_chain(
        self, option_chain: List[Opt], action: str = "BUY"
    ) -> List[tuple[Opt, float]]:
        """The contracts of `option_chain` an Open may use, best first.

        Empty (with a WARNING saying why) while the Open is refused or no
        strike passes the filters.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return []
        if self._option_open_refusal(action, None):
            return []

        criteria = self.config.opt_criteria()
        budget = self.budget()
        for op in option_chain:
            reason = reject_reason(op, budget, criteria)
            if reason:
                self._log(LogLevel.DEBUG, f"Skipped {op.local_symbol}: {reason}")

        ranking = rank_option_chain(option_chain, budget, criteria)
        if not ranking.ranked:
            summary = ", ".join(f"{n} {name}" for name, n in ranking.rejected.most_common())
            self._log(
                LogLevel.WARNING,
                f"No suitable option among {len(option_chain)} strikes"
                + (f" ({summary})" if summary else ""),
            )
        return ranking.ranked

    async def open_option_position(
        self,
        option: Opt,
        action: str,  # "BUY" or "SELL"
        order_type: str = "LMT",
        quantity: Optional[int] = None,
    ) -> Dict[str, Trade]:
        """Place a limit order for the chosen option contract.

        Args:
            option (Opt): The contract to trade, with the bid/ask to price it at
            action (str): Order action - "BUY" or "SELL"
            quantity (int, optional): Number of contracts to trade. If None, it
                is sized from the Budget (1 contract with ORDER_BUDGET_PERCENT
                unset); refused while cash leaves no Budget to size it from.

        Returns:
            Dict[str, Trade]: A dictionary of placed trades keyed by option local symbol.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return {}

        if self._option_open_refusal(action, quantity):
            return {}
        budget = self.budget()

        # 1- Create option contract from Opt object
        option_contract = Option(
            symbol=option.symbol,
            lastTradeDateOrContractMonth=option.expiration,
            strike=option.strike,
            right=option.right,
            exchange="SMART",
        )

        # 2- Qualify the contract
        await self.ib.qualifyContractsAsync(option_contract)
        self._log(LogLevel.INFO, f"Qualified option: {option_contract.localSymbol}")

        # 3- Create order
        # lmt_price = option.ask if action.upper() == "BUY" else option.bid
        lmt_price = round(option.mid, 2)

        quantity = quantity or self.option_quantity(lmt_price)

        self._log(
            LogLevel.INFO,
            f"Placing {order_type} order: {action} {quantity} contracts on {option.local_symbol}",
        )

        # 4- Place the Open with its Stop Loss / Take Profit
        trades = self._place_bracket(
            option_contract, action, quantity, order_type, lmt_price
        )

        # wait for orders to be processed
        await asyncio.sleep(2)

        return trades

    async def close_position(self, position: Position) -> Optional[Order]:
        """Close an open position at market price.

        Args:
            position: The Position to close.

        Returns:
            Order object if submitted successfully, None otherwise.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return None

        try:
            item = await self._portfolio_item(position)
            if not item:
                return None
            contract = item.contract
            name = position.localSymbol or position.symbol
            action = "SELL" if position.quantity > 0 else "BUY"
            if await self._refuse_if_outside_legs(contract, action, name, "Close"):
                return None
            qty = abs(int(position.quantity))
            # Priced before touching the SL/TP: with no price outside RTH,
            # nothing is cancelled.
            ib_order = await self._closing_order(item, action, qty, name, "Close")
            if ib_order is None:
                return None

            # Cancel the position's resting Bracket legs first; a stop left
            # behind would re-open the position in reverse when triggered.
            bracket = [
                t
                for t in self.ib.openTrades()
                if t.contract.conId == contract.conId and self._manageable(t.order)
            ]
            for trade in bracket:
                self.ib.cancelOrder(trade.order)
                self._log(
                    LogLevel.INFO,
                    f"Cancelling {trade.order.orderType} [{trade.order.orderId}] on {name}",
                )
            # Closing before IB confirms the cancels risks a stop filling too,
            # reversing the position; the stop still protects it if we bail.
            if not await self._wait_until_done(bracket, self.cancel_timeout):
                self._log(
                    LogLevel.ERROR,
                    f"IB did not confirm cancelling the SL/TP on {name}; close not sent",
                )
                return None

            side = OrderSide.SELL if position.quantity > 0 else OrderSide.BUY

            trade = self.ib.placeOrder(contract, ib_order)

            order = Order(
                symbol=position.symbol,
                side=side,
                quantity=qty,
                order_type=ib_order.orderType,
                order_id=trade.order.orderId,
                status=trade.orderStatus.status,
                submit_time=datetime.now(),
            )

            self._log(
                LogLevel.INFO,
                f"Close position: {action} {qty} {name} @ {self._price_text(ib_order)} (ID: {order.order_id})",
            )

            return order

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to close position: {str(e)}")
            return None

    async def close_half_position(self, position: Position) -> Optional[Order]:
        """Close Half: close half the position (rounded up) at market.

        Args:
            position: The Position to halve.

        Returns:
            Order object if submitted successfully, None otherwise.
        """
        return await self._close_part(
            position, position.half_quantity(), "Close Half", "h"
        )

    async def close_part_position(
        self, position: Position, tenths: int
    ) -> Optional[Order]:
        """Close Part: close `tenths` x 10% of the position (rounded up).

        Args:
            position: The Position to reduce.
            tenths: 1 to 9.

        Returns:
            Order object if submitted successfully, None otherwise.
        """
        return await self._close_part(
            position,
            position.part_quantity(tenths),
            f"Close {tenths * 10}%",
            f"Shift+{tenths}",
        )

    async def _close_part(
        self, position: Position, qty: int, what: str, key: str
    ) -> Optional[Order]:
        """Close qty of the position, shrinking its Brackets first.

        `what` and `key` name the action and its shortcut in the log.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return None

        try:
            item = await self._portfolio_item(position)
            if not item:
                return None
            name = position.localSymbol or position.symbol
            # The trader confirmed a part of what the table showed. A stop or
            # target may have filled since, and once a contract is gone the
            # lookup falls back to another one with the same symbol: never
            # send another quantity, or on another contract.
            change = self._position_change(item, position)
            if change:
                self._log(
                    LogLevel.WARNING,
                    f"{name} {change}; {what} not sent, press {key} again",
                )
                return None

            action = "SELL" if position.quantity > 0 else "BUY"
            if await self._refuse_if_outside_legs(
                item.contract, action, name, what
            ):
                return None

            size = abs(int(position.quantity))
            if qty == size:
                # The part rounds up to all of it: close it like Close.
                return await self.close_position(position)
            remaining = size - qty

            resting = [
                t
                for t in self.ib.openTrades()
                if t.contract.conId == item.contract.conId and self._manageable(t.order)
            ]
            # A partly filled Open's legs already protect its filled part, but
            # they can't be told apart from the unfilled part's: refuse.
            if self._partly_filled_open(resting, action):
                self._log(
                    LogLevel.WARNING,
                    f"{name} has a partly filled Open; {what} not sent, "
                    f"press {key} again once it fills or is cancelled",
                )
                return None
            # Priced before shrinking the SL/TP: with no price outside RTH,
            # nothing is touched.
            ib_order = await self._closing_order(item, action, qty, name, what)
            if ib_order is None:
                return None
            legs = self._active_legs(resting, action)
            filled_before = [leg.orderStatus.filled for leg in legs]
            # Shrink the Bracket to what remains before selling: a stop left
            # at the full size would reverse the position when triggered.
            confirmed = await self._shrink_bracket_legs(legs, remaining, name)
            if any(
                leg.orderStatus.filled > before
                for leg, before in zip(legs, filled_before)
            ):
                # A leg filled instead of shrinking (a cancel or modify racing
                # its trigger): the part was taken from a bigger position.
                self._log(
                    LogLevel.ERROR,
                    f"An SL/TP on {name} filled while shrinking its Bracket; "
                    f"{what} not sent, check the position and its SL/TP",
                )
                return None
            if not confirmed:
                self._log(
                    LogLevel.ERROR,
                    f"IB did not confirm shrinking the SL/TP on {name}; {what} "
                    "not sent, its SL/TP may now cover less than the position",
                )
                return None

            trade = self.ib.placeOrder(item.contract, ib_order)
            self._log(
                LogLevel.INFO,
                f"{what}: {action} {qty} {name} @ {self._price_text(ib_order)} "
                f"(ID: {trade.order.orderId})",
            )

            checking = False

            def check():
                nonlocal checking
                checking = False
                if not trade.isDone():
                    return  # live after all: keep watching
                trade.statusEvent -= on_status
                status = trade.orderStatus.status
                if status != OrderStatus.Filled:
                    # The Bracket is already shrunk: the rest is underprotected.
                    filled = int(trade.orderStatus.filled)
                    self._log(
                        LogLevel.ERROR,
                        f"{what} {action} {qty} {name} {status} after filling "
                        f"{filled}: still holding {size - filled}, SL/TP cover at "
                        f"most {remaining}",
                    )

            # ib_async marks an order Cancelled on any IB error code it doesn't
            # list as a warning, even one IB goes on to fill: wait before
            # believing it. A rejection arrives more than once.
            def on_status(_: Trade):
                nonlocal checking
                if trade.isDone() and not checking:
                    checking = True
                    asyncio.get_running_loop().call_later(self.reject_grace, check)

            trade.statusEvent += on_status
            return Order(
                symbol=position.symbol,
                side=OrderSide.SELL if position.quantity > 0 else OrderSide.BUY,
                quantity=qty,
                order_type=ib_order.orderType,
                order_id=trade.order.orderId,
                status=trade.orderStatus.status,
                submit_time=datetime.now(),
            )

        except Exception as e:
            self._log(LogLevel.ERROR, f"{what} failed: {str(e)}")
            return None

    async def set_break_even_stop(self, position: Position) -> bool:
        """Move the position's Stop Loss to its entry price, or place one.

        Only while the position is in profit, and never lowering a stop
        (raising a short's) that already sits at or beyond the entry price.

        Args:
            position: The Position to protect.

        Returns:
            True if a stop now rests at (or beyond) break even.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return False

        try:
            item = await self._portfolio_item(position)
            if not item:
                return False
            name = position.localSymbol or position.symbol
            change = self._position_change(item, position)
            if change:
                self._log(
                    LogLevel.WARNING,
                    f"{name} {change}; break-even stop not sent, press b again",
                )
                return False

            be = position.break_even_price()
            if not position.in_profit():
                self._log(
                    LogLevel.WARNING,
                    f"{name} is not in profit (entry ${be:.2f}, market "
                    f"${position.market_price:.2f}); break-even stop not sent",
                )
                return False

            long = position.quantity > 0
            action = "SELL" if long else "BUY"
            if await self._refuse_if_outside_legs(
                item.contract, action, name, "Break-even stop"
            ):
                return False

            resting = [
                t
                for t in self.ib.openTrades()
                if t.contract.conId == item.contract.conId and self._manageable(t.order)
            ]
            if self._partly_filled_open(resting, action):
                self._log(
                    LogLevel.WARNING,
                    f"{name} has a partly filled Open; break-even stop not sent, "
                    "press b again once it fills or is cancelled",
                )
                return False

            stops = [
                t
                for t in self._active_legs(resting, action)
                if t.order.orderType == "STP"
            ]
            # A stop already at or beyond entry protects more: leave it.
            protected = [
                t
                for t in stops
                if (t.order.auxPrice >= be if long else t.order.auxPrice <= be)
            ]
            loose = [t for t in stops if t not in protected]
            if protected and not loose:
                self._log(
                    LogLevel.INFO,
                    f"{name} already has a stop at or beyond break even "
                    f"(${protected[0].order.auxPrice:.2f}); nothing to do",
                )
                return True

            if stops:
                for stop in loose:
                    moved = copy.copy(stop.order)
                    moved.auxPrice = be
                    moved.transmit = True  # SL legs were placed untransmitted
                    self.ib.placeOrder(stop.contract, moved)
                    self._log(
                        LogLevel.INFO,
                        f"Break-even stop [{moved.orderId}] on {name} @ ${be:.2f}",
                    )
                confirmed = await self._wait_until(
                    lambda: all(t.order.auxPrice == be for t in loose),
                    self.cancel_timeout,
                )
                if not confirmed:
                    self._log(
                        LogLevel.ERROR,
                        f"IB did not confirm moving the SL on {name} to break even; "
                        "the previous stop may still rest",
                    )
                return confirmed

            stop = StopOrder(action, abs(int(position.quantity)), be)
            stop.tif = "GTC"
            trade = self.ib.placeOrder(item.contract, stop)
            self._log(
                LogLevel.INFO,
                f"Break-even stop [{trade.order.orderId}]: {action} "
                f"{abs(int(position.quantity))} {name} @ ${be:.2f}",
            )
            return True

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to set break-even stop: {str(e)}")
            return False

    def _set_exits(self, position: Position) -> bool:
        """Set the position's stop and target prices from every working order
        that would exit it, whoever placed it (the OPEN ORDERS rows).

        Returns:
            True if they changed.
        """
        long = position.quantity > 0
        working = [
            t for t in self._working_trades() if t.contract.conId == position.con_id
        ]
        legs = self._active_legs(working, "SELL" if long else "BUY")
        orders = [t.order for t in legs]
        stops = {o.auxPrice for o in orders if o.orderType in ("STP", "STP LMT")}
        targets = {o.lmtPrice for o in orders if o.orderType == "LMT"}
        exits = (
            tuple(sorted(stops, reverse=long)),
            tuple(sorted(targets, reverse=not long)),
            sum(o.orderType in ("TRAIL", "TRAIL LIMIT") for o in orders),
        )
        before = (
            position.stop_prices,
            position.target_prices,
            position.trailing_stops,
        )
        position.stop_prices, position.target_prices, position.trailing_stops = exits
        return exits != before

    def resting_bracket_prices(
        self, position: Position
    ) -> tuple[Optional[float], Optional[float], bool]:
        """The position's resting Stop Loss and Take Profit prices (the
        tightest stop and the nearest target, None where none rests), and
        whether its Brackets hold different prices."""
        long = position.quantity > 0
        legs = self._active_legs(
            self._resting(position.con_id), "SELL" if long else "BUY"
        )
        stops = {t.order.auxPrice for t in legs if t.order.orderType == "STP"}
        targets = {t.order.lmtPrice for t in legs if t.order.orderType == "LMT"}
        stop = (max if long else min)(stops) if stops else None
        target = (min if long else max)(targets) if targets else None
        return stop, target, len(stops) > 1 or len(targets) > 1

    async def set_bracket(
        self,
        position: Position,
        stop_price: Optional[float] = None,
        target_price: Optional[float] = None,
    ) -> bool:
        """Set the Stop Loss and/or Take Profit prices of a held position.

        Resting legs are moved, and what they don't cover gets a new OCA pair.
        When a Bracket lacks a leg that was asked for, all legs are cancelled
        and replaced by one pair: IB can't add a live order to an OCA group,
        and two unlinked ones could both fill.

        Args:
            position: The Position to protect.
            stop_price: New stop price; None leaves the stop as it is.
            target_price: New target price; None leaves the target as it is.

        Returns:
            True if the legs now rest as asked.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return False

        asked = {
            order_type: round(price, 2)
            for order_type, price in (("STP", stop_price), ("LMT", target_price))
            if price is not None
        }
        if not asked or min(asked.values()) <= 0:
            self._log(LogLevel.ERROR, "SL/TP prices must be positive; not sent")
            return False

        try:
            item = await self._portfolio_item(position)
            if not item:
                return False
            name = position.localSymbol or position.symbol
            change = self._position_change(item, position)
            if change:
                self._log(
                    LogLevel.WARNING,
                    f"{name} {change}; SL/TP not sent, press t again",
                )
                return False

            long = position.quantity > 0
            action = "SELL" if long else "BUY"
            if await self._refuse_if_outside_legs(item.contract, action, name, "SL/TP"):
                return False

            resting = self._resting(item.contract.conId)
            if self._partly_filled_open(resting, action):
                self._log(
                    LogLevel.WARNING,
                    f"{name} has a partly filled Open; SL/TP not sent, "
                    "press t again once it fills or is cancelled",
                )
                return False

            legs = self._active_legs(resting, action)
            others = sorted({t.order.orderType for t in legs} - {"STP", "LMT"})
            if others:
                self._log(
                    LogLevel.WARNING,
                    f"{name} has {', '.join(others)} orders resting; SL/TP not "
                    "sent, cancel them first",
                )
                return False

            def price_of(order: IBOrder) -> float:
                return order.auxPrice if order.orderType == "STP" else order.lmtPrice

            # A price on the wrong side of the market would execute at once
            changed = {
                order_type: price
                for order_type, price in asked.items()
                if {price_of(t.order) for t in legs if t.order.orderType == order_type}
                != {price}
            }
            if changed:
                quote = await self.get_quote(item.contract)
                market = (quote.mid_price if quote else 0.0) or item.marketPrice
                if not market > 0:
                    self._log(
                        LogLevel.WARNING, f"No market price for {name}; SL/TP not sent"
                    )
                    return False
                for order_type, price in changed.items():
                    below = (order_type == "STP") == long
                    if price >= market if below else price <= market:
                        label = "Stop" if order_type == "STP" else "Take profit"
                        self._log(
                            LogLevel.WARNING,
                            f"{label} ${price:.2f} on {name} must be "
                            f"{'below' if below else 'above'} the market "
                            f"(${market:.2f}); SL/TP not sent",
                        )
                        return False

            # Prices for new legs: what was asked, else what rests now
            stop, target, _ = self.resting_bracket_prices(position)
            stop = asked.get("STP", stop)
            target = asked.get("LMT", target)
            size = abs(int(position.quantity))
            brackets = list(self._group_legs(legs).values())

            if any(
                not asked.keys() <= {t.order.orderType for t in bracket}
                for bracket in brackets
            ):
                filled_before = [leg.orderStatus.filled for leg in legs]
                for leg in legs:
                    self.ib.cancelOrder(leg.order)
                    self._log(
                        LogLevel.INFO,
                        f"Cancelling {leg.order.orderType} [{leg.order.orderId}] "
                        f"on {name}",
                    )
                confirmed = await self._wait_until_done(legs, self.cancel_timeout)
                if any(
                    leg.orderStatus.filled > before
                    for leg, before in zip(legs, filled_before)
                ):
                    self._log(
                        LogLevel.ERROR,
                        f"An SL/TP on {name} filled while being replaced; new SL/TP "
                        "not sent, check the position and its SL/TP",
                    )
                    return False
                if not confirmed:
                    self._log(
                        LogLevel.ERROR,
                        f"IB did not confirm cancelling the SL/TP on {name}; new SL/TP "
                        "not sent, check the position and its SL/TP",
                    )
                    return False
                self._place_exit_legs(item.contract, action, size, stop, target, name)
                return True

            moves = [
                (leg, asked[leg.order.orderType])
                for leg in legs
                if leg.order.orderType in asked
                and price_of(leg.order) != asked[leg.order.orderType]
            ]
            for leg, price in moves:
                # IB confirms a modify by updating the resting trade's order,
                # so the change goes out on a copy.
                moved = copy.copy(leg.order)
                if moved.orderType == "STP":
                    moved.auxPrice = price
                else:
                    moved.lmtPrice = price
                moved.transmit = True  # SL legs were placed untransmitted
                self.ib.placeOrder(leg.contract, moved)
                self._log(
                    LogLevel.INFO,
                    f"Moving {moved.orderType} [{moved.orderId}] on {name} "
                    f"to ${price:.2f}",
                )
            if not await self._wait_until(
                lambda: all(price_of(leg.order) == price for leg, price in moves),
                self.cancel_timeout,
            ):
                self._log(
                    LogLevel.ERROR,
                    f"IB did not confirm moving the SL/TP on {name}; the previous "
                    "prices may still rest",
                )
                return False

            # An OCA pair covers its largest leg, not the sum of both
            uncovered = size - sum(
                max(int(leg.order.totalQuantity) for leg in bracket)
                for bracket in brackets
            )
            if uncovered > 0:
                self._place_exit_legs(
                    item.contract, action, uncovered, stop, target, name
                )
            elif not moves:
                self._log(LogLevel.INFO, f"{name} SL/TP already set so; nothing to do")
            return True

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to set SL/TP: {str(e)}")
            return False

    async def set_trailing_stop(
        self,
        position: Position,
        amount: Optional[float] = None,
        percent: Optional[float] = None,
    ) -> bool:
        """Replace a held position's Stop Loss with a trailing stop.

        The trailing distance is a fixed `amount` or a `percent` of the price.
        A resting Take Profit is kept: IB can't add a live order to an OCA
        group, so every active leg is cancelled and, once IB confirms with
        nothing filled, replaced by the trailing stop and the same target.

        Args:
            position: The Position to protect.
            amount: Trailing distance in price units.
            percent: Trailing distance as a percent of the price (0-100).

        Returns:
            True if the trailing stop now rests as asked.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return False

        if (amount is None) == (percent is None):
            self._log(LogLevel.ERROR, "Give a trailing amount or percent; not sent")
            return False
        distance = round(amount if amount is not None else percent, 2)
        if not distance > 0 or (percent is not None and distance >= 100):
            self._log(LogLevel.ERROR, "Invalid trailing distance; not sent")
            return False

        try:
            item = await self._portfolio_item(position)
            if not item:
                return False
            name = position.localSymbol or position.symbol
            change = self._position_change(item, position)
            if change:
                self._log(
                    LogLevel.WARNING,
                    f"{name} {change}; trailing stop not sent, press T again",
                )
                return False

            long = position.quantity > 0
            action = "SELL" if long else "BUY"
            if await self._refuse_if_outside_legs(
                item.contract, action, name, "Trailing stop"
            ):
                return False

            resting = self._resting(item.contract.conId)
            if self._partly_filled_open(resting, action):
                self._log(
                    LogLevel.WARNING,
                    f"{name} has a partly filled Open; trailing stop not sent, "
                    "press T again once it fills or is cancelled",
                )
                return False

            legs = self._active_legs(resting, action)
            others = sorted({t.order.orderType for t in legs} - {"STP", "LMT", "TRAIL"})
            if others:
                self._log(
                    LogLevel.WARNING,
                    f"{name} has {', '.join(others)} orders resting; trailing "
                    "stop not sent, cancel them first",
                )
                return False

            def trail_of(order: IBOrder) -> float:
                return order.trailingPercent if percent is not None else order.auxPrice

            trails = [t for t in legs if t.order.orderType == "TRAIL"]
            only_trail = all(t.order.orderType in ("TRAIL", "LMT") for t in legs)
            if (
                trails
                and only_trail
                and all(
                    trail_of(t.order) == distance
                    and (t.order.trailingPercent != UNSET_DOUBLE) == (percent is not None)
                    for t in trails
                )
            ):
                self._log(
                    LogLevel.INFO, f"{name} trailing stop already set so; nothing to do"
                )
                return True

            _, target, _ = self.resting_bracket_prices(position)
            size = abs(int(position.quantity))

            if legs:
                filled_before = [leg.orderStatus.filled for leg in legs]
                for leg in legs:
                    self.ib.cancelOrder(leg.order)
                    self._log(
                        LogLevel.INFO,
                        f"Cancelling {leg.order.orderType} [{leg.order.orderId}] "
                        f"on {name}",
                    )
                confirmed = await self._wait_until_done(legs, self.cancel_timeout)
                if any(
                    leg.orderStatus.filled > before
                    for leg, before in zip(legs, filled_before)
                ):
                    self._log(
                        LogLevel.ERROR,
                        f"An SL/TP on {name} filled while being replaced; trailing "
                        "stop not sent, check the position and its SL/TP",
                    )
                    return False
                if not confirmed:
                    self._log(
                        LogLevel.ERROR,
                        f"IB did not confirm cancelling the SL/TP on {name}; "
                        "trailing stop not sent, check the position and its SL/TP",
                    )
                    return False

            trail = IBOrder(
                orderType="TRAIL", action=action, totalQuantity=size, tif="GTC"
            )
            if percent is not None:
                trail.trailingPercent = distance
            else:
                trail.auxPrice = distance
            orders = [trail]
            if target is not None:
                orders.append(LimitOrder(action, size, target, tif="GTC"))
            group = f"tk-{item.contract.conId}-{datetime.now():%Y%m%d%H%M%S%f}"
            for order in orders:
                order.orderId = self.ib.client.getReqId()
                order.tif = "GTC"
                if len(orders) > 1:
                    order.ocaGroup = group
                    order.ocaType = 2
                self.ib.placeOrder(item.contract, order)
            unit = f"{distance:g}%" if percent is not None else f"${distance:.2f}"
            self._log(
                LogLevel.INFO,
                f"TRAIL [{trail.orderId}]: {action} {size} {name} trailing {unit}"
                + (f", TP @ ${target:.2f}" if target is not None else ""),
            )
            return True

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to set trailing stop: {str(e)}")
            return False

    def _place_exit_legs(
        self,
        contract,
        action: str,
        quantity: int,
        stop_price: Optional[float],
        target_price: Optional[float],
        name: str,
    ):
        """Place a Stop Loss and/or Take Profit on a held position. Both make
        one OCA group, where a partial fill of one reduces the other."""
        legs: List[tuple[IBOrder, float]] = []
        if stop_price is not None:
            legs.append((StopOrder(action, quantity, stop_price), stop_price))
        if target_price is not None:
            legs.append((LimitOrder(action, quantity, target_price), target_price))
        group = f"tk-{contract.conId}-{datetime.now():%Y%m%d%H%M%S%f}"
        for order, price in legs:
            order.orderId = self.ib.client.getReqId()
            order.tif = "GTC"
            if len(legs) > 1:
                order.ocaGroup = group
                order.ocaType = 2
            self.ib.placeOrder(contract, order)
            self._log(
                LogLevel.INFO,
                f"{order.orderType} [{order.orderId}]: {action} {quantity} "
                f"{name} @ ${price:.2f}",
            )

    def _resting(self, con_id: int) -> List[Trade]:
        """The working orders on a contract that trade-kit can manage."""
        return [
            t
            for t in self.ib.openTrades()
            if t.contract.conId == con_id
            and not t.isDone()
            and self._manageable(t.order)
        ]

    @staticmethod
    def _position_change(item: PortfolioItem, position: Position) -> Optional[str]:
        """How the held position differs from the one the trader confirmed,
        or None when it doesn't."""
        if item.contract.conId != position.con_id:
            return "is no longer held"
        if item.position != position.quantity:
            return f"is now {item.position:,.0f}, not {position.quantity:,.0f}"
        return None

    @staticmethod
    def _partly_filled_open(resting: List[Trade], action: str) -> bool:
        """Whether an Open among the resting orders has partly filled."""
        return any(
            t.order.action != action and t.orderStatus.filled > 0 for t in resting
        )

    def _manageable(self, order: IBOrder) -> bool:
        """Whether trade-kit may modify or cancel an order: one of its own,
        with an id. As client 0, manual TWS orders bound with negative ids
        count; unbound ones (id 0) never do."""
        return order.clientId == self.config.client_id and order.orderId != 0

    async def _refuse_if_outside_legs(
        self, contract, action: str, name: str, closing: str
    ) -> bool:
        """Log a WARNING and return True when closing-side orders trade-kit
        can't manage rest on the contract, such as an SL/TP placed by hand in
        TWS: they can't be shrunk or cancelled, and selling on top of them
        sells more than is held (IB rejects it for options; for shares, the
        stop left behind reverses the position)."""
        outside = [
            trade
            for trade in await self._all_open_orders()
            if trade.contract.conId == contract.conId
            and not trade.isDone()
            and trade.order.action == action
            and not self._manageable(trade.order)
        ]
        if not outside:
            return False
        orders = ", ".join(f"{t.order.orderType} [{t.order.permId}]" for t in outside)
        self._log(
            LogLevel.WARNING,
            f"{name} has SL/TP placed outside trade-kit ({orders}); {closing} not "
            "sent. Cancel or resize them in TWS, or run trade-kit with "
            "IB_CLIENT_ID=0 and TWS 'Use negative numbers to bind automatic orders'",
        )
        return True

    @staticmethod
    def _active_legs(resting: List[Trade], action: str) -> List[Trade]:
        """The resting orders on the closing side that protect what is held.

        A leg whose parent still rests belongs to an Open that hasn't filled,
        and only covers that Open.
        """
        # Order ids are per client, and unbound TWS orders all have id 0,
        # which is also the parentId of an order without a parent
        resting_ids = {
            (trade.order.clientId, trade.order.orderId)
            for trade in resting
            if trade.order.orderId != 0
        }
        return [
            trade
            for trade in resting
            if trade.order.action == action
            and (trade.order.clientId, trade.order.parentId) not in resting_ids
        ]

    @staticmethod
    def _group_legs(legs: List[Trade]) -> Dict[int | str, List[Trade]]:
        """Legs by Bracket: its Open, else their OCA group, else on their own."""
        brackets: Dict[int | str, List[Trade]] = {}
        for leg in legs:
            order = leg.order
            key = order.parentId or order.ocaGroup or order.orderId
            brackets.setdefault(key, []).append(leg)
        return brackets

    async def _shrink_bracket_legs(
        self, legs: List[Trade], remaining: int, name: str
    ) -> bool:
        """Shrink Bracket legs to cover at most `remaining`.

        Legs are grouped by Bracket (its Open, or for a TWS bracket bound
        after its Open filled, its OCA group): its SL and TP are OCA, so a
        Bracket covers its largest leg. The excess comes off the newest
        Bracket first; a Bracket shrunk to nothing is cancelled.

        Returns:
            False if IB didn't confirm every change in time.
        """
        brackets = self._group_legs(legs)

        def bracket_size(bracket: List[Trade]) -> int:
            return max(int(leg.order.totalQuantity) for leg in bracket)

        excess = sum(bracket_size(b) for b in brackets.values()) - remaining
        # permId grows over time for every order; bound TWS ids count down
        newest_first = sorted(
            brackets.values(),
            key=lambda b: max((leg.order.permId, leg.order.orderId) for leg in b),
            reverse=True,
        )
        changes: List[tuple[Trade, int]] = []
        cancels: List[Trade] = []
        for bracket in newest_first:
            if excess <= 0:
                break
            cut = min(excess, bracket_size(bracket))
            size = bracket_size(bracket) - cut
            excess -= cut
            for leg in bracket:
                if leg.order.totalQuantity <= size:
                    continue
                if size == 0:
                    self.ib.cancelOrder(leg.order)
                    cancels.append(leg)
                    self._log(
                        LogLevel.INFO,
                        f"Cancelling {leg.order.orderType} [{leg.order.orderId}] "
                        f"on {name}",
                    )
                    continue
                # IB confirms a modify by updating the resting trade's order,
                # so the change goes out on a copy.
                smaller = copy.copy(leg.order)
                smaller.totalQuantity = size
                smaller.transmit = True  # SL legs were placed untransmitted
                self.ib.placeOrder(leg.contract, smaller)
                changes.append((leg, size))
                self._log(
                    LogLevel.INFO,
                    f"Shrinking {smaller.orderType} [{smaller.orderId}] on {name} "
                    f"to {size}",
                )
        return await self._wait_until(
            lambda: all(leg.isDone() for leg in cancels)
            and all(leg.order.totalQuantity == size for leg, size in changes),
            self.cancel_timeout,
        )

    async def _closing_order(
        self, item: PortfolioItem, action: str, qty: int, name: str, what: str
    ) -> Optional[IBOrder]:
        """The order that closes qty of item's position (Close / Close Half).

        MKT in regular trading hours. Outside them IB holds a MKT order until
        the open, so a stock is closed with a LMT at the bid (SELL) / ask
        (BUY), else the last price, allowed to fill outside RTH. Options trade
        in RTH only: theirs stays MKT. None (WARNING) when a stock outside RTH
        has no price to close at.
        """
        contract = item.contract
        if contract.secType != "STK" or await self._in_rth(contract):
            return MarketOrder(action, qty, tif="DAY")
        quote = await self.get_quote(contract)
        price = 0.0
        if quote:
            price = (quote.bid if action == "SELL" else quote.ask) or quote.last_price
        if price <= 0:
            self._log(
                LogLevel.WARNING,
                f"{name}: outside regular hours and no bid/ask or last price "
                f"to close at; {what} not sent",
            )
            return None
        order = LimitOrder(action, qty, round(price, 2), tif="DAY")
        order.outsideRth = True
        self._log(
            LogLevel.INFO,
            f"{name}: outside regular hours, IB fills no MKT orders; "
            f"{what} sent as LMT @ ${order.lmtPrice:.2f} [EXT HRS]",
        )
        return order

    async def _in_rth(self, contract) -> bool:
        """Whether contract is in its regular trading hours now.

        Reads IB's liquid hours (they know holidays and half days); without
        them, US stock hours: 9:30-16:00 New York time, Monday to Friday.
        """
        now = datetime.now(timezone.utc)
        try:
            details = await self.ib.reqContractDetailsAsync(contract)
        except Exception as e:
            self._log(LogLevel.DEBUG, f"No trading hours for {contract.symbol}: {e}")
            details = []
        if details and details[0].liquidHours and details[0].timeZoneId:
            return any(s.start <= now < s.end for s in details[0].liquidSessions())
        local = now.astimezone(RTH_ZONE)
        return local.weekday() < 5 and RTH_OPEN <= local.time() < RTH_CLOSE

    @staticmethod
    def _price_text(order: IBOrder) -> str:
        if order.orderType == "LMT":
            return f"LMT ${order.lmtPrice:.2f}" + (" [EXT HRS]" if order.outsideRth else "")
        return order.orderType

    async def _portfolio_item(self, position: Position) -> Optional[PortfolioItem]:
        """The position's portfolio item, its contract qualified for orders.

        Logs an ERROR and returns None when the position isn't held or its
        contract can't be qualified.
        """
        portfolio = self.ib.portfolio()

        # Options have a unique localSymbol; for stocks localSymbol may equal
        # symbol or be empty, so fall back to a symbol match.
        item = next(
            (
                i
                for i in portfolio
                if position.localSymbol
                and i.contract.localSymbol == position.localSymbol
            ),
            None,
        ) or next(
            (i for i in portfolio if i.contract.symbol == position.symbol),
            None,
        )

        if not item:
            self._log(
                LogLevel.ERROR,
                f"Position {position.localSymbol or position.symbol} not found in portfolio",
            )
            return None

        contract = item.contract
        self._log(
            LogLevel.DEBUG,
            f"Close contract: secType={contract.secType} exchange={contract.exchange!r} conId={contract.conId}",
        )

        # Re-qualify so the contract has consistent exchange/conId fields that
        # IB's order validator accepts (raw portfolio contracts often have a
        # specific primary exchange instead of "SMART", causing ValidationError).
        qualified = await self.ib.qualifyContractsAsync(contract)
        if not qualified:
            self._log(
                LogLevel.ERROR,
                f"Could not qualify contract for {position.localSymbol or position.symbol}",
            )
            return None
        return item

    ### OPTIONS UTILS ###

    async def get_opt_chain(
        self,
        symbol: str,
        right: str = "C",
        moneyness: str = "OTM",
        num_options: int = 10,
        allow_0dte: bool = True,
    ) -> "OptChain":
        """Retrieve options chain for a given stock symbol.

        Args:
            symbol (str): The stock symbol to retrieve the options chain for.
            right (str): Option right, either "c" for calls or "p" for puts.
            moneyness (str): "ITM", "OTM", or "ALL" to filter options.
            num_options (int): Number of options to retrieve.
            allow_0dte (bool): If False, skip the same-day (0DTE) expiration and
                use the next available one.
        Returns:
            OptChain: the contracts with details and their live tickers. Their
            market data lines stay open until `release()`: the caller owns them.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return OptChain()

        # Step 1: Create and qualify the stock contract
        symbol = symbol.upper()
        right = right.upper()
        try:
            stock = Stock(symbol, "SMART", "USD")
            await self.ib.qualifyContractsAsync(stock)
            self._log(
                LogLevel.INFO, f"Qualified stock: {stock.symbol} (conId: {stock.conId})"
            )
        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to qualify stock {symbol}: {str(e)}")
            return OptChain()

        # Get current stock price
        try:
            [stock_ticker] = await self.ib.reqTickersAsync(stock)
            ticker_current_price = stock_ticker.marketPrice()
            self._log(
                LogLevel.INFO, f"Current price of {symbol}: {ticker_current_price}"
            )
        except Exception as e:
            self._log(
                LogLevel.ERROR, f"Failed to get stock price for {symbol}: {str(e)}"
            )
            return OptChain()

        # Step 2: Get option chains
        chains = await self.ib.reqSecDefOptParamsAsync(
            underlyingSymbol=stock.symbol,
            futFopExchange="",
            underlyingSecType=stock.secType,
            underlyingConId=stock.conId,
        )

        if not chains:
            self._log(LogLevel.ERROR, f"No option chains found for {symbol}")
            return OptChain()

        # Use the first chain (usually the primary exchange)
        # chain = chains[0]
        chain = next(
            c for c in chains if c.tradingClass == symbol and c.exchange == "SMART"
        )
        self._log(LogLevel.INFO, f"Using option chain from exchange: {chain.exchange}")

        # Step 3: Select expiration (first available, usually nearest)
        expirations = sorted(chain.expirations)
        if not allow_0dte:
            # Expirations are "YYYYMMDD" strings; lexicographic > today drops the
            # same-day (0DTE) expiration and any already-expired dates.
            today = datetime.now().strftime("%Y%m%d")
            expirations = [e for e in expirations if e > today]
            if not expirations:
                self._log(
                    LogLevel.ERROR,
                    f"No expirations available after excluding 0DTE for {symbol}",
                )
                return OptChain()
        expiration = expirations[0]
        self._log(LogLevel.INFO, f"Selected expiration: {expiration}")

        # Step 4: Filter strikes based on moneyness
        all_strikes = sorted(chain.strikes)

        if moneyness == "OTM":
            if right == "C":  # Call
                filtered_strikes = [s for s in all_strikes if s > ticker_current_price]
            else:  # Put
                filtered_strikes = [s for s in all_strikes if s < ticker_current_price]
                filtered_strikes.reverse()
        elif moneyness == "ITM":
            if right == "C":  # Call
                filtered_strikes = [s for s in all_strikes if s < ticker_current_price]
                filtered_strikes.reverse()
            else:  # Put
                filtered_strikes = [s for s in all_strikes if s > ticker_current_price]
        elif moneyness == "ATM":
            filtered_strikes = sorted(
                all_strikes, key=lambda x: abs(x - ticker_current_price)
            )
        else:  # 'ALL'
            filtered_strikes = all_strikes

        # Select the requested number of strikes
        if not filtered_strikes:
            self._log(LogLevel.ERROR, f"No {moneyness} strikes found!")
            return OptChain()

        # Step 5: Create option contracts
        selected_strikes = filtered_strikes[:num_options]
        option_contracts = [
            Option(
                symbol=symbol,
                lastTradeDateOrContractMonth=expiration,
                strike=strike,
                right=right,
                exchange=chain.exchange,
                tradingClass=chain.tradingClass,
            )
            for strike in selected_strikes
        ]

        # Step 6: Qualify the option contracts
        qualified_options = await self.ib.qualifyContractsAsync(*option_contracts)
        qualified_options = [opt for opt in qualified_options if opt is not None]

        self._log(
            LogLevel.INFO, f"Qualified {len(qualified_options)} option contracts."
        )

        # Step 7: Get market data for the options
        # option_tickers: List[Ticker] = await self.ib.reqTickersAsync(*qualified_options)

        option_tickers: List[Ticker] = []
        try:
            for opt in qualified_options:
                option_tickers.append(
                    self.ib.reqMktData(
                        opt,
                        genericTickList="100,101,106",
                        snapshot=False,
                        regulatorySnapshot=False,
                    )
                )

            # Wait a bit for greeks to populate
            await asyncio.sleep(self.greeks_wait)

            option_list = [self._to_opt(ticker, right) for ticker in option_tickers]
        except BaseException:
            # Each streaming line counts against IB's market data limit (~100)
            OptChain([], option_tickers, self.ib.cancelMktData).release()
            raise

        return OptChain(option_list, option_tickers, self.ib.cancelMktData)


    @staticmethod
    def _to_opt(opt_ticker: Ticker, right: str) -> Opt:
        """Snapshot an option ticker's quote and greeks into an Opt."""
        option_contract = opt_ticker.contract
        greeks = opt_ticker.modelGreeks
        return Opt(
            local_symbol=option_contract.localSymbol,
            symbol=option_contract.symbol,
            strike=option_contract.strike,
            right=option_contract.right,
            expiration=option_contract.lastTradeDateOrContractMonth,
            close=opt_ticker.close,
            bid=opt_ticker.bid,
            ask=opt_ticker.ask,
            volume=num(opt_ticker.volume)
            or num(opt_ticker.callVolume if right == "C" else opt_ticker.putVolume),
            delta=greeks.delta if greeks else 0.0,
            gamma=greeks.gamma if greeks else 0.0,
            theta=greeks.theta if greeks else 0.0,
            vega=greeks.vega if greeks else 0.0,
            implied_volatility=(
                greeks.impliedVol if greeks else opt_ticker.impliedVolatility or 0.0
            ),
            open_interest=num(
                opt_ticker.callOpenInterest
                if right == "C"
                else opt_ticker.putOpenInterest
            ),
        )

    ### PRIVATE HELPERS ###

    @staticmethod
    async def _wait_until(condition: Callable[[], bool], timeout: float) -> bool:
        """Wait until condition() holds; False on timeout."""
        deadline = asyncio.get_running_loop().time() + timeout
        while not condition():
            if asyncio.get_running_loop().time() >= deadline:
                return False
            await asyncio.sleep(0.05)
        return True

    @staticmethod
    async def _wait_until_done(trades: List[Trade], timeout: float) -> bool:
        """Wait until every trade is done (filled/cancelled); False on timeout."""
        return await IBClient._wait_until(
            lambda: all(trade.isDone() for trade in trades), timeout
        )

    def _place_bracket(
        self,
        contract,
        action: str,
        quantity: int,
        order_type: str,
        entry_price: float,
        stop_price: Optional[float] = None,
        target_price: Optional[float] = None,
        outside_rth: bool = False,
    ) -> Dict[str, Trade]:
        """Place an Open plus its Stop Loss / Take Profit (when configured).

        outside_rth lets the Open and its Take Profit fill outside regular
        trading hours (LMT only: IB takes no MKT orders there); the Stop Loss
        stays RTH-only.

        An explicit stop_price / target_price replaces the leg ORDER_SL_PERCENT /
        ORDER_TP_PERCENT would place.

        Protective legs sit on the losing / winning side of the entry for the
        position's direction: below / above for a BUY, above / below for a SELL.
        Only the last leg transmits, so IB activates the bracket atomically.

        Returns:
            The placed trades keyed by leg: "main", "stop_loss", "take_profit".
        """
        sign = 1 if action == "BUY" else -1
        protective_action = "SELL" if action == "BUY" else "BUY"
        sl_pct = self.config.sl_percent()
        tp_pct = self.config.tp_percent()

        if outside_rth and order_type.upper() != "LMT":
            raise ValueError(f"{order_type} orders can't fill outside RTH")
        if order_type.upper() == "MKT":
            parent = MarketOrder(action=action, totalQuantity=quantity)
        elif order_type.upper() == "LMT":
            parent = LimitOrder(
                action=action, totalQuantity=quantity, lmtPrice=entry_price
            )
        else:
            raise ValueError(f"Unsupported order type: {order_type}")
        parent.orderId = self.ib.client.getReqId()
        parent.tif = "GTC"
        legs: Dict[str, IBOrder] = {"main": parent}

        sl_price = stop_price
        if sl_price is None and sl_pct:
            sl_price = round(entry_price * (1 - sign * sl_pct / 100), 2)
        if sl_price is not None:
            legs["stop_loss"] = StopOrder(
                action=protective_action, totalQuantity=quantity, stopPrice=sl_price
            )
        tp_price = target_price
        if tp_price is None and tp_pct:
            tp_price = round(entry_price * (1 + sign * tp_pct / 100), 2)
        if tp_price is not None:
            legs["take_profit"] = LimitOrder(
                action=protective_action, totalQuantity=quantity, lmtPrice=tp_price
            )

        if outside_rth:
            parent.outsideRth = True
            if target := legs.get("take_profit"):
                target.outsideRth = True

        for name, order in legs.items():
            if name != "main":
                order.orderId = self.ib.client.getReqId()
                order.parentId = parent.orderId
                order.tif = "GTC"
            order.transmit = False
        list(legs.values())[-1].transmit = True

        trades = {
            name: self.ib.placeOrder(contract, order) for name, order in legs.items()
        }

        self._log(
            LogLevel.INFO,
            f"{order_type} [{parent.orderId}] : {action} {quantity} "
            f"{contract.localSymbol or contract.symbol} @ ${entry_price:.2f}"
            + (" [EXT HRS]" if outside_rth else ""),
        )
        if stop := legs.get("stop_loss"):
            self._log(
                LogLevel.INFO,
                f" - SL [{stop.orderId}]: {protective_action} @ ${stop.auxPrice:.2f}"
                + (" (RTH only)" if outside_rth else ""),
            )
        if target := legs.get("take_profit"):
            self._log(
                LogLevel.INFO,
                f" - TP [{target.orderId}]: {protective_action} @ ${target.lmtPrice:.2f}",
            )

        return trades

    def daily_loss_limit(self) -> Optional[float]:
        """The Daily Loss Limit in dollars: net_liquidation * DAILY_LOSS_PERCENT/100.

        Returns None when the percent is unset or net liquidation is unknown
        or <= 0.
        """
        pct = self.config.daily_loss_percent()
        net_liquidation = self.account.net_liquidation if self.account else None
        if not pct or net_liquidation is None or net_liquidation <= 0:
            return None
        return net_liquidation * (pct / 100)

    def daily_loss_limit_reached(self) -> bool:
        """True if today's P&L loss has hit the configured daily-loss cap.

        Compares IB's streamed daily P&L (realized + unrealized) against
        daily_loss_limit(). False when there is no limit (the percent is unset
        or net-liq is unavailable); Opens check daily_loss_refusal(), which also
        refuses them while the limit can't be computed.
        """
        limit = self.daily_loss_limit()
        return limit is not None and self.daily_pnl <= -limit

    def daily_loss_refusal(self) -> Optional[str]:
        """Why the Daily Loss Limit refuses Opens, or None while it allows them.

        A limit that can't be checked (DAILY_LOSS_PERCENT set, but net
        liquidation unknown or <= 0) refuses them like a limit reached.
        """
        if not self.config.daily_loss_percent():
            return None
        if self.daily_loss_limit() is None:
            net_liquidation = self.account.net_liquidation if self.account else None
            why = (
                "net liquidation is unavailable"
                if net_liquidation is None
                else f"net liquidation is {net_liquidation:.2f}"
            )
            return f"Daily loss limit can't be checked: {why}"
        if self.daily_loss_limit_reached():
            return f"Daily loss limit reached (day P&L {self.daily_pnl:.2f})"
        return None

    def budget(self) -> Optional[float]:
        """Cash allotted to a single Open: ORDER_BUDGET_PERCENT of current cash.

        Returns None when ORDER_BUDGET_PERCENT is unset or the account or its
        cash is unknown.
        """
        pct = self.config.budget_percent()
        if not pct or not self.account or self.account.cash_balance is None:
            return None
        return self.account.cash_balance * (pct / 100)

    def risk(self) -> Optional[float]:
        """What one Open may lose at its stop: ORDER_RISK_PERCENT of net liquidation.

        Returns None when ORDER_RISK_PERCENT is off or net liquidation is
        unknown or <= 0.
        """
        pct = self.config.risk_percent()
        net_liquidation = self.account.net_liquidation if self.account else None
        if not pct or net_liquidation is None or net_liquidation <= 0:
            return None
        return net_liquidation * (pct / 100)

    def _risk_refusal(self) -> Optional[str]:
        """Why the Risk can't size an Open (net liquidation unknown or <= 0)."""
        if self.risk() is not None:
            return None
        net_liquidation = self.account.net_liquidation if self.account else None
        why = (
            "net liquidation is unavailable"
            if net_liquidation is None
            else f"net liquidation is {net_liquidation:.2f}"
        )
        return f"Risk can't be computed: {why}"

    def _risk_quantity(
        self,
        symbol: str,
        entry_price: float,
        stop_price: Optional[float],
        budget: float,
    ) -> int:
        """The Risk Quantity: floor(Risk / |entry - stop|), capped by the tighter
        of the Budget (when ORDER_BUDGET_PERCENT is set) and buying power (when
        IB sent it). Logs the sizing, or a WARNING and 0 when there is no stop,
        the stop is too close to size from, or no share can be had."""
        risk = self.risk() or 0.0
        pct = self.config.risk_percent()
        if stop_price is None:
            self._log(
                LogLevel.WARNING,
                f"{symbol}: Risk sizing needs a stop: enter a STOP PRICE or set "
                "ORDER_SL_PERCENT; order not sent",
            )
            return 0
        distance = round(abs(entry_price - stop_price), 4)
        if distance <= 0:
            self._log(
                LogLevel.WARNING,
                f"{symbol}: stop ${stop_price:.2f} is too close to the entry "
                f"${entry_price:.4f} to size from; order not sent",
            )
            return 0
        quantity = whole_units(risk, distance)
        if quantity <= 0:
            self._log(
                LogLevel.WARNING,
                f"Risk ${risk:,.2f} ({pct:g}%) cannot pay for one share of "
                f"{symbol} at ${distance:.2f} per share to the stop; order not sent",
            )
            return 0
        line = (
            f"Risk ${risk:,.2f} ({pct:g}%) / ${distance:.2f} per share "
            f"= {quantity} sh"
        )
        # Each cap as (name, dollars, shares); the tighter one applies.
        caps = []
        if self.config.budget_percent():
            caps.append(("Budget", budget, whole_units(budget, entry_price)))
        buying_power = self.account.buying_power if self.account else None
        if buying_power is not None:
            caps.append(
                ("buying power", buying_power, whole_units(buying_power, entry_price))
            )
        capped_by = min(caps, key=lambda c: c[2]) if caps else None
        if capped_by and capped_by[2] < quantity:
            name, dollars, cap = capped_by
            quantity = max(cap, 0)
            line += f"; capped by {name} ${dollars:,.2f} to {quantity} sh"
        self._log(LogLevel.INFO, line)
        if quantity <= 0:
            name, dollars, _ = capped_by
            self._log(
                LogLevel.WARNING,
                f"{name[0].upper()}{name[1:]} ${dollars:,.2f} cannot afford one "
                f"share of {symbol} @ ${entry_price:.2f}; order not sent",
            )
        return quantity

    ### EVENTS ###

    def _on_account_summary(self, value: AccountValue):
        """Callback for account summary updates."""
        # Trigger full account update
        self._log(LogLevel.DEBUG, "Account summary update received")
        asyncio.create_task(self.update_account())

    def _on_portfolio_update(self, item: PortfolioItem):
        """Callback for portfolio updates."""
        # Trigger full positions update
        self._log(LogLevel.DEBUG, "Portfolio update received")
        asyncio.create_task(self.update_positions())

    def _on_position(self, position: PortfolioItem):
        """Callback for position updates."""
        # Trigger full positions update
        self._log(LogLevel.DEBUG, "Position update received")

    def _on_pnl(self, pnl: PnL):
        """Callback for account daily P&L updates."""
        self.daily_pnl = pnl.dailyPnL or 0.0
        if self.account:
            self.account.daily_pnl = self.daily_pnl
            if self.on_account_update:
                self.on_account_update(self.account)

    def _on_pnl_single(self, pnl: PnLSingle):
        """Callback for real-time per-position P&L updates."""
        position = self.positions.get(pnl.conId)
        if not position:
            return

        # Fields IB hasn't populated for this tick must be filtered out, or
        # a field like realizedPnL (which doesn't change every tick)
        # intermittently overwrites the real P&L with ~1.8e308.
        if is_set(pnl.unrealizedPnL):
            position.unrealized_pnl = pnl.unrealizedPnL
        if is_set(pnl.realizedPnL):
            position.realized_pnl = pnl.realizedPnL
        if is_set(pnl.value):
            position.market_value = pnl.value
        # The tick may come before the portfolio update that follows a fill,
        # so the closed part is recounted to match the new Realized P&L
        position.closed_value, position.closed_commission = self._closing_fills(
            self._filled_today(), position.con_id, position.quantity
        )

        if self.on_positions_update:
            self.on_positions_update(list(self.positions.values()))

    def _on_ticker_update(self, ticker: Ticker, symbol: str):
        """Callback for market data updates.

        Args:
            ticker: ib_async Ticker object with updated data.
            symbol: Stock symbol for this ticker.
        """
        try:
            quote = Quote(
                symbol=symbol,
                last_price=ticker.last if ticker.last and ticker.last > 0 else 0.0,
                bid=ticker.bid if ticker.bid and ticker.bid > 0 else 0.0,
                ask=ticker.ask if ticker.ask and ticker.ask > 0 else 0.0,
                bid_size=ticker.bidSize if ticker.bidSize else 0,
                ask_size=ticker.askSize if ticker.askSize else 0,
                volume=ticker.volume if ticker.volume else 0,
                last_update=datetime.now(),
            )

            self.quotes[symbol] = quote

            if self.on_quote_update:
                self.on_quote_update(quote)

        except Exception as e:
            self._log(LogLevel.ERROR, f"Error processing ticker update: {str(e)}")

    @staticmethod
    def _to_order(trade: Trade) -> Order:
        """The UI's view of an ib_async Trade."""
        ib_order = trade.order
        action = ib_order.action
        return Order(
            symbol=trade.contract.localSymbol or trade.contract.symbol,
            side=OrderSide.BUY if action == "BUY" else OrderSide.SELL,
            quantity=int(ib_order.totalQuantity),
            order_type=ib_order.orderType,
            order_id=ib_order.orderId,
            status=trade.orderStatus.status,
            filled_quantity=int(trade.orderStatus.filled),
            avg_fill_price=trade.orderStatus.avgFillPrice,
            limit_price=num(ib_order.lmtPrice) if ib_order.orderType in ("LMT", "STP LMT") else None,
            stop_price=num(ib_order.auxPrice) if ib_order.orderType in ("STP", "STP LMT") else None,
            tif=ib_order.tif,
            client_id=ib_order.clientId,
            perm_id=ib_order.permId,
        )

    def _working_trades(self) -> List[Trade]:
        """Every working order known, whoever placed it."""
        return [
            t
            for t in self.ib.openTrades()
            if not t.isDone() and t.order.permId not in self._gone_orders
        ]

    async def _all_open_orders(self) -> List[Trade]:
        """The open orders of every client and of TWS."""
        async with self._orders_lock:
            return await asyncio.wait_for(
                self.ib.reqAllOpenOrdersAsync(), self.orders_timeout
            )

    async def refresh_orders(self) -> None:
        """Fetch every client's open orders and push them to the UI.

        IB sends a client only its own orders and their changes, so the rest
        (placed by another API client or in TWS) have to be asked for, again
        and again: one that was filled or cancelled just stops being listed.
        """
        try:
            listed = {t.order.permId for t in await self._all_open_orders()}
            self._gone_orders = {
                t.order.permId
                for t in self.ib.openTrades()
                if t.order.clientId != self.config.client_id
                and t.order.permId not in listed
            }
            self._emit_orders()
            changed = [self._set_exits(p) for p in self.positions.values()]
            if any(changed) and self.on_positions_update:
                self.on_positions_update(list(self.positions.values()))
        except Exception as e:
            self._log(LogLevel.DEBUG, f"Could not refresh open orders: {e!r}")

    def active_orders(self) -> List[Order]:
        """Orders IB reports as still working, oldest first, with the orders
        of a Bracket together: its Open (while working), Stop Loss, Take
        Profit. A Bracket goes where its oldest order does."""
        trades = sorted(
            self._working_trades(),
            key=lambda t: (t.order.permId, t.order.orderId),
        )
        parents = {
            (t.contract.conId, t.order.clientId, t.order.parentId)
            for t in trades
            if t.order.parentId
        }

        def bracket_key(trade: Trade) -> tuple:
            con_id, order = trade.contract.conId, trade.order
            own = (con_id, order.clientId, order.orderId)
            if order.parentId:
                return (con_id, order.clientId, order.parentId)
            if order.orderId and own in parents:
                return own
            if order.ocaGroup:
                return (con_id, order.ocaGroup)
            return own if order.orderId else (con_id, "perm", order.permId)

        brackets: Dict[tuple, List[Trade]] = {}
        for trade in trades:
            brackets.setdefault(bracket_key(trade), []).append(trade)

        orders: List[Order] = []
        for key, members in brackets.items():
            rows = []
            for trade in members:
                order = self._to_order(trade)
                is_open = (trade.contract.conId, order.client_id, order.order_id) == key
                if len(members) > 1 and not is_open:
                    if order.order_type.startswith(("STP", "TRAIL")):
                        order.leg = "SL"
                    elif order.order_type == "LMT":
                        order.leg = "TP"
                    order.tree = "├"
                rows.append(order)
            # Stable: the Open, then Stop Losses, then Take Profits
            rows.sort(key=lambda o: (bool(o.tree), o.leg != "SL"))
            if rows[-1].tree:
                rows[-1].tree = "└"
            orders += rows
        return orders

    def _emit_orders(self, *_):
        """Push the snapshot of working orders to the UI."""
        if not self.on_orders_update:
            return
        try:
            self.on_orders_update(self.active_orders())
        except Exception as e:
            self._log(LogLevel.ERROR, f"Error processing order status: {str(e)}")

    def _on_ib_error(self, req_id: int, code: int, text: str, *_):
        """Log what IB says about an order: ib_async only logs it to stderr,
        which the TUI hides."""
        # IB reports errors on this client's own order ids
        trade = next(
            (
                t
                for t in self.ib.trades()
                if t.order.orderId == req_id
                and t.order.clientId == self.config.client_id
            ),
            None,
        )
        if req_id <= 0 or trade is None:
            return
        name = trade.contract.localSymbol or trade.contract.symbol
        # 202 confirms a cancel, including the ones trade-kit asks for
        level = LogLevel.DEBUG if code == 202 else LogLevel.WARNING
        self._log(level, f"IB {code} on order [{req_id}] {name}: {text}")

    def _on_order_status(self, trade: Trade, *_):
        """Callback for order events (new, open, status): refresh the orders
        panel, and the positions' SL/TP when they changed."""
        self._log(LogLevel.DEBUG, "Order status update received")
        self._emit_orders()
        try:
            changed = [self._set_exits(p) for p in self.positions.values()]
            if any(changed) and self.on_positions_update:
                self.on_positions_update(list(self.positions.values()))
        except Exception as e:
            self._log(LogLevel.ERROR, f"Error processing order status: {str(e)}")

    async def cancel_order(self, selected: Order) -> bool:
        """Cancel a working order, matched by client and id, since order ids
        repeat across clients. Refuses (WARNING) one trade-kit can't
        manage, such as an order placed by hand in TWS."""
        trade = next(
            (
                t
                for t in self._working_trades()
                if self._to_order(t).row_key == selected.row_key
            ),
            None,
        )
        if trade is None:
            return False
        name = trade.contract.localSymbol or trade.contract.symbol
        if not self._manageable(trade.order):
            self._log(
                LogLevel.WARNING,
                f"{trade.order.orderType} on {name} was placed outside trade-kit; "
                "cancel it in TWS, or run trade-kit with IB_CLIENT_ID=0",
            )
            return False
        self.ib.cancelOrder(trade.order)
        self._log(
            LogLevel.INFO,
            f"Cancelling {trade.order.orderType} [{trade.order.orderId}] on {name}",
        )
        if not await self._wait_until_done([trade], self.cancel_timeout):
            self._log(
                LogLevel.ERROR,
                f"IB did not confirm cancelling {trade.order.orderType} "
                f"[{trade.order.orderId}] on {name}",
            )
            return False
        self._emit_orders()
        return True
