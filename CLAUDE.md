# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A terminal UI application for Interactive Brokers trading, built with [Textual](https://textual.textualize.io/) and [ib_async](https://ib-async.readthedocs.io/). Supports stocks and options (including bracket orders with SL/TP). Optionally reads trade Signals from Telegram chats ([Telethon](https://docs.telethon.dev/) + Jev classifier on TypeSafe); that Signal feed is currently switched off (see Signal flow). Requires Python 3.12+.

## Setup & Running

```bash
uv sync
cp .env.example .env
# Edit .env with your IB connection settings
uv run app.py
uv run app.py --telegram-login   # one-time Telegram login (phone + code on the terminal)
uv run app.py --telegram-chats   # list chat IDs for TG_CHATS
uv run pytest   # tests drive IBClient against a fake ib_async.IB (tests/conftest.py)
```

## Environment Configuration (`.env`)

| Variable | Default | Description |
| --- | --- | --- |
| `IB_HOST` | `127.0.0.1` | TWS/Gateway host |
| `IB_CLIENT_ID` | `1` | IB client ID. `0` lets trade-kit shrink/cancel SL/TP placed by hand in TWS (also check TWS → API → Settings → "Use negative numbers to bind automatic orders"; only one connection may use 0). With any other ID, `x`/`h` refuse while such orders rest on the position |
| `LOG_LEVEL` | `INFO` | DEBUG, INFO, WARNING, ERROR |
| `ORDER_TYPE` | `LMT` | MKT or LMT for opens (options and stocks). LMT prices options at the bid/ask midpoint (which also sizes them from the budget) and stocks at the ask (long) / bid (short) |
| `ORDER_SL_PERCENT` | *(unset)* | Stop loss % from entry (e.g. `10` for 10%); below entry for longs, above for shorts. A STOP PRICE typed in the `l` / `s` dialog overrides it |
| `ORDER_TP_PERCENT` | *(unset)* | Take profit % |
| `ORDER_TP_R` | *(unset)* | Stock Opens only: Take Profit at entry ± this multiple of the stop distance (`\|entry − stop\|`, stop = STOP PRICE or `ORDER_SL_PERCENT`), rounded to cents; overrides `ORDER_TP_PERCENT`. Float (`1.5` works); ≤ 0 = off. With no stop, `ORDER_TP_PERCENT` applies. Option Opens ignore it |
| `ORDER_BUDGET_PERCENT` | *(unset)* | % of account cash allotted to each open. Sizes options, and stock opens when the quantity field is left blank. While cash is unknown, both are refused: option opens and blank-quantity stock opens (unset: options buy 1 contract) |
| `ORDER_RISK_PERCENT` | *(unset)* | Risk per stock Open, as % of net liquidation (float, e.g. `0.5`; ≤ 0 = off). With it set, a blank-quantity stock Open is sized `floor(risk / \|entry − stop\|)` (stop = STOP PRICE, else `ORDER_SL_PERCENT`; none → refused), capped by the tighter of `floor(Budget / entry)` (when `ORDER_BUDGET_PERCENT` is set) and `floor(buying power / entry)` (when IB sent buying power), so a mistyped stop can't size an oversized Open. Refused while net liquidation is unknown or ≤ 0. The entry is the quote the Open is priced at, so with `ORDER_TYPE=MKT` the loss at the stop is approximate. Options are unaffected |
| `DAILY_LOSS_PERCENT` | *(unset)* | Daily loss cap as % of net liquidation. When day P&L loss reaches it, new opens (call/put, long/short stock) are blocked; closes are never blocked. Opens are also refused while net liquidation is unknown (IB didn't send it) or ≤ 0; LOSS LIMIT then shows a red `--`. Unset = disabled |
| `OPT_NUM_STRIKES` | `20` | Number of strikes to fetch when building an option chain |
| `OPT_ALLOW_0DTE` | `true` | Allow same-day (0DTE) options; `false` skips today's expiration and uses the next available one |
| `OPT_MIN_VOLUME` | `500` | Minimum contract volume for option selection (~1000 for index 0DTE) |
| `OPT_MIN_DELTA` | `0.25` | Minimum \|delta\| for option selection; scores 0 on the delta component |
| `OPT_TARGET_DELTA` | `0.40` | \|delta\| that scores best. Both deltas fall back to defaults unless `0 < OPT_MIN_DELTA < OPT_TARGET_DELTA < 1` |
| `TG_API_ID` / `TG_API_HASH` | *(unset)* | Telegram API credentials. Unset = Signal feed DISABLED. No `TG_*`, classifier or notify setting affects the app while the feed is switched off |
| `TG_CHATS` | *(unset)* | Comma-separated Watched Chat IDs/usernames. Empty = DISABLED (never listens to all chats) |
| `TG_SESSION` | `telegram.session` | Telethon session file; relative paths resolve next to the loaded `.env` |
| `TYPESAFE_API_KEY` | *(unset)* | Jev classifier key (also `TYPESAFE_DEFAULT_MODEL`). Unset = DISABLED |
| `TRADE_ACTION_THRESHOLD` | `0.7` | Min classifier probability for a message to count as a Signal |
| `DESKTOP_NOTIFY` | `1` | macOS toast per Signal (`0` to disable) |

There is no port setting: `IBClient.connect()` discovers it (see Connection below). A leftover `IB_PORT` is ignored with a startup WARNING.

`.env` loading (`load_env()` in `src/ib_config.py`) uses the first file found:

- Running from source: the project root `.env`.
- Installed binary (`./installer.sh`): `~/.config/trade-kit/.env` (honors `XDG_CONFIG_HOME`), which the installer creates as a symlink to the project's `.env`.

Real environment variables always override the file. The activity log shows which file was loaded at startup.

## Architecture

### Module responsibilities

`app.py` (entry point) and `app.tcss` stay at the root; all other modules live in the `src/` package. `app.py` imports them as `from src.<module> import ...`; modules inside `src/` use relative imports (`from .models import ...`).

- **`src/models.py`** — Pure dataclasses and enums: `Account`, `Position`, `Quote`, `Order`, `Opt`, `LogMessage`, `Signal`, `Direction`, `OrderSide`, `OrderType`, `LogLevel`, `OptRight`, `SignalAction`, `SignalFeedStatus`, `TradingMode`. No side effects. `Position` feeds the two P&L columns: `unrealized_pnl_percentage()` measures Unrealized P&L against what the held part cost (`avg_cost × |quantity|`), `realized_pnl_percentage()` measures today's Realized P&L against what the part closed today cost, worked back from today's closing fills (`closed_value − d × (closed_commission + realized_pnl)`, `d` = +1 Long / −1 Short; not `avg_cost`, which IB resets on a same-day re-entry); None with no closing fills or a cost ≤ 0. Both are signed like the P&L, Long or Short.
- **`src/ib_config.py`** — `IBConfig` dataclass (`host`, `client_id`) loaded via `IBConfig.from_env()`. Trade settings (`sl_percent`, `tp_percent`, `budget_percent`, `risk_percent`, `log_level`) are classmethods; `order_type()`, `number_of_strikes()` and `opt_criteria()` are instance methods. Unset or unparsable numbers read as their default (`None` for the percents).
- **`src/ib_client.py`** — `IBClient` wraps `ib_async.IB`. All IB API calls go through here. Set the five callback attributes (`on_log`, `on_account_update`, `on_positions_update`, `on_quote_update`, `on_orders_update`) before calling `connect()`. `update_positions()` (run on every portfolio update, which IB sends after each fill) and `_on_pnl_single()` (so a tick ahead of that update matches the new fills) set `Position.closed_value` / `closed_commission` from `ib.fills()`: today's (local date) closing-side fills on the position's `con_id` (SLD for a Long, BOT for a Short), price × shares × the contract's multiplier, an unreported commission counting as 0; ib_async fetches the day's executions on connect, so `r` keeps them. `_set_exits()` (from `update_positions()` and every order event) sets `Position.stop_prices` / `target_prices` / `trailing_stops` from all of `ib.openTrades()`, whoever placed the order, keeping `_active_legs()` only: `STP`/`STP LMT` stops tightest first, `LMT` targets nearest first; trailing stops are only counted, as ib_async never refreshes `trailStopPrice`.
- **`src/full_width_table.py`** — `FullWidthDataTable`, used by the positions and orders tables: shares the room left over by the content equally between the columns; when they don't fit they keep their natural widths and the table scrolls. Textual has no flexible columns, so it hooks the private `DataTable._update_dimensions()`; `tests/test_full_width_tables.py` guards it across upgrades.
- **`src/opt_utils.py`** — Pure option selection (`rank_option_chain()` returns a `ChainRanking`: the ranked contracts plus a tally of rejections by filter), configured by a frozen `OptCriteria` (built from `.env` by `IBConfig.opt_criteria()`). `reject_reason(op, budget, criteria)` applies the filters and names the first one failed (`quote`, `volume`, `spread`, `oi`, `delta`, `budget`): no bid/ask, volume < 500, spread > 10% *and* > $0.05, OI < 0 (off: 0DTE OI lags), \|delta\| < 0.25, ask × 100 > budget. `rank_opts()` scores the survivors (best first, ties keep chain order) and `best_opt()` returns the top one. Score = greeks 50% (0.75 · delta peaking at `target_delta` and reaching 0 at the floor, 0.25 · gamma / max gamma) + volume 15% (log scale from the volume floor to the busiest strike) + spread 15% (1 − spread% / 10%) + IV 20% (lowest IV / IV; IV ≤ 0 is treated as missing and gets the mean). `num()` sanitizes NaN/None ticker values.
- **`src/telegram_config.py`** — `TelegramConfig.from_env()`; `missing()` returns why the Signal feed can't run (credentials, TypeSafe key, empty `TG_CHATS`) or None.
- **`src/telegram_feed.py`** — `TelegramFeed` wraps Telethon (user account). Set `on_log`, `on_signal`, `on_status` before `start()`; `start()` never raises and ends in a `SignalFeedStatus`. `handle_message()` is the test seam (filters empty / >100-char texts, classifies, reports, notifies). Telethon's own warnings are routed to `on_log` so they don't write to stderr under the TUI. `use_lazy_tasks()` resets the loop's task factory: Textual's `App.run_async()` installs `asyncio.eager_task_factory`, under which Telethon's `connect()` hangs forever and anyio (TypeSafe SDK → httpx2) fails every classification with a cancel-scope `RuntimeError`. Don't wrap the factory instead: anyio only bypasses the stock eager factory, which it detects by identity. `run_test()` never installs that factory, so only the `*_on_textual_loop` unit tests in `tests/test_telegram_feed.py` guard this. Also `login()` / `list_chats()` for the CLI flags.
- **`src/signal_classifier.py`** — `SignalClassifier.classify()` asks Jev for action (open / partial / close / other) and instrument (options / shares); below `TRADE_ACTION_THRESHOLD` counts as other. Raises `ClassificationError` on API failure.
- **`src/notifier.py`** — `DesktopNotifier.notify(signal)` shows a macOS toast via `osascript` (texts passed as argv, not interpolated). Raises `NotificationError`.
- **`app.py`** — `TradingApp(App)` is the Textual entry point. Wires `IBConfig` → `IBClient` → UI callbacks. All async actions use `@work(exclusive=True)`.
- **`app.tcss`** — Textual CSS for the TUI layout.

### Stock order flow

`action_open_long/short` → `ConfirmStockOrderScreen` (symbol, optional quantity, optional STOP PRICE, an EXTENDED HOURS checkbox (off by default), a BUDGET and a RISK line: dollars, N/A or OFF, with the quantity placeholder `auto (risk)` while the Risk is known, `required (no net liq)` while it is on but N/A; an unparsable quantity or stop reaches the client as 0 and is refused) → `IBClient.open_equity_position(symbol, direction, quantity, stop_price, outside_rth)`: refuses when the daily loss limit is reached or can't be checked (`daily_loss_refusal()`), when an opposite-direction position exists in the symbol, or on a quantity or stop price ≤ 0 (a typed stop is first rounded to cents, like the `ORDER_SL_PERCENT` one, so the side check, sizing and target all use the price placed); entry price is ask (long) / bid (short), falling back to last; the stop is the STOP PRICE, else `ORDER_SL_PERCENT` from the entry, else none, and one on the wrong side of the entry (Long: ≥ entry, Short: ≤ entry) is refused with a WARNING, nothing sent; blank quantity = `floor(budget() / entry)`, or with `ORDER_RISK_PERCENT` set the Risk Quantity: `floor(risk() / |entry − stop|)` capped by the tighter of `floor(budget() / entry)` (when `ORDER_BUDGET_PERCENT` is set) and `floor(buying power / entry)` (when known; floors carry a 1e-9 epsilon against float division), logged at INFO (`Risk $1,000.00 (1%) / $2.00 per share = 500 sh[; capped by Budget … | buying power …]`) and refused (nothing sent) with no stop, net liquidation unknown or ≤ 0 (checked before the quote, like the Daily Loss Limit), cash unknown or a Budget ≤ 0 with the Budget percent set (each named as such), a stop too close to the entry to size from, or a result of 0; the target is `entry ± ORDER_TP_R × |entry − stop|` when `ORDER_TP_R` is set and there is a stop, else `ORDER_TP_PERCENT`; an `ORDER_TP_R` target ≤ 0 (a Short with a far stop) is refused with a WARNING, nothing sent; then `_place_bracket()` (shared with options) places the open + SL/TP legs, transmitting only the last leg. Its `stop_price` / `target_price` replace the `ORDER_SL_PERCENT` / `ORDER_TP_PERCENT` legs; option Opens pass neither. With `outside_rth` (EXTENDED HOURS checked) the Open and its Take Profit get `outsideRth=True`; IB takes no MKT orders outside RTH, so the Open is a LMT at the entry price whatever `ORDER_TYPE` says (logged at INFO), and the Stop Loss stays RTH-only on purpose (a stop filled in thin pre/post-market liquidity can land far from its price), so it protects only from the next open.

### Close Half / Close Part flow

`action_close_half` → `ConfirmClosePositionScreen` (`Position.half_quantity()`: half, rounded up) → `IBClient.close_half_position()`. `Shift+1`…`Shift+9` (`action_close_part(tenths)`, `Position.part_quantity()`: `tenths` × 10%, rounded up; heading `CLOSE 30%`) → `close_part_position()`. Both run `_close_part()`, which takes the quantity and the name and key it logs; what follows applies to both. It sends nothing (WARNING) if IB no longer holds the confirmed contract (`con_id`) and quantity, while closing-side orders trade-kit can't manage rest on it (`_refuse_if_outside_legs()`, also used by `close_position()`), or while an Open on it is partly filled; a part that is the whole position (a single share or contract, or e.g. 90% of 5) delegates to `close_position()`; otherwise `_shrink_bracket_legs()` shrinks the active legs (`_active_legs()`: closing-side orders whose Open has filled) to the remaining size, grouped by Bracket (`parentId`, else `ocaGroup`) and newest first (by `permId`), cancelling a Bracket shrunk to 0 and leaving unfilled Opens and their legs alone. Modifies go out on copies with `transmit=True` (IB confirms by updating the resting trade's order). No confirmation within `cancel_timeout`, or a leg filling meanwhile → ERROR, no sale. Then a MKT order for the part (`tif="DAY"`, like Close's: left blank, TWS answers with error 10349). Outside regular trading hours (`_in_rth()`: the contract's `liquidHours` from `reqContractDetailsAsync()`, else 9:30–16:00 New York, Mon–Fri) IB holds a MKT order until the open, so `_closing_order()` makes a stock's Close / Close Half a LMT at the bid (SELL) / ask (BUY), else last, with `outsideRth=True`; it is priced before the SL/TP are cancelled or shrunk, and with no price nothing is touched (WARNING). Options stay MKT (they trade in RTH only). ib_async marks an order Cancelled on any IB error code it doesn't list as a warning, even one IB then fills, so a cancelled Close Half is checked `reject_grace` (5 s) later: only if it is still done and unfilled does an ERROR say the rest is underprotected. IB's messages about orders are logged with their code (`_on_ib_error()`; WARNING, 202 at DEBUG).

