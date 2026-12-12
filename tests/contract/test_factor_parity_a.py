"""F-PAR-A: ck-research factor compute vs ck_sim._factor_series."""

import numpy as np

from ck_contracts.factors import PHASE_A_FACTORS
from ck_research.factors.base import get_factor, load_lane_factors
from ck_sim.score import _factor_series



def test_phase_a_research_matches_sim(synthetic_bars):
    load_lane_factors("trend")
    panel = synthetic_bars
    for _sym, sub in panel.groupby("symbol"):
        sub = sub.sort_values("date").reset_index(drop=True)
        for name in PHASE_A_FACTORS:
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
