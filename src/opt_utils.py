"""Option contract selection for intraday 0DTE/1DTE directional buying.

`rank_opts()` filters a same-expiry chain on liquidity, spread, delta and budget,
then scores the survivors; `best_opt()` returns the top one. `reject_reason()`
explains why a contract was filtered out.
"""

from collections import Counter
from dataclasses import dataclass
from math import isnan, log
from statistics import mean

from .models import Opt

CONTRACT_MULTIPLIER = 100  # Shares per equity option contract


@dataclass(frozen=True)
class OptCriteria:
    """Filters and score weights for option selection (long calls/puts)."""

    min_volume: int = 500  # Raise to ~1000 for index 0DTE
    # 0DTE: open interest is reported from the prior close and lags the session,
    # so liquid same-day strikes can show ~0 OI. Rely on volume instead.
    min_oi: float = 0
    max_spread_pct: float = 0.10  # Max spread as a fraction of mid...
    # ...unless the absolute spread is tight (cheap options: one tick is a large
    # % even when the real cost is a couple of cents).
    max_spread_abs: float = 0.05
    min_abs_delta: float = 0.25  # Reject far-OTM lottery tickets
    target_delta: float = 0.40  # |delta| that scores best; 0 at min_abs_delta

    w_greeks: float = 0.5  # Delta is the directional bet -> dominates
    w_vol: float = 0.15  # The hard filter already enforces a liquidity floor
    w_spread: float = 0.15  # Paid on entry (LMT at the ask) and again on exit
    w_iv: float = 0.2  # Lower IV is cheaper for a long buyer

    def __post_init__(self):
        if not 0 <= self.min_abs_delta < self.target_delta <= 1:
            raise ValueError(
                f"Need 0 <= min_abs_delta < target_delta <= 1, got "
                f"{self.min_abs_delta} / {self.target_delta}"
            )

    @property
    def delta_tolerance(self) -> float:
        """Distance from target_delta at which the delta score reaches 0."""
        return self.target_delta - self.min_abs_delta


DEFAULT_CRITERIA = OptCriteria()


def best_opt(
    options: list[Opt],
    budget: float | None = None,
    criteria: OptCriteria = DEFAULT_CRITERIA,
) -> Opt | None:
    """Return the highest-scoring option that passes the filters, or None."""
    ranked = rank_opts(options, budget, criteria)
    return ranked[0][0] if ranked else None


def reject_reason(
    op: Opt, budget: float | None = None, criteria: OptCriteria = DEFAULT_CRITERIA
) -> str | None:
    """Why `op` fails the filters, or None if it passes.

    The reason starts with the filter's name (quote, volume, spread, oi, delta,
    budget), so callers can tally rejections by its first word.
    """
    if op.mid <= 0:  # Also covers NaN / -1 bid or ask (Opt.mid returns 0 then)
        return "quote missing"

    # Missing volume/OI counts as 0 so it fails the threshold (a contract whose
    # liquidity we can't verify must not pass).
    volume = num(op.volume)
    if volume < criteria.min_volume:
        return f"volume {volume:.0f} < {criteria.min_volume}"

    # Reject only when the spread is wide in BOTH % and absolute terms, so a
    # sub-$1 option with a 1-2 cent spread isn't rejected just on percentage.
    spread_pct = op.spread / op.mid
    if spread_pct > criteria.max_spread_pct and op.spread > criteria.max_spread_abs:
        return f"spread {spread_pct:.0%} / ${op.spread:.2f}"

    open_interest = num(op.open_interest)
    if open_interest < criteria.min_oi:
        return f"oi {open_interest:.0f} < {criteria.min_oi:.0f}"

    # Missing delta counts as 0: we can't confirm it clears the floor. abs()
    # makes this work for calls (+) and puts (-).
    abs_delta = abs(num(op.delta))
    if abs_delta < criteria.min_abs_delta:
        return f"delta {abs_delta:.2f} < {criteria.min_abs_delta:.2f}"

    if budget is not None:
        cost = op.ask * CONTRACT_MULTIPLIER
        if cost > budget:
            return f"budget ${cost:,.0f} > ${budget:,.0f}"

    return None


