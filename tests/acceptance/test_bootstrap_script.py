"""Bootstrap script smoke tests (no production migrate)."""
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "bootstrap_platform.sh"


def test_bootstrap_script_syntax():
    proc = subprocess.run(
        ["bash", "-n", str(SCRIPT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_bootstrap_skip_migrate_creates_dirs(tmp_path):
    ssd = tmp_path / "ssd"
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=str(ROOT),
        env={
            **__import__("os").environ,
            "CK_SSD_ROOT": str(ssd),
            "CK_LOCAL_ROOT": str(tmp_path / "runtime"),
            "SKIP_MIGRATE": "1",
        },
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    for rel in (
        "warehouse/daily",
        "warehouse/valuation",
        "warehouse/archive/daily_pre2020",
        "backtest",
        "audit",
        "logs",
    ):
        assert (ssd / rel).is_dir(), rel
