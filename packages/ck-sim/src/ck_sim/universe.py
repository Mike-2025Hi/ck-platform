"""Per-account universe resolution for ck-sim (no ck-research import)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from ck_contracts.paths import StoragePaths
from ck_data.warehouse import WarehouseReader
from loguru import logger

LOOKBACK_CALENDAR_DAYS = 120


def _is_index_symbol(symbol: str) -> bool:
    sym = symbol.strip().upper()
    if "." not in sym:
        return False
    code, market = sym.rsplit(".", 1)
    if market == "SH" and code.startswith("000"):
        try:
            return int(code) < 1000
        except ValueError:
            return False
    if market == "SZ" and code.startswith("399"):
        return True
    return False


def liquidity_top_from_panel(
    panel: pd.DataFrame,
    as_of_date: str | pd.Timestamp,
    universe_cfg: dict,
    *,
    lookback_calendar_days: int = LOOKBACK_CALENDAR_DAYS,
) -> list[str]:
    if panel.empty:
        return []

    top_n = int(universe_cfg.get("top_n", 800))
    min_avg_amount = float(universe_cfg.get("min_avg_amount", 0))
    min_list_days = int(universe_cfg.get("min_list_days", 60))

    as_of = pd.Timestamp(as_of_date)
    start = as_of - pd.Timedelta(days=lookback_calendar_days)
    df = panel.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df[(df["date"] >= start) & (df["date"] <= as_of)]
    if df.empty:
        return []

    df = df[~df["symbol"].map(_is_index_symbol)]
    if "amount" not in df.columns:
        df["amount"] = df["close"].astype(float) * df["volume"].astype(float)

    if "adj_factor" in df.columns:
        adj_ok = df.groupby("symbol").apply(
            lambda g: (g["adj_factor"].notna() & (g["adj_factor"] > 0)).sum() >= 40,
            include_groups=False,
        )
        df = df[df["symbol"].isin(adj_ok[adj_ok].index)]

    day_counts = df.groupby("symbol")["date"].nunique()
    eligible = day_counts[day_counts >= min_list_days].index
    df = df[df["symbol"].isin(eligible)]
    if df.empty:
        return []

    avg_amount = df.groupby("symbol")["amount"].mean()
    avg_amount = avg_amount[avg_amount >= min_avg_amount]
    if avg_amount.empty:
        avg_amount = df.groupby("symbol")["amount"].mean()

    top = avg_amount.nlargest(top_n)
    return sorted(top.index.tolist())


def _latest_partition_parquet(warehouse_root: Path, *relative_dirs: str) -> Path | None:
    best: tuple[int, int, Path] | None = None
    for rel in relative_dirs:
        base = warehouse_root / rel
        if not base.exists():
            continue
        for year_dir in base.iterdir():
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


def load_warehouse_symbols() -> list[str]:
    root = StoragePaths.from_env().warehouse_root
    parq = _latest_partition_parquet(root, "daily", "archive/daily_pre2020")
    if parq is None:
        logger.warning("warehouse has no daily partitions; check CK_SSD_ROOT")
        return []
    try:
        df = pd.read_parquet(parq, columns=["symbol"])
    except Exception as exc:
        logger.warning(f"failed reading {parq}: {exc}")
        return []
    symbols = sorted(df["symbol"].dropna().astype(str).unique().tolist())
    logger.info(f"sim universe: {len(symbols)} symbols from {parq}")
    return symbols


def _load_universe_panel(as_of: str, *, lookback_calendar_days: int) -> pd.DataFrame:
    reader = WarehouseReader()
    present = sorted(reader.get_present_symbols())
    if not present:
        return pd.DataFrame()
    start = (pd.Timestamp(as_of) - pd.Timedelta(days=lookback_calendar_days)).strftime("%Y-%m-%d")
    return reader.load_daily_extended(present, start, as_of)


def _apply_st_filter(symbols: list[str], panel: pd.DataFrame, exclude_st: bool) -> list[str]:
    if not exclude_st or panel.empty or "_is_st" not in panel.columns:
        return symbols
    last = panel.sort_values("date").groupby("symbol").tail(1).set_index("symbol")
    return [s for s in symbols if s in last.index and not bool(last.loc[s].get("_is_st", False))]


def resolve_universe_symbols(account_config: dict, *, as_of: str) -> list[str]:
    uni = account_config.get("universe") or {}
    mode = uni.get("mode")
    if mode is None:
        legacy = account_config.get("symbols")
        if legacy:
            return list(legacy)
        return load_warehouse_symbols()

    if mode == "symbols":
        syms = uni.get("symbols") or account_config.get("symbols") or []
        return list(syms)

    if mode == "liquidity_top":
        lookback = int(uni.get("lookback_days", LOOKBACK_CALENDAR_DAYS))
        panel = _load_universe_panel(as_of, lookback_calendar_days=lookback)
        chosen = liquidity_top_from_panel(panel, as_of, uni, lookback_calendar_days=lookback)
        return _apply_st_filter(chosen, panel, bool(uni.get("exclude_st", True)))

    raise ValueError(f"unknown universe mode: {mode}")