### Set SL/TP flow

`action_set_bracket` → `SetBracketScreen`, prefilled per field with the resting price (`resting_bracket_prices()`: tightest stop, nearest target, with a note when Brackets differ), else `Position.bracket_prices()` (`ORDER_SL_PERCENT` / `ORDER_TP_PERCENT` from the entry price) → `IBClient.set_bracket()`; a blank field leaves that leg alone. Sends nothing (WARNING) on the same grounds as break even (position changed, outside orders, partly filled Open), while an active leg is neither `STP` nor `LMT`, or when a new price is on the wrong side of the market (`get_quote()` mid, else the portfolio's market price). Brackets that have every leg asked for are repriced in place, and any size they don't cover gets a new pair. If one lacks a leg (e.g. a lone break-even stop and a target is added), all active legs are cancelled and, once IB confirms with nothing filled, replaced by one pair for the whole position: IB can't add a live order to an OCA group, so the position is briefly unprotected. New pairs (`_place_exit_legs()`) are GTC, share an `ocaGroup` and use `ocaType=2`.

### Set trailing stop flow

`action_set_trailing_stop` (`T`) → `SetTrailScreen` (distance as `%` of price or `$` amount; `%` prefilled with `ORDER_SL_PERCENT`) → `IBClient.set_trailing_stop()`: refuses on the same grounds as Set SL/TP (position changed, outside orders, partly filled Open, an active leg that is not `STP`/`LMT`/`TRAIL`) and sends nothing when the same trail already rests. It replaces the SL: IB can't add a live order to an OCA group, so every active leg is cancelled and, once IB confirms with nothing filled, a `TRAIL` (`trailingPercent` or `auxPrice`) for the whole position is placed with the resting target (if any) in a new GTC OCA group (`ocaType=2`). The position is briefly unprotected. The SL column shows `TRAIL` for it.

### Orders placed outside trade-kit

IB only lets an API client modify or cancel its own orders, plus manual TWS orders when it is client 0 and TWS binds them (negative ids). `IBClient._manageable()` is that rule: `order.clientId == config.client_id and order.orderId != 0`. Closing never touches anything else; `_refuse_if_outside_legs()` snapshots every client's orders (`reqAllOpenOrdersAsync()`) and refuses `x`/`h`/`b`/`t` with a WARNING while a closing-side one it can't manage rests on the position — selling on top of it sells more than is held (IB rejects it for options as naked; for shares the stop left behind reverses the position).

### Signal flow

**Switched off**: `TradingApp.signal_feed_enabled` is `False`, so `compose()` mounts no `signals_panel` and `on_mount` never starts the feed (no connection, classification or toast). The implementation and the `--telegram-*` CLI flags are kept; set it to `True` to bring both back. The flow below is what then runs.

Ported from the `tradeul-feed-reader` repo (trade-kit is now the maintained copy). `on_mount` → `start_signal_feed()` (`@work(group="telegram")`, so it doesn't cancel the IB workers) → `TelegramFeed.start()`. Each new Watched Chat message → `handle_message()` → `Signal` → `TradingApp.on_signal()` (Signals panel, newest first, last 200) + desktop toast; Signals stay out of the activity log, `other` is logged at DEBUG. Signals are information only: they never place or prefill orders. Telethon reconnects on its own; `r` reconnects IB only.

### Connection

`IBClient.connect()` TCP-probes every port in `IB_PORTS` (`src/ib_client.py`: 7497 paper / 7496 live TWS, 4002 paper / 4001 live Gateway) in parallel on every call, so `r` rediscovers. None listening → ERROR listing the ports tried. Paper and live both listening → ERROR, no connection (never guess: the wrong pick trades real money). Otherwise it connects to the first listening port and cross-checks `managedAccounts()`: paper IDs start with `D`; a mismatch with the port's mode disconnects with an ERROR. `client.mode` (`TradingMode`, None while disconnected) drives the MODE badge and clock; a mode switch across reconnects logs a WARNING and resets `daily_pnl` (kept on a same-mode reconnect: a flat account may not stream P&L again until its next trade). TWS and Gateway label net liquidation and cash differently (`NetLiquidationByCurrency` / `CashBalance`, which Gateway prefixes with `$LEDGER-`), so `update_account()` reads both labels, TWS's first, in the `BASE` currency (`NET_LIQUIDATION_TAGS` / `CASH_BALANCE_TAGS`). Tests override `client.ports` with local listening sockets (`Ports` in `tests/conftest.py`).

### Data flow

1. `TradingApp.__init__` creates `IBConfig.from_env()` and `IBClient(config)`, then assigns UI-update methods as callbacks on the client.
2. On mount, `connect_to_ib()` calls `IBClient.connect()`, which registers `ib_async` event handlers (`+=`) and fires callbacks as IB pushes updates.
3. Keyboard actions (e.g., `c` for call, `p` for put) push a modal `ModalScreen` for confirmation, then call the appropriate `IBClient` method in a `@work` thread.

### Options order flow

`action_order_call/put` → `order_option()` (INFO `Looking up the … option chain...`) → `get_opt_chain()` (fetches chain, selects expiration — nearest, or next-after-today when `allow_0dte=False` — filters by moneyness, requests greeks via `genericTickList="100,101,106"`, waits `greeks_wait` (2 s) for population) returns an `OptChain` (`options`, their `tickers`, `live(opt)`, idempotent `release()`). The market data lines **stay open**: they stream the picker's quotes and count against IB's ~100-line limit, so `order_option()` calls `release()` in a `finally` once the picker closes (Enter, Escape or disconnect), and `get_opt_chain()` releases them itself if it fails while waiting. → `IBClient.rank_option_chain()` (refuses with a WARNING while `daily_loss_refusal()` names a reason, or while cash leaves no `budget()` with `ORDER_BUDGET_PERCENT` set; otherwise `opt_utils.rank_option_chain()` filters and ranks, each rejected strike logged at DEBUG, and when none qualifies a WARNING tallies the reasons and no modal opens) → `ContractPickerScreen` (always opens, even with one contract; the expiration heads the table, whose columns are STRIKE BID ASK SPREAD DELTA GAMMA IV VOL (abbreviated, 1000 = 1K) SCORE; rows in ranking order, best selected, order **fixed** at open; every `REFRESH_SECONDS` (0.5 s) it re-reads each row through `OptChain.live()`, flags in yellow a contract that no longer passes `reject_reason()` but keeps it selectable, and shows the quantity and cost of the selected row, `IBClient.option_quantity(mid)`; Up/Down move, Enter dismisses with the contract re-read at its live mid — refused with a note while it has no bid/ask — and Escape with None; it dismisses itself with None when `is_connected()` turns False, and `order_option()` then logs an ERROR) → `open_option_position(option)` (repeats the daily-loss and Budget refusals, sizes from the Budget at `option.mid`, and places the bracket with `transmit=False` on parent/SL until the final leg).

### TUI layout

```
statusbar          ← title + clock/mode
account_bar        ← ACCOUNT | CASH | NET LIQ | BUYING PWR | LOSS LIMIT | DAILY P&L | MODE | STATUS
                     (a value IB didn't send shows --; one WARNING per connection names it)
main_container
  left_col         ← both tables take the panel's whole width (FullWidthDataTable)
    positions_panel  ← DataTable (row cursor; three lines per row, text centered; x/Enter closes, h/space closes half;
                       COST (avg cost × quantity), MKT VALUE; UNREALIZED(%) / REALIZED(%) cells like +150.00 [+30%], each colored by its own sign;
                       SYMBOL colored by market direction (`Position.is_bullish`): light blue for a Long or bought call, lilac for a Short or bought put
                       (a sold put is blue, a sold call lilac); no other cell is colored;
                       REALIZED(%) shows -- with nothing realized today, the amount alone if closed qty unknown;
                       SL / TP from the working orders: first price +N more, TRAIL, or --)
    orders_panel     ← DataTable of OPEN ORDERS, one row per working order (SYMBOL SIDE QTY TYPE PRICE TIF STATUS);
                       a Bracket's orders sit together (Open while working, SL, TP), its legs marked before the symbol
                       with ├ / └ and a ◂ red (SL) or green (TP); a lone order has no marks;
                       IBClient pushes a snapshot of ib.openTrades() on new/open/status events; x/space cancel the selected one;
                       IB streams only this client's orders, so IBClient.refresh_orders() (on connect, then every 3 s)
                       asks for every client's and drops those no longer listed
  right_col
    log_panel        ← activity log, full height, newest first (last 200); title pinned, lines scroll
                       (signals_panel mounts under it only with signal_feed_enabled; see Signal flow)
Footer             ← key binding hints
```

`m` maximizes the positions panel: `TradingApp.positions_maximized` sets the `positions_maximized` class on the Screen, and `app.tcss` hides `orders_panel` and `right_col` under it. Textual's own `Screen.maximize()` isn't used: it puts a nested widget like `positions_panel` above the status and account bars instead of below them. The Footer reads Maximize or Restore: two `m` bindings, and `check_action()` hides the one that doesn't apply, which also passes the key on to the other.

### Keyboard shortcuts

| Key | Action |
| ----- | -------- |
| `c` | Buy call option (opens the symbol modal, then the Contract Picker: Up/Down choose, Enter buys, Escape cancels) |
| `p` | Buy put option (same flow) |
| `l` | Open long stock (opens modal: symbol, quantity, STOP PRICE, EXTENDED HOURS = fill outside RTH, LMT entry, SL RTH-only; blank quantity = sized from the Risk when `ORDER_RISK_PERCENT` is set, else from the budget) |
| `s` | Open short stock (opens modal: symbol, quantity, STOP PRICE, EXTENDED HOURS; blank quantity = sized from the Risk when `ORDER_RISK_PERCENT` is set, else from the budget) |
| `x` / `space` (orders table focused) | Cancel the selected open order (`IBClient.cancel_order()`; refuses orders placed outside trade-kit). Tab alternates between the positions and orders tables only (the log isn't focusable) |
| `x` / `Enter` | Close selected position (cancels its SL/TP first; refuses while SL/TP placed outside trade-kit rest on it; outside RTH a stock closes with an extended-hours LMT at the bid/ask) |
| `h` / `space` | Close Half of the selected position (rounded up; shrinks its SL/TP first) |
| `Shift+1`…`Shift+9` | Close 10%…90% of the selected position (rounded up; shrinks its SL/TP first; same refusals as `h`). U.S. keyboard layout only: bound to the symbols `!@#$%^&*(` (`PARTIAL_KEYS` in `app.py`) |
| `b` | Break-even stop for the selected position: moves its SL to the entry price (or places one if none rests); only while in profit, never lowers a stop (`IBClient.set_break_even_stop()`; refuses while SL/TP placed outside trade-kit rest on it) |
| `t` | Set the selected position's Stop Loss / Take Profit prices (opens modal; `IBClient.set_bracket()`; refuses while SL/TP placed outside trade-kit rest on it) |
| `T` | Replace the selected position's Stop Loss with a trailing stop (opens modal: % or $ distance; keeps the Take Profit; `IBClient.set_trailing_stop()`; refuses while SL/TP placed outside trade-kit rest on it) |
| `m` | Maximize the positions table (orders and log hide; status and account bars stay); `m` again or `Escape` restores |
| `r` | Reconnect to IB |
| `ctrl+c` | Clear activity log |
| `q` | Quit |

## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
