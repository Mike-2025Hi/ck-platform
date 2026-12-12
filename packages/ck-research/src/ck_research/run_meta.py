"""Run metadata helpers (R-02)."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from ck_contracts.execution import execution_rules_hash
from ck_contracts.factors import PHASE_A_FACTORS, factor_formula_hash
from ck_contracts.paths import StoragePaths
from ck_data.manifest import read_manifest

from ck_research.lane import LaneContext


def git_commit() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return out.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def config_digest(*paths: Path) -> str:
    digest = hashlib.sha256()
    for path in paths:
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def warehouse_snapshot_id(paths: StoragePaths | None = None) -> str | None:
    manifest = read_manifest(paths or StoragePaths.from_env())
    return manifest.get("warehouse_snapshot_id") or manifest.get("latest_ingest_id")


def build_run_manifest(
    lane: LaneContext,
    *,
    mode: str,
    window_start: str,
    window_end: str,
    n_combos: int,
    n_success: int,
    extra_config_paths: list[Path] | None = None,
    combo_factors: list[str] | None = None,
    factor_pool: list[str] | None = None,
    combos: list[dict] | None = None,
    known_deviations: list[str] | None = None,
) -> dict:
    cfg_paths = [lane.lane_config_path, *(extra_config_paths or [])]
    manifest: dict = {
        "lane_id": lane.lane_id,
        "mode": mode,
        "validation_status": "pending",
        "git_commit": git_commit(),
        "config_digest": config_digest(*cfg_paths),
        "warehouse_snapshot_id": warehouse_snapshot_id(),
        "execution_rules_hash": execution_rules_hash(),
        "window_start": window_start,
        "window_end": window_end,
        "n_combos": n_combos,
        "n_success": n_success,
        "n_error": n_combos - n_success,
    }
    if combo_factors and set(combo_factors).issubset(set(PHASE_A_FACTORS)):
        manifest["factor_formula_hash"] = factor_formula_hash(combo_factors)
    elif factor_pool:
        manifest["factor_formula_hash"] = factor_formula_hash(factor_pool)
    if known_deviations:
        manifest["known_deviations"] = known_deviations
    if combos:
        manifest["combos"] = [
            {
                "combo_id": c.get("combo_id"),
                "factors": c.get("factors", []),
                "scoring_mode": c.get("scoring_mode", "raw"),
            }
            for c in combos
        ]
    return manifest
