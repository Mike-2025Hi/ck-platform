import json
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from click.testing import CliRunner

from ck_research.runner import run_grid_baseline


@pytest.fixture
def env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    refresh = tmp / "runtime" / "ingest" / "last_refresh.json"
    refresh.parent.mkdir(parents=True)
    refresh.write_text(
        json.dumps({
            "last_success_date": (date.today() - timedelta(days=1)).isoformat(),
            "status": "success",
        }),
        encoding="utf-8",
    )
    yield tmp
    shutil.rmtree(tmp)


def _price_frame():
    rows = []
    for i in range(40):
        rows.append({
            "date": f"2024-01-{i % 28 + 1:02d}",
            "symbol": "600519.SH",
            "open": 100 + i,
            "high": 101 + i,
            "low": 99 + i,
            "close": 100 + i,
            "volume": 1e6,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
        rows.append({
            "date": f"2024-01-{i % 28 + 1:02d}",
            "symbol": "000001.SZ",
            "open": 50 + i * 0.5,
            "high": 51 + i * 0.5,
            "low": 49 + i * 0.5,
            "close": 50 + i * 0.5,
            "volume": 1e6,
            "amount": 1e8,
            "_limit_status": "normal",
            "_is_st": False,
            "_is_corrupt": False,
        })
    return pd.DataFrame(rows)


def test_grid_baseline_updates_progress_and_pending(env):
    repo = Path(__file__).resolve().parents[3]
    with patch("ck_research.runner._load_price_data", return_value=(_price_frame(), None)):
        code = run_grid_baseline("trend", config_root=repo)
    assert code == 0

    progress = json.loads(
        (Path(env) / "runtime" / "research" / "lanes" / "trend" / "progress.json").read_text()
    )
    assert progress["phase"] == "done"
    assert progress["run_id"]

    pending = json.loads(
        (
            Path(env) / "runtime" / "research" / "lanes" / "trend" / "pending_validation.json"
        ).read_text()
    )
    assert pending["runs"]


def test_cli_run_grid(env):
    from ck_research.__main__ import main

    with patch("ck_research.runner._load_price_data", return_value=(_price_frame(), None)):
        runner = CliRunner()
        result = runner.invoke(main, ["run", "--lane", "trend", "--mode", "grid_baseline"])
    assert result.exit_code == 0
