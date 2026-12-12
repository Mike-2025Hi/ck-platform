"""Universe param consistency — research lane vs sim account snapshot (BT-5)."""
from pathlib import Path

from ck_contracts.config_loader import load_yaml

REPO = Path(__file__).resolve().parents[2]
LANE_UNIVERSE = REPO / "config" / "research" / "lanes" / "trend" / "lane.yaml"
SIM_UNIVERSE = REPO / "config" / "sim" / "accounts" / "trend_main.yaml"


def test_trend_lane_universe_matches_trend_main():
    lane_cfg = load_yaml(LANE_UNIVERSE)
    sim_cfg = load_yaml(SIM_UNIVERSE)
    lane_u = lane_cfg.get("universe", {})
    sim_u = sim_cfg.get("universe", {})
    assert lane_u, "lane.yaml missing universe block"
    assert sim_u, "trend_main.yaml missing universe block"
    assert lane_u == sim_u
