# 01 — Stop price in the stock Open dialog

Status: resolved
Blocked by: None

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

- `ConfirmStockOrderScreen` gets an optional `STOP PRICE` input and dismisses with `(confirmed, symbol, quantity, stop_price)`.
- `open_equity_position(..., stop_price=None)`: the stop is `stop_price`, else `ORDER_SL_PERCENT` from the entry, else none. A stop on the wrong side of the entry is refused with a WARNING and nothing is sent.
- `_place_bracket(..., stop_price=None, target_price=None)`: explicit prices replace the `.env` percentages. Option Opens are unchanged.
- No sizing changes: quantity and Budget work as today.

Covers user stories 1, 2, 3, 9 and 16.

## Acceptance criteria

- [x] The stop price becomes the SL leg with and without a quantity, overriding `ORDER_SL_PERCENT`.
- [x] A blank stop behaves exactly as today.
- [x] A wrong-side stop (Long and Short) places nothing and logs a WARNING.
- [x] Dialog test: a typed stop is returned; blank → None; invalid → refused like a bad quantity.
- [x] `CLAUDE.md` Stock order flow mentions the stop price.
- [x] `uv run pytest` green.

## Comments

**2026-12-04, implementer (Claude agent), branch `risk-sizing-stocks-01`.**

- `ConfirmStockOrderScreen`: a `STOP PRICE` input (`#stock_stop`, `type="number"`, placeholder `optional`) under QUANTITY; dismisses with `(confirmed, symbol, quantity, stop_price)`. Blank → None; unparsable or non-finite (`nan`, `inf`) → 0, which the Open refuses, as a bad quantity is. `open_stock()` passes it on as `stop_price=`.
- `open_equity_position(..., stop_price=None)`: a stop ≤ 0 is refused with an ERROR `Stop price must be positive (got 0)`, next to the quantity check. After the quote, the stop is `stop_price`, else `ORDER_SL_PERCENT` from the entry (same rounding as `_place_bracket()`), else none; a stop on the wrong side of the entry (Long ≥ entry, Short ≤ entry) logs `AAPL: stop $200.00 must be below the entry $200.00 for a LONG; order not sent` (WARNING) and sends nothing. The resolved stop goes to `_place_bracket()` explicitly. Sizing untouched.
- `_place_bracket(..., stop_price=None, target_price=None)`: an explicit price replaces the `.env` percentage for that leg. Option Opens pass neither (`tests/test_option_orders.py` unchanged and green).
- Docs: `CLAUDE.md` Stock order flow, plus one clause in the `ORDER_SL_PERCENT` row (a STOP PRICE overrides it). The `l` / `s` keyboard rows are left for ticket 02, which changes their sizing wording.
- Tests: new `tests/test_risk_sizing.py` (seam 1 against `FakeIB`: stop leg with a quantity, override of `ORDER_SL_PERCENT` on a Budget-sized Open, Short stop, wrong side Long and Short, stop ≤ 0; seam 2 in `app.run_test()`: typed stop, blank → None, `abc` / `nan` → 0). Blank-stop behavior is covered by the existing `tests/test_open_stock.py`, unchanged.
- Departures: the invalid-stop dialog check asserts what the dialog sends (0) rather than a refusal inside the modal, matching how a bad quantity is handled today; the refusal itself is tested at seam 1. Non-finite input → 0 is an addition (a NaN stop would pass the wrong-side check).
- `uv run pytest`: baseline on `23bb527` was 282 passed, 0 failed; now 289 passed, 0 failed (+7).
