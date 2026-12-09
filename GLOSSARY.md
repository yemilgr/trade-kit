# Trade Kit

A terminal trading desk for a single Interactive Brokers account: opening and closing stock and option positions under fixed risk rules.

## Language

### Positions

**Open Long**:
Opening a position that profits when the price rises (buying shares or contracts that are not held).
_Avoid_: Buy (ambiguous with covering a short)

**Open Short**:
Opening a position that profits when the price falls, by selling shares that are not held.
_Avoid_: Buy short, sell (ambiguous with closing a long)

**Open**:
Any Open Long or Open Short; an action that adds new risk to the account. An Open may add to a position in the same direction but never reduces or reverses an opposite one.
_Avoid_: Buy, entry order

**Contract Picker**:
The modal shown by `c` / `p` after the symbol: the option contracts that pass the filters, best Score first and preselected, with live bid / ask / mid, delta, gamma and IV. Its order is fixed when it opens; only the numbers refresh. Enter buys the selected contract at its live mid, Escape cancels. It owns the chain's market data lines and cancels them when it closes.
_Avoid_: Option chooser, confirmation dialog

**Close**:
An action that flattens an existing position, whatever its direction, cancelling its Bracket first. Never adds risk.
_Avoid_: Sell, exit

**Close Part**:
An action that closes 10% to 90% of an existing position, rounded up, after shrinking its Brackets to the size that remains (newest Bracket first). When the part rounds up to the whole position, it closes fully, exactly like a Close. Never adds risk.
_Avoid_: Partial close (_partial_ is a Signal Action), scale out

**Close Half**:
The Close Part of 50%. A single share or contract has no half, so it closes fully.

### P&L

**Unrealized P&L**:
The profit or loss on the part of a position still held, valued at the current market price. As a percentage, it is measured against what that held part cost.
_Avoid_: Open P&L (_Open_ is an action that adds risk)

**Realized P&L**:
The profit or loss locked in today by closing part of a position (for example with a Close Half), net of commissions. It starts from zero each trading day, so it never carries results from earlier days. As a percentage, it is measured against what the part closed today cost.
_Avoid_: Closed P&L, booked P&L

**Total P&L**:
A position's Realized P&L plus its Unrealized P&L.

### Sizing and risk

**Budget**:
The cash allotted to a single Open, a fixed percentage of the account's current cash balance. Recomputed for every Open; there is no per-session pool. While cash is unknown there is no Budget, and an Open that needs one (an option Open, or a stock Open with a blank quantity) is refused.
_Avoid_: Session budget, allocation

**Auto Quantity**:
The quantity trade-kit works out when the trader leaves quantity blank: the Risk Quantity for a stock Open while a Risk is set, otherwise as many whole shares or contracts as the Budget can pay for at the entry price.

**Risk**:
What a single stock Open may lose if its Stop Loss is hit, a fixed percentage of net liquidation. Recomputed for every Open. While net liquidation is unknown or ≤ 0 there is no Risk, and an Open it would size is refused. Slippage and commissions are not counted.
_Avoid_: R-unit, position risk

**Risk Quantity**:
The quantity derived from the Risk: as many whole shares as the Risk can pay for at the distance between the entry price and the stop, capped by what the Budget can pay for when a Budget is set. Needs a stop; without one the Open is refused.

**Bracket**:
An Open bundled with its protective Stop Loss and/or Take Profit, which sit on the opposite side of the position (above the entry for a Short's stop, below it for a Long's). A Stop Loss and Take Profit set on a position already held are its Bracket too. Setting or moving them never adds risk to the position's size, and a blank price leaves that leg as it is.
_Avoid_: OCO, attached orders

**Break-Even Stop**:
The Stop Loss moved to the position's entry price (average cost per share), so a position in profit can no longer close at a loss. Never lowers a stop already at or beyond entry; places a new one when none rests. Never adds risk.
_Avoid_: Trailing stop

**Daily Loss Limit**:
The day's loss threshold, as a percentage of net liquidation, beyond which Opens (long or short) are refused. Opens are also refused while the limit can't be checked (net liquidation unknown or ≤ 0). Closes are never refused.

### Signals

**Signal**:
A message from a watched Telegram chat that the classifier recognised as someone else announcing a trade. A Signal is information only: it never places, sizes or closes anything in the account.
_Avoid_: Alert, call (ambiguous with call options), trade

**Signal Action**:
What a Signal announces: _open_, _partial_ or _close_. These describe the announcer's trade, not the trader's own Open or Close.
_Avoid_: Open, Close (reserved for the trader's own actions)

**Watched Chat**:
A Telegram group or channel whose new messages are read and classified for Signals.
_Avoid_: Feed, source
