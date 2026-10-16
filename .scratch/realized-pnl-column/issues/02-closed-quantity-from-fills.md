# 02 — Derive the closed quantity from today's fills

Status: ready-for-agent
Blocked by: 01

Spec: [../spec.md](../spec.md). Vocabulary: `CONTEXT.md` → P&L.

## What to build

- **`IBClient.update_positions()`:** set `Position.closed_quantity` as the spec's decisions "Where the closed quantity comes from" and "No new subscriptions" describe. Only today's closing-side fills count, matched by `con_id`.
- **`FakeIB` (`tests/conftest.py`):** add `fills()` and a helper that records a fill (con_id, side, shares, time). Let `hold()` take an average cost and a Realized P&L.
- **`CLAUDE.md`:** add one line saying where the closed quantity comes from (`src/ib_client.py` description or Data flow).

## Acceptance criteria

- [ ] Every seam 2 case in the spec's Testing Decisions has a test and passes.
- [ ] User stories 8–10, 16 and 18–20 hold wherever seam 2 can test them.
- [ ] `uv run pytest` passes.

## Comments
