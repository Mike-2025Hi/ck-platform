"""Watchlist CLI and persistence tests."""
import json

from click.testing import CliRunner
from ck_contracts.versions import read_versions

from ck_market.__main__ import main
from ck_market.watchlist import add_symbol, list_symbols, remove_symbol


def test_watchlist_add_bumps_versions(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setattr("ck_market.watchlist._project_root", lambda: tmp_path)

    add_symbol("600519.SH")
    user = json.loads((runtime / "market" / "watchlists" / "user.json").read_text(encoding="utf-8"))
    assert "600519.SH" in user["symbols"]
    versions = read_versions()
    assert "watchlists" in versions
    assert versions["watchlists"]["symbol_count"] == 1


def test_watchlist_remove_updates_user_and_versions(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setattr("ck_market.watchlist._project_root", lambda: tmp_path)

    add_symbol("600519.SH")
    add_symbol("000001.SZ")
    remove_symbol("600519.SH")

    user = json.loads((runtime / "market" / "watchlists" / "user.json").read_text(encoding="utf-8"))
    assert user["symbols"] == ["000001.SZ"]
    assert read_versions()["watchlists"]["symbol_count"] == 1


def test_watchlist_list_symbols(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setattr("ck_market.watchlist._project_root", lambda: tmp_path)

    add_symbol("000001.SZ")
    add_symbol("600519.SH")
    assert list_symbols() == ["000001.SZ", "600519.SH"]


def test_watchlist_cli_add_list_remove(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    monkeypatch.setattr("ck_market.watchlist._project_root", lambda: tmp_path)

    runner = CliRunner()
    result = runner.invoke(main, ["watchlist", "add", "600519.SH"])
    assert result.exit_code == 0, result.output

    result = runner.invoke(main, ["watchlist", "list"])
    assert result.exit_code == 0
    assert "600519.SH" in result.output

    result = runner.invoke(main, ["watchlist", "remove", "600519.SH"])
    assert result.exit_code == 0
    assert list_symbols() == []
