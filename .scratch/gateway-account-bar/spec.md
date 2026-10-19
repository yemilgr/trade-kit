# Account bar on IB Gateway

Status: ready-for-agent

## Problem Statement

When trade-kit connects to IB Gateway instead of TWS, the account bar stays blank. ACCOUNT, CASH, NET LIQ, BUYING PWR and LOSS LIMIT all show `--`, and the activity log shows `ERR Failed to update account: 'NoneType' object has no attribute 'value'`. Connected to TWS, the same bar fills in correctly.

On Gateway the trader can't see their balance, and the Budget can't be sized:

- CASH is what the Budget is computed from, so a stock Open with a blank quantity is refused for lack of cash.
- The stock Open dialog shows `BUDGET: N/A (…, no cash data)` instead of the Budget in dollars.

The cause is that Gateway labels two ledger values differently from TWS:

| Value | TWS | Gateway |
| --- | --- | --- |
| Net liquidation | `NetLiquidationByCurrency` | `$LEDGER-NetLiquidationByCurrency` |
| Cash | `CashBalance` | `$LEDGER-CashBalance` |

trade-kit looks only for the TWS labels. When one isn't found, the whole account update fails, so even the values that did arrive (the account code and buying power) are not shown.

## Solution

trade-kit reads the two ledger values under either label, so the account bar fills in the same way whether it is connected to TWS or Gateway. Nothing changes for TWS.

If a value the bar needs is missing under every label trade-kit knows, the bar no longer goes blank:

- It shows everything that did arrive.
- It puts `--` in each missing cell.
- It logs one WARNING per connection naming what is missing.

A missing value is shown as unknown, never as `$0`.

## User Stories

1. As a trader on IB Gateway, I want the account bar to show my account ID, cash, net liquidation and buying power after connecting, so that I can see my balance as I do on TWS.
2. As a trader on TWS, I want the account bar to show exactly the values it shows today, so that the Gateway fix doesn't change a setup that works.
3. As a trader who sometimes runs TWS and sometimes Gateway, I want the same account to show the same values on either, so that I don't have to care which one trade-kit connected to.
4. As a trader on Gateway, I want the Budget computed from the same cash balance as on TWS, so that my Opens are sized the same on both.
5. As a trader on Gateway, I want Auto Quantity to work for stock Opens, so that leaving the quantity blank sizes the Open from the Budget instead of refusing it for lack of cash.
6. As a trader on Gateway, I want option Opens sized from the Budget and contracts the Budget can't afford skipped, as on TWS, so that an option Open buys as many contracts as the Budget allows instead of 1.
7. As a trader on Gateway with `DAILY_LOSS_PERCENT` set, I want the LOSS LIMIT cell to show the dollar limit, so that I know how much I can lose today before Opens are refused.
8. As a trader on Gateway with `DAILY_LOSS_PERCENT` set, I want the Daily Loss Limit enforced, so that Opens are refused once the day's loss reaches it, just as on TWS.
9. As a trader on Gateway, I want DAILY P&L shown with its percentage of start-of-day equity, so that it reads the same as on TWS.
10. As a trader, I want the account bar to show every value that did arrive even when one is missing, so that one missing value doesn't hide my whole account.
11. As a trader, I want a missing value shown as `--` and not as `$0`, so that I never mistake "unknown" for "zero", especially for buying power.
12. As a trader, I want one WARNING in the activity log naming each missing value, so that I can tell exactly what IB didn't send.
13. As a trader, I want that WARNING at most once per connection, so that it doesn't flood the activity log.
14. As a trader, I want the cryptic `'NoneType' object has no attribute 'value'` error replaced by a message that names the missing value, so that the log explains the problem in trade-kit's terms.
15. As a trader with `DAILY_LOSS_PERCENT` set, I want LOSS LIMIT to show `--` while net liquidation is unknown, so that I never see a limit computed from nothing.
16. As a trader without `DAILY_LOSS_PERCENT`, I want LOSS LIMIT to keep showing `OFF`, whether net liquidation is known or not.
17. As a trader, I want DAILY P&L to show its amount without a percentage while net liquidation is unknown, so that I never see a made-up percentage.
18. As a trader, I want the Budget treated as unavailable while cash is unknown, so that a blank-quantity stock Open is refused with the existing "account cash is unavailable" message instead of being sized from `$0`.
19. As a trader who reconnects with `r`, I want the bar refilled from the new connection, so that a value that arrives after the reconnect replaces its `--`.
20. As a trader who reconnects with `r` while a value is still missing, I want the WARNING repeated for that connection, so that I can tell the reconnect didn't fix it.
21. As a trader who switches from TWS to Gateway with `r`, I want the bar to come back filled, so that switching applications doesn't cost me the account view.

