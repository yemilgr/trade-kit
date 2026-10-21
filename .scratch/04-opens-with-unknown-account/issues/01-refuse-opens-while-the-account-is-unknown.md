# 01 — Refuse Opens while the account is unknown

Status: resolved
Blocked by: None

Found while fixing the account bar on IB Gateway. See the Out of Scope section of [../../02-gateway-account-bar/spec.md](../../02-gateway-account-bar/spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## Problem

When trade-kit doesn't know the account's net liquidation or cash, it lets Opens through as if no risk rule were set. This happens with TWS and Gateway alike. Net liquidation and cash can be unknown in three situations:

- The account values didn't load. Before `gateway-account-bar`, every Gateway connection was in this state.
- IB sends a value under a label trade-kit doesn't recognise, or sends it empty.
- An Open happens before the first account update arrives.

In that state:

- **Daily Loss Limit off.** With net liquidation unknown, `daily_loss_limit()` returns None and `daily_loss_limit_reached()` returns False. Every Open (call/put, long/short) passes the check even when `DAILY_LOSS_PERCENT` is set and today's loss is already past it. The test `test_missing_net_liquidation_leaves_the_daily_loss_limit_unchecked` pins this behaviour today.
- **Option Opens sized at 1 contract.** With cash unknown, `budget()` returns None. Option selection then skips the budget filter, and the Open is sized at 1 contract instead of from the Budget, even when `ORDER_BUDGET_PERCENT` is set.
- **Stock Opens already safe.** A stock Open with a blank quantity is already refused ("account cash is unavailable"). One with an explicit quantity doesn't need the Budget.

## Proposal (from the grilling session, 2026-10-19)

When a check can't be done, treat it as failed, the same as when the limit has been reached:

- With `DAILY_LOSS_PERCENT` set and net liquidation unknown, refuse every Open with a WARNING that says why.
- With `ORDER_BUDGET_PERCENT` set and cash unknown, refuse option Opens with a WARNING instead of buying 1 contract.
- Closes and Close Halves are never refused.
- With the percents unset, nothing changes.

## To decide in triage

- Confirm that refusing Opens is the right behaviour, rather than letting them through with a warning.
- Should the `GLOSSARY.md` entry for Daily Loss Limit say that Opens are also refused while net liquidation is unknown?
- Should the LOSS LIMIT cell (`--` today) make the blocked state visible, for example in red?

## Comments

- 2026-10-21: Triaged into [../spec.md](../spec.md) (`ready-for-agent`), which answers the questions above.
