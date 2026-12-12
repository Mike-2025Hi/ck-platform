"""Research → sim promotion (ComboSnapshot export)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import yaml
from ck_contracts.config_loader import load_yaml
from ck_contracts.factors import factor_formula_hash
from ck_contracts.paths import resolve_local_path
from loguru import logger

from ck_research.kb import FactorKB
from ck_research.lane import LaneContext, project_root
from ck_research.store import ResultStore


def _load_audit_report(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _audit_passed(report: dict) -> bool:
    return report.get("overall") == "PASS"


def _write_promotion_entry(
    *,
    combo_id: str,
    lane_id: str,
    run_id: str,
    audit_report_path: str,
    factor_formula_hash_value: str,
    account_id: str,
    promoted_by: str = "ck-research",
) -> dict:
    path = resolve_local_path("audit", "promotions.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {"promotions": []}
    entry = {
        "combo_id": combo_id,
        "lane_id": lane_id,
        "run_id": run_id,
        "audit_report_path": audit_report_path,
        "factor_formula_hash": factor_formula_hash_value,
        "promoted_at": datetime.now(timezone.utc).isoformat(),
        "promoted_by": promoted_by,
        "account_id": account_id,
    }
    data.setdefault("promotions", []).append(entry)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return entry


def export_combo_snapshot(
    *,
    lane_id: str,
    combo_id: str,
    run_id: str,
    account_id: str,
    audit_report_path: Path | str,
    dry_run: bool = False,
    config_root: Path | None = None,
    promoted_by: str = "ck-research",
) -> int:
    root = config_root or project_root()
    audit_path = Path(audit_report_path)
    if not audit_path.exists():
        logger.error(f"audit report not found: {audit_path}")
        return 1

    report = _load_audit_report(audit_path)
    if not _audit_passed(report):
        logger.error(f"audit not PASS: overall={report.get('overall')!r}")
        return 2

    lane = LaneContext.from_config(lane_id, config_root=root)
    kb = FactorKB(lane.kb_path)
    combo = kb.get_combo(combo_id)
    if combo is None:
        logger.error(f"combo {combo_id!r} not found in KB")
        return 3

    store = ResultStore(lane)
    try:
        run_manifest = store.load_run_manifest(run_id)
    except FileNotFoundError:
        logger.error(f"run {run_id!r} not found")
        return 4

    run_combos = run_manifest.get("combos") or []
    scoring_mode = "raw"
    for entry in run_combos:
        if entry.get("combo_id") == combo_id:
            scoring_mode = entry.get("scoring_mode", "raw")
            break

    if scoring_mode != "percentile":
        logger.error(f"combo {combo_id!r} scoring_mode={scoring_mode!r}; promote requires percentile")
        return 5

    factors = combo["factors"]
    formula_hash = factor_formula_hash(factors)
    universe = dict(lane.config.get("universe", {}))
    snapshot = {
        "account_id": account_id,
        "lane_id": lane_id,
        "combo_id": combo_id,
        "strategy_id": combo.get("strategy_id", lane_id),
        "factors": factors,
        "factor_formula_hash": formula_hash,
        "universe": universe,
        "scoring_mode": "percentile",
        "promoted_from_run_id": run_id,
        "promoted_at": datetime.now(timezone.utc).isoformat(),
        "max_positions": 8,
        "rebalance_freq": "weekly",
        "buy_score_min": 80,
        "sell_score_max": 30,
        "max_buys_per_cycle": 3,
        "position_ratio": 0.18,
    }

    account_path = root / "config" / "sim" / "accounts" / f"{account_id}.yaml"
    existing = load_yaml(account_path) if account_path.exists() else {}
    for key in ("max_positions", "rebalance_freq", "buy_score_min", "sell_score_max", "max_buys_per_cycle", "position_ratio"):
        if key in existing:
            snapshot[key] = existing[key]

    logger.info(f"promote export {combo_id} → {account_path} (dry_run={dry_run})")
    if dry_run:
        return 0

    account_path.parent.mkdir(parents=True, exist_ok=True)
    account_path.write_text(
        yaml.safe_dump(snapshot, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    _write_promotion_entry(
        combo_id=combo_id,
        lane_id=lane_id,
        run_id=run_id,
        audit_report_path=str(audit_path),
        factor_formula_hash_value=formula_hash,
        account_id=account_id,
        promoted_by=promoted_by,
    )
    return 0
