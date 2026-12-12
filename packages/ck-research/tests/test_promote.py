import json
from pathlib import Path

import pytest
import yaml
from ck_contracts.factors import factor_formula_hash

from ck_research.kb import FactorKB
from ck_research.lane import LaneContext
from ck_research.promote import export_combo_snapshot
from ck_research.store import ResultStore


@pytest.fixture
def promote_env(monkeypatch, tmp_path):
    ssd = tmp_path / "ssd"
    runtime = tmp_path / "runtime"
    ssd.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(ssd))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    return tmp_path


def _pass_audit(path: Path) -> None:
    path.write_text(json.dumps({"overall": "PASS", "checks": []}), encoding="utf-8")


def _fail_audit(path: Path) -> None:
    path.write_text(json.dumps({"overall": "FAIL", "checks": []}), encoding="utf-8")


def _seed_kb_and_run(repo: Path, env: Path, *, scoring_mode: str = "percentile") -> tuple[str, Path]:
    lane = LaneContext.from_config("trend", config_root=repo)
    lane.kb_path.parent.mkdir(parents=True, exist_ok=True)
    kb = FactorKB(lane.kb_path)
    factors = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]
    kb.add_combos([{
        "combo_id": "tier1-aroon-oos",
        "strategy_id": "trend",
        "factors": factors,
        "source": "pinned",
    }])

    store = ResultStore(lane)
    manifest = {
        "mode": "grid_baseline",
        "combos": [{
            "combo_id": "tier1-aroon-oos",
            "factors": factors,
            "scoring_mode": scoring_mode,
        }],
        "n_combos": 1,
        "n_success": 1,
    }
    run_id = store.save_run(manifest, [{
        "combo_id": "tier1-aroon-oos",
        "strategy_id": "trend",
        "factors": factors,
        "window_start": "2024-01-01",
        "window_end": "2024-06-30",
        "metrics": {"total_return": 0.1},
        "trades": [],
    }])
    audit_path = env / "audit.json"
    _pass_audit(audit_path)
    return run_id, audit_path


def test_audit_fail_blocks_promote(promote_env):
    repo = Path(__file__).resolve().parents[3]
    run_id, _ = _seed_kb_and_run(repo, promote_env)
    audit_path = promote_env / "fail.json"
    _fail_audit(audit_path)
    code = export_combo_snapshot(
        lane_id="trend",
        combo_id="tier1-aroon-oos",
        run_id=run_id,
        account_id="trend_main",
        audit_report_path=audit_path,
        config_root=repo,
    )
    assert code == 2


def test_raw_scoring_mode_blocks_promote(promote_env):
    repo = Path(__file__).resolve().parents[3]
    run_id, audit_path = _seed_kb_and_run(repo, promote_env, scoring_mode="raw")
    code = export_combo_snapshot(
        lane_id="trend",
        combo_id="tier1-aroon-oos",
        run_id=run_id,
        account_id="trend_main",
        audit_report_path=audit_path,
        config_root=repo,
    )
    assert code == 5


def test_export_writes_yaml_fields(promote_env, monkeypatch):
    repo = Path(__file__).resolve().parents[3]
    account_path = repo / "config" / "sim" / "accounts" / "trend_main.yaml"
    backup = account_path.read_text(encoding="utf-8")
    run_id, audit_path = _seed_kb_and_run(repo, promote_env)

    try:
        code = export_combo_snapshot(
            lane_id="trend",
            combo_id="tier1-aroon-oos",
            run_id=run_id,
            account_id="trend_main",
            audit_report_path=audit_path,
            config_root=repo,
        )
        assert code == 0
        exported = yaml.safe_load(account_path.read_text(encoding="utf-8"))
        factors = ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"]
        assert exported["factor_formula_hash"] == factor_formula_hash(factors)
        assert exported["scoring_mode"] == "percentile"
        assert exported["combo_id"] == "tier1-aroon-oos"
        assert exported["universe"]["mode"] == "liquidity_top"
        assert exported["promoted_from_run_id"] == run_id

        promotions = json.loads(
            (promote_env / "runtime" / "audit" / "promotions.json").read_text(encoding="utf-8")
        )
        entry = promotions["promotions"][-1]
        assert entry["factor_formula_hash"] == factor_formula_hash(factors)
        assert entry["audit_report_path"] == str(audit_path)
    finally:
        account_path.write_text(backup, encoding="utf-8")
