import numpy as np
import pandas as pd

from ck_research.scoring import cross_section_percentile, composite_signal, raw_composite
from ck_sim.score import percentile_scores


def test_cross_section_percentile_matches_sim():
    raw = pd.Series([1.0, 2.0, 3.0, np.nan, 5.0], index=list("ABCDE"))
    expected = percentile_scores(raw)
    actual = cross_section_percentile(raw)
    pd.testing.assert_series_equal(actual, expected)


def test_composite_signal_percentile_by_date():
    idx = pd.MultiIndex.from_tuples([
        ("2024-01-02", "AAA"),
        ("2024-01-02", "BBB"),
        ("2024-01-03", "AAA"),
        ("2024-01-03", "BBB"),
    ], names=["date", "symbol"])
    factor_values = pd.DataFrame({"f1": [1.0, 3.0, 2.0, 4.0], "f2": [3.0, 1.0, 4.0, 2.0]}, index=idx)
    raw = raw_composite(factor_values)
    scored = composite_signal(factor_values, mode="percentile")

    for dt in ["2024-01-02", "2024-01-03"]:
        day_raw = raw.xs(dt, level=0)
        day_scored = scored.xs(dt, level=0)
        pd.testing.assert_series_equal(day_scored, percentile_scores(day_raw))
