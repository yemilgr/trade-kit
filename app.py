"""Main Textual TUI application for Interactive Brokers trading."""

import asyncio
from datetime import datetime
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import (
    Header,
    Footer,
    Button,
    Input,
    Label,
    Static,
    DataTable,
    Rule,
)
from textual.binding import Binding
from textual.screen import ModalScreen
from textual import work

from ib_config import IBConfig
from ib_client import IBClient
from models import Account, Position, Order, OrderSide, LogMessage, LogLevel


class ConfirmOrderScreen(ModalScreen[bool]):
    """Modal dialog for order confirmation."""

    DEFAULT_CSS = """
    ConfirmOrderScreen {
        align: center middle;
    }
    
    #confirm_dialog {
        width: 40%;
        height: auto;
        border: thick $background 80%;
        background: $surface;
        padding: 2;
    }
    
    #confirm_buttons {
        width: 100%;
        height: auto;
        align: center middle;
    }
    """

    BINDINGS = [
        ("escape", "dismiss_cancel", "Cancel"),
    ]

    def __init__(self, right: str):
        super().__init__()
        self.right = right
        self.symbol = ""

    def compose(self) -> ComposeResult:
        with Container(id="confirm_dialog"):
            yield Label(f"⚠️  {self.right} Order Confirmation", id="confirm_title")
            yield Rule()
            yield Label("Symbol:")
            yield Input(
                id="symbol",
                placeholder="e.g. AAPL",
            )
            yield Label(f"Right: {self.right}")
            yield Rule()
            yield Label("Submit this order?")
            with Horizontal(id="confirm_buttons"):
                yield Button(f"BUY {self.right}", variant="success", id="confirm_yes")
                yield Button(f"SELL {self.right}", variant="error", id="confirm_no", disabled=True)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_yes":
            # Capture the symbol from the input
            symbol_input = self.query_one("#symbol", Input)
            self.symbol = symbol_input.value.strip().upper()
            # Return both confirmed status and symbol as tuple
            self.dismiss((True, self.symbol))
        else:
            self.dismiss((False, ""))

    def action_dismiss_cancel(self) -> None:
        """Dismiss the modal with False (cancel) when Esc is pressed."""
        self.dismiss((False, ""))


