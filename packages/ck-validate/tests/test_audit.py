"""Synthetic audit acceptance tests (VA1–VA4)."""
from __future__ import annotations

import gzip
import json
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from ck_validate.checks.data import check_d1_nan_signals
from ck_validate.checks.lookahead import check_l1_lag_sharpe_drop
from ck_validate.checks.st import check_s1_st_trades
from ck_validate.checks.trades import check_t1_limit_violations, check_t2_suspended_trades
from ck_validate.run_loader import RunContext


@pytest.fixture
def env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    yield tmp
    shutil.rmtree(tmp)


def _ctx_with_trades(trades: list[dict], run_dir: Path) -> RunContext:
    run_id = "test_run"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "details").mkdir(exist_ok=True)
    (run_dir / "manifest.json").write_text(json.dumps({"run_id": run_id}), encoding="utf-8")
    pd.DataFrame([{"combo_id": "c1", "total_return": 0.1}]).to_parquet(run_dir / "results.parquet")
    detail = {"combo_id": "c1", "trades": trades}
    with gzip.open(run_dir / "details" / "c1.json.gz", "wt", encoding="utf-8") as f:
        json.dump(detail, f)
    return RunContext("trend", run_id, {"run_id": run_id}, pd.read_parquet(run_dir / "results.parquet"), run_dir)


def test_va1_limit_up_buy_fails(env):
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / "test_run"
    ctx = _ctx_with_trades([
        {"date": "2024-01-02", "symbol": "600519.SH", "side": "buy", "commission": 5},
    ], run_dir)
    px = pd.DataFrame([
        {
            "date": "2024-01-02",
            "symbol": "600519.SH",
            "_limit_status": "limit_up",
            "_is_st": False,
        }
    ])
    result = check_t1_limit_violations(ctx, px)
    assert result.status == "FAIL"
    assert result.id == "T1"


def test_va2_nan_signal_fails(env):
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / "test_run"
    ctx = _ctx_with_trades([], run_dir)
    result = check_d1_nan_signals(ctx, nan_trade_count=2)
    assert result.status == "FAIL"


def test_va3_st_trade_fails(env):
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / "test_run"
    ctx = _ctx_with_trades([
        {"date": "2024-01-02", "symbol": "600519.SH", "side": "buy", "commission": 5},
    ], run_dir)
    px = pd.DataFrame([
        {"date": "2024-01-02", "symbol": "600519.SH", "_limit_status": "normal", "_is_st": True},
    ])
    result = check_s1_st_trades(ctx, px, exclude_st=True)
    assert result.status == "FAIL"


def test_va4_lag_sharpe_drop_fails(env):
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / "test_run"
    ctx = _ctx_with_trades([], run_dir)
    result = check_l1_lag_sharpe_drop(ctx, full_metric=1.0, lag_metric=0.2)
    assert result.status == "FAIL"


def test_suspended_trade_fails(env):
    run_dir = env / "ssd" / "backtest" / "lanes" / "trend" / "runs" / "test_run"
    ctx = _ctx_with_trades([
        {"date": "2024-01-02", "symbol": "600519.SH", "side": "buy", "commission": 5},
    ], run_dir)
    px = pd.DataFrame([
        {"date": "2024-01-02", "symbol": "600519.SH", "_limit_status": "suspended"},
    ])
    result = check_t2_suspended_trades(ctx, px)
    assert result.status == "FAIL"
