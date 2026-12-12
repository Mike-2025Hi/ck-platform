import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from ck_data.backfill import run_backfill
from ck_data.cleaner import DataCleaner
from ck_contracts.paths import resolve_local_path


@pytest.fixture
def storage_env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    yield tmp
    shutil.rmtree(tmp)


def test_backfill_writes_manifest(storage_env):
    frame = pd.DataFrame([
        {
            "symbol": "600519.SH",
            "date": "2024-01-02",
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 1000,
            "amount": 1e5,
        }
    ])
    cleaner = DataCleaner()
    with patch("ck_data.backfill.fetch_clean_save", return_value=(frame, cleaner)):
        code = run_backfill(
            source="baostock",
            domain="daily",
            start="2024-01-01",
            end="2024-01-31",
            symbols=["600519.SH"],
        )
    assert code == 0
    manifest_path = resolve_local_path("backfill", "manifest.json")
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert payload["status"] == "success"
    assert "latest_backfill_id" in payload


def test_backfill_requires_symbols(storage_env):
    code = run_backfill(
        source="baostock",
        domain="daily",
        start="2024-01-01",
        end="2024-01-31",
    )
    assert code == 3
