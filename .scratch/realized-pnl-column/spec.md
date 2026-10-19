# Realized P&L column in the positions table

Status: ready-for-agent

## Problem Statement

After a Close Half, the trader can't see how much they have already locked in on that position. The positions table has a single `P&L(%)` column that mixes Realized and Unrealized P&L into Total P&L, so a winning sale and a losing remainder show up as one blended number. Its percentage is also misleading: it divides Total P&L by what the shares or contracts still held cost, so once half the position is gone, today's Realized P&L is spread over half the cost and the percentage comes out inflated.

## Solution

The table splits P&L into two columns, so each number describes one thing:

- **UNREAL(%)**: the position's Unrealized P&L, with its percentage against what the held part cost.
- **REAL(%)**: the position's Realized P&L for today, with its percentage against what the part closed today cost.

Both use the existing format, `+150.00 [+30.00%]`. If the price doesn't move after a Close Half, the two percentages match, so the trader can read both as returns on the same trade. A position that has realized nothing today shows `--` in REAL(%). If IB reports Realized P&L but trade-kit can't tell how much was closed, the cell shows the amount without a percentage rather than a wrong one.

Positions closed in full still leave the table, as they do today. Their result appears only in the day P&L on the account bar.

## User Stories

1. As a trader, I want a REAL(%) column in the positions table, so that I can see the profit or loss I locked in today on each position.
2. As a trader, I want the Realized P&L percentage measured against what the part I closed cost, so that I can tell how well my exit did ("the half I sold made +30%").
3. As a trader, I want the existing P&L column to show only Unrealized P&L, so that Realized P&L isn't counted in two columns at once.
4. As a trader, I want the Unrealized P&L percentage measured against what the part I still hold cost, so that a Close Half no longer inflates it.
5. As a trader who just used Close Half, I want the remaining row to show both the locked-in result of the half I sold and the running result of the half I kept, so that I can decide whether to Close the rest.
6. As a trader, I want `--` in REAL(%) when nothing on that position was closed today, so that I can tell at a glance which positions I've already scaled out of.
7. As a trader holding a Short, I want a winning Realized P&L to show as positive with a positive percentage, so that the sign follows the profit and not the direction.
8. As a trader holding a Short, I want closes on a Short (buys) to count toward the closed part, and buys that add to a Long not to count, so that the percentage uses what I actually closed.
9. As a trader, I want a position I partly closed by hand in TWS to show its Realized P&L too, so that the column doesn't depend on where I closed from.
10. As a trader who adds to a position after reducing it, I want the added shares not to count as closed, so that only reductions feed the Realized P&L percentage.
11. As a trader trading options, I want the Realized P&L percentage to work for contracts as well as shares, so that it means the same on both kinds of positions.
12. As a trader, I want the Realized P&L amount shown without a percentage when the closed quantity is unknown, so that I never see a made-up percentage.
13. As a trader, I want each P&L cell colored by its own sign (green gain, red loss, uncolored at zero), so that a winning sale next to a losing remainder is obvious.
14. As a trader, I want the rest of the row (symbol, quantity, price, cost, value) still colored by Total P&L, so that the row still tells me whether the trade as a whole is winning.
15. As a trader, I want a break-even row left uncolored and unsigned, as today, so that zero doesn't look like a gain or a loss.
16. As a trader, I want REAL(%) to update live with the rest of the row, so that it reflects a partial fill or a Close Half as soon as IB reports it.
17. As a trader, I want the selected row and the scroll position kept across these live updates, as today, so that the new column doesn't disturb `x`, `Enter` or `h`.
18. As a trader who keeps a position overnight after a Close Half, I want REAL(%) to start the next trading day at `--`, so that it never mixes in results from earlier days.
19. As a trader who leaves trade-kit running across midnight, I want yesterday's closes not to count toward today's closed part, so that the percentage stays consistent with IB's daily Realized P&L.
20. As a trader who reconnects with `r`, I want today's closes made before the reconnect to still count, so that the percentage survives a reconnect.

## Implementation Decisions

- **Position model.** `Position` gains `closed_value` and `closed_commission`: the value of today's closing fills (price × shares × multiplier) and the commissions paid on them. Both are unsigned and 0 when nothing was closed today or the fills are unknown. It also gains two percentage methods:
  - `unrealized_pnl_percentage()`: Unrealized P&L over `avg_cost × |quantity|`.
  - `realized_pnl_percentage()`: Realized P&L over the closed part's cost, or None when that cost is unknown (no closing fills, or a cost that comes out ≤ 0).

  Both percentages take the sign of the P&L for Longs and Shorts alike. `total_pnl_percentage()` is removed because nothing calls it any more. `total_pnl` stays: the row color and the Close confirmation dialog use it.
- **The closed part's cost is worked back from the fills, not from `avg_cost`.** IB resets `averageCost` when a position is closed in full and reopened the same day, but the contract's Realized P&L for the day carries over. Pricing the closed part with the new `avg_cost` would then measure an earlier round trip against the new entry.

  The cost is recovered from what the closing fills brought in and IB's own Realized P&L. With `d` = +1 for a Long and −1 for a Short:

  `closed cost = closed_value − d × (closed_commission + realized_pnl)`

  - For a Long, Realized = what the sale brought in − commission − cost.
  - For a Short, Realized = cost − buy-back − commission.

  The model computes the cost from its own current `realized_pnl`, so the cost and the amount always come from the same tick.
