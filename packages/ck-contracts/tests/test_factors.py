from ck_contracts.factors import PHASE_A_FACTORS, factor_formula_hash


def test_phase_a_factors_list():
    assert set(PHASE_A_FACTORS) == {
        "adx_14",
        "vol_breakout_20",
        "vol_price_trend",
        "aroon_oscillator",
    }


def test_factor_formula_hash_stable():
    h1 = factor_formula_hash(PHASE_A_FACTORS)
    h2 = factor_formula_hash(PHASE_A_FACTORS)
    assert h1 == h2
    assert len(h1) == 16
