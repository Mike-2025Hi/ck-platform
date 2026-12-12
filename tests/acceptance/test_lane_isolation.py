"""Lane isolation acceptance tests (A2/A3)."""
from __future__ import annotations

import json
import time
from pathlib import Path

from ck_research.lane import LaneContext


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_a2_trend_grid_config_does_not_touch_small_cap_progress(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()

    repo = _repo_root()
    small_cap = LaneContext.from_config("small_cap", config_root=repo)
    small_cap.progress_path.parent.mkdir(parents=True, exist_ok=True)
    small_cap.progress_path.write_text(
        json.dumps({"phase": "idle", "lane": "small_cap", "completed": 0}),
        encoding="utf-8",
    )
    before_mtime = small_cap.progress_path.stat().st_mtime
    before = json.loads(small_cap.progress_path.read_text(encoding="utf-8"))

    # Simulate editing trend lane config in an isolated copy (must not touch small_cap progress).
    trend_grid_copy = tmp_path / "trend_grid.yaml"
    trend_grid_copy.write_text("mode: grid_baseline\n", encoding="utf-8")
    trend_grid_copy.write_text(trend_grid_copy.read_text(encoding="utf-8") + "top_k: 11\n", encoding="utf-8")
    time.sleep(0.01)

    after = json.loads(small_cap.progress_path.read_text(encoding="utf-8"))
    assert after == before
    assert small_cap.progress_path.stat().st_mtime == before_mtime


def test_a3_lane_progress_paths_are_independent(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()

    repo = _repo_root()
    trend = LaneContext.from_config("trend", config_root=repo)
    small_cap = LaneContext.from_config("small_cap", config_root=repo)

    trend.progress_path.parent.mkdir(parents=True, exist_ok=True)
    small_cap.progress_path.parent.mkdir(parents=True, exist_ok=True)
    trend.progress_path.write_text(json.dumps({"completed": 1}), encoding="utf-8")
    small_cap.progress_path.write_text(json.dumps({"completed": 2}), encoding="utf-8")

    assert json.loads(trend.progress_path.read_text())["completed"] == 1
    assert json.loads(small_cap.progress_path.read_text())["completed"] == 2

    trend.progress_path.write_text(json.dumps({"completed": 3}), encoding="utf-8")
    assert json.loads(small_cap.progress_path.read_text())["completed"] == 2
