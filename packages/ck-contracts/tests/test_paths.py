
import pytest

from ck_contracts.paths import StoragePaths, resolve_logs_path


def test_logs_path_on_ssd(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    sp = StoragePaths.from_env()
    assert sp.logs_root == tmp_path / "logs"
    p = resolve_logs_path("research", lane_id="trend")
    assert p == tmp_path / "logs" / "research" / "lanes" / "trend"


def test_ensure_ssd_mounted_raises(tmp_path, monkeypatch):
    missing = tmp_path / "missing_ssd"
    monkeypatch.setenv("CK_SSD_ROOT", str(missing))
    with pytest.raises(FileNotFoundError):
        StoragePaths.from_env().ensure_ssd_mounted()
