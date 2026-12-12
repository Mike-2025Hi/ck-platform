"""Factor plugin base types."""
from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class Factor(ABC):
    category: str = "trend"
    direction: int = 1
    lookback_min: int = 20

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @abstractmethod
    def compute(self, df: pd.DataFrame) -> pd.Series:
        """Compute factor values aligned to df rows."""


FACTOR_REGISTRY: dict[str, Factor] = {}

LANE_FACTOR_POOLS: dict[str, list[str]] = {
    "trend": [
        "adx_14",
        "vol_breakout_20",
        "vol_price_trend",
        "aroon_oscillator",
        "momentum_20",
        "rsi_14",
        "ma_trend_50",
        "vol_ratio_5",
        "vol_ratio_20",
        "vol_breakout_30",
        "bb_position",
        "atr_14",
    ],
    "small_cap": ["ln_market_cap", "momentum_5", "momentum_20"],
}


def register_factor(factor: Factor) -> Factor:
    FACTOR_REGISTRY[factor.name] = factor
    return factor


def load_lane_factors(lane_id: str) -> None:
    if lane_id == "small_cap":
        from ck_research.factors import small_cap as _sc  # noqa: F401
    else:
        from ck_research.factors import trend as _tr  # noqa: F401
        from ck_research.factors import volatility as _vty  # noqa: F401
        from ck_research.factors import volume as _vol  # noqa: F401


def get_factor(name: str) -> Factor | None:
    return FACTOR_REGISTRY.get(name)


def list_factors() -> list[str]:
    return sorted(FACTOR_REGISTRY)


def list_factors_for_lane(lane_id: str) -> list[str]:
    load_lane_factors(lane_id)
    pool = LANE_FACTOR_POOLS.get(lane_id, list_factors())
    return [name for name in pool if name in FACTOR_REGISTRY]
