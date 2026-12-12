import json
import shutil
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from ck_research.lane import LaneContext


@pytest.fixture
def env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    yield tmp
    shutil.rmtree(tmp)


def test_lane_paths_do_not_overlap(env):
    repo = Path(__file__).resolve().parents[3]
    trend = LaneContext.from_config("trend", config_root=repo)
    small_cap = LaneContext.from_config("small_cap", config_root=repo)

    assert trend.kb_path != small_cap.kb_path
    assert trend.progress_path != small_cap.progress_path
    assert trend.runs_root != small_cap.runs_root
    assert "trend" in str(trend.kb_path)
    assert "small_cap" in str(small_cap.kb_path)


def test_preflight_rejects_missing_last_refresh(env):
    repo = Path(__file__).resolve().parents[3]
    ctx = LaneContext.from_config("trend", config_root=repo)
    ok, message = ctx.preflight_data(now=datetime(2024, 6, 1, tzinfo=timezone.utc))
    assert not ok
    assert "last_refresh" in message


def test_preflight_rejects_stale_refresh(env):
    repo = Path(__file__).resolve().parents[3]
    refresh = Path(env) / "runtime" / "ingest" / "last_refresh.json"
    refresh.parent.mkdir(parents=True)
    refresh.write_text(
        json.dumps({"last_success_date": "2024-01-01", "status": "success"}),
        encoding="utf-8",
    )
    ctx = LaneContext.from_config("trend", config_root=repo)
    with patch(
        "ck_research.lane.last_closed_trading_day",
        return_value=date(2024, 5, 31),
    ):
        ok, message = ctx.preflight_data(now=datetime(2024, 6, 1, tzinfo=timezone.utc))
    assert not ok
    assert "stale" in message


def test_preflight_accepts_fresh_refresh(env):
    repo = Path(__file__).resolve().parents[3]
    refresh = Path(env) / "runtime" / "ingest" / "last_refresh.json"
    refresh.parent.mkdir(parents=True)
    refresh.write_text(
        json.dumps({"last_success_date": "2024-05-31", "status": "success"}),
        encoding="utf-8",
    )
    ctx = LaneContext.from_config("trend", config_root=repo)
    with patch(
        "ck_research.lane.last_closed_trading_day",
        return_value=date(2024, 5, 31),
    ):
        ok, message = ctx.preflight_data(now=datetime(2024, 6, 1, tzinfo=timezone.utc))
    assert ok
    assert message == "ok"


def test_preflight_accepts_one_trading_day_stale(env):
    repo = Path(__file__).resolve().parents[3]
    refresh = Path(env) / "runtime" / "ingest" / "last_refresh.json"
    refresh.parent.mkdir(parents=True)
    refresh.write_text(
        json.dumps({"last_success_date": "2024-05-30", "status": "success"}),
        encoding="utf-8",
    )
    ctx = LaneContext.from_config("trend", config_root=repo)
    with patch(
        "ck_research.lane.last_closed_trading_day",
        return_value=date(2024, 5, 31),
    ):
        ok, message = ctx.preflight_data(now=datetime(2024, 6, 1, tzinfo=timezone.utc))
    assert ok
    assert message == "ok"


def test_preflight_rejects_two_trading_days_stale(env):
    repo = Path(__file__).resolve().parents[3]
    refresh = Path(env) / "runtime" / "ingest" / "last_refresh.json"
    refresh.parent.mkdir(parents=True)
    refresh.write_text(
        json.dumps({"last_success_date": "2024-05-29", "status": "success"}),
        encoding="utf-8",
    )
    ctx = LaneContext.from_config("trend", config_root=repo)
    with patch(
        "ck_research.lane.last_closed_trading_day",
        return_value=date(2024, 5, 31),
    ):
        ok, message = ctx.preflight_data(now=datetime(2024, 6, 1, tzinfo=timezone.utc))
    assert not ok
    assert "stale" in message
