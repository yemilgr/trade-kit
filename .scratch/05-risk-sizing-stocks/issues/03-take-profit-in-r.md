# 03 — Take Profit as a multiple of the stop distance

Status: resolved
Blocked by: 01

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

- `IBConfig.tp_r()` reads `ORDER_TP_R` (float; ≤ 0 means off).
- In `open_equity_position()`, when there is a stop (typed, or from `ORDER_SL_PERCENT`) and `ORDER_TP_R` is set: target = entry ± `ORDER_TP_R` × |entry − stop|, rounded to cents, passed to `_place_bracket()` as `target_price`. Otherwise `ORDER_TP_PERCENT` as today.
- Docs: `CLAUDE.md` (`ORDER_TP_R` row), `.env.example`.

Covers user stories 14 and 15. Independent of 02.

## Acceptance criteria

- [x] Target for a Long and a Short at 2R from a typed stop and from an `ORDER_SL_PERCENT` stop.
- [x] No stop → `ORDER_TP_PERCENT` target (or none).
- [x] Option Opens unchanged.
- [x] `uv run pytest` green.

## Comments

**2026-12-04, implementer (Claude agent), branch `risk-sizing-stocks-03`.**

- `IBConfig.tp_r()` reads `ORDER_TP_R` with `_env_number(..., float)`; unset, unparsable, non-finite (`nan`, `inf`) or ≤ 0 → None (off).
- `open_equity_position()`: right before `_place_bracket()`, with `ORDER_TP_R` set and a stop (STOP PRICE or the `ORDER_SL_PERCENT` one), `target_price = round(entry ± ORDER_TP_R × |entry − stop|, 2)`; otherwise None, so `_place_bracket()` falls back to `ORDER_TP_PERCENT` (or no target). Entry is the price the Open is placed at (ask / bid, else last).
- Docs: `CLAUDE.md` `ORDER_TP_R` row; `.env.example` entry, commented out. The Stock order flow paragraph is left for ticket 02, which rewrites it.
- Tests: new `tests/test_take_profit_r.py` (seam 1 against `FakeIB`: 2R Long and Short from a typed stop and from an `ORDER_SL_PERCENT` stop, overriding `ORDER_TP_PERCENT`; rounding to cents; no stop → `ORDER_TP_PERCENT` target, or none; option Opens keep the percent target); `tests/test_ib_config.py` (float parsing, off when unset / unparsable / ≤ 0 / non-finite). `ORDER_TP_R` added to `TRADE_ENV_VARS` in `tests/conftest.py`.
- Departures: non-finite `ORDER_TP_R` reads as off (an addition; `inf` would place an infinite target).
- `uv run pytest`: baseline on `7e39cd9` was 289 passed; now 304 passed, 0 failed (+15).
