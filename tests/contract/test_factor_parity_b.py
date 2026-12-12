"""F-PAR-B: Phase B trend_seed factors — research vs sim parity."""

import numpy as np

from ck_research.factors.base import get_factor, load_lane_factors
from ck_sim.score import _factor_series


PHASE_B_PARITY_FACTORS = (
    "vol_ratio_5",
    "vol_ratio_20",
    "vol_breakout_30",
    "rsi_14",
    "bb_position",
    "atr_14",
)


def test_phase_b_research_matches_sim(synthetic_bars):
    load_lane_factors("trend")
    panel = synthetic_bars
    for _sym, sub in panel.groupby("symbol"):
        sub = sub.sort_values("date").reset_index(drop=True)
        for name in PHASE_B_PARITY_FACTORS:
            fac = get_factor(name)
            assert fac is not None, name
            research_vals = fac.compute(sub)
            sim_vals = _factor_series(sub, name)
            assert research_vals.notna().sum() > 0, name
            assert sim_vals.notna().sum() > 0, name
            mask = research_vals.notna() & sim_vals.notna()
            np.testing.assert_allclose(
                research_vals[mask].to_numpy(),
                sim_vals[mask].to_numpy(),
                rtol=1e-4,
                atol=1e-6,
                err_msg=name,
            )
