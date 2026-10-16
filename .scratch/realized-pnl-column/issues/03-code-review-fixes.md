# 03 — Code review fixes: the closed part's cost from fills, plus cleanups

Status: ready-for-agent
Blocked by: 01, 02

Spec: [../spec.md](../spec.md). It was updated after the review: read the Implementation Decisions from "Position model" through "No new subscriptions, and no stale ticks", and the seam 2 cases under Testing Decisions. Vocabulary: `CONTEXT.md` → P&L.

## What to build

1. **Re-entry (spec finding):** replace `Position.closed_quantity` with `closed_value` + `closed_commission`. `realized_pnl_percentage()` uses the formula in the spec, worked back from IB's Realized P&L, and returns None when the cost is unknown or ≤ 0. `IBClient` aggregates both from today's closing fills, taking the multiplier into account and counting a missing commission as 0.
2. **Stale tick (spec finding):** `_on_pnl_single` also recalculates the closing-fill totals from `ib.fills()`.
3. **REAL(%) in the rewritten tests:** the three tests in `tests/test_positions_table.py` that were rewritten in ticket 01 also check the REAL(%) cell, instead of stopping at `[:6]`.
4. **Glossary in test names:** rename the new tests that say buys/sells or "sold" (`CONTEXT.md` marks Buy/Sell to avoid). Name them by closing fills / Close / Close Half instead.
5. **Nits:**
   - In `test_break_even_row_is_uncolored_and_unsigned`, rename the `unreal, real` variables, which shadow the module helpers.
   - The new monetary fields default to `0.0`.
   - Annotate the fill aggregation with its key and value types.
6. **Docs:** update the `CLAUDE.md` lines that mention `closed_quantity`.

Out of scope (decided in the review):
- The shared closing-side helper, because it would touch Close/Close Half code outside this spec.
- Merging the two percentage methods, because their fallbacks are intentionally different.
- A test for story 20, because `FakeIB` can't reproduce the fetch on connect.

## Acceptance criteria

- [ ] Every seam 2 case in the updated spec has a test that passes, including the re-entry and the early tick.
- [ ] Seam 1 tests for REAL(%) use the new fields and still cover `--` and the amount-only fallback.
- [ ] `uv run pytest` shows only the 9 failures already on `main` (listed in ticket 01's Comments).

## Comments
