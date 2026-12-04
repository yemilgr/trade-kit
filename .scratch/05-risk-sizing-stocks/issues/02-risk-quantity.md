# 02 — Risk Quantity for blank-quantity stock Opens

Status: ready-for-agent
Blocked by: 01

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

- `IBConfig.risk_percent()` reads `ORDER_RISK_PERCENT` (float; ≤ 0 means off).
- `IBClient.risk()` → net liquidation × percent, or None (percent off, net liquidation unknown or ≤ 0).
- In `open_equity_position()`, with Risk on and a blank quantity: `floor(risk / |entry − stop|)`, capped by `floor(Budget / entry)` when `ORDER_BUDGET_PERCENT` is set. Refuse when there is no stop, when net liquidation is unknown or ≤ 0, when cash is unknown with the Budget percent set, and when the result is 0. Log the INFO sizing line, plus the cap when it applies.
- Dialog: a `RISK:` line (dollars / N/A / OFF); the quantity placeholder reads `auto (risk)` when Risk is on.
- Docs: `GLOSSARY.md` (Risk, Risk Quantity, Auto Quantity), `CLAUDE.md` (`ORDER_RISK_PERCENT` row, Stock order flow, `l` / `s` rows), `.env.example`.

Covers user stories 4–8 and 10–13.

## Acceptance criteria

- [ ] Every Risk case in the spec's Testing Decisions (seams 1–3) has a test in `tests/test_risk_sizing.py` / `tests/test_ib_config.py`.
- [ ] With `ORDER_RISK_PERCENT` unset, every existing stock Open test passes unchanged.
- [ ] `uv run pytest` green.
