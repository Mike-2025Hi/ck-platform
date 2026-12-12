"""R-25 schema migration smoke test."""
import json
import subprocess
import sys
from pathlib import Path


def test_migrate_schema_dry_run(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    wh = tmp_path / "warehouse"
    wh.mkdir()
    (wh / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "records": []}),
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[2]
    env = __import__("os").environ.copy()
    env["PYTHONPATH"] = str(root / "packages" / "ck-contracts" / "src")
    env["CK_SSD_ROOT"] = str(tmp_path)
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "migrate_schema.py"), "--from", "1", "--to", "2", "--dry-run"],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    manifest = json.loads((wh / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
