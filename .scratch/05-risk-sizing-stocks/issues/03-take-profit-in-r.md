# 03 — Take Profit as a multiple of the stop distance

Status: ready-for-agent
Blocked by: 01

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

- `IBConfig.tp_r()` reads `ORDER_TP_R` (float; ≤ 0 means off).
- In `open_equity_position()`, when there is a stop (typed, or from `ORDER_SL_PERCENT`) and `ORDER_TP_R` is set: target = entry ± `ORDER_TP_R` × |entry − stop|, rounded to cents, passed to `_place_bracket()` as `target_price`. Otherwise `ORDER_TP_PERCENT` as today.
- Docs: `CLAUDE.md` (`ORDER_TP_R` row), `.env.example`.

Covers user stories 14 and 15. Independent of 02.

## Acceptance criteria

- [ ] Target for a Long and a Short at 2R from a typed stop and from an `ORDER_SL_PERCENT` stop.
- [ ] No stop → `ORDER_TP_PERCENT` target (or none).
- [ ] Option Opens unchanged.
- [ ] `uv run pytest` green.
