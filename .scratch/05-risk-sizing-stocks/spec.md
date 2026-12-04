# Risk-based sizing for stock Opens

Status: ready-for-agent

Grew out of `.scratch/TODO.md` → "Risk-based sizing (R)". Stocks only: options come later, with their stop on the underlying (see Out of Scope). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## Problem Statement

A blank-quantity stock Open is sized from the Budget (`ORDER_BUDGET_PERCENT` of cash), so every Open puts the same dollars to work, however far away its stop is. What the trader loses when the stop is hit varies a lot from trade to trade. With a Budget of $5,000:

- A stock bought at $200 with its stop at $198 loses $50.
- A stock bought at $300 with its stop at $285 loses $250.

The Stop Loss is always `ORDER_SL_PERCENT` away from the entry, so the trader can't place it at a chart level (below support, under the low of the candle).

## Solution

The trader enters a **stop price** in the `l` / `s` dialog. With `ORDER_RISK_PERCENT` set and the quantity left blank, trade-kit sizes the Open so that hitting that stop loses a fixed **Risk**, a percentage of net liquidation:

```
risk $   = net liquidation × ORDER_RISK_PERCENT / 100
quantity = floor(risk $ / |entry − stop|)
```

When `ORDER_BUDGET_PERCENT` is set, the Budget caps the position's value: `quantity = min(quantity, floor(Budget / entry))`. This stops a tight stop from turning into a huge position.

The stop price also becomes the Bracket's Stop Loss. With `ORDER_TP_R` set, the Take Profit sits that many Risks away: `entry ± ORDER_TP_R × |entry − stop|`.

With 100,000 net liquidation, 1% Risk and a 10% Budget (cash 100,000):

| Open | Entry | Stop | Distance | By Risk | Budget cap | Quantity | Loss at stop |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Long AAPL | 200.00 | 198.00 | 2.00 | 500 | 50 | **50** (capped) | 100 |
| Long TSLA | 300.00 | 285.00 | 15.00 | 66 | 33 | **33** (capped) | 495 |
| Long XYZ | 20.00 | 18.00 | 2.00 | 500 | 500 | **500** | 1,000 |

The Budget is the ceiling on position value and the Risk is the ceiling on the loss. The trader tunes the two percentages so that the Risk usually decides.

## User Stories

