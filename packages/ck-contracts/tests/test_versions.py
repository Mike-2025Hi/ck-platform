"""versions.json merge-write bus tests."""
import json

from ck_contracts.versions import bump_version, file_version, read_versions, versions_path


def test_file_version_deterministic(tmp_path, monkeypatch):
    f = tmp_path / "data.json"
    f.write_text('{"a":1}', encoding="utf-8")
    assert file_version(f) == file_version(f)


def test_bump_version_merge_preserves_other_domains(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    vpath = versions_path()
    vpath.write_text(json.dumps({"quotes": {"version": "old"}}), encoding="utf-8")
    bump_version("watchlists", {"version": "w1", "symbol_count": 2})
    data = read_versions()
    assert data["quotes"]["version"] == "old"
    assert data["watchlists"]["symbol_count"] == 2
    assert "updated_at" in data


def test_bump_version_subkey_merge(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    bump_version("scores", {"version": "s1", "scored_at": "2026-06-14T10:00:00Z"}, subkey="trend_main")
    bump_version("scores", {"version": "s2", "scored_at": "2026-06-14T11:00:00Z"}, subkey="other")
    data = read_versions()
    assert data["scores"]["trend_main"]["version"] == "s1"
    assert data["scores"]["other"]["version"] == "s2"
