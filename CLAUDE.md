# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A terminal UI application for Interactive Brokers trading, built with [Textual](https://textual.textualize.io/) and [ib_async](https://ib-async.readthedocs.io/). Supports stocks and options (including bracket orders with SL/TP). Optionally reads trade Signals from Telegram chats ([Telethon](https://docs.telethon.dev/) + Jev classifier on TypeSafe). Requires Python 3.12+.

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
|---|---|---|
| `IB_HOST` | `127.0.0.1` | TWS/Gateway host |
| `IB_PORT` | `4002` | 7497=paper TWS, 7496=live TWS, 4002=paper Gateway, 4001=live Gateway |
| `IB_CLIENT_ID` | `1` | IB client ID |
| `LOG_LEVEL` | `INFO` | DEBUG, INFO, WARNING, ERROR |
| `ORDER_TYPE` | `LMT` | MKT or LMT for opens (options and stocks). LMT prices at the ask (long) / bid (short) |
| `SL_PERCENT` | *(unset)* | Stop loss % from entry (e.g. `10` for 10%); below entry for longs, above for shorts |
| `TP_PERCENT` | *(unset)* | Take profit % |
| `BUDGET_PERCENT` | *(unset)* | % of account cash allotted to each open. Sizes options, and stock opens when the quantity field is left blank |
| `DAILY_LOSS_PERCENT` | *(unset)* | Daily loss cap as % of net liquidation. When day P&L loss reaches it, new opens (call/put, long/short stock) are blocked; closes are never blocked. Unset = disabled |
| `NUM_STRIKES` | `20` | Number of strikes to fetch when building an option chain |
| `ALLOW_0DTE` | `true` | Allow same-day (0DTE) options; `false` skips today's expiration and uses the next available one |
| `TG_API_ID` / `TG_API_HASH` | *(unset)* | Telegram API credentials. Unset = Signals panel DISABLED |
| `TG_CHATS` | *(unset)* | Comma-separated Watched Chat IDs/usernames. Empty = DISABLED (never listens to all chats) |
| `TG_SESSION` | `telegram.session` | Telethon session file; relative paths resolve next to the loaded `.env` |
| `TYPESAFE_API_KEY` | *(unset)* | Jev classifier key (also `TYPESAFE_DEFAULT_MODEL`). Unset = DISABLED |
| `TRADE_ACTION_THRESHOLD` | `0.7` | Min classifier probability for a message to count as a Signal |
| `DESKTOP_NOTIFY` | `1` | macOS toast per Signal (`0` to disable) |

Paper trading is detected by port: 4002 or 7497 → `IBConfig.is_paper_trading = True`.

`.env` loading (`load_env()` in `src/ib_config.py`) uses the first file found:

- Running from source: the project root `.env`.
- Installed binary (`./installer.sh`): `~/.config/trade-kit/.env` (honors `XDG_CONFIG_HOME`), which the installer creates as a symlink to the project's `.env`.

Real environment variables always override the file. The activity log shows which file was loaded at startup.

## Architecture

### Module responsibilities

`app.py` (entry point) and `app.tcss` stay at the root; all other modules live in the `src/` package. `app.py` imports them as `from src.<module> import ...`; modules inside `src/` use relative imports (`from .models import ...`).

