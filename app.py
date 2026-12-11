"""Main Textual TUI application for Interactive Brokers trading."""

import argparse
import asyncio
import math
from datetime import datetime
from rich.align import Align
from rich.console import RenderableType
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import (
    Footer,
    Button,
    Checkbox,
    Input,
    Label,
    Static,
    DataTable,
    Rule,
    RadioButton,
    RadioSet,
)
from textual.binding import Binding
from textual.coordinate import Coordinate
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual import work

from src.full_width_table import FullWidthDataTable
from src.ib_config import ENV_FILE, IBConfig, config_dir
from src.ib_client import IBClient
from src.opt_utils import CONTRACT_MULTIPLIER, num, reject_reason
from src.models import (
    Account,
    Direction,
    Position,
    Order,
    OrderSide,
    LogMessage,
    LogLevel,
    Signal,
    SignalAction,
    SignalFeedStatus,
    TradingMode,
    display_symbol,
)
from src.telegram_config import TelegramConfig
from src import telegram_feed
from src.telegram_feed import TelegramFeed

# How often to ask IB for the orders other clients and TWS placed
ORDERS_REFRESH_SECONDS = 3.0

SIGNAL_STYLES = {
    SignalAction.OPEN: "bold #00ff41",
    SignalAction.PARTIAL: "bold #ffaa00",
    SignalAction.CLOSE: "bold #ff4444",
}

LOG_STYLES = {
    LogLevel.ERROR: ("ERR ", "red"),
    LogLevel.WARNING: ("WARN", "yellow"),
    LogLevel.DEBUG: ("DBG ", "dim"),
    LogLevel.INFO: ("INFO", "white"),
}

# A position's symbol, by the market direction it profits from
BULLISH_COLOR = "#5fafff"  # light blue
BEARISH_COLOR = "#b48cff"  # lilac

# Shift+1 to Shift+9 on a U.S. layout: the terminal sends the symbol, not
# "shift+1". Position in the tuple = tenths of the position to close.
PARTIAL_KEYS = (
    "exclamation_mark",
    "at",
    "number_sign",
    "dollar_sign",
    "percent_sign",
    "circumflex_accent",
    "ampersand",
    "asterisk",
    "left_parenthesis",
)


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


REFRESH_SECONDS = 0.5


def abbreviate_volume(volume: float) -> str:
    """1000 -> 1K, 1500 -> 1.5K, 41367 -> 41.4K, 1250000 -> 1.2M; below 1000 as is."""
    volume = num(volume)
    for limit, suffix in ((1_000_000, "M"), (1_000, "K")):
        if volume >= limit:
            text = f"{volume / limit:.1f}".removesuffix(".0")
            return f"{text}{suffix}"
    return f"{volume:.0f}"


def format_expiration(expiration: str) -> str:
    """IB's YYYYMMDD as YYYY-MM-DD; anything else unchanged."""
    if len(expiration) == 8 and expiration.isdigit():
        return f"{expiration[:4]}-{expiration[4:6]}-{expiration[6:]}"
    return expiration


class ContractPickerScreen(ModalScreen):
    """Modal to pick the option contract an Open will buy.

    `ranked` is the ranking (best first) fixed when the modal opens: rows never
    move, only their numbers refresh from `read(opt)`, which returns the
    contract with its live quote and greeks. Dismissed with the chosen contract
    (read at that moment) or None.
    """

    DEFAULT_CSS = """
    ContractPickerScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.85);
    }
    #picker_dialog {
        width: 80;
        max-width: 98%;
        height: auto;
        border: solid #ff6600;
        background: #0a0a0a;
        padding: 1 2;
    }
    #picker_title, #picker_expiry {
        color: #ff6600;
        text-style: bold;
        text-align: center;
        width: 100%;
    }
    """

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
        Binding("enter", "choose", "Buy", priority=True),
    ]

    COLUMNS = (
        "STRIKE", "BID", "ASK", "SPREAD", "DELTA", "GAMMA", "IV", "VOL", "SCORE",
    )  # fmt: skip

    def __init__(
        self,
        right: str,
        symbol: str,
        ranked: list,
        read,
        quantity_for,
        is_connected,
        still_eligible=None,
    ):
        super().__init__()
        self.right = right
        self.symbol = symbol
        self.ranked = ranked
        self.read = read
        self.quantity_for = quantity_for
        self.is_connected = is_connected
        self.still_eligible = still_eligible or (lambda opt: True)

    def compose(self) -> ComposeResult:
        with Container(id="picker_dialog"):
            yield Static(
                f"-- {self.right} {self.symbol}: PICK A CONTRACT --",
                id="picker_title",
            )
            yield Rule()
            yield Static("", id="picker_expiry")
            yield DataTable(id="picker_table", cursor_type="row")
            yield Rule()
            yield Static("", id="picker_footer")
            yield Static("Enter buy  |  Esc cancel", id="picker_hint")

    def on_mount(self) -> None:
        expiry = self.query_one("#picker_expiry", Static)
        if self.ranked:
            expiry.update(format_expiration(self.ranked[0][0].expiration))
        else:
            expiry.display = False
        table = self.query_one(DataTable)
        table.add_columns(*self.COLUMNS)
        for opt, score in self.ranked:
            table.add_row(*self._cells(self.read(opt), score))
        table.focus()
        self._show_footer()
        self.set_interval(REFRESH_SECONDS, self._refresh)

    def _refresh(self) -> None:
        if not self.is_connected():
            self.dismiss(None)
            return
        table = self.query_one(DataTable)
        for row, (opt, score) in enumerate(self.ranked):
            live = self.read(opt)
            cells = self._cells(live, score)
            if not self.still_eligible(live):
                cells = (Text(cells[0], style="yellow"), *cells[1:])
            for col, value in enumerate(cells):
                table.update_cell_at(Coordinate(row, col), value)
        self._show_footer()

    def _selected(self):
        table = self.query_one(DataTable)
        row = table.cursor_row
        return self.ranked[row][0]

    def _show_footer(self, refusal: str = "") -> None:
        live = self.read(self._selected())
        if refusal:
            text = refusal
        elif live.mid > 0:
            quantity = self.quantity_for(live.mid)
            cost = quantity * live.mid * CONTRACT_MULTIPLIER
            text = f"{quantity} contracts  ~${cost:,.2f}"
        else:
            text = "no live bid/ask"
        self.query_one("#picker_footer", Static).update(text)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._show_footer()

    def action_choose(self) -> None:
        live = self.read(self._selected())
        if live.mid <= 0:
            self._show_footer("no live bid/ask: can't price this contract")
            return
        self.dismiss(live)

    def action_cancel(self) -> None:
        self.dismiss(None)

    @staticmethod
    def _cells(opt, score: float) -> tuple[str, ...]:
        def price(value: float) -> str:
            value = num(value)
            return f"{value:.2f}" if value > 0 else "--"

        return (
            f"{opt.strike:g}",
            price(opt.bid),
            price(opt.ask),
            price(opt.spread),
            f"{num(opt.delta):.2f}",
            f"{num(opt.gamma):.4f}",
            f"{num(opt.implied_volatility):.0%}",
            abbreviate_volume(opt.volume),
            f"{score:.2f}",
        )


