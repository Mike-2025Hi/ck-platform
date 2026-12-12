"""Source plugin registry."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ck_data.sources.base import DataSource

REGISTRY: dict[str, type[DataSource]] = {}
_LOADED = False


def register(name: str):
    def deco(cls: type[DataSource]) -> type[DataSource]:
        REGISTRY[name] = cls
        return cls

    return deco


def get_source(name: str) -> DataSource:
    _ensure_loaded()
    if name not in REGISTRY:
        known = ", ".join(sorted(REGISTRY)) or "(empty)"
        raise KeyError(f"Unknown data source {name!r}; known: {known}")
    return REGISTRY[name]()


def list_sources() -> list[dict[str, object]]:
    _ensure_loaded()
    rows: list[dict[str, object]] = []
    for key in sorted(REGISTRY):
        src = REGISTRY[key]()
        try:
            rows.append({
                "name": key,
                "class": REGISTRY[key].__name__,
                "domains": list(src.supported_domains),
            })
        finally:
            src.close()
    return rows


def _ensure_loaded() -> None:
    global _LOADED
    if _LOADED:
        return
    from ck_data.sources import baostock as _baostock  # noqa: F401
    from ck_data.sources import tushare_pro as _tushare_pro  # noqa: F401
    _LOADED = True
