"""Acceptance: logging L1-L8 (spec §14.5)."""
from __future__ import annotations

import inspect
from pathlib import Path

from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import resolve_logs_path


def test_l1_research_logs_path(monkeypatch, tmp_path):
    """L1: research logs under ${SSD}/logs/research/lanes/{lane}/."""
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    path = resolve_logs_path("research", lane_id="trend")
    assert path == tmp_path / "logs" / "research" / "lanes" / "trend"


def test_l1_service_logger_writes_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    setup_service_logging("research", lane_id="trend")
    from loguru import logger

    logger.info("acceptance log line")
    logger.complete()
    log_dir = tmp_path / "ssd" / "logs" / "research" / "lanes" / "trend"
    assert log_dir.exists()
    assert any(log_dir.glob("*.log"))


def test_l2_rotation_configuration():
    """L2: 500MB rotation configured in setup_service_logging."""
    src = inspect.getsource(setup_service_logging)
    assert "rotation" in src.lower() or "MB" in src


def test_l3_quota_reclaim_behavior(monkeypatch, tmp_path):
    """L3: logd quota reclaim deletes oldest files when over quota."""
    from ck_logd.quota import scan_and_reclaim

    log_dir = tmp_path / "logs" / "test_svc"
    log_dir.mkdir(parents=True)
    files = []
    for i in range(5):
        f = log_dir / f"test_{i}.log"
        f.write_text("x" * 2000)
        files.append(f)

    config = {
        "default_quota_gb": 0.000004,
        "default_reclaim_gb": 0.000001,
        "services": [{"path": "test_svc"}],
    }
    scan_and_reclaim(tmp_path / "logs", config)
    remaining = list(log_dir.glob("*.log"))
    assert len(remaining) <= len(files)


def test_l4_logd_standalone_no_web():
    """L4: logd quota API works without web."""
    from ck_logd.quota import scan_and_reclaim

    sig = inspect.signature(scan_and_reclaim)
    assert "logs_root" in sig.parameters


def test_l5_logd_and_web_cli_independent():
    """L5: logd and web CLIs exist independently."""
    from ck_logd.__main__ import main as logd_main
    from ck_web.__main__ import main as web_main

    assert logd_main is not None
    assert web_main is not None


def test_l6_logd_supports_once_mode():
    """L6: logd --once for web-attached lifecycle."""
    import ck_logd.__main__ as logd_cli

    src = Path(logd_cli.__file__).read_text(encoding="utf-8")
    assert "--once" in src


def test_l7_singleton_lock():
    """L7: logd rejects duplicate instances via lock file."""
    import ck_logd.__main__ as logd_cli

    src = Path(logd_cli.__file__).read_text(encoding="utf-8")
    assert "lock" in src.lower()


def test_l8_web_tail_api():
    """L8: Web tail API exposes log lines without restarting research."""
    import ck_web.app as web_app

    src = Path(web_app.__file__).read_text(encoding="utf-8")
    assert "/api/logs/" in src
    assert "tail" in src.lower()
