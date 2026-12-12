"""Reconcile tests (RB6)."""
import gzip
import json

import pandas as pd

from ck_validate.reconcile import reconcile_week, write_reconcile_report


def test_rb6_reconcile_passes_when_trades_match(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()

    lane = "trend"
    run_id = "2024-06-03T10_00_grid"
    run_dir = tmp_path / "ssd" / "backtest" / "lanes" / lane / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(json.dumps({"run_id": run_id}), encoding="utf-8")
    pd.DataFrame([{"combo_id": "c1", "total_return": 0.1}]).to_parquet(run_dir / "results.parquet")
    (run_dir / "details").mkdir()
    trades = [
        {"date": "2024-06-03", "symbol": "600519.SH", "side": "buy", "quantity": 100},
        {"date": "2024-06-05", "symbol": "600519.SH", "side": "sell", "quantity": 100},
    ]
    with gzip.open(run_dir / "details" / "c1.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"combo_id": "c1", "trades": trades}, f)

    sim_dir = tmp_path / "runtime" / "sim" / "trend_main"
    sim_dir.mkdir(parents=True)
    (sim_dir / "trades.json").write_text(json.dumps({"trades": trades}), encoding="utf-8")

    report = reconcile_week(lane, "trend_main", week="2024-06-03", run_id=run_id)
    assert report.overall == "PASS"
    assert report.drift_ratio == 0.0
    path = write_reconcile_report(report)
    assert path.exists()
