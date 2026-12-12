"""Lane universe selection (small_cap_bottom, liquidity_top)."""
from __future__ import annotations

from datetime import timedelta

import pandas as pd
from ck_data.warehouse import WarehouseReader
from loguru import logger


def _lookback_start(end_date: str, days: int) -> str:
    end = pd.Timestamp(end_date)
    return str((end - timedelta(days=days)).date())


def _rank_panel(
    reader: WarehouseReader,
    candidates: list[str],
    end_date: str,
    *,
    lookback_days: int,
) -> pd.DataFrame:
    if not candidates:
        return pd.DataFrame()
    start = _lookback_start(end_date, lookback_days)
    df = reader.load_daily_extended(candidates, start, end_date)
    if df.empty:
        return pd.DataFrame()
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    if "amount" not in df.columns:
        df["amount"] = df["close"].astype(float) * df["volume"].astype(float)
    return df


def _apply_st_filter(symbols: list[str], panel: pd.DataFrame, exclude_st: bool) -> list[str]:
    if not exclude_st or panel.empty or "_is_st" not in panel.columns:
        return symbols
    last = panel.sort_values("date").groupby("symbol").tail(1).set_index("symbol")
    return [s for s in symbols if s in last.index and not bool(last.loc[s].get("_is_st", False))]


def small_cap_bottom_n(
    panel: pd.DataFrame,
    candidates: list[str],
    *,
    bottom_n: int,
    min_avg_amount: float,
) -> list[str]:
    if panel.empty:
        return candidates[:bottom_n]
    agg = panel.groupby("symbol").agg(
        avg_amount=("amount", "mean"),
        avg_close=("close", "mean"),
        avg_volume=("volume", "mean"),
    )
    agg = agg[agg["avg_amount"] >= min_avg_amount]
    if agg.empty:
        return []
    agg["cap_proxy"] = agg["avg_close"] * agg["avg_volume"]
    ranked = agg.sort_values("cap_proxy", ascending=True)
    return ranked.head(bottom_n).index.tolist()


def liquidity_top_n(
    panel: pd.DataFrame,
    candidates: list[str],
    *,
    top_n: int,
    min_avg_amount: float,
) -> list[str]:
    if panel.empty:
        return candidates[:top_n]
    agg = panel.groupby("symbol")["amount"].mean()
    agg = agg[agg >= min_avg_amount]
    if agg.empty:
        return []
    return agg.sort_values(ascending=False).head(top_n).index.tolist()


def select_universe(
    universe_cfg: dict,
    *,
    end_date: str,
    symbols_override: list[str] | None = None,
    reader: WarehouseReader | None = None,
) -> list[str]:
    if symbols_override:
        return list(symbols_override)
    if symbols := universe_cfg.get("symbols"):
        return list(symbols)

    reader = reader or WarehouseReader()
    mode = universe_cfg.get("mode", "full")
    top_n = int(universe_cfg.get("top_n", 30))
    min_avg_amount = float(universe_cfg.get("min_avg_amount", 0))
    lookback_days = int(universe_cfg.get("lookback_days", 120))
    exclude_st = bool(universe_cfg.get("exclude_st", True))

    present = sorted(reader.get_present_symbols())
    if not present:
        logger.warning("universe: warehouse has no symbols")
        return []

    panel = _rank_panel(reader, present, end_date, lookback_days=lookback_days)
    candidates = present

    if mode == "small_cap_bottom":
        chosen = small_cap_bottom_n(
            panel,
            candidates,
            bottom_n=top_n,
            min_avg_amount=min_avg_amount,
        )
        logger.info(f"universe small_cap_bottom: {len(chosen)} symbols (bottom_n={top_n})")
    elif mode == "liquidity_top":
        chosen = liquidity_top_n(
            panel,
            candidates,
            top_n=top_n,
            min_avg_amount=min_avg_amount,
        )
        logger.info(f"universe liquidity_top: {len(chosen)} symbols (top_n={top_n})")
    else:
        chosen = candidates
        logger.info(f"universe full: {len(chosen)} symbols")

    return sorted(_apply_st_filter(chosen, panel, exclude_st))