## Implementation Decisions

- **Two labels per ledger value.** `IBClient.update_account()` looks for each of the two values under its TWS label first and then under its Gateway `$LEDGER-` label, in the `BASE` currency:
  - Net liquidation: `NetLiquidationByCurrency`, then `$LEDGER-NetLiquidationByCurrency`.
  - Cash: `CashBalance`, then `$LEDGER-CashBalance`.

  Gateway sends each value in both `BASE` and `USD`, and `BASE` is the one read. The label lists are the one place to add a future rename.
- **No switch to other values.** Gateway also sends `NetLiquidation` and `TotalCashValue` without a prefix. They are not adopted, so the TWS path keeps reading exactly the values it reads today. `AccountCode` and `BuyingPower` already arrive under the same label from both TWS and Gateway and need no change. The commented-out alternatives in `update_account()` are removed.
- **Unknown is not zero.**
  - `Account.cash_balance`, `net_liquidation` and `buying_power` become optional, with None meaning IB didn't send the value. They no longer default to `0.0`.
  - `account_id` keeps an empty string as unknown.
  - `daily_pnl` comes from its own stream and doesn't change.
- **A missing value no longer fails the update.** `update_account()` builds the `Account` from whatever arrived and passes it to `on_account_update`. It then logs a WARNING that lists every missing value by its TWS label, at most once per connection. A reconnect resets this, so a value still missing after `r` is reported again. A genuine exception (not a missing value) is still logged as an ERROR.
- **Code that reads the account treats None the way it treats "no account" today.** These behaviors stay unchanged here (see Out of Scope):
  - `budget()` returns None while cash is unknown, so a blank-quantity stock Open is refused with the existing "account cash is unavailable" message, and the stock Open dialog shows `BUDGET: N/A`.
  - `daily_loss_limit_reached()` returns False while net liquidation is unknown, as it does today with no account.
  - An option Open with no Budget still buys 1 contract.
- **Account bar rendering.** `TradingApp.on_account_update()` renders unknown values as follows:
  - ACCOUNT, CASH, NET LIQ and BUYING PWR each show `--` when unknown, and otherwise use today's format (whole dollars).
  - LOSS LIMIT shows `OFF` when `DAILY_LOSS_PERCENT` is unset (as today). When it is set, the cell shows `--` while net liquidation is unknown, and otherwise the dollar limit (as today).
  - DAILY P&L shows its amount and its percentage of start-of-day equity, or the amount alone while net liquidation is unknown. This matches REAL(%), which shows the amount alone when its base is unknown.
- **No change to connecting.** Port discovery, the paper/live check, the startup requests and the event subscriptions stay as they are.
- **Docs.** In `CLAUDE.md`:
  - The TUI layout's `account_bar` line lists the cells that exist today: `ACCOUNT | CASH | NET LIQ | BUYING PWR | LOSS LIMIT | DAILY P&L | MODE | STATUS`.
  - The Connection section gains one sentence saying that TWS and Gateway label net liquidation and cash differently and that trade-kit reads both labels.

## Testing Decisions

