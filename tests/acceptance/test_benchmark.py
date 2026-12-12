"""Backtest benchmark smoke test (R-26)."""
import subprocess
import sys
from pathlib import Path


def test_benchmark_backtest_under_threshold():
    root = Path(__file__).resolve().parents[2]
    env = __import__("os").environ.copy()
    env["PYTHONPATH"] = ":".join([
        str(root / "packages" / "ck-contracts" / "src"),
        str(root / "packages" / "ck-data" / "src"),
        str(root / "packages" / "ck-research" / "src"),
    ])
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "benchmark_backtest.py")],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
