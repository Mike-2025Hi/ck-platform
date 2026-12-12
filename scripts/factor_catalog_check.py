#!/usr/bin/env python3
"""Factor catalog scan — quant vs ck-research vs ck-sim (F-CAT-1/2)."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "tests" / "fixtures" / "factor_catalog.json"

# Ensure package imports resolve when invoked directly.
sys.path[:0] = [
    str(ROOT / "packages" / "ck-contracts" / "src"),
    str(ROOT / "packages" / "ck-research" / "src"),
    str(ROOT / "packages" / "ck-sim" / "src"),
]

from ck_contracts.factors import PHASE_A_FACTORS, PHASE_B_FACTORS  # noqa: E402


def _ck_sim_factors() -> set[str]:
    score_path = ROOT / "packages" / "ck-sim" / "src" / "ck_sim" / "score.py"
    text = score_path.read_text(encoding="utf-8")
    return set(re.findall(r'if name == "([a-z0-9_]+)"', text))


def _ck_research_factors() -> set[str]:
    from ck_research.factors.base import FACTOR_REGISTRY, LANE_FACTOR_POOLS, load_lane_factors

    for lane_id in LANE_FACTOR_POOLS:
        load_lane_factors(lane_id)
    return set(FACTOR_REGISTRY)


def _lane_pools(name: str) -> list[str]:
    from ck_research.factors.base import LANE_FACTOR_POOLS

    return [lane for lane, pool in LANE_FACTOR_POOLS.items() if name in pool]


def _parity_tier(name: str) -> str:
    if name in PHASE_A_FACTORS:
        return "A"
    if name in PHASE_B_FACTORS:
        return "B"
    return "none"


def _quant_factors(quant_root: Path) -> dict[str, dict]:
    """Return {name: {category, quant_status}} from quant-engine via subprocess."""
    script = """
import json
import sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
try:
    from quant_engine.factor_hub.registry import expand_all
    entries = expand_all()
    out = {}
    for e in entries:
        name = e.get("name") or e.get("factor_name")
        if not name:
            continue
        out[name] = {
            "category": e.get("category", "unknown"),
            "quant_status": e.get("status", "runnable"),
        }
    print(json.dumps(out))
except Exception as exc:
    print(json.dumps({"__error__": str(exc)}))
"""
    env = os.environ.copy()
    try:
        proc = subprocess.run(
            [sys.executable, "-c", script, str(quant_root)],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if proc.returncode != 0:
        return {}
    try:
        payload = json.loads(proc.stdout.strip() or "{}")
    except json.JSONDecodeError:
        return {}
    if "__error__" in payload:
        return {}
    return payload


def build_catalog(*, quant_root: Path | None = None) -> dict:
    research = _ck_research_factors()
    sim = _ck_sim_factors()
    quant = _quant_factors(quant_root) if quant_root and quant_root.is_dir() else {}

    all_names = sorted(research | sim | set(PHASE_A_FACTORS) | set(PHASE_B_FACTORS) | set(quant))

    factors: list[dict] = []
    for name in all_names:
        qmeta = quant.get(name, {})
        factors.append({
            "name": name,
            "category": qmeta.get("category", "unknown"),
            "quant_status": qmeta.get("quant_status", "unknown"),
            "ck_research": name in research,
            "ck_sim": name in sim,
            "parity_tier": _parity_tier(name),
            "lane_pools": _lane_pools(name),
        })

    return {
        "quant_engine_root": str(quant_root) if quant_root else None,
        "factors": factors,
    }


def validate_catalog(data: dict) -> list[str]:
    errors: list[str] = []
    phase_a = [r for r in data.get("factors", []) if r.get("parity_tier") == "A"]
    if len(phase_a) != len(PHASE_A_FACTORS):
        errors.append(f"expected {len(PHASE_A_FACTORS)} Phase A rows, got {len(phase_a)}")
    for row in phase_a:
        if not row.get("ck_research") or not row.get("ck_sim"):
            errors.append(f"Phase A factor {row.get('name')} missing ck_research or ck_sim")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate or update factor catalog baseline.")
    parser.add_argument("--update", action="store_true", help="Write tests/fixtures/factor_catalog.json")
    args = parser.parse_args()

    quant_root = Path(os.environ.get("QUANT_ENGINE_ROOT", "~/Projects/quant-engine")).expanduser()
    if not quant_root.is_dir():
        quant_root = None

    catalog = build_catalog(quant_root=quant_root)

    if args.update:
        CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CATALOG_PATH.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {CATALOG_PATH} ({len(catalog['factors'])} factors)")
        return 0

    if not CATALOG_PATH.exists():
        print(f"Missing baseline: {CATALOG_PATH} — run with --update", file=sys.stderr)
        return 1

    baseline = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    errors = validate_catalog(baseline)
    if baseline != catalog:
        # Compare factor sets ignoring quant_engine_root metadata drift.
        base_names = {r["name"]: r for r in baseline.get("factors", [])}
        cur_names = {r["name"]: r for r in catalog.get("factors", [])}
        for name in sorted(set(base_names) | set(cur_names)):
            if name not in base_names:
                errors.append(f"baseline missing factor row: {name}")
            elif name not in cur_names:
                errors.append(f"catalog missing factor row: {name}")
            else:
                for key in ("ck_research", "ck_sim", "parity_tier", "lane_pools"):
                    if base_names[name].get(key) != cur_names[name].get(key):
                        errors.append(
                            f"{name}.{key}: baseline={base_names[name].get(key)!r} "
                            f"current={cur_names[name].get(key)!r}"
                        )

    if errors:
        print("Factor catalog check FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"Factor catalog OK ({len(catalog['factors'])} factors, {len(PHASE_A_FACTORS)} Phase A)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
