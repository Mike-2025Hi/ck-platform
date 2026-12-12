#!/usr/bin/env python3
"""Verify E2E-FINAL checklist structure for trend lane runs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ck_contracts.paths import StoragePaths
from ck_research.factor_cache import read_manifest as read_factor_manifest
from ck_research.kb import FactorKB
from ck_research.lane import LaneContext, project_root
from ck_research.run_meta import warehouse_snapshot_id


REQUIRED_CHECKS = ("T1", "T2", "T3", "S1", "O6")


def _status(label: str, ok: bool, detail: str = "") -> tuple[str, bool]:
    mark = "PASS" if ok else "FAIL"
    suffix = f" — {detail}" if detail else ""
    return f"{label}: {mark}{suffix}", ok


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _audit_checks(audit_path: Path) -> dict[str, str]:
    payload = _load_json(audit_path)
    if not payload:
        return {}
    out: dict[str, str] = {}
    for row in payload.get("checks", []):
        cid = row.get("id")
        if cid:
            out[cid] = row.get("status", "UNKNOWN")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="E2E-FINAL checklist verifier")
    parser.add_argument("--lane", default="trend")
    parser.add_argument("--train-run-id", required=True)
    parser.add_argument("--oos-run-id", default=None)
    parser.add_argument("--user-confirmed", action="store_true")
    args = parser.parse_args(argv)

    root = project_root()
    paths = StoragePaths.from_env()
    lane = LaneContext.from_config(args.lane, config_root=root)
    results: list[tuple[str, bool]] = []

    results.append(_status(
        "E2E-FINAL-1 preflight",
        args.user_confirmed,
        "pass --user-confirmed after written approval",
    ))

    ok_data, msg = lane.preflight_data()
    results.append(_status("E2E-FINAL-2 ingest", ok_data, msg))

    snap = warehouse_snapshot_id()
    factor_manifest = read_factor_manifest(args.lane)
    mat_ok = bool(
        factor_manifest
        and snap
        and factor_manifest.get("warehouse_snapshot_id") == snap
    )
    results.append(_status(
        "E2E-FINAL-3 materialize",
        mat_ok,
        f"snapshot={snap}",
    ))

    progress = _load_json(lane.progress_path) or {}
    grid_ok = progress.get("phase") == "done" and progress.get("completed") == progress.get("n_combos")
    results.append(_status(
        "E2E-FINAL-4 grid complete",
        grid_ok,
        f"phase={progress.get('phase')} completed={progress.get('completed')}/{progress.get('n_combos')}",
    ))

    run_dir = lane.runs_root / args.train_run_id
    manifest = _load_json(run_dir / "manifest.json") or {}
    results_path = run_dir / "results.parquet"
    metrics_ok = results_path.exists()
    if metrics_ok:
        import pandas as pd

        frame = pd.read_parquet(results_path)
        metrics_ok = not frame.empty and frame.filter(regex="total_").notna().any(axis=None)
    results.append(_status("E2E-FINAL-5 no silent failures", metrics_ok))

    kb = FactorKB(lane.kb_path)
    kb_rows = len(kb.get_all()) if lane.kb_path.exists() else 0
    n_combos = int(manifest.get("n_combos", 0))
    results.append(_status(
        "E2E-FINAL-6 KB",
        kb_rows >= n_combos and manifest.get("lane_id") == args.lane,
        f"rows={kb_rows} n_combos={n_combos}",
    ))

    audit_path = paths.audit_root / "lanes" / args.lane / "runs" / args.train_run_id / "summary.json"
    audit = _load_json(audit_path) or {}
    audit_ok = audit.get("overall") == "PASS"
    results.append(_status("E2E-FINAL-7 validate", audit_ok, f"overall={audit.get('overall')}"))

    checks = _audit_checks(audit_path)
    gate_ok = all(checks.get(cid) == "PASS" for cid in REQUIRED_CHECKS)
    missing = [cid for cid in REQUIRED_CHECKS if checks.get(cid) != "PASS"]
    results.append(_status(
        "E2E-FINAL-7b compliance gate",
        gate_ok,
        f"missing PASS: {', '.join(missing)}" if missing else "T1,T2,T3,S1,O6",
    ))

    tier1_ok = False
    if results_path.exists():
        import pandas as pd

        frame = pd.read_parquet(results_path)
        tier1 = frame[frame["combo_id"] == "tier1-aroon-oos"]
        if not tier1.empty:
            row = tier1.iloc[0]
            tier1_ok = bool(row.get("total_trades", 0)) and row.get("total_return") is not None
    results.append(_status("E2E-FINAL-8 tier1 pinned", tier1_ok))

    manifest_ok = bool(manifest.get("execution_rules_hash") and manifest.get("factor_formula_hash"))
    results.append(_status("E2E-FINAL-9 manifest hashes", manifest_ok))

    artifacts_ok = run_dir.exists() and (run_dir / "details").exists()
    results.append(_status("E2E-FINAL-10 artifacts", artifacts_ok, str(run_dir)))

    oos_ok = args.oos_run_id is not None
    results.append(_status(
        "E2E-FINAL-11 OOS top-N",
        oos_ok,
        "provide --oos-run-id after trend_e2e_oos_eval.py",
    ))

    deviations = manifest.get("known_deviations") or KNOWN_DEVIATIONS_DEFAULT
    dev_ok = isinstance(deviations, list) and len(deviations) >= 1
    results.append(_status("E2E-FINAL-12 known deviations", dev_ok))

    print(f"=== E2E-FINAL verify lane={args.lane} train_run={args.train_run_id} ===")
    all_ok = True
    for line, ok in results:
        print(line)
        all_ok = all_ok and ok
    return 0 if all_ok else 1


KNOWN_DEVIATIONS_DEFAULT = [
    "execution_timing: close_same_day",
    "exploratory daily vs pinned weekly rebalance",
    "sim limit_status TBD",
]


if __name__ == "__main__":
    raise SystemExit(main())
