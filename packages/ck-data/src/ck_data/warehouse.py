"""Parquet warehouse — daily bars partitioned by year/month."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from ck_contracts.paths import StoragePaths
from loguru import logger


class Warehouse:
    ARCHIVE_CUTOFF = "2020-01-01"

    def __init__(
        self,
        root_dir: str | Path | None = None,
        *,
        paths: StoragePaths | None = None,
    ):
        self._paths = paths or StoragePaths.from_env()
        self.root = Path(root_dir) if root_dir is not None else self._paths.warehouse_root
        self.root.mkdir(parents=True, exist_ok=True)

    @property
    def archive_daily_root(self) -> Path:
        return self._paths.warehouse_root / "archive" / "daily_pre2020"

    def save_daily(self, df: pd.DataFrame) -> None:
        """Persist daily bars under ``warehouse/daily/{year}/{month:02d}.parquet``."""
        df = df.copy()
        df["date"] = pd.to_datetime(df["date"])
        for (year, month), grp in df.groupby([df["date"].dt.year, df["date"].dt.month]):
            dir_path = self.root / "daily" / str(year)
            dir_path.mkdir(parents=True, exist_ok=True)
            file_path = dir_path / f"{month:02d}.parquet"
            if file_path.exists():
                existing = pd.read_parquet(file_path)
                combined = pd.concat([existing, grp]).drop_duplicates(
                    subset=["date", "symbol"],
                    keep="last",
                )
                combined.to_parquet(file_path, index=False)
            else:
                grp.to_parquet(file_path, index=False)

    def load_daily(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
        *,
        parallel: bool = True,
        max_workers: int = 8,
    ) -> pd.DataFrame:
        """Load daily bars for symbols within a date range."""
        start = pd.Timestamp(start_date)
        end = pd.Timestamp(end_date)
        daily_dir = self.root / "daily"
        if not daily_dir.exists():
            return pd.DataFrame()

        symbol_set = set(symbols)
        parq_files: list[Path] = []
        for year_dir in sorted(daily_dir.iterdir()):
            if not year_dir.is_dir():
                continue
            year = int(year_dir.name)
            if year < start.year or year > end.year:
                continue
            for parq in sorted(year_dir.glob("*.parquet")):
                month = int(parq.stem)
                if year == start.year and month < start.month:
                    continue
                if year == end.year and month > end.month:
                    continue
                parq_files.append(parq)

        def _read_one(parq: Path) -> pd.DataFrame:
            try:
                part = pd.read_parquet(parq)
            except Exception as exc:
                logger.warning(f"跳过损坏文件 {parq}: {exc}")
                return pd.DataFrame()
            part["date"] = pd.to_datetime(part["date"])
            mask = (
                (part["date"] >= start)
                & (part["date"] <= end)
                & (part["symbol"].isin(symbol_set))
            )
            return part[mask]

        frames: list[pd.DataFrame] = []
        if parallel and len(parq_files) > 2:
            workers = min(max_workers, len(parq_files))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {pool.submit(_read_one, p): p for p in parq_files}
                for fut in as_completed(futs):
                    part = fut.result()
                    if not part.empty:
                        frames.append(part)
        else:
            for parq in parq_files:
                part = _read_one(parq)
                if not part.empty:
                    frames.append(part)

        if not frames:
            return pd.DataFrame()
        result = pd.concat(frames, ignore_index=True)
        result.sort_values(["symbol", "date"], inplace=True)
        return result

    def load_daily_extended(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        """Merge pre-2020 archive parquet with warehouse daily bars."""
        start = pd.Timestamp(start_date)
        local_df = self.load_daily(symbols, start_date, end_date)
        if start >= pd.Timestamp(self.ARCHIVE_CUTOFF):
            return local_df

        archive_dir = self.archive_daily_root
        if not archive_dir.exists():
            return local_df

        frames = [local_df] if not local_df.empty else []
        end_archive = min(
            pd.Timestamp(end_date),
            pd.Timestamp(self.ARCHIVE_CUTOFF) - pd.Timedelta(days=1),
        )

        for year_dir in sorted(archive_dir.iterdir()):
            if not year_dir.is_dir():
                continue
            year = int(year_dir.name)
            if year < start.year or year > end_archive.year:
                continue
            for parq in sorted(year_dir.glob("*.parquet")):
                month = int(parq.stem)
                if year == start.year and month < start.month:
                    continue
                if year == end_archive.year and month > end_archive.month:
                    continue
                df = pd.read_parquet(parq)
                df["date"] = pd.to_datetime(df["date"])
                mask = (
                    (df["date"] >= start)
                    & (df["date"] <= end_archive)
                    & (df["symbol"].isin(symbols))
                )
                sub = df[mask]
                if not sub.empty:
                    frames.append(sub)

        if not frames:
            return pd.DataFrame()
        result = pd.concat(frames, ignore_index=True)
        result = result.drop_duplicates(subset=["date", "symbol"], keep="last")
        result.sort_values(["symbol", "date"], inplace=True)
        return result

    def get_present_symbols(self, min_date: str | None = None) -> set[str]:
        """Return symbols with daily data in the warehouse."""
        daily_dir = self.root / "daily"
        if not daily_dir.exists():
            return set()
        symbols: set[str] = set()
        cutoff = pd.Timestamp(min_date) if min_date else None
        for year_dir in daily_dir.iterdir():
            if not year_dir.is_dir():
                continue
            try:
                year = int(year_dir.name)
            except ValueError:
                continue
            for parq in year_dir.glob("*.parquet"):
                if cutoff is not None:
                    try:
                        month = int(parq.stem)
                    except ValueError:
                        continue
                    if year > cutoff.year:
                        continue
                    if year == cutoff.year and month > cutoff.month:
                        continue
                try:
                    df = pd.read_parquet(parq, columns=["symbol"])
                except Exception:
                    continue
                symbols.update(df["symbol"].unique())
        return symbols

    def get_symbols_complete_for_range(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
    ) -> set[str]:
        """Symbols with at least one row on every trading day in [start, end]."""
        from ck_data.trading_calendar import trading_day_range

        expected_days = len(trading_day_range(start_date, end_date))
        if expected_days == 0 or not symbols:
            return set()

        start = pd.Timestamp(start_date)
        end = pd.Timestamp(end_date)
        symbol_set = set(symbols)
        daily_dir = self.root / "daily"
        if not daily_dir.exists():
            return set()
        frames: list[pd.DataFrame] = []
        for year_dir in sorted(daily_dir.iterdir()):
            if not year_dir.is_dir():
                continue
            year = int(year_dir.name)
            if year < start.year or year > end.year:
                continue
            for parq in sorted(year_dir.glob("*.parquet")):
                month = int(parq.stem)
                if year == start.year and month < start.month:
                    continue
                if year == end.year and month > end.month:
                    continue
                try:
                    part = pd.read_parquet(parq, columns=["symbol", "date"])
                except Exception:
                    continue
                part["date"] = pd.to_datetime(part["date"])
                sub = part[
                    (part["date"] >= start)
                    & (part["date"] <= end)
                    & (part["symbol"].isin(symbol_set))
                ]
                if not sub.empty:
                    frames.append(sub)

        if not frames:
            return set()
        df = pd.concat(frames, ignore_index=True)
        counts = df.groupby("symbol")["date"].nunique()
        return set(counts[counts >= expected_days].index.astype(str))

    def last_available_date(self) -> str | None:
        """Return the latest trading date present in daily partitions."""
        daily_dir = self.root / "daily"
        if not daily_dir.exists():
            return None
        latest_date = None
        for year_dir in daily_dir.iterdir():
            if not year_dir.is_dir():
                continue
            for parq in year_dir.glob("*.parquet"):
                try:
                    df = pd.read_parquet(parq, columns=["date"])
                except Exception as exc:
                    logger.warning(f"跳过损坏文件 {parq}: {exc}")
                    continue
                if df.empty:
                    continue
                max_d = pd.to_datetime(df["date"]).max()
                if latest_date is None or max_d > latest_date:
                    latest_date = max_d
        return latest_date.strftime("%Y-%m-%d") if latest_date is not None else None

    def save_valuation(self, df: pd.DataFrame) -> None:
        """Persist valuation bars under ``warehouse/valuation/{year}/{month:02d}.parquet``."""
        df = df.copy()
        df["date"] = pd.to_datetime(df["date"])
        for (year, month), grp in df.groupby([df["date"].dt.year, df["date"].dt.month]):
            dir_path = self.root / "valuation" / str(year)
            dir_path.mkdir(parents=True, exist_ok=True)
            file_path = dir_path / f"{month:02d}.parquet"
            if file_path.exists():
                existing = pd.read_parquet(file_path)
                combined = pd.concat([existing, grp]).drop_duplicates(
                    subset=["date", "symbol"],
                    keep="last",
                )
                combined.to_parquet(file_path, index=False)
            else:
                grp.to_parquet(file_path, index=False)

    def load_valuation(self, symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
        start = pd.Timestamp(start_date)
        end = pd.Timestamp(end_date)
        base = self.root / "valuation"
        if not base.exists():
            return pd.DataFrame()
        symbol_set = set(symbols)
        frames: list[pd.DataFrame] = []
        for year_dir in sorted(base.iterdir()):
            if not year_dir.is_dir():
                continue
            year = int(year_dir.name)
            if year < start.year or year > end.year:
                continue
            for parq in sorted(year_dir.glob("*.parquet")):
                month = int(parq.stem)
                if year == start.year and month < start.month:
                    continue
                if year == end.year and month > end.month:
                    continue
                part = pd.read_parquet(parq)
                part["date"] = pd.to_datetime(part["date"])
                mask = (
                    (part["date"] >= start)
                    & (part["date"] <= end)
                    & (part["symbol"].isin(symbol_set))
                )
                sub = part[mask]
                if not sub.empty:
                    frames.append(sub)
        if not frames:
            return pd.DataFrame()
        result = pd.concat(frames, ignore_index=True)
        result.sort_values(["symbol", "date"], inplace=True)
        return result

    def scan_valuation_coverage(
        self,
        since: str = "2020-01-01",
        *,
        min_rows: int = 200,
    ) -> pd.DataFrame:
        since_ts = pd.Timestamp(since)
        base = self.root / "valuation"
        if not base.exists():
            return pd.DataFrame(columns=["symbol", "n_rows", "n_val_ok"])

        counts: dict[str, list[int | pd.Timestamp]] = {}
        for year_dir in sorted(base.iterdir()):
            if not year_dir.is_dir():
                continue
            try:
                year = int(year_dir.name)
            except ValueError:
                continue
            if year < since_ts.year:
                continue
            for parq in sorted(year_dir.glob("*.parquet")):
                try:
                    month = int(parq.stem)
                except ValueError:
                    continue
                if year == since_ts.year and month < since_ts.month:
                    continue
                try:
                    df = pd.read_parquet(
                        parq,
                        columns=["symbol", "date", "pe_ttm", "pb_mrq", "ps_ttm"],
                    )
                except Exception:
                    continue
                df["date"] = pd.to_datetime(df["date"])
                df = df[df["date"] >= since_ts]
                if df.empty:
                    continue
                ok = (
                    df["pe_ttm"].notna() & (df["pe_ttm"] != 0)
                    | df["pb_mrq"].notna() & (df["pb_mrq"] != 0)
                    | df["ps_ttm"].notna() & (df["ps_ttm"] != 0)
                )
                for sym, grp in df.groupby("symbol"):
                    if sym not in counts:
                        counts[sym] = [0, 0, pd.Timestamp.min]
                    counts[sym][0] += len(grp)
                    counts[sym][1] += int(ok.loc[grp.index].sum())
                    max_d = grp["date"].max()
                    if max_d > counts[sym][2]:
                        counts[sym][2] = max_d

        if not counts:
            return pd.DataFrame(columns=["symbol", "n_rows", "n_val_ok", "max_date"])
        return pd.DataFrame(
            [
                {"symbol": s, "n_rows": n, "n_val_ok": ok, "max_date": max_d}
                for s, (n, ok, max_d) in counts.items()
            ]
        )

    def get_symbols_missing_valuation(
        self,
        since: str = "2020-01-01",
        *,
        end: str | None = None,
        min_rows: int = 200,
        min_valid_ratio: float = 0.5,
    ) -> list[str]:
        cov = self.scan_valuation_coverage(since)
        present = set(self.get_present_symbols(min_date=since))
        end_ts = pd.Timestamp(end) if end else None
        if cov.empty:
            return sorted(present)
        cov = cov.set_index("symbol")
        missing: list[str] = []
        for sym in sorted(present):
            if sym not in cov.index:
                missing.append(sym)
                continue
            row = cov.loc[sym]
            n, ok = int(row["n_rows"]), int(row["n_val_ok"])
            if n < min_rows or (ok / max(n, 1)) < min_valid_ratio:
                missing.append(sym)
                continue
            if end_ts is not None and pd.Timestamp(row["max_date"]) < end_ts:
                missing.append(sym)
        return missing


class WarehouseReader:
    """Read-only facade for research and validate."""

    def __init__(self, paths: StoragePaths | None = None):
        self._warehouse = Warehouse(paths=paths)

    def load_daily(self, symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
        return self._warehouse.load_daily(symbols, start_date, end_date)

    def load_daily_extended(
        self,
        symbols: list[str],
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        return self._warehouse.load_daily_extended(symbols, start_date, end_date)

    def get_present_symbols(self, min_date: str | None = None) -> set[str]:
        return self._warehouse.get_present_symbols(min_date=min_date)


class WarehouseWriter:
    """Write facade for ingest and backfill."""

    def __init__(self, paths: StoragePaths | None = None):
        self._warehouse = Warehouse(paths=paths)

    def save_daily(self, df: pd.DataFrame) -> None:
        self._warehouse.save_daily(df)
