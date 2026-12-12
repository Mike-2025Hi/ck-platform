"""A-share board rules for limit-up/down detection."""

from __future__ import annotations

# (board_name, limit_normal, limit_st, lot_size)
BOARD_RULES: dict[str, tuple[str, float, float, int]] = {
    "600": ("主板", 0.10, 0.05, 100),
    "601": ("主板", 0.10, 0.05, 100),
    "603": ("主板", 0.10, 0.05, 100),
    "000": ("主板", 0.10, 0.05, 100),
    "001": ("主板", 0.10, 0.05, 100),
    "002": ("主板", 0.10, 0.05, 100),
    "688": ("科创板", 0.20, 0.20, 200),
    "300": ("创业板", 0.20, 0.20, 100),
    "301": ("创业板", 0.20, 0.20, 100),
    "80": ("北交所", 0.30, 0.05, 100),
    "81": ("北交所", 0.30, 0.05, 100),
    "82": ("北交所", 0.30, 0.05, 100),
    "83": ("北交所", 0.30, 0.05, 100),
    "84": ("北交所", 0.30, 0.05, 100),
    "85": ("北交所", 0.30, 0.05, 100),
    "86": ("北交所", 0.30, 0.05, 100),
    "87": ("北交所", 0.30, 0.05, 100),
    "88": ("北交所", 0.30, 0.05, 100),
    "89": ("北交所", 0.30, 0.05, 100),
}


def get_board(code: str) -> tuple[str, float, float, int]:
    """Return board rules for a bare numeric code (e.g. ``600519``)."""
    if len(code) >= 3:
        prefix3 = code[:3]
        if prefix3 in BOARD_RULES:
            return BOARD_RULES[prefix3]

    if len(code) >= 2:
        prefix2 = code[:2]
        if prefix2 in BOARD_RULES:
            return BOARD_RULES[prefix2]

    return ("未知", 0.10, 0.05, 100)
