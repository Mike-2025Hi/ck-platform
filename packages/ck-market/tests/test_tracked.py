"""Tracked universe and merge quotes tests."""
import json

import pytest
from ck_contracts.versions import read_versions

from ck_market.providers.tencent import Quote
from ck_market.quotes import merge_refresh_quotes
from ck_market.tracked import resolve_tracked_symbols


@pytest.fixture
def env_roots(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    return tmp_path, runtime


def test_resolve_tracked_includes_watchlist_and_rankings(env_roots, monkeypatch):
    tmp_path, runtime = env_roots
    wl_dir = tmp_path / "config" / "market" / "watchlists"
    wl_dir.mkdir(parents=True)
    (wl_dir / "default.yaml").write_text(
        "id: default\nsymbols:\n  - 600519.SH\n",
        encoding="utf-8",
    )
    rankings_dir = runtime / "scores" / "trend_main"
    rankings_dir.mkdir(parents=True)
    rankings_dir.joinpath("rankings.json").write_text(
        json.dumps({"items": [{"rank": 1, "symbol": "000001.SZ"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr("ck_market.watchlist._project_root", lambda: tmp_path)
    monkeypatch.setattr("ck_market.tracked._project_root", lambda: tmp_path)

    syms = resolve_tracked_symbols()
    assert "600519.SH" in syms
    assert "000001.SZ" in syms


def test_resolve_tracked_includes_user_watchlist(env_roots, monkeypatch):
    tmp_path, runtime = env_roots
    wl_dir = tmp_path / "config" / "market" / "watchlists"
    wl_dir.mkdir(parents=True)
    (wl_dir / "default.yaml").write_text("id: default\nsymbols: []\n", encoding="utf-8")
    user_dir = runtime / "market" / "watchlists"
    user_dir.mkdir(parents=True)
    user_dir.joinpath("user.json").write_text(
        json.dumps({"symbols": ["002594.SZ"]}),
        encoding="utf-8",
    )
    monkeypatch.setattr("ck_market.watchlist._project_root", lambda: tmp_path)
    monkeypatch.setattr("ck_market.tracked._project_root", lambda: tmp_path)

    assert "002594.SZ" in resolve_tracked_symbols()


def test_resolve_tracked_rankings_capped_at_800(env_roots, monkeypatch):
    tmp_path, runtime = env_roots
    wl_dir = tmp_path / "config" / "market" / "watchlists"
    wl_dir.mkdir(parents=True)
    (wl_dir / "default.yaml").write_text("id: default\nsymbols: []\n", encoding="utf-8")
    rankings_dir = runtime / "scores" / "acct_a"
    rankings_dir.mkdir(parents=True)
    items = [{"rank": i, "symbol": f"{i:06d}.SH"} for i in range(900)]
    rankings_dir.joinpath("rankings.json").write_text(
        json.dumps({"items": items}),
        encoding="utf-8",
    )
    monkeypatch.setattr("ck_market.watchlist._project_root", lambda: tmp_path)
    monkeypatch.setattr("ck_market.tracked._project_root", lambda: tmp_path)

    syms = resolve_tracked_symbols()
    assert len(syms) == 800
    assert "000000.SH" in syms
    assert "000799.SH" in syms
    assert "000800.SH" not in syms


def test_resolve_tracked_includes_account_universe_from_rankings(env_roots, monkeypatch):
    tmp_path, runtime = env_roots
    wl_dir = tmp_path / "config" / "market" / "watchlists"
    wl_dir.mkdir(parents=True)
    (wl_dir / "default.yaml").write_text("id: default\nsymbols: []\n", encoding="utf-8")

    accounts_dir = tmp_path / "config" / "sim" / "accounts"
    accounts_dir.mkdir(parents=True)
    (accounts_dir / "trend_main.yaml").write_text(
        "account_id: trend_main\nuniverse:\n  mode: liquidity_top\n  top_n: 3\n",
        encoding="utf-8",
    )

    rankings_dir = runtime / "scores" / "trend_main"
    rankings_dir.mkdir(parents=True)
    rankings_dir.joinpath("rankings.json").write_text(
        json.dumps({
            "items": [
                {"rank": 1, "symbol": "600519.SH", "score": 95},
                {"rank": 2, "symbol": "000001.SZ", "score": 88},
                {"rank": 3, "symbol": "002594.SZ", "score": 82},
            ],
        }),
        encoding="utf-8",
    )

    monkeypatch.setattr("ck_market.watchlist._project_root", lambda: tmp_path)
    monkeypatch.setattr("ck_market.tracked._project_root", lambda: tmp_path)

    syms = resolve_tracked_symbols()
    assert "600519.SH" in syms
    assert "000001.SZ" in syms
    assert "002594.SZ" in syms


def test_merge_refresh_preserves_existing_quotes(env_roots, monkeypatch):
    _, runtime = env_roots
    quotes_file = runtime / "market" / "quotes.json"
    quotes_file.parent.mkdir(parents=True)
    quotes_file.write_text(
        json.dumps(
            {
                "updated_at": "2026-06-14T10:00:00Z",
                "quotes": {
                    "600519.SH": {"symbol": "600519.SH", "price": 100.0},
                    "000001.SZ": {"symbol": "000001.SZ", "price": 10.0},
                },
            }
        ),
        encoding="utf-8",
    )

    def fake_fetch(symbols):
        assert symbols == ["002594.SZ"]
        return {"002594.SZ": Quote(symbol="002594.SZ", price=200.0)}

    monkeypatch.setattr("ck_market.quotes.fetch_quotes", fake_fetch)

    path = merge_refresh_quotes(["002594.SZ"])
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["quotes"]["600519.SH"]["price"] == 100.0
    assert payload["quotes"]["000001.SZ"]["price"] == 10.0
    assert payload["quotes"]["002594.SZ"]["price"] == 200.0
    assert payload["symbol_count"] == 3

    versions = read_versions()
    assert "quotes" in versions
    assert versions["quotes"]["symbol_count"] == 3