class ConfirmStockOrderScreen(
    ModalScreen[tuple[bool, str, int | None, float | None, bool]]
):
    """Modal dialog for opening a Long or Short stock position."""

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

    def __init__(
        self,
        direction: Direction,
        budget: float | None,
        budget_pct: int | None,
        risk: float | None = None,
        risk_pct: float | None = None,
    ):
        super().__init__()
        self.direction = direction
        self.budget = budget
        self.budget_pct = budget_pct
        self.risk = risk
        self.risk_pct = risk_pct

    def compose(self) -> ComposeResult:
        if self.budget:
            budget_info = f"BUDGET: ${self.budget:,.0f} ({self.budget_pct}%)"
            placeholder = "auto (budget)"
        elif self.budget_pct:
            budget_info = f"BUDGET: N/A ({self.budget_pct}%, no cash data)"
            placeholder = "e.g. 100"
        elif self.risk_pct:
            budget_info = "BUDGET: OFF (no cap)"
            placeholder = "e.g. 100"
        else:
            budget_info = "BUDGET: OFF (quantity required)"
            placeholder = "e.g. 100"
        if self.risk:
            risk_info = f"RISK: ${self.risk:,.0f} ({self.risk_pct:g}%)"
            placeholder = "auto (risk)"
        elif self.risk_pct:
            risk_info = f"RISK: N/A ({self.risk_pct:g}%, no net liq data)"
            # A blank quantity is refused while the Risk can't be computed
            placeholder = "required (no net liq)"
        else:
            risk_info = "RISK: OFF"

        with Container(id="confirm_stock_dialog"):
            yield Static(
                f"-- OPEN {self.direction.value} STOCK --", id="confirm_stock_title"
            )
            yield Rule()
            yield Label("SYMBOL:", classes="input_label")
            yield Input(id="stock_symbol", placeholder="e.g. AAPL")
            yield Label("QUANTITY:", classes="input_label")
            yield Input(id="stock_quantity", placeholder=placeholder, type="integer")
            yield Label("STOP PRICE:", classes="input_label")
            yield Input(id="stock_stop", placeholder="optional", type="number")
            yield Checkbox("EXTENDED HOURS", id="stock_outside_rth")
            yield Label("LMT entry; SL active in RTH only", classes="dialog_info")
            yield Label(budget_info, classes="dialog_info")
            yield Label(risk_info, id="stock_risk", classes="dialog_info")
            yield Rule()
            with Horizontal(id="confirm_stock_buttons"):
                variant = "success" if self.direction is Direction.LONG else "error"
                yield Button(
                    f"OPEN {self.direction.value}",
                    variant=variant,
                    id="confirm_stock_yes",
                )
                yield Button("CANCEL", id="confirm_stock_no")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "stock_symbol":
            event.input.value = event.input.value.upper()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm_stock_yes":
            self._capture_and_dismiss()
        else:
            self.dismiss((False, "", None, None, False))

    def action_confirm_order(self) -> None:
        self._capture_and_dismiss()

    def action_dismiss_cancel(self) -> None:
        self.dismiss((False, "", None, None, False))

    def _capture_and_dismiss(self):
        """Dismiss with (confirmed, symbol, quantity, stop_price, outside_rth).

        A blank quantity or stop price is None; an unparsable one is 0, which
        the Open refuses.
        """
        symbol = self.query_one("#stock_symbol", Input).value.strip().upper()
        raw_quantity = self.query_one("#stock_quantity", Input).value.strip()
        try:
            quantity = int(raw_quantity) if raw_quantity else None
        except ValueError:
            quantity = 0
        raw_stop = self.query_one("#stock_stop", Input).value.strip()
        try:
            stop_price = float(raw_stop) if raw_stop else None
        except ValueError:
            stop_price = 0.0
        if stop_price is not None and not math.isfinite(stop_price):
            stop_price = 0.0
        outside_rth = self.query_one("#stock_outside_rth", Checkbox).value
        self.dismiss((True, symbol, quantity, stop_price, outside_rth))


