"""BaoStock source plugin — in-process resumable daily fetch."""
from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pandas as pd
from loguru import logger

from ck_data.sources.base import DataSource
from ck_data.sources.baostock_daily import BATCH_SIZE, run_daily_fetch
from ck_data.sources.registry import register
from ck_data.trading_calendar import last_closed_trading_day

if TYPE_CHECKING:
    from ck_data.warehouse import Warehouse


@register("baostock")
class BaoStockSource(DataSource):
    """Free A-share daily data via Baostock."""

    def __init__(self) -> None:
        import baostock as bs

        self._bs = bs
        lg = bs.login()
        if lg.error_code == "0":
            logger.info(f"BaoStock login ok: {lg.error_msg}")
        else:
            logger.warning(f"BaoStock login: {lg.error_msg}")

    @property
    def name(self) -> str:
        return "baostock"

    @property
    def supported_domains(self) -> list[str]:
        return ["daily", "minute"]

    def doctor(self) -> tuple[bool, str]:
        lg = self._bs.login()
        if lg.error_code != "0":
            return False, f"login failed: {lg.error_msg}"
        self._bs.logout()
        return True, "login ok"

    def fetch_daily(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
        fields: list[str] | None = None,
    ) -> pd.DataFrame:
        result = self.fetch_daily_resumable(
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            warehouse=None,
            fields=fields,
        )
        return result

    def fetch_daily_resumable(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
        *,
        warehouse: Warehouse | None = None,
        fields: list[str] | None = None,
        max_retries: int = 3,
        batch_size: int = BATCH_SIZE,
    ) -> pd.DataFrame:
        result = run_daily_fetch(
            symbols,
            start_date,
            end_date,
            warehouse=warehouse,
            batch_size=batch_size,
            max_retries=max_retries,
        )
        if fields and not result.empty:
            cols = [c for c in fields if c in result.columns]
            if cols:
                return result[cols]
        return result

    def fetch_universe(self) -> list[str]:
        day = last_closed_trading_day()
        for _ in range(5):
            rs = self._bs.query_all_stock(day=day.isoformat())
            if rs.error_code != "0":
                logger.warning(f"query_all_stock failed for {day}: {rs.error_msg}")
            else:
                symbols: list[str] = []
                while rs.next():
                    row = rs.get_row_data()
                    code = row[0]
                    if code.startswith("sh."):
                        symbols.append(f"{code[3:]}.SH")
                    elif code.startswith("sz."):
                        symbols.append(f"{code[3:]}.SZ")
                if symbols:
                    logger.info(f"Baostock universe: {len(symbols)} symbols on {day}")
                    return symbols
            day -= timedelta(days=1)
            while day.weekday() >= 5:
                day -= timedelta(days=1)
        return []

    def close(self) -> None:
        self._bs.logout()


_baostock_source: BaoStockSource | None = None


def get_baostock_source() -> BaoStockSource:
    global _baostock_source
    if _baostock_source is None:
        _baostock_source = BaoStockSource()
    return _baostock_source
