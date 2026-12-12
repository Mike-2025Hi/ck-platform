import pandas as pd
import pytest

from ck_contracts.paths import StoragePaths
from ck_data.pipeline import consensus_last_date, last_consensus_warehouse_date
from ck_data.warehouse import Warehouse


def test_consensus_last_date_skips_partial_day():
    df = pd.DataFrame(
        [{"symbol": f"{i:06d}.SH", "date": "2026-06-05"} for i in range(10)]
        + [{"symbol": f"{i:06d}.SH", "date": "2026-06-08"} for i in range(2)]
    )
    last = consensus_last_date(df, min_coverage_ratio=0.8)
    assert str(last.date()) == "2026-06-05"


@pytest.fixture
def storage_env(monkeypatch, tmp_path):
    ssd = tmp_path / "ssd"
    runtime = tmp_path / "runtime"
    ssd.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(ssd))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    yield tmp_path


def test_last_consensus_warehouse_date(storage_env):
    paths = StoragePaths.from_env()
    part_dir = paths.warehouse_root / "daily" / "2026"
    part_dir.mkdir(parents=True)
    rows = (
        [{"symbol": f"{i:06d}.SH", "date": "2026-06-05"} for i in range(10)]
        + [{"symbol": f"{i:06d}.SH", "date": "2026-06-08"} for i in range(2)]
    )
    pd.DataFrame(rows).to_parquet(part_dir / "06.parquet", index=False)

    wh = Warehouse(paths=paths)
    assert last_consensus_warehouse_date(wh) == "2026-06-05"
