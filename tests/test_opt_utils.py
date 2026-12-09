"""Choosing an option contract from a chain (src/opt_utils.py)."""

import math

import pytest

from conftest import make_opt
from src.opt_utils import (
    OptCriteria,
    best_opt,
    rank_option_chain,
    rank_opts,
    reject_reason,
)


def score_of(**overrides) -> float:
    """Score of a lone contract: volume, gamma and IV are then all at their max."""
    [(_, score)] = rank_opts([make_opt(**overrides)])
    return score


def scores_by_symbol(*options) -> dict[str, float]:
    return {op.local_symbol: score for op, score in rank_opts(list(options))}


# Filters


@pytest.mark.parametrize(
    "overrides, reason",
    [
        (dict(bid=math.nan, ask=math.nan), "quote"),
        (dict(bid=-1.0, ask=-1.0), "quote"),
        (dict(volume=499), "volume"),
        (dict(volume=math.nan), "volume"),
        (dict(bid=1.00, ask=1.20), "spread"),  # 18% and $0.20 wide
        (dict(delta=0.24), "delta"),
        (dict(delta=-0.24, right="P"), "delta"),
        (dict(delta=math.nan), "delta"),
    ],
)
def test_contract_failing_a_filter_is_rejected(overrides, reason):
    option = make_opt(**overrides)

    assert reject_reason(option).split()[0] == reason
    assert best_opt([option]) is None


def test_liquid_call_and_put_pass_the_filters():
    assert reject_reason(make_opt()) is None
    assert reject_reason(make_opt(right="P", delta=-0.40)) is None


def test_cheap_option_with_a_wide_percent_but_tight_dollar_spread_passes():
    # $0.04 spread on a $0.12 mid is 33%, but only a few cents in real cost.
    assert reject_reason(make_opt(bid=0.10, ask=0.14)) is None


def test_contract_costing_more_than_the_budget_is_rejected():
    option = make_opt(ask=1.04)  # $104 per contract

    assert reject_reason(option, budget=104) is None
    assert reject_reason(option, budget=103).split()[0] == "budget"
    assert best_opt([option], budget=103) is None


def test_nothing_to_choose_from_returns_none():
    assert best_opt([]) is None
    assert rank_opts([]) == []


# Delta score


def test_delta_score_has_no_jump_at_the_old_range_edge():
    # Regression: 0.50 used to score 0 and 0.501 score 0.99.
    assert score_of(delta=0.50) == pytest.approx(score_of(delta=0.501), abs=0.01)
    assert score_of(delta=0.45) > score_of(delta=0.55)


def test_delta_score_peaks_at_the_target_and_falls_off_on_both_sides():
    otm_side = [score_of(delta=d) for d in (0.30, 0.35, 0.40)]
    itm_side = [score_of(delta=d) for d in (0.40, 0.45, 0.50)]

    assert otm_side[0] < otm_side[1] < otm_side[2]
    assert itm_side[0] > itm_side[1] > itm_side[2]


def test_puts_score_like_calls_of_the_same_absolute_delta():
    assert score_of(right="P", delta=-0.40) == pytest.approx(score_of(delta=0.40))
    assert score_of(right="P", delta=-0.33) == pytest.approx(score_of(delta=0.33))


# Implied volatility


def test_iv_reported_as_zero_does_not_win_on_iv():
    # Regression: IV 0 (missing) became the "cheapest" IV and scored best.
    cheap = make_opt(local_symbol="CHEAP", implied_volatility=0.25)
    pricey = make_opt(local_symbol="PRICEY", implied_volatility=0.30)
    missing = make_opt(local_symbol="MISSING", implied_volatility=0.0)

    assert best_opt([missing, cheap, pricey]) is cheap


def test_near_identical_ivs_barely_move_the_score():
    # Regression: min-max scaling gave 25.0% vs 25.1% the whole IV weight (0.2).
    scores = scores_by_symbol(
        make_opt(local_symbol="A", implied_volatility=0.250),
        make_opt(local_symbol="B", implied_volatility=0.251),
    )

    assert scores["A"] - scores["B"] < 0.01


# Spread and volume


def test_tighter_spread_wins_when_all_else_is_equal():
    wide = make_opt(local_symbol="WIDE", bid=1.00, ask=1.08)
    tight = make_opt(local_symbol="TIGHT", bid=1.02, ask=1.04)

    assert best_opt([wide, tight]) is tight


def test_volume_is_scored_on_a_log_scale_from_the_liquidity_floor():
    scores = scores_by_symbol(
        make_opt(local_symbol="BUSY", volume=50_000),
        make_opt(local_symbol="QUIET", volume=5_000),
    )

    # log(5000/500) / log(50000/500) = 0.5 of the volume weight (0.15), where a
    # linear scale would have given QUIET only 0.1 of it.
    assert scores["BUSY"] - scores["QUIET"] == pytest.approx(0.15 * 0.5)


# Ranking and criteria


def test_ties_keep_the_chain_order():
    first, second = make_opt(local_symbol="FIRST"), make_opt(local_symbol="SECOND")

    assert best_opt([first, second]) is first


def test_custom_criteria_move_the_volume_floor_and_the_delta_target():
    criteria = OptCriteria(min_volume=1000, min_abs_delta=0.40, target_delta=0.50)
    at_the_money = make_opt(local_symbol="ATM", delta=0.50)
    out_of_the_money = make_opt(local_symbol="OTM", delta=0.42)

    assert reject_reason(make_opt(volume=800), criteria=criteria).startswith("volume")
    assert reject_reason(make_opt(delta=0.35), criteria=criteria).startswith("delta")
    assert best_opt([out_of_the_money, at_the_money], criteria=criteria) is at_the_money
    assert best_opt([out_of_the_money, at_the_money]) is out_of_the_money


def test_criteria_need_a_target_delta_above_the_floor():
    with pytest.raises(ValueError):
        OptCriteria(min_abs_delta=0.40, target_delta=0.40)


# Ranking a whole chain for the contract picker


def test_chain_ranking_lists_eligible_contracts_best_first_and_tallies_rejections():
    best = make_opt(local_symbol="BEST", delta=0.40)
    worse = make_opt(local_symbol="WORSE", delta=0.30)
    thin = make_opt(local_symbol="THIN", volume=10)
    wide = make_opt(local_symbol="WIDE", bid=1.00, ask=1.40)

    ranking = rank_option_chain([worse, thin, best, wide])

    assert [op.local_symbol for op, _ in ranking.ranked] == ["BEST", "WORSE"]
    assert dict(ranking.rejected) == {"volume": 1, "spread": 1}
