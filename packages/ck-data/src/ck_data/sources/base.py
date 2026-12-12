"""DataSource plugin contract (spec §16.6.1)."""
from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class DataSource(ABC):
    """Base class for ck-data source plugins."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Registry key for this source."""

    @property
    def supported_domains(self) -> list[str]:
        return ["daily"]

    @abstractmethod
    def fetch_daily(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
        fields: list[str] | None = None,
    ) -> pd.DataFrame:
        """Fetch daily OHLCV bars."""

    def fetch_minute(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
        freq: str = "60",
    ) -> pd.DataFrame:
        return pd.DataFrame()

    def fetch_fundamentals(
        self,
        symbols: list[str],
        date: str | None = None,
    ) -> pd.DataFrame:
        return pd.DataFrame()

    def fetch_universe(self) -> list[str]:
        return []

    def doctor(self) -> tuple[bool, str]:
        """Connectivity / credential check."""
        return True, "ok"

    def close(self) -> None:
        return None