class ConfirmClosePositionScreen(ModalScreen[bool]):
    """Modal dialog for closing an open position."""

    DEFAULT_CSS = """
    ConfirmClosePositionScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.85);
    }
    #close_pos_dialog {
        width: 44;
        height: auto;
        border: solid #ff4444;
        background: #0a0a0a;
        padding: 1 2;
    }
    #close_pos_title {
        color: #ff4444;
        text-style: bold;
        text-align: center;
        width: 100%;
    }
    #close_pos_buttons {
        width: 100%;
        height: auto;
        align: center middle;
        margin-top: 1;
    }
    """

    BINDINGS = [
        ("escape", "dismiss_cancel", "Cancel"),
        Binding("enter", "confirm_close", "Confirm", priority=True),
    ]

    def __init__(
        self,
        position: "Position",
        quantity: int | None = None,
        heading: str = "CLOSE POSITION",
        stop_price: float | None = None,
    ):
        super().__init__()
        self.position = position
        self.quantity = quantity  # None closes all of it
        self.heading = heading
        self.stop_price = stop_price  # set: confirm a break-even stop, not a sale

    def compose(self) -> ComposeResult:
        pos = self.position
        symbol = display_symbol(pos.localSymbol or pos.symbol)
        qty = abs(pos.quantity)
        close_qty = qty if self.quantity is None else self.quantity
        direction = "LONG" if pos.quantity > 0 else "SHORT"
        action = "SELL" if pos.quantity > 0 else "BUY"
        pnl = pos.total_pnl
        sign = "+" if pnl >= 0 else ""

        with Container(id="close_pos_dialog"):
            yield Static(f"-- {self.heading} --", id="close_pos_title")
            yield Rule()
            yield Label(f"SYMBOL:   {symbol}", classes="dialog_info")
            yield Label(f"POSITION: {direction} {qty:,.0f}", classes="dialog_info")
            if self.stop_price is None:
                order = f"{action} {close_qty:,.0f} @ MKT"
            else:
                order = f"{action} {qty:,.0f} STP @ {self.stop_price:,.2f}"
            yield Label(f"ACTION:   {order}", classes="dialog_info")
            yield Label(f"P&L:      {sign}{pnl:,.2f}", classes="dialog_info")
            yield Rule()
            with Horizontal(id="close_pos_buttons"):
                yield Button(
                    f"{action} {close_qty:,.0f}"
                    if self.stop_price is None
                    else "SET STOP",
                    variant="error" if self.stop_price is None else "warning",
                    id="close_pos_confirm",
                )
                yield Button("CANCEL", id="close_pos_cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close_pos_confirm":
            self.dismiss(True)
        else:
            self.dismiss(False)

    def action_confirm_close(self) -> None:
        self.dismiss(True)

    def action_dismiss_cancel(self) -> None:
        self.dismiss(False)


class SetBracketScreen(ModalScreen[tuple[float | None, float | None] | None]):
    """Modal dialog for a held position's Stop Loss and Take Profit prices.

    Dismisses with (stop, target), None for a field left blank, or with None
    when cancelled.
    """

    DEFAULT_CSS = """
    SetBracketScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.85);
    }
    #bracket_dialog {
        width: 44;
        height: auto;
        max-height: 100%;
        overflow-y: auto;
        border: solid #ff6600;
        background: #0a0a0a;
        padding: 1 2;
    }
    #bracket_title {
        color: #ff6600;
        text-style: bold;
        text-align: center;
        width: 100%;
    }
    #bracket_error {
        color: #ff4444;
    }
    #bracket_buttons {
        width: 100%;
        height: auto;
        align: center middle;
    }
    """

    BINDINGS = [
        ("escape", "dismiss_cancel", "Cancel"),
        Binding("enter", "confirm_bracket", "Confirm", priority=True),
    ]

    def __init__(
        self,
        position: Position,
        stop_price: float | None,
        target_price: float | None,
        mixed_prices: bool = False,
    ):
        super().__init__()
        self.position = position
        self.stop_price = stop_price
        self.target_price = target_price
        self.mixed_prices = mixed_prices  # its Brackets differ: confirming unifies

    def compose(self) -> ComposeResult:
        pos = self.position
        symbol = display_symbol(pos.localSymbol or pos.symbol)
        direction = "LONG" if pos.quantity > 0 else "SHORT"

        def value(price: float | None) -> str:
            return "" if price is None else f"{price:.2f}"

        with Container(id="bracket_dialog"):
            yield Static("-- STOP LOSS / TAKE PROFIT --", id="bracket_title")
            yield Rule()
            yield Label(f"SYMBOL:   {symbol}", classes="dialog_info")
            yield Label(
                f"POSITION: {direction} {abs(pos.quantity):,.0f}",
                classes="dialog_info",
            )
            yield Label(
                f"ENTRY:    {pos.break_even_price():,.2f}", classes="dialog_info"
            )
            yield Label(f"MARKET:   {pos.market_price:,.2f}", classes="dialog_info")
            yield Label("STOP PRICE:", classes="input_label")
            yield Input(
                value(self.stop_price),
                id="bracket_stop",
                type="number",
                placeholder="blank = unchanged",
            )
            yield Label("TAKE PROFIT:", classes="input_label")
            yield Input(
                value(self.target_price),
                id="bracket_target",
                type="number",
                placeholder="blank = unchanged",
            )
            if self.mixed_prices:
                yield Label("Brackets differ: confirming unifies them")
            yield Label("", id="bracket_error")
            with Horizontal(id="bracket_buttons"):
                yield Button("SET SL/TP", variant="warning", id="bracket_confirm")
                yield Button("CANCEL", id="bracket_cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "bracket_confirm":
            self.action_confirm_bracket()
        else:
            self.dismiss(None)

    def action_confirm_bracket(self) -> None:
        prices: list[float | None] = []
        for field in ("#bracket_stop", "#bracket_target"):
            raw = self.query_one(field, Input).value.strip()
            try:
                price = float(raw) if raw else None
            except ValueError:
                price = 0.0
            if price is not None and not price > 0:
                self.show_error("Prices must be positive numbers")
                return
            prices.append(price)
        if prices == [None, None]:
            self.show_error("Enter a stop and/or a take profit")
            return
        self.dismiss((prices[0], prices[1]))

    def show_error(self, message: str) -> None:
        self.query_one("#bracket_error", Label).update(message)

    def action_dismiss_cancel(self) -> None:
        self.dismiss(None)


class SetTrailScreen(ModalScreen[tuple[str, float] | None]):
    """Modal dialog for a held position's trailing stop distance.

    Dismisses with ("percent" | "amount", distance), or None when cancelled.
    """

    DEFAULT_CSS = """
    SetTrailScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.85);
    }
    #trail_dialog {
        width: 44;
        height: auto;
        max-height: 100%;
        overflow-y: auto;
        border: solid #ff6600;
        background: #0a0a0a;
        padding: 1 2;
    }
    #trail_title {
        color: #ff6600;
        text-style: bold;
        text-align: center;
        width: 100%;
    }
    #trail_error {
        color: #ff4444;
    }
    #trail_buttons {
        width: 100%;
        height: auto;
        align: center middle;
    }
    """

    BINDINGS = [
        ("escape", "dismiss_cancel", "Cancel"),
        Binding("enter", "confirm_trail", "Confirm", priority=True),
    ]

    def __init__(self, position: Position, percent: float | None = None):
        super().__init__()
        self.position = position
        self.percent = percent

    def compose(self) -> ComposeResult:
        pos = self.position
        symbol = display_symbol(pos.localSymbol or pos.symbol)
        direction = "LONG" if pos.quantity > 0 else "SHORT"
        with Container(id="trail_dialog"):
            yield Static("-- TRAILING STOP --", id="trail_title")
            yield Rule()
            yield Label(f"SYMBOL:   {symbol}", classes="dialog_info")
            yield Label(
                f"POSITION: {direction} {abs(pos.quantity):,.0f}",
                classes="dialog_info",
            )
            yield Label(f"MARKET:   {pos.market_price:,.2f}", classes="dialog_info")
            yield Label("DISTANCE:", classes="input_label")
            yield Input(
                "" if self.percent is None else f"{self.percent:g}",
                id="trail_distance",
                type="number",
            )
            with RadioSet(id="trail_unit"):
                yield RadioButton("% of price", value=True, id="trail_percent")
                yield RadioButton("$ amount", id="trail_amount")
            yield Label("", id="trail_error")
            with Horizontal(id="trail_buttons"):
                yield Button("SET TRAIL", variant="warning", id="trail_confirm")
                yield Button("CANCEL", id="trail_cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "trail_confirm":
            self.action_confirm_trail()
        else:
            self.dismiss(None)

    def action_confirm_trail(self) -> None:
        raw = self.query_one("#trail_distance", Input).value.strip()
        try:
            distance = float(raw)
        except ValueError:
            distance = 0.0
        percent = self.query_one("#trail_percent", RadioButton).value
        if not distance > 0 or (percent and distance >= 100):
            self.query_one("#trail_error", Label).update(
                "Enter a distance > 0 (below 100 for %)"
            )
            return
        self.dismiss(("percent" if percent else "amount", distance))

    def action_dismiss_cancel(self) -> None:
        self.dismiss(None)


class TradingApp(App):
    """Trading TUI application."""

    DARK = True
    CSS_PATH = "app.tcss"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "reconnect", "Reconnect"),
        ("c", "order_call", "Call"),
        ("p", "order_put", "Put"),
        ("l", "open_long", "Long Stock"),
        ("s", "open_short", "Short Stock"),
        ("x", "close_position", "Close Pos"),
        ("x", "cancel_order", "Cancel Order"),
        ("h", "close_half", "Close Half"),
        ("space", "close_half", "Close Half"),
        # One Footer hint stands for all nine
        *(
            Binding(
                key,
                f"close_part({tenths})",
                "Partial",
                key_display="⇧1-9",
                show=tenths == 1,
            )
            for tenths, key in enumerate(PARTIAL_KEYS, 1)
        ),
        ("b", "break_even", "Break Even"),
        ("t", "set_bracket", "SL/TP"),
        ("T", "set_trailing_stop", "Trail"),
        ("space", "cancel_order", "Cancel Order"),
        # ("d", "close_all", "Close All"),
        # One m, two labels: check_action() hides the one that doesn't apply
        ("m", "maximize_positions", "Maximize"),
        ("m", "restore_positions", "Restore"),
        Binding("escape", "restore_positions", "Restore", show=False),
        Binding("enter", "close_position", "Close Pos", show=False),
        ("ctrl+c", "clear_logs", "Clear Log"),
    ]
    # m: the status and account bars stay, MODE and LOSS LIMIT matter while
    # trading from the maximized table
    positions_maximized = reactive(False, init=False, bindings=True)

    # The Telegram Signal feed is switched off: no Signals panel and no
    # connection. Set to True to bring both back.
    signal_feed_enabled = False

    def __init__(self):
        super().__init__()
        self.config = IBConfig.from_env()
        self.client = IBClient(self.config)
        self.log_messages: list[LogMessage] = []  # newest first
        self.max_logs = 200
        self._positions: list[Position] = []
        self._orders: list[Order] = []

        self.client.on_log = self.on_log
        self.client.on_account_update = self.on_account_update
        self.client.on_positions_update = self.on_positions_update
        self.client.on_orders_update = self.on_orders_update

        self.signals: list[Signal] = []  # newest first
        self.max_signals = 200
        self.feed = TelegramFeed(TelegramConfig.from_env())
        self.feed.on_log = self.on_log
        self.feed.on_signal = self.on_signal
        self.feed.on_status = self.on_signal_feed_status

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
                yield Static("LOSS LIMIT", classes="metric_label")
                yield Static("--", id="account_loss_limit", classes="metric_value")
            with Container(classes="metric_box"):
                yield Static("DAILY P&L", classes="metric_label")
                yield Static("--", id="account_daily_pnl", classes="metric_value")
            with Container(classes="metric_box"):
                yield Static("MODE", classes="metric_label")
                # Unknown until connect() discovers which port is open
                yield Static("--", id="account_mode", classes="metric_value")
            with Container(classes="metric_box"):
                yield Static("STATUS", classes="metric_label")
                yield Static(
                    "OFFLINE",
                    id="connection_status",
                    classes="metric_value status_disconnected",
                )

        # Main content: left (positions + orders) | right (activity log)
        with Horizontal(id="main_container"):
            with Vertical(id="left_col"):
                with Container(id="positions_panel", classes="panel"):
                    yield Static("POSITIONS", classes="panel_title")
                    # renderable: the selected row keeps its P&L color
                    table = FullWidthDataTable(
                        id="positions_table",
                        cursor_type="row",
                        cursor_foreground_priority="renderable",
                    )
                    table.add_columns(
                        "SYMBOL",
                        "QTY",
                        "COST",
                        "MKT VALUE",
                        "UNREALIZED(%)",
                        "REALIZED(%)",
                        "SL",
                        "TP",
                    )
                    yield table

                with Container(id="orders_panel", classes="panel"):
                    yield Static("OPEN ORDERS", classes="panel_title")
                    orders_table = FullWidthDataTable(
                        id="orders_table",
                        cursor_type="row",
                        # The selected row keeps its colors (side, SL/TP tag)
                        cursor_foreground_priority="renderable",
                    )
                    orders_table.add_columns(
                        "SYMBOL", "SIDE", "QTY", "TYPE", "PRICE", "TIF", "STATUS"
                    )
                    yield orders_table

            with Vertical(id="right_col"):
                with Container(id="log_panel", classes="panel"):
                    yield Static("ACTIVITY LOG", classes="panel_title")
                    with ScrollableContainer(id="logs_scroll", can_focus=False):
                        yield Static("", id="logs_content")

                if self.signal_feed_enabled:
                    with Container(id="signals_panel", classes="panel"):
                        yield Static(
                            self.signals_title(self.feed.status),
                            id="signals_title",
                            classes="panel_title",
                        )
                        with ScrollableContainer(id="signals_scroll", can_focus=False):
                            yield Static("", id="signals_content")

        yield Footer()

    async def on_mount(self) -> None:
        self.set_interval(1, self.update_clock)
        self.update_clock()
        self.log_config_source()
        self.connect_to_ib()
        self.set_interval(ORDERS_REFRESH_SECONDS, self.refresh_orders)
        if self.signal_feed_enabled:
            self.start_signal_feed()

    @work(group="orders_refresh")
    async def refresh_orders(self) -> None:
        if self.client.connected and self.client.ib.isConnected():
            await self.client.refresh_orders()

    def log_config_source(self):
        if ENV_FILE:
            level, message = LogLevel.INFO, f"Config: {ENV_FILE}"
        else:
            level, message = (
                LogLevel.WARNING,
                f"No .env found; using defaults (expected {config_dir() / '.env'})",
            )
        self.on_log(LogMessage(timestamp=datetime.now(), level=level, message=message))
        if IBConfig.port_is_set():
            self.on_log(
                LogMessage(
                    timestamp=datetime.now(),
                    level=LogLevel.WARNING,
                    message="IB_PORT is no longer used (the API port is "
                    "discovered); remove it from .env",
                )
            )

    def update_clock(self):
        now = datetime.now().strftime("%H:%M:%S")
        mode = self.client.mode
        status = f"{now}  {mode.value} MODE" if mode else now
        self.query_one("#status_right", Static).update(status)

    @work(exclusive=True)
    async def connect_to_ib(self):
        connected = await self.client.connect()
        self.update_connection_status(connected)

    @work(group="telegram", exclusive=True)
    async def start_signal_feed(self):
        await self.feed.start()

    def update_connection_status(self, connected: bool):
        mode = self.client.mode
        badge = self.query_one("#account_mode", Static)
        badge.update(mode.value if mode else "--")
        badge.set_class(mode is TradingMode.PAPER, "mode_paper")
        badge.set_class(mode is TradingMode.LIVE, "mode_live")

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
        self.log_messages.insert(0, log_msg)
        del self.log_messages[self.max_logs :]

        lines = Text()
        for i, msg in enumerate(self.log_messages):
            if i:
                lines.append("\n")
            tag, style = LOG_STYLES[msg.level]
            time_str = msg.timestamp.strftime("%H:%M:%S")
            lines.append(f"{time_str} {tag} {msg.message}", style=style)
        self.query_one("#logs_content", Static).update(lines)

    @staticmethod
    def signals_title(status: SignalFeedStatus) -> str:
        return f"SIGNALS · TELEGRAM — {status.value}"

    def on_signal_feed_status(self, status: SignalFeedStatus):
        self.query_one("#signals_title", Static).update(self.signals_title(status))

    def on_signal(self, signal: Signal):
        self.signals.insert(0, signal)
        del self.signals[self.max_signals :]

        lines = Text()
        for i, sig in enumerate(self.signals):
            if i:
                lines.append("\n")
            lines.append(sig.timestamp.strftime("%H:%M:%S"), style="dim")
            lines.append(f"  {sig.action.label:<13}", style=SIGNAL_STYLES[sig.action])
            lines.append(f"  {sig.instrument.upper() or '?':<7}  ", style="bold white")  # type: ignore
            lines.append(f"[{sig.chat_title}]: ", style="#888888")
            lines.append(sig.text)
        self.query_one("#signals_content", Static).update(lines)

    @staticmethod
    def dollars(value: float | None) -> str:
        """`$12,345` in whole dollars, or -- while IB hasn't sent the value
        (unknown is never shown as $0)."""
        return "--" if value is None else f"${value:,.0f}"

    def on_account_update(self, account: Account):
        self.query_one("#account_id", Static).update(account.account_id or "--")
        self.query_one("#account_cash", Static).update(
            self.dollars(account.cash_balance)
        )
        self.query_one("#account_netliq", Static).update(
            self.dollars(account.net_liquidation)
        )
        self.query_one("#account_bp", Static).update(self.dollars(account.buying_power))

        pnl = account.daily_pnl
        sign = "+" if pnl >= 0 else ""
        pnl_style = "bold lime" if pnl >= 0 else "bold red"
        daily_pnl = f"{sign}${pnl:,.2f}"
        # The amount alone while net liq is unknown, like REALIZED(%) without a base
        pct = account.daily_pnl_percentage()
        if pct is not None:
            daily_pnl += f" ({sign}{pct:.2f}%)"
        self.query_one("#account_daily_pnl", Static).update(
            Text(daily_pnl, style=pnl_style)
        )

        loss_pct = self.config.daily_loss_percent()
        loss_limit = self.client.daily_loss_limit()
        loss_limit_widget = self.query_one("#account_loss_limit", Static)
        if not loss_pct:
            loss_limit_widget.update(Text("OFF", style="dim"))
        elif loss_limit is None:
            # Never a limit computed from an unknown net liq; red as Opens are
            # refused until it can be checked
            loss_limit_widget.update(Text("--", style="bold red"))
        else:
            refusing_opens = self.client.daily_loss_refusal() is not None
            limit_style = "bold red" if refusing_opens else "bold white"
            loss_limit_widget.update(
                Text(f"${loss_limit:,.0f} ({loss_pct}%)", style=limit_style)
            )

    def on_positions_update(self, positions: list[Position]):
        self._positions = positions
        table = self.query_one("#positions_table", DataTable)
        # Rows are keyed by con_id and kept in self._positions order, which
        # action_close_position relies on. Three-line rows with the text
        # centered: a blank line above and below each position
        rows = {
            str(pos.con_id): [
                Align(cell, vertical="middle") for cell in self.position_cells(pos)
            ]
            for pos in positions
        }
        if list(rows) == [row.key.value for row in table.ordered_rows]:
            # Same positions in the same order (a live P&L tick): updating in
            # place leaves the cursor and the scroll alone
            for key, cells in rows.items():
                for column, cell in zip(table.ordered_columns, cells):
                    table.update_cell(key, column.key, cell, update_width=True)
        else:
            self.rebuild_keeping_selection(table, rows, height=3)

    @staticmethod
    def pnl_color(pnl: float) -> str:
        # Rich color names: DataTable cells are styled by Rich, which doesn't
        # know CSS names like "lime" and would silently drop them
        return "green" if pnl > 0 else "red" if pnl < 0 else ""

    @staticmethod
    def pnl_cell(pnl: float, percentage: float | None) -> Text:
        """`+150.00 [+30%]`, bold and colored by the sign of its own
        amount; the amount alone when there is no percentage."""
        sign = "+" if pnl > 0 else ""
        text = f"{sign}{pnl:,.2f}"
        if percentage is not None:
            text += f" [{sign}{percentage:,.0f}%]"
        return Text(text, style=f"bold {TradingApp.pnl_color(pnl)}")

    @staticmethod
    def exit_cell(prices: tuple[float, ...], trailing: int = 0) -> Text:
        """The first price and how many more exits rest (`95.00 +1`), TRAIL
        for trailing stops alone, or -- with none."""
        if prices:
            text, more = f"{prices[0]:,.2f}", len(prices) - 1 + trailing
        elif trailing:
            text, more = "TRAIL", trailing - 1
        else:
            return Text("--")
        return Text(f"{text} +{more}" if more else text)

    @staticmethod
    def position_cells(pos: Position) -> list[Text]:
        # The symbol is colored by market direction and the P&L cells by
        # their sign; the rest stay plain
        symbol = Text(
            display_symbol(pos.localSymbol or pos.symbol),
            style=BULLISH_COLOR if pos.is_bullish else BEARISH_COLOR,
        )
        values = (
            f"{pos.quantity:,.0f}",
            f"{pos.avg_cost * pos.quantity:.2f}",
            f"{pos.market_value:,.2f}",
        )
        if pos.realized_pnl == 0:
            realized = Text("--")
        else:
            realized = TradingApp.pnl_cell(
                pos.realized_pnl, pos.realized_pnl_percentage()
            )
        return [
            symbol,
            *(Text(value) for value in values),
            TradingApp.pnl_cell(pos.unrealized_pnl, pos.unrealized_pnl_percentage()),
            realized,
            TradingApp.exit_cell(pos.stop_prices, pos.trailing_stops),
            TradingApp.exit_cell(pos.target_prices),
        ]

    @staticmethod
    def rebuild_keeping_selection(
        table: DataTable, rows: dict[str, list[RenderableType]], height: int = 1
    ):
        """Replace the table's rows, keeping the selected row and the scroll.

        clear() sends the cursor and the scroll back to the top. The cursor
        goes back to the selected row's key; when that row is gone, it stays
        on the row that took its place (the table clamps it to the last row).
        """
        fallback_row = table.cursor_row
        scroll_x, scroll_y = table.scroll_x, table.scroll_y
        selected_key = None
        if table.row_count:
            cursor = table.cursor_coordinate
            selected_key = table.coordinate_to_cell_key(cursor).row_key
        table.clear()
        for key, cells in rows.items():
            table.add_row(*cells, key=key, height=height)
        if selected_key is not None and selected_key in table.rows:
            table.move_cursor(row=table.get_row_index(selected_key), scroll=False)
        else:
            table.move_cursor(row=fallback_row, scroll=False)
        # The table still scrolls to the cursor after the refresh, but only
        # when the cursor would be out of view
        table.scroll_to(scroll_x, scroll_y, animate=False)

    @staticmethod
    def order_symbol_cell(order: Order) -> Text:
        """The symbol, after the Bracket marks of a protective leg: `├ ◂ SPY`,
        the tag red for a Stop Loss and green for a Take Profit."""
        symbol = display_symbol(order.symbol)
        if not order.tree:
            return Text(symbol)
        color = {"SL": "red", "TP": "green"}.get(order.leg, "")
        return Text.assemble(f"{order.tree} ", ("◂", color), f" {symbol}")

    def on_orders_update(self, orders: list[Order]):
        self._orders = orders
        table = self.query_one("#orders_table", DataTable)
        rows = {
            order.row_key: [
                self.order_symbol_cell(order),
                Text(
                    order.side.value,
                    style="bold green" if order.side == OrderSide.BUY else "bold red",
                ),
                Text(str(order.quantity)),
                Text(order.order_type),
                Text(order.display_price),
                Text(order.tif),
                Text(order.status),
            ]
            for order in orders
        }
        if list(rows) == [row.key.value for row in table.ordered_rows]:
            for key, cells in rows.items():
                for column, cell in zip(table.ordered_columns, cells):
                    table.update_cell(key, column.key, cell, update_width=True)
        else:
            self.rebuild_keeping_selection(table, rows)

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
        self.update_connection_status(False)
        self.connect_to_ib()

    def action_clear_logs(self):
        self.log_messages.clear()
        self.query_one("#logs_content", Static).update("")
        self.query_one("#logs_scroll", ScrollableContainer).scroll_home(animate=False)

    @work(exclusive=True)
    async def action_order_call(self):
        await self.order_option("CALL", "C")

    @work(exclusive=True)
    async def action_order_put(self):
        await self.order_option("PUT", "P")

    async def order_option(self, name: str, right: str) -> None:
        """Symbol dialog, then the contract picker, then the bracket order."""
        confirmed, symbol = await self.push_screen_wait(ConfirmOptionOrderScreen(name))
        if not (confirmed and symbol):
            return
        self.client.log(LogLevel.INFO, f"Looking up the {symbol} option chain...")
        chain = await self.client.get_opt_chain(
            symbol,
            right=right,
            moneyness="OTM",
            num_options=self.config.number_of_strikes(),
            allow_0dte=self.config.allow_0dte(),
        )
        # The chain's market data lines stream the picker's quotes: whatever
        # happens from here, they are released once it closes.
        try:
            ranked = self.client.rank_option_chain(chain.options)
            if not ranked:
                return
            criteria = self.config.opt_criteria()
            option = await self.push_screen_wait(
                ContractPickerScreen(
                    name,
                    symbol,
                    ranked,
                    read=chain.live,
                    quantity_for=self.client.option_quantity,
                    is_connected=lambda: self.client.connected,
                    still_eligible=lambda opt: reject_reason(
                        opt, self.client.budget(), criteria
                    )
                    is None,
                )
            )
        finally:
            chain.release()
        if option is None:
            if not self.client.connected:
                self.client.log(
                    LogLevel.ERROR,
                    "IB disconnected while choosing a contract; no order sent",
                )
            return
        await self.client.open_option_position(
            option, action="BUY", order_type=self.config.order_type()
        )

    def action_open_long(self):
        self.open_stock(Direction.LONG)

    def action_open_short(self):
        self.open_stock(Direction.SHORT)

    @work(exclusive=True)
    async def open_stock(self, direction: Direction):
        (
            confirmed,
            symbol,
            quantity,
            stop_price,
            outside_rth,
        ) = await self.push_screen_wait(
            ConfirmStockOrderScreen(
                direction,
                self.client.budget(),
                self.config.budget_percent(),
                self.client.risk(),
                self.config.risk_percent(),
            )
        )
        if confirmed and symbol:
            await self.client.open_equity_position(
                symbol,
                direction,
                quantity,
                stop_price=stop_price,
                outside_rth=outside_rth,
            )

    def selected_position(self) -> Position | None:
        table = self.query_one("#positions_table", DataTable)
        if not self._positions or table.row_count == 0:
            return None

        row_idx = table.cursor_row
        if row_idx < 0 or row_idx >= len(self._positions):
            return None
        return self._positions[row_idx]

    def selected_order(self) -> Order | None:
        table = self.query_one("#orders_table", DataTable)
        if not self._orders or table.row_count == 0:
            return None
        row_idx = table.cursor_row
        if row_idx < 0 or row_idx >= len(self._orders):
            return None
        return self._orders[row_idx]

    @work(group="orders")
    async def action_cancel_order(self):
        order = self.selected_order()
        if order is not None:
            await self.client.cancel_order(order)

    @work(exclusive=True)
    async def action_close_position(self):
        position = self.selected_position()
        if not position:
            return
        confirmed = await self.push_screen_wait(ConfirmClosePositionScreen(position))
        if confirmed:
            await self.client.close_position(position)

    @work(exclusive=True)
    async def action_close_half(self):
        position = self.selected_position()
        if not position:
            return
        screen = ConfirmClosePositionScreen(
            position, position.half_quantity(), heading="CLOSE HALF"
        )
        if await self.push_screen_wait(screen):
            await self.client.close_half_position(position)

    @work(exclusive=True)
    async def action_close_part(self, tenths: int):
        position = self.selected_position()
        if not position:
            return
        screen = ConfirmClosePositionScreen(
            position,
            position.part_quantity(tenths),
            heading=f"CLOSE {tenths * 10}%",
        )
        if await self.push_screen_wait(screen):
            await self.client.close_part_position(position, tenths)

    @work(exclusive=True)
    async def action_break_even(self):
        position = self.selected_position()
        if not position:
            return
        screen = ConfirmClosePositionScreen(
            position,
            heading="BREAK EVEN STOP",
            stop_price=position.break_even_price(),
        )
        if await self.push_screen_wait(screen):
            await self.client.set_break_even_stop(position)

    @work(exclusive=True)
    async def action_set_bracket(self):
        position = self.selected_position()
        if not position:
            return
        stop, target, mixed = self.client.resting_bracket_prices(position)
        default_stop, default_target = position.bracket_prices(
            self.config.sl_percent(), self.config.tp_percent()
        )
        screen = SetBracketScreen(
            position,
            default_stop if stop is None else stop,
            default_target if target is None else target,
            mixed,
        )
        prices = await self.push_screen_wait(screen)
        if prices:
            await self.client.set_bracket(position, *prices)

    @work(exclusive=True)
    async def action_set_trailing_stop(self):
        position = self.selected_position()
        if not position:
            return
        choice = await self.push_screen_wait(
            SetTrailScreen(position, self.config.sl_percent())
        )
        if choice:
            unit, distance = choice
            await self.client.set_trailing_stop(
                position,
                **({"percent": distance} if unit == "percent" else {"amount": distance}),
            )

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        # A hidden action also passes its key on to the next binding for it
        if action == "maximize_positions":
            return not self.positions_maximized
        if action == "restore_positions":
            return self.positions_maximized
        # x and space close from the positions table, cancel from the orders one
        on_orders = getattr(self.focused, "id", None) == "orders_table"
        if action == "cancel_order":
            return on_orders
        if action in (
            "close_position",
            "close_half",
            "close_part",
            "break_even",
            "set_bracket",
            "set_trailing_stop",
        ):
            return not on_orders
        return True

    def action_maximize_positions(self):
        self.positions_maximized = True

    def action_restore_positions(self):
        self.positions_maximized = False

    def watch_positions_maximized(self, maximized: bool):
        self.screen.set_class(maximized, "positions_maximized")
        if maximized:
            # Tab may have left focus on the orders table, which is now hidden
            self.query_one("#positions_table", DataTable).focus()

    async def action_quit(self):
        await self.feed.stop()
        await self.client.disconnect()
        self.exit()


def main():
    parser = argparse.ArgumentParser(prog="trade-kit")
    parser.add_argument(
        "--telegram-login",
        action="store_true",
        help="Log in to Telegram on the terminal and save the session",
    )
    parser.add_argument(
        "--telegram-chats",
        action="store_true",
        help="List your Telegram chats and their IDs (for TG_CHATS)",
    )
    args = parser.parse_args()

    if args.telegram_login:
        asyncio.run(telegram_feed.login(TelegramConfig.from_env()))
        return
    if args.telegram_chats:
        asyncio.run(telegram_feed.list_chats(TelegramConfig.from_env()))
        return

    app = TradingApp()
    app.run()


if __name__ == "__main__":
    main()
