

from ck_logd.quota import QuotaConfig, dir_size, reclaim_service_dir


def test_reclaim_deletes_oldest_until_under_quota(tmp_path):
    cfg = QuotaConfig(
        logs_root=tmp_path,
        max_file_mb=500,
        quota_bytes=100,
        reclaim_bytes=60,
        scan_interval_sec=60,
        service_paths=["data"],
    )
    service_dir = tmp_path / "data"
    service_dir.mkdir(parents=True)
    old = service_dir / "old.log"
    new = service_dir / "new.log"
    old.write_bytes(b"x" * 80)
    new.write_bytes(b"y" * 80)

    import os
    import time

    os.utime(old, (time.time() - 100, time.time() - 100))
    os.utime(new, (time.time(), time.time()))

    freed = reclaim_service_dir(service_dir, quota_bytes=cfg.quota_bytes, reclaim_bytes=cfg.reclaim_bytes)
    assert freed >= 60
    assert dir_size(service_dir) <= cfg.quota_bytes
    assert not old.exists()
    assert new.exists()
