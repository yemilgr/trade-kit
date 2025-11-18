"""Main Textual TUI application for Interactive Brokers trading."""
import asyncio
from datetime import datetime
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import Header, Footer, Button, Input, Label, Static, DataTable
from textual.binding import Binding
from textual.screen import ModalScreen
from textual import work

from config import IBConfig
from ib_client import IBClient
from models import Account, Position, Order, OrderSide, LogMessage, LogLevel


class ConfirmOrderScreen(ModalScreen[bool]):
    """Modal dialog for order confirmation."""
    
    DEFAULT_CSS = """
    ConfirmOrderScreen {
        align: center middle;
    }
    
    #confirm_dialog {
        width: 60;
        height: 15;
        border: thick $background 80%;
        background: $surface;
        padding: 1;
    }
    
    #confirm_buttons {
        width: 100%;
        height: auto;
        align: center middle;
    }
    """
    
    def __init__(self, symbol: str, side: OrderSide, quantity: int):
        super().__init__()
        self.symbol = symbol
        self.side = side
        self.quantity = quantity
    
    def compose(self) -> ComposeResult:
        with Container(id="confirm_dialog"):
            yield Label("⚠️  Order Confirmation", id="confirm_title")
            yield Label("")
            yield Label(f"Symbol: {self.symbol}")
            yield Label(f"Side: {self.side.value}")
            yield Label(f"Quantity: {self.quantity}")
            yield Label(f"Type: MARKET")
            yield Label("")
            yield Label("Submit this order?")
            with Horizontal(id="confirm_buttons"):
                yield Button("Confirm", variant="success", id="confirm_yes")
                yield Button("Cancel", variant="error", id="confirm_no")
    
    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_yes":
            self.dismiss(True)
        else:
            self.dismiss(False)


class TradingApp(App):
    """Main trading TUI application."""
    
    CSS = """
    Screen {
        background: $background;
    }
    
    #main_container {
        width: 100%;
        height: 100%;
    }
    
    .panel {
        border: solid $primary;
        padding: 1;
        margin: 1;
    }
    
    #connection_panel {
        height: 5;
        background: $surface;
    }
    
    #account_panel {
        width: 1fr;
        height: 12;
        background: $surface;
    }
    
    #positions_panel {
        width: 1fr;
        height: 1fr;
        background: $surface;
    }
    
    #order_entry_panel {
        width: 1fr;
        height: 18;
        background: $surface;
    }
    
    #logs_panel {
        width: 100%;
        height: 12;
        background: $surface;
    }
    
    .status_connected {
        color: $success;
    }
    
    .status_disconnected {
        color: $error;
    }
    
    .log-info {
        color: $text;
    }
    
    .log-success {
        color: $success;
    }
    
    .log-warning {
        color: $warning;
    }
    
    .log-error {
        color: $error;
    }
    
    Input {
        margin: 1 0;
    }
    
    Button {
        margin: 1 1;
    }
    
    DataTable {
        height: 100%;
    }
    """
    
    BINDINGS = [
        Binding("ctrl+c", "quit", "Quit", priority=True),
        Binding("ctrl+r", "reconnect", "Reconnect"),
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
                yield Button("Reconnect", id="reconnect_btn", variant="primary")
            
            with Horizontal():
                # Left column: Account and Positions
                with Vertical():
                    # Account panel
                    with Container(id="account_panel", classes="panel"):
                        yield Label("📊 Account Overview", id="account_title")
                        yield Label("Not connected", id="account_info")
                    
                    # Positions panel
                    with Container(id="positions_panel", classes="panel"):
                        yield Label("📈 Positions", id="positions_title")
                        table = DataTable(id="positions_table")
                        table.add_columns("Symbol", "Qty", "Avg Cost", "Mkt Price", "P&L")
                        yield table
                
                # Right column: Order Entry
                with Vertical():
                    # Order entry panel
                    with Container(id="order_entry_panel", classes="panel"):
                        yield Label("📝 Order Entry (Market Orders Only)", id="order_title")
                        yield Input(placeholder="Symbol", id="order_symbol")
                        yield Input(placeholder="Quantity", id="order_quantity")
                        with Horizontal():
                            yield Button("BUY", id="buy_btn", variant="success")
                            yield Button("SELL", id="sell_btn", variant="error")
                        yield Label("", id="order_status")
            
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
        success = await self.client.connect()
        self.update_connection_status(success)
    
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
            self.log_messages = self.log_messages[-self.max_logs:]
        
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
            pnl_str = f"${pos.unrealized_pnl:,.2f}"
            table.add_row(
                pos.symbol,
                f"{pos.quantity:,.0f}",
                f"${pos.avg_cost:.2f}",
                f"${pos.market_price:.2f}",
                pnl_str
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
            await self.handle_order_button(button_id)
    
    async def handle_order_button(self, button_id: str):
        """Handle buy/sell button press."""
        symbol_input = self.query_one("#order_symbol", Input)
        quantity_input = self.query_one("#order_quantity", Input)
        order_status = self.query_one("#order_status", Label)
        
        symbol = symbol_input.value.strip().upper()
        quantity_str = quantity_input.value.strip()
        
        # Validate inputs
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
            ConfirmOrderScreen(symbol, side, quantity)
        )
        
        if confirmed:
            # Place order
            order = await self.client.place_order(symbol, side, quantity)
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
