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

**Close**:
An action that flattens an existing position, whatever its direction, cancelling its Bracket first. Never adds risk.
_Avoid_: Sell, exit

**Close Half**:
An action that closes half of an existing position, rounded up, after shrinking its Brackets to the size that remains (newest Bracket first). A single share or contract has no half, so it closes fully, exactly like a Close. Never adds risk.
_Avoid_: Partial close (_partial_ is a Signal Action), scale out

### Sizing and risk

**Budget**:
The cash allotted to a single Open, a fixed percentage of the account's current cash balance. Recomputed for every Open; there is no per-session pool.
_Avoid_: Session budget, allocation

**Auto Quantity**:
The quantity derived from the Budget when the trader leaves quantity blank: as many whole shares or contracts as the Budget can pay for at the entry price.

**Bracket**:
An Open bundled with its protective Stop Loss and/or Take Profit, which sit on the opposite side of the position (above the entry for a Short's stop, below it for a Long's).
_Avoid_: OCO, attached orders

**Daily Loss Limit**:
The day's loss threshold, as a percentage of net liquidation, beyond which Opens (long or short) are refused. Closes are never refused.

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
