"""Correlation preflight tests."""
import pandas as pd

from ck_research.preflight import find_high_correlation_pairs, preflight_correlation


def test_rb5_rejects_highly_correlated_factors():
    panel = pd.DataFrame({
        "f1": [1, 2, 3, 4, 5],
        "f2": [1.01, 2.02, 3.03, 4.04, 5.05],
    })
    pairs = find_high_correlation_pairs(panel, threshold=0.95)
    assert pairs
    ok, msg = preflight_correlation(panel, threshold=0.95)
    assert not ok
    assert "correlation" in msg


def test_preflight_memory_ok():
    from ck_research.preflight import preflight_memory

    ok, msg = preflight_memory(n_symbols=1000, n_days=252, n_factors=5)
    assert ok
    assert "ok" in msg


def test_preflight_memory_exceeds():
    from ck_research.preflight import preflight_memory

    ok, msg = preflight_memory(
        n_symbols=100_000,
        n_days=500,
        n_factors=10,
        max_memory_mb=64,
    )
    assert not ok
    assert "exceeds" in msg
