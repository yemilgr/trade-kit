"""Test doubles for the IBClient seam.

Tests drive IBClient through its public methods and observe only what it
sends to IB (orders placed / cancelled) and what it logs. FakeIB stands in
for ib_async.IB and records every outbound call in `events`, in order.
"""

import asyncio
import itertools
from types import SimpleNamespace

import pytest
from ib_async import OrderStatus, PortfolioItem, Stock, Ticker, Trade

from src.ib_client import IBClient
from src.ib_config import IBConfig
from src.models import Account, LogLevel

TRADE_ENV_VARS = (
    "ORDER_TYPE",
    "SL_PERCENT",
    "TP_PERCENT",
    "BUDGET_PERCENT",
    "DAILY_LOSS_PERCENT",
)


class FakeIB:
    def __init__(self):
        self.client = SimpleNamespace(getReqId=itertools.count(1).__next__)
        self.tickers: dict[str, Ticker] = {}
        self.portfolio_items: list[PortfolioItem] = []
        self.open_trades: list[Trade] = []
        self.events: list[tuple[str, object, object]] = []
        self._con_ids = itertools.count(1000)
        self.confirms_cancels = True

    # Market data
    def set_quote(self, symbol, bid=float("nan"), ask=float("nan"), last=float("nan")):
        # Ticker resets price fields in __post_init__, so set them afterwards.
        ticker = Ticker()
        ticker.bid, ticker.ask, ticker.last = bid, ask, last
        self.tickers[symbol] = ticker

    def reqMktData(self, contract, *args, **kwargs):
        return self.tickers.get(contract.symbol, Ticker())

    def cancelMktData(self, contract):
        pass

    async def qualifyContractsAsync(self, *contracts):
        for contract in contracts:
            if not contract.conId:
                contract.conId = next(self._con_ids)
        return list(contracts)

    # Portfolio / orders
    def hold(self, symbol, quantity, con_id):
        contract = Stock(symbol, "NASDAQ", "USD", conId=con_id, localSymbol=symbol)
        self.portfolio_items.append(
            PortfolioItem(contract, quantity, 0.0, 0.0, 0.0, 0.0, 0.0, "DU1")
        )

    def resting_order(self, contract, order):
        trade = Trade(contract=contract, order=order, orderStatus=OrderStatus(status="Submitted"))
        self.open_trades.append(trade)
        return trade

    def portfolio(self):
        return self.portfolio_items

    def openTrades(self):
        return self.open_trades

    def placeOrder(self, contract, order):
        self.events.append(("place", contract, order))
        return Trade(contract=contract, order=order, orderStatus=OrderStatus(status="Submitted"))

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
        return [(contract, order) for kind, contract, order in self.events if kind == "place"]

    @property
    def cancelled(self):
        return [order for kind, _, order in self.events if kind == "cancel"]


@pytest.fixture(autouse=True)
def clean_trade_env(monkeypatch):
    """Isolate tests from the developer's .env trade settings."""
    for var in TRADE_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def ib():
    return FakeIB()


@pytest.fixture
def logs():
    return []


@pytest.fixture
def client(ib, logs):
    client = IBClient(IBConfig(host="127.0.0.1", port=4002, client_id=1))
    client.ib = ib
    client.connected = True
    client.quote_wait = 0
    client.cancel_timeout = 0.2
    client.account = Account(account_id="DU1", cash_balance=10_000, net_liquidation=100_000)
    client.on_log = logs.append
    return client


def messages(logs, level: LogLevel) -> list[str]:
    return [log.message for log in logs if log.level == level]
