from ck_research.factors.base import get_factor, load_lane_factors, list_factors_for_lane


def test_trend_lane_has_phase_a_factors():
    load_lane_factors("trend")
    for name in ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]:
        assert get_factor(name) is not None, name
    pool = list_factors_for_lane("trend")
    assert "adx_14" in pool
