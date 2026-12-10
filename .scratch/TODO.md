# TODO: feature backlog

Candidate features, highest value first. Each one becomes a `.scratch/<NN>-<feature-slug>/spec.md` when picked up (see `docs/agents/issue-tracker.md`). Vocabulary: `GLOSSARY.md`.

## High priority

- [ ] **Risk-based sizing (R).** Size an Open from the loss at the stop instead of the Budget: qty = (risk % × net liquidation) / |entry − stop|, so every trade risks the same amount whether it is stock or options. Builds on `_place_bracket()` and `Position.bracket_prices()`.
  - [x] Stocks: done, see [05-risk-sizing-stocks/spec.md](05-risk-sizing-stocks/spec.md).
  - [ ] Options: Risk from a stop on the **underlying**, not the premium (e.g. an SL with a `PriceCondition` on the underlying's `conId`). Needs its own spec.
- [ ] **Trade journal and daily stats.** Store each round trip in SQLite or CSV: entry, exit, P&L, R-multiple, duration, and exit reason (SL, TP, manual). Add a panel or modal with win rate, profit factor and P&L per symbol. The data is already in `ib.fills()`.
- [ ] **Flatten all (panic button).** One key, double confirmation: cancel every order trade-kit can manage and Close every position at market. When the Daily Loss Limit is reached, offer to flatten as well as blocking new Opens.
- [ ] **Scale-out exits.** Take profit in steps: TP1 at 50%, which moves the stop to break-even once it fills, then TP2 or a trailing stop for the rest. Combines `set_break_even_stop()` and `set_trailing_stop()` into one automatic rule.

## Medium priority

- [ ] **Watchlist with live quotes.** A panel of pinned symbols showing last price, % change and volume. `c`/`p`/`l`/`s` open with the selected symbol prefilled.
- [x] **Option chain preview before buying.** Today `rank_opts()` picks the contract on its own. Show the top 3–5 candidates (delta, spread, IV, score) in a modal; accept the first or pick another. This shows why each strike was chosen.
- [ ] **More risk limits.** Max open positions, max trades per day, cooldown after N losses in a row, max exposure per symbol. They go in the same place as `daily_loss_refusal()`.
- [ ] **Local price alerts.** A macOS toast when a symbol crosses a level or a position reaches ±X%. Reuses `DesktopNotifier`.

## Low priority / exploratory

- [ ] **Signals with optional prefill.** Turn the Signal feed back on; Enter on a Signal opens the order modal prefilled (symbol, call/put) but never sends anything by itself, so Signals stay information onl:wqy.
- [ ] **Sparkline per position.** Intraday price or P&L trend inside the positions table.

## Small fixes

- [ ] `CLAUDE.md` → "Orders placed outside trade-kit" lists `x`/`h`/`b`/`t` as refusing; add `T` (trailing stop) too.