- A good test checks what the trader sees (the text of each account bar cell) or what `IBClient` reports (the `Account` it passes to `on_account_update`, and its log messages). It never checks which label a value was found under or any other internal lookup.
- **Seam 1: `IBClient.connect()` against `FakeIB`.** Prior art: `tests/test_connect.py`, with the `ports` fixture.

  `FakeIB.accountValues()` becomes configurable. Its default stays TWS-shaped so existing tests don't change. A test can switch it to the Gateway shape or remove a value. The Gateway shape copies what a real paper Gateway sent (see Further Notes): the `$LEDGER-` values in both `BASE` and `USD`, plus `AccountCode` and `BuyingPower` unprefixed.

  Cases:
  - TWS-shaped values → `Account` with account ID, cash, net liquidation and buying power. This guards TWS against regressions.
  - Gateway-shaped values with the same numbers → the same `Account`.
  - Gateway values that differ between `BASE` and `USD` → the `BASE` value is used.
  - Cash missing → `Account` with cash None and the other values filled, one WARNING naming `CashBalance`, and no ERROR.
  - Buying power missing → None, not 0.
  - Cash missing → `budget()` is None. A blank-quantity stock Open is refused with "account cash is unavailable" (prior art: `tests/test_open_stock.py`).
  - Gateway-shaped values with `DAILY_LOSS_PERCENT` set and a day loss beyond it on `pnlEvent` → `daily_loss_limit_reached()` is True (prior art: the mode-switch daily-loss test in `tests/test_connect.py`).
  - Reconnect with a value still missing → the WARNING is logged again for the new connection.
- **Seam 2: `TradingApp.on_account_update()` with a hand-built `Account`** inside `app.run_test()`. Prior art: `tests/test_positions_table.py`.

  Cases:
  - Known values render as today.
  - Each unknown value renders `--`.
  - LOSS LIMIT shows `--` with `DAILY_LOSS_PERCENT` set and net liquidation unknown, and `OFF` with it unset.
  - DAILY P&L shows the amount without a percentage while net liquidation is unknown.

## Out of Scope

These were found while tracing this bug. They happen on TWS as well, and each gets its own issue.

- **Opens while the account is unknown.** With no cash or net liquidation, `daily_loss_limit_reached()` returns False, so the Daily Loss Limit is silently off. An option Open with no Budget buys 1 contract instead of being refused. Making these refuse ("the limit can't be checked" treated as "the limit is reached") is a separate change.
- **Keeping the account bar current after connect.** `update_account()` runs only on connect. Its other trigger listens to IB's account-summary event, which nothing subscribes to. CASH, NET LIQ and BUYING PWR therefore keep their connect-time values until `r`, and so does the Budget, which is computed from CASH. DAILY P&L is unaffected because it has its own live stream.
- Switching to the account-level `NetLiquidation` / `TotalCashValue` values.
- Accounts holding cash in more than one currency.
- Any change to port discovery, the paper/live check or the startup requests.

## Further Notes

- **Evidence (2026-10-19).** A read-only probe (separate client ID, `readonly=True`) connected to the paper Gateway on port 4002, server version 178, account `DUN815011`:
  - `$LEDGER-NetLiquidationByCurrency` and `$LEDGER-CashBalance` arrived in `BASE` and `USD`, all equal to `2500.00`.
  - `AccountCode` was `DUN815011` and `BuyingPower` was `16666.67`.
  - `NetLiquidation` and `TotalCashValue` (USD) were `2500.00`.
  - Neither `NetLiquidationByCurrency` nor `CashBalance` arrived without the prefix.

  The TWS labels are inferred from TWS working today. They were not probed, because TWS wasn't running at the time.
- **Decisions from the grilling session:**
  - Read both labels rather than switch to other values, because TWS works and its path must not change.
  - Show partial values with `--` and one WARNING.
  - Keep the two problems above out of this spec.
- **Pre-existing failures.** On `main` (b8cb12a), `uv run pytest` has 24 failures before this work: 15 in `test_positions_table.py` (for example, a percentage rendered `[+30%]` where the test expects `[+30.00%]`), 4 in `test_ib_config.py`, 2 in `test_opt_utils.py`, and 1 each in `test_activity_log.py`, `test_option_orders.py` and `test_telegram_feed.py`. They are not caused by this change and are not fixed by it. `tests/test_connect.py` passes.