def rank_opts(
    options: list[Opt],
    budget: float | None = None,
    criteria: OptCriteria = DEFAULT_CRITERIA,
) -> list[tuple[Opt, float]]:
    """Options that pass the filters with their score (0-1), best first.

    Ties keep the chain's order (nearest strike first).
    """
    eligible = [op for op in options if reject_reason(op, budget, criteria) is None]
    if not eligible:
        return []

    # Volume is scored on a log scale anchored at the liquidity floor: 0 at the
    # floor, 1 at the busiest strike, so one strike with 10x the volume doesn't
    # flatten the rest to ~0.
    vol_floor = max(criteria.min_volume, 1)
    max_vol = max(max(num(op.volume), vol_floor) for op in eligible)
    max_gamma = max(abs(num(op.gamma)) for op in eligible)

    # IV <= 0 means IB had no value. Missing IV gets the mean, so it is neither
    # rewarded nor penalized.
    iv_values = [num(op.implied_volatility) for op in eligible]
    iv_values = [iv for iv in iv_values if iv > 0]
    iv_min = min(iv_values) if iv_values else 0.0
    iv_mean = mean(iv_values) if iv_values else 0.0

    def score(op: Opt) -> float:
        vol = max(num(op.volume), vol_floor)
        vol_score = (
            log(vol / vol_floor) / log(max_vol / vol_floor)
            if max_vol > vol_floor
            else 1.0
        )

        # Absolute, not relative to the chain: 1% -> 0.9, 5% -> 0.5, >= cap -> 0.
        spread_pct = op.spread / op.mid
        spread_score = _clip(1 - spread_pct / criteria.max_spread_pct)

        # Ratio to the cheapest IV: a 0.1 pt IV difference barely moves it.
        iv = num(op.implied_volatility)
        iv = iv if iv > 0 else iv_mean
        iv_score = iv_min / iv if iv > 0 else 1.0

        # Peaks at target_delta and falls linearly to 0 at the min_abs_delta
        # floor, with the same slope on the ITM side.
        delta_gap = abs(abs(num(op.delta)) - criteria.target_delta)
        delta_score = _clip(1 - delta_gap / criteria.delta_tolerance)
        gamma_score = abs(num(op.gamma)) / max_gamma if max_gamma > 0 else 0.0

        # Greeks score: only delta + gamma. Theta and vega are dropped for
        # 0DTE/1DTE strike selection -- across same-expiry strikes both just
        # track ATM-ness (already captured by delta/gamma), and vega ~ 0 near
        # expiry. Penalizing theta would wrongly push away from ATM.
        greeks_score = 0.75 * delta_score + 0.25 * gamma_score

        return (
            criteria.w_greeks * greeks_score
            + criteria.w_vol * vol_score
            + criteria.w_spread * spread_score
            + criteria.w_iv * iv_score
        )

    ranked = [(op, score(op)) for op in eligible]
    ranked.sort(key=lambda pair: pair[1], reverse=True)  # Stable: ties keep order
    return ranked


@dataclass(frozen=True)
class ChainRanking:
    """A chain ranked for the contract picker.

    `ranked`: eligible contracts with their score, best first. `rejected`:
    how many strikes each filter (by name) turned away.
    """

    ranked: list[tuple[Opt, float]]
    rejected: Counter


def rank_option_chain(
    options: list[Opt],
    budget: float | None = None,
    criteria: OptCriteria = DEFAULT_CRITERIA,
) -> ChainRanking:
    """Filter and score `options`, tallying why the others were rejected."""
    rejected: Counter = Counter()
    for op in options:
        reason = reject_reason(op, budget, criteria)
        if reason:
            rejected[reason.split(" ", 1)[0]] += 1
    return ChainRanking(rank_opts(options, budget, criteria), rejected)


def num(value, default: float = 0.0) -> float:
    """Return a valid float, or `default` if value is None / NaN / non-numeric.

    IB (via ib_async) returns NaN for fields it has no data for. NaN is a float
    that silently breaks comparisons (``nan < x`` is False) and max(), so every
    number coming off a ticker must be sanitized before use.
    """
    if isinstance(value, (int, float)) and not isnan(value):
        return float(value)
    return default


def _clip(value: float) -> float:
    return min(max(value, 0.0), 1.0)
