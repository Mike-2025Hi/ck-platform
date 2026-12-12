"""Execution parity between research and sim (E1 / Task 18)."""
from pathlib import Path

from ck_contracts.execution import execution_rules_hash
from ck_contracts.factors import PHASE_A_FACTORS, factor_formula_hash


def test_execution_rules_hash_is_stable():
    h1 = execution_rules_hash()
    h2 = execution_rules_hash()
    assert h1 == h2
    assert len(h1) == 16


def test_research_manifest_can_store_execution_hash():
    from ck_research.run_meta import build_run_manifest
    from ck_research.lane import LaneContext

    repo = Path(__file__).resolve().parents[2]
    lane = LaneContext.from_config("trend", config_root=repo)
    manifest = build_run_manifest(
        lane,
        mode="grid_baseline",
        window_start="2024-01-01",
        window_end="2024-06-30",
        n_combos=1,
        n_success=1,
    )
    assert manifest["execution_rules_hash"] == execution_rules_hash()


def test_research_manifest_includes_factor_formula_hash_for_phase_a():
    from ck_research.run_meta import build_run_manifest
    from ck_research.lane import LaneContext

    repo = Path(__file__).resolve().parents[2]
    lane = LaneContext.from_config("trend", config_root=repo)
    factors = list(PHASE_A_FACTORS)
    manifest = build_run_manifest(
        lane,
        mode="grid_baseline",
        window_start="2024-01-01",
        window_end="2024-06-30",
        n_combos=1,
        n_success=1,
        combo_factors=factors,
    )
    assert manifest["factor_formula_hash"] == factor_formula_hash(factors)
