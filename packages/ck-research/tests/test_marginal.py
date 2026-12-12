"""Tests for leave-one-out marginal contribution analyzer."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd
import pytest

from ck_research.analyze.marginal import analyze_marginal, compute_marginal
from ck_research.factors.base import load_lane_factors
from ck_research.worker import BacktestWorker


def _make_run_dir(env: Path, *, run_id: str = "2024-06-01T10_00_e2e_final") -> Path:
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / run_id
    run_dir.mkdir(parents=True)
    manifest = {
        "lane_id": "trend",
        "mode": "e2e_final",
        "window_start": "2024-01-02",
        "window_end": "2024-01-05",
        "n_combos": 1,
        "validation_status": "pending",
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    trades = [
        {"date": "2024-01-02", "symbol": "AAA", "side": "buy", "quantity": 100, "price": 50.0, "commission": 0.0},
    ]
    pd.DataFrame(
        [{
            "combo_id": "c1",
            "strategy_id": "trend",
            "factors": ["momentum_20", "rsi_14", "adx_14"],
            "total_return": 0.01,
            "total_trades": 1,
        }]
    ).to_parquet(run_dir / "results.parquet", index=False)
    details_dir = run_dir / "details"
    details_dir.mkdir(parents=True)
    with gzip.open(details_dir / "c1.json.gz", "wt", encoding="utf-8") as f:
        json.dump(
            {
                "combo_id": "c1",
                "strategy_id": "trend",
                "factors": ["momentum_20", "rsi_14", "adx_14"],
                "metrics": {},
                "trades": trades,
            },
            f,
            ensure_ascii=False,
        )
    return run_dir


def _synthetic_price_panel() -> pd.DataFrame:
    rows = []
    for i in range(60):
        day = f"2024-01-{i % 28 + 1:02d}"
        for sym, base in (("600519.SH", 100.0), ("000001.SZ", 50.0), ("000002.SZ", 30.0)):
            rows.append({
                "date": day,
                "symbol": sym,
                "open": base + i * 0.1,
                "high": base + i * 0.1 + 1,
                "low": base + i * 0.1 - 1,
                "close": base + i * 0.1,
                "volume": 1e6,
                "amount": 1e8,
                "_limit_status": "normal",
                "_is_st": False,
                "_is_corrupt": False,
            })
    return pd.DataFrame(rows)


def test_compute_marginal_three_factor_combo():
    load_lane_factors("trend")
    worker = BacktestWorker(top_k=1)
    price_data = _synthetic_price_panel()
    combo = {
        "combo_id": "m1",
        "strategy_id": "trend",
        "factors": ["momentum_20", "rsi_14", "adx_14"],
        "scoring_mode": "raw",
    }
    report = compute_marginal(
        worker,
        combo,
        "2024-01-01",
        "2024-02-28",
        price_data,
    )
    assert report["combo_id"] == "m1"
    assert len(report["contributions"]) == 3
    factors = {c["factor"] for c in report["contributions"]}
    assert factors == {"momentum_20", "rsi_14", "adx_14"}
    for entry in report["contributions"]:
        assert "sharpe_without" in entry
        assert "delta_sharpe" in entry
        assert isinstance(entry["delta_sharpe"], float)


def test_marginal_delta_sharpe_reflects_leave_one_out():
    from types import MethodType

    from ck_research.worker import EvalResult

    worker = BacktestWorker(top_k=1)
    combo = {
        "combo_id": "m2",
        "strategy_id": "trend",
        "factors": ["f1", "f2", "f3"],
        "scoring_mode": "raw",
    }
    price_data = pd.DataFrame()

    def fake_evaluate(_self, c, _ws, _we, _pd, **_kwargs):
        n = len(c.get("factors") or [])
        sharpe = float(n) * 0.5
        return EvalResult(
            combo_id=c.get("combo_id", "x"),
            strategy_id="trend",
            factors=c.get("factors", []),
            window_start="2024-01-01",
            window_end="2024-02-28",
            metrics={"sharpe": sharpe, "total_return": sharpe / 10},
            trades=[],
        )

    worker.evaluate = MethodType(fake_evaluate, worker)
    report = compute_marginal(worker, combo, "2024-01-01", "2024-02-28", price_data)
    assert report["baseline_sharpe"] == 1.5
    deltas = {c["factor"]: c["delta_sharpe"] for c in report["contributions"]}
    assert deltas["f1"] == pytest.approx(0.5)
    assert deltas["f2"] == pytest.approx(0.5)
    assert deltas["f3"] == pytest.approx(0.5)


def test_analyze_marginal_cli_writes_json(env, monkeypatch):
    repo = Path(__file__).resolve().parents[3]
    run_id = "2024-06-01T10_00_e2e_final"
    run_dir = _make_run_dir(env, run_id=run_id)

    price_data = _synthetic_price_panel()

    monkeypatch.setattr(
        "ck_research.analyze.marginal._resolve_price_panel",
        lambda *_a, **_k: (price_data, None),
    )

    assert analyze_marginal("trend", run_id, "c1", config_root=repo) == 0

    out_path = run_dir / "analysis" / "marginal_c1.json"
    assert out_path.exists()
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["combo_id"] == "c1"
    assert len(payload["contributions"]) == 3
    assert "baseline_sharpe" in payload


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    yield tmp_path
