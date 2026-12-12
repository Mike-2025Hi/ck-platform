import json
from pathlib import Path


def test_factor_catalog_baseline_exists():
    path = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "factor_catalog.json"
    assert path.exists()
    data = json.loads(path.read_text())
    phase_a = [r for r in data["factors"] if r.get("parity_tier") == "A"]
    assert len(phase_a) == 4
    assert all(r["ck_research"] and r["ck_sim"] for r in phase_a)
