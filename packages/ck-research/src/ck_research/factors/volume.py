"""Volume lane factors — tier1 parity with ck_sim.score."""
from __future__ import annotations

import pandas as pd

from ck_research.factors.base import Factor, register_factor


def _vol_breakout(panel: pd.DataFrame, window: int) -> pd.Series:
    volume = panel.get("volume", pd.Series(1.0, index=panel.index)).astype(float)
    vol_max = volume.rolling(window).max()
    return volume / vol_max.replace(0, pd.NA)


def _vol_price_trend(panel: pd.DataFrame) -> pd.Series:
    close = panel["close"].astype(float)
    volume = panel.get("volume", pd.Series(1.0, index=panel.index)).astype(float)
    direction = (close.pct_change(5) > 0).astype(int) * 2 - 1
    signed_vol = direction * volume
    signed_ma = signed_vol.rolling(20).mean()
    return signed_vol / signed_ma.replace(0, pd.NA)


class VolBreakout20(Factor):
    category = "volume"
    lookback_min = 21

    @property
    def name(self) -> str:
        return "vol_breakout_20"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _vol_breakout(df, 20)


class VolPriceTrend(Factor):
    category = "volume"
    lookback_min = 26

    @property
    def name(self) -> str:
        return "vol_price_trend"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _vol_price_trend(df)


def _vol_ratio(panel: pd.DataFrame, window: int) -> pd.Series:
    volume = panel.get("volume", pd.Series(1.0, index=panel.index)).astype(float)
    vol_ma = volume.rolling(window).mean()
    return volume / vol_ma.replace(0, pd.NA)


class VolRatio5(Factor):
    category = "volume"
    lookback_min = 10

    @property
    def name(self) -> str:
        return "vol_ratio_5"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _vol_ratio(df, 5)


class VolRatio20(Factor):
    category = "volume"
    lookback_min = 25

    @property
    def name(self) -> str:
        return "vol_ratio_20"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _vol_ratio(df, 20)


class VolBreakout30(Factor):
    category = "volume"
    lookback_min = 35

    @property
    def name(self) -> str:
        return "vol_breakout_30"

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return _vol_breakout(df, 30)


register_factor(VolBreakout20())
register_factor(VolPriceTrend())
register_factor(VolRatio5())
register_factor(VolRatio20())
register_factor(VolBreakout30())
