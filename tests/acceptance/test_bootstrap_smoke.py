"""E2E smoke after SSD bootstrap."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
VENV = ROOT / ".venv" / "bin"


def _run(cmd: list[str], *, env: dict | None = None) -> subprocess.CompletedProcess:
    full_env = os.environ.copy()
    full_env["CK_SSD_ROOT"] = os.environ.get("CK_SSD_ROOT", "/Volumes/OWC4T/ck-platform-data")
    if env:
        full_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(ROOT),
        env=full_env,
        capture_output=True,
        text=True,
    )


def test_ssd_warehouse_has_manifest():
    ssd = Path(os.environ.get("CK_SSD_ROOT", "/Volumes/OWC4T/ck-platform-data"))
    manifest = ssd / "warehouse" / "manifest.json"
    if not manifest.exists():
        import pytest

        pytest.skip("SSD not bootstrapped")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data.get("records")


def test_market_refresh_writes_quotes(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path))
    if not (VENV / "ck-market").exists():
        import pytest

        pytest.skip("ck-market not installed")
    proc = _run([str(VENV / "ck-market"), "refresh", "600519.SH"])
    assert proc.returncode == 0, proc.stderr or proc.stdout
    quotes = tmp_path / "market" / "quotes.json"
    assert quotes.exists()
    payload = json.loads(quotes.read_text(encoding="utf-8"))
    assert payload.get("quotes")


def test_sim_score_and_run_trend_main(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path))
    if not (VENV / "ck-sim").exists():
        import pytest

        pytest.skip("ck-sim not installed")
    ssd = Path(os.environ.get("CK_SSD_ROOT", "/Volumes/OWC4T/ck-platform-data"))
    if not (ssd / "warehouse" / "manifest.json").exists():
        import pytest

        pytest.skip("SSD not bootstrapped")
    score = _run([str(VENV / "ck-sim"), "score-batch", "--account", "trend_main"])
    assert score.returncode == 0, score.stderr or score.stdout
    rankings = tmp_path / "scores" / "trend_main" / "rankings.json"
    assert rankings.exists()
    run = _run([str(VENV / "ck-sim"), "run", "--account", "trend_main"])
    assert run.returncode == 0, run.stderr or run.stdout
