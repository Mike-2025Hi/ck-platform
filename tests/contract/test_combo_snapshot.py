import json
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.factors import PHASE_A_FACTORS, factor_formula_hash

REPO = Path(__file__).resolve().parents[2]
ACCOUNTS_DIR = REPO / "config" / "sim" / "accounts"
CATALOG_PATH = REPO / "tests" / "fixtures" / "factor_catalog.json"
KB_FIXTURE = REPO / "packages" / "ck-research" / "tests" / "fixtures" / "validation_combos.json"


def _phase_a_names() -> set[str]:
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return {
        row["name"]
        for row in data["factors"]
        if row.get("parity_tier") == "A"
    }


def _kb_fixture_combo_ids() -> set[str]:
    payload = json.loads(KB_FIXTURE.read_text(encoding="utf-8"))
    return {entry["combo_id"] for entry in payload["combos"]}


def test_sim_accounts_reference_catalog_or_kb():
    phase_a = _phase_a_names()
    kb_ids = _kb_fixture_combo_ids()
    assert phase_a == set(PHASE_A_FACTORS)

    account_files = sorted(ACCOUNTS_DIR.glob("*.yaml"))
    assert account_files, "expected at least one sim account yaml"

    for path in account_files:
        cfg = load_yaml(path)
        combo_id = cfg.get("combo_id")
        factors = cfg.get("factors", [])
        assert combo_id, f"{path.name} missing combo_id"
        assert factors, f"{path.name} missing factors"

        if combo_id in kb_ids or combo_id == "tier1-aroon-oos":
            continue

        unknown = set(factors) - phase_a
        assert not unknown, f"{path.name} factors not in Phase A catalog: {sorted(unknown)}"

        if cfg.get("factor_formula_hash"):
            assert cfg["factor_formula_hash"] == factor_formula_hash(factors)

        if combo_id == "tier1-aroon-oos" or path.stem == "trend_main":
            assert cfg.get("scoring_mode") == "percentile"
