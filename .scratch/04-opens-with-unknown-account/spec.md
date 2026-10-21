# Refuse Opens while the account is unknown

Status: resolved

Grew out of [issues/01-refuse-opens-while-the-account-is-unknown.md](issues/01-refuse-opens-while-the-account-is-unknown.md), which was found while fixing the account bar on IB Gateway (Out of Scope of [../02-gateway-account-bar/spec.md](../02-gateway-account-bar/spec.md)). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## Problem Statement

trade-kit's two risk rules, the Daily Loss Limit and the Budget, are computed from the account's net liquidation and cash. When trade-kit doesn't know those values, it lets Opens through as if neither rule were set:

- **The Daily Loss Limit switches off.** With `DAILY_LOSS_PERCENT` set but net liquidation unknown, every Open (call, put, long, short) passes the check. This happens even when today's loss is already past the limit the trader configured.
- **Option Opens buy 1 contract.** With `ORDER_BUDGET_PERCENT` set but cash unknown, option selection skips the Budget filter, and the Open is sized at 1 contract instead of from the Budget. That contract can cost more than the Budget would have allowed.

Nothing on screen says that a rule is off. The LOSS LIMIT cell shows a plain `--`, which looks the same as "nothing to show yet".

Net liquidation and cash can be unknown on TWS and Gateway alike:

- IB didn't send the value, or sent it empty or under a label trade-kit doesn't recognise. The account bar shows `--` and one WARNING per connection names the value.
- The trader starts an Open before the first account update has arrived.
- The account values aren't refreshed after connect (see Out of Scope), so a value missing at connect stays missing until `r`.

Stock Opens are already partly safe. With a blank quantity, a stock Open is refused when cash is unknown ("account cash is unavailable"). With an explicit quantity, it doesn't need the Budget.

## Solution

A risk rule that can't be checked counts as failed, the same as a rule that is breached:

- With `DAILY_LOSS_PERCENT` set and net liquidation unknown, every Open is refused, with a WARNING that says the Daily Loss Limit can't be checked and why.
- With `ORDER_BUDGET_PERCENT` set and cash unknown, option Opens are refused with a WARNING, instead of buying 1 contract.
- Closes and Close Halves are never refused.
- With the percents unset, nothing changes.

While Opens are refused because the Daily Loss Limit can't be checked, the LOSS LIMIT cell shows `--` in the same red it uses when the limit has been reached. The trader can see that Opens are blocked before trying one.

## User Stories

1. As a trader with `DAILY_LOSS_PERCENT` set, I want Opens refused while net liquidation is unknown, so that a missing account value never switches my Daily Loss Limit off.
2. As a trader who is already past today's Daily Loss Limit, I want Opens to stay refused if net liquidation goes missing after a reconnect, so that I can't get around the limit by reconnecting.
3. As a trader, I want call and put Opens refused while the Daily Loss Limit can't be checked, so that options follow the same rule as stocks.
4. As a trader, I want long and short stock Opens refused while the Daily Loss Limit can't be checked, whether I typed a quantity or left it blank.
5. As a trader, I want the refusal logged as a WARNING that says the Daily Loss Limit can't be checked because net liquidation is unavailable, so that I know why my Open didn't go out and what to fix.
6. As a trader, I want that WARNING worded differently from "Daily loss limit reached", so that I can tell "I lost too much today" from "trade-kit can't tell".
7. As a trader, I want Opens refused before the first account update arrives, so that an Open placed right after connecting can't skip the Daily Loss Limit.
8. As a trader whose account reports a net liquidation of zero or less, I want Opens refused when `DAILY_LOSS_PERCENT` is set, so that an account with no equity can't take on new risk.
9. As a trader with `ORDER_BUDGET_PERCENT` set, I want a call or put Open refused while cash is unknown, so that it isn't sized at 1 contract that may cost more than my Budget.
10. As a trader, I want that refusal logged as a WARNING that says account cash is unavailable, so that I know the Budget couldn't be computed.
11. As a trader, I want a refused option Open to place nothing (no Open, no Stop Loss, no Take Profit), so that a refusal never leaves stray orders behind.
12. As a trader, I want a refused option Open not to log "No suitable option" or per-strike skip reasons, so that the log shows only the real reason.
13. As a trader with `ORDER_BUDGET_PERCENT` set, I want a stock Open with an explicit quantity to go out while cash is unknown, so that an Open that doesn't need the Budget isn't blocked by it.
14. As a trader, I want a blank-quantity stock Open to keep being refused while cash is unknown, with the message it shows today.
15. As a trader without `ORDER_BUDGET_PERCENT`, I want option Opens to keep buying 1 contract, as today, so that the change only applies when I opted in to a Budget.
16. As a trader without `DAILY_LOSS_PERCENT`, I want Opens to go out whether net liquidation is known or not, as today.
17. As a trader, I want Closes (`x` / `Enter`) to go out while net liquidation or cash is unknown, so that I can always reduce risk.
18. As a trader, I want Close Halves (`h` / `space`) to go out while net liquidation or cash is unknown, for the same reason.
19. As a trader with `DAILY_LOSS_PERCENT` set, I want the LOSS LIMIT cell to show `--` in red while net liquidation is unknown, so that I can see Opens are blocked before I try one.
20. As a trader with `DAILY_LOSS_PERCENT` set, I want LOSS LIMIT to go back to the dollar limit in its normal color once net liquidation arrives, so that I can see Opens are allowed again.
21. As a trader without `DAILY_LOSS_PERCENT`, I want LOSS LIMIT to keep showing `OFF`, whether net liquidation is known or not.
22. As a trader whose day loss has reached the limit, I want LOSS LIMIT to keep showing the dollar limit in red, as today.
23. As a trader, I want the Daily Loss Limit and Budget checks to behave the same on TWS and on Gateway, so that I don't have to care which one trade-kit connected to.
24. As a trader, I want `GLOSSARY.md` and `CLAUDE.md` to say that Opens are refused while the account is unknown, so that the docs match what the app does.

