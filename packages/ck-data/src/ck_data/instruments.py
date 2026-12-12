"""Instrument master (R-03)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from ck_contracts.paths import StoragePaths


def instruments_path(paths: StoragePaths | None = None) -> Path:
    storage = paths or StoragePaths.from_env()
    return storage.warehouse_root / "meta" / "instruments.parquet"


def build_instruments_from_daily(daily: pd.DataFrame) -> pd.DataFrame:
    if daily.empty:
        return pd.DataFrame(columns=["symbol", "list_date", "delist_date", "board", "is_st"])
    df = daily.copy()
    df["date"] = pd.to_datetime(df["date"])
    rows = []
    for sym, sub in df.groupby("symbol"):
        sub = sub.sort_values("date")
        code = sym.split(".")[0]
        board = "STAR" if code.startswith("688") else ("CHINEXT" if code.startswith("3") else "MAIN")
        last = sub.iloc[-1]
        rows.append({
            "symbol": sym,
            "list_date": str(sub.iloc[0]["date"].date()),
            "delist_date": None,
            "board": board,
            "is_st": bool(last.get("_is_st", False)),
        })
    return pd.DataFrame(rows)


def write_instruments(daily: pd.DataFrame, paths: StoragePaths | None = None) -> Path:
    path = instruments_path(paths)
    path.parent.mkdir(parents=True, exist_ok=True)
    build_instruments_from_daily(daily).to_parquet(path, index=False)
    return path


def load_instruments(paths: StoragePaths | None = None) -> pd.DataFrame:
    path = instruments_path(paths)
    if not path.exists():
        return pd.DataFrame()
    return pd.read_parquet(path)
