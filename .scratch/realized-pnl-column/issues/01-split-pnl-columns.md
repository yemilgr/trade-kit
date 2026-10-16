# 01 — Split the P&L column into UNREAL(%) and REAL(%)

Status: ready-for-agent
Blocked by: none

Spec: [../spec.md](../spec.md). Vocabulary: `CONTEXT.md` → P&L.

## What to build

The Position model and the positions table, as described in the spec's Implementation Decisions:

- **Position model:** add the `closed_quantity` field (default 0), `unrealized_pnl_percentage()` and `realized_pnl_percentage()`; remove `total_pnl_percentage()`.
- **Table:** set the columns, cell formats, `--`, the amount-only fallback and the colors as the spec's "Table columns" and "Colors" decisions describe.
- **Docs:** update `CLAUDE.md` as the spec's "Docs" decision describes (TUI layout line, `src/models.py` description).

In this ticket `IBClient` still leaves `closed_quantity` at 0. Ticket 02 derives it.

## Acceptance criteria

- [ ] User stories 1–7, 11–15 and 17 are covered by tests at seam 1 (spec → Testing Decisions).
- [ ] The three tests in `tests/test_positions_table.py` that fail on `main` are rewritten for the seven columns and pass.
- [ ] The `total_pnl_percentage` tests in `tests/test_models.py` are replaced by UNREAL(%) tests at seam 1.
- [ ] `uv run pytest` passes.

## Comments
