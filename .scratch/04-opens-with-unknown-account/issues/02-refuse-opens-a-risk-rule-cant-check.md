# 02 — Refuse Opens a risk rule can't check

Status: resolved
Blocked by: None

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

The whole spec, in one slice:

- With `DAILY_LOSS_PERCENT` set and the dollar limit uncomputable (net liquidation unknown or ≤ 0, or no account), every Open is refused with a WARNING that says the Daily Loss Limit can't be checked. Today's "Daily loss limit reached" refusal stays as it is.
- With `ORDER_BUDGET_PERCENT` set and cash unknown, an option Open is refused with a WARNING that says account cash is unavailable. `open_option_position()` computes its own Budget and no longer takes a `budget` argument.
- With `DAILY_LOSS_PERCENT` set and the limit uncomputable, LOSS LIMIT shows `--` in bold red.
- Closes, Close Halves, stock Opens with an explicit quantity, and everything with the percents unset behave as today.
- Docs: `GLOSSARY.md` (Daily Loss Limit, Budget) and `CLAUDE.md` (the `DAILY_LOSS_PERCENT` and `ORDER_BUDGET_PERCENT` rows, Options order flow).

This covers every decision in the spec's Implementation Decisions.

## Acceptance criteria

- [x] Every case in the spec's Testing Decisions has a test at the seam named there (seam 1: `IBClient` against `FakeIB`; seam 2: `TradingApp.on_account_update()`).
- [x] `test_missing_net_liquidation_leaves_the_daily_loss_limit_unchecked` is replaced by a test that the Open is refused.
- [x] User stories 1–24 hold.
- [x] `uv run pytest` shows no failures beyond the ones already failing on the integration branch's base.

## Comments

**2026-10-21, implementer (Claude agent), branch `opens-with-unknown-account-02`.**

- `IBClient.daily_loss_block()` returns why the Daily Loss Limit refuses Opens, or None: `Daily loss limit reached (day P&L …)` (today's wording) or `Daily loss limit can't be checked: net liquidation is unavailable` (percent set, net liquidation unknown or ≤ 0, or no account). `open_equity_position()` and `open_option_position()` (BUY only) log it as a WARNING with what was blocked, in place of their `daily_loss_limit_reached()` checks. `daily_loss_limit_reached()` keeps its meaning; its docstring points at the new method.
- `open_option_position()` no longer takes `budget`. It reads `budget()` itself, and with `ORDER_BUDGET_PERCENT` set and no Budget it logs `Budget can't be computed: account cash is unavailable; option order not sent` (WARNING) before option selection, so no skip lines or "No suitable option". `action_order_call()` / `action_order_put()` stop passing it.
- LOSS LIMIT: `--` in bold red while the limit can't be computed; a known limit is red when `daily_loss_block()` says so (same answer as before for a computable limit).
- Docs: `GLOSSARY.md` (Daily Loss Limit, Budget); `CLAUDE.md` (`DAILY_LOSS_PERCENT` and `ORDER_BUDGET_PERCENT` rows, Stock and Options order flows).
- Tests: seam 1 in the new `tests/test_unknown_account.py` (one file for the whole rule, rather than spread over the prior-art files); `test_missing_net_liquidation_leaves_the_daily_loss_limit_unchecked` replaced by `test_missing_net_liquidation_refuses_opens_while_the_limit_is_set` (through `connect()`, TWS and Gateway) in `tests/test_account.py`. Seam 2 in `tests/test_account_bar.py`, checking the color LOSS LIMIT is drawn in (Textual draws a Static's `red` as `#ff0000`).
- Departures: none in behavior. `.env.example`'s `DAILY_LOSS_PERCENT` comment is left as is (still true).
- `uv run pytest`: baseline on `bc92914` was 178 passed, 0 failed; now 211 passed, 0 failed (−1 replaced, +34 new incl. parametrizations).

**2026-10-21, implementer (Claude agent), branch `opens-with-unknown-account-review`.** Code-review fixes on top of `5c1c45a`.

- `IBClient.daily_loss_block()` renamed `daily_loss_refusal()` (GLOSSARY: Opens are "refused"); locals holding its reason are `refusal`, and LOSS LIMIT's bool is `refusing_opens`.
- The "can't be checked" reason says what is wrong: `net liquidation is unavailable` only while it's unknown or there is no account; at ≤ 0 it names the value (`Daily loss limit can't be checked: net liquidation is -500.00`). `tests/test_unknown_account.py` pins the reason per case.
- `open_option_position()`: the Budget refusal applies only to an Open sized from the Budget (`quantity is None`); an explicit quantity goes out with cash unknown, as stock Opens do (`test_option_open_with_a_quantity_needs_no_budget`).
- Option log speaks of an Open, not a BUY: `…; blocking new option open`. The reached-limit check moved to `tests/test_option_orders.py` (`test_daily_loss_limit_reached_refuses_option_opens`); the stock wording is now pinned in `tests/test_open_stock.py::test_daily_loss_limit_blocks_short_opens_too`; `test_a_reached_limit_is_still_reported_as_reached` removed as covered by those two.
- `tests/test_account_bar.py` asserts bold with the color for LOSS LIMIT (red `--`, reached red, not-reached white). Note: `.metric_value` in `app.tcss` is bold too, so bold alone can't fail from `app.py`; the color can.
- `CLAUDE.md`: `ORDER_BUDGET_PERCENT` row says option Opens and blank-quantity stock Opens are refused while cash is unknown; Options order flow speaks of refusing the Open, with the Budget check for an Open sized from the Budget (blank quantity).
- `uv run pytest`: 212 passed, 0 failed (was 211: +1 option explicit-quantity test, +1 moved, −1 removed).
