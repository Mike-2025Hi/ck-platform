"""Tier1 factor parity and percentile scoring tests."""
import numpy as np
import pandas as pd

from ck_sim.score import _factor_series, build_scores, percentile_scores

FACTORS = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]


def test_tier1_factors_produce_finite_values(synthetic_bars):
    panel = synthetic_bars
    for sym, sub in panel.groupby("symbol"):
        sub = sub.sort_values("date").reset_index(drop=True)
        for name in FACTORS:
            s = _factor_series(sub, name)
            assert s.notna().sum() > 0, name
            assert np.isfinite(s.dropna()).all(), name


def test_percentile_scores_range_0_100():
    raw = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    out = percentile_scores(raw)
    assert out.min() >= 0
    assert out.max() <= 100
    assert out.idxmax() == raw.idxmax()


def test_build_scores_emits_raw_score(synthetic_bars, monkeypatch, tmp_path):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    panel = synthetic_bars
    symbols = sorted(panel["symbol"].unique())

    class _StubReader:
        def load_daily_extended(self, symbols, start, end):
            return panel[panel["symbol"].isin(symbols)].copy()

    monkeypatch.setattr("ck_sim.score.WarehouseReader", _StubReader)

    scores = build_scores(
        "trend_main",
        symbols=symbols,
        start="2020-01-01",
        end="2020-02-29",
        factors=FACTORS,
        combo_id="tier1-aroon-oos",
    )
    assert not scores.empty
    assert "raw_score" in scores.columns
    assert scores["raw_score"].notna().all()
    assert (scores["score"] == scores["raw_score"]).all()
