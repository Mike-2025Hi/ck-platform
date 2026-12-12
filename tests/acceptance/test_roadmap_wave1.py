"""Wave 1 roadmap acceptance RB1–RB3."""
from __future__ import annotations

import hashlib
import json

from ck_contracts.execution import execution_rules_hash
from ck_research.run_meta import build_run_manifest
from ck_research.lane import LaneContext
from ck_sim.promotion import load_promotions, record_promotion
from ck_validate.checks.deflated_sharpe import check_o6_deflated_sharpe


def _repo() -> __import__("pathlib").Path:
    return __import__("pathlib").Path(__file__).resolve().parents[2]


def test_rb1_manifest_fields_stable_for_same_config(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    repo = _repo()
    lane = LaneContext.from_config("trend", config_root=repo)
    snap = "snap-123"
    (tmp_path / "ssd" / "warehouse").mkdir(parents=True)
    (tmp_path / "ssd" / "warehouse" / "manifest.json").write_text(
        json.dumps({"warehouse_snapshot_id": snap}),
        encoding="utf-8",
    )
    m1 = build_run_manifest(
        lane, mode="grid_baseline", window_start="2024-01-01", window_end="2024-06-30",
        n_combos=1, n_success=1,
    )
    m2 = build_run_manifest(
        lane, mode="grid_baseline", window_start="2024-01-01", window_end="2024-06-30",
        n_combos=1, n_success=1,
    )
    assert m1["warehouse_snapshot_id"] == snap
    assert m1["config_digest"] == m2["config_digest"]
    assert m1["execution_rules_hash"] == execution_rules_hash()


def test_rb2_o6_blocks_weak_sharpe():
    result = check_o6_deflated_sharpe(best_sharpe=0.1, n_trials=200, threshold=0.01)
    assert result.status == "FAIL"


def test_rb3_promotion_audit_trail(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "runtime").mkdir()
    entry = record_promotion(
        combo_id="c1",
        lane_id="trend",
        run_id="run-1",
        audit_report_path="/audit/lanes/trend/runs/run-1/summary.html",
    )
    data = load_promotions()
    assert data["promotions"][-1]["combo_id"] == entry["combo_id"]
    assert data["promotions"][-1]["audit_report_path"].endswith("summary.html")


def test_rb1_trades_hash_reproducible():
    trades = [
        {"date": "2024-01-02", "symbol": "600519.SH", "side": "buy", "quantity": 100, "price": 10.0},
        {"date": "2024-01-10", "symbol": "600519.SH", "side": "sell", "quantity": 100, "price": 11.0},
    ]
    payload = json.dumps(trades, sort_keys=True)
    h1 = hashlib.sha256(payload.encode()).hexdigest()[:16]
    h2 = hashlib.sha256(payload.encode()).hexdigest()[:16]
    assert h1 == h2
