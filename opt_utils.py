from models import Opt
from typing import List, Optional
from statistics import mean
from math import inf, isnan

# Load environment variables from .env file
# load_dotenv()

MIN_VOLUME = 500  # Minimum volume threshold
MIN_OI = 500  # Minimum open interest threshold
MAX_SPREAD_PCT = 0.10  # 10% max spread

W_GREEKS = 0.4  # Weight for Greeks
W_VOL = 0.4  # Weight for volume
W_IV = 0.2  # Weight for implied volatility


def _num(value, default: float = 0.0) -> float:
    """Return a valid float, or `default` if value is None / NaN / non-numeric.

    IB (via ib_async) returns NaN for fields it has no data for. NaN is a float
    that silently breaks comparisons (``nan < x`` is False) and max(), so every
    number coming off a ticker must be sanitized before use.
    """
    if isinstance(value, (int, float)) and not isnan(value):
        return float(value)
    return default


def normalize_in_range(value, min_value: float, max_value: float) -> float:
    """Score 0–1, best in the middle of [min_val, max_val]."""
    range_val = max_value - min_value
    if range_val <= 0:
        return 0.0

    if value < min_value or value > max_value:
        dist_out = min(abs(value - min_value), abs(value - max_value))
        score = 1 - (dist_out / range_val)
        return max(score, 0.0)

    center = (min_value + max_value) / 2
    dist_center = abs(value - center)
    score = 1 - (dist_center / (range_val / 2))
    return max(score, 0.0)


def best_opt(options: List[Opt], budget: Optional[float] = None) -> Opt | None:
    """
    options: list of Opt, each with:
        right: "CALL" or "PUT"
        strike, bid, ask, volume, open_interest,
        iv, delta, gamma, theta, vega, expirationDate

    returns: the dict of the best option, or None
    """

    filtered = []

    # 1) Liquidity & quality filter
    for op in options:
        if op.mid <= 0:  # also covers NaN bid/ask (Opt.mid returns 0 then)
            continue

        # NaN-safe: missing volume/OI is treated as 0 so it fails the threshold
        # (a contract whose liquidity we can't verify must not pass).
        volume = _num(op.volume)
        open_interest = _num(op.open_interest)

        spread_pct = (op.ask - op.bid) / op.mid

        if volume < MIN_VOLUME:
            continue
        if spread_pct > MAX_SPREAD_PCT:
            continue
        if open_interest < MIN_OI:
            continue

        if budget is not None:
            total_cost = op.ask * 100  # 100 shares per contract
            if total_cost > budget:
                continue

        filtered.append(op)

    if not filtered:
        return None

    # 2) Stats for normalization (all NaN-safe via _num)
    max_vol = max(_num(op.volume) for op in filtered)
    max_gamma = max(abs(_num(op.gamma)) for op in filtered)
    max_theta = max(abs(_num(op.theta)) for op in filtered)
    max_vega = max(abs(_num(op.vega)) for op in filtered)

    # IV stats over valid values only. iv_min/iv_max drive the score (lower IV is
    # cheaper for a long buyer); iv_mean is the neutral fallback for missing IV.
    iv_values = [
        op.implied_volatility
        for op in filtered
        if isinstance(op.implied_volatility, (int, float))
        and not isnan(op.implied_volatility)
    ]
    iv_mean = mean(iv_values) if iv_values else 0.0
    iv_min = min(iv_values) if iv_values else 0.0
    iv_max = max(iv_values) if iv_values else 0.0

    best_option = None
    best_score = -inf

    # 3) Score each option
    for op in filtered:
        # Sanitize every numeric off the ticker; missing IV -> neutral mean so it
        # is neither rewarded nor penalized by the IV score below.
        vol = _num(op.volume)
        iv = _num(op.implied_volatility, iv_mean)
        delta = _num(op.delta)
        gamma = _num(op.gamma)
        theta = _num(op.theta)
        vega = _num(op.vega)
        opt_type = op.right

        # Volume score
        vol_score = vol / max_vol if max_vol > 0 else 0.0

        # IV score: lower IV is better (cheaper) for a long buyer.
        if iv_max > iv_min:
            iv_score = 1 - (iv - iv_min) / (iv_max - iv_min)
            iv_score = min(max(iv_score, 0.0), 1.0)
        else:
            iv_score = 0.5  # no dispersion -> neutral

        # Delta target range
        if opt_type == "C":  # CALL
            delta_min, delta_max = 0.3, 0.6
        else:  # PUT
            delta_min, delta_max = -0.6, -0.3

        # Delta score
        delta_score = normalize_in_range(delta, delta_min, delta_max)

        # Gamma score
        gamma_score = abs(gamma) / max_gamma if max_gamma > 0 else 0.0

        # Theta score: less negative is better
        theta_score = 1 - abs(theta) / max_theta if max_theta > 0 else 1.0
        if theta_score < 0:
            theta_score = 0.0

        # Vega score: higher vega is better (more sensitivity to volatility)
        vega_score = abs(vega) / max_vega if max_vega > 0 else 0.0

        greeks_score = (
            (0.55 * delta_score)
            + (0.3 * gamma_score)
            + (0.1 * vega_score)
            + (0.05 * theta_score)
        )

        total_score = W_VOL * vol_score + W_IV * iv_score + W_GREEKS * greeks_score

        if total_score > best_score:
            best_score = total_score
            best_option = op

    return best_option