1. As a trader, I want a STOP PRICE field in the long/short stock dialog, so that I can put the Stop Loss at a chart level instead of a fixed percentage.
2. As a trader, I want the stop price I enter to be the Bracket's Stop Loss, overriding `ORDER_SL_PERCENT`, whether I typed a quantity or not.
3. As a trader, I want a blank STOP PRICE to behave as today (`ORDER_SL_PERCENT`, or no stop when that's unset).
4. As a trader with `ORDER_RISK_PERCENT` set, I want a blank quantity sized so that hitting the stop loses that percentage of net liquidation, so that every trade risks the same.
5. As a trader with `ORDER_RISK_PERCENT` set and a blank STOP PRICE, I want the `ORDER_SL_PERCENT` stop used to size the Open, so that Risk sizing still applies without typing a stop.
6. As a trader with `ORDER_RISK_PERCENT` set, no STOP PRICE and no `ORDER_SL_PERCENT`, I want a blank-quantity Open refused with a WARNING that says it needs a stop, so that nothing goes out unprotected and unsized.
7. As a trader with `ORDER_BUDGET_PERCENT` set too, I want the Budget to cap the quantity, and a log line that says it did, so that a tight stop never builds an oversized position.
8. As a trader, I want a quantity I type to be used as it is (no Risk sizing, no cap), as today.
9. As a trader, I want an Open refused when the stop is on the wrong side of the entry (at or above it for a Long, at or below it for a Short), so that a typo can't place a stop that fires immediately or protects nothing.
10. As a trader, I want a Risk-sized Open refused while net liquidation is unknown or ≤ 0, so that a missing account value never sizes a trade.
11. As a trader, I want a Risk-sized Open refused when the Risk can't pay for one share, with a WARNING that names the Risk and the distance.
12. As a trader, I want the INFO log of a Risk-sized Open to show the Risk in dollars, the distance per share and the resulting quantity, so that I can check the math.
13. As a trader, I want the dialog to show the Risk in dollars and percent (or OFF), next to the Budget line, so that I know which sizing applies before I confirm.
14. As a trader with `ORDER_TP_R` set, I want the Take Profit at entry ± that many times the stop distance, overriding `ORDER_TP_PERCENT`, so that my target is a multiple of my risk.
15. As a trader with `ORDER_TP_R` set and no stop at all, I want the Take Profit to fall back to `ORDER_TP_PERCENT`.
16. As a trader, I want option Opens (`c` / `p`) unchanged.
17. As a trader, I want `CLAUDE.md` and `GLOSSARY.md` to describe Risk and the new settings.

## Implementation Decisions

- **Settings** (`IBConfig`, both read with `_env_number(..., float)`, so `0.5` works; unset, unparsable or ≤ 0 means off):
  - `ORDER_RISK_PERCENT`: the Risk per Open, as a % of net liquidation.
  - `ORDER_TP_R`: the Take Profit distance as a multiple of the stop distance.
- **Dialog.** `ConfirmStockOrderScreen` gets a `STOP PRICE` input (`type="number"`, optional) under QUANTITY, and a `RISK: $1,000 (1%)` / `RISK: N/A (1%, no net liq data)` / `RISK: OFF` line next to BUDGET. It dismisses with `(confirmed, symbol, quantity, stop_price)`. A blank stop is None; unparsable or ≤ 0 is refused like a bad quantity. With Risk on, the quantity placeholder reads `auto (risk)`.
- **`open_equity_position(symbol, direction, quantity=None, stop_price=None)`.** Order of checks: connected → Daily Loss Limit → opposite position → quantity > 0 → quote and entry (as today) → stop → sizing.
  - **Stop.** `stop_price` (rounded to cents as soon as it is accepted, so the side check, the sizing and the `ORDER_TP_R` target use the price placed; one that rounds onto or past the entry is refused by the side check), else `ORDER_SL_PERCENT` from the entry (same rounding as `_place_bracket()` today), else None. A stop on the wrong side of the entry (Long: ≥ entry, Short: ≤ entry) → WARNING, nothing sent. The check comes after the quote because it needs the entry.
  - **Sizing**, only for a blank quantity:
    - Risk on: needs a stop (else a WARNING that names both ways to give one) and a net liquidation > 0 (else a WARNING like `daily_loss_refusal()`'s). `floor(risk $ / distance)`, then capped by the tighter of `floor(Budget / entry)` when `ORDER_BUDGET_PERCENT` is set and `floor(buying power / entry)` when IB sent buying power (so a mistyped stop, e.g. 99.99 for 100, can't send 100,000 shares with no Budget set; buying power unknown → no such cap). The cap that applied is logged (`; capped by buying power $50,000.00 to 250 sh`). A set Budget percent with cash unknown refuses, as today. 0 → WARNING, nothing sent.
    - Risk off: Budget sizing exactly as today.
  - **New `IBClient.risk()`** → dollars or None, mirroring `budget()`: None when the percent is off or net liquidation is unknown or ≤ 0.
- **`_place_bracket(..., stop_price=None, target_price=None)`.** An explicit price replaces the one from `ORDER_SL_PERCENT` / `ORDER_TP_PERCENT`. Option Opens pass neither and behave as today. `open_equity_position()` works out both: the stop as above, and the target from `ORDER_TP_R` when there is a stop, else None so `_place_bracket()` falls back to `ORDER_TP_PERCENT`. A target ≤ 0 (a Short whose stop is far enough away, e.g. bid 5, stop 8, 2R → −1) refuses the Open with a WARNING, nothing sent.
- **Entry used for the distance** is the same price the Open is placed at: ask (Long) / bid (Short), else last. With `ORDER_TYPE=MKT` the fill can differ, so the real loss at the stop is approximate. That is accepted and noted in `CLAUDE.md`. Commissions are ignored.
- **Logging.** A Risk-sized Open adds one INFO line before the bracket lines: `Risk $1,000.00 (1%) / $2.00 per share = 500 sh` plus `; capped by Budget $5,000.00 to 25 sh` when capped.
- **Docs.**
  - `GLOSSARY.md` → Sizing and risk: **Risk** (what one Open may lose at its stop, a % of net liquidation; `_Avoid_: R-unit, position risk`) and **Risk Quantity** (the quantity derived from the Risk). Auto Quantity now says it comes from the Budget, or from the Risk when that's set.
  - `CLAUDE.md`: rows for `ORDER_RISK_PERCENT` and `ORDER_TP_R`, the Stock order flow, and the `l` / `s` keyboard rows.
  - `.env.example`: both variables, commented out.

## Testing Decisions

- A good test checks what the trader gets: the orders placed on `FakeIB` (`ib.placed`: quantity, stop price, target price) and what the log says. It doesn't check helpers.
- **Seam 1: `IBClient.open_equity_position()` against `FakeIB`** (prior art: `tests/test_open_stock.py`, `tests/test_unknown_account.py`). New file `tests/test_risk_sizing.py`:
  - The stop price becomes the SL leg with an explicit quantity and with a blank one; it overrides `ORDER_SL_PERCENT`.
  - Stop on the wrong side for a Long and for a Short → nothing placed, WARNING.
  - Risk on: the quantity is `floor(risk / distance)` for a Long and for a Short; with no STOP PRICE the `ORDER_SL_PERCENT` stop sizes it; no stop at all → refused.
  - Budget cap applies and is logged; Budget percent unset → no cap; Budget percent set with cash unknown → refused.
  - Net liquidation unknown or ≤ 0 with Risk on → refused. With Risk off → Budget sizing as today.
  - Risk smaller than one share's distance → refused with a WARNING.
  - Explicit quantity with Risk on → used as typed.
  - `ORDER_TP_R`: target at entry ± R × distance (Long and Short); no stop → `ORDER_TP_PERCENT`.
  - Option Opens: `_place_bracket()` legs unchanged (the existing `tests/test_option_orders.py` stays green).
- **Seam 2: `ConfirmStockOrderScreen` in `app.run_test()`** (prior art: `tests/test_set_bracket.py`, `tests/test_trailing_stop.py` for modal input): typing a stop dismisses with it; blank → None; the RISK line shows the dollars, N/A or OFF.
- **Seam 3: `IBConfig`** (prior art: `tests/test_ib_config.py`): the float parsing of both settings, and ≤ 0 reading as off.

## Out of Scope

- **Options.** `c` / `p` keep Budget sizing. Later, an option's Risk will come from a stop on the **underlying**, not on the premium, to keep option volatility from stopping the trade out. IB orders can carry a `PriceCondition` on another `conId`, so the option's SL can be a market sell that fires when the underlying crosses the level. That will need its own spec.
- ATR-based or other automatic stops.
- A live quantity preview in the dialog as the stop is typed (it needs a quote inside the modal).
- Risk sizing for `t` / `T` / `b` or for adding to a position.
- Counting slippage or commissions in the Risk.

## Further Notes

- With a percentage stop (`ORDER_SL_PERCENT`, no STOP PRICE), Risk sizing gives a fixed position value (`risk / SL%`), just like the Budget. Risk sizing pays off when the stop is a chart level that varies between trades.
- Recording each trade's Risk feeds the trade journal (`.scratch/TODO.md` → "Trade journal"), which can then report results in R-multiples.
