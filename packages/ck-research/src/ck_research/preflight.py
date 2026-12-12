"""Grid preflight — reject highly correlated factor pairs (R-09)."""
from __future__ import annotations

import itertools

import pandas as pd


def find_high_correlation_pairs(
    factor_panel: pd.DataFrame,
    *,
    threshold: float = 0.95,
) -> list[tuple[str, str, float]]:
    if factor_panel.empty or factor_panel.shape[1] < 2:
        return []
    corr = factor_panel.corr(numeric_only=True)
    pairs: list[tuple[str, str, float]] = []
    for a, b in itertools.combinations(corr.columns, 2):
        value = float(corr.loc[a, b])
        if abs(value) >= threshold:
            pairs.append((a, b, value))
    return pairs


def preflight_correlation(
    factor_panel: pd.DataFrame,
    *,
    threshold: float = 0.95,
) -> tuple[bool, str]:
    pairs = find_high_correlation_pairs(factor_panel, threshold=threshold)
    if not pairs:
        return True, "ok"
    a, b, value = pairs[0]
    return False, f"factor correlation |{a},{b}|={value:.3f} >= {threshold}"


def preflight_memory(
    n_symbols: int,
    n_days: int,
    n_factors: int,
    *,
    max_memory_mb: int = 4096,
) -> tuple[bool, str]:
    """Estimate panel memory and reject if exceeds limit (R-22)."""
    estimated_mb = (n_symbols * n_days * n_factors * 8) / (1024 * 1024)
    if estimated_mb <= max_memory_mb:
        return True, f"ok (estimated {estimated_mb:.0f} MB <= {max_memory_mb} MB)"
    return False, f"estimated {estimated_mb:.0f} MB exceeds limit {max_memory_mb} MB"


def run_preflight(
    *,
    n_symbols: int,
    n_days: int,
    n_factors: int,
    max_memory_mb: int = 4096,
) -> tuple[bool, str]:
    """Combined startup checks (R-22)."""
    return preflight_memory(
        n_symbols,
        n_days,
        n_factors,
        max_memory_mb=max_memory_mb,
    )
