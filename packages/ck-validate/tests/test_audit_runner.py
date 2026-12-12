"""Integration test for audit runner."""
import gzip
import json
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from ck_validate.runner import audit_run


@pytest.fixture
def env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    yield tmp
    shutil.rmtree(tmp)


def test_audit_run_writes_summary_and_updates_pending(env):
    lane = "trend"
    run_id = "2024-01-01T12_00_grid_baseline"
    run_dir = env / "ssd" / "backtest" / "lanes" / lane / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({
            "run_id": run_id,
            "n_combos": 3,
            "window_start": "2024-01-01",
            "window_end": "2024-01-31",
            "validation_status": "pending",
        }),
        encoding="utf-8",
    )
    pd.DataFrame([{"combo_id": "c1", "total_return": 0.05}]).to_parquet(run_dir / "results.parquet")
    (run_dir / "details").mkdir()
    with gzip.open(run_dir / "details" / "c1.json.gz", "wt", encoding="utf-8") as f:
        json.dump({
            "combo_id": "c1",
            "trades": [
                {"date": "2024-01-02", "symbol": "600519.SH", "side": "buy", "commission": 5.0},
            ],
        }, f)

    pending = env / "runtime" / "research" / "lanes" / lane / "pending_validation.json"
    pending.parent.mkdir(parents=True)
    pending.write_text(json.dumps({"runs": [{"run_id": run_id, "status": "pending"}]}), encoding="utf-8")

    audit_run(
        lane,
        run_id,
        audit_options={
            "skip_o6": True,
            "full_metric": 0.2,
            "lag_metric": 0.15,
            "is_metric": 0.1,
            "oos_metric": 0.08,
            "stressed_metric": 0.05,
        },
    )
    summary = env / "ssd" / "audit" / "lanes" / lane / "runs" / run_id / "summary.html"
    assert summary.exists()
    payload = json.loads(pending.read_text(encoding="utf-8"))
    assert payload["runs"][0]["status"] in {"validated", "failed"}
