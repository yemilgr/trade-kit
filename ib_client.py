"""Interactive Brokers client wrapper using ib_async."""

import asyncio
from datetime import datetime
from typing import Callable, Optional, List, Dict
from ib_async import IB, Stock, MarketOrder, LimitOrder, AccountValue, PortfolioItem, Ticker, Trade, Option, OptionChain

from ib_config import IBConfig
from models import Account, Position, Quote, Order, Opt, OrderSide, LogMessage, LogLevel
from algo import get_best_option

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
            self.ib.updatePortfolioEvent += self._on_portfolio_update
            self.ib.positionEvent += self._on_position
            self.ib.orderStatusEvent += self._on_order_status

            # Request initial data
            # self.ib.managedAccounts()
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

            if self.on_account_update:
                self.on_account_update(self.account)

        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to update account: {str(e)}")

    async def update_positions(self):
        """Request and update positions."""
        if not self.connected:
            return

        try:
            portfolio_items: List[PortfolioItem] = self.ib.portfolio()

            self.positions.clear()
            positions_list = []

            for item in portfolio_items:
                position = Position(
                    symbol=item.contract.symbol,
                    localSymbol=item.contract.localSymbol,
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

    async def get_stock(self, symbol: str) -> Optional[Stock]:
        """Retrieve the Ticker object for a given stock symbol.
        Args:
            symbol: Stock symbol to get ticker for.
        """

        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return None

        try:
            contract = Stock(symbol, "SMART", "USD")
            await self.ib.qualifyContracts(contract)
            return contract
        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to retrieve ticker for {symbol}: {str(e)}")
            return None

    async def get_options_chain(self, symbol: str, right: str = "C", moneyness: str = "OTM", num_options: int = 10) -> List[Opt]:
        """Retrieve options chain for a given symbol.
        Args:
            symbol: Stock symbol to get options for.
            right: "C" for calls, "P" for puts.
            moneyness: "ITM", "ATM", or "OTM" to filter options.
            num_options: Number of options to return.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return []

        # normalize inputs
        symbol = symbol.upper()
        right = right.upper()
        moneyness = moneyness.upper()

        stock = await self.get_stock(symbol)
        if not stock:
            self._log(LogLevel.ERROR, f"No market data for {symbol}")
            return []
        
        try:
            # 1 - get stock ticker to determine current price
            [stock_ticker] = self.ib.reqTickers(stock)
            ticker_current_price = stock_ticker.marketPrice()

            # 2 - request option chains
            chains = await self.ib.reqSecDefOptParams(
                underlyingSymbol=symbol,
                futFopExchange="",
                underlyingSecType=stock.secType,
                underlyingConId=stock.conId,
            )

            if not chains:
                self._log(LogLevel.ERROR, f"No options chains found for {symbol}")
                return []

            #  3 - select the first chain (usually the relevant one)
            chain = next(c for c in chains if c.tradingClass == symbol and c.exchange == "SMART")

            # 4 - select the nearest expiration
            expiration = sorted(chain.expirations)[0]

            # 5 - sort strikes based on moneyness
            strikes = sorted(chain.strikes)

            if moneyness == "OTM":
                if right == "C": # Call
                    filtered_strikes = [s for s in all_strikes if s > ticker_current_price]
                else:  # Put
                    filtered_strikes = [s for s in all_strikes if s < ticker_current_price]
                    filtered_strikes.reverse()
            elif moneyness == "ITM":
                if right == "C":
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

            if not filtered_strikes:
                self._log(LogLevel.ERROR, f"No strikes found for {symbol} with specified moneyness")
                return []
            
            # 6 - select top N strikes
            selected_strikes = filtered_strikes[:num_options]

            # 7 - create Options contracts and request market data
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

            # 8 - Qualify contracts and get market data
            qualified_contracts = self.ib.qualifyContracts(*option_contracts)
            qualified_contracts = [opt for opt in qualified_contracts if opt is not None]

            # 9 - Request market data for each option and build Opt objects
            options_tickers = self.ib.reqTickers(*qualified_contracts)
            option_list = []

            for opt_ticker in options_tickers:
                option_list.append(
                    Opt(
                        symbol=symbol,
                        contract=opt_ticker.contract,
                        close=opt_ticker.close if opt_ticker.close else 0.0,
                        bid=opt_ticker.bid if opt_ticker.bid else 0.0,
                        ask=opt_ticker.ask if opt_ticker.ask else 0.0,
                        volume=opt_ticker.volume if opt_ticker.volume else 0,
                        greeks=opt_ticker.modelGreeks
                    )
                )

            return option_list
        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to retrieve options chain for {symbol}: {str(e)}")
            return []

    async def place_order(self, symbol: str, side: OrderSide, quantity: int) -> Optional[Order]:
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

    async def place_best_option_order(self, symbol: str, side: OrderSide = OrderSide.BUY, right: str = "C", quantity: int = 1) -> Optional[Order]:
        """Place a limit order for best available option contract.
        Args:
            symbol: Stock symbol to trade options for.
            right: "C" for call, "P" for put.
            quantity: Number of contracts to buy.
        Returns:
            Order object if submitted successfully, None otherwise.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return None
        
        try:
            options = await self.get_options_chain(symbol, right=right, moneyness="OTM", num_options=20)
            if not options:
                self._log(LogLevel.ERROR, f"No options available for {symbol}")
                return None

            # Select the first option as the best available
            option = get_best_option(options)
            if not option:
                self._log(LogLevel.ERROR, f"No suitable options found for {symbol}")
                return None

            # Qualify the contract
            await self.ib.qualifyContracts(option.contract)
            
            # Create market order
            ib_order = LimitOrder(action="BUY", totalQuantity=quantity, lmtPrice=option.ask)

            # Place order
            trade = self.ib.placeOrder(option.contract, ib_order)

            # Create our order object
            order = Order(
                symbol=symbol,
                side=OrderSide.BUY,
                quantity=quantity,
                order_type="LMT",
                order_id=trade.order.orderId,
                status=trade.orderStatus.status,
                submit_time=datetime.now(),
            )

            self._log(
                LogLevel.INFO,
                f"Option order placed: BUY {quantity} {symbol} {right} @ LMT (ID: {order.order_id})",
            )

            return order
        except Exception as e:
            self._log(LogLevel.ERROR, f"Failed to place option order: {str(e)}")
            return None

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
        self._log(LogLevel.DEBUG, "Order status update received")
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
