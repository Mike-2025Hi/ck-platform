"""Promotion audit trail tests (TAS-T4)."""

from ck_sim.promotion import load_promotions, record_promotion


def test_record_promotion_includes_account_id(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    record_promotion(
        combo_id="tier1-aroon-oos",
        lane_id="trend",
        run_id="quant-engine-oos",
        audit_report_path="quant-engine/data/cache/combo_research/validation/candidates_validation.json",
        account_id="trend_main",
        note="OOS Sharpe 0.728",
        promoted_by="quant-oos-trust",
    )
    data = load_promotions()
    entry = data["promotions"][-1]
    assert entry["account_id"] == "trend_main"
    assert entry["note"] == "OOS Sharpe 0.728"
    assert entry["combo_id"] == "tier1-aroon-oos"
