"""Tests for simplex weight grid optimizer."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from types import MethodType

import numpy as np
import pandas as pd
import pytest

from ck_research.optimize.weights import (
    equal_weight_vector,
    optimize_weights,
    simplex_grid,
    weighted_composite,
)
from ck_research.scoring import composite_signal
from ck_research.rebalance import ExecutionConfig
from ck_research.worker import BacktestWorker, EvalResult


def test_weighted_composite_dict_and_list():
    idx = pd.MultiIndex.from_tuples(
        [("2024-01-02", "A"), ("2024-01-02", "B")],
        names=["date", "symbol"],
    )
    factors = pd.DataFrame(
        {"f1": [1.0, 2.0], "f2": [3.0, 4.0], "f3": [5.0, 6.0]},
        index=idx,
    )
    by_dict = weighted_composite(factors, {"f1": 0.5, "f2": 0.3, "f3": 0.2})
    by_list = weighted_composite(factors, [0.5, 0.3, 0.2])
    expected = pd.Series([1.0 * 0.5 + 3.0 * 0.3 + 5.0 * 0.2, 2.0 * 0.5 + 4.0 * 0.3 + 6.0 * 0.2], index=idx)
    pd.testing.assert_series_equal(by_dict, expected)
    pd.testing.assert_series_equal(by_list, expected)


def test_composite_signal_accepts_factor_weights():
    idx = pd.MultiIndex.from_tuples(
        [("2024-01-02", "A"), ("2024-01-02", "B")],
        names=["date", "symbol"],
    )
    factors = pd.DataFrame({"f1": [1.0, 0.0], "f2": [0.0, 1.0]}, index=idx)
    equal = composite_signal(factors, mode="raw")
    weighted = composite_signal(factors, mode="raw", weights={"f1": 1.0, "f2": 0.0})
    pd.testing.assert_series_equal(weighted, factors["f1"], check_names=False)
    pd.testing.assert_series_equal(equal, factors.mean(axis=1))


def test_simplex_grid_three_factors_step_01():
    grid = simplex_grid(3, step=0.1)
    assert len(grid) == 66
    for weights in grid:
        assert len(weights) == 3
        assert all(w >= -1e-9 for w in weights)
        assert sum(weights) == pytest.approx(1.0, abs=1e-9)
        for w in weights:
            assert abs(w / 0.1 - round(w / 0.1)) < 1e-6


def test_equal_weight_vector():
    assert equal_weight_vector(3) == pytest.approx([1 / 3, 1 / 3, 1 / 3])


def _toy_three_factor_panel() -> pd.DataFrame:
    """Panel where f1 dominates forward returns on IS dates."""
    rows = []
    is_dates = pd.date_range("2024-01-02", periods=5, freq="B")
    oos_dates = pd.date_range("2024-01-09", periods=3, freq="B")
    symbols = ["AAA", "BBB", "CCC", "DDD", "EEE"]
    for i, dt in enumerate(list(is_dates) + list(oos_dates)):
        for j, sym in enumerate(symbols):
            base = 100.0 + i * 0.5 + j
            rows.append({
                "date": dt,
                "symbol": sym,
                "open": base,
                "high": base + 1,
                "low": base - 1,
                "close": base + (j - 2) * 0.1 * (1 if dt in is_dates else -0.5),
                "volume": 1e6,
                "amount": 1e8,
                "_limit_status": "normal",
                "_is_st": False,
                "_is_corrupt": False,
            })
    return pd.DataFrame(rows)


def _toy_factor_values(price_panel: pd.DataFrame) -> pd.DataFrame:
    """Synthetic factors: f1 predictive, f2/f3 noise."""
    rng = np.random.default_rng(42)
    records = []
    for _, row in price_panel.iterrows():
        dt = row["date"]
        sym = row["symbol"]
        j = {"AAA": 0, "BBB": 1, "CCC": 2, "DDD": 3, "EEE": 4}[sym]
        records.append({
            "date": dt,
            "symbol": sym,
            "f1": float(j),
            "f2": float(rng.normal()),
            "f3": float(rng.normal()),
        })
    df = pd.DataFrame(records)
    return df.set_index(["date", "symbol"])


def test_optimize_weights_beats_equal_weight_on_is(monkeypatch):
    worker = BacktestWorker(
        top_k=2,
        execution=ExecutionConfig(rebalance_freq="daily"),
    )
    price_data = _toy_three_factor_panel()
    combo = {
        "combo_id": "w1",
        "strategy_id": "trend",
        "factors": ["f1", "f2", "f3"],
        "scoring_mode": "raw",
    }

    def fake_compute(_self, factor_names, panel, **kwargs):
        del _self, factor_names, kwargs
        return _toy_factor_values(panel)

    worker.compute_factors = MethodType(fake_compute, worker)

    report = optimize_weights(
        worker,
        combo,
        is_start="2024-01-02",
        is_end="2024-01-08",
        oos_start="2024-01-09",
        oos_end="2024-01-15",
        price_data=price_data,
        step=0.1,
    )

    assert report["combo_id"] == "w1"
    assert report["factors"] == ["f1", "f2", "f3"]
    assert report["equal_weight"]["weights"] == pytest.approx([1 / 3, 1 / 3, 1 / 3], rel=1e-6)
    assert "is_sharpe" in report["equal_weight"]
    assert "oos_sharpe" in report["equal_weight"]
    assert report["optimized"]["is_sharpe"] >= report["equal_weight"]["is_sharpe"]
    assert sum(report["optimized"]["weights"]) == pytest.approx(1.0, rel=1e-5, abs=1e-5)
    assert all(w >= 0 for w in report["optimized"]["weights"])


def test_optimize_weights_mocked_sharpe_prefers_heavy_f1():
    worker = BacktestWorker(top_k=1)
    combo = {
        "combo_id": "w2",
        "strategy_id": "trend",
        "factors": ["f1", "f2", "f3"],
        "scoring_mode": "raw",
    }
    price_data = pd.DataFrame()

    def fake_evaluate(_self, c, ws, we, _pd, **_kwargs):
        raw_weights = c.get("factor_weights") or {"f1": 1 / 3, "f2": 1 / 3, "f3": 1 / 3}
        if isinstance(raw_weights, dict):
            weights = [float(raw_weights[f]) for f in c.get("factors", [])]
        else:
            weights = list(raw_weights)
        sharpe = float(weights[0]) * 2.0 + float(weights[1]) * 0.5 + float(weights[2]) * 0.5
        return EvalResult(
            combo_id=c.get("combo_id", "x"),
            strategy_id="trend",
            factors=c.get("factors", []),
            window_start=ws,
            window_end=we,
            metrics={"sharpe": sharpe, "ann_return": sharpe / 10, "max_dd": -0.1},
            trades=[],
        )

    worker.evaluate = MethodType(fake_evaluate, worker)
    report = optimize_weights(
        worker,
        combo,
        is_start="2024-01-02",
        is_end="2024-01-08",
        oos_start="2024-01-09",
        oos_end="2024-01-15",
        price_data=price_data,
        step=0.1,
    )
    assert report["optimized"]["is_sharpe"] > report["equal_weight"]["is_sharpe"]
    assert report["optimized"]["weights"][0] == pytest.approx(1.0, abs=1e-9)


def _make_run_dir(env: Path, *, run_id: str = "2024-06-01T10_00_e2e_final") -> Path:
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / run_id
    run_dir.mkdir(parents=True)
    manifest = {
        "lane_id": "trend",
        "mode": "e2e_final",
        "window_start": "2024-01-02",
        "window_end": "2024-01-15",
        "selection_window": {
            "train_start": "2024-01-02",
            "train_end": "2024-01-08",
            "oos_start": "2024-01-09",
            "oos_end": "2024-01-15",
        },
        "n_combos": 1,
        "validation_status": "pending",
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    pd.DataFrame(
        [{
            "combo_id": "c1",
            "strategy_id": "trend",
            "factors": ["f1", "f2", "f3"],
            "scoring_mode": "raw",
            "total_return": 0.01,
            "total_trades": 0,
        }]
    ).to_parquet(run_dir / "results.parquet", index=False)
    details_dir = run_dir / "details"
    details_dir.mkdir(parents=True)
    with gzip.open(details_dir / "c1.json.gz", "wt", encoding="utf-8") as f:
        json.dump(
            {"combo_id": "c1", "strategy_id": "trend", "factors": ["f1", "f2", "f3"], "metrics": {}, "trades": []},
            f,
            ensure_ascii=False,
        )
    return run_dir


def test_analyze_optimize_weights_cli_writes_json(env, monkeypatch):
    from ck_research.optimize.weights import analyze_optimize_weights

    repo = Path(__file__).resolve().parents[3]
    run_id = "2024-06-01T10_00_e2e_final"
    run_dir = _make_run_dir(env, run_id=run_id)
    price_data = _toy_three_factor_panel()

    monkeypatch.setattr(
        "ck_research.optimize.weights._resolve_price_panel",
        lambda *_a, **_k: (price_data, None),
    )

    def fake_compute(_self, factor_names, panel, **kwargs):
        del _self, factor_names, kwargs
        return _toy_factor_values(panel)

    monkeypatch.setattr(
        "ck_research.optimize.weights.BacktestWorker.compute_factors",
        fake_compute,
    )

    assert analyze_optimize_weights("trend", run_id, "c1", config_root=repo) == 0

    out_path = run_dir / "analysis" / "weights_c1.json"
    assert out_path.exists()
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["combo_id"] == "c1"
    assert "equal_weight" in payload
    assert "optimized" in payload
    assert payload["disclaimer"] == "OOS Sharpe is reported for display only; not used in search."


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    yield tmp_path