- **`src/models.py`** — Pure dataclasses and enums: `Account`, `Position`, `Quote`, `Order`, `Opt`, `LogMessage`, `Signal`, `Direction`, `OrderSide`, `OrderType`, `LogLevel`, `OptRight`, `SignalAction`, `SignalFeedStatus`. No side effects.
- **`src/ib_config.py`** — `IBConfig` dataclass loaded via `IBConfig.from_env()`. Trade settings (`sl_percent`, `tp_percent`, `budget_percent`, `log_level`) are classmethods; `order_type()` and `number_of_strikes()` are instance methods.
- **`src/ib_client.py`** — `IBClient` wraps `ib_async.IB`. All IB API calls go through here. Set the five callback attributes (`on_log`, `on_account_update`, `on_positions_update`, `on_quote_update`, `on_order_update`) before calling `connect()`.
- **`src/opt_utils.py`** — `best_opt(options, budget)` selects the highest-scoring option from a chain using a weighted scoring function (greeks 40%, volume 40%, IV 20%). Filters on minimum volume (500), open interest (500), and max spread (10%).
- **`src/telegram_config.py`** — `TelegramConfig.from_env()`; `missing()` returns why the Signal feed can't run (credentials, TypeSafe key, empty `TG_CHATS`) or None.
- **`src/telegram_feed.py`** — `TelegramFeed` wraps Telethon (user account). Set `on_log`, `on_signal`, `on_status` before `start()`; `start()` never raises and ends in a `SignalFeedStatus`. `handle_message()` is the test seam (filters empty / >100-char texts, classifies, reports, notifies). Telethon's own warnings are routed to `on_log` so they don't write to stderr under the TUI. `use_lazy_tasks()` resets the loop's task factory: Textual's `App.run_async()` installs `asyncio.eager_task_factory`, under which Telethon's `connect()` hangs forever and anyio (TypeSafe SDK → httpx2) fails every classification with a cancel-scope `RuntimeError`. Don't wrap the factory instead: anyio only bypasses the stock eager factory, which it detects by identity. `run_test()` never installs that factory, so only the `*_on_textual_loop` unit tests in `tests/test_telegram_feed.py` guard this. Also `login()` / `list_chats()` for the CLI flags.
- **`src/signal_classifier.py`** — `SignalClassifier.classify()` asks Jev for action (open / partial_close / close / other) and instrument (options / shares); below `TRADE_ACTION_THRESHOLD` counts as other. Raises `ClassificationError` on API failure.
- **`src/notifier.py`** — `DesktopNotifier.notify(signal)` shows a macOS toast via `osascript` (texts passed as argv, not interpolated). Raises `NotificationError`.
- **`app.py`** — `TradingApp(App)` is the Textual entry point. Wires `IBConfig` → `IBClient` → UI callbacks. All async actions use `@work(exclusive=True)`.
- **`app.tcss`** — Textual CSS for the TUI layout.

### Stock order flow

`action_open_long/short` → `ConfirmStockOrderScreen` (symbol, optional quantity) → `IBClient.open_stock()`: refuses when the daily loss limit is reached or an opposite-direction position exists in the symbol; entry price is ask (long) / bid (short), falling back to last; blank quantity = `floor(budget() / entry)`; then `_place_bracket()` (shared with options) places the open + SL/TP legs, transmitting only the last leg.

### Signal flow

Ported from the `tradeul-feed-reader` repo (trade-kit is now the maintained copy). `on_mount` → `start_signal_feed()` (`@work(group="telegram")`, so it doesn't cancel the IB workers) → `TelegramFeed.start()`. Each new Watched Chat message → `handle_message()` → `Signal` → `TradingApp.on_signal()` (Signals panel, newest first, last 200) + activity log (INFO; `other` at DEBUG) + desktop toast. Signals are information only: they never place or prefill orders. Telethon reconnects on its own; `r` reconnects IB only.

### Data flow

1. `TradingApp.__init__` creates `IBConfig.from_env()` and `IBClient(config)`, then assigns UI-update methods as callbacks on the client.
2. On mount, `connect_to_ib()` calls `IBClient.connect()`, which registers `ib_async` event handlers (`+=`) and fires callbacks as IB pushes updates.
3. Keyboard actions (e.g., `c` for call, `p` for put) push a modal `ModalScreen` for confirmation, then call the appropriate `IBClient` method in a `@work` thread.

### Options order flow

`action_order_call/put` → `get_opt_chain()` (fetches chain, selects expiration — nearest, or next-after-today when `allow_0dte=False` — filters by moneyness, requests greeks via `genericTickList="100,101,106"`, waits 2 s for population) → `place_opt_order()` → `best_opt()` selects contract → bracket order placed with `transmit=False` on parent/SL until the final leg.

### TUI layout

```
statusbar          ← title + clock/mode
account_bar        ← ACCOUNT | CASH | NET LIQ | BUYING PWR | MODE | STATUS
main_container
  left_col
    positions_panel  ← DataTable (row cursor; x/Enter closes selected position)
    orders_panel     ← DataTable (append-only order activity log)
  right_col
    log_panel        ← scrollable activity log (last 40 of 1000 messages)
    signals_panel    ← Telegram Signals, newest first; title shows SignalFeedStatus
Footer             ← key binding hints
```

### Keyboard shortcuts

| Key | Action |
|-----|--------|
| `c` | Buy call option (opens modal) |
| `p` | Buy put option (opens modal) |
| `b` | Open long stock (opens modal; blank quantity = sized from budget) |
| `s` | Open short stock (opens modal; blank quantity = sized from budget) |
| `x` / `Enter` | Close selected position (cancels its SL/TP first) |
| `r` | Reconnect to IB |
| `l` | Clear activity log |
| `q` | Quit |

## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `CONTEXT.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
