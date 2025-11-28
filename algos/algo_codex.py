from typing import List, Optional
from statistics import mean, pstdev
from math import inf

MIN_VOLUME = 500
MIN_OI = 500
MAX_SPREAD_PCT = 0.10
W_VOL = 0.4
W_IV = 0.2
W_GREEKS = 0.4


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


def best_opt(options, budget: Optional[float] = None):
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
        mid = (op['ask'] + op['bid']) / 2

        if mid <= 0:
            continue

        spread_pct = (op['ask'] - op['bid']) / mid

        if op['volume'] < MIN_VOLUME:
            continue
        if spread_pct > MAX_SPREAD_PCT:
            continue
        if op['open_interest'] < MIN_OI:
            continue

        if budget is not None:
            total_cost = op['ask'] * 100  # 100 shares per contract
            if total_cost > budget:
                continue

        filtered.append(op)

    if not filtered:
        return None

    # 2) Stats for normalization
    max_vol   = max(op['volume'] for op in filtered)
    max_gamma = max(abs(op['gamma']) for op in filtered)
    max_theta = max(abs(op['theta']) for op in filtered)

    iv_values = [op['implied_volatility'] for op in filtered]
    iv_mean = mean(iv_values)
    iv_std = pstdev(iv_values) if len(iv_values) > 1 else iv_mean * 0.1
    if iv_std == 0:
        iv_std = max(iv_mean * 0.1, 1e-6)

    best_option = None
    best_score = -inf

    # 3) Score each option
    for op in filtered:
        vol = op['volume']
        iv = op['implied_volatility'] or iv_mean
        delta = op['delta']
        gamma = op['gamma']
        theta = op['theta']
        opt_type = op['type']

        # Volume score
        vol_score = vol / max_vol if max_vol > 0 else 0.0

        # IV score: closer to mean is better
        iv_diff = abs(iv - iv_mean)
        iv_score = 1 - (iv_diff / (2 * iv_std))
        if iv_score < 0:
            iv_score = 0.0

        # Delta target range
        if opt_type == "C":
            delta_min, delta_max = 0.3, 0.6
        else:  # PUT
            delta_min, delta_max = -0.6, -0.3

        delta_score = normalize_in_range(delta, delta_min, delta_max)

        # Gamma score
        if max_gamma > 0:
            gamma_score = abs(gamma) / max_gamma
        else:
            gamma_score = 0.0

        # Theta score: less negative is better
        if max_theta > 0:
            theta_score = 1 - (abs(theta) / max_theta)
        else:
            theta_score = 1.0
        if theta_score < 0:
            theta_score = 0.0

        greeks_score = 0.5 * delta_score + 0.3 * gamma_score + 0.2 * theta_score

        total_score = (
            W_VOL * vol_score +
            W_IV * iv_score +
            W_GREEKS * greeks_score
        )

        if total_score > best_score:
            best_score = total_score
            best_option = op

    return best_option


if __name__ == "__main__":
    # --- EJEMPLO DE USO ---
    # DATASET 3: Joya escondida - Poca liquidez pero alguna opción perfecta
    dataset_2 = {
        'name': '⚠️  Trampa de Liquidez - Meme Stock',
        'description': 'Mucho volumen pero opciones caras con theta brutal. Subyacente: $45',
        'chain': [
            # CALLS
            {
                'type': 'C',
                'strike': 40,  # ITM profundo, cara
                'ask': 7.20,
                'bid': 6.80,
                'volume': 15000,
                'delta': 0.82,
                'gamma': 0.015,
                'theta': -0.35,
                'implied_volatility': 0.55,
                'open_interest': 28000
            },
            {
                'type': 'C',
                'strike': 42,
                'ask': 5.40,
                'bid': 5.00,
                'volume': 12500,
                'delta': 0.71,
                'gamma': 0.022,
                'theta': -0.30,
                'implied_volatility': 0.52,
                'open_interest': 22000
            },
            {
                'type': 'C',
                'strike': 45,  # ATM pero spread malo
                'ask': 3.80,
                'bid': 3.40,
                'volume': 18000,
                'delta': 0.53,
                'gamma': 0.035,
                'theta': -0.25,
                'implied_volatility': 0.58,
                'open_interest': 35000
            },
            {
                'type': 'C',
                'strike': 47,  # Mejor opción - menos volumen pero mejores grecas
                'ask': 2.20,
                'bid': 2.10,
                'volume': 4200,
                'delta': 0.41,
                'gamma': 0.048,
                'theta': -0.14,
                'implied_volatility': 0.60,
                'open_interest': 8500
            },
            {
                'type': 'C',
                'strike': 50,
                'ask': 0.85,
                'bid': 0.75,
                'volume': 8500,
                'delta': 0.24,
                'gamma': 0.041,
                'theta': -0.08,
                'implied_volatility': 0.68,
                'open_interest': 12000
            },
            # PUTS
            {
                'type': 'P',
                'strike': 40,
                'ask': 0.75,
                'bid': 0.65,
                'volume': 6500,
                'delta': -0.18,
                'gamma': 0.015,
                'theta': -0.05,
                'implied_volatility': 0.55,
                'open_interest': 9200
            },
            {
                'type': 'P',
                'strike': 45,
                'ask': 3.70,
                'bid': 3.30,
                'volume': 16000,
                'delta': -0.47,
                'gamma': 0.035,
                'theta': -0.25,
                'implied_volatility': 0.58,
                'open_interest': 32000
            }
        ]
    }
    result = best_opt(dataset_2.get('chain'))
    print("Mejor opción encontrada:", result)