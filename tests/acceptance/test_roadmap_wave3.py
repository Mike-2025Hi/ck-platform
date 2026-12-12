"""Wave 3 acceptance RB6."""
from ck_validate.reconcile import reconcile_week


def test_rb6_export(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))
    (tmp_path / "ssd").mkdir()
    (tmp_path / "runtime").mkdir()
    report = reconcile_week("trend", "trend_main", week="2024-06-03", run_id="missing")
    assert report.overall == "FAIL"
