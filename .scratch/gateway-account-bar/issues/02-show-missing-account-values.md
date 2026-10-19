# 02 — Show missing account values as `--`

Status: ready-for-agent
Blocked by: 01

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk, P&L.

## What to build

When IB doesn't send an account value under any label trade-kit knows, the account bar no longer goes blank:

- It shows every value that did arrive and puts `--` in each missing cell, never `$0`.
- LOSS LIMIT shows `--` while net liquidation is unknown and `DAILY_LOSS_PERCENT` is set, and `OFF` when the percent is unset (as today).
- DAILY P&L shows its amount without a percentage while net liquidation is unknown.
- The activity log gets one WARNING per connection naming each missing value by its TWS label. After `r`, the WARNING appears again if the value is still missing.
- While cash is unknown, the Budget is unavailable, so a blank-quantity stock Open is refused with the existing "account cash is unavailable" message.

This covers the spec's decisions "Unknown is not zero", "A missing value no longer fails the update", "Code that reads the account treats None the way it treats 'no account' today" and "Account bar rendering":

- `Account`'s cash, net liquidation and buying power become optional, with None meaning unknown.
- A genuine exception is still logged as an ERROR.
- Opens while the account is unknown keep today's behavior. Changing that is out of scope.

It needs the configurable `FakeIB` account values and the label lookup from 01.

## Acceptance criteria

- [ ] Client seam (`IBClient.connect()` against `FakeIB`):
  - [ ] Cash missing → `Account` with cash None and the other values filled, one WARNING naming `CashBalance`, and no ERROR.
  - [ ] Buying power missing → None, not 0.
  - [ ] Cash missing → `budget()` is None, and a blank-quantity stock Open is refused with "account cash is unavailable".
  - [ ] Reconnect with a value still missing → the WARNING is logged again for the new connection, and only once.
- [ ] Bar seam (`TradingApp.on_account_update()` with a hand-built `Account`):
  - [ ] Known values render as today.
  - [ ] Each unknown value renders `--`.
  - [ ] LOSS LIMIT shows `--` with `DAILY_LOSS_PERCENT` set and net liquidation unknown, and `OFF` with it unset.
  - [ ] DAILY P&L shows the amount without a percentage while net liquidation is unknown.
- [ ] User stories 10–20 hold.
- [ ] `uv run pytest` shows no failures beyond the 24 pre-existing ones listed in the spec's Further Notes.

## Comments

**2026-10-19, implementer (Claude agent), branch `gateway-account-bar-02`.**

- `update_account()` reads each of the four bar values as None when IB didn't send it, builds the `Account` from the rest, and logs one WARNING per connection (`IB didn't send CashBalance; shown as --`), naming values by their TWS labels: `AccountCode`, `NetLiquidationByCurrency`, `CashBalance`, `BuyingPower`. `connect()` resets the flag. A genuine exception, such as an unparsable number, is still an ERROR.
- Beyond the ticket:
  - The WARNING also names a missing `AccountCode`. ACCOUNT then shows `--`.
  - `daily_loss_limit_reached()` returned `None <= 0` (TypeError) with net liquidation unknown, which crashed any Open with `DAILY_LOSS_PERCENT` set. It now returns False there, as with no account. A test pins this as today's behavior. The out-of-scope follow-up will flip it.
  - `Account.__str__` prints `--` for unknown values instead of raising.
- Tests: client seam in `tests/test_account.py` (`drop(ib, name)` removes a value under either label). Bar seam in the new `tests/test_account_bar.py`.
- CLAUDE.md is unchanged: no line was made wrong.
- `uv run pytest`: 24 failed (the pre-existing set, same files and counts), 148 passed (131 + 17 new).

**2026-10-19, review fixes (Claude agent), branch `gateway-account-bar-review`.**

- Spec and ticket 01: the `BUDGET: N/A (…, no cash data)` text and the Budget in dollars are in the stock Open dialog; the option dialog shows no Budget. User story 6 is now about option Opens being sized from the Budget and filtered by it.
- `FakeIB.gateway_account()` also sends `NetLiquidation` and `TotalCashValue` in USD (the USD amounts), as the real Gateway did. Switching `update_account()` to them now fails the BASE-vs-USD test.
- An empty account value counts as not sent: `--` (None in `Account`) and named in the WARNING, instead of an ERROR for the whole update. A value that isn't a number is still an ERROR. Tests: `test_an_empty_value_counts_as_not_sent`, `test_a_value_that_is_not_a_number_is_an_error`.
- `IBClient.daily_loss_limit()` (dollars, None when the percent is unset or net liquidation is unknown or <= 0) is used by `daily_loss_limit_reached()` and the LOSS LIMIT cell. `Account.daily_pnl_percentage()` (None while net liquidation is unknown) is used by the DAILY P&L cell. The bar tests now keep the shown `Account` on the client, as `IBClient` does. LOSS LIMIT now shows `--`, not a dollar amount, when net liquidation is <= 0, matching the check, which is off there.
- `update_account()` reads the four values once into `values_by_tws_label` and uses it for the `Account` and for the WARNING.
- CLAUDE.md: the `account_bar` line says a value IB didn't send shows `--`; the `DAILY_LOSS_PERCENT` row says the limit isn't enforced while net liquidation is unknown.
- `uv run pytest`: 24 failed (the pre-existing set), 153 passed (148 + 5 new).
