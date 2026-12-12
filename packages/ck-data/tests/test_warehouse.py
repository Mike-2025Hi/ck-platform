import shutil
import tempfile
from pathlib import Path

import pandas as pd
from ck_contracts.paths import StoragePaths

from ck_data.warehouse import Warehouse, WarehouseReader, WarehouseWriter


def _make_paths(base: Path) -> StoragePaths:
    return StoragePaths(
        ssd_root=base,
        local_root=base / "runtime",
        logs_root=base / "logs",
        warehouse_root=base / "warehouse",
        backtest_root=base / "backtest",
        audit_root=base / "audit",
    )


def _sample_daily(symbol: str = "600519.SH", date: str = "2024-01-15", close: float = 1805):
    return {
        "date": date,
        "symbol": symbol,
        "open": close - 5,
        "high": close + 5,
        "low": close - 10,
        "close": close,
        "volume": 1_000_000,
        "amount": 1.8e9,
    }


def test_save_and_load_daily():
    tmp = Path(tempfile.mkdtemp())
    try:
        w = Warehouse(root_dir=tmp)
        df = pd.DataFrame([
            _sample_daily(close=1805),
            _sample_daily(date="2024-01-16", close=1815),
            _sample_daily(symbol="000001.SZ", date="2024-02-01", close=1205),
        ])
        w.save_daily(df)

        loaded = w.load_daily(["600519.SH"], "2024-01-01", "2024-01-31")
        assert len(loaded) == 2
        assert list(loaded["close"]) == [1805, 1815]

        loaded2 = w.load_daily(["000001.SZ"], "2024-02-01", "2024-02-01")
        assert len(loaded2) == 1
        assert loaded2.iloc[0]["close"] == 1205
    finally:
        shutil.rmtree(tmp)


def test_load_daily_empty_warehouse():
    tmp = Path(tempfile.mkdtemp())
    try:
        w = Warehouse(root_dir=tmp)
        result = w.load_daily(["600519.SH"], "2024-01-01", "2024-12-31")
        assert result.empty
    finally:
        shutil.rmtree(tmp)


def test_save_daily_incremental():
    tmp = Path(tempfile.mkdtemp())
    try:
        w = Warehouse(root_dir=tmp)
        w.save_daily(pd.DataFrame([_sample_daily()]))
        w.save_daily(pd.DataFrame([_sample_daily(date="2024-01-16", close=1815)]))
        loaded = w.load_daily(["600519.SH"], "2024-01-01", "2024-01-31")
        assert len(loaded) == 2
    finally:
        shutil.rmtree(tmp)


def test_save_daily_overwrite_duplicate():
    tmp = Path(tempfile.mkdtemp())
    try:
        w = Warehouse(root_dir=tmp)
        w.save_daily(pd.DataFrame([_sample_daily()]))
        w.save_daily(pd.DataFrame([_sample_daily(close=9999)]))
        loaded = w.load_daily(["600519.SH"], "2024-01-01", "2024-01-31")
        assert len(loaded) == 1
        assert loaded.iloc[0]["close"] == 9999
    finally:
        shutil.rmtree(tmp)


def test_load_daily_nonexistent_symbol():
    tmp = Path(tempfile.mkdtemp())
    try:
        w = Warehouse(root_dir=tmp)
        w.save_daily(pd.DataFrame([_sample_daily()]))
        result = w.load_daily(["999999.SZ"], "2024-01-01", "2024-12-31")
        assert result.empty
    finally:
        shutil.rmtree(tmp)


def test_load_daily_narrow_date_range():
    tmp = Path(tempfile.mkdtemp())
    try:
        w = Warehouse(root_dir=tmp)
        w.save_daily(pd.DataFrame([
            _sample_daily(close=1805),
            _sample_daily(date="2024-01-16", close=1815),
        ]))
        loaded = w.load_daily(["600519.SH"], "2024-01-16", "2024-01-16")
        assert len(loaded) == 1
        assert loaded.iloc[0]["close"] == 1815
    finally:
        shutil.rmtree(tmp)


def test_save_daily_multi_year():
    tmp = Path(tempfile.mkdtemp())
    try:
        w = Warehouse(root_dir=tmp)
        w.save_daily(pd.DataFrame([
            _sample_daily(date="2023-12-29", close=1705),
            _sample_daily(date="2024-01-02", close=1715),
        ]))
        loaded = w.load_daily(["600519.SH"], "2023-12-01", "2024-01-31")
        assert len(loaded) == 2
    finally:
        shutil.rmtree(tmp)


def test_load_daily_extended_merges_archive_and_local():
    tmp = Path(tempfile.mkdtemp())
    try:
        paths = _make_paths(Path(tmp))
        w = Warehouse(paths=paths)

        archive_dir = paths.warehouse_root / "archive" / "daily_pre2020" / "2019"
        archive_dir.mkdir(parents=True)
        pd.DataFrame([{
            "date": "2019-12-31",
            "symbol": "600519.SH",
            "open": 900,
            "high": 910,
            "low": 890,
            "close": 905,
            "volume": 1,
            "amount": 1.0,
        }]).to_parquet(archive_dir / "12.parquet", index=False)

        w.save_daily(pd.DataFrame([{
            "date": "2020-01-02",
            "symbol": "600519.SH",
            "open": 1000,
            "high": 1010,
            "low": 990,
            "close": 1005,
            "volume": 2,
            "amount": 2.0,
        }]))

        df = w.load_daily_extended(["600519.SH"], "2019-01-01", "2020-01-31")
        assert len(df) == 2
        assert set(pd.to_datetime(df["date"]).dt.year) == {2019, 2020}
    finally:
        shutil.rmtree(tmp)


def test_reader_and_writer_facades():
    tmp = Path(tempfile.mkdtemp())
    try:
        paths = _make_paths(Path(tmp))
        writer = WarehouseWriter(paths=paths)
        reader = WarehouseReader(paths=paths)

        writer.save_daily(pd.DataFrame([_sample_daily()]))
        loaded = reader.load_daily(["600519.SH"], "2024-01-01", "2024-01-31")
        assert len(loaded) == 1
    finally:
        shutil.rmtree(tmp)


def test_get_symbols_missing_valuation_flags_stale_max_date():
    tmp = Path(tempfile.mkdtemp())
    try:
        w = Warehouse(root_dir=tmp)
        w.save_daily(pd.DataFrame([
            _sample_daily(date="2024-01-15"),
            _sample_daily(date="2024-06-30"),
        ]))
        w.save_valuation(pd.DataFrame([
            {
                "date": "2024-06-01",
                "symbol": "600519.SH",
                "close": 100,
                "pe_ttm": 10,
                "pb_mrq": 1,
                "ps_ttm": 2,
            },
        ] * 250))
        missing = w.get_symbols_missing_valuation(since="2024-01-01", end="2024-06-30")
        assert "600519.SH" in missing
    finally:
        shutil.rmtree(tmp)
