import shutil
import tempfile
from pathlib import Path

import pytest

from ck_research.lane import LaneContext
from ck_research.run_meta import build_run_manifest
from ck_research.store import ResultStore
from ck_research.worker import EvalResult


@pytest.fixture
def env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    yield tmp
    shutil.rmtree(tmp)


def test_save_run_writes_manifest_and_pending(env):
    repo = Path(__file__).resolve().parents[3]
    lane = LaneContext.from_config("trend", config_root=repo)
    store = ResultStore(lane)
    manifest = build_run_manifest(
        lane,
        mode="grid_baseline",
        window_start="2024-01-01",
        window_end="2024-06-30",
        n_combos=1,
        n_success=1,
    )
    results = [
        EvalResult(
            combo_id="c1",
            strategy_id="trend",
            factors=["momentum_20"],
            window_start="2024-01-01",
            window_end="2024-06-30",
            metrics={"total_return": 0.05},
            trades=[],
        )
    ]
    run_id = store.save_run(manifest, results)
    saved = store.load_run_manifest(run_id)
    assert saved["validation_status"] == "pending"
    assert saved["git_commit"]
    assert saved["config_digest"]
    assert saved["execution_rules_hash"]

    pending = store.load_pending_validation()
    assert pending["runs"][-1]["run_id"] == run_id
    assert pending["runs"][-1]["status"] == "pending"


def test_build_run_manifest_includes_r02_fields(env):
    repo = Path(__file__).resolve().parents[3]
    lane = LaneContext.from_config("trend", config_root=repo)
    manifest = build_run_manifest(
        lane,
        mode="grid_baseline",
        window_start="2024-01-01",
        window_end="2024-06-30",
        n_combos=2,
        n_success=2,
    )
    for key in ("git_commit", "config_digest", "execution_rules_hash", "validation_status"):
        assert key in manifest
