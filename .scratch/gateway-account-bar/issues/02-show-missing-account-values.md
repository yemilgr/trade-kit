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
