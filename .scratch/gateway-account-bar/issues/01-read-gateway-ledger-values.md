# 01 — Read Gateway's `$LEDGER-` account values

Status: resolved
Blocked by: None (can start immediately)

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

When trade-kit is connected to IB Gateway, the account bar fills in exactly as it does on TWS: ACCOUNT, CASH, NET LIQ, BUYING PWR, LOSS LIMIT, and DAILY P&L with its percentage. The `ERR Failed to update account` line no longer appears.

Because CASH and NET LIQ are now known on Gateway:

- The Budget works there: Auto Quantity sizes blank-quantity stock Opens, the stock Open dialog shows the Budget in dollars, and option Opens are sized from the Budget and filtered by it.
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

## Comments

**2026-10-19, implementer (Claude agent), branch `gateway-account-bar-01`.**

- `update_account()` looks up net liquidation and cash through `ledger_value()` and the label tuples `NET_LIQUIDATION_TAGS` / `CASH_BALANCE_TAGS` (module level in `src/ib_client.py`), always in `BASE`. The commented-out alternatives are gone. A value missing under both labels still fails the update with an ERROR, because ticket 02 owns that. `ledger_value()` already returns None for it.
- `FakeIB`: `account_values` is a plain list returned by `accountValues()`. `tws_account(...)` is the default and `gateway_account(..., usd_net_liquidation, usd_cash)` sets the Gateway shape. A test can remove a value by filtering `ib.account_values`. Beyond the ticket, the TWS default now also sends `AccountCode` and `BuyingPower` (40000) as real TWS does. Its net liquidation and cash stay at 10000. AccountCode is taken from `accounts[0]` when the shape is built, so set `ib.accounts` first.
- The new tests are in `tests/test_account.py`. The BASE-vs-USD test runs with both arrival orders, so a lookup that ignores currency fails it whichever order IB uses.
- `uv run pytest`: 24 failed (the pre-existing set from the spec, same files and counts), 131 passed (125 + 6 new).
- Manual check against the paper Gateway not done: agents don't connect to a real TWS/Gateway.

**2026-10-19, orchestrator, integration branch `gateway-account-bar` (1a26359).** Manual check against the paper Gateway (port 4002, account DUN815011): the real `IBClient` on a spare client ID (917, no orders) connected and reported account DUN815011, cash $2,500.00, net liquidation $2,500.00, buying power $16,666.67, Budget $1,250, with no ERROR. Seeing the filled account bar in the TUI (`uv run app.py`) is left to the user.
