"""PROMO-2/3 snapshot isolation + optional SSD mini backtest (RFA-T16)."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
import yaml

from ck_research.kb import FactorKB
from ck_research.lane import LaneContext
from ck_research.promote import export_combo_snapshot
from ck_research.store import ResultStore

pytestmark = pytest.mark.acceptance

REPO = Path(__file__).resolve().parents[2]
SSD_ROOT = os.environ.get("CK_SSD_ROOT", "/Volumes/OWC4T/ck-platform-data")


def _ssd_mounted() -> bool:
    return Path(SSD_ROOT).exists() and (Path(SSD_ROOT) / "warehouse" / "manifest.json").exists()


requires_ssd = pytest.mark.skipif(
    not _ssd_mounted(),
    reason="CK_SSD_ROOT not mounted or warehouse manifest missing",
)


@pytest.fixture
def config_copy(tmp_path):
    shutil.copytree(REPO / "config", tmp_path / "config")
    return tmp_path


@pytest.fixture
def promo_env(monkeypatch, tmp_path):
    ssd = tmp_path / "ssd"
    runtime = tmp_path / "runtime"
    ssd.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(ssd))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    return tmp_path


def _pass_audit(path: Path) -> None:
    path.write_text(json.dumps({"overall": "PASS", "checks": []}), encoding="utf-8")


def _seed_promoted_account(repo: Path, env: Path) -> tuple[str, Path, Path]:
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
            "scoring_mode": "percentile",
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
    account_path = repo / "config" / "sim" / "accounts" / "trend_main.yaml"
    backup = account_path.read_text(encoding="utf-8")
    code = export_combo_snapshot(
        lane_id="trend",
        combo_id="tier1-aroon-oos",
        run_id=run_id,
        account_id="trend_main",
        audit_report_path=audit_path,
        config_root=repo,
    )
    assert code == 0
    return run_id, account_path, backup


def test_promo2_sim_yaml_edit_does_not_touch_research_files(promo_env, config_copy):
    """PROMO-2: editing sim account yaml must not mutate research KB/progress."""
    _run_id, account_path, backup = _seed_promoted_account(config_copy, promo_env)
    lane = LaneContext.from_config("trend", config_root=config_copy)
    kb_before = lane.kb_path.read_bytes() if lane.kb_path.exists() else b""
    progress_before = (
        lane.progress_path.read_bytes() if lane.progress_path.exists() else b""
    )

    exported = yaml.safe_load(account_path.read_text(encoding="utf-8"))
    exported["max_positions"] = 99
    account_path.write_text(yaml.safe_dump(exported, sort_keys=False), encoding="utf-8")

    kb_after = lane.kb_path.read_bytes() if lane.kb_path.exists() else b""
    progress_after = (
        lane.progress_path.read_bytes() if lane.progress_path.exists() else b""
    )
    assert kb_before == kb_after
    assert progress_before == progress_after
    account_path.write_text(backup, encoding="utf-8")


def test_promo3_grid_edit_does_not_mutate_promoted_sim_snapshot(promo_env, config_copy):
    """PROMO-3: research grid config changes must not rewrite promoted sim yaml."""
    _run_id, account_path, backup = _seed_promoted_account(config_copy, promo_env)
    snapshot_before = yaml.safe_load(account_path.read_text(encoding="utf-8"))

    grid_path = config_copy / "config" / "research" / "lanes" / "trend" / "grid.yaml"
    grid_backup = grid_path.read_text(encoding="utf-8")
    grid = yaml.safe_load(grid_backup)
    grid["max_combos"] = 999
    grid["min_factors"] = 1
    grid_path.write_text(yaml.safe_dump(grid, sort_keys=False), encoding="utf-8")

    snapshot_after = yaml.safe_load(account_path.read_text(encoding="utf-8"))
    assert snapshot_after["combo_id"] == snapshot_before["combo_id"]
    assert snapshot_after["factors"] == snapshot_before["factors"]
    assert snapshot_after["universe"] == snapshot_before["universe"]
    assert snapshot_after["factor_formula_hash"] == snapshot_before["factor_formula_hash"]

    grid_path.write_text(grid_backup, encoding="utf-8")
    account_path.write_text(backup, encoding="utf-8")


@requires_ssd
def test_promote_dry_run_after_mini_grid_smoke(config_copy, monkeypatch):
    """Optional RB-F path: dry-run promote after real warehouse grid (SSD only)."""
    from unittest.mock import patch

    import pandas as pd

    from ck_research.runner import run_grid_baseline

    runtime = Path(os.environ.get("CK_LOCAL_ROOT", REPO / "runtime"))
    refresh = runtime / "ingest" / "last_refresh.json"
    if not refresh.exists():
        pytest.skip("ingest last_refresh missing")

    # Never publish synthetic trades to the active research lane.
    runtime = config_copy / "runtime"
    ssd = config_copy / "ssd"
    (runtime / "ingest").mkdir(parents=True)
    (ssd / "warehouse").mkdir(parents=True)
    shutil.copy2(refresh, runtime / "ingest")
    shutil.copy2(Path(SSD_ROOT) / "warehouse" / "manifest.json", ssd / "warehouse")
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setenv("CK_SSD_ROOT", str(ssd))

    grid_path = config_copy / "config" / "research" / "lanes" / "trend" / "grid.yaml"
    grid_backup = grid_path.read_text(encoding="utf-8")
    grid = yaml.safe_load(grid_backup)
    grid["symbols"] = [
        "600519.SH",
        "000001.SZ",
        "600036.SH",
        "601318.SH",
        "000858.SZ",
        "600900.SH",
        "601166.SH",
        "600276.SH",
        "000333.SZ",
        "601888.SH",
    ]
    grid["window"] = {"start": "2025-05-01", "end": "2025-05-31"}
    grid["max_combos"] = 2
    grid_path.write_text(yaml.safe_dump(grid, sort_keys=False), encoding="utf-8")

    try:
        with patch("ck_research.runner._load_price_data") as load_mock:
            reader_rows = []
            for sym in grid["symbols"]:
                for i in range(22):
                    day = f"2025-05-{i + 1:02d}"
                    reader_rows.append({
                        "date": day,
                        "symbol": sym,
                        "open": 100.0,
                        "high": 101.0,
                        "low": 99.0,
                        "close": 100.0 + i * 0.01,
                        "volume": 1e6,
                        "amount": 1e8,
                        "_limit_status": "normal",
                        "_is_st": False,
                        "_is_corrupt": False,
                    })
            load_mock.return_value = (pd.DataFrame(reader_rows), None)
            code = run_grid_baseline("trend", config_root=config_copy)
        assert code == 0

        progress = json.loads(
            (runtime / "research" / "lanes" / "trend" / "progress.json").read_text()
        )
        run_id = progress["run_id"]
        promo_env_audit = runtime / "audit" / "e2e_dry_run.json"
        promo_env_audit.parent.mkdir(parents=True, exist_ok=True)
        _pass_audit(promo_env_audit)

        dry_code = export_combo_snapshot(
            lane_id="trend",
            combo_id="tier1-aroon-oos",
            run_id=run_id,
            account_id="trend_main",
            audit_report_path=promo_env_audit,
            dry_run=True,
            config_root=config_copy,
        )
        assert dry_code == 0
    finally:
        grid_path.write_text(grid_backup, encoding="utf-8")
