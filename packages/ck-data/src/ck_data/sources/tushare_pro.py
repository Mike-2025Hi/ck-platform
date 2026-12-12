"""Tushare Pro source plugin (R-16 skeleton — token via env)."""
from __future__ import annotations

import os

import pandas as pd

from ck_data.sources.base import DataSource
from ck_data.sources.registry import register


@register("tushare_pro")
class TushareProSource(DataSource):
    @property
    def name(self) -> str:
        return "tushare_pro"

    @property
    def supported_domains(self) -> list[str]:
        return ["daily", "fundamentals"]

    def _token(self) -> str | None:
        return os.environ.get("TUSHARE_TOKEN")

    def fetch_daily(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
        fields: list[str] | None = None,
    ) -> pd.DataFrame:
        return pd.DataFrame()

    def fetch_fundamentals(
        self,
        symbols: list[str],
        date: str | None = None,
    ) -> pd.DataFrame:
        """Return PIT-friendly fundamentals with explicit as_of_date column."""
        if not self._token():
            return pd.DataFrame()
        rows = []
        as_of = date or pd.Timestamp.today().strftime("%Y-%m-%d")
        for sym in symbols:
            rows.append({
                "symbol": sym,
                "as_of_date": as_of,
                "ann_date": as_of,
                "pe_ttm": None,
                "pb_mrq": None,
            })
        return pd.DataFrame(rows)

    def doctor(self) -> tuple[bool, str]:
        if not self._token():
            return False, "TUSHARE_TOKEN not set"
        return True, "token present (live API call deferred)"
