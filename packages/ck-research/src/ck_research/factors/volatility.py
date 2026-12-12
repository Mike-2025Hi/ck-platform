"""Volatility lane factors — Phase B parity with ck_sim.score."""
from __future__ import annotations

import pandas as pd

from ck_research.factors.base import Factor, register_factor


def _atr(panel: pd.DataFrame, window: int) -> pd.Series:
    high = panel["high"].astype(float)
    low = panel["low"].astype(float)
    close = panel["close"].astype(float)
    tr = pd.concat(
        [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    return tr.rolling(window).mean() / close * 100


def _bb_position(panel: pd.DataFrame, window: int = 20) -> pd.Series:
    close = panel["close"].astype(float)
    ma = close.rolling(window).mean()
    std = close.rolling(window).std()
    upper = ma + 2 * std
    lower = ma - 2 * std
    return (close - lower) / (upper - lower + 1e-10)


class Atr14(Factor):
    category = "volatility"
    lookback_min = 28

    @property
    def name(self) -> str:
        return "atr_14"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _atr(df, 14)


class BbPosition(Factor):
    category = "volatility"
    lookback_min = 22

    @property
    def name(self) -> str:
        return "bb_position"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _bb_position(df, 20)


register_factor(Atr14())
register_factor(BbPosition())
