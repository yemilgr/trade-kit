# Trading TUI - Interactive Brokers Terminal Interface

A simple, safety-focused terminal UI application for Interactive Brokers trading. Built with Textual and ib_async.

## Features

- **Connection Management**: Connect/reconnect to Interactive Brokers TWS or IB Gateway
- **Account Overview**: View cash balance, net liquidation, and buying power
- **Positions**: See all open positions with P&L
- **Market Data**: Subscribe to real-time quotes for any symbol
- **Simple Order Entry**: Place market orders (buy/sell shares only) with confirmation
- **Activity Log**: Track connection events, errors, and order updates

## Prerequisites

1. **Python 3.12+** installed
2. **Interactive Brokers TWS or IB Gateway** running locally
3. **Paper Trading Account** (recommended for initial use)

## Installation

1. Clone or download this repository

2. Install [uv](https://docs.astral.sh/uv/) if you don't have it

3. Install dependencies (creates `.venv/` automatically):

   ```bash
   uv sync
   ```

4. Configure your connection:

   ```bash
   cp .env.example .env
   # Edit .env with your IB connection settings
   ```

## Configuration

Edit `.env` file with your Interactive Brokers settings:

```env
IB_HOST=127.0.0.1
IB_CLIENT_ID=1
```

There is no port setting. On connect (and on every reconnect) the app probes
the standard API ports and uses the one that is open:

| Port | App | Mode |
| ---- | --- | ---- |
| 7497 | TWS | Paper |
| 7496 | TWS | Live |
| 4002 | IB Gateway | Paper |
| 4001 | IB Gateway | Live |

If a paper port and a live port are open at the same time, the app refuses to
connect until you close one. It also disconnects if the account IDs disagree
with the port's mode (paper account IDs start with `D`).

### TWS/Gateway Setup

1. Open TWS or IB Gateway
2. Go to **File → Global Configuration → API → Settings**
3. Enable **"Enable ActiveX and Socket Clients"**
4. Add `127.0.0.1` to **Trusted IP Addresses**
5. Keep the default socket port (see the table above); other ports are not discovered
6. Uncheck **"Read-Only API"** if you want to place orders

## Usage

Run the application:

```bash
uv run app.py
```

### Keyboard Shortcuts

- **Tab**: Navigate between widgets
- **Enter**: Activate buttons/inputs
- **Ctrl+C**: Quit application
- **Arrow keys**: Navigate lists and scroll

### Workflow

1. **Connect**: The app auto-connects on startup. Use "Reconnect" if needed.
2. **View Account**: Account info updates automatically when connected.
3. **Check Positions**: Scroll through your open positions.
4. **Get Quotes**: Enter a symbol (e.g., AAPL) and click "Subscribe" for real-time data.
5. **Open Stock Positions**: `b` opens a long, `s` opens a short.
   - Enter the symbol; leave quantity blank to size the trade from `ORDER_BUDGET_PERCENT`
   - SL/TP brackets follow `ORDER_SL_PERCENT` / `ORDER_TP_PERCENT` (inverted for shorts)
6. **Close Positions**: select a row and press `x` / Enter (its SL/TP are cancelled first).
7. **Set SL/TP**: select a row and press `t` to set or move its stop loss and take profit prices.

## Safety Features

- **Confirmation dialogs**: All orders require explicit confirmation
- **No guessing between paper and live**: Refuses to connect when both are open, and checks the account IDs against the port's mode
- **Read-only first**: View account/positions before trading
- **Input validation**: Ensures valid symbols and quantities

## Project Structure

```
trading_tui/
├── app.py           # Main Textual TUI application
├── app.tcss         # Textual CSS layout
├── src/
│   ├── ib_client.py # Interactive Brokers client wrapper
│   ├── ib_config.py # Configuration loader
│   ├── models.py    # Data models (Account, Position, Quote, etc.)
│   └── opt_utils.py # Option selection scoring
├── pyproject.toml   # Project metadata and dependencies
├── uv.lock          # Locked dependency versions
├── .env.example     # Example environment configuration
└── README.md        # This file
```

## Troubleshooting

**Connection fails:**

- Ensure TWS/IB Gateway is running
- Check TWS/Gateway listens on a default API port (7497/7496 TWS, 4002/4001 Gateway); the activity log lists the ports tried
- Close either the paper or the live session if both are running
- Verify API settings in TWS (socket clients enabled)
- Check firewall settings

**No market data:**

- Ensure you have market data subscriptions in your IB account
- Some symbols require specific data permissions
- Paper trading accounts have limited real-time data

**Orders not working:**

- Verify API is not set to "Read-Only" in TWS
- Ensure you're connected to the correct account (paper vs. live)
- Check account has sufficient buying power

## Limitations

This is a simple educational tool with intentional limitations:

- Market orders only (no limit, stop, etc.)
- Stocks/shares only (no options, futures, forex)
- Single-leg orders only
- No advanced features (algo orders, bracket orders, etc.)
- No backtesting or strategy execution

## License

MIT License - Use at your own risk. This is educational software for paper trading.

## Disclaimer

**This software is for educational purposes only. Trading involves risk. Always test thoroughly with paper trading before considering live trading. The authors assume no responsibility for financial losses.**
