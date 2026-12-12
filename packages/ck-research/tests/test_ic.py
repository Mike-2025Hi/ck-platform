"""Tests for lightweight IC analyzer."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd
import pytest

from ck_research.analyze.ic import (
    analyze_ic,
    analyze_ic_from_panel,
    daily_spearman_ic,
    forward_returns,
    positive_ic_ratio,
    quintile_spread,
    summarize_ic,
)


def _make_run_dir(
    env: Path,
    *,
    run_id: str = "2024-06-01T10_00_e2e_final",
) -> Path:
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
    dates = pd.date_range("2024-01-02", periods=6, freq="B")
    symbols = ["AAA", "BBB", "CCC", "DDD", "EEE"]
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


def test_forward_returns_one_day_ahead():
    panel = pd.DataFrame([
        {"date": "2024-01-02", "symbol": "A", "close": 100.0},
        {"date": "2024-01-03", "symbol": "A", "close": 110.0},
        {"date": "2024-01-04", "symbol": "A", "close": 99.0},
    ])
    fwd = forward_returns(panel)
    assert fwd.loc[(pd.Timestamp("2024-01-02"), "A")] == pytest.approx(0.1)
    assert fwd.loc[(pd.Timestamp("2024-01-03"), "A")] == pytest.approx(-0.1)
    assert pd.isna(fwd.loc[(pd.Timestamp("2024-01-04"), "A")])


def test_daily_spearman_ic_perfect_correlation():
    dates = pd.date_range("2024-01-02", periods=3, freq="B")
    symbols = ["A", "B", "C", "D", "E"]
    idx = pd.MultiIndex.from_product([dates, symbols], names=["date", "symbol"])
    signals = pd.Series(range(len(idx)), dtype=float, index=idx)
    forward_rets = signals + 1.0
    daily = daily_spearman_ic(signals, forward_rets)
    assert len(daily) == 3
    for val in daily:
        assert val == pytest.approx(1.0, abs=1e-9)


def test_summarize_ic_and_quintile_spread():
    price_panel, factor_values = _synthetic_panel_with_predictive_signal()
    report = analyze_ic_from_panel(price_panel, factor_values)
    assert report["ic_mean"] > 0.5
    assert report["ic_std"] >= 0.0
    assert report["ic_ir"] > 0.0
    assert report["quintile_spread"] > 0.0
    assert report["n_days"] >= 1
    assert len(report["daily_ic"]) == report["n_days"]


def test_positive_ic_ratio():
    series = pd.Series([0.1, -0.1, 0.2])
    assert positive_ic_ratio(series) == pytest.approx(2 / 3)


def test_summarize_ic_empty():
    summary = summarize_ic(pd.Series(dtype=float))
    assert summary == {
        "ic_mean": 0.0,
        "ic_std": 0.0,
        "ic_ir": 0.0,
        "positive_ic_ratio": 0.0,
        "n_days": 0,
    }


def test_quintile_spread_empty():
    assert quintile_spread(pd.Series(dtype=float), pd.Series(dtype=float)) == 0.0


def test_analyze_ic_cli_writes_json(env, monkeypatch):
    repo = Path(__file__).resolve().parents[3]
    run_id = "2024-06-01T10_00_e2e_final"
    run_dir = _make_run_dir(env, run_id=run_id)

    price_panel, factor_values = _synthetic_panel_with_predictive_signal()

    def _fake_resolve(*_args, **_kwargs):
        return price_panel

    def _fake_compute(self, factor_names, price_data, **kwargs):
        del self, factor_names, price_data, kwargs
        return factor_values

    monkeypatch.setattr("ck_research.analyze.ic._resolve_price_panel", lambda *a, **k: price_panel)
    monkeypatch.setattr(
        "ck_research.analyze.ic.BacktestWorker.compute_factors",
        _fake_compute,
    )

    assert analyze_ic("trend", run_id, "c1", config_root=repo) == 0

    out_path = run_dir / "analysis" / "ic_c1.json"
    assert out_path.exists()
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["combo_id"] == "c1"
    assert payload["ic_mean"] > 0.5
    assert "quintile_spread" in payload
    assert "daily_ic" in payload


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    yield tmp_path
