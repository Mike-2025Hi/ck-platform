from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def test_ck_logd_serve_once_writes_logd_log(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    config = ROOT / "config" / "logd" / "quota.yaml"
    assert config.is_file()

    import os

    env = os.environ.copy()
    env["CK_SSD_ROOT"] = str(tmp_path)
    env["CK_LOCAL_ROOT"] = str(tmp_path / "runtime")
    env["PYTHONPATH"] = (
        f"{ROOT / 'packages' / 'ck-contracts' / 'src'}"
        f":{ROOT / 'packages' / 'ck-logd' / 'src'}"
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ck_logd",
            "serve",
            "--config",
            str(config),
            "--once",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    logs = list((tmp_path / "logs" / "logd").glob("*.log"))
    assert logs, "expected logd service log under ${SSD}/logs/logd/"
