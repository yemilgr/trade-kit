"""Main Textual TUI application for Interactive Brokers trading."""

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


class ConfirmOptionOrderScreen(ModalScreen[bool]):
    """Modal dialog for order confirmation."""

    DEFAULT_CSS = """
    ConfirmOptionOrderScreen {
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
        Binding("enter", "confirm_yes", "Confirm", priority=True),
    ]

    def __init__(self, right: str):
        super().__init__()
        self.right = right
        self.symbol = ""

    def compose(self) -> ComposeResult:
        with Container(id="confirm_dialog"):
            yield Label(f"📈  {self.right} ORDER", id="confirm_title")
            yield Rule()
            yield Label("Symbol:")
            yield Input(id="symbol", placeholder="e.g. AAPL")
            # yield Label("Contracts:")
            # yield Input(id="contracts", placeholder="e.g. 1", value="1")
            yield Label(f"Right: {self.right}")
            yield Rule()
            with Horizontal(id="confirm_buttons"):
                yield Button(f"BUY {self.right}", variant="success", id="confirm_yes")
                yield Button(
                    f"SELL {self.right}",
                    variant="error",
                    id="confirm_no",
                    disabled=True,
                )

    def on_input_changed(self, event: Input.Changed) -> None:
        """Convert symbol input to uppercase as user types."""
        if event.input.id == "symbol":
            event.input.value = event.input.value.upper()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_yes":
            # Capture the symbol from the input
            symbol_input = self.query_one("#symbol", Input)
            self.symbol = symbol_input.value.strip().upper()
            # Return both confirmed status and symbol as tuple
            self.dismiss((True, self.symbol))
        else:
            self.dismiss((False, ""))

    def action_confirm_yes(self) -> None:
        """Confirm the order when Enter is pressed."""
        # Capture the symbol from the input
        symbol_input = self.query_one("#symbol", Input)
        self.symbol = symbol_input.value.strip().upper()
        # Return both confirmed status and symbol as tuple
        self.dismiss((True, self.symbol))

    def action_dismiss_cancel(self) -> None:
        """Dismiss the modal with False (cancel) when Esc is pressed."""
        self.dismiss((False, ""))


class ConfirmStockOrderScreen(ModalScreen[bool]):
    """Modal dialog for stock order confirmation."""

    DEFAULT_CSS = """
    ConfirmStockOrderScreen {
        align: center middle;
    }
    
    #confirm_stock_dialog {
        width: 40%;
        height: auto;
        border: thick $background 80%;
        background: $surface;
        padding: 2;
    }
    
    #confirm_stock_buttons {
        width: 100%;
        height: auto;
        align: center middle;
    }
    """

    BINDINGS = [
        ("escape", "dismiss_cancel", "Cancel"),
        Binding("enter", "confirm_order", "Confirm", priority=True),
    ]

    def __init__(self, side: str):
        super().__init__()
        self.side = side  # "BUY" or "SELL"
        self.symbol = ""
        self.quantity = 0

    def compose(self) -> ComposeResult:
        with Container(id="confirm_stock_dialog"):
            yield Label(f"📊 {self.side} STOCK SHARES", id="confirm_stock_title")
            yield Rule()
            yield Label("Symbol:")
            yield Input(id="stock_symbol", placeholder="e.g. AAPL")
            yield Label("Quantity:")
            yield Input(id="stock_quantity", placeholder="e.g. 100", value="100")
            yield Rule()
            with Horizontal(id="confirm_stock_buttons"):
                variant = "success" if self.side == "BUY" else "error"
                yield Button(
                    f"{self.side} Shares", variant=variant, id="confirm_stock_yes"
                )
                yield Button("Cancel", id="confirm_stock_no")

    def on_input_changed(self, event: Input.Changed) -> None:
        """Convert symbol input to uppercase as user types."""
        if event.input.id == "stock_symbol":
            event.input.value = event.input.value.upper()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_stock_yes":
            self._capture_and_dismiss(True)
        else:
            self.dismiss((False, "", 0))

    def action_confirm_order(self) -> None:
        """Confirm the order when Enter is pressed."""
        self._capture_and_dismiss(True)

    def action_dismiss_cancel(self) -> None:
        """Dismiss the modal with False (cancel) when Esc is pressed."""
        self.dismiss((False, "", 0))

    def _capture_and_dismiss(self, confirmed: bool):
        """Capture input values and dismiss with result."""
        if confirmed:
            symbol_input = self.query_one("#stock_symbol", Input)
            quantity_input = self.query_one("#stock_quantity", Input)

            self.symbol = symbol_input.value.strip().upper()
            try:
                self.quantity = int(quantity_input.value.strip())
            except ValueError:
                self.quantity = 0

            self.dismiss((True, self.symbol, self.quantity))
        else:
            self.dismiss((False, "", 0))


class TradingApp(App):
    """Main trading TUI application."""

    CSS_PATH = "app.tcss"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "reconnect", "Reconnect"),
        ("c", "order_call", "CALL Option"),
        ("p", "order_put", "PUT Option"),
        # ("b", "buy_stock", "Buy Stock"),
        # ("s", "sell_stock", "Sell Stock"),
        ("l", "clear_logs", "Clear Logs"),
    ]

    def __init__(self):
        super().__init__()
        self.config = IBConfig.from_env()
        self.client = IBClient(self.config)
        self.log_messages: list[LogMessage] = []
        self.max_logs = 1000

        # Set up client callbacks
        self.client.on_log = self.on_log
        self.client.on_account_update = self.on_account_update
        self.client.on_positions_update = self.on_positions_update
        self.client.on_order_update = self.on_order_update

    def compose(self) -> ComposeResult:
        """Create the UI layout."""
        yield Header()

        with Container(id="main_container"):
            # Account panel
            with Container(id="account_panel", classes="panel"):
                # yield Label("📊 Account Overview", id="account_title")
                yield Label("Connection Status: ", id="connection_status")
                yield Rule()
                yield Label("Not connected", id="account_info")

            # Horizontal layout for positions and orders
            with Horizontal(id="middle_section"):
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

                # Orders/Watchlist panel
                with Container(id="watchlist_panel", classes="panel"):
                    yield Label("📋 Watchlist", id="watchlist_title")
                    yield Rule()
                    watchlist_table = DataTable(id="watchlist_table")
                    watchlist_table.add_columns(
                        "Time",
                        "Symbol",
                        "Side",
                        "Qty",
                        "Status",
                    )
                    yield watchlist_table

            # Logs panel at the bottom
            with ScrollableContainer(id="logs_panel", classes="panel"):
                yield Label("📋 Activity Log", id="logs_title")
                yield Rule()
                yield Static("", id="logs_content")

        yield Footer()

    async def on_mount(self) -> None:
        """Initialize when app is mounted."""
        self.title = "Trading Kit - IB"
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
        pass

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button presses."""
        button_id = event.button.id

        if button_id == "reconnect_btn":
            self.action_reconnect()

        elif button_id in ("buy_btn", "sell_btn"):
            self.handle_order_button(button_id)

    @work(exclusive=True)
    async def handle_order_button(self, button_id: str):
        pass

    @work(exclusive=True)
    async def action_reconnect(self):
        """Reconnect to Interactive Brokers."""
        await self.client.disconnect()
        self.connect_to_ib()

    def action_clear_logs(self):
        """Clear the activity logs."""
        self.log_messages.clear()
        logs_content = self.query_one("#logs_content", Static)
        logs_content.update("")

    @work(exclusive=True)
    async def action_order_call(self):
        """Action to order a Call option."""
        confirmed, symbol = await self.push_screen_wait(
            ConfirmOptionOrderScreen("CALL")
        )

        if confirmed and symbol:
            order_type = self.config.order_type()
            budget = self.client.account.cash_balance * (
                self.config.budget_percent() / 100
            )
            chain = await self.client.get_opt_chain(
                symbol, right="C", moneyness="OTM", num_options=25
            )
            await self.client.place_opt_order(
                option_chain=chain, action="BUY", order_type=order_type, budget=budget
            )

    @work(exclusive=True)
    async def action_order_put(self):
        """Action to order a Put option."""
        confirmed, symbol = await self.push_screen_wait(ConfirmOptionOrderScreen("PUT"))

        if confirmed and symbol:
            order_type = self.config.order_type()
            budget = self.client.account.cash_balance * (
                self.config.budget_percent() / 100
            )
            chain = await self.client.get_opt_chain(
                symbol, right="P", moneyness="OTM", num_options=25
            )
            await self.client.place_opt_order(
                option_chain=chain, action="BUY", order_type=order_type, budget=budget
            )

    @work(exclusive=True)
    async def action_buy_stock(self):
        """Action to buy stock shares."""
        confirmed, symbol, quantity = await self.push_screen_wait(
            ConfirmStockOrderScreen("BUY")
        )

        if confirmed and symbol and quantity > 0:
            await self.client.place_order(
                symbol=symbol, side=OrderSide.BUY, quantity=quantity
            )

    @work(exclusive=True)
    async def action_sell_stock(self):
        """Action to sell stock shares."""
        confirmed, symbol, quantity = await self.push_screen_wait(
            ConfirmStockOrderScreen("SELL")
        )

        if confirmed and symbol and quantity > 0:
            await self.client.place_order(
                symbol=symbol, side=OrderSide.SELL, quantity=quantity
            )

    async def action_quit(self):
        """Quit the application."""
        await self.client.disconnect()
        self.exit()


def main():
    """Entry point for the application."""
    app = TradingApp()
    app.run()


if __name__ == "__main__":
    main()