## Implementation Decisions

- **Refuse rather than warn.** A risk rule that can't be checked counts as failed. Letting the Open through with a warning was rejected: a trader in the middle of a trade won't read the log before pressing a key, and the Daily Loss Limit exists for exactly the moment when they are least careful.
- **When the Daily Loss Limit can't be checked.** It can't be checked when `DAILY_LOSS_PERCENT` is set and the dollar limit can't be computed. That covers net liquidation unknown, net liquidation ≤ 0, and no account at all. These are exactly the cases where `IBClient.daily_loss_limit()` returns None today with the percent set.
- **One reason for both stock and option Opens.** `IBClient` gets one method that says whether Opens are blocked by the Daily Loss Limit and why. It returns None when Opens are allowed, and otherwise the reason: the limit was reached (with today's P&L, as in today's message), or it can't be checked (net liquidation is unavailable). `open_equity_position()` and `open_option_position()` use it in place of their `daily_loss_limit_reached()` checks. They log the reason as a WARNING together with what was blocked, as they do today, and return no trades.
- **`daily_loss_limit_reached()` keeps its meaning:** today's loss has reached a limit that could be computed. It no longer guards Opens on its own.
- **Order of checks is unchanged.** In a stock Open, the Daily Loss Limit check still comes before the opposite-position check. In an option Open, it still applies to BUY only. Option Opens are always BUY from the UI.
- **The option Open computes its own Budget.** `open_option_position()` no longer takes a `budget` argument. It reads `IBClient.budget()` itself, as `open_equity_position()` does, so the check and the sizing use the same value. `TradingApp.action_order_call()` / `action_order_put()` stop passing it.
- **Option Budget check.** With `ORDER_BUDGET_PERCENT` set and `budget()` None, `open_option_position()` logs a WARNING that account cash is unavailable and returns no trades. The check runs after the Daily Loss Limit check and before option selection, so no per-strike DEBUG lines and no "No suitable option" WARNING are logged. With the percent unset, the option Open keeps buying 1 contract (or the explicit quantity), as today.
- **Stock Opens and the Budget are unchanged.** A blank quantity with cash unknown is still refused with today's ERROR ("account cash is unavailable"). An explicit quantity doesn't need the Budget and still goes out.
- **Closes are untouched.** `close_position()` and `close_half_position()` read neither net liquidation nor cash, and stay as they are.
- **The refusal comes after the option chain is fetched.** The option Open runs these checks after `get_opt_chain()`, as the Daily Loss Limit check does today. Moving them before the chain fetch is out of scope.
- **LOSS LIMIT cell.** `TradingApp.on_account_update()` styles the cell from the same blocked/allowed answer the Opens use:
  - `DAILY_LOSS_PERCENT` unset: `OFF`, dim (as today).
  - Set, limit can't be computed: `--` in bold red. Today it's an unstyled `--`.
  - Set, limit known: `$limit (pct%)`, bold red when reached, bold white otherwise (as today).
