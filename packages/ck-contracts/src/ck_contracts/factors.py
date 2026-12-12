"""Factor catalog contracts — Phase A/B tiers and formula hash."""
from __future__ import annotations

import hashlib

PHASE_A_FACTORS: tuple[str, ...] = (
    "adx_14",
    "vol_breakout_20",
    "vol_price_trend",
    "aroon_oscillator",
)

PHASE_B_FACTORS: tuple[str, ...] = (
    "vol_ratio_5",
    "vol_ratio_20",
    "vol_breakout_30",
    "rsi_14",
    "bb_position",
    "atr_14",
    "momentum_20",
)


def factor_formula_hash(factor_names: list[str] | tuple[str, ...]) -> str:
    """Canonical hash: first 16 hex chars of SHA256(sorted names joined by '|')."""
    key = "|".join(sorted(factor_names))
    return hashlib.sha256(key.encode()).hexdigest()[:16]
