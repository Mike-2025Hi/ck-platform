"""Package isolation acceptance (A1 subset via import matrix)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def _root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_a1_import_isolation_script_passes():
    proc = subprocess.run(
        [sys.executable, str(_root() / "scripts" / "check_imports.py")],
        capture_output=True,
        text=True,
        cwd=str(_root()),
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_ck_web_does_not_import_research_modules():
    web_dir = _root() / "packages" / "ck-web" / "src" / "ck_web"
    forbidden = ("ck_research", "ck_data.ingest", "from ck_data import ingest")
    for path in web_dir.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"{path} contains forbidden import {token}"
