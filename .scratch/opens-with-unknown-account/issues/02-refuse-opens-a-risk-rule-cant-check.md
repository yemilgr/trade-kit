# 02 — Refuse Opens a risk rule can't check

Status: ready-for-agent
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

- [ ] Every case in the spec's Testing Decisions has a test at the seam named there (seam 1: `IBClient` against `FakeIB`; seam 2: `TradingApp.on_account_update()`).
- [ ] `test_missing_net_liquidation_leaves_the_daily_loss_limit_unchecked` is replaced by a test that the Open is refused.
- [ ] User stories 1–24 hold.
- [ ] `uv run pytest` shows no failures beyond the ones already failing on the integration branch's base.
