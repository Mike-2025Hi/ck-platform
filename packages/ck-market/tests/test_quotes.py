"""Quotes atomic write tests."""
import json

from ck_market.providers.tencent import Quote
from ck_market.quotes import write_quotes


def test_write_quotes_atomic(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path / "ssd"))
    quotes = {"600519.SH": Quote(symbol="600519.SH", price=100.0, bid1=99.9, ask1=100.1)}
    path = write_quotes(quotes)
    assert path.exists()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["quotes"]["600519.SH"]["price"] == 100.0
    assert not path.with_suffix(".json.tmp").exists()


def test_tencent_preserves_exchange_for_etf_and_overlapping_codes():
    from ck_market.providers.tencent import _parse_tencent_line

    for name in ("sh518880", "sh000001", "sz000001", "sz159915"):
        fields = [f'v_{name}="1', "sample", name[2:]] + ["1"] * 40
        q = _parse_tencent_line("~".join(fields))
        assert q.symbol == f"{name[2:]}.{name[:2].upper()}"
