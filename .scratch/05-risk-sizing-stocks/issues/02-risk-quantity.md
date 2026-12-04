# 02 — Risk Quantity for blank-quantity stock Opens

Status: resolved
Blocked by: 01

Spec: [../spec.md](../spec.md). Vocabulary: `GLOSSARY.md` → Sizing and risk.

## What to build

- `IBConfig.risk_percent()` reads `ORDER_RISK_PERCENT` (float; ≤ 0 means off).
- `IBClient.risk()` → net liquidation × percent, or None (percent off, net liquidation unknown or ≤ 0).
- In `open_equity_position()`, with Risk on and a blank quantity: `floor(risk / |entry − stop|)`, capped by `floor(Budget / entry)` when `ORDER_BUDGET_PERCENT` is set. Refuse when there is no stop, when net liquidation is unknown or ≤ 0, when cash is unknown with the Budget percent set, and when the result is 0. Log the INFO sizing line, plus the cap when it applies.
- Dialog: a `RISK:` line (dollars / N/A / OFF); the quantity placeholder reads `auto (risk)` when Risk is on.
- Docs: `GLOSSARY.md` (Risk, Risk Quantity, Auto Quantity), `CLAUDE.md` (`ORDER_RISK_PERCENT` row, Stock order flow, `l` / `s` rows), `.env.example`.

Covers user stories 4–8 and 10–13.

## Acceptance criteria

- [x] Every Risk case in the spec's Testing Decisions (seams 1–3) has a test in `tests/test_risk_sizing.py` / `tests/test_ib_config.py`.
- [x] With `ORDER_RISK_PERCENT` unset, every existing stock Open test passes unchanged.
- [x] `uv run pytest` green.

## Comments

**2026-12-04, implementer (Claude agent), branch `risk-sizing-stocks-02`.**

- `IBConfig.risk_percent()`: `ORDER_RISK_PERCENT` read with `_env_number(..., float)`; unset, unparsable, not finite (NaN, inf) or ≤ 0 → None (off), matching 03's `tp_r()`.
- `IBClient.risk()`: net liquidation × percent, None while off or net liquidation is unknown or ≤ 0 (mirrors `budget()`).
- `open_equity_position()`: with Risk on and a blank quantity, before the quote it refuses with a WARNING `Risk can't be computed: net liquidation is unavailable; blocking new LONG open on AAPL` (worded like `daily_loss_refusal()`), and with an ERROR as today when `ORDER_BUDGET_PERCENT` is set and cash is unknown. After the stop is resolved (ticket 01), `_risk_quantity()` sizes `floor(risk / |entry − stop|)` (distance rounded to 4 decimals against float noise), capped by `floor(Budget / entry)` when the Budget percent is set, and logs `Risk $1,000.00 (1%) / $2.00 per share = 500 sh[; capped by Budget $1,000.00 to 5 sh]` at INFO. Refused with a WARNING: no stop (names STOP PRICE and `ORDER_SL_PERCENT`), Risk below one share's distance (names the Risk and the distance), Budget cap of 0 (the existing "cannot afford one share" wording). A typed quantity skips all of it. Risk off → Budget sizing untouched.
- Dialog: `RISK: $1,000 (1%)` / `RISK: N/A (0.5%, no net liq data)` / `RISK: OFF` label (`#stock_risk`) under BUDGET; quantity placeholder `auto (risk)` with Risk on. With Risk on and no Budget percent the BUDGET line reads `OFF (no cap)` instead of `OFF (quantity required)`.
- Docs: `GLOSSARY.md` (Risk, Risk Quantity, Auto Quantity), `CLAUDE.md` (`ORDER_RISK_PERCENT` row incl. the MKT-fill caveat, Stock order flow, `l` / `s` rows, `risk_percent` in the ib_config line), `.env.example` (commented out). After merging 03: one Stock order flow clause for the `ORDER_TP_R` target.
- Tests: `tests/test_risk_sizing.py` +17 (seam 1: Long, Short, `ORDER_SL_PERCENT` stop, no stop, cap applied and logged, under the cap, cap of 0, cash unknown, net liquidation unknown / 0 / negative / no account, Risk below one share, typed quantity, Risk off; seam 2: RISK line on / N/A / OFF with placeholder), `tests/test_ib_config.py` +7 (seam 3). `ORDER_RISK_PERCENT` added to `TRADE_ENV_VARS` in `tests/conftest.py` so a real `.env` can't leak in.
- Departures: the BUDGET line wording change above; the cash-unknown refusal with Risk on stays an ERROR (as Budget sizing logs it today) rather than a WARNING.
- `uv run pytest`: baseline on `7e39cd9` was 289 passed; 314 on the ticket commit (+25); 331 passed, 0 failed after merging `risk-sizing-stocks` at `83b2263` (ticket 03).

**2026-12-04, implementer (Claude agent), branch `risk-sizing-stocks-review`.** Code-review fixes, test-first:

- A typed STOP PRICE is rounded to cents as soon as it is accepted (before the side check, the sizing and the `ORDER_TP_R` target); one that rounds onto the entry is refused by the side check.
- An `ORDER_TP_R` target ≤ 0 (Short, bid 5, stop 8, 2R → −1) refuses the Open with a WARNING, nothing sent.
- The Risk Quantity is also capped by `floor(buying power / entry)` when IB sent buying power; the tighter of Budget and buying power applies and is logged (`; capped by buying power $50,000.00 to 250 sh`); a cap of 0 refuses with `Buying power $0.00 cannot afford one share …`. Buying power unknown → as before.
- A stop distance that rounds to 0 is refused with a WARNING (`stop … is too close to the entry … to size from`) instead of a ZeroDivisionError.
- The Risk Quantity and both caps use `whole_units()` (`math.floor(x / d + 1e-9)`), so $1,000 / $0.10 is 10,000, not 9,999.
- With Risk on, a known Budget ≤ 0 is refused as `the Budget is $0.00 (cash $0.00)`, not as "account cash is unavailable".
- Dialog: quantity placeholder `auto (risk)` only when the Risk is known; `required (no net liq)` while Risk is on but N/A.
- Docs: `CLAUDE.md` (`ORDER_RISK_PERCENT` row, Stock order flow), spec Implementation Decisions.
- Tests: `tests/test_risk_sizing.py` +11 (one existing placeholder expectation changed), `tests/test_take_profit_r.py` +2. `uv run pytest`: baseline 331 passed; 344 passed, 0 failed.
