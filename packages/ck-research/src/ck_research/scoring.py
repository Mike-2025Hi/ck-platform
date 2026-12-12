"""S2 scoring — raw mean + cross-section percentile (match ck_sim)."""
from __future__ import annotations

from typing import Mapping

import numpy as np
import pandas as pd


def raw_composite(factor_values: pd.DataFrame) -> pd.Series:
    if factor_values.empty:
        return pd.Series(dtype=float)
    return factor_values.mean(axis=1)


def weighted_composite(
    factor_values: pd.DataFrame,
    weights: Mapping[str, float] | list[float],
) -> pd.Series:
    """Weighted sum of factor columns; weights must sum to 1."""
    if factor_values.empty:
        return pd.Series(dtype=float)

    cols = list(factor_values.columns)
    if isinstance(weights, Mapping):
        active = [c for c in cols if c in weights]
        if not active:
            return pd.Series(dtype=float, index=factor_values.index)
        w = np.array([float(weights[c]) for c in active], dtype=float)
    else:
        if len(weights) != len(cols):
            raise ValueError(f"expected {len(cols)} weights, got {len(weights)}")
        active = cols
        w = np.array([float(x) for x in weights], dtype=float)

    w_sum = float(w.sum())
    if w_sum <= 0:
        raise ValueError("weights must sum to a positive value")
    w = w / w_sum
    values = factor_values[active].to_numpy(dtype=float) @ w
    return pd.Series(values, index=factor_values.index, dtype=float)


def cross_section_percentile(scores: pd.Series) -> pd.Series:
    """Match ck_sim.score.percentile_scores on a single date cross-section."""
    valid = scores.notna()
    out = pd.Series(index=scores.index, dtype=float)
    if not valid.any():
        return out
    ranks = scores[valid].rank(pct=True, method="average")
    out.loc[valid] = (ranks * 100).clip(0, 100)
    return out


def composite_signal(
    factor_values: pd.DataFrame,
    *,
    mode: str = "raw",
    weights: Mapping[str, float] | list[float] | None = None,
) -> pd.Series:
    if weights is not None:
        raw = weighted_composite(factor_values, weights)
    else:
        raw = raw_composite(factor_values)
    if raw.empty or mode != "percentile":
        return raw

    if isinstance(raw.index, pd.MultiIndex):
        parts: list[pd.Series] = []
        for dt, group in raw.groupby(level=0):
            symbols = group.index.get_level_values(-1)
            transformed = cross_section_percentile(pd.Series(group.values, index=symbols))
            parts.append(pd.Series(transformed.values, index=pd.MultiIndex.from_product([[dt], transformed.index])))
        return pd.concat(parts).sort_index()

    return cross_section_percentile(raw)
