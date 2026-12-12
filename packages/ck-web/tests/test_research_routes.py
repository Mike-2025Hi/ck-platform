"""Research route tests with fixture backtest root."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from ck_contracts.paths import StoragePaths
from fastapi.testclient import TestClient

from ck_web.app import app

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "research_run"
RUN_ID = "2024-06-01T10_00_e2e_final"
LANE_ID = "trend"


@pytest.fixture
def client(monkeypatch):
    def _paths() -> StoragePaths:
        return StoragePaths(
            ssd_root=FIXTURE_ROOT,
            local_root=FIXTURE_ROOT / "runtime",
            logs_root=FIXTURE_ROOT / "logs",
            warehouse_root=FIXTURE_ROOT / "warehouse",
            backtest_root=FIXTURE_ROOT,
            audit_root=FIXTURE_ROOT / "audit",
        )

    monkeypatch.setattr("ck_web.research_readers.storage_paths", _paths)
    return TestClient(app)


def test_run_detail_includes_period_and_windows(client):
    resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["run_id"] == RUN_ID
    assert data["lane_id"] == LANE_ID
    assert data["period"] == {"start": "2024-01-02", "end": "2024-01-05"}
    assert data["is"] == {"start": "2024-01-02", "end": "2024-01-03"}
    assert data["oos"] == {"start": "2024-01-04", "end": "2024-01-05"}
    assert data["n_combos"] == 2


def test_run_detail_merges_selection_window_from_grid_yaml(client, monkeypatch, tmp_path):
    lane_dir = tmp_path / "config" / "research" / "lanes" / LANE_ID
    lane_dir.mkdir(parents=True)
    repo = Path(__file__).resolve().parents[3]
    grid_src = repo / "config" / "research" / "lanes" / LANE_ID / "e2e_final.yaml"
    if grid_src.exists():
        (lane_dir / "e2e_final.yaml").write_text(grid_src.read_text(encoding="utf-8"), encoding="utf-8")

    run_dir = FIXTURE_ROOT / "lanes" / LANE_ID / "runs" / RUN_ID
    manifest_path = run_dir / "manifest.json"
    original = manifest_path.read_text(encoding="utf-8")
    manifest = json.loads(original)
    manifest.pop("selection_window", None)
    manifest["window_start"] = "2025-01-01"
    manifest["window_end"] = "2026-06-12"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    monkeypatch.setattr("ck_web.research_readers.project_root", lambda: tmp_path)
    try:
        resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["is"]["start"] == "2020-01-01"
        assert data["is"]["end"] == "2024-12-31"
        assert data["oos"]["start"] == "2025-01-01"
        assert data["oos"]["end"] == "2026-06-12"
    finally:
        manifest_path.write_text(original, encoding="utf-8")


def test_combos_pagination_and_sort(client):
    resp = client.get(
        f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos",
        params={"sort": "oos_sharpe", "order": "desc", "offset": 0, "limit": 1},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2
    assert data["limit"] == 1
    assert len(data["combos"]) == 1
    assert data["combos"][0]["combo_id"] == "c2"
    assert data["_meta"]["enrich_status"] == "ready"
    assert "oos_sharpe" in data["combos"][0]


def test_combo_detail(client):
    resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c1")
    assert resp.status_code == 200
    data = resp.json()
    assert data["combo_id"] == "c1"
    assert data["factors"] == ["momentum_20"]
    assert data["metrics"]["total_trades"] == 4
    assert data["trade_count"] == 4


def test_combo_equity_series(client):
    resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c1/equity")
    assert resp.status_code == 200
    data = resp.json()
    assert data["combo_id"] == "c1"
    assert data["lane_id"] == LANE_ID
    assert data["run_id"] == RUN_ID
    assert len(data["series"]) > 0
    point = data["series"][0]
    assert "date" in point
    assert "nav" in point
    assert "equity" in point
    assert point["nav"] == 1.0
    assert "sharpe" in data["metrics"]
    assert "ann_return" in data["metrics"]
    assert "max_dd" in data["metrics"]


def test_combo_equity_series_second_combo(client):
    """Parallel compare drawer fetches one equity payload per selected combo."""
    resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c2/equity")
    assert resp.status_code == 200
    data = resp.json()
    assert data["combo_id"] == "c2"
    assert len(data["series"]) > 0
    assert all("date" in p and "nav" in p for p in data["series"])


def test_run_not_found(client):
    resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/missing-run")
    assert resp.status_code == 404


def test_combo_detail_includes_marginal_when_file_exists(client, tmp_path):
    analysis_dir = (
        FIXTURE_ROOT
        / "lanes"
        / LANE_ID
        / "runs"
        / RUN_ID
        / "analysis"
    )
    analysis_dir.mkdir(parents=True, exist_ok=True)
    marginal_path = analysis_dir / "marginal_c1.json"
    payload = {
        "combo_id": "c1",
        "baseline_sharpe": 1.2,
        "contributions": [{"factor": "momentum_20", "sharpe_without": 0.8, "delta_sharpe": 0.4}],
    }
    marginal_path.write_text(json.dumps(payload), encoding="utf-8")
    try:
        resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c1")
        assert resp.status_code == 200
        data = resp.json()
        assert data["marginal"]["baseline_sharpe"] == 1.2
        assert len(data["marginal"]["contributions"]) == 1
    finally:
        marginal_path.unlink(missing_ok=True)
        if analysis_dir.exists() and not any(analysis_dir.iterdir()):
            analysis_dir.rmdir()


def test_combo_ic_endpoint(client):
    analysis_dir = (
        FIXTURE_ROOT
        / "lanes"
        / LANE_ID
        / "runs"
        / RUN_ID
        / "analysis"
    )
    analysis_dir.mkdir(parents=True, exist_ok=True)
    ic_path = analysis_dir / "ic_c1.json"
    payload = {
        "combo_id": "c1",
        "ic_mean": 0.05,
        "ic_std": 0.02,
        "ic_ir": 2.5,
        "quintile_spread": 0.01,
        "n_days": 10,
        "daily_ic": [{"date": "2024-01-02", "ic": 0.04}],
    }
    ic_path.write_text(json.dumps(payload), encoding="utf-8")
    try:
        resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c1/ic")
        assert resp.status_code == 200
        data = resp.json()
        assert data["combo_id"] == "c1"
        assert data["ic_mean"] == 0.05
        assert data["ic_ir"] == 2.5
        assert data["quintile_spread"] == 0.01
    finally:
        ic_path.unlink(missing_ok=True)
        if analysis_dir.exists() and not any(analysis_dir.iterdir()):
            analysis_dir.rmdir()


def test_combo_ic_not_found(client):
    resp = client.get(f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c1/ic")
    assert resp.status_code == 404


def test_combo_regime_ic_endpoint(client):
    analysis_dir = (
        FIXTURE_ROOT
        / "lanes"
        / LANE_ID
        / "runs"
        / RUN_ID
        / "analysis"
    )
    analysis_dir.mkdir(parents=True, exist_ok=True)
    regime_path = analysis_dir / "regime_ic_c1.json"
    payload = {
        "combo_id": "c1",
        "regime_set": "ma20_breadth_v1",
        "overall": {"ic_mean": 0.03, "positive_ic_ratio": 0.58, "n_days": 100},
        "by_regime": {
            "breadth_high": {"ic_mean": 0.05, "ic_ir": 0.7, "positive_ic_ratio": 0.65, "n_days": 60},
            "breadth_low": {"ic_mean": -0.01, "ic_ir": -0.1, "positive_ic_ratio": 0.45, "n_days": 40},
        },
        "rolling": {"windows": [], "summary": {}},
        "yearly": {},
    }
    regime_path.write_text(json.dumps(payload), encoding="utf-8")
    try:
        resp = client.get(
            f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c1/regime-ic"
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["combo_id"] == "c1"
        assert "breadth_high" in data["by_regime"]
        assert "breadth_low" in data["by_regime"]
    finally:
        regime_path.unlink(missing_ok=True)
        if analysis_dir.exists() and not any(analysis_dir.iterdir()):
            analysis_dir.rmdir()


def test_combo_regime_ic_not_found(client):
    resp = client.get(
        f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c1/regime-ic"
    )
    assert resp.status_code == 404


def test_list_lanes_still_works(client):
    resp = client.get("/api/research/lanes")
    assert resp.status_code == 200
    assert LANE_ID in resp.json()["lanes"]


def test_list_runs_includes_window_fields(client):
    resp = client.get(f"/api/research/lanes/{LANE_ID}/runs")
    assert resp.status_code == 200
    runs = resp.json()["runs"]
    assert any(r["run_id"] == RUN_ID for r in runs)
    match = next(r for r in runs if r["run_id"] == RUN_ID)
    assert match["window_start"] == "2024-01-02"
    assert match["window_end"] == "2024-01-05"


def test_combo_weights_endpoint(client):
    analysis_dir = (
        FIXTURE_ROOT
        / "lanes"
        / LANE_ID
        / "runs"
        / RUN_ID
        / "analysis"
    )
    analysis_dir.mkdir(parents=True, exist_ok=True)
    weights_path = analysis_dir / "weights_c2.json"
    payload = {
        "combo_id": "c2",
        "factors": ["adx_14", "vol_breakout_20"],
        "disclaimer": "OOS Sharpe is reported for display only; not used in search.",
        "equal_weight": {
            "weights": [0.5, 0.5],
            "is_sharpe": 0.6,
            "oos_sharpe": 1.2,
        },
        "optimized": {
            "weights": [0.7, 0.3],
            "is_sharpe": 0.75,
            "oos_sharpe": 1.1,
        },
    }
    weights_path.write_text(json.dumps(payload), encoding="utf-8")
    try:
        resp = client.get(
            f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c2/weights"
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["combo_id"] == "c2"
        assert data["equal_weight"]["weights"] == [0.5, 0.5]
        assert data["optimized"]["weights"] == [0.7, 0.3]
        assert "disclaimer" in data
    finally:
        weights_path.unlink(missing_ok=True)
        if analysis_dir.exists() and not any(analysis_dir.iterdir()):
            analysis_dir.rmdir()


def test_combo_weights_not_found(client):
    resp = client.get(
        f"/api/research/lanes/{LANE_ID}/runs/{RUN_ID}/combos/c1/weights"
    )
    assert resp.status_code == 404


def test_runs_compare_includes_top_combos_and_audit_fields(client, tmp_path):
    import shutil

    import pandas as pd

    run_b_id = "2024-06-02T10_00_e2e_final"
    src = FIXTURE_ROOT / "lanes" / LANE_ID / "runs" / RUN_ID
    dst = FIXTURE_ROOT / "lanes" / LANE_ID / "runs" / run_b_id
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    manifest = json.loads((dst / "manifest.json").read_text(encoding="utf-8"))
    manifest["validation_status"] = "passed"
    manifest["n_combos"] = 2
    (dst / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    df = pd.read_parquet(dst / "results.parquet")
    df.loc[df["combo_id"] == "c1", "oos_sharpe"] = 0.3
    df.loc[df["combo_id"] == "c2", "oos_sharpe"] = 0.9
    df.to_parquet(dst / "results.parquet", index=False)

    try:
        resp = client.get(
            f"/api/research/lanes/{LANE_ID}/runs/compare",
            params={"run_a": RUN_ID, "run_b": run_b_id},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["run_a"]["run_id"] == RUN_ID
        assert data["run_b"]["run_id"] == run_b_id
        assert data["run_a"]["validation_status"] == "pending"
        assert data["run_b"]["validation_status"] == "passed"
        assert data["run_a"]["n_combos"] == 2
        assert len(data["run_a"]["top_combos"]) == 2
        assert data["run_a"]["top_combos"][0]["combo_id"] == "c2"
        assert "delta" in data
    finally:
        shutil.rmtree(dst, ignore_errors=True)


def test_runs_compare_fallback_sort_without_oos_sharpe(client, tmp_path):
    import shutil

    import pandas as pd

    run_b_id = "2024-06-03T10_00_fallback"
    src = FIXTURE_ROOT / "lanes" / LANE_ID / "runs" / RUN_ID
    dst = FIXTURE_ROOT / "lanes" / LANE_ID / "runs" / run_b_id
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    df = pd.read_parquet(dst / "results.parquet")
    df = df.drop(columns=["oos_sharpe", "is_sharpe"])
    df.loc[df["combo_id"] == "c1", "sharpe"] = 0.4
    df.loc[df["combo_id"] == "c2", "sharpe"] = 1.1
    df.to_parquet(dst / "results.parquet", index=False)

    try:
        resp = client.get(
            f"/api/research/lanes/{LANE_ID}/runs/compare",
            params={"run_a": RUN_ID, "run_b": run_b_id},
        )
        assert resp.status_code == 200
        top = resp.json()["run_b"]["top_combos"]
        assert top[0]["combo_id"] == "c2"
    finally:
        shutil.rmtree(dst, ignore_errors=True)
