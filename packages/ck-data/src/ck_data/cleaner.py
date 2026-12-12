"""Six-step warehouse cleaning pipeline.

Output columns include:
  _is_corrupt, _is_suspicious, _is_st, _clean_price,
  _limit_status, _quality_score
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from ck_data.calendar import get_board

DEFAULT_EXCLUDE_PATTERNS: set[str] = set()


class DataCleaner:
    def __init__(self, exclude: set | None = None):
        self.exclude = exclude or DEFAULT_EXCLUDE_PATTERNS
        self.alerts: list[dict] = []

    def _add_alert(self, symbol: str, level: str, message: str) -> None:
        self.alerts.append({
            "symbol": symbol,
            "level": level,
            "message": message,
        })

    def process(self, df: pd.DataFrame) -> pd.DataFrame:
        """Run the full cleaning pipeline on raw daily bars."""
        df = df.copy()
        df["date"] = pd.to_datetime(df["date"])
        df.sort_values(["symbol", "date"], inplace=True)
        df.reset_index(drop=True, inplace=True)

        df["_is_corrupt"] = False
        df["_is_suspicious"] = False
        df["_is_st"] = False
        df["_clean_price"] = df["close"].astype(float)
        df["_limit_status"] = "normal"
        df["_quality_score"] = 100.0

        df = self._step1_adjust(df)
        df = self._derive_market_cap(df)
        df = self._step_mark_st(df)
        df = self._step2_suspension(df)
        df = self._step25_limit(df)
        df = self._step3_outliers(df)
        df = self._step35_consecutive(df)
        df = self._step36_liquidity(df)
        df = self._step4_quality_score(df)

        return df

    def _step1_adjust(self, df: pd.DataFrame) -> pd.DataFrame:
        if "adj_factor" not in df.columns:
            return df

        adj = pd.to_numeric(df["adj_factor"], errors="coerce").fillna(1.0)
        adj = adj.where(adj > 0, 1.0)
        df["adj_factor"] = adj
        for col in ["open", "high", "low", "close"]:
            df[col] = df[col].astype(float) * adj

        df["_clean_price"] = df["close"]
        return df

    def _derive_market_cap(self, df: pd.DataFrame) -> pd.DataFrame:
        if "market_cap" in df.columns and df["market_cap"].notna().any():
            return df
        if not {"turnover", "volume", "close"}.issubset(df.columns):
            return df
        to = pd.to_numeric(df["turnover"], errors="coerce")
        vol = pd.to_numeric(df["volume"], errors="coerce")
        close = pd.to_numeric(df["close"], errors="coerce")
        valid = to > 0
        df.loc[valid, "market_cap"] = close[valid] * vol[valid] * 100 / to[valid]
        return df

    def _step_mark_st(self, df: pd.DataFrame) -> pd.DataFrame:
        """Mark ST/*ST rows for limit rules and universe exclusion."""
        if "is_st" in df.columns:
            df["_is_st"] = df["is_st"].fillna(False).astype(bool)

        if "name" in df.columns:
            names = df["name"].astype(str)
            st_mask = names.str.contains(r"\*?ST", regex=True, na=False)
            df.loc[st_mask, "_is_st"] = True

        return df

    def _limit_pct_for_row(self, code: str, is_st: bool) -> float:
        try:
            _, limit_normal, limit_st, _ = get_board(code)
        except (ValueError, KeyError):
            limit_normal, limit_st = 0.10, 0.05
        return limit_st if is_st else limit_normal

    def _step2_suspension(self, df: pd.DataFrame) -> pd.DataFrame:
        if "trade_status" not in df.columns:
            return df

        for sym in df["symbol"].unique():
            idx = df["symbol"] == sym
            grp = df.loc[idx]

            suspended = grp["trade_status"].astype(str) == "0"
            sym_index = grp.index
            df.loc[sym_index[suspended], "_limit_status"] = "suspended"

            for col in ["open", "high", "low", "close", "volume", "amount"]:
                series = grp[col].astype(float).copy()
                series[suspended.values] = np.nan
                filled = series.ffill(limit=5)
                still_nan = filled.isna() & ~suspended.values
                df.loc[sym_index[still_nan], "_is_corrupt"] = True
                df.loc[sym_index, col] = filled.fillna(series).values

            sus_days = int(suspended.sum())
            if sus_days > 10:
                self._add_alert(sym, "warning", f"连续停牌 {sus_days} 天")

        df["_clean_price"] = df["close"]
        return df

    def _step25_limit(self, df: pd.DataFrame) -> pd.DataFrame:
        for sym in df["symbol"].unique():
            idx = df["symbol"] == sym
            grp = df.loc[idx].copy()
            code = sym.split(".")[0]
            limit_pcts = grp["_is_st"].map(
                lambda is_st: self._limit_pct_for_row(code, bool(is_st))
            )

            prev_close = grp["close"].shift(1)
            pct_chg = grp["close"] / prev_close - 1

            limit_up_mask = (
                (pct_chg >= limit_pcts - 0.005)
                & (grp["_limit_status"] != "suspended")
                & ~grp["_is_corrupt"]
            )
            df.loc[grp.index[limit_up_mask], "_limit_status"] = "limit_up"

            limit_down_mask = (
                (pct_chg <= -limit_pcts + 0.005)
                & (grp["_limit_status"] != "suspended")
                & ~grp["_is_corrupt"]
            )
            df.loc[grp.index[limit_down_mask], "_limit_status"] = "limit_down"

            yizi = (
                (grp["open"] == grp["close"])
                & (grp["close"] == grp["high"])
                & (grp["high"] == grp["low"])
                & (grp["volume"] > 0)
                & ~grp["_is_corrupt"]
            )
            df.loc[grp.index[yizi & limit_up_mask], "_limit_status"] = "limit_up"
            df.loc[grp.index[yizi & limit_down_mask], "_limit_status"] = "limit_down"

        return df

    def _step3_outliers(self, df: pd.DataFrame) -> pd.DataFrame:
        for col in ["open", "high", "low", "close"]:
            nan_ohlc = df[col].isna() & (df["_limit_status"] != "suspended")
            df.loc[nan_ohlc, "_is_corrupt"] = True

        bad_ohlc = (
            (df["high"] < df["low"])
            | (df["high"] < df["open"])
            | (df["high"] < df["close"])
            | (df["low"] > df["open"])
            | (df["low"] > df["close"])
        )
        df.loc[bad_ohlc, "_is_corrupt"] = True

        for col in ["open", "high", "low", "close"]:
            zero = df[col] <= 0
            df.loc[zero, "_is_corrupt"] = True

        vol_zero = (df["volume"] <= 0) & (df["_limit_status"] != "suspended")
        df.loc[vol_zero, "_is_corrupt"] = True

        for sym in df["symbol"].unique():
            idx = df["symbol"] == sym
            grp = df.loc[idx]
            code = sym.split(".")[0]

            prev_close = grp["close"].shift(1)
            pct_chg = (grp["close"] / prev_close - 1).abs()
            limit_pcts = grp["_is_st"].map(
                lambda is_st: self._limit_pct_for_row(code, bool(is_st))
            )

            extreme = (pct_chg > (limit_pcts + 0.02)) & ~grp["_is_corrupt"]
            df.loc[grp.index[extreme], "_is_suspicious"] = True

            triple = (pct_chg > 2.0) & ~grp["_is_corrupt"]
            df.loc[grp.index[triple], "_is_corrupt"] = True
            if triple.any():
                self._add_alert(sym, "critical", f"3倍以上跳变 ({triple.sum()} 天)")

        df["_clean_price"] = df["close"].astype(float)
        for sym in df["symbol"].unique():
            idx = df["symbol"] == sym
            corrupt_rows = df.loc[idx, "_is_corrupt"]
            if corrupt_rows.any():
                prev = df.loc[idx, "close"].shift(1)
                corrupt_idx = corrupt_rows[corrupt_rows].index
                df.loc[corrupt_idx, "_clean_price"] = prev.loc[corrupt_idx].values
                for col in ["open", "high", "low", "close"]:
                    df.loc[corrupt_idx, col] = prev.loc[corrupt_idx].values

        return df

    def _step35_consecutive(self, df: pd.DataFrame) -> pd.DataFrame:
        for sym in df["symbol"].unique():
            idx = df["symbol"] == sym
            grp = df.loc[idx]
            limit_up = grp["_limit_status"] == "limit_up"
            limit_down = grp["_limit_status"] == "limit_down"

            up_cum = limit_up.groupby((limit_up != limit_up.shift()).cumsum()).cumsum()
            down_cum = limit_down.groupby((limit_down != limit_down.shift()).cumsum()).cumsum()

            cons_up = up_cum[up_cum >= 2].index
            cons_down = down_cum[down_cum >= 2].index
            df.loc[cons_up, "_is_suspicious"] = True
            df.loc[cons_down, "_is_suspicious"] = True

            max_up = int(up_cum.max())
            max_down = int(down_cum.max())
            if max_up >= 5:
                self._add_alert(sym, "warning", f"{max_up}连板 (涨停)")
            if max_down >= 5:
                self._add_alert(sym, "warning", f"{max_down}连板 (跌停)")

        return df

    def _step36_liquidity(self, df: pd.DataFrame) -> pd.DataFrame:
        if "amount" not in df.columns:
            return df
        low_liq = (df["amount"].astype(float) < 5_000_000) & (df["_limit_status"] == "normal")
        df.loc[low_liq, "_limit_status"] = "low_liquidity"
        return df

    def _step4_quality_score(self, df: pd.DataFrame) -> pd.DataFrame:
        for sym in df["symbol"].unique():
            idx = df["symbol"] == sym
            grp = df.loc[idx]
            total = len(grp)

            if total == 0:
                continue

            corrupt_rate = grp["_is_corrupt"].sum() / total
            suspicious_rate = grp["_is_suspicious"].sum() / total
            suspended_rate = (grp["_limit_status"] == "suspended").sum() / total

            score = 100.0
            score -= corrupt_rate * 100 * 0.5
            score -= suspicious_rate * 100 * 0.3
            score -= suspended_rate * 100 * 0.1
            score = max(0, min(100, score))

            df.loc[idx.index, "_quality_score"] = score

            if score < 60:
                self._add_alert(
                    sym,
                    "warning",
                    f"数据质量低 (score={score:.0f}, corrupt={corrupt_rate:.1%})",
                )
            elif score < 30:
                self._add_alert(
                    sym,
                    "critical",
                    f"数据质量极低 (score={score:.0f}, corrupt={corrupt_rate:.1%})",
                )

        return df

    def build_alerts(self, date: str | None = None) -> dict:
        date = date or dt.datetime.now().strftime("%Y-%m-%d")
        critical = sum(1 for a in self.alerts if a["level"] == "critical")
        warning = sum(1 for a in self.alerts if a["level"] == "warning")
        info = sum(1 for a in self.alerts if a["level"] == "info")
        return {
            "date": date,
            "total": len(self.alerts),
            "critical": critical,
            "warning": warning,
            "info": info,
            "items": self.alerts,
        }

    def build_quality_snapshot(self, df: pd.DataFrame) -> pd.DataFrame:
        snapshots = []
        for sym in df["symbol"].unique():
            grp = df[df["symbol"] == sym]
            snapshots.append({
                "symbol": sym,
                "total_days": len(grp),
                "missing_days": 0,
                "corrupt_rows": int(grp["_is_corrupt"].sum()),
                "jump_events": 0,
                "suspension_days": int((grp["_limit_status"] == "suspended").sum()),
                "limit_up_days": int((grp["_limit_status"] == "limit_up").sum()),
                "limit_down_days": int((grp["_limit_status"] == "limit_down").sum()),
                "low_liquidity_days": int((grp["_limit_status"] == "low_liquidity").sum()),
                "quality_score": round(float(grp["_quality_score"].iloc[-1]), 2),
                "last_report_date": "",
            })
        return pd.DataFrame(snapshots)
