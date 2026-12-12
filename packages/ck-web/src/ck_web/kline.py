"""K-line bars from warehouse daily partitions (read-only, no ck-data import)."""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from ck_contracts.paths import StoragePaths


def _iter_daily_parquets(warehouse_root: Path, start: pd.Timestamp, end: pd.Timestamp) -> list[Path]:
    daily_dir = warehouse_root / "daily"
    if not daily_dir.exists():
        return []
    files: list[Path] = []
    for year_dir in sorted(daily_dir.iterdir()):
        if not year_dir.is_dir():
            continue
        try:
            year = int(year_dir.name)
        except ValueError:
            continue
        if year < start.year or year > end.year:
            continue
        for parq in sorted(year_dir.glob("*.parquet")):
            try:
                month = int(parq.stem)
            except ValueError:
                continue
            if year == start.year and month < start.month:
                continue
            if year == end.year and month > end.month:
                continue
            files.append(parq)
    return files


def _load_symbol_daily(symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
    paths = StoragePaths.from_env()
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    frames: list[pd.DataFrame] = []
    for parq in _iter_daily_parquets(paths.warehouse_root, start, end):
        try:
            part = pd.read_parquet(parq)
        except Exception:
            continue
        if part.empty or "symbol" not in part.columns:
            continue
        part = part[part["symbol"] == symbol].copy()
        if part.empty:
            continue
        part["date"] = pd.to_datetime(part["date"])
        part = part[(part["date"] >= start) & (part["date"] <= end)]
        if not part.empty:
            frames.append(part)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    return out.drop_duplicates(subset=["date"], keep="last").sort_values("date")


def _resample_bars(df: pd.DataFrame, freq: str) -> pd.DataFrame:
    if freq == "d" or df.empty:
        return df
    indexed = df.set_index("date")
    rule = "W" if freq == "w" else "ME"
    resampled = indexed.resample(rule).agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna(subset=["close"])
    if "amount" in indexed.columns:
        resampled["amount"] = indexed.resample(rule)["amount"].sum()
    return resampled.reset_index()


def _safe_ma(series: pd.Series, window: int) -> list[float | None]:
    rolled = series.rolling(window).mean().round(2)
    out: list[float | None] = []
    for val in rolled:
        if isinstance(val, float) and math.isnan(val):
            out.append(None)
        else:
            out.append(float(val))
    return out


def build_kline(symbol: str, *, freq: str = "d", days: int = 240) -> dict:
    """OHLCV + MA for ECharts candlestick (warehouse only)."""
    freq = freq if freq in {"d", "w", "m"} else "d"
    days = max(1, min(days, 1200))
    lookback_days = max(days * 3, 400)
    end = datetime.now().strftime("%Y-%m-%d")
    start = (datetime.now() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

    df = _load_symbol_daily(symbol, start, end)
    if df.empty:
        return {"symbol": symbol, "freq": freq, "data": [], "error": "无数据"}

    for col in ("open", "high", "low", "close", "volume"):
        if col not in df.columns:
            return {"symbol": symbol, "freq": freq, "data": [], "error": f"缺少列 {col}"}

    df = _resample_bars(df, freq).tail(days)
    if df.empty:
        return {"symbol": symbol, "freq": freq, "data": [], "error": "无数据"}

    ma5 = _safe_ma(df["close"], 5)
    ma10 = _safe_ma(df["close"], 10)
    ma20 = _safe_ma(df["close"], 20)
    ma60 = _safe_ma(df["close"], 60)

    rows = []
    for i, row in enumerate(df.itertuples(index=False)):
        rows.append({
            "date": pd.Timestamp(getattr(row, "date")).strftime("%Y-%m-%d"),
            "open": round(float(row.open), 2),
            "close": round(float(row.close), 2),
            "high": round(float(row.high), 2),
            "low": round(float(row.low), 2),
            "volume": int(float(row.volume)),
            "ma5": ma5[i],
            "ma10": ma10[i],
            "ma20": ma20[i],
            "ma60": ma60[i],
        })
    return {"symbol": symbol, "freq": freq, "data": rows}
