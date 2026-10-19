# 01 — Read Gateway's `$LEDGER-` account values

Status: ready-for-agent
Blocked by: None (can start immediately)

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

When trade-kit is connected to IB Gateway, the account bar fills in exactly as it does on TWS: ACCOUNT, CASH, NET LIQ, BUYING PWR, LOSS LIMIT, and DAILY P&L with its percentage. The `ERR Failed to update account` line no longer appears.

Because CASH and NET LIQ are now known on Gateway:

- The Budget works there: Auto Quantity sizes blank-quantity stock Opens, and the option Open dialog shows the Budget in dollars.
- The Daily Loss Limit is enforced there.

On TWS nothing changes.

This is the spec's "Two labels per ledger value" and "No switch to other values" decisions. Net liquidation and cash are read under the TWS label first and the Gateway `$LEDGER-` label second, always in `BASE`. The commented-out alternatives are removed.

Supporting work:

- **`FakeIB`:** its account values become configurable. The default stays TWS-shaped so existing tests don't change. A test can switch to the Gateway shape recorded in the spec's Further Notes: `$LEDGER-` values in both `BASE` and `USD`, plus `AccountCode` and `BuyingPower` unprefixed.
- **`CLAUDE.md`:**
  - Fix the TUI layout's `account_bar` line to list the cells that exist today.
  - Add one sentence to the Connection section saying that TWS and Gateway label net liquidation and cash differently and that trade-kit reads both labels.

## Acceptance criteria

- [ ] Connected to `FakeIB` with TWS-shaped values, `on_account_update` receives an `Account` with account ID, cash, net liquidation and buying power. This is the TWS regression guard.
- [ ] With Gateway-shaped values carrying the same numbers, `on_account_update` receives the same `Account`.
- [ ] With Gateway values that differ between `BASE` and `USD`, the `BASE` values are used.
- [ ] With Gateway-shaped values, `DAILY_LOSS_PERCENT` set, and a day loss beyond the limit on `pnlEvent`, `daily_loss_limit_reached()` is True.
- [ ] No ERROR is logged for Gateway-shaped values.
- [ ] User stories 1–9 and 21 hold.
- [ ] `CLAUDE.md` is updated as described above.
- [ ] `uv run pytest` shows no failures beyond the 24 pre-existing ones listed in the spec's Further Notes.
- [ ] Manual check: `uv run app.py` against the paper Gateway fills the account bar.
