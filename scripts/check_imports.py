#!/usr/bin/env python3
"""Enforce ck-platform package dependency matrix (spec §6)."""
from __future__ import annotations

import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / "packages"

FORBIDDEN: dict[str, set[str]] = {
    "ck-web": {"ck-research", "ck-data", "ck-validate", "ck-logd"},
    "ck-sim": {"ck-research", "ck-web", "ck-validate"},
    "ck-research": {"ck-web", "ck-sim", "ck-validate", "ck-logd"},
    "ck-validate": {"ck-web", "ck-research", "ck-logd", "ck-sim", "ck-market"},
    "ck-market": {"ck-research", "ck-web", "ck-sim", "ck-validate"},
    "ck-logd": {"ck-research", "ck-web", "ck-sim", "ck-validate", "ck-data"},
    "ck-data": {"ck-web", "ck-sim", "ck-research", "ck-validate", "ck-logd", "ck-market"},
    "ck-portfolio": {"ck-research", "ck-web", "ck-sim", "ck-validate", "ck-data", "ck-logd", "ck-market"},
}


def _deps(pkg: str) -> list[str]:
    path = PACKAGES / pkg / "pyproject.toml"
    if not path.exists():
        return []
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    deps = data.get("project", {}).get("dependencies", [])
    out: list[str] = []
    for d in deps:
        name = d.split("[")[0].strip().lower()
        if name.startswith("ck-"):
            out.append(name)
    return out


def main() -> int:
    errors: list[str] = []
    for pkg, forbidden in FORBIDDEN.items():
        pyproject = PACKAGES / pkg / "pyproject.toml"
        if not pyproject.exists():
            errors.append(f"missing pyproject for {pkg}")
            continue
        for dep in _deps(pkg):
            if dep in forbidden:
                errors.append(f"{pkg} must not depend on {dep} (spec §6)")

    if errors:
        print("Import isolation FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print("Import isolation OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
