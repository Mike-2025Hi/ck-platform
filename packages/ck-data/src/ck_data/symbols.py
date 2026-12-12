"""Symbol classification helpers."""
from __future__ import annotations


def is_index_symbol(symbol: str) -> bool:
    """Return True for market indices (not tradable A-share stocks)."""
    sym = (symbol or "").strip().upper()
    if "." not in sym:
        return False
    code, market = sym.split(".", 1)
    if market == "SH" and code.startswith("000"):
        try:
            return int(code) < 1000
        except ValueError:
            return False
    if market == "SZ" and code.startswith("399"):
        return True
    return False
