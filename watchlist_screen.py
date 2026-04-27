"""Watchlist TUI screen — real-time flow and absorption monitoring.

Displays a live table of watched tickers with:
- Price, bid/ask DOM ratio bar
- Wall detection (support / resistance levels)
- Absorption signal (iceberg order detection)
- Trend clock (sustained buy/sell pressure duration)
- Sound/visual alert on significant signals

Usage (standalone):
    python watchlist_screen.py

Usage (from app.py):
    from watchlist_screen import WatchlistScreen
    await self.push_screen(WatchlistScreen(ib_client=client))
"""

import asyncio
from typing import Dict, List, Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Label, Static
from textual.containers import Vertical

from ib_client import IBClient
from ib_config import IBConfig
from models import WatchlistItem
from watchlist import DEFAULT_THRESHOLDS


# Symbols shown when no list is passed
_DEFAULT_SYMBOLS = list(DEFAULT_THRESHOLDS.keys())

# Signal → (Rich color, label)
_SIGNAL_STYLES: Dict[str, tuple] = {
    "ABSORPTION (POSSIBLE REVERSAL)": ("bold red", "[red]ABSORPTION[/]"),
    "INSTITUTIONAL TREND (BUY)": ("bold green", "[green]INST. TREND BUY[/]"),
    "SELL PRESSURE": ("bold magenta", "[magenta]SELL PRESSURE[/]"),
    "NORMAL FLOW": ("dim white", "normal flow"),
    "WAITING...": ("dim white", "waiting…"),
}


def _ratio_bar(ratio: int, width: int = 20) -> str:
    """Return an ASCII bar representing the bid/ask ratio."""
    filled = int(ratio / 100 * width)
    empty = width - filled
    color = "green" if ratio >= 50 else "red"
    return f"[{color}]{'█' * filled}[/][dim]{'░' * empty}[/] {ratio:3d}%"


def _format_signal(signal: str) -> str:
    style, label = _SIGNAL_STYLES.get(signal, ("yellow", signal))
    return (
        f"[{style}]{label}[/]"
        if "ABSORPTION" not in label and "TREND" not in label and "SELL" not in label
        else label
    )


def _trend_time(seconds: int) -> str:
    if seconds <= 0:
        return "-"
    m, s = divmod(seconds, 60)
    return f"{m}m{s:02d}s" if m else f"{s}s"


class WatchlistScreen(Screen):
    """Real-time watchlist screen with flow and absorption alerts."""

    BINDINGS = [
        Binding("escape", "app.pop_screen", "Back"),
        Binding("r", "refresh_now", "Refresh"),
    ]

    CSS = """
    WatchlistScreen {
        background: $surface;
    }
    #status-bar {
        height: 1;
        background: $panel;
        color: $text-muted;
        padding: 0 1;
    }
    DataTable {
        height: 1fr;
    }
    """

    def __init__(
        self,
        ib_client: IBClient,
        symbols: Optional[List[str]] = None,
        thresholds: Optional[Dict[str, int]] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._client = ib_client
        self._symbols = symbols or _DEFAULT_SYMBOLS
        self._thresholds = thresholds
        self._latest_state: Dict[str, WatchlistItem] = {}
        self._alerts: List[str] = []

    # ------------------------------------------------------------------
    # Textual lifecycle
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("Connecting to watchlist…", id="status-bar")
        yield DataTable(id="watchlist-table", zebra_stripes=True, cursor_type="row")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        for label, key in [
            ("Symbol", "symbol"), ("Price", "price"), ("Ratio", "ratio"),
            ("Wall", "wall"), ("Signal", "signal"), ("Trend", "trend"),
            ("Strength", "strength"),
        ]:
            table.add_column(label, key=key)
        self.run_worker(self._start_subscriptions(), exclusive=True)
        self.set_interval(1, self._tick)

    async def on_unmount(self) -> None:
        await self._client.unsubscribe_watchlist()

    # ------------------------------------------------------------------
    # Workers / callbacks
    # ------------------------------------------------------------------

    async def _start_subscriptions(self) -> None:
        self.query_one("#status-bar", Static).update(
            f"Subscribing to {len(self._symbols)} symbols…"
        )
        await self._client.subscribe_watchlist(
            symbols=self._symbols,
            thresholds=self._thresholds,
            on_alert=self._on_alert,
        )
        self.query_one("#status-bar", Static).update(
            f"Watching {len(self._symbols)} symbols  |  press [b]R[/b] to force-refresh"
        )

    def _on_alert(self, symbol: str, signal: str) -> None:
        """Called from ib_async — same event loop as Textual, use call_later."""
        self.call_later(self._handle_alert, symbol, signal)

    def _handle_alert(self, symbol: str, signal: str) -> None:
        msg = f"[bold yellow]{symbol}[/]: {signal}"
        self._alerts.append(msg)
        self.notify(f"{symbol}: {signal}", title="Watchlist Alert", severity="warning")

    # ------------------------------------------------------------------
    # UI update
    # ------------------------------------------------------------------

    def _tick(self) -> None:
        """Refresh table from latest analyzer state (called every second)."""
        if self._client._watchlist_analyzer is None:
            return
        state = self._client._watchlist_analyzer.state
        table = self.query_one(DataTable)

        for symbol, item in state.items():
            row = (
                f"[bold cyan]{symbol}[/]",
                f"${item.price:.2f}" if item.price else "-",
                _ratio_bar(item.ratio),
                (
                    f"[yellow]{item.wall_type} {item.wall_price:.2f}[/]"
                    if item.wall_type
                    else "-"
                ),
                self._signal_markup(item),
                _trend_time(item.trend_seconds),
                f"{item.trend_strength}%",
            )
            # Add or update rows keyed by symbol
            if symbol in table.rows:
                for col_key, val in zip(
                    ["symbol", "price", "ratio", "wall", "signal", "trend", "strength"],
                    row,
                ):
                    table.update_cell(symbol, col_key, val)
            else:
                table.add_row(*row, key=symbol)

    def _signal_markup(self, item: WatchlistItem) -> str:
        s = item.signal
        if item.absorption:
            return f"[bold red blink]{s}[/]"
        if "BUY" in s:
            return f"[bold green]{s}[/]"
        if "SELL" in s:
            return f"[bold magenta]{s}[/]"
        if "SUPPORT" in s or "RESISTANCE" in s:
            return f"[yellow]{s}[/]"
        return f"[dim]{s}[/]"

    def action_refresh_now(self) -> None:
        self._tick()


# ------------------------------------------------------------------
# Standalone runner (for testing without the full app)
# ------------------------------------------------------------------


class WatchlistApp(App):
    """Standalone app that runs only the watchlist screen."""

    TITLE = "Eagle Eye — Watchlist"
    CSS = "Screen { background: #050505; }"

    def __init__(self, symbols: Optional[List[str]] = None):
        super().__init__()
        self._symbols = symbols or _DEFAULT_SYMBOLS

    def on_mount(self) -> None:
        config = IBConfig.from_env()
        self._client = IBClient(config)
        self.run_worker(self._connect_and_push(), exclusive=True)

    async def _connect_and_push(self) -> None:
        connected = await self._client.connect()
        if not connected:
            self.notify("Failed to connect to IB", severity="error")
            return
        await self.push_screen(
            WatchlistScreen(ib_client=self._client, symbols=self._symbols)
        )

    def compose(self) -> ComposeResult:
        yield Static("Connecting to Interactive Brokers…")


if __name__ == "__main__":
    import sys

    symbols = sys.argv[1:] or None
    WatchlistApp(symbols=symbols).run()