- **Docs.**
  - `GLOSSARY.md` → Daily Loss Limit: Opens are also refused while the limit can't be checked (net liquidation unknown).
  - `GLOSSARY.md` → Budget: while cash is unknown there is no Budget, and an Open that needs one is refused.
  - `CLAUDE.md` → the `DAILY_LOSS_PERCENT` row: replace "Not enforced while net liquidation is unknown" with "Opens are also refused while net liquidation is unknown".
  - `CLAUDE.md` → the `ORDER_BUDGET_PERCENT` row and the Options order flow: an option Open is refused while cash is unknown.

## Testing Decisions

- A good test checks what the trader gets: whether orders reach IB (`ib.placed`), what the activity log says (messages by level), and what the LOSS LIMIT cell shows. It doesn't check which helper made the decision.
- **Seam 1: `IBClient` Open and Close methods against `FakeIB`**, using the `client` fixture with `client.account` replaced (net liquidation None or ≤ 0, cash None, or no account). Prior art:
  - `tests/test_open_stock.py` (`test_daily_loss_limit_blocks_short_opens_too`, `test_blank_quantity_without_a_budget_is_rejected`)
  - `tests/test_option_orders.py` (`open_option_position()` with a `make_opt` chain)
  - `tests/test_account.py` (accounts with a value dropped, via `reported_account`)
  - `tests/test_close_position.py` and `tests/test_close_half_position.py` for Closes

  Cases:
  - `DAILY_LOSS_PERCENT` set and net liquidation unknown: long and short stock Opens, with and without a quantity, are refused. Nothing is placed, and one WARNING says the Daily Loss Limit can't be checked.
  - The same for a call/put Open (`open_option_position()` with an eligible chain). No skip lines or "No suitable option" WARNING appear.
  - Net liquidation ≤ 0 and no account at all: refused the same way.
  - `DAILY_LOSS_PERCENT` unset and net liquidation unknown: stock and option Opens go out.
  - Limit known and reached: today's "Daily loss limit reached" WARNING, unchanged.
  - `ORDER_BUDGET_PERCENT` set and cash unknown: the option Open is refused, nothing is placed, and the WARNING says account cash is unavailable. A stock Open with an explicit quantity goes out.
  - `ORDER_BUDGET_PERCENT` set and cash known: the option Open is sized from `budget()` without a `budget` argument.
  - `ORDER_BUDGET_PERCENT` unset and cash unknown: the option Open buys 1 contract.
  - Net liquidation and cash unknown, both percents set: a Close and a Close Half still go out.
  - `test_missing_net_liquidation_leaves_the_daily_loss_limit_unchecked` is replaced by a test that the Open is refused. The behavior it pinned is the bug.
  - Through `connect()` on a Gateway- or TWS-shaped `FakeIB` with net liquidation dropped (prior art: `drop()` / `reported_account()`), an Open is refused. This guards the real path, not just a hand-built `Account`.
- **Seam 2: `TradingApp.on_account_update()` with a hand-built `Account`** inside `app.run_test()`. Prior art: `tests/test_account_bar.py`, and the color checks in `tests/test_positions_table.py`.
  - `DAILY_LOSS_PERCENT` set and net liquidation None: the cell reads `--` and is drawn red.
  - Net liquidation arrives on the next update: the cell shows the dollar limit, not red.
  - `OFF` and the reached/not-reached cases are unchanged.

## Out of Scope

- **Refreshing account values after connect** ([../03-live-account-bar/issues/01-refresh-the-account-bar-after-connect.md](../03-live-account-bar/issues/01-refresh-the-account-bar-after-connect.md)). Until that lands, a value missing at connect stays missing, and Opens stay refused, until `r`. The two changes don't block each other.
- **Refusing option Opens before fetching the chain.** The refusal comes after `get_opt_chain()` (a few seconds), as the Daily Loss Limit refusal does today.
- Changing the blank-quantity stock refusal from ERROR to WARNING, or rewording it.
- SELL option Opens. The UI never sends them, and the Daily Loss Limit already applies only to BUY.
- Stale values: a net liquidation or cash that is known but out of date counts as known.
- Any change to how account values are read (TWS/Gateway labels, `BASE` currency) or to the account bar's other cells.

## Further Notes

- **Decisions from triage (2026-10-21)**, answering the issue's "To decide in triage":
  - Refuse rather than warn.
  - Update `GLOSSARY.md` (Daily Loss Limit and Budget).
  - Make the blocked state visible with a red `--` in LOSS LIMIT.
  - Count net liquidation ≤ 0 as "can't be checked".
  - Have the option Open compute its own Budget.
- On `main` (56bb35c) some tests already fail, independent of this change (see the gateway-account-bar spec's Further Notes for the earlier list). The implementer should compare failures against `main` before and after.
