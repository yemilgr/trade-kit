"""Interactive Brokers client wrapper using ib_async."""

import asyncio
from datetime import datetime
from typing import Callable, Optional, List, Dict
from ib_async import IB, Stock, MarketOrder, AccountValue, PortfolioItem, Ticker, Trade

from config import IBConfig
from models import Account, Position, Quote, Order, OrderSide, LogMessage, LogLevel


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

        # Callbacks for UI updates
        self.on_log: Optional[Callable[[LogMessage], None]] = None
        self.on_account_update: Optional[Callable[[Account], None]] = None
        self.on_positions_update: Optional[Callable[[List[Position]], None]] = None
        self.on_quote_update: Optional[Callable[[Quote], None]] = None
        self.on_order_update: Optional[Callable[[Order], None]] = None

        # State
        self.account: Optional[Account] = None
        self.positions: Dict[str, Position] = {}
        self.quotes: Dict[str, Quote] = {}
        self.subscribed_symbols: set = set()

    def _log(self, level: LogLevel, message: str):
        """Internal logging method.

        Args:
            level: Log severity level.
            message: Log message content.
        """
        log_msg = LogMessage(timestamp=datetime.now(), level=level, message=message)
        if self.on_log:
            self.on_log(log_msg)

    async def connect(self) -> bool:
        """Connect to Interactive Brokers TWS/Gateway.

        Returns:
            bool: True if connection successful, False otherwise.
        """
        try:
            self._log(LogLevel.INFO, f"Connecting to {self.config}...")
            await self.ib.connectAsync(
                host=self.config.host,
                port=self.config.port,
                clientId=self.config.client_id,
                timeout=10,
            )
            self.connected = True
            mode = "PAPER" if self.config.is_paper_trading else "LIVE"
            self._log(LogLevel.SUCCESS, f"Connected to IB ({mode} mode)")

            self.ib.reqMarketDataType(1)  # 1 = Live (Real) Market Data

            # Set up event handlers
            self.ib.accountSummaryEvent += self._on_account_summary
            self.ib.positionEvent += self._on_position
            self.ib.orderStatusEvent += self._on_order_status

            # Request initial data
            await self.update_account()
            await self.update_positions()

            return True

        except Exception as e:
            self.connected = False
            self._log(LogLevel.ERROR, f"Connection failed: {str(e)}")
            return False

    async def disconnect(self):
        """Disconnect from Interactive Brokers."""
        if self.ib.isConnected():
            self.ib.disconnect()
            self.connected = False
            self._log(LogLevel.INFO, "Disconnected from IB")

    async def update_account(self):
        """Request and update account information."""
        if not self.connected:
            return

        try:
            # Request account summary
            account_values = self.ib.accountValues()
            account_dict: Dict[str, str] = {av.tag: av.value for av in account_values}
            self.account = Account(
                account_id=account_dict.get("AccountCode", ""),
                net_liquidation=float(account_dict.get("NetLiquidation", "0")),
                cash_balance=float(account_dict.get("CashBalance", "0")),
                buying_power=float(account_dict.get("BuyingPower", "0")),
            )
            
            # Parse account data
            # account_id = None
            # cash = 0.0
            # net_liq = 0.0
            # buying_power = 0.0

            # for av in account_values:
            #     if av.tag == "AccountCode":
            #         account_id = av.value
            #     elif av.tag == "TotalCashBalance" and av.currency == "USD":
            #         cash = float(av.value)
            #     elif av.tag == "NetLiquidation" and av.currency == "USD":
            #         net_liq = float(av.value)
            #     elif av.tag == "BuyingPower" and av.currency == "USD":
            #         buying_power = float(av.value)

            # if not account_id:
            #     # Fallback to managed accounts
            #     accounts = self.ib.managedAccounts()
            #     account_id = accounts[0] if accounts else "Unknown"

            # self.account = Account(
            #     account_id=account_id,
            #     cash_balance=cash,
            #     net_liquidation=net_liq,
            #     buying_power=buying_power,
            # )

            if self.on_account_update:
                self.on_account_update(self.account)

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to update account: {str(e)}")

    async def update_positions(self):
        """Request and update positions."""
        if not self.connected:
            return

        try:
            portfolio_items = self.ib.portfolio()

            self.positions.clear()
            positions_list = []

            for item in portfolio_items:
                position = Position(
                    symbol=item.contract.symbol,
                    quantity=item.position,
                    avg_cost=item.averageCost,
                    market_price=item.marketPrice,
                    market_value=item.marketValue,
                    unrealized_pnl=item.unrealizedPNL,
                    realized_pnl=item.realizedPNL,
                )
                self.positions[position.symbol] = position
                positions_list.append(position)

            if self.on_positions_update:
                self.on_positions_update(positions_list)

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to update positions: {str(e)}")

    async def subscribe_market_data(self, symbol: str):
        """Subscribe to real-time market data for a symbol.

        Args:
            symbol: Stock symbol to subscribe to (e.g., "AAPL").
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return

        if symbol in self.subscribed_symbols:
            self._log(LogLevel.WARNING, f"Already subscribed to {symbol}")
            return

        try:
            contract = Stock(symbol, "SMART", "USD")

            # Request market data
            ticker = self.ib.reqMktData(contract, "", False, False)

            # Set up callback for updates
            ticker.updateEvent += lambda t: self._on_ticker_update(t, symbol)

            self.subscribed_symbols.add(symbol)
            self._log(LogLevel.INFO, f"Subscribed to market data for {symbol}")

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to subscribe to {symbol}: {str(e)}")

    async def unsubscribe_market_data(self, symbol: str):
        """Unsubscribe from market data for a symbol.

        Args:
            symbol: Stock symbol to unsubscribe from.
        """
        if symbol not in self.subscribed_symbols:
            return

        try:
            contract = Stock(symbol, "SMART", "USD")
            self.ib.cancelMktData(contract)
            self.subscribed_symbols.discard(symbol)
            self.quotes.pop(symbol, None)
            self._log(LogLevel.INFO, f"Unsubscribed from {symbol}")

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to unsubscribe from {symbol}: {str(e)}")

    async def place_order(
        self, symbol: str, side: OrderSide, quantity: int
    ) -> Optional[Order]:
        """Place a market order.

        Args:
            symbol: Stock symbol to trade.
            side: OrderSide.BUY or OrderSide.SELL.
            quantity: Number of shares to trade (positive integer).

        Returns:
            Order object if submitted successfully, None otherwise.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return None

        if quantity <= 0:
            self._log(LogLevel.ERROR, "Quantity must be positive")
            return None

        try:
            # Create contract
            contract = Stock(symbol, "SMART", "USD")

            # Create market order
            action = side.value  # "BUY" or "SELL"
            ib_order = MarketOrder(action, quantity)

            # Place order
            trade = self.ib.placeOrder(contract, ib_order)

            # Create our order object
            order = Order(
                symbol=symbol,
                side=side,
                quantity=quantity,
                order_type="MKT",
                order_id=trade.order.orderId,
                status=trade.orderStatus.status,
                submit_time=datetime.now(),
            )

            self._log(
                LogLevel.INFO,
                f"Order placed: {side.value} {quantity} {symbol} @ MKT (ID: {order.order_id})",
            )

            return order

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to place order: {str(e)}")
            return None

    def _on_account_summary(self, value: AccountValue):
        """Callback for account summary updates."""
        # Trigger full account update
        asyncio.create_task(self.update_account())

    def _on_position(self, position: PortfolioItem):
        """Callback for position updates."""
        # Trigger full positions update
        asyncio.create_task(self.update_positions())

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

    def _on_order_status(self, trade: Trade):
        """Callback for order status updates.

        Args:
            trade: ib_async Trade object with order status.
        """
        try:
            status = trade.orderStatus.status
            filled = trade.orderStatus.filled
            avg_price = trade.orderStatus.avgFillPrice

            # Determine side from order action
            action = trade.order.action
            side = OrderSide.BUY if action == "BUY" else OrderSide.SELL

            order = Order(
                symbol=trade.contract.symbol,
                side=side,
                quantity=int(trade.order.totalQuantity),
                order_type=trade.order.orderType,
                order_id=trade.order.orderId,
                status=status,
                filled_quantity=int(filled),
                avg_fill_price=avg_price,
            )

            self._log(
                LogLevel.INFO,
                f"Order update: {order.symbol} ({order.order_id}) - {status}",
            )

            if self.on_order_update:
                self.on_order_update(order)

        except Exception as e:
            self._log(LogLevel.ERROR, f"Error processing order status: {str(e)}")
