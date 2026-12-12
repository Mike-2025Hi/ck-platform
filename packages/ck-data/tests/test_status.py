import json
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import pytest
from click.testing import CliRunner

from ck_data.manifest import append_manifest_record
from ck_data.pipeline import load_last_refresh, write_last_refresh
from ck_contracts.paths import StoragePaths
from ck_data.warehouse import Warehouse


@pytest.fixture
def storage_env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    yield tmp
    shutil.rmtree(tmp)


def test_status_json_output(storage_env):
    paths = StoragePaths.from_env()
    w = Warehouse(paths=paths)
    w.save_daily(pd.DataFrame([
        {
            "date": "2024-01-15",
            "symbol": "600519.SH",
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 1000,
            "amount": 1e5,
        }
    ]))
    write_last_refresh(success_date="2024-01-15", status="success")
    append_manifest_record(
        paths,
        ingest_id="ing-1",
        run_type="ingest",
        domain_row_counts={"daily": 1},
    )

    from ck_data.__main__ import main

    runner = CliRunner()
    result = runner.invoke(main, ["status", "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["latest_trade_date"] == "2024-01-15"
    assert payload["warehouse_snapshot_id"] == "ing-1"
    assert load_last_refresh()["last_success_date"] == "2024-01-15"
