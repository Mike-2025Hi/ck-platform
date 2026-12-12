import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from ck_data.cleaner import DataCleaner
from ck_data.ingest import run_ingest
from ck_data.manifest import append_manifest_record, read_manifest
from ck_contracts.paths import StoragePaths


@pytest.fixture
def storage_env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    ssd = tmp / "ssd"
    runtime = tmp / "runtime"
    ssd.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(ssd))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    yield tmp
    shutil.rmtree(tmp)


def _sample_frame():
    return pd.DataFrame([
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


def test_ingest_writes_manifest_and_last_refresh(storage_env, tmp_path):
    config = tmp_path / "ingest.yaml"
    config.write_text(
        "mode: incremental\nsource: baostock\nuniverse:\n  symbols:\n    - 600519.SH\n",
        encoding="utf-8",
    )
    cleaner = DataCleaner()
    with patch("ck_data.ingest.fetch_clean_save", return_value=(_sample_frame(), cleaner)):
        code = run_ingest(config)
    assert code == 0

    paths = StoragePaths.from_env()
    manifest = read_manifest(paths)
    assert manifest.get("latest_ingest_id")
    assert manifest["records"][-1]["domain_row_counts"]["daily"] >= 0

    last_refresh = json.loads(
        (paths.local_root / "ingest" / "last_refresh.json").read_text(encoding="utf-8")
    )
    assert last_refresh["status"] == "success"


def test_ingest_fails_when_latest_day_incomplete(storage_env, tmp_path):
    config = tmp_path / "ingest.yaml"
    config.write_text(
        "mode: incremental\nsource: baostock\nuniverse:\n  symbols:\n    - 600519.SH\n",
        encoding="utf-8",
    )
    cleaner = DataCleaner()
    wh = MagicMock()
    wh.last_available_date.return_value = "2024-01-02"
    wh.get_symbols_complete_for_range.return_value = set()

    with (
        patch("ck_data.ingest.Warehouse", return_value=wh),
        patch("ck_data.ingest.resolve_universe", return_value=["600519.SH"]),
        patch("ck_data.ingest.fetch_clean_save", return_value=(_sample_frame(), cleaner)),
        patch("ck_data.ingest.last_complete_date", return_value="2024-01-01"),
    ):
        code = run_ingest(config)

    assert code == 7


def test_manifest_append(storage_env):
    paths = StoragePaths.from_env()
    append_manifest_record(
        paths,
        ingest_id="test-001",
        run_type="ingest",
        domain_row_counts={"daily": 42},
    )
    manifest = read_manifest(paths)
    assert manifest["warehouse_snapshot_id"] == "test-001"
    assert manifest["records"][-1]["domain_row_counts"]["daily"] == 42
