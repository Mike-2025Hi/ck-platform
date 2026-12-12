"""Warehouse T+1 price fallback for display (read-only, no ck-data import)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from ck_contracts.paths import StoragePaths


def _latest_partition_parquet(warehouse_root: Path) -> Path | None:
    daily_dir = warehouse_root / "daily"
    if not daily_dir.exists():
        return None
    best: tuple[int, int, Path] | None = None
    for year_dir in daily_dir.iterdir():
        if not year_dir.is_dir():
            continue
        try:
            year = int(year_dir.name)
        except ValueError:
            continue
        for parq in year_dir.glob("*.parquet"):
            try:
                month = int(parq.stem)
            except ValueError:
                continue
            key = (year, month)
            if best is None or key > (best[0], best[1]):
                best = (year, month, parq)
    return best[2] if best else None


def load_warehouse_snapshots(symbols: list[str]) -> dict[str, dict]:
    """Latest daily bar per symbol from newest warehouse partition."""
    if not symbols:
        return {}
    root = StoragePaths.from_env().warehouse_root
    parq = _latest_partition_parquet(root)
    if parq is None:
        return {}
    try:
        df = pd.read_parquet(
            parq,
            columns=["symbol", "date", "close", "preclose", "pct_chg"],
        )
    except Exception:
        return {}
    if df.empty:
        return {}
    sym_set = set(symbols)
    df = df[df["symbol"].isin(sym_set)].copy()
    if df.empty:
        return {}
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["symbol", "date"])
    out: dict[str, dict] = {}
    for sym, sub in df.groupby("symbol"):
        row = sub.iloc[-1]
        close = float(row["close"])
        preclose = float(row.get("preclose") or 0)
        pct = row.get("pct_chg")
        if pd.isna(pct) and preclose > 0:
            pct = (close / preclose - 1) * 100
        out[str(sym)] = {
            "price": round(close, 2),
            "change_pct": round(float(pct), 2) if pd.notna(pct) else 0.0,
            "date": row["date"].strftime("%Y-%m-%d"),
        }
    return out


def merge_quote_fields(
    symbol: str,
    *,
    quotes: dict,
    warehouse: dict[str, dict],
) -> dict:
    """Prefer live quotes; fall back to warehouse T+1 for price/change."""
    q = quotes.get(symbol, {})
    price = float(q.get("price") or 0)
    name = q.get("name", "")
    change_pct = float(q.get("change_pct") or 0)
    price_source = "quotes" if price > 0 else "none"
    if price <= 0:
        wh = warehouse.get(symbol, {})
        if wh.get("price"):
            price = float(wh["price"])
            change_pct = float(wh.get("change_pct") or 0)
            price_source = "warehouse"
    return {
        "name": name,
        "price": round(price, 2),
        "change_pct": round(change_pct, 2),
        "price_source": price_source,
        "update_time": q.get("update_time", ""),
    }
