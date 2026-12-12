"""Sim scoring — warehouse lookback + optional quotes patch (§16.9.3)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from ck_contracts.paths import resolve_local_path
from ck_data.warehouse import WarehouseReader
from loguru import logger


def scores_path(account_id: str) -> Path:
    return resolve_local_path("scores", f"{account_id}.parquet")


def _read_quotes() -> dict:
    path = resolve_local_path("market", "quotes.json")
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _patch_intraday_bars(panel: pd.DataFrame, quotes_payload: dict) -> pd.DataFrame:
    qmap = quotes_payload.get("quotes", {})
    if panel.empty or not qmap:
        return panel
    patched = panel.copy()
    last_date = patched["date"].max()
    rows = []
    for sym, q in qmap.items():
        if sym not in patched["symbol"].unique():
            continue
        row = patched[(patched["symbol"] == sym) & (patched["date"] == last_date)]
        if row.empty:
            continue
        base = row.iloc[-1].to_dict()
        base["close"] = float(q.get("price", base.get("close", 0)))
        base["high"] = max(float(base.get("high", 0)), base["close"])
        base["low"] = min(float(base.get("low", base["close"])), base["close"])
        rows.append(base)
    if not rows:
        return patched
    return pd.concat([patched, pd.DataFrame(rows)], ignore_index=True).drop_duplicates(
        ["date", "symbol"], keep="last"
    )


def _momentum(panel: pd.DataFrame, window: int) -> pd.Series:
    close = panel["close"].astype(float)
    return close / close.shift(window) - 1.0


def _adx(panel: pd.DataFrame, window: int) -> pd.Series:
    high = panel["high"].astype(float)
    low = panel["low"].astype(float)
    close = panel["close"].astype(float)
    tr = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    atr = tr.rolling(window).mean()
    up = high.diff()
    dn = -low.diff()
    dm_plus = np.where((up > dn) & (up > 0), up, 0)
    dm_minus = np.where((dn > up) & (dn > 0), dn, 0)
    di_plus = 100 * pd.Series(dm_plus, index=panel.index).rolling(window).mean() / atr.replace(0, np.nan)
    di_minus = 100 * pd.Series(dm_minus, index=panel.index).rolling(window).mean() / atr.replace(0, np.nan)
    dx = 100 * (di_plus - di_minus).abs() / (di_plus + di_minus).replace(0, np.nan)
    return dx.rolling(window).mean()


def _aroon_oscillator(panel: pd.DataFrame, window: int = 14) -> pd.Series:
    high = panel["high"].astype(float)
    low = panel["low"].astype(float)
    aroon_up = high.rolling(window).apply(lambda x: int(np.argmax(x)) / window * 100, raw=True)
    aroon_down = low.rolling(window).apply(lambda x: int(np.argmin(x)) / window * 100, raw=True)
    return aroon_up - aroon_down


def _vol_breakout(panel: pd.DataFrame, window: int) -> pd.Series:
    volume = panel.get("volume", pd.Series(1.0, index=panel.index)).astype(float)
    vol_max = volume.rolling(window).max()
    return volume / vol_max.replace(0, np.nan)


def _vol_price_trend(panel: pd.DataFrame) -> pd.Series:
    close = panel["close"].astype(float)
    volume = panel.get("volume", pd.Series(1.0, index=panel.index)).astype(float)
    direction = (close.pct_change(5) > 0).astype(int) * 2 - 1
    signed_vol = direction * volume
    signed_ma = signed_vol.rolling(20).mean()
    return signed_vol / signed_ma.replace(0, np.nan)


def _vol_ratio(panel: pd.DataFrame, window: int) -> pd.Series:
    volume = panel.get("volume", pd.Series(1.0, index=panel.index)).astype(float)
    vol_ma = volume.rolling(window).mean()
    return volume / vol_ma.replace(0, np.nan)


def _bb_position(panel: pd.DataFrame, window: int = 20) -> pd.Series:
    close = panel["close"].astype(float)
    ma = close.rolling(window).mean()
    std = close.rolling(window).std()
    upper = ma + 2 * std
    lower = ma - 2 * std
    return (close - lower) / (upper - lower + 1e-10)


def _atr_pct(panel: pd.DataFrame, window: int) -> pd.Series:
    high = panel["high"].astype(float)
    low = panel["low"].astype(float)
    close = panel["close"].astype(float)
    tr = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    return tr.rolling(window).mean() / close * 100


def percentile_scores(raw: pd.Series) -> pd.Series:
    valid = raw.notna()
    out = pd.Series(index=raw.index, dtype=float)
    if not valid.any():
        return out
    ranks = raw[valid].rank(pct=True, method="average")
    out.loc[valid] = (ranks * 100).clip(0, 100)
    return out


def _factor_series(panel: pd.DataFrame, name: str) -> pd.Series:
    if name == "momentum_5":
        return _momentum(panel, 5)
    if name == "momentum_20":
        return _momentum(panel, 20)
    if name == "rsi_14":
        close = panel["close"].astype(float)
        delta = close.diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, float("nan"))
        return 100 - (100 / (1 + rs))
    if name == "ln_market_cap":
        cap = panel["close"].astype(float) * panel["volume"].astype(float)
        return np.log(cap.replace(0, np.nan))
    if name == "adx_14":
        return _adx(panel, 14)
    if name == "aroon_oscillator":
        return _aroon_oscillator(panel)
    if name == "vol_breakout_20":
        return _vol_breakout(panel, 20)
    if name == "vol_breakout_30":
        return _vol_breakout(panel, 30)
    if name == "vol_price_trend":
        return _vol_price_trend(panel)
    if name == "vol_ratio_5":
        return _vol_ratio(panel, 5)
    if name == "vol_ratio_20":
        return _vol_ratio(panel, 20)
    if name == "bb_position":
        return _bb_position(panel, 20)
    if name == "atr_14":
        return _atr_pct(panel, 14)
    return pd.Series(index=panel.index, dtype=float)


def build_scores(
    account_id: str,
    *,
    symbols: list[str],
    start: str,
    end: str,
    factors: list[str],
    combo_id: str = "sim",
) -> pd.DataFrame:
    reader = WarehouseReader()
    panel = reader.load_daily_extended(symbols, start, end)
    if panel.empty:
        return pd.DataFrame()
    panel = _patch_intraday_bars(panel, _read_quotes())

    records: list[dict] = []
    for sym, sub in panel.groupby("symbol"):
        sub = sub.sort_values("date").reset_index(drop=True)
        factor_vals: list[pd.Series] = []
        for name in factors:
            vals = _factor_series(sub, name)
            if vals.notna().any():
                factor_vals.append(vals)
        if not factor_vals:
            continue
        composite = pd.concat(factor_vals, axis=1).mean(axis=1)
        for idx, raw_score in composite.items():
            if pd.isna(raw_score):
                continue
            records.append({
                "date": sub.loc[idx, "date"],
                "symbol": sym,
                "raw_score": float(raw_score),
                "score": float(raw_score),
                "account_id": account_id,
                "combo_id": combo_id,
                "factors": json.dumps(factors),
            })

    scores = pd.DataFrame(records)
    logger.info(f"built scores for {account_id}: {len(scores)} rows")
    return scores


def write_scores(account_id: str, scores: pd.DataFrame) -> Path:
    path = scores_path(account_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    scores.to_parquet(path, index=False)
    return path
