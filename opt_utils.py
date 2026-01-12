import os
from models import Opt
from typing import List, Optional
from statistics import mean, pstdev
from math import inf, isnan
from dotenv import load_dotenv

# Load environment variables from .env file
# load_dotenv()

MIN_VOLUME = 1000           # Minimum volume threshold
MIN_OI = 1000               # Minimum open interest threshold
MAX_SPREAD_PCT = 0.10       # 10% max spread

W_GREEKS = 0.4              # Weight for Greeks
W_VOL = 0.4                 # Weight for volume
W_IV = 0.2                  # Weight for implied volatility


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
        if op.mid <= 0:
            continue

        spread_pct = (op.ask - op.bid) / op.mid

        if op.volume < MIN_VOLUME:
            continue
        if spread_pct > MAX_SPREAD_PCT:
            continue
        if op.open_interest < MIN_OI:
            continue

        if budget is not None:
            total_cost = op.ask * 100  # 100 shares per contract
            if total_cost > budget:
                continue

        filtered.append(op)

    if not filtered:
        return None

    # 2) Stats for normalization
    max_vol = max(op.volume for op in filtered if isinstance(
        op.volume, (int, float)))
    max_gamma = max(abs(op.gamma)
                    for op in filtered if isinstance(op.gamma, (int, float)))
    max_theta = max(abs(op.theta)
                    for op in filtered if isinstance(op.theta, (int, float)))
    max_vega = max(abs(op.vega)
                   for op in filtered if isinstance(op.vega, (int, float)))

    iv_values = [op.implied_volatility for op in filtered if isinstance(
        op.implied_volatility, float) and not isnan(op.implied_volatility)]
    iv_mean = mean(iv_values)
    iv_std = pstdev(iv_values) if len(iv_values) > 1 else iv_mean * 0.1
    if iv_std == 0:
        iv_std = max(iv_mean * 0.1, 1e-6)

    best_option = None
    best_score = -inf

    # 3) Score each option
    for op in filtered:
        vol = op.volume
        iv = op.implied_volatility or iv_mean
        delta = op.delta
        gamma = op.gamma
        theta = op.theta
        vega = op.vega
        opt_type = op.right

        # Volume score
        vol_score = vol / max_vol if max_vol > 0 else 0.0

        # IV score: closer to mean is better
        iv_diff = abs(iv - iv_mean)
        iv_score = 1 - (iv_diff / (2 * iv_std))
        if iv_score < 0:
            iv_score = 0.0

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

        greeks_score = (0.55 * delta_score) + (0.3 * gamma_score) + \
            (0.1 * vega_score) + (0.05 * theta_score)

        total_score = (
            W_VOL * vol_score +
            W_IV * iv_score +
            W_GREEKS * greeks_score
        )

        if total_score > best_score:
            best_score = total_score
            best_option = op

    return best_option
