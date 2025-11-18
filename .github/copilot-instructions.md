# Trading TUI - AI Coding Agent Instructions

## Project Overview

A safety-focused terminal UI application for Interactive Brokers paper trading using `textual` and `ib_async`. The architecture prioritizes simplicity and risk mitigation through market-order-only functionality and mandatory confirmations.

## Architecture

### Core Components

- **`app.py`**: Textual-based TUI with reactive widgets and async event handling
- **`ib_client.py`**: Async wrapper around `ib_async` library with callback-based updates
- **`models.py`**: Dataclass-based domain models (Account, Position, Quote, Order, LogMessage)
- **`config.py`**: Environment-based configuration loader with paper trading detection

### Data Flow

1. **Client → UI**: Callbacks (`on_log`, `on_account_update`, etc.) push updates to TUI widgets
2. **UI → Client**: Button presses trigger async client methods via `@work` decorators
3. **IB Events → Client**: `ib_async` event handlers (`accountSummaryEvent`, `positionEvent`) trigger internal updates

## Key Patterns

### Async Architecture
All IB operations use `async`/`await`. TUI button handlers use `@work(exclusive=True)` to prevent concurrent operations:
```python
@work(exclusive=True)
async def connect_to_ib(self):
    success = await self.client.connect()
```

### Callback Pattern
Client uses function callbacks (not signals/events) for UI updates:
```python
self.client.on_log = self.on_log
self.client.on_account_update = self.on_account_update
```

### Safety Constraints
- **Orders**: Market orders only, single-leg, positive quantities
- **Confirmation**: `ConfirmOrderScreen` modal for every trade
- **Validation**: Input sanitization before IB API calls
- **Paper Trading**: Default port 7497 in `.env.example`

## Critical Workflows

### Adding New Order Types
1. Extend `OrderSide` enum in `models.py`
2. Update `IBClient.place_order()` to handle new IB order types
3. Add UI widgets in `app.py` order entry panel
4. Update `ConfirmOrderScreen` to display new parameters

### Adding Market Data Fields
1. Extend `Quote` dataclass in `models.py`
2. Update `IBClient._on_ticker_update()` to extract new fields
3. Modify `on_quote_update()` in `app.py` to display them

## Development Commands

```bash
# Setup
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Run
python app.py

# Before running: Start TWS/IB Gateway with API enabled on port 7497
```

## Common Issues

- **Connection fails**: Check TWS API settings (socket clients enabled, trusted IPs)
- **No market data**: Verify IB account has data subscriptions
- **Textual widgets not updating**: Ensure callbacks are set before `client.connect()`
- **Orders rejected**: Confirm API is not in "Read-Only" mode in TWS

## Testing Notes

- Always use paper trading (port 7497) for development
- Test with liquid symbols (AAPL, SPY) for faster fills
- Check logs panel for detailed error messages from IB API
