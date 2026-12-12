"""Small-cap lane factor subset."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ck_research.factors.base import Factor, register_factor


class LnMarketCap(Factor):
    category = "small_cap"
    direction = -1
    lookback_min = 5

    @property
    def name(self) -> str:
        return "ln_market_cap"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"].astype(float)
        volume = df["volume"].astype(float)
        cap = (close * volume).replace(0, np.nan)
        return np.log(cap)


class Momentum5(Factor):
    category = "small_cap"
    lookback_min = 6

    @property
    def name(self) -> str:
        return "momentum_5"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"].astype(float)
        return close / close.shift(5) - 1.0


class SmallCapMomentum20(Factor):
    category = "small_cap"
    lookback_min = 21

    @property
    def name(self) -> str:
        return "momentum_20"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"].astype(float)
        return close / close.shift(20) - 1.0


register_factor(LnMarketCap())
register_factor(Momentum5())
register_factor(SmallCapMomentum20())
