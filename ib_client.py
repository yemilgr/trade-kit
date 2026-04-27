"""Interactive Brokers client wrapper using ib_async."""

import asyncio
from datetime import datetime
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
    Ticker,
    Trade,
    Option,
    OptionChain,
)

from ib_config import IBConfig
from models import Account, Position, Quote, Order, Opt, OrderSide, LogMessage, LogLevel, LogLevelValue, WatchlistItem
from opt_utils import best_opt
from watchlist import WatchlistAnalyzer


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
        self.on_watchlist_update: Optional[Callable[[Dict[str, WatchlistItem]], None]] = None

        # State
        self.account: Optional[Account] = None
        self.positions: Dict[str, Position] = {}
        self.quotes: Dict[str, Quote] = {}
        self.subscribed_symbols: set = set()

        # Watchlist state
        self._watchlist_analyzer: Optional[WatchlistAnalyzer] = None
        self._depth_tickers: Dict[str, object] = {}  # symbol -> depth Ticker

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

        log_msg = LogMessage(timestamp=datetime.now(),
                             level=level, message=message)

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
            self._log(LogLevel.INFO, f"Connected to IB ({mode} mode)")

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
            account_dict: Dict[str, str] = {
                av.tag: av.value for av in account_values
            }
            net_liquidation = next((v for v in account_values if v.tag == "NetLiquidationByCurrency" and v.currency == "BASE"), None).value
            cash_balance = next((v for v in account_values if v.tag == "CashBalance" and v.currency == "BASE"), None).value

            self.account = Account(
                account_id=account_dict.get("AccountCode", ""),
                # net_liquidation=float(account_dict.get("NetLiquidation", "0")),
                # cash_balance=float(account_dict.get("CashBalance", "0")),
                net_liquidation=float(net_liquidation),
                cash_balance=float(cash_balance),
                buying_power=float(account_dict.get("BuyingPower", "0")),
                currency=account_dict.get("Currency", "USD"),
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
            self._log(LogLevel.ERROR,
                      f"Failed to subscribe to {symbol}: {str(e)}")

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
            self._log(LogLevel.ERROR,
                      f"Failed to unsubscribe from {symbol}: {str(e)}")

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

    async def get_quote(self, symbol: str) -> Optional[Quote]:
        """Retrieve real-time market quote for a given symbol.
        Args:
            symbol: Stock symbol to get quote for.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return None

        try:
            contract = Stock(symbol, "SMART", "USD")
            ticker = self.ib.reqMktData(contract, "", False, False)

            # Wait briefly for data to populate
            await asyncio.sleep(1)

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

    ###

    async def get_opt_chain(
        self,
        symbol: str,
        right: str = "C",
        moneyness: str = "OTM",
        num_options: int = 10,
    ) -> List[Opt]:
        """Retrieve options chain for a given stock symbol.

        Args:
            symbol (str): The stock symbol to retrieve the options chain for.
            right (str): Option right, either "c" for calls or "p" for puts.
            moneyness (str): "ITM", "OTM", or "ALL" to filter options.
            num_options (int): Number of options to retrieve.
        Returns:
            List[Opt]: List of options contracts with details.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return []

        # Step 1: Create and qualify the stock contract
        symbol = symbol.upper()
        right = right.upper()
        stock = Stock(symbol, "SMART", "USD")
        await self.ib.qualifyContractsAsync(stock)
        self._log(
            LogLevel.INFO, f"Qualified stock: {stock.symbol} (conId: {stock.conId})"
        )

        # Get current stock price
        [stock_ticker] = await self.ib.reqTickersAsync(stock)
        ticker_current_price = stock_ticker.marketPrice()
        self._log(LogLevel.INFO,
                  f"Current price of {symbol}: {ticker_current_price}")

        # Step 2: Get option chains
        chains = await self.ib.reqSecDefOptParamsAsync(
            underlyingSymbol=stock.symbol,
            futFopExchange="",
            underlyingSecType=stock.secType,
            underlyingConId=stock.conId,
        )

        if not chains:
            self._log(LogLevel.ERROR, f"No option chains found for {symbol}")
            return []

        # Use the first chain (usually the primary exchange)
        # chain = chains[0]
        chain = next(
            c for c in chains if c.tradingClass == symbol and c.exchange == "SMART"
        )
        self._log(LogLevel.INFO,
                  f"Using option chain from exchange: {chain.exchange}")

        # Step 3: Select expiration (first available, usually nearest)
        expiration = sorted(chain.expirations)[0]
        self._log(LogLevel.INFO, f"Selected expiration: {expiration}")

        # Step 4: Filter strikes based on moneyness
        all_strikes = sorted(chain.strikes)

        if moneyness == "OTM":
            if right == "C":  # Call
                filtered_strikes = [
                    s for s in all_strikes if s > ticker_current_price]
            else:  # Put
                filtered_strikes = [
                    s for s in all_strikes if s < ticker_current_price]
                filtered_strikes.reverse()
        elif moneyness == "ITM":
            if right == "C":  # Call
                filtered_strikes = [
                    s for s in all_strikes if s < ticker_current_price]
                filtered_strikes.reverse()
            else:  # Put
                filtered_strikes = [
                    s for s in all_strikes if s > ticker_current_price]
        elif moneyness == "ATM":
            filtered_strikes = sorted(
                all_strikes, key=lambda x: abs(x - ticker_current_price)
            )
        else:  # 'ALL'
            filtered_strikes = all_strikes

        # Select the requested number of strikes
        if not filtered_strikes:
            self._log(LogLevel.ERROR, f"No {moneyness} strikes found!")
            return []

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
        qualified_options = [
            opt for opt in qualified_options if opt is not None]
        self._log(
            LogLevel.INFO, f"Qualified {len(qualified_options)} option contracts."
        )

        # Step 7: Get market data for the options
        # option_tickers: List[Ticker] = await self.ib.reqTickersAsync(*qualified_options)

        option_tickers: List[Ticker] = []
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
        await asyncio.sleep(2)

        option_list: List[Opt] = []
        for opt_ticker in option_tickers:
            option_contract = opt_ticker.contract
            option_list.append(
                Opt(
                    local_symbol=option_contract.localSymbol,
                    symbol=option_contract.symbol,
                    strike=option_contract.strike,
                    right=option_contract.right,
                    expiration=option_contract.lastTradeDateOrContractMonth,
                    close=opt_ticker.close,
                    bid=opt_ticker.bid,
                    ask=opt_ticker.ask,
                    volume=opt_ticker.volume or (
                        opt_ticker.callVolume if right == "C" else opt_ticker.putVolume
                    ),
                    delta=(
                        opt_ticker.modelGreeks.delta if opt_ticker.modelGreeks else 0.0
                    ),
                    gamma=(
                        opt_ticker.modelGreeks.gamma if opt_ticker.modelGreeks else 0.0
                    ),
                    theta=(
                        opt_ticker.modelGreeks.theta if opt_ticker.modelGreeks else 0.0
                    ),
                    vega=(
                        opt_ticker.modelGreeks.vega if opt_ticker.modelGreeks else 0.0
                    ),
                    implied_volatility=(
                        opt_ticker.modelGreeks.impliedVol if opt_ticker.modelGreeks else opt_ticker.impliedVolatility or 0.0
                    ),
                    open_interest=(
                        opt_ticker.callOpenInterest if right == "C" else opt_ticker.putOpenInterest
                    ),
                )
            )

        for option in option_list:
            self._log(LogLevel.DEBUG, str(option))

        return option_list or []

    async def place_opt_order(
        self,
        option_chain: List[Opt],
        action: str,  # "BUY" or "SELL"
        order_type: str = "LMT",
        quantity: Optional[int] = None,
        budget: Optional[float] = None,
    ) -> Dict[str, Trade]:
        """Place a limit order for an option contract.

        Args:
            option (Opt): The option object to trade
            action (str): Order action - "BUY" or "SELL"
            quantity (int): Number of contracts to trade

        Returns:
            Trade: The placed trade object containing order details
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return {}

        option = best_opt(options=option_chain, budget=budget)
        if not option:
            self._log(LogLevel.ERROR, "No suitable option found to place order")
            return {}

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
        self._log(LogLevel.INFO,
                  f"Qualified option: {option_contract.localSymbol}")

        # 3- Create order
        lmt_price = option.ask if action.upper() == "BUY" else option.bid

        # Calculate quantity based on budget and limit price
        quantity = quantity or (budget // (lmt_price * 100))

        self._log(
            LogLevel.INFO,
            f"Placing {order_type} order: {action} {quantity} contracts on {option.local_symbol}",
        )

        if order_type.upper() == "MKT":
            order = MarketOrder(action=action, totalQuantity=quantity)
        elif order_type.upper() == "LMT":
            order = LimitOrder(
                action=action, totalQuantity=quantity, lmtPrice=lmt_price)
        else:
            raise ValueError(f"Unsupported order type: {order_type}")

        order.orderId = self.ib.client.getReqId()
        order.transmit = False
        order.tif = "GTC"

        # 4- Create take profit and stop loss orders
        oposite_action = "SELL" if action.upper() == "BUY" else "BUY"

        # Stop loss
        if self.config.sl_percent():
            sl_price = lmt_price - \
                round((lmt_price * self.config.sl_percent() / 100), 2)
            stopLoss = StopOrder(action=oposite_action,
                                 totalQuantity=quantity, stopPrice=sl_price)
            stopLoss.orderId = self.ib.client.getReqId()
            stopLoss.parentId = order.orderId
            stopLoss.transmit = False if self.config.tp_percent(
            ) else True  # Transmit later if TP exists
            stopLoss.tif = "GTC"

        # Take profit
        if self.config.tp_percent():
            tp_limit_price = lmt_price + \
                round((lmt_price * self.config.tp_percent() / 100), 2)
            takeProfit = LimitOrder(
                action=oposite_action, totalQuantity=quantity, lmtPrice=tp_limit_price)
            takeProfit.orderId = self.ib.client.getReqId()
            takeProfit.parentId = order.orderId
            takeProfit.transmit = True  # Final order in the bracket
            takeProfit.tif = "GTC"

        if not self.config.sl_percent() or not self.config.tp_percent():
            order.transmit = True  # No bracket, transmit immediately

        # 5- Place the orders bracket
        trades = {}
        trades["main"] = self.ib.placeOrder(
            contract=option_contract, order=order)
        if self.config.sl_percent():
            trades["stop_loss"] = self.ib.placeOrder(
                contract=option_contract, order=stopLoss)
        if self.config.tp_percent():
            trades["take_profit"] = self.ib.placeOrder(
                contract=option_contract, order=takeProfit)

        # wait for orders to be processed
        await asyncio.sleep(2)

        self._log(
            LogLevel.INFO, f"{order_type} [{trades['main'].order.orderId}] : {action} {quantity} @ ${lmt_price:.2f}")

        if self.config.sl_percent():
            self._log(
                LogLevel.INFO, f" - SL [{trades['stop_loss'].order.orderId}]: {oposite_action} @ ${sl_price:.2f}")
        if self.config.tp_percent():
            self._log(
                LogLevel.INFO, f" - TP [{trades['take_profit'].order.orderId}]: {oposite_action} @ ${tp_limit_price:.2f}")

        return trades

    ### Watchlist ###

    async def subscribe_watchlist(
        self,
        symbols: List[str],
        thresholds: Optional[Dict[str, int]] = None,
        on_alert: Optional[Callable] = None,
    ) -> None:
        """Subscribe to market data + DOM for watchlist flow analysis.

        Args:
            symbols: List of stock symbols to watch.
            thresholds: Optional per-symbol DOM wall size thresholds.
            on_alert: Optional callback(symbol, signal) fired on absorption/pressure alerts.
        """
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return

        self._watchlist_analyzer = WatchlistAnalyzer(
            symbols=symbols,
            thresholds=thresholds,
            on_alert=on_alert,
        )

        for symbol in symbols:
            try:
                contract = Stock(symbol, "SMART", "USD")
                qualified = await self.ib.qualifyContractsAsync(contract)
                if not qualified:
                    self._log(LogLevel.WARNING, f"Could not qualify {symbol}, skipping")
                    continue

                contract = qualified[0]

                # Market data with tick 233 (shortTermVolume) for absorption detection
                mkt_ticker = self.ib.reqMktData(contract, "233", False, False)
                mkt_ticker.updateEvent += lambda t, s=symbol: self._on_watchlist_ticker(t, s)

                # DOM / Level 2 for ratio + walls
                depth_ticker = self.ib.reqMktDepth(contract, numRows=10)
                depth_ticker.updateEvent += lambda t, s=symbol: self._on_watchlist_depth(t, s)
                self._depth_tickers[symbol] = depth_ticker

                self._log(LogLevel.INFO, f"Watchlist: subscribed to {symbol}")

            except Exception as e:
                self._log(LogLevel.ERROR, f"Watchlist: failed to subscribe {symbol}: {e}")

    async def unsubscribe_watchlist(self) -> None:
        """Cancel all watchlist market data and DOM subscriptions."""
        if not self._watchlist_analyzer:
            return

        for symbol in list(self._watchlist_analyzer.state.keys()):
            try:
                contract = Stock(symbol, "SMART", "USD")
                self.ib.cancelMktData(contract)
                if symbol in self._depth_tickers:
                    self.ib.cancelMktDepth(contract)
            except Exception as e:
                self._log(LogLevel.ERROR, f"Watchlist: error unsubscribing {symbol}: {e}")

        self._depth_tickers.clear()
        self._watchlist_analyzer = None
        self._log(LogLevel.INFO, "Watchlist: all subscriptions cancelled")

    async def add_watchlist_symbol(self, symbol: str) -> None:
        """Add a single symbol to the running watchlist."""
        if not self.connected:
            self._log(LogLevel.ERROR, "Not connected to IB")
            return

        if self._watchlist_analyzer is None:
            self._watchlist_analyzer = WatchlistAnalyzer(symbols=[])

        if symbol in self._watchlist_analyzer.state:
            self._log(LogLevel.WARNING, f"Watchlist: {symbol} already tracked")
            return

        self._watchlist_analyzer.add_symbol(symbol)

        try:
            contract = Stock(symbol, "SMART", "USD")
            qualified = await self.ib.qualifyContractsAsync(contract)
            if not qualified:
                self._watchlist_analyzer.remove_symbol(symbol)
                self._log(LogLevel.WARNING, f"Watchlist: could not qualify {symbol}")
                return

            contract = qualified[0]

            mkt_ticker = self.ib.reqMktData(contract, "233", False, False)
            mkt_ticker.updateEvent += lambda t, s=symbol: self._on_watchlist_ticker(t, s)

            depth_ticker = self.ib.reqMktDepth(contract, numRows=10)
            depth_ticker.updateEvent += lambda t, s=symbol: self._on_watchlist_depth(t, s)
            self._depth_tickers[symbol] = depth_ticker

            self._log(LogLevel.INFO, f"Watchlist: added {symbol}")

        except Exception as e:
            self._watchlist_analyzer.remove_symbol(symbol)
            self._log(LogLevel.ERROR, f"Watchlist: failed to add {symbol}: {e}")

    async def remove_watchlist_symbol(self, symbol: str) -> None:
        """Remove a single symbol from the running watchlist."""
        if not self._watchlist_analyzer or symbol not in self._watchlist_analyzer.state:
            return

        try:
            contract = Stock(symbol, "SMART", "USD")
            self.ib.cancelMktData(contract)
            if symbol in self._depth_tickers:
                self.ib.cancelMktDepth(contract)
                del self._depth_tickers[symbol]
        except Exception as e:
            self._log(LogLevel.ERROR, f"Watchlist: error removing {symbol}: {e}")

        self._watchlist_analyzer.remove_symbol(symbol)
        self._log(LogLevel.INFO, f"Watchlist: removed {symbol}")

        if self.on_watchlist_update:
            self.on_watchlist_update(self._watchlist_analyzer.state)

    def _on_watchlist_ticker(self, ticker: Ticker, symbol: str) -> None:
        """Handle market data update for watchlist absorption detection."""
        if not self._watchlist_analyzer:
            return
        self._watchlist_analyzer.on_ticker(ticker, symbol)
        if self.on_watchlist_update:
            self.on_watchlist_update(self._watchlist_analyzer.state)

    def _on_watchlist_depth(self, ticker: Ticker, symbol: str) -> None:
        """Handle DOM update for watchlist flow analysis."""
        if not self._watchlist_analyzer:
            return
        self._watchlist_analyzer.on_depth(ticker, symbol)
        if self.on_watchlist_update:
            self.on_watchlist_update(self._watchlist_analyzer.state)

    ### Events ###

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
            self._log(LogLevel.ERROR,
                      f"Error processing ticker update: {str(e)}")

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
            self._log(LogLevel.ERROR,
                      f"Error processing order status: {str(e)}")