- **Cost of the held part.** `avg_cost` is per share for stocks and per contract (multiplier included) for options. IB doesn't change it when a position is reduced, so `avg_cost × |quantity|` prices the held part for both.
- **Where the closing fills come from.** IB's portfolio doesn't report them. `IBClient` derives `closed_value` and `closed_commission` for each `con_id` from the session's fills.
  - ib_async fetches the day's executions on connect (so a reconnect with `r` brings back today's closes) and adds each new fill as it happens.
  - Only fills on the position's closing side count: SLD for a Long, BOT for a Short.
  - Only fills on the current local calendar date count, which keeps a session left running overnight in step with IB's daily reset.
  - The multiplier comes from the fill's contract (blank = 1).
  - A commission not yet reported (unset or NaN) counts as 0.
- **No new subscriptions, and no stale ticks.** A portfolio update rebuilds the positions after every fill. `_on_pnl_single` updates `realized_pnl` in place, with the existing NaN / `UNSET_DOUBLE` filter. It also recalculates the closing-fill totals from `ib.fills()`, so a tick that arrives before the portfolio update never pairs a new Realized P&L with an old closed part.
- **Realized P&L means today's figure, net of commissions.** This is what IB streams per position. It isn't recomputed since the position opened, because the API only provides the current day's executions.
- **Table columns.** `SYMBOL, QTY, PRICE, COST, VALUE, UNREAL(%), REAL(%)`. Both P&L cells use `{sign}{amount:,.2f} [{sign}{pct:.2f}%]`, signed `+` only above zero. The REAL(%) cell shows `--` when Realized P&L is 0, and the amount alone when Realized P&L is non-zero but the closed part's cost is unknown.
- **Colors.** The five descriptive cells keep the current rule: green above 0, red below 0, uncolored at 0, based on Total P&L. Each P&L cell is bold and colored by the sign of its own amount. `--` is uncolored. Colors stay hex/Rich names, as today, because Rich drops CSS-only names like `lime`.
- **Live update path.** The in-place update (same keys, same order → `update_cell` per column) and `rebuild_keeping_selection` work for any number of columns, so they stay as they are.
- **Docs.** `GLOSSARY.md` now defines Unrealized P&L, Realized P&L and Total P&L. The `CLAUDE.md` TUI layout line for `positions_panel` and the `src/models.py` description should mention the two P&L columns.

## Testing Decisions

- A good test checks what the trader sees (the rendered text and color of each cell) or what `IBClient` reports (the `Position` values it passes to `on_positions_update`). It never checks internal bookkeeping such as subscription sets.
- **Seam 1: the positions table.** Drive `TradingApp.on_positions_update()` with hand-built `Position`s and read the cells and their colors. Prior art: `tests/test_positions_table.py`, including its `colors()` helper that reads the rendered line. Cases:
  - UNREAL(%) percentage against the held cost, with Long and Short sign rules. This replaces the three `total_pnl_percentage` tests in `tests/test_models.py`.
  - REAL(%) percentage against the closed cost.
  - `--` when nothing was realized.
  - Amount without a percentage when the closed part's cost is unknown.
  - Each P&L cell colored by its own sign while the descriptive cells follow Total P&L.
  - A break-even row uncolored and unsigned.
- **The three tests that fail today.** They predate the merged `P&L(%)` column from commit `1e1f2f6` and are rewritten against the new seven columns.
- **Seam 2: `IBClient` against `FakeIB`.** Add a `fills()` method and a helper to record a fill (con_id, side, shares, time) to `FakeIB`. Let `hold()` take an average cost and Realized P&L. Then call `client.update_positions()` and check what `on_positions_update` receives. Prior art: `tests/test_close_half_position.py`, `tests/test_open_stock.py`. Cases:
  - A Close Half today makes REAL(%) measure the Realized P&L against what the half sold cost.
  - A Long counts SLD fills only (a BOT that adds doesn't count).
  - A Short counts BOT fills only.
  - An option's fills are scaled by the contract multiplier.
  - Unreported commissions count as 0.
  - Fills on another `con_id` are ignored.
  - Fills from yesterday are ignored.
  - No fills leaves the cost unknown.
  - A same-day re-entry (close in full, reopen at a different price) still measures today's Realized P&L against the cost of what was closed, not the new `avg_cost`.
  - A P&L tick that arrives before the portfolio update uses the new closing fills.

## Out of Scope

- Keeping rows for positions closed in full until the daily reset.
- Realized P&L since the position opened, across days.
- Showing Realized P&L in the Close and Close Half confirmation dialogs.
- Any change to the account bar or the Daily Loss Limit.
- Account-level Realized P&L (the `realizedPnL` field of `reqPnL`).

## Further Notes

- IB's docs contradict each other on whether `reqPnLSingle`'s `realizedPnL` is daily or since the position opened ([classic docs](https://www.interactivebrokers.com/docs/tws-api/doc/account-portfolio-data/profit-loss-pn-l/receive-p-l-for-individual-positions) vs [protobuf reference](https://www.interactivebrokers.com/docs/tws-api/protobuf/pn-l-single)). `updatePortfolio`'s figure resets daily. Check this on the paper account: do a Close Half, keep the rest overnight, and expect REAL(%) to read `--` the next trading day. If the figure turns out to run since the position opened, the denominator (today's closes) no longer matches the amount, and the REAL(%) percentage needs a new definition.
- Also check on paper that a partial close placed by hand in TWS shows up in `ib.fills()` for trade-kit's client ID. If it doesn't, those positions show the Realized P&L amount without a percentage (user story 12), which is the intended fallback.
- On paper, also confirm the two assumptions behind the closed-cost formula:
  - IB's Realized P&L is net of both the entry and the exit commissions. The entry commission is already folded into `averageCost`.
  - A contract's Realized P&L for the day carries over when it is closed in full and reopened.
- An odd-sized Close Half sells the larger half (rounded up). Because the percentage is measured against the closed part's own cost, the rounding doesn't skew it.
