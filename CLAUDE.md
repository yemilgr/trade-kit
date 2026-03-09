# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A terminal UI application for Interactive Brokers trading, built with [Textual](https://textual.textualize.io/) and [ib_async](https://ib-async.readthedocs.io/). Supports stocks and options (including bracket orders with SL/TP).

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your IB connection settings
```

Run the app:
```bash
python app.py
```

## Environment Configuration (`.env`)

| Variable | Default | Description |
|---|---|---|
| `IB_HOST` | `127.0.0.1` | TWS/Gateway host |
| `IB_PORT` | `4002` | 7497=paper TWS, 7496=live TWS, 4002=paper Gateway, 4001=live Gateway |
| `IB_CLIENT_ID` | `1` | IB client ID |
| `LOG_LEVEL` | `INFO` | DEBUG, INFO, WARNING, ERROR |
| `ORDER_TYPE` | `LMT` | MKT or LMT |
| `SL_PERCENT` | *(unset)* | Stop loss % (e.g. `10` for 10%) |
| `TP_PERCENT` | *(unset)* | Take profit % |
| `BUDGET_PERCENT` | *(unset)* | % of account to allocate per trade |

## Architecture

The codebase has three committed modules and relies on `app.py` and `opt_utils.py` which are in-progress (WIP commits):

- **`models.py`** — Pure dataclasses and enums: `Account`, `Position`, `Quote`, `Order`, `Opt`, `LogMessage`, `OrderSide`, `OrderType`, `LogLevel`
- **`ib_config.py`** — `IBConfig` dataclass that loads from env vars. Also exposes `sl_percent()`, `tp_percent()`, `budget_percent()`, `order_type()`, `log_level()` as classmethods
- **`ib_client.py`** — `IBClient` wraps `ib_async.IB`. All IB interaction goes through this class. Uses a callback pattern: set `on_log`, `on_account_update`, `on_positions_update`, `on_quote_update`, `on_order_update` before connecting
- **`opt_utils.py`** *(not yet committed)* — Referenced by `ib_client.py` for `best_opt()` helper that selects the most appropriate option from a chain given a budget
- **`app.py`** *(not yet committed)* — Textual TUI application entry point

### Key design patterns

- All IB calls are `async`; `ib_async` uses an internal event loop
- `IBClient` registers ib_async event handlers (`+=`) in `connect()` that fire callbacks to the UI layer
- Options flow: `get_opt_chain()` fetches chain → filters by moneyness → requests market data with greeks (`genericTickList="100,101,106"`) → returns `List[Opt]`; then `place_opt_order()` selects best option via `best_opt()` and places a bracket order (main + optional SL + optional TP) with `transmit=False` on legs until the final order
- Paper trading is detected by port number: 4002 = paper Gateway
