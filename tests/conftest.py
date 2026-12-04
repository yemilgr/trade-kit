"""Test doubles for the IBClient seam.

Tests drive IBClient through its public methods and observe only what it
sends to IB (orders placed / cancelled) and what it logs. FakeIB stands in
for ib_async.IB and records every outbound call in `events`, in order.
UI tests use the `app` fixture: a TradingApp that stays offline on mount.
"""

import asyncio
import itertools
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from eventkit import Event
from ib_async import (
    AccountValue,
    CommissionReport,
    ContractDetails,
    Execution,
    Fill,
    Option,
    OrderStatus,
    PortfolioItem,
    Stock,
    Ticker,
    Trade,
)

from app import TradingApp
from src.ib_client import IBClient
from src.ib_config import IBConfig
from src.models import Account, LogLevel, Opt

TRADE_ENV_VARS = (
    "ORDER_TYPE",
    "ORDER_SL_PERCENT",
    "ORDER_TP_PERCENT",
    "ORDER_TP_R",
    "ORDER_BUDGET_PERCENT",
    "ORDER_RISK_PERCENT",
    "DAILY_LOSS_PERCENT",
    "OPT_MIN_VOLUME",
    "OPT_MIN_DELTA",
    "OPT_TARGET_DELTA",
)


class FakeIB:
    def __init__(self):
        self.client = SimpleNamespace(getReqId=itertools.count(1).__next__)
        self.tickers: dict[str, Ticker] = {}
        self.option_chains: dict[str, list[SimpleNamespace]] = {}
        # Market data lines opened / cancelled, as contracts
        self.subscribed: list = []
        self.unsubscribed: list = []
        self.portfolio_items: list[PortfolioItem] = []
        # Executions this session, as ib.fills() returns them
        self.session_fills: list[Fill] = []
        self._exec_ids = itertools.count(1)
        self.open_trades: list[Trade] = []
        # Manual TWS orders a client other than 0 can't see in openTrades()
        self.tws_trades: list[Trade] = []
        self._order_ids = itertools.count(9000)
        self.events: list[tuple[str, object, object]] = []
        self._con_ids = itertools.count(1000)
        # Symbols IB can't qualify (qualifyContractsAsync returns None for them)
        self.unknown_symbols: set[str] = set()
        self.confirms_cancels = True
        # Whether the contract details' liquid hours cover now (RTH); None
        # sends no details, leaving IBClient to its own clock.
        self.market_open: bool | None = True
        self.confirms_modifies = True
        # Connection: the API port connected to, and the accounts it manages
        self.connected_port: int | None = None
        self.accounts = ["DU1"]
        # What ib.accountValues() returns: labelled as TWS sends them unless
        # a test calls gateway_account()
        self.tws_account()
        self.accountSummaryEvent = Event()
        self.updatePortfolioEvent = Event()
        self.positionEvent = Event()
        self.orderStatusEvent = Event()
        self.newOrderEvent = Event()
        self.openOrderEvent = Event()
        self.pnlEvent = Event()
        self.pnlSingleEvent = Event()
        self.errorEvent = Event()

    # Connection
    async def connectAsync(self, host, port, clientId, timeout):
        self.connected_port = port

    def isConnected(self):
        return self.connected_port is not None

    def disconnect(self):
        self.connected_port = None

    def managedAccounts(self):
        return self.accounts

    def reqMarketDataType(self, marketDataType):
        pass

    def accountValues(self):
        return self.account_values

    def tws_account(self, net_liquidation="10000", cash="10000", buying_power="40000"):
        """accounts[0]'s values as TWS labels them: net liquidation and cash
        in the BASE currency."""
        account = self.accounts[0]
        self.account_values = [
            AccountValue(account, "AccountCode", account, "", ""),
            AccountValue(
                account, "NetLiquidationByCurrency", net_liquidation, "BASE", ""
            ),
            AccountValue(account, "CashBalance", cash, "BASE", ""),
            AccountValue(account, "BuyingPower", buying_power, "USD", ""),
        ]

    def gateway_account(
        self,
        net_liquidation="10000",
        cash="10000",
        buying_power="40000",
        usd_net_liquidation=None,
        usd_cash=None,
    ):
        """accounts[0]'s values as a paper Gateway sent them (2026-10-19):
        net liquidation and cash prefixed $LEDGER- and sent in BASE and in
        USD (the usd_ amounts, else the BASE ones), plus the USD amounts as
        NetLiquidation and TotalCashValue, which trade-kit doesn't read."""
        account = self.accounts[0]
        self.account_values = [
            AccountValue(account, "AccountCode", account, "", ""),
            AccountValue(account, "BuyingPower", buying_power, "USD", ""),
        ]
        for tag, usd_tag, base, usd in (
            (
                "NetLiquidationByCurrency",
                "NetLiquidation",
                net_liquidation,
                usd_net_liquidation,
            ),
            ("CashBalance", "TotalCashValue", cash, usd_cash),
        ):
            usd = usd or base
            self.account_values += [
                AccountValue(account, f"$LEDGER-{tag}", base, "BASE", ""),
                AccountValue(account, f"$LEDGER-{tag}", usd, "USD", ""),
                AccountValue(account, usd_tag, usd, "USD", ""),
            ]

    def reqPnL(self, account):
        pass

    # Market data
    def set_quote(self, symbol, bid=float("nan"), ask=float("nan"), last=float("nan")):
        # Ticker resets price fields in __post_init__, so set them afterwards.
        ticker = Ticker()
        ticker.bid, ticker.ask, ticker.last = bid, ask, last
        self.tickers[symbol] = ticker

    def set_option_chain(self, symbol, strikes, expirations):
        self.option_chains[symbol] = [
            SimpleNamespace(
                exchange="SMART",
                tradingClass=symbol,
                strikes=strikes,
                expirations=expirations,
            )
        ]

    # Real ib_async keys tickers by hash(contract), which raises for a
    # contract without a conId, so market data needs a qualified contract.
    def reqMktData(self, contract, *args, **kwargs):
        hash(contract)
        self.subscribed.append(contract)
        if contract.secType == "OPT":
            return Ticker(contract=contract)
        return self.tickers.get(contract.symbol, Ticker())

    def cancelMktData(self, contract):
        hash(contract)
        self.unsubscribed.append(contract)

    async def reqTickersAsync(self, *contracts):
        for contract in contracts:
            hash(contract)
        return [self.tickers.get(contract.symbol, Ticker()) for contract in contracts]

    async def reqContractDetailsAsync(self, contract):
        if self.market_open is None:
            return []
        now = datetime.now(timezone.utc)
        if self.market_open:
            start, end = now - timedelta(hours=1), now + timedelta(hours=1)
        else:
            start, end = now + timedelta(hours=1), now + timedelta(hours=7)
        fmt = "%Y%m%d:%H%M"
        return [
            ContractDetails(
                contract=contract,
                timeZoneId="UTC",
                liquidHours=f"{start:{fmt}}-{end:{fmt}}",
            )
        ]

    async def reqSecDefOptParamsAsync(self, underlyingSymbol, *args, **kwargs):
        return self.option_chains.get(underlyingSymbol, [])

    async def qualifyContractsAsync(self, *contracts):
        qualified = []
        for contract in contracts:
            if contract.symbol in self.unknown_symbols:
                qualified.append(None)
                continue
            if not contract.conId:
                contract.conId = next(self._con_ids)
            qualified.append(contract)
        return qualified

    # Portfolio / orders
    def hold(self, symbol, quantity, con_id, avg_cost=0.0, realized_pnl=0.0):
        contract = Stock(symbol, "NASDAQ", "USD", conId=con_id, localSymbol=symbol)
        self.portfolio_items.append(
            PortfolioItem(
                contract, quantity, 0.0, 0.0, avg_cost, 0.0, realized_pnl, "DU1"
            )
        )

    def fill(
        self,
        con_id,
        side,
        shares,
        price,
        time=None,
        client_id=1,
        commission=0.0,
        multiplier="",
    ):
        """An execution on con_id this session ("BOT" / "SLD") at a price
        per share, now unless time is given. ib_async timestamps fills in
        UTC; its commission reads 0.0 until IB reports one. An option's
        contract carries its multiplier ("100"), a stock's is blank."""
        execution = Execution(
            execId=f"{next(self._exec_ids)}",
            time=time or datetime.now(timezone.utc),
            side=side,
            shares=shares,
            price=price,
            clientId=client_id,
        )
        if multiplier:
            contract = Option(conId=con_id, multiplier=multiplier)
        else:
            contract = Stock(conId=con_id)
        self.session_fills.append(
            Fill(
                contract,
                execution,
                CommissionReport(commission=commission),
                execution.time,
            )
        )

    def fills(self):
        return self.session_fills

    def reqPnLSingle(self, account, modelCode, conId):
        pass

    def cancelPnLSingle(self, account, modelCode, conId):
        pass

    def resting_order(self, contract, order, client_id=1):
        """An open order placed through the API by client_id (trade-kit is 1)."""
        order.clientId = client_id
        # IB gives every API order an id
        order.orderId = order.orderId or next(self._order_ids)
        trade = Trade(
            contract=contract, order=order, orderStatus=OrderStatus(status="Submitted")
        )
        self.open_trades.append(trade)
        return trade

    def tws_order(self, contract, order, visible=False):
        """An open order placed by hand in TWS: client 0, no order id until
        bound. Only client 0 sees it in openTrades() (visible)."""
        order.clientId, order.orderId = 0, 0
        trade = Trade(
            contract=contract, order=order, orderStatus=OrderStatus(status="Submitted")
        )
        (self.open_trades if visible else self.tws_trades).append(trade)
        return trade

    async def reqAllOpenOrdersAsync(self):
        return [*self.open_trades, *self.tws_trades]

    def portfolio(self):
        return self.portfolio_items

    def openTrades(self):
        return self.open_trades

    def trades(self):
        return self.open_trades

    def placeOrder(self, contract, order):
        resting = next(
            (
                trade
                for trade in self.open_trades
                if order.orderId and trade.order.orderId == order.orderId
            ),
            None,
        )
        if resting:
            self.events.append(("modify", contract, order))
            # IB confirms a modify asynchronously with an openOrder, which
            # updates the resting trade's order.
            if self.confirms_modifies:
                loop = asyncio.get_running_loop()
                loop.call_soon(
                    setattr, resting.order, "totalQuantity", order.totalQuantity
                )
                loop.call_soon(setattr, resting.order, "auxPrice", order.auxPrice)
                loop.call_soon(setattr, resting.order, "lmtPrice", order.lmtPrice)
            return resting
        self.events.append(("place", contract, order))
        return Trade(
            contract=contract, order=order, orderStatus=OrderStatus(status="Submitted")
        )

    def cancelOrder(self, order):
        self.events.append(("cancel", None, order))
        if not self.confirms_cancels:
            return
        # IB confirms a cancel asynchronously, after the request returns.
        for trade in self.open_trades:
            if trade.order is order:
                asyncio.get_running_loop().call_soon(
                    setattr, trade.orderStatus, "status", "Cancelled"
                )

    @property
    def placed(self):
        return [
            (contract, order)
            for kind, contract, order in self.events
            if kind == "place"
        ]

    @property
    def cancelled(self):
        return [order for kind, _, order in self.events if kind == "cancel"]

    @property
    def modified(self):
        return [order for kind, _, order in self.events if kind == "modify"]


