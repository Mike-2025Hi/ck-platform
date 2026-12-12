"""Rolling weekly liquidity universe for backtests."""
from __future__ import annotations

import gc
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from ck_contracts.paths import resolve_local_path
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


def use_rolling_universe(universe_cfg: dict) -> bool:
    return bool(
        universe_cfg.get("rolling_weekly")
        and universe_cfg.get("mode") == "liquidity_top"
        and not universe_cfg.get("symbols")
        and not universe_cfg.get("symbol_list")
    )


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


def build_weekly_rolling_universe(
    panel: pd.DataFrame,
    start: str,
    end: str,
    universe_cfg: dict,
    *,
    freq: str = "W-FRI",
) -> dict[pd.Timestamp, list[str]]:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    df = panel.copy()
    df["date"] = pd.to_datetime(df["date"])
    dates = pd.DatetimeIndex(
        sorted(d for d in df["date"].unique() if start_ts <= pd.Timestamp(d) <= end_ts)
    )
    if len(dates) == 0:
        return {}

    rebalance_dates = pd.Series(1, index=dates).resample(freq).last().dropna().index
    universe_by_date: dict[pd.Timestamp, list[str]] = {}
    for rebalance in rebalance_dates:
        symbols = liquidity_top_from_panel(df, rebalance, universe_cfg)
        if symbols:
            universe_by_date[pd.Timestamp(rebalance)] = symbols
    return universe_by_date


def _rolling_cache_path(start: str, end: str, universe_cfg: dict) -> Path:
    top_n = int(universe_cfg.get("top_n", 800))
    min_avg_amount = int(universe_cfg.get("min_avg_amount", 0))
    tag = f"rolling_{start}_{end}_n{top_n}_amt{min_avg_amount}"
    return resolve_local_path("cache", "research", "universe", f"{tag}.json")


def load_rolling_universe_cache(
    cache_path: Path,
    *,
    uni_dump: dict | None = None,
) -> tuple[dict[pd.Timestamp, set[str]], list[str]] | None:
    if not cache_path.exists():
        return None
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if uni_dump is not None and cached.get("universe") != uni_dump:
            return None
        symbols = cached.get("union_symbols") or []
        weeks = cached.get("weeks") or {}
        if not symbols or not weeks:
            return None
        ubd = {pd.Timestamp(k): set(v) for k, v in weeks.items()}
        return ubd, list(symbols)
    except Exception as exc:
        logger.warning(f"rolling universe cache read failed ({cache_path}): {exc}")
        return None


def _save_rolling_universe_cache(
    cache_path: Path,
    *,
    start: str,
    end: str,
    uni_dump: dict,
    universe_by_date: dict[pd.Timestamp, set[str]],
    union: list[str],
) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "start": start,
                "end": end,
                "built_at": datetime.now(timezone.utc).isoformat(),
                "universe": uni_dump,
                "n_weeks": len(universe_by_date),
                "union_symbols": union,
                "weeks": {
                    ts.strftime("%Y-%m-%d"): sorted(syms)
                    for ts, syms in sorted(universe_by_date.items())
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    logger.info(
        f"rolling universe map cached: {cache_path} "
        f"({len(universe_by_date)} weeks, {len(union)} union symbols)"
    )


def build_rolling_universe_map(
    reader: WarehouseReader,
    candidates: list[str],
    start: str,
    end: str,
    universe_cfg: dict,
    *,
    save_cache: bool = True,
) -> tuple[dict[pd.Timestamp, set[str]], list[str]]:
    start_pad = (
        pd.Timestamp(start) - pd.Timedelta(days=int(LOOKBACK_CALENDAR_DAYS * 1.4))
    ).strftime("%Y-%m-%d")

    stocks = [s for s in candidates if not _is_index_symbol(s)]
    logger.info(
        f"rolling universe: loading panel for {len(stocks)} candidates "
        f"({start_pad} → {end})..."
    )
    panel = reader.load_daily(stocks, start_pad, end)
    if panel.empty:
        logger.warning("rolling universe: empty candidate panel")
        return {}, []

    panel["date"] = pd.to_datetime(panel["date"])
    if "amount" not in panel.columns:
        panel["amount"] = panel["close"].astype(float) * panel["volume"].astype(float)

    raw_map = build_weekly_rolling_universe(panel, start, end, universe_cfg)
    del panel
    gc.collect()

    if not raw_map:
        logger.warning("rolling universe: no weekly snapshots")
        return {}, []

    universe_by_date = {k: set(v) for k, v in raw_map.items()}
    union = sorted(set().union(*universe_by_date.values()))
    logger.info(
        f"rolling universe: {len(raw_map)} weeks, union={len(union)} symbols "
        f"(top_n={universe_cfg.get('top_n', 800)})"
    )

    if save_cache:
        _save_rolling_universe_cache(
            _rolling_cache_path(start, end, universe_cfg),
            start=start,
            end=end,
            uni_dump=dict(universe_cfg),
            universe_by_date=universe_by_date,
            union=union,
        )
    return universe_by_date, union


def prepare_rolling_liquidity_backtest_cached(
    reader: WarehouseReader,
    candidates: list[str],
    start: str,
    end: str,
    universe_cfg: dict,
    *,
    use_cache: bool = True,
    refresh_cache: bool = False,
) -> tuple[pd.DataFrame, dict[pd.Timestamp, set[str]], list[str]]:
    cache_path = _rolling_cache_path(start, end, universe_cfg)
    uni_dump = dict(universe_cfg)

    if use_cache and not refresh_cache:
        loaded = load_rolling_universe_cache(cache_path, uni_dump=uni_dump)
        if loaded:
            ubd, symbols = loaded
            logger.info(
                f"rolling universe cache hit: skip panel scan "
                f"({len(ubd)} weeks, {len(symbols)} union symbols)"
            )
            price_data = reader.load_daily_extended(symbols, start, end)
            return price_data, ubd, symbols

    if refresh_cache:
        logger.info("rolling universe: refresh requested, rebuilding weekly map from warehouse")

    universe_by_date, union = build_rolling_universe_map(
        reader, candidates, start, end, universe_cfg, save_cache=True,
    )
    if not union:
        return pd.DataFrame(), {}, []
    price_data = reader.load_daily_extended(union, start, end)
    return price_data, universe_by_date, union


def lookup_universe_at(
    universe_by_date: dict[pd.Timestamp, set[str]],
    date: pd.Timestamp,
) -> set[str] | None:
    if not universe_by_date:
        return None
    ts = pd.Timestamp(date)
    if ts in universe_by_date:
        return universe_by_date[ts]
    prior = [k for k in universe_by_date if k <= ts]
    if not prior:
        return None
    return universe_by_date[max(prior)]
