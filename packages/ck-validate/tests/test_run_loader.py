"""Tests for RunContext regime_ic loader."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from ck_validate.run_loader import RunLoader


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    yield tmp_path


def test_load_regime_ic_reads_fixture(env):
    lane = "trend"
    run_id = "2024-06-01T10_00_e2e_final"
    run_dir = env / "ssd" / "backtest" / "lanes" / lane / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": run_id, "n_combos": 1}),
        encoding="utf-8",
    )
    pd.DataFrame([{"combo_id": "c1", "sharpe": 1.2}]).to_parquet(
        run_dir / "results.parquet", index=False
    )
    analysis_dir = run_dir / "analysis"
    analysis_dir.mkdir()
    (analysis_dir / "regime_ic_c1.json").write_text(json.dumps({
        "combo_id": "tier1-aroon-oos",
        "by_regime": {"breadth_high": {"n_days": 2}, "breadth_low": {"n_days": 1}},
    }))

    ctx = RunLoader(lane).load(run_id)
    payload = ctx.load_regime_ic("c1")
    assert payload is not None
    assert payload["combo_id"] == "tier1-aroon-oos"
    assert "by_regime" in payload
    assert "breadth_high" in payload["by_regime"]


def test_best_combo_id_highest_sharpe(env):
    lane = "trend"
    run_id = "run1"
    run_dir = env / "ssd" / "backtest" / "lanes" / lane / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(json.dumps({"run_id": run_id}), encoding="utf-8")
    pd.DataFrame([
        {"combo_id": "c1", "sharpe": 0.5},
        {"combo_id": "c2", "sharpe": 1.8},
    ]).to_parquet(run_dir / "results.parquet", index=False)

    ctx = RunLoader(lane).load(run_id)
    assert ctx.best_combo_id() == "c2"


def test_load_regime_ic_missing_returns_none(env):
    lane = "trend"
    run_id = "run1"
    run_dir = env / "ssd" / "backtest" / "lanes" / lane / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(json.dumps({"run_id": run_id}), encoding="utf-8")
    pd.DataFrame([{"combo_id": "c1"}]).to_parquet(run_dir / "results.parquet", index=False)

    ctx = RunLoader(lane).load(run_id)
    assert ctx.load_regime_ic("c1") is None
