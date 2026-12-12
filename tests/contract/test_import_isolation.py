"""Enforce ck-platform package dependency matrix (spec §6)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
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

STUB_PACKAGES = [
    "ck-web",
    "ck-data",
    "ck-research",
    "ck-validate",
    "ck-sim",
    "ck-market",
]


def _deps(pkg: str) -> list[str]:
    """Read pyproject.toml and return list of ck-* dependencies."""
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib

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


@pytest.mark.parametrize("pkg", STUB_PACKAGES)
def test_stub_package_pyproject_exists(pkg: str) -> None:
    assert (PACKAGES / pkg / "pyproject.toml").is_file()


@pytest.mark.parametrize("pkg,forbidden", [
    (pkg, frob) for pkg, frob in FORBIDDEN.items()
    if (PACKAGES / pkg / "pyproject.toml").exists()
])
def test_no_forbidden_dependency(pkg, forbidden):
    """Each package must not depend on forbidden cross-layer packages."""
    deps = _deps(pkg)
    violations = [d for d in deps if d in forbidden]
    assert not violations, (
        f"{pkg} must not depend on {violations} (spec §6). Dependencies: {deps}"
    )


def test_ck_contracts_has_no_internal_deps():
    """ck-contracts is the foundation — no internal package dependencies."""
    deps = _deps("ck-contracts")
    internal = [d for d in deps if d.startswith("ck-")]
    assert not internal, f"ck-contracts should have no ck-* deps, got: {internal}"


def test_ck_data_depends_on_contracts():
    """ck-data must depend on ck-contracts (shared warehouse path/cleaner contracts)."""
    deps = _deps("ck-data")
    assert "ck-contracts" in deps, f"ck-data should depend on ck-contracts, got: {deps}"


def test_check_imports_script_passes() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_imports.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_ci_script_exists_and_executable() -> None:
    ci = ROOT / "scripts" / "ci.sh"
    assert ci.is_file()
    assert ci.stat().st_mode & 0o111
