"""Tests for regime stability checks O2/O3/RS1/RS2."""
from __future__ import annotations

from ck_validate.checks.oos import check_o2_rolling_ic, check_o3_yearly_sharpe
from ck_validate.checks.regime import check_rs1_regime_ic_mean, check_rs2_overall_positive_ratio


def _base_report() -> dict:
    return {
        "overall": {"positive_ic_ratio": 0.58, "ic_mean": 0.03, "n_days": 480},
        "by_regime": {
            "breadth_high": {"ic_mean": 0.05, "n_days": 280},
            "breadth_low": {"ic_mean": 0.01, "n_days": 200},
        },
        "rolling": {
            "summary": {"median_positive_ic_ratio": 0.55},
        },
        "yearly": {
            "2023": {"sharpe": 0.8},
            "2024": {"sharpe": 0.2},
        },
    }


def test_o2_warn_low_rolling():
    report = _base_report()
    report["rolling"]["summary"]["median_positive_ic_ratio"] = 0.40
    result = check_o2_rolling_ic(report)
    assert result.id == "O2"
    assert result.status == "WARN"


def test_o3_warn_negative_years():
    report = _base_report()
    report["yearly"] = {"2023": {"sharpe": -0.5}, "2024": {"sharpe": -0.3}}
    result = check_o3_yearly_sharpe(report)
    assert result.id == "O3"
    assert result.status == "WARN"


def test_rs1_warn_negative_regime():
    report = _base_report()
    report["by_regime"]["breadth_low"] = {"ic_mean": -0.02, "n_days": 100}
    result = check_rs1_regime_ic_mean(report)
    assert result.id == "RS1"
    assert result.status == "WARN"


def test_rs2_warn_low_positive_ratio():
    report = _base_report()
    report["overall"]["positive_ic_ratio"] = 0.40
    result = check_rs2_overall_positive_ratio(report)
    assert result.id == "RS2"
    assert result.status == "WARN"


def test_missing_artifact_skip():
    for fn in (
        check_o2_rolling_ic,
        check_o3_yearly_sharpe,
        check_rs1_regime_ic_mean,
        check_rs2_overall_positive_ratio,
    ):
        result = fn(None)
        assert result.status == "SKIP", f"{fn.__name__} should SKIP"
