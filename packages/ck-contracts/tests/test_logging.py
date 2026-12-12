def test_setup_service_logging_creates_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    from ck_contracts.logging import setup_service_logging

    log = setup_service_logging("data", level="INFO", max_file_mb=500)
    log.info("hello ingest")
    log.complete()
    files = list((tmp_path / "logs" / "data").glob("*.log"))
    assert len(files) == 1
    assert "hello ingest" in files[0].read_text(encoding="utf-8")


def test_setup_service_logging_fallback_when_ssd_missing(monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", "/nonexistent/ck-ssd-root")
    from ck_contracts.logging import setup_service_logging

    log = setup_service_logging("data", level="INFO", max_file_mb=500)
    log.info("hello fallback")
    log.complete()
