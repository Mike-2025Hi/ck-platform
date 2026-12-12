"""Market regime helpers for research backtests only."""
from __future__ import annotations

import pandas as pd


def ma20_breadth_on_date(
    panel: pd.DataFrame,
    dt: pd.Timestamp,
    *,
    universe_symbols: set[str] | None = None,
    min_symbols: int = 50,
) -> float | None:
    """Fraction of symbols with close > MA20 on ``dt`` within optional universe."""
    hist = panel[panel["date"] <= dt].copy()
    if universe_symbols is not None:
        hist = hist[hist["symbol"].isin(universe_symbols)]
    if hist.empty:
        return None

    flags: list[float] = []
    for sym, sub in hist.groupby("symbol"):
        sg = sub.sort_values("date").tail(21)
        if len(sg) < 21:
            continue
        close = sg["close"].astype(float)
        ma = close.rolling(20).mean().iloc[-1]
        if pd.isna(ma):
            continue
        flags.append(float(close.iloc[-1] > ma))

    if len(flags) < min_symbols:
        return None
    return float(sum(flags) / len(flags))


def compute_ma20_breadth_series(
    panel: pd.DataFrame,
    rebalance_dates: pd.DatetimeIndex,
    *,
    universe_by_date: dict[pd.Timestamp, set[str]] | None = None,
    min_symbols: int = 50,
) -> pd.Series:
    """Precompute MA20 breadth for each rebalance date (vectorized)."""
    work = panel.sort_values(["symbol", "date"]).copy()
    work["date"] = pd.to_datetime(work["date"])
    work["close"] = work["close"].astype(float)
    work["ma20"] = work.groupby("symbol")["close"].transform(lambda s: s.rolling(20).mean())
    work["above_ma20"] = work["close"] > work["ma20"]

    values: dict[pd.Timestamp, float] = {}
    for dt in rebalance_dates:
        day = work[work["date"] == pd.Timestamp(dt)]
        if universe_by_date is not None:
            allowed = universe_by_date.get(pd.Timestamp(dt))
            if allowed is not None:
                day = day[day["symbol"].isin(allowed)]
        valid = day["above_ma20"].dropna()
        if len(valid) < min_symbols:
            continue
        values[pd.Timestamp(dt)] = float(valid.mean())

    return pd.Series(values).sort_index()


def regime_allows_buys(
    breadth: float | None,
    *,
    min_breadth: float = 0.5,
) -> bool:
    if breadth is None:
        return True
    return breadth >= min_breadth