class TradingApp(App):
    """Main trading TUI application."""

    CSS_PATH = "app.tcss"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("c", "order_call", "CALL Option"),
        ("p", "order_put", "PUT Option"),
        # ("r", "reconnect", "Reconnect"),
    ]

    def __init__(self):
        super().__init__()
        self.config = IBConfig.from_env()
        self.client = IBClient(self.config)
        self.log_messages: list[LogMessage] = []
        self.max_logs = 100

        # Set up client callbacks
        self.client.on_log = self.on_log
        self.client.on_account_update = self.on_account_update
        self.client.on_positions_update = self.on_positions_update
        self.client.on_order_update = self.on_order_update

    def compose(self) -> ComposeResult:
        """Create the UI layout."""
        yield Header()

        with Container(id="main_container"):
            # Connection panel
            with Container(id="connection_panel", classes="panel"):
                yield Label("Connection Status: ", id="connection_status")

            # Account panel
            with Container(id="account_panel", classes="panel"):
                yield Label("📊 Account Overview", id="account_title")
                yield Label("Not connected", id="account_info")

            # Positions panel
            with Container(id="positions_panel", classes="panel"):
                yield Label("📈 Positions", id="positions_title")
                yield Rule()
                table = DataTable(id="positions_table")
                table.add_columns(
                    "Symbol",
                    "Qty",
                    "Avg Cost",
                    "Mkt Price",
                    "Mkt Value",
                    "P&L",
                    "P&L %",
                )
                yield table

            # Logs panel at the bottom
            with ScrollableContainer(id="logs_panel", classes="panel"):
                yield Label("📋 Activity Log", id="logs_title")
                yield Static("", id="logs_content")

        yield Footer()

    async def on_mount(self) -> None:
        """Initialize when app is mounted."""
        self.title = "Trading TUI - Interactive Brokers"
        self.sub_title = f"Connected to {self.config.host}:{self.config.port}"

        # Auto-connect on startup
        self.connect_to_ib()

    @work(exclusive=True)
    async def connect_to_ib(self):
        """Connect to Interactive Brokers."""
        connected = await self.client.connect()
        self.update_connection_status(connected)

    def update_connection_status(self, connected: bool):
        """Update connection status display."""
        status_label = self.query_one("#connection_status", Label)
        if connected:
            status_label.update("Connection Status: ✅ Connected")
            status_label.add_class("status_connected")
            status_label.remove_class("status_disconnected")
        else:
            status_label.update("Connection Status: ❌ Disconnected")
            status_label.add_class("status_disconnected")
            status_label.remove_class("status_connected")

    def on_log(self, log_msg: LogMessage):
        """Handle log messages from the client."""
        self.log_messages.append(log_msg)

        # Keep only last N messages
        if len(self.log_messages) > self.max_logs:
            self.log_messages = self.log_messages[-self.max_logs :]

        # Update logs display
        logs_content = self.query_one("#logs_content", Static)
        log_text = "\n".join(str(msg) for msg in self.log_messages[-20:])
        logs_content.update(log_text)

    def on_account_update(self, account: Account):
        """Handle account updates."""
        account_info = self.query_one("#account_info", Label)
        account_info.update(str(account))

    def on_positions_update(self, positions: list[Position]):
        """Handle positions updates."""
        table = self.query_one("#positions_table", DataTable)
        table.clear()

        for pos in positions:
            table.add_row(
                pos.localSymbol or pos.symbol,
                f"{pos.quantity:,.0f}",
                f"${pos.avg_cost:.2f}",
                f"${pos.market_price:.2f}",
                f"${pos.market_value:,.2f}",
                f"${pos.total_pnl:,.2f}",
                f"{pos.total_pnl_percentage():.2f}%",
            )

    def on_order_update(self, order: Order):
        """Handle order status updates."""
        order_status = self.query_one("#order_status", Label)
        order_status.update(f"Order {order.order_id}: {order.status}")

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button presses."""
        button_id = event.button.id

        if button_id == "reconnect_btn":
            self.action_reconnect()

        elif button_id in ("buy_btn", "sell_btn"):
            self.handle_order_button(button_id)

    @work(exclusive=True)
    async def handle_order_button(self, button_id: str):
        """Handle buy/sell button press."""
        symbol_input = self.query_one("#order_symbol", Input)
        order_right = self.query_one("#order_right", Input)
        quantity_input = self.query_one("#order_quantity", Input)
        order_status = self.query_one("#order_status", Label)

        symbol = symbol_input.value.strip().upper()
        right = order_right.value.strip().upper()
        quantity_str = quantity_input.value.strip()

        # Validate inputs
        if right not in ("C", "P"):
            order_status.update("⚠️ Right must be 'C' (Call) or 'P' (Put)")
            return
        if not symbol:
            order_status.update("⚠️ Please enter a symbol")
            return

        try:
            quantity = int(quantity_str)
            if quantity <= 0:
                raise ValueError()
        except (ValueError, TypeError):
            order_status.update("⚠️ Please enter a valid positive quantity")
            return

        # Determine side
        side = OrderSide.BUY if button_id == "buy_btn" else OrderSide.SELL

        # Show confirmation dialog
        confirmed = await self.push_screen_wait(
            ConfirmOrderScreen(symbol, side, right, quantity)
        )

        if confirmed:
            # Place order
            order = await self.client.place_best_option_order(
                symbol, side, right, quantity
            )
            if order:
                order_status.update(f"✅ Order submitted: {order.order_id}")
                # Clear inputs
                symbol_input.value = ""
                quantity_input.value = ""
            else:
                order_status.update("❌ Order failed")
        else:
            order_status.update("Order cancelled")

    @work(exclusive=True)
    async def action_reconnect(self):
        """Reconnect to Interactive Brokers."""
        await self.client.disconnect()
        await asyncio.sleep(1)
        await self.connect_to_ib()

    @work(exclusive=True)
    async def action_order_call(self):
        """Action to order a Call option."""

        result = await self.push_screen_wait(ConfirmOrderScreen("CALL"))
        confirmed, symbol = result

        if confirmed and symbol:
            print(f"Call order confirmed for {symbol}")
            # TODO: Place the actual order using self.client
            # await self.client.place_best_option_order(symbol, OrderSide.BUY, "C", quantity)
        else:
            print("Call order cancelled")

    @work(exclusive=True)
    async def action_order_put(self):
        """Action to order a Put option."""

        result = await self.push_screen_wait(ConfirmOrderScreen("PUT"))
        confirmed, symbol = result

        if confirmed and symbol:
            print(f"Put order confirmed for {symbol}")
            # TODO: Place the actual order using self.client
            # await self.client.place_best_option_order(symbol, OrderSide.BUY, "P", quantity)
        else:
            print("Put order cancelled")

    async def action_quit(self):
        """Quit the application."""
        await self.client.disconnect()
        self.exit()

    def action_toggle_theme(self) -> None:
        """An action to toggle theme."""
        self.theme = (
            "textual-dark" if self.theme == "textual-light" else "textual-light"
        )


if __name__ == "__main__":
    """Entry point for the application."""
    app = TradingApp()
    app.run()
