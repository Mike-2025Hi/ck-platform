import json
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from ck_contracts.paths import StoragePaths
from ck_data.migrate import plan_migrate, run_migrate
from ck_data.pipeline import load_last_refresh


@pytest.fixture
def storage_env(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp / "runtime"))
    (tmp / "ssd").mkdir()
    (tmp / "runtime").mkdir()
    yield tmp
    shutil.rmtree(tmp)


def _write_mini_parquet(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {
                "date": "2024-01-02",
                "symbol": "600519.SH",
                "close": 100.0,
                "volume": 1000,
                "amount": 1e5,
            }
        ]
    ).to_parquet(path, index=False)


def test_plan_migrate_dry_run_lists_partitions(storage_env):
    qe_root = storage_env / "qe"
    src = qe_root / "data" / "warehouse" / "daily" / "2024" / "01.parquet"
    _write_mini_parquet(src)

    plan = plan_migrate(
        quant_engine_root=qe_root,
        archive_root=None,
        domains=["daily"],
        dry_run=True,
    )
    assert plan["files_to_copy"] >= 1
    assert plan["bytes"] > 0
    assert plan["domains"]["daily"]["files"] >= 1


def test_migrate_requires_yes_without_dry_run(storage_env):
    qe_root = storage_env / "qe"
    _write_mini_parquet(qe_root / "data" / "warehouse" / "daily" / "2024" / "01.parquet")

    code = run_migrate(
        quant_engine_root=qe_root,
        archive_root=None,
        domains=["daily"],
        dry_run=False,
        yes=False,
    )
    assert code != 0


def test_migrate_copies_file(storage_env):
    qe_root = storage_env / "qe"
    src = qe_root / "data" / "warehouse" / "daily" / "2024" / "01.parquet"
    _write_mini_parquet(src)

    code = run_migrate(
        quant_engine_root=qe_root,
        archive_root=None,
        domains=["daily"],
        dry_run=False,
        yes=True,
    )
    assert code == 0

    paths = StoragePaths.from_env()
    dest = paths.warehouse_root / "daily" / "2024" / "01.parquet"
    assert dest.exists()
    assert dest.stat().st_size == src.stat().st_size


def test_migrate_writes_manifest_and_last_refresh(storage_env):
    qe_root = storage_env / "qe"
    src = qe_root / "data" / "warehouse" / "daily" / "2024" / "01.parquet"
    _write_mini_parquet(src)

    code = run_migrate(
        quant_engine_root=qe_root,
        archive_root=None,
        domains=["daily"],
        dry_run=False,
        yes=True,
    )
    assert code == 0

    paths = StoragePaths.from_env()
    manifest_path = paths.warehouse_root / "manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    migrate_records = [r for r in manifest.get("records", []) if r.get("type") == "migrate"]
    assert len(migrate_records) == 1
    assert migrate_records[0]["domain_row_counts"]["daily"] == 1

    refresh = load_last_refresh()
    assert refresh["last_success_date"] == "2024-01-02"
    assert refresh["status"] == "success"
