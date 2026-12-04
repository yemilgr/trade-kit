"""Trade settings that IBConfig reads from the environment."""

import pytest

from src.ib_config import IBConfig
from src.opt_utils import DEFAULT_CRITERIA


@pytest.fixture
def config():
    return IBConfig(host="127.0.0.1", client_id=1)


def option_thresholds(config) -> tuple:
    criteria = config.opt_criteria()
    return criteria.min_volume, criteria.min_abs_delta, criteria.target_delta


def test_option_criteria_default_when_unset(config):
    assert config.opt_criteria() == DEFAULT_CRITERIA


def test_option_criteria_are_read_from_the_environment(config, monkeypatch):
    monkeypatch.setenv("OPT_MIN_VOLUME", "1000")
    monkeypatch.setenv("OPT_MIN_DELTA", "0.35")
    monkeypatch.setenv("OPT_TARGET_DELTA", "0.5")

    assert option_thresholds(config) == (1000, 0.35, 0.5)


@pytest.mark.parametrize(
    "min_delta, target_delta",
    [("0.5", "0.4"), ("0.4", "0.4"), ("0", "0.4"), ("0.3", "1.2")],
)
def test_inconsistent_deltas_fall_back_to_the_defaults_together(
    config, monkeypatch, min_delta, target_delta
):
    monkeypatch.setenv("OPT_MIN_DELTA", min_delta)
    monkeypatch.setenv("OPT_TARGET_DELTA", target_delta)

    assert option_thresholds(config) == (500, 0.25, 0.40)


def test_an_unparsable_value_keeps_only_its_own_default(config, monkeypatch):
    monkeypatch.setenv("OPT_MIN_VOLUME", "lots")
    monkeypatch.setenv("OPT_MIN_DELTA", "0.2")
    monkeypatch.setenv("OPT_TARGET_DELTA", "abc")

    assert option_thresholds(config) == (500, 0.2, 0.40)


def test_a_negative_volume_floor_keeps_the_default(config, monkeypatch):
    monkeypatch.setenv("OPT_MIN_VOLUME", "-5")

    assert config.opt_criteria().min_volume == 500


def test_unparsable_trade_settings_read_as_unset_instead_of_raising(
    config, monkeypatch
):
    # Regression: `except TypeError or ValueError` only caught TypeError.
    monkeypatch.setenv("ORDER_SL_PERCENT", "abc")
    monkeypatch.setenv("OPT_NUM_STRIKES", "many")

    assert config.sl_percent() is None
    assert config.number_of_strikes() == 20


@pytest.mark.parametrize(
    "value, expected",
    [
        ("1", 1.0),
        ("0.5", 0.5),
        ("0", None),
        ("-1", None),
        ("abc", None),
        ("", None),
        ("nan", None),
        ("inf", None),
    ],
)
def test_risk_percent_reads_a_float_and_zero_or_less_is_off(
    monkeypatch, value, expected
):
    monkeypatch.setenv("ORDER_RISK_PERCENT", value)

    assert IBConfig.risk_percent() == expected


def test_risk_percent_is_off_when_unset(monkeypatch):
    monkeypatch.delenv("ORDER_RISK_PERCENT", raising=False)

    assert IBConfig.risk_percent() is None


def test_take_profit_r_reads_a_float(config, monkeypatch):
    monkeypatch.setenv("ORDER_TP_R", "2.5")

    assert config.tp_r() == 2.5


@pytest.mark.parametrize("value", [None, "abc", "0", "-1", "nan", "inf"])
def test_take_profit_r_is_off_when_unset_unparsable_or_not_positive(
    config, monkeypatch, value
):
    if value is None:
        monkeypatch.delenv("ORDER_TP_R", raising=False)
    else:
        monkeypatch.setenv("ORDER_TP_R", value)

    assert config.tp_r() is None
