# 01 — Stop price in the stock Open dialog

Status: ready-for-agent
Blocked by: None

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

- `ConfirmStockOrderScreen` gets an optional `STOP PRICE` input and dismisses with `(confirmed, symbol, quantity, stop_price)`.
- `open_equity_position(..., stop_price=None)`: the stop is `stop_price`, else `ORDER_SL_PERCENT` from the entry, else none. A stop on the wrong side of the entry is refused with a WARNING and nothing is sent.
- `_place_bracket(..., stop_price=None, target_price=None)`: explicit prices replace the `.env` percentages. Option Opens are unchanged.
- No sizing changes: quantity and Budget work as today.

Covers user stories 1, 2, 3, 9 and 16.

## Acceptance criteria

- [ ] The stop price becomes the SL leg with and without a quantity, overriding `ORDER_SL_PERCENT`.
- [ ] A blank stop behaves exactly as today.
- [ ] A wrong-side stop (Long and Short) places nothing and logs a WARNING.
- [ ] Dialog test: a typed stop is returned; blank → None; invalid → refused like a bad quantity.
- [ ] `CLAUDE.md` Stock order flow mentions the stop price.
- [ ] `uv run pytest` green.
