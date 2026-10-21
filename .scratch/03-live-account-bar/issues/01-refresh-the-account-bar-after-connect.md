# 01 — Refresh the account bar after connect

Status: needs-triage
Blocked by: None

Found while fixing the account bar on IB Gateway. See the Out of Scope section of [../../02-gateway-account-bar/spec.md](../../02-gateway-account-bar/spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## Problem

The account bar shows the values from the moment trade-kit connected. CASH, NET LIQ, BUYING PWR and LOSS LIMIT don't change after an Open or a Close until the trader presses `r`. This happens with TWS and Gateway alike.

- `IBClient.update_account()` runs only from `connect()`.
- Its other trigger, `_on_account_summary`, listens to `accountSummaryEvent`. ib_async only fires that event for `reqAccountSummary`, which trade-kit never calls, so the handler never runs.
- DAILY P&L does update, because it comes from its own stream (`pnlEvent`). It redraws the bar with the old cash and net liquidation.

Effects beyond the display:

- **Budget.** The Budget is a percentage of current cash, but it's computed from cash at connect time. After an Open uses cash, the next Open is sized as if that cash were still there.
- **Daily Loss Limit.** The limit in dollars is computed from net liquidation at connect time. This matters less, because the day's P&L itself is live.

## Proposal (from the grilling session, 2026-10-19)

- Refresh the bar on ib_async's `accountValueEvent`. It is fed by the account-updates subscription that ib_async already opens on connect. Only react when one of the values the bar reads changes.
- Remove the `accountSummaryEvent` handler that never fires.
- IB pushes account values when a position changes, and otherwise about every 3 minutes, so NET LIQ moves in steps. DAILY P&L keeps its own live stream.
- The "IB didn't send …" WARNING is already logged at most once per connection, so refreshes don't repeat it.
- `FakeIB` will need an `accountValueEvent`.

## To decide in triage

- Is an IB-throttled refresh (on position change, otherwise about every 3 minutes) enough? The alternative is a separate `reqAccountSummary` subscription, also throttled by IB.
- Should this land before or after [opens-with-unknown-account](../../04-opens-with-unknown-account/issues/01-refuse-opens-while-the-account-is-unknown.md)? They don't block each other.
