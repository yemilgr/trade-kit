"""Watchlist flow and absorption analyzer.

Ported from eagle-eye/app.py. Detects:
- Absorption (iceberg orders): high recent volume with price stagnation
- DOM walls: large bid/ask orders above threshold
- Trend clock: sustained buy/sell pressure over time
- Signals: Absorption, Support/Resistance walls, Institutional trend, Sell pressure
"""

import time
from typing import Dict, List, Optional, Callable

from ib_async import Ticker

from models import WatchlistItem


# Default volume thresholds for wall detection per symbol
DEFAULT_THRESHOLDS: Dict[str, int] = {
    "SPY": 10000, "QQQ": 8000,  "IWM": 5000,  "NVDA": 3000,
    "META": 2500, "TSLA": 4000, "NFLX": 1500, "PLTR": 15000,
    "AAPL": 7000, "AMD":  5000, "AMZN": 5000, "MSFT": 3000,
    "GOOG": 3000,
}
_DEFAULT_THRESHOLD = 3000


class WatchlistAnalyzer:
    """Per-symbol flow and absorption analysis driven by IB market data callbacks."""

    def __init__(
        self,
        symbols: List[str],
        thresholds: Optional[Dict[str, int]] = None,
        on_alert: Optional[Callable[[str, str], None]] = None,
    ):
        self._thresholds: Dict[str, int] = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self._trend_timers: Dict[str, float] = {s: time.time() for s in symbols}
        self.on_alert = on_alert
        self.state: Dict[str, WatchlistItem] = {
            s: WatchlistItem(symbol=s) for s in symbols
        }

    def _threshold(self, symbol: str) -> int:
        return self._thresholds.get(symbol, _DEFAULT_THRESHOLD)

    def add_symbol(self, symbol: str) -> None:
        """Dynamically add a symbol to the watchlist state."""
        if symbol not in self.state:
            self.state[symbol] = WatchlistItem(symbol=symbol)
            self._trend_timers[symbol] = time.time()

    def remove_symbol(self, symbol: str) -> None:
        """Remove a symbol from the watchlist state."""
        self.state.pop(symbol, None)
        self._trend_timers.pop(symbol, None)

    # ------------------------------------------------------------------
    # Ticker update (price + absorption via recent ticks)
    # ------------------------------------------------------------------

    def on_ticker(self, ticker: Ticker, symbol: str) -> None:
        """Called on every market data update for a symbol."""
        item = self.state.get(symbol)
        if item is None:
            return

        val = ticker.marketPrice()
        if not val or val != val:  # NaN / None guard
            return

        # Absorption: high recent volume while price barely moves
        if ticker.ticks:
            # tickType 5 = lastSize, 8 = volume
            vol_recent = sum(
                t.size for t in ticker.ticks if t.tickType in (5, 8)
            )
            threshold = self._threshold(symbol)
            if vol_recent > threshold * 0.15 and abs(val - item.price) < 0.01:
                item.absorption = True
            else:
                item.absorption = False

        item.price = val

    # ------------------------------------------------------------------
    # DOM depth update (ratio, walls, trend clock, signals)
    # ------------------------------------------------------------------

    def on_depth(self, ticker: Ticker, symbol: str) -> None:
        """Called on every DOM (Level 2) update for a symbol."""
        item = self.state.get(symbol)
        if item is None:
            return

        if not ticker.domBids or not ticker.domAsks:
            return

        threshold = self._threshold(symbol)

        # 1. Wall detection
        best_bid = max(ticker.domBids, key=lambda x: x.size)
        best_ask = max(ticker.domAsks, key=lambda x: x.size)

        if best_bid.size >= threshold:
            item.wall_price = best_bid.price
            item.wall_type = "SUPPORT"
            item.wall_size = best_bid.size
        elif best_ask.size >= threshold:
            item.wall_price = best_ask.price
            item.wall_type = "RESISTANCE"
            item.wall_size = best_ask.size
        else:
            item.wall_type = ""

        # 2. Bid/ask volume ratio and trend clock
        v_b = sum(b.size for b in ticker.domBids)
        v_a = sum(a.size for a in ticker.domAsks)
        new_ratio = int((v_b / (v_b + v_a)) * 100) if (v_b + v_a) > 0 else 50

        now = time.time()
        elapsed = int(now - self._trend_timers.get(symbol, now))

        if new_ratio > 65 or new_ratio < 35:
            item.trend_seconds += elapsed
            item.trend_strength = min(item.trend_strength + 2, 100)
        else:
            item.trend_seconds = max(0, item.trend_seconds - 1)
            item.trend_strength = int(item.trend_strength * 0.9)

        self._trend_timers[symbol] = now
        item.ratio = new_ratio

        # 3. Signal generation
        prev_signal = item.signal

        if item.absorption:
            item.signal = "ABSORPTION (POSSIBLE REVERSAL)"
        elif item.wall_type:
            item.signal = f"{item.wall_type} @ {item.wall_price:.2f}"
        elif new_ratio > 70 and item.trend_seconds > 60:
            item.signal = "INSTITUTIONAL TREND (BUY)"
        elif new_ratio < 30 and item.trend_seconds > 60:
            item.signal = "SELL PRESSURE"
        else:
            item.signal = "NORMAL FLOW"

        # 4. Alert on significant signal change
        _alert_signals = {"ABSORPTION (POSSIBLE REVERSAL)", "INSTITUTIONAL TREND (BUY)", "SELL PRESSURE"}
        if (
            self.on_alert
            and item.signal != prev_signal
            and item.signal in _alert_signals
        ):
            self.on_alert(symbol, item.signal)
