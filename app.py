"""Main Textual TUI application for Interactive Brokers trading."""

from datetime import datetime
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import (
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
from models import Account, Position, Order, OrderSide, LogMessage, LogLevel, WatchlistItem


class ConfirmOptionOrderScreen(ModalScreen[bool]):
    """Modal dialog for option order confirmation."""

    DEFAULT_CSS = """
    ConfirmOptionOrderScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.85);
    }
    #confirm_dialog {
        width: 44;
        height: auto;
        border: solid #ff6600;
        background: #0a0a0a;
        padding: 1 2;
    }
    #confirm_title {
        color: #ff6600;
        text-style: bold;
        text-align: center;
        width: 100%;
    }
    #confirm_buttons {
        width: 100%;
        height: auto;
        align: center middle;
        margin-top: 1;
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
            yield Static(f"-- {self.right} ORDER --", id="confirm_title")
            yield Rule()
            yield Label("SYMBOL:", classes="input_label")
            yield Input(id="symbol", placeholder="e.g. AAPL")
            yield Label(f"RIGHT: {self.right}", classes="dialog_info")
            yield Rule()
            with Horizontal(id="confirm_buttons"):
                yield Button(f"BUY {self.right}", variant="success", id="confirm_yes")
                yield Button("CANCEL", id="confirm_no")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "symbol":
            event.input.value = event.input.value.upper()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_yes":
            symbol_input = self.query_one("#symbol", Input)
            self.symbol = symbol_input.value.strip().upper()
            self.dismiss((True, self.symbol))
        else:
            self.dismiss((False, ""))

    def action_confirm_yes(self) -> None:
        symbol_input = self.query_one("#symbol", Input)
        self.symbol = symbol_input.value.strip().upper()
        self.dismiss((True, self.symbol))

    def action_dismiss_cancel(self) -> None:
        self.dismiss((False, ""))


class ConfirmStockOrderScreen(ModalScreen[bool]):
    """Modal dialog for stock order confirmation."""

    DEFAULT_CSS = """
    ConfirmStockOrderScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.85);
    }
    #confirm_stock_dialog {
        width: 44;
        height: auto;
        border: solid #ff6600;
        background: #0a0a0a;
        padding: 1 2;
    }
    #confirm_stock_title {
        color: #ff6600;
        text-style: bold;
        text-align: center;
        width: 100%;
    }
    #confirm_stock_buttons {
        width: 100%;
        height: auto;
        align: center middle;
        margin-top: 1;
    }
    """

    BINDINGS = [
        ("escape", "dismiss_cancel", "Cancel"),
        Binding("enter", "confirm_order", "Confirm", priority=True),
    ]

    def __init__(self, side: str):
        super().__init__()
        self.side = side
        self.symbol = ""
        self.quantity = 0

    def compose(self) -> ComposeResult:
        with Container(id="confirm_stock_dialog"):
            yield Static(f"-- {self.side} STOCK --", id="confirm_stock_title")
            yield Rule()
            yield Label("SYMBOL:", classes="input_label")
            yield Input(id="stock_symbol", placeholder="e.g. AAPL")
            yield Label("QUANTITY:", classes="input_label")
            yield Input(id="stock_quantity", placeholder="e.g. 100", value="100")
            yield Rule()
            with Horizontal(id="confirm_stock_buttons"):
                variant = "success" if self.side == "BUY" else "error"
                yield Button(
                    f"{self.side} SHARES", variant=variant, id="confirm_stock_yes"
                )
                yield Button("CANCEL", id="confirm_stock_no")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "stock_symbol":
            event.input.value = event.input.value.upper()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_stock_yes":
            self._capture_and_dismiss(True)
        else:
            self.dismiss((False, "", 0))

    def action_confirm_order(self) -> None:
        self._capture_and_dismiss(True)

    def action_dismiss_cancel(self) -> None:
        self.dismiss((False, "", 0))

    def _capture_and_dismiss(self, confirmed: bool):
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


class AddWatchlistModal(ModalScreen[str]):
    """Modal for adding a symbol to the watchlist."""

    DEFAULT_CSS = """
    AddWatchlistModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.85);
    }
    #wl_dialog {
        width: 40;
        height: auto;
        border: solid #00cc66;
        background: #0a0a0a;
        padding: 1 2;
    }
    #wl_title {
        color: #00cc66;
        text-style: bold;
        text-align: center;
        width: 100%;
    }
    #wl_buttons {
        width: 100%;
        height: auto;
        align: center middle;
        margin-top: 1;
    }
    """

    BINDINGS = [
        ("escape", "dismiss_cancel", "Cancel"),
        Binding("enter", "confirm_add", "Add", priority=True),
    ]

    def compose(self) -> ComposeResult:
        with Container(id="wl_dialog"):
            yield Static("-- ADD TO WATCHLIST --", id="wl_title")
            yield Rule()
            yield Label("SYMBOL:", classes="input_label")
            yield Input(id="wl_symbol", placeholder="e.g. AAPL")
            yield Rule()
            with Horizontal(id="wl_buttons"):
                yield Button("ADD", variant="success", id="wl_confirm")
                yield Button("CANCEL", id="wl_cancel")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "wl_symbol":
            event.input.value = event.input.value.upper()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "wl_confirm":
            self._dismiss_with_symbol()
        else:
            self.dismiss("")

    def action_confirm_add(self) -> None:
        self._dismiss_with_symbol()

    def action_dismiss_cancel(self) -> None:
        self.dismiss("")

    def _dismiss_with_symbol(self) -> None:
        symbol = self.query_one("#wl_symbol", Input).value.strip().upper()
        self.dismiss(symbol)


class TradingApp(App):
    """Trading TUI application."""

    DARK = True
    CSS_PATH = "app.tcss"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "reconnect", "Reconnect"),
        ("c", "order_call", "Call"),
        ("p", "order_put", "Put"),
        ("b", "buy_stock", "Buy Stock"),
        ("s", "sell_stock", "Sell Stock"),
        ("l", "clear_logs", "Clear Log"),
        ("w", "watchlist_add", "Watch+"),
        ("W", "watchlist_remove", "Watch-"),
    ]

    def __init__(self):
        super().__init__()
        self.config = IBConfig.from_env()
        self.client = IBClient(self.config)
        self.log_messages: list[LogMessage] = []
        self.max_logs = 1000

        self.client.on_log = self.on_log
        self.client.on_account_update = self.on_account_update
        self.client.on_positions_update = self.on_positions_update
        self.client.on_order_update = self.on_order_update

    def compose(self) -> ComposeResult:
        # Top status bar (Bloomberg orange bar)
        with Horizontal(id="statusbar"):
            yield Static("TRADE KIT DASHBOARD", id="status_title")
            yield Static("", id="status_right")

        # Account metrics bar
        with Horizontal(id="account_bar"):
            with Container(classes="metric_box"):
                yield Static("ACCOUNT", classes="metric_label")
                yield Static("--", id="account_id", classes="metric_value")
            with Container(classes="metric_box"):
                yield Static("CASH", classes="metric_label")
                yield Static("--", id="account_cash", classes="metric_value")
            with Container(classes="metric_box"):
                yield Static("NET LIQ", classes="metric_label")
                yield Static("--", id="account_netliq", classes="metric_value")
            with Container(classes="metric_box"):
                yield Static("BUYING PWR", classes="metric_label")
                yield Static("--", id="account_bp", classes="metric_value")
            with Container(classes="metric_box"):
                yield Static("MODE", classes="metric_label")
                mode = "PAPER" if self.config.is_paper_trading else "LIVE"
                mode_class = (
                    "mode_paper" if self.config.is_paper_trading else "mode_live"
                )
                yield Static(
                    mode, id="account_mode", classes=f"metric_value {mode_class}"
                )
            with Container(classes="metric_box"):
                yield Static("STATUS", classes="metric_label")
                yield Static(
                    "OFFLINE",
                    id="connection_status",
                    classes="metric_value status_disconnected",
                )

        # Main content: left (positions + orders) | right (watchlist + log)
        with Horizontal(id="main_container"):
            with Vertical(id="left_col"):
                with Container(id="positions_panel", classes="panel"):
                    yield Static("POSITIONS", classes="panel_title")
                    table = DataTable(id="positions_table", cursor_type="row")
                    table.add_columns(
                        "SYMBOL",
                        "QTY",
                        "AVG COST",
                        "MKT PRICE",
                        "MKT VALUE",
                        "P&L",
                        "P&L %",
                    )
                    yield table

                with Container(id="orders_panel", classes="panel"):
                    yield Static("ORDER ACTIVITY", classes="panel_title")
                    orders_table = DataTable(id="orders_table", cursor_type="row")
                    orders_table.add_columns(
                        "TIME", "SYMBOL", "SIDE", "QTY", "TYPE", "STATUS"
                    )
                    yield orders_table

            with Vertical(id="right_col"):
                with Container(id="watchlist_panel", classes="panel"):
                    yield Static(
                        "WATCHLIST  [dim][w] add  [W] remove[/dim]",
                        classes="panel_title",
                    )
                    wl_table = DataTable(
                        id="watchlist_table", cursor_type="row", zebra_stripes=True
                    )
                    for label, key in [
                        ("SYMBOL", "wl_sym"), ("PRICE", "wl_price"),
                        ("RATIO%", "wl_ratio"), ("WALL", "wl_wall"),
                        ("SIGNAL", "wl_signal"), ("TREND", "wl_trend"),
                    ]:
                        wl_table.add_column(label, key=key)
                    yield wl_table

                with ScrollableContainer(id="log_panel", classes="panel"):
                    yield Static("ACTIVITY LOG", classes="panel_title")
                    yield Static("", id="logs_content")

        yield Footer()

    async def on_mount(self) -> None:
        self.set_interval(1, self.update_clock)
        self.set_interval(1, self._tick_watchlist)
        self.update_clock()
        self.connect_to_ib()

    def update_clock(self):
        now = datetime.now().strftime("%H:%M:%S")
        mode = "PAPER" if self.config.is_paper_trading else "LIVE"
        self.query_one("#status_right", Static).update(f"{now}  {mode} MODE")

    @work(exclusive=True)
    async def connect_to_ib(self):
        connected = await self.client.connect()
        self.update_connection_status(connected)

    def update_connection_status(self, connected: bool):
        status = self.query_one("#connection_status", Static)
        if connected:
            status.update("CONNECTED")
            status.add_class("status_connected")
            status.remove_class("status_disconnected")
        else:
            status.update("OFFLINE")
            status.add_class("status_disconnected")
            status.remove_class("status_connected")

    def on_log(self, log_msg: LogMessage):
        self.log_messages.append(log_msg)
        if len(self.log_messages) > self.max_logs:
            self.log_messages = self.log_messages[-self.max_logs :]

        lines = []
        for msg in self.log_messages[-40:]:
            time_str = msg.timestamp.strftime("%H:%M:%S")
            # Escape Rich markup in message text
            text = msg.message.replace("[", "\\[")
            if msg.level == LogLevel.ERROR:
                lines.append(f"[red]{time_str} ERR  {text}[/red]")
            elif msg.level == LogLevel.WARNING:
                lines.append(f"[yellow]{time_str} WARN {text}[/yellow]")
            elif msg.level == LogLevel.DEBUG:
                lines.append(f"[dim]{time_str} DBG  {text}[/dim]")
            else:
                lines.append(f"[white]{time_str} INFO {text}[/white]")

        self.query_one("#logs_content", Static).update("\n".join(lines))

    def on_account_update(self, account: Account):
        self.query_one("#account_id", Static).update(account.account_id)
        self.query_one("#account_cash", Static).update(f"${account.cash_balance:,.0f}")
        self.query_one("#account_netliq", Static).update(
            f"${account.net_liquidation:,.0f}"
        )
        self.query_one("#account_bp", Static).update(f"${account.buying_power:,.0f}")

    def on_positions_update(self, positions: list[Position]):
        table = self.query_one("#positions_table", DataTable)
        table.clear()
        for pos in positions:
            pnl = pos.total_pnl
            pnl_pct = pos.total_pnl_percentage()
            pnl_style = "bold green" if pnl >= 0 else "bold red"
            sign = "+" if pnl >= 0 else ""
            table.add_row(
                pos.localSymbol or pos.symbol,
                f"{pos.quantity:,.0f}",
                f"{pos.avg_cost:.2f}",
                f"{pos.market_price:.2f}",
                f"{pos.market_value:,.2f}",
                Text(f"{sign}{pnl:,.2f}", style=pnl_style),
                Text(f"{sign}{pnl_pct:.2f}%", style=pnl_style),
            )

    def on_order_update(self, order: Order):
        table = self.query_one("#orders_table", DataTable)
        time_str = datetime.now().strftime("%H:%M:%S")
        side_style = "bold green" if order.side == OrderSide.BUY else "bold red"
        table.add_row(
            time_str,
            order.symbol,
            Text(order.side.value, style=side_style),
            str(order.quantity),
            order.order_type,
            order.status,
        )

    async def on_button_pressed(self, event: Button.Pressed) -> None:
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
        await self.client.disconnect()
        self.connect_to_ib()

    def action_clear_logs(self):
        self.log_messages.clear()
        self.query_one("#logs_content", Static).update("")

    @work(exclusive=True)
    async def action_order_call(self):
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
        confirmed, symbol, quantity = await self.push_screen_wait(
            ConfirmStockOrderScreen("BUY")
        )
        if confirmed and symbol and quantity > 0:
            await self.client.place_order(
                symbol=symbol, side=OrderSide.BUY, quantity=quantity
            )

    @work(exclusive=True)
    async def action_sell_stock(self):
        confirmed, symbol, quantity = await self.push_screen_wait(
            ConfirmStockOrderScreen("SELL")
        )
        if confirmed and symbol and quantity > 0:
            await self.client.place_order(
                symbol=symbol, side=OrderSide.SELL, quantity=quantity
            )

    # --- Watchlist ---

    def _tick_watchlist(self) -> None:
        """Rebuild watchlist table from current analyzer state."""
        analyzer = self.client._watchlist_analyzer
        if analyzer is None:
            return

        table = self.query_one("#watchlist_table", DataTable)
        existing_keys = set(table.rows.keys())
        current_symbols = set(analyzer.state.keys())

        # Remove rows for symbols that were deleted
        for key in existing_keys - current_symbols:
            table.remove_row(key)

        for symbol, item in analyzer.state.items():
            row = self._watchlist_row(item)
            if symbol in table.rows:
                for col, val in zip(
                    ["wl_sym", "wl_price", "wl_ratio", "wl_wall", "wl_signal", "wl_trend"],
                    row,
                ):
                    table.update_cell(symbol, col, val)
            else:
                table.add_row(*row, key=symbol)

    def _watchlist_row(self, item: WatchlistItem) -> tuple:
        ratio_bar = self._ratio_bar(item.ratio)
        signal = self._signal_markup(item)
        wall = (
            f"[yellow]{item.wall_type[:3]} {item.wall_price:.2f}[/]"
            if item.wall_type
            else "-"
        )
        trend = self._trend_time(item.trend_seconds)
        return (
            f"[bold cyan]{item.symbol}[/]",
            f"${item.price:.2f}" if item.price else "-",
            ratio_bar,
            wall,
            signal,
            trend,
        )

    @staticmethod
    def _ratio_bar(ratio: int, width: int = 10) -> str:
        filled = int(ratio / 100 * width)
        empty = width - filled
        color = "green" if ratio >= 50 else "red"
        return f"[{color}]{'█' * filled}[/][dim]{'░' * empty}[/] {ratio}%"

    @staticmethod
    def _signal_markup(item: WatchlistItem) -> str:
        s = item.signal
        if item.absorption:
            return f"[bold red]{s}[/]"
        if "BUY" in s:
            return f"[bold green]{s}[/]"
        if "SELL" in s:
            return f"[bold magenta]{s}[/]"
        if item.wall_type:
            return f"[yellow]{s}[/]"
        return f"[dim]{s}[/]"

    @staticmethod
    def _trend_time(seconds: int) -> str:
        if seconds <= 0:
            return "-"
        m, s = divmod(seconds, 60)
        return f"{m}m{s:02d}s" if m else f"{s}s"

    @work(exclusive=False)
    async def action_watchlist_add(self) -> None:
        symbol = await self.push_screen_wait(AddWatchlistModal())
        if symbol:
            await self.client.add_watchlist_symbol(symbol)

    @work(exclusive=False)
    async def action_watchlist_remove(self) -> None:
        table = self.query_one("#watchlist_table", DataTable)
        if table.cursor_row < 0 or not table.rows:
            return
        # Get symbol from the row key (which equals the symbol string)
        row_key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
        symbol = str(row_key.value)
        if symbol:
            await self.client.remove_watchlist_symbol(symbol)

    async def action_quit(self):
        await self.client.disconnect()
        self.exit()


def main():
    app = TradingApp()
    app.run()


if __name__ == "__main__":
    main()
