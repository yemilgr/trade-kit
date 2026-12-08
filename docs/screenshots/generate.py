"""Regenerate the README screenshots from the real app with made-up data.

    uv run python docs/screenshots/generate.py

Nothing connects to IB or Telegram, and the trade settings below replace the
ones in your .env, so no account data ends up in the images.
"""

import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent
sys.path.insert(0, str(OUTPUT.parent.parent))

# Set before the app loads .env: real environment variables win over the file
os.environ.update(
    IB_CLIENT_ID="1",
    ORDER_SL_PERCENT="5",
    ORDER_TP_PERCENT="10",
    ORDER_TP_R="2",
    ORDER_BUDGET_PERCENT="20",
    ORDER_RISK_PERCENT="1",
    DAILY_LOSS_PERCENT="3",
)

from textual.widgets import DataTable, Input  # noqa: E402

from app import SetBracketScreen, TradingApp  # noqa: E402
from src.models import (  # noqa: E402
    Account,
    LogLevel,
    LogMessage,
    Order,
    OrderSide,
    Position,
    TradingMode,
)

SIZE = (170, 42)

ACCOUNT = Account(
    account_id="DU1234567",
    cash_balance=48_250,
    net_liquidation=102_480,
    buying_power=193_000,
    daily_pnl=684.50,
    currency="USD",
)

POSITIONS = [
    Position(
        symbol="AAPL",
        localSymbol="AAPL",
        quantity=100,
        avg_cost=228.40,
        con_id=1,
        market_price=233.15,
        market_value=23_315,
        unrealized_pnl=475,
        stop_prices=(228.40,),
        target_prices=(245.00,),
    ),
    Position(
        symbol="TSLA",
        localSymbol="TSLA",
        quantity=-40,
        avg_cost=352.00,
        con_id=2,
        market_price=356.20,
        market_value=-14_248,
        unrealized_pnl=-168,
        stop_prices=(366.00,),
        target_prices=(324.00,),
    ),
    Position(
        symbol="SPY",
        localSymbol="SPY   261218C00690000",
        quantity=3,
        avg_cost=412.0,
        con_id=3,
        market_price=4.98,
        market_value=1_494,
        unrealized_pnl=258,
        realized_pnl=119.50,
        closed_value=533,
        closed_commission=1.5,
        multiplier=100,
        trailing_stops=1,
    ),
]

ORDERS = [
    Order("AAPL", OrderSide.SELL, 100, "STP", 11, "PreSubmitted",
          stop_price=228.40, tif="GTC"),
    Order("AAPL", OrderSide.SELL, 100, "LMT", 12, "Submitted",
          limit_price=245.00, tif="GTC"),
    Order("TSLA", OrderSide.BUY, 40, "STP", 13, "PreSubmitted",
          stop_price=366.00, tif="GTC"),
    Order("TSLA", OrderSide.BUY, 40, "LMT", 14, "Submitted",
          limit_price=324.00, tif="GTC"),
    Order("SPY   261218C00690000", OrderSide.SELL, 3, "TRAIL", 15,
          "PreSubmitted", tif="GTC"),
]  # fmt: skip

LOGS = [
    ("09:30:01", "Connecting to IBConfig(127.0.0.1, client=1) on port 7497..."),
    ("09:30:02", "Connected to IB (PAPER mode)"),
    ("10:05:44", "Break-even stop [11] on AAPL @ $228.40"),
    ("10:22:09", "Close Part: SELL 1 SPY 18 Dec 26 690 C @ MKT (ID: 14)"),
    ("10:22:31", "TRAIL [15]: SELL 3 SPY 18 Dec 26 690 C trailing 20%"),
]


class DemoApp(TradingApp):
    TITLE = "trade-kit"
    # CSS_PATH is relative to the file defining the class
    CSS_PATH = str(OUTPUT.parent.parent / "app.tcss")

    def connect_to_ib(self):
        pass

    def log_config_source(self):
        pass  # would show a local path


async def load_demo_data(app: DemoApp, pilot) -> None:
    app.client.account = ACCOUNT
    app.client.mode = TradingMode.PAPER
    app.update_connection_status(True)
    app.update_clock()
    app.on_account_update(ACCOUNT)
    app.on_positions_update(POSITIONS)
    app.on_orders_update(ORDERS)
    for time, message in LOGS:
        timestamp = datetime.strptime(time, "%H:%M:%S")
        app.on_log(LogMessage(timestamp, LogLevel.INFO, message))
    app.query_one("#positions_table", DataTable).focus()
    await pilot.pause()


async def open_long(app: DemoApp, pilot) -> None:
    await pilot.press("l")
    await pilot.pause()
    app.screen.query_one("#stock_symbol", Input).value = "NVDA"
    app.screen.query_one("#stock_stop", Input).value = "172.50"


async def set_bracket(app: DemoApp, pilot) -> None:
    position = POSITIONS[0]
    app.push_screen(
        SetBracketScreen(position, position.stop_prices[0], position.target_prices[0])
    )


async def close_half(app: DemoApp, pilot) -> None:
    await pilot.press("h")


SHOTS = {
    "main": None,
    "open-stock": open_long,
    "set-bracket": set_bracket,
    "close-half": close_half,
}


async def main() -> None:
    for name, action in SHOTS.items():
        app = DemoApp()
        async with app.run_test(size=SIZE) as pilot:
            await load_demo_data(app, pilot)
            if action:
                await action(app, pilot)
            await pilot.pause(0.3)
            app.save_screenshot(f"{name}.svg", path=str(OUTPUT))
        print(OUTPUT / f"{name}.svg")


if __name__ == "__main__":
    asyncio.run(main())