class Ports:
    """Local listening sockets standing in for TWS/Gateway API ports."""

    def __init__(self):
        self.servers: dict[int, asyncio.Server] = {}

    async def listen(self, port: int = 0) -> int:
        server = await asyncio.start_server(
            lambda reader, writer: writer.close(), "127.0.0.1", port
        )
        port = server.sockets[0].getsockname()[1]
        self.servers[port] = server
        return port

    async def stop(self, port: int):
        server = self.servers.pop(port)
        server.close()
        await server.wait_closed()

    async def free(self) -> int:
        """A port nothing listens on."""
        port = await self.listen()
        await self.stop(port)
        return port


@pytest.fixture
async def ports():
    ports = Ports()
    yield ports
    for port in list(ports.servers):
        await ports.stop(port)


@pytest.fixture(autouse=True)
def clean_trade_env(monkeypatch):
    """Isolate tests from the developer's .env trade settings."""
    for var in TRADE_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def ib():
    return FakeIB()


@pytest.fixture
def app(monkeypatch):
    # Keep on_mount from probing IB ports or starting Telegram
    monkeypatch.setattr(TradingApp, "connect_to_ib", lambda self: None)
    monkeypatch.setattr(TradingApp, "start_signal_feed", lambda self: None)
    return TradingApp()


@pytest.fixture
def logs():
    return []


@pytest.fixture
def client(ib, logs):
    client = IBClient(IBConfig(host="127.0.0.1", client_id=1))
    client.ib = ib
    client.connected = True
    client.quote_wait = 0
    client.greeks_wait = 0
    client.cancel_timeout = 0.2
    client.reject_grace = 0.05
    client.account = Account(
        account_id="DU1", cash_balance=10_000, net_liquidation=100_000
    )
    client.on_log = logs.append
    return client


def messages(logs, level: LogLevel) -> list[str]:
    return [log.message for log in logs if log.level == level]


def make_opt(**overrides) -> Opt:
    """A liquid, tight-spread, 0.40-delta call that passes every default filter."""
    fields = dict(
        local_symbol="SPY 261009C00505000",
        symbol="SPY",
        strike=505.0,
        right="C",
        expiration="20261009",
        bid=1.00,
        ask=1.04,
        volume=2000,
        delta=0.40,
        gamma=0.05,
        implied_volatility=0.25,
        open_interest=1000,
    )
    fields.update(overrides)
    return Opt(**fields)
