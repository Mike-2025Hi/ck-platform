import json
from pathlib import Path

from ck_data.trading_calendar import last_closed_trading_day
import pandas as pd
import pytest

from ck_research.factor_cache import (
    cache_hit,
    cache_key,
    load_matrix,
    read_manifest,
    write_materialized_cache,
)
from ck_research.materialize import run_materialize
from ck_research.worker import BacktestWorker


@pytest.fixture
def mat_env(monkeypatch, tmp_path):
    ssd = tmp_path / "ssd"
    runtime = tmp_path / "runtime"
    ssd.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(ssd))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    refresh = runtime / "ingest" / "last_refresh.json"
    refresh.parent.mkdir(parents=True)
    refresh.write_text(
        json.dumps({"last_success_date": last_closed_trading_day().isoformat(), "status": "success"}),
        encoding="utf-8",
    )
    manifest = ssd / "warehouse" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"warehouse_snapshot_id": "snap-test-001"}),
        encoding="utf-8",
    )
    return tmp_path


def _synthetic_panel() -> pd.DataFrame:
    rows = []
    for i in range(60):
        day = f"2024-01-{i % 28 + 1:02d}"
        for sym, base in [("600519.SH", 100.0), ("000001.SZ", 50.0)]:
            rows.append({
                "date": day,
                "symbol": sym,
                "open": base + i * 0.1,
                "high": base + 1 + i * 0.1,
                "low": base - 1 + i * 0.1,
                "close": base + i * 0.1,
                "volume": 1e6 + i * 1000,
                "amount": 1e8,
                "_limit_status": "normal",
                "_is_st": False,
                "_is_corrupt": False,
            })
    return pd.DataFrame(rows)


TIER1 = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]


def test_materialize_writes_manifest_and_parquet(mat_env, monkeypatch):
    repo = Path(__file__).resolve().parents[3]
    panel = _synthetic_panel()

    monkeypatch.setattr("ck_research.materialize._load_panel", lambda *args, **kwargs: panel)

    code = run_materialize(
        "trend",
        factors=",".join(TIER1),
        start="2024-01-01",
        end="2024-02-28",
        config_root=repo,
    )
    assert code == 0

    manifest = read_manifest("trend")
    assert manifest is not None
    assert manifest["warehouse_snapshot_id"] == "snap-test-001"
    assert manifest["factor_formula_hash"]
    assert set(manifest["factors"]) == set(TIER1)

    matrix = load_matrix("trend")
    assert matrix is not None
    assert not matrix.empty
    assert {"date", "symbol", *TIER1}.issubset(matrix.columns)


def test_cache_key_changes_with_snapshot_or_factors(mat_env):
    repo = Path(__file__).resolve().parents[3]
    panel = _synthetic_panel()
    worker = BacktestWorker(top_k=1)
    wide = worker.compute_factors(TIER1, panel, use_cache=False)
    matrix = wide.reset_index()

    write_materialized_cache(
        "trend",
        matrix,
        factor_names=TIER1,
        warehouse_snapshot_id="snap-a",
        window_start="2024-01-01",
        window_end="2024-02-28",
    )
    key_a = read_manifest("trend")["cache_key"]
    assert cache_hit("trend", TIER1, "snap-a")

    write_materialized_cache(
        "trend",
        matrix,
        factor_names=TIER1,
        warehouse_snapshot_id="snap-b",
        window_start="2024-01-01",
        window_end="2024-02-28",
    )
    key_b = read_manifest("trend")["cache_key"]
    assert key_a != key_b
    assert not cache_hit("trend", TIER1, "snap-a")
    assert cache_hit("trend", TIER1, "snap-b")

    partial = TIER1[:3]
    write_materialized_cache(
        "trend",
        matrix[["date", "symbol", *partial]],
        factor_names=partial,
        warehouse_snapshot_id="snap-b",
        window_start="2024-01-01",
        window_end="2024-02-28",
    )
    key_partial = read_manifest("trend")["cache_key"]
    assert key_partial != key_b
    assert cache_key(warehouse_snapshot_id="snap-b", factor_names=partial) == key_partial

    _ = repo  # config root available for lane factor registry
