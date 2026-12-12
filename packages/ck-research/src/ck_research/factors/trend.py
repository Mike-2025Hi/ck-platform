"""Trend lane factor subset."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ck_research.factors.base import Factor, register_factor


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


class Momentum20(Factor):
    lookback_min = 21

    @property
    def name(self) -> str:
        return "momentum_20"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"].astype(float)
        return close / close.shift(20) - 1.0


class Rsi14(Factor):
    lookback_min = 15

    @property
    def name(self) -> str:
        return "rsi_14"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"].astype(float)
        delta = close.diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, np.nan)
        return 100 - (100 / (1 + rs))


class MaTrend50(Factor):
    lookback_min = 50

    @property
    def name(self) -> str:
        return "ma_trend_50"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"].astype(float)
        ma = close.rolling(50).mean()
        return (close > ma).astype(float)


class Adx14(Factor):
    lookback_min = 28

    @property
    def name(self) -> str:
        return "adx_14"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _adx(df, 14)


class AroonOscillator(Factor):
    lookback_min = 15

    @property
    def name(self) -> str:
        return "aroon_oscillator"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _aroon_oscillator(df)


register_factor(Momentum20())
register_factor(Rsi14())
register_factor(MaTrend50())
register_factor(Adx14())
register_factor(AroonOscillator())
