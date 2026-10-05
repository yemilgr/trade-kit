"""Trade-action classifier backed by Jev (TypeSafe's decision model).

Decides whether a chat message announces a trade open, a full close or a
partial close, and whether that trade is on options or on shares. Ported from
tradeul-feed-reader's classifier.py. Jev returns probabilities, not text.

The API key, base URL and model come from TYPESAFE_* env vars (read by the SDK).
"""

from dataclasses import dataclass

from typesafe_sdk import AsyncTypeSafeClient, Choice, TypeSafeError

from .models import SignalAction

TIMEOUT = 30

QUESTIONS = {
    "action": Choice(
        instructions="What trade action does this trading chat message (Spanish or English) announce?",
        criteria={
            "open": "Entering a new position, or adding to one with an entry: "
            '"long $TSLA", "short SPY", "QQQ 744P a 1.1 Grado: C", "Long IBIT a 1.75 Grado: c", "ORCL 145c a 2.55 rollup"',
            "close": "Exiting the whole position: "
            '"cerré", "vendí todo", "fuera de NVDA", "STC all", "sold the rest", "out SPY" '
            '"closed", "all out", "stopped out".',
            "partial_close": "Selling or trimming only part of the position and keeping "
            'the rest: "vendí la mitad", "tomé parciales", "trim", "sold 50%", "Cierro 1/2 HPE 65c a 1.25 lmt"'
            '"took some profits", "scaling out", "runners left".',
            "other": "No trade action: a moved stop, a P&L update, a watchlist or idea "
            "without an actual entry or exit, market commentary, or chat. "
            'e.g. "moved stop", "P&L update", "watchlist", "market commentary", "ORCL 145c a 2.7 desde 2.55", "QCOM a 250 desde 245"',
        },
    ),
    "instrument": Choice(
        instructions="If this message is about a trade, is it on options or on shares?",
        criteria={
            "options": "Strike + C/P (e.g. 140C, 500P), calls, puts, an expiration date, "
            "0DTE, spreads, contracts."
            '"RGTI 17c a 0.45", "SPY 500P", "QQQ 744P a 1.1 Grado: C"',
            "shares": "Stocks, shares, acciones or ETFs, with no options involved (call and put),) "
            '"Long NVDA a 200", "Short SPY", "Long IWM a 150 grado c"',
        },
    ),
}


class ClassificationError(Exception):
    """The classifier call failed (API key, network, timeout, bad response)."""


@dataclass
class Classification:
    """Classifier verdict. `action` is None when the message is not a trade."""

    action: SignalAction | None
    probability: float
    instrument: str | None = None
    instrument_confidence: float | None = None


class SignalClassifier:
    """Classifies chat messages with Jev. The HTTP client is built on first use."""

    def __init__(self, threshold: float):
        self.threshold = threshold
        self._client: AsyncTypeSafeClient | None = None

    async def classify(self, text: str) -> Classification:
        """Classify a message.

        Raises:
            ClassificationError: If the model call fails.
        """
        if self._client is None:
            self._client = AsyncTypeSafeClient(timeout=TIMEOUT)

        try:
            resp = await self._client.system_one(state=text, questions=QUESTIONS)
            action = resp.choices["action"]
            instrument = resp.choices["instrument"]
        except (TypeSafeError, KeyError) as exc:
            raise ClassificationError(str(exc)) from exc

        # Uncertain picks fall back to "other" so they are not reported as Signals.
        probability = round(action.probabilities[action.choice], 4)
        if action.choice == "other" or probability < self.threshold:
            return Classification(action=None, probability=probability)

        return Classification(
            action=SignalAction(action.choice),
            probability=probability,
            instrument=instrument.choice,
            instrument_confidence=round(instrument.confidence, 4),
        )

    async def aclose(self) -> None:
        """Close the underlying HTTP client, if it was created."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
