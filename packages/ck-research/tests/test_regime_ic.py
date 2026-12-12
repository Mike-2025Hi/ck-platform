"""Tests for regime-conditioned IC analysis."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd
import pytest

from ck_research.analyze.ic import forward_returns
from ck_research.analyze.regime_ic import (
    analyze_regime_ic,
    compute_rolling_ic_windows,
    compute_yearly_sharpe_from_trades,
    label_daily_ic_by_regime,
    summarize_regime_ic,
)
from ck_research.regime_config import RegimeSetSpec, resolve_regime_set


def _regime_spec():
    return resolve_regime_set("trend")


def test_label_daily_ic_by_regime_separates_buckets():
    spec = _regime_spec()
    daily_ic = pd.Series(
        {"2024-01-02": 0.1, "2024-01-03": 0.2, "2024-01-04": -0.1, "2024-01-05": -0.2},
    )
    daily_ic.index = pd.to_datetime(daily_ic.index)
    breadth_labels = pd.Series(
        {
            pd.Timestamp("2024-01-02"): "breadth_high",
            pd.Timestamp("2024-01-03"): "breadth_high",
            pd.Timestamp("2024-01-04"): "breadth_low",
            pd.Timestamp("2024-01-05"): "breadth_low",
        }
    )
    labeled = label_daily_ic_by_regime(daily_ic, breadth_labels, spec)
    assert labeled["breadth_high"].tolist() == pytest.approx([0.1, 0.2])
    assert labeled["breadth_low"].tolist() == pytest.approx([-0.1, -0.2])


def test_label_daily_ic_excludes_missing_breadth():
    spec = _regime_spec()
    daily_ic = pd.Series({"2024-01-02": 0.1, "2024-01-03": 0.2})
    daily_ic.index = pd.to_datetime(daily_ic.index)
    breadth_labels = pd.Series({pd.Timestamp("2024-01-02"): "breadth_high"})
    labeled = label_daily_ic_by_regime(daily_ic, breadth_labels, spec)
    assert len(labeled["breadth_high"]) == 1
    assert labeled["breadth_low"].empty


def test_summarize_regime_ic_fields():
    labeled = {
        "breadth_high": pd.Series([0.1, 0.2]),
        "breadth_low": pd.Series([-0.1, -0.2]),
    }
    summary = summarize_regime_ic(labeled)
    assert summary["breadth_high"]["ic_mean"] == pytest.approx(0.15)
    assert summary["breadth_high"]["positive_ic_ratio"] == pytest.approx(1.0)
    assert summary["breadth_low"]["ic_mean"] == pytest.approx(-0.15)
    assert summary["breadth_low"]["positive_ic_ratio"] == pytest.approx(0.0)
    assert summary["breadth_high"]["n_days"] == 2


def test_compute_rolling_ic_windows_summary():
    daily_ic = pd.Series(
        {f"2024-{m:02d}-15": (0.05 if m % 2 else -0.05) for m in range(1, 13)},
    )
    daily_ic.index = pd.to_datetime(daily_ic.index)
    # Pad to 252+ days for at least one window
    extended = pd.concat([
        daily_ic,
        pd.Series(
            {f"2025-{m:02d}-15": 0.02 for m in range(1, 13)},
            dtype=float,
        ),
    ])
    extended.index = pd.to_datetime(extended.index)
    # Repeat to get enough days
    values = []
    dates = pd.date_range("2023-01-02", periods=300, freq="B")
    for i, dt in enumerate(dates):
        values.append(0.03 if i % 3 else -0.01)
    daily_ic_long = pd.Series(values, index=dates)

    result = compute_rolling_ic_windows(daily_ic_long, window_days=252, step_days=21)
    assert result["window_days"] == 252
    assert "median_positive_ic_ratio" in result["summary"]
    assert "min_positive_ic_ratio" in result["summary"]
    assert "pct_windows_ic_mean_positive" in result["summary"]
    assert len(result["windows"]) >= 1


def test_compute_yearly_sharpe_empty_trades():
    assert compute_yearly_sharpe_from_trades([]) == {}


def test_compute_yearly_sharpe_from_trades():
    trades = [
        {"date": "2023-01-02", "symbol": "A", "side": "buy", "quantity": 100, "price": 100.0, "commission": 0},
        {"date": "2023-06-01", "symbol": "A", "side": "sell", "quantity": 100, "price": 110.0, "commission": 0},
        {"date": "2024-01-02", "symbol": "A", "side": "buy", "quantity": 100, "price": 100.0, "commission": 0},
        {"date": "2024-06-01", "symbol": "A", "side": "sell", "quantity": 100, "price": 90.0, "commission": 0},
    ]
    panel = pd.DataFrame([
        {"date": "2023-01-02", "symbol": "A", "close": 100.0},
        {"date": "2023-06-01", "symbol": "A", "close": 110.0},
        {"date": "2024-01-02", "symbol": "A", "close": 100.0},
        {"date": "2024-06-01", "symbol": "A", "close": 90.0},
    ])
    yearly = compute_yearly_sharpe_from_trades(trades, price_panel=panel)
    assert "2023" in yearly
    assert "2024" in yearly
    assert "sharpe" in yearly["2023"]
    assert "n_days" in yearly["2023"]


def _make_run_dir(env: Path, *, run_id: str = "2024-06-01T10_00_e2e_final") -> Path:
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / run_id
    run_dir.mkdir(parents=True)
    manifest = {
        "lane_id": "trend",
        "mode": "e2e_final",
        "window_start": "2024-01-02",
        "window_end": "2024-01-05",
        "selection_window": {
            "train_start": "2024-01-02",
            "train_end": "2024-01-03",
            "oos_start": "2024-01-04",
            "oos_end": "2024-01-05",
        },
        "n_combos": 1,
        "validation_status": "pending",
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    trades = [
        {"date": "2024-01-02", "symbol": "AAA", "side": "buy", "quantity": 100, "price": 50.0, "commission": 0.0},
        {"date": "2024-01-03", "symbol": "AAA", "side": "sell", "quantity": 100, "price": 52.0, "commission": 0.0},
    ]
    pd.DataFrame(
        [{
            "combo_id": "c1",
            "strategy_id": "trend",
            "factors": ["momentum_20"],
            "window_start": "2024-01-02",
            "window_end": "2024-01-05",
            "total_return": 0.01,
            "total_trades": len(trades),
        }]
    ).to_parquet(run_dir / "results.parquet", index=False)
    details_dir = run_dir / "details"
    details_dir.mkdir(parents=True)
    with gzip.open(details_dir / "c1.json.gz", "wt", encoding="utf-8") as f:
        json.dump(
            {
                "combo_id": "c1",
                "strategy_id": "trend",
                "factors": ["momentum_20"],
                "metrics": {"total_return": 0.01, "total_trades": len(trades)},
                "trades": trades,
            },
            f,
            ensure_ascii=False,
        )
    return run_dir


def _synthetic_panel_with_predictive_signal() -> tuple[pd.DataFrame, pd.DataFrame]:
    dates = pd.date_range("2024-01-02", periods=30, freq="B")
    symbols = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH"]
    price_rows: list[dict] = []
    for i, dt in enumerate(dates):
        for j, sym in enumerate(symbols):
            price_rows.append({
                "date": dt,
                "symbol": sym,
                "close": 100.0 + i * 2.0 + j * 0.5,
            })
    price_panel = pd.DataFrame(price_rows)

    fwd = forward_returns(price_panel)
    factor_rows = []
    for (dt, sym), ret in fwd.items():
        if pd.isna(ret):
            continue
        factor_rows.append({"date": dt, "symbol": sym, "signal_factor": float(ret)})
    factor_values = pd.DataFrame(factor_rows).set_index(["date", "symbol"])
    return price_panel, factor_values


def test_analyze_regime_ic_cli(env, monkeypatch):
    repo = Path(__file__).resolve().parents[3]
    run_id = "2024-06-01T10_00_e2e_final"
    run_dir = _make_run_dir(env, run_id=run_id)

    price_panel, factor_values = _synthetic_panel_with_predictive_signal()

    def _fake_compute(self, factor_names, price_data, **kwargs):
        del self, factor_names, price_data, kwargs
        return factor_values

    low_min_spec = resolve_regime_set("trend", config_root=repo)
    low_min_spec = RegimeSetSpec(
        name=low_min_spec.name,
        version=low_min_spec.version,
        type=low_min_spec.type,
        threshold=low_min_spec.threshold,
        min_symbols=3,
        labels=low_min_spec.labels,
        description=low_min_spec.description,
    )

    monkeypatch.setattr(
        "ck_research.analyze.regime_ic._resolve_price_panel",
        lambda *a, **k: price_panel,
    )
    monkeypatch.setattr(
        "ck_research.analyze.regime_ic.BacktestWorker.compute_factors",
        _fake_compute,
    )
    monkeypatch.setattr(
        "ck_research.analyze.regime_ic._load_price_data",
        lambda *a, **k: (price_panel, None),
    )
    monkeypatch.setattr(
        "ck_research.analyze.regime_ic.resolve_regime_set",
        lambda *a, **k: low_min_spec,
    )

    assert analyze_regime_ic("trend", run_id, "c1", config_root=repo) == 0

    out_path = run_dir / "analysis" / "regime_ic_c1.json"
    assert out_path.exists()
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["combo_id"] == "c1"
    assert payload["regime_set"] == "ma20_breadth_v1"
    assert "overall" in payload
    assert "by_regime" in payload
    assert "rolling" in payload
    assert payload["overall"]["n_days"] > 0


def test_analyze_regime_ic_rejects_non_trend_lane(env):
    repo = Path(__file__).resolve().parents[3]
    assert analyze_regime_ic("small_cap", "run1", "c1", config_root=repo) == 2


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    yield tmp_path
