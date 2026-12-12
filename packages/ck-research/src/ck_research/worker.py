"""Backtest worker — factor compute + L2 execution guards."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.execution import (
    execute_trade,
    is_signal_valid,
    is_tradable,
    round_lot_shares,
)
from loguru import logger

from ck_research.factor_cache import read_factor_matrix, read_manifest
from ck_research.factors.base import get_factor, load_lane_factors
from ck_research.lane import project_root
from ck_research.metrics import equity_curve_from_trades, summarize_metrics
from ck_research.rebalance import (
    ExecutionConfig,
    get_rebalance_dates,
    merge_execution_for_combo,
    resolve_execution_config,
    signal_at,
)
from ck_research.rolling_universe import lookup_universe_at
from ck_research.run_meta import warehouse_snapshot_id
from ck_research.regime import compute_ma20_breadth_series, regime_allows_buys
from ck_research.scoring import composite_signal


@dataclass
class EvalResult:
    combo_id: str
    strategy_id: str
    factors: list[str]
    window_start: str
    window_end: str
    metrics: dict = field(default_factory=dict)
    trades: list[dict] = field(default_factory=list)


def rank_signals(
    signal_row: pd.Series,
    *,
    top_k: int,
    exclude_st: bool = True,
    meta_row: pd.DataFrame | None = None,
) -> list[str]:
    """Cross-section rank excluding NaN/invalid signals (L2)."""
    valid = signal_row[signal_row.map(is_signal_valid)]
    if valid.empty:
        return []

    if meta_row is not None and not meta_row.empty:
        keep: list[str] = []
        for sym, score in valid.sort_values(ascending=False).items():
            if sym not in meta_row.index:
                continue
            bar = meta_row.loc[sym]
            ok, _ = is_tradable(
                "buy",
                limit_status=str(bar.get("_limit_status", "normal")),
                is_st=bool(bar.get("_is_st", False)),
                is_corrupt=bool(bar.get("_is_corrupt", False)),
                exclude_st=exclude_st,
            )
            if ok:
                keep.append(sym)
            if len(keep) >= top_k:
                break
        return keep

    return valid.nlargest(top_k).index.tolist()


class BacktestWorker:
    def __init__(
        self,
        *,
        initial_capital: float = 1_000_000,
        commission_rate: float = 0.0003,
        slippage_rate: float = 0.001,
        top_k: int = 10,
        workers: int = 1,
        execution: ExecutionConfig | None = None,
        lane_config: dict | None = None,
        grid_config: dict | None = None,
    ):
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        self.slippage_rate = slippage_rate
        self.top_k = top_k
        self.workers = max(1, workers)
        self.lane_config = lane_config or {}
        self.grid_config = grid_config or {}
        defaults = load_yaml(project_root() / "config" / "research" / "defaults.yaml")
        self.execution = execution or resolve_execution_config(
            {},
            grid_cfg=self.grid_config,
            lane_cfg=self.lane_config,
            defaults=defaults.get("execution", {}),
        )

    @classmethod
    def from_defaults(cls, config_root: Path | None = None) -> BacktestWorker:
        root = config_root or project_root()
        cfg = load_yaml(root / "config" / "research" / "defaults.yaml")
        return cls(
            workers=int(cfg.get("workers", 1)),
            execution=resolve_execution_config({}, defaults=cfg.get("execution", {})),
        )

    def compute_factors(
        self,
        factor_names: list[str],
        price_data: pd.DataFrame,
        *,
        lane_id: str | None = None,
        use_cache: bool = True,
    ) -> pd.DataFrame:
        if lane_id:
            load_lane_factors(lane_id)
        missing = [name for name in factor_names if get_factor(name) is None]
        if missing:
            raise ValueError(f"unknown factor(s): {', '.join(sorted(missing))}")

        cached: pd.DataFrame | None = None
        to_compute = list(factor_names)
        if use_cache and lane_id:
            snap = warehouse_snapshot_id()
            manifest = read_manifest(lane_id)
            if snap and manifest and manifest.get("warehouse_snapshot_id") == snap:
                cached = read_factor_matrix(lane_id, factor_names, price_data)
                if cached is not None and not cached.empty:
                    cached_cols = set(cached.columns)
                    to_compute = [name for name in factor_names if name not in cached_cols]
                    if to_compute:
                        logger.info(
                            f"factor cache partial miss lane={lane_id}: "
                            f"computing {', '.join(to_compute)}"
                        )
                    if not to_compute:
                        return cached[[c for c in factor_names if c in cached.columns]]

        computed = self._compute_factors_live(to_compute, price_data) if to_compute else pd.DataFrame()
        if cached is not None and not cached.empty:
            if computed.empty:
                return cached[[c for c in factor_names if c in cached.columns]]
            merged = cached.join(computed, how="outer")
            return merged[[c for c in factor_names if c in merged.columns]]

        if not computed.empty:
            return computed
        if cached is not None and not cached.empty:
            return cached[[c for c in factor_names if c in cached.columns]]
        return pd.DataFrame()

    def _compute_factors_live(
        self,
        factor_names: list[str],
        price_data: pd.DataFrame,
    ) -> pd.DataFrame:
        if not factor_names:
            return pd.DataFrame()

        panel = price_data.sort_values(["symbol", "date"]).copy()
        panel["date"] = pd.to_datetime(panel["date"])
        records: list[dict] = []

        for name in factor_names:
            fac = get_factor(name)
            assert fac is not None
            for sym, sub in panel.groupby("symbol"):
                sub = sub.sort_values("date").reset_index(drop=True)
                if len(sub) < fac.lookback_min:
                    continue
                try:
                    vals = fac.compute(sub)
                except Exception:
                    continue
                if not isinstance(vals, pd.Series):
                    continue
                for i, val in vals.items():
                    if not is_signal_valid(float(val)):
                        continue
                    pos = int(i) if isinstance(i, (int, np.integer)) else i
                    if isinstance(pos, int):
                        dt = sub.loc[pos, "date"]
                    else:
                        dt = pd.Timestamp(pos)
                    records.append({"date": dt, "symbol": sym, "factor": name, "value": float(val)})

        if not records:
            return pd.DataFrame()
        df = pd.DataFrame(records)
        return df.pivot_table(index=["date", "symbol"], columns="factor", values="value")

    def evaluate(
        self,
        combo: dict,
        window_start: str,
        window_end: str,
        price_data: pd.DataFrame,
        *,
        top_k: int | None = None,
        universe_by_date: dict[pd.Timestamp, set[str]] | None = None,
    ) -> EvalResult:
        cid = combo.get("combo_id", "unknown")
        sid = combo.get("strategy_id", "trend")
        factors = combo.get("factors", ["momentum_20"])
        scoring_mode = combo.get("scoring_mode", "raw")
        if combo.get("source") == "pinned":
            scoring_mode = "percentile"
        load_lane_factors(sid)
        k = top_k or self.top_k

        panel = price_data.copy()
        panel["date"] = pd.to_datetime(panel["date"])
        panel = panel[(panel["date"] >= window_start) & (panel["date"] <= window_end)]

        factor_values = self.compute_factors(factors, panel, lane_id=sid)
        if factor_values.empty:
            return EvalResult(cid, sid, factors, window_start, window_end)

        factor_weights = combo.get("factor_weights")
        signals = composite_signal(
            factor_values,
            mode=scoring_mode,
            weights=factor_weights,
        )
        signal_df = signals.unstack("symbol").sort_index()

        exec_cfg = merge_execution_for_combo(self.execution, combo, scoring_mode=scoring_mode)
        k = top_k or exec_cfg.top_k or self.top_k

        trading_dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
        rebalance_set = set(get_rebalance_dates(trading_dates, exec_cfg.rebalance_freq))

        cash = float(self.initial_capital)
        holdings: dict[str, int] = {}
        buy_dates: dict[str, str] = {}
        trades: list[dict] = []

        meta_cols = [c for c in ["_limit_status", "_is_st", "_is_corrupt"] if c in panel.columns]

        regime_cfg = combo.get("regime_filter") or {}
        regime_enabled = bool(regime_cfg.get("enabled"))
        regime_min_breadth = float(regime_cfg.get("ma20_breadth_min", 0.5))
        breadth_series: pd.Series | None = None
        if regime_enabled:
            breadth_series = compute_ma20_breadth_series(
                panel,
                pd.DatetimeIndex(sorted(rebalance_set)),
                universe_by_date=universe_by_date,
            )

        for dt in trading_dates:
            if dt not in rebalance_set:
                continue

            row = signal_at(signal_df, pd.Timestamp(dt))
            if row is None or row.empty:
                continue
            if universe_by_date is not None:
                allowed = lookup_universe_at(universe_by_date, pd.Timestamp(dt))
                if allowed is not None:
                    row = row[row.index.isin(allowed)]
                if row.empty:
                    continue

            day_meta = (
                panel[panel["date"] == dt].drop_duplicates("symbol").set_index("symbol")
                if meta_cols
                else None
            )
            prices = (
                panel[panel["date"] == dt]
                .drop_duplicates("symbol")
                .set_index("symbol")["close"]
                .astype(float)
            )

            allow_buys = True
            if regime_enabled and breadth_series is not None:
                breadth = breadth_series.get(pd.Timestamp(dt))
                allow_buys = regime_allows_buys(
                    float(breadth) if breadth is not None and not pd.isna(breadth) else None,
                    min_breadth=regime_min_breadth,
                )

            if exec_cfg.use_score_thresholds(scoring_mode):
                cash = self._rebalance_with_thresholds(
                    dt=pd.Timestamp(dt),
                    row=row,
                    prices=prices,
                    day_meta=day_meta,
                    exec_cfg=exec_cfg,
                    k=k,
                    cash=cash,
                    holdings=holdings,
                    buy_dates=buy_dates,
                    trades=trades,
                    allow_buys=allow_buys,
                )
            else:
                cash = self._rebalance_top_k_rotation(
                    dt=pd.Timestamp(dt),
                    row=row,
                    prices=prices,
                    day_meta=day_meta,
                    k=k,
                    cash=cash,
                    holdings=holdings,
                    buy_dates=buy_dates,
                    trades=trades,
                    allow_buys=allow_buys,
                )

        last_dt = trading_dates[-1]
        final_prices = (
            panel[panel["date"] == last_dt]
            .drop_duplicates("symbol")
            .set_index("symbol")["close"]
            .astype(float)
        )
        final_value = cash + sum(
            holdings[sym] * float(final_prices.get(sym, 0))
            for sym in holdings
            if float(final_prices.get(sym, 0)) > 0
        )
        ret = final_value / self.initial_capital - 1.0
        equity = equity_curve_from_trades(
            trades,
            initial_capital=self.initial_capital,
            price_panel=panel,
        )
        metrics = {
            "total_return": ret,
            "total_trades": len(trades),
            **summarize_metrics(equity),
        }
        logger.info(f"worker evaluated {cid}: return={ret:.2%}, trades={len(trades)}")
        return EvalResult(
            combo_id=cid,
            strategy_id=sid,
            factors=factors,
            window_start=window_start,
            window_end=window_end,
            metrics=metrics,
            trades=trades,
        )

    def _bar_meta(self, day_meta: pd.DataFrame | None, sym: str) -> pd.Series | None:
        if day_meta is None or sym not in day_meta.index:
            return None
        return day_meta.loc[sym]

    def _sell_holding(
        self,
        *,
        dt: pd.Timestamp,
        sym: str,
        holdings: dict[str, int],
        price: float,
        bar: pd.Series | None,
        buy_dates: dict[str, str],
        cash: float,
        trades: list[dict],
    ) -> float:
        ok, _ = is_tradable(
            "sell",
            limit_status=str(bar["_limit_status"]) if bar is not None and "_limit_status" in bar else "normal",
            is_st=bool(bar["_is_st"]) if bar is not None and "_is_st" in bar else False,
            is_corrupt=bool(bar["_is_corrupt"]) if bar is not None and "_is_corrupt" in bar else False,
            buy_date=buy_dates.get(sym),
            trade_date=str(dt.date()),
        )
        qty = holdings[sym]
        if not ok or qty <= 0 or not np.isfinite(price) or price <= 0:
            return cash
        exec_price, gross, commission = execute_trade(
            "sell",
            qty,
            close=price,
            commission_rate=self.commission_rate,
            slippage_rate=self.slippage_rate,
        )
        trades.append({
            "date": str(dt.date()),
            "symbol": sym,
            "side": "sell",
            "quantity": qty,
            "price": exec_price,
            "commission": commission,
        })
        del holdings[sym]
        buy_dates.pop(sym, None)
        return cash + gross - commission

    def _buy_symbol(
        self,
        *,
        dt: pd.Timestamp,
        sym: str,
        budget: float,
        price: float,
        bar: pd.Series | None,
        cash: float,
        holdings: dict[str, int],
        buy_dates: dict[str, str],
        trades: list[dict],
    ) -> float:
        ok, _ = is_tradable(
            "buy",
            limit_status=str(bar["_limit_status"]) if bar is not None and "_limit_status" in bar else "normal",
            is_st=bool(bar["_is_st"]) if bar is not None and "_is_st" in bar else False,
            is_corrupt=bool(bar["_is_corrupt"]) if bar is not None and "_is_corrupt" in bar else False,
        )
        if not ok or price <= 0 or budget <= 0:
            return cash
        qty = round_lot_shares(budget, price)
        if qty <= 0:
            return cash
        exec_price, gross, commission = execute_trade(
            "buy",
            qty,
            close=price,
            commission_rate=self.commission_rate,
            slippage_rate=self.slippage_rate,
        )
        total_cost = gross + commission
        if total_cost > cash:
            return cash
        trades.append({
            "date": str(dt.date()),
            "symbol": sym,
            "side": "buy",
            "quantity": qty,
            "price": exec_price,
            "commission": commission,
        })
        holdings[sym] = qty
        buy_dates[sym] = str(dt.date())
        return cash - total_cost

    def _rebalance_top_k_rotation(
        self,
        *,
        dt: pd.Timestamp,
        row: pd.Series,
        prices: pd.Series,
        day_meta: pd.DataFrame | None,
        k: int,
        cash: float,
        holdings: dict[str, int],
        buy_dates: dict[str, str],
        trades: list[dict],
        allow_buys: bool = True,
    ) -> float:
        """Quant-style weekly rotation: sell non-targets, buy missing top-k."""
        meta_view = day_meta if day_meta is not None else None
        targets = rank_signals(
            row,
            top_k=k,
            meta_row=meta_view,
        )

        for sym in list(holdings):
            if sym in targets:
                continue
            price = float(prices.get(sym, 0))
            cash = self._sell_holding(
                dt=dt,
                sym=sym,
                holdings=holdings,
                price=price,
                bar=self._bar_meta(day_meta, sym),
                buy_dates=buy_dates,
                cash=cash,
                trades=trades,
            )

        if not allow_buys:
            return cash

        slots = max(k - len(holdings), 0)
        if slots <= 0:
            return cash
        budget = cash / slots if slots else 0.0
        for sym in targets:
            if sym in holdings or slots <= 0:
                continue
            price = float(prices.get(sym, 0))
            new_cash = self._buy_symbol(
                dt=dt,
                sym=sym,
                budget=budget,
                price=price,
                bar=self._bar_meta(day_meta, sym),
                cash=cash,
                holdings=holdings,
                buy_dates=buy_dates,
                trades=trades,
            )
            if new_cash < cash:
                cash = new_cash
                slots -= 1
        return cash

    def _rebalance_with_thresholds(
        self,
        *,
        dt: pd.Timestamp,
        row: pd.Series,
        prices: pd.Series,
        day_meta: pd.DataFrame | None,
        exec_cfg: ExecutionConfig,
        k: int,
        cash: float,
        holdings: dict[str, int],
        buy_dates: dict[str, str],
        trades: list[dict],
        allow_buys: bool = True,
    ) -> float:
        """Sim-style rebalance: score thresholds + capped buys per cycle."""
        ranked = row[row.map(is_signal_valid)].sort_values(ascending=False)
        top_symbols = set(
            rank_signals(
                row,
                top_k=k,
                meta_row=day_meta,
            )
        )
        sell_max = float(exec_cfg.sell_score_max if exec_cfg.sell_score_max is not None else 0.0)
        buy_min = float(exec_cfg.buy_score_min if exec_cfg.buy_score_min is not None else 0.0)
        max_buys = int(exec_cfg.max_buys_per_cycle if exec_cfg.max_buys_per_cycle is not None else k)
        position_ratio = float(
            exec_cfg.position_ratio if exec_cfg.position_ratio is not None else 1.0 / max(k, 1)
        )

        for sym in list(holdings):
            score = float(row.get(sym, 0.0))
            if sym in top_symbols and score > sell_max:
                continue
            price = float(prices.get(sym, 0))
            cash = self._sell_holding(
                dt=dt,
                sym=sym,
                holdings=holdings,
                price=price,
                bar=self._bar_meta(day_meta, sym),
                buy_dates=buy_dates,
                cash=cash,
                trades=trades,
            )

        if not allow_buys:
            return cash

        buys_done = 0
        for sym in ranked.index:
            if sym in holdings:
                continue
            if len(holdings) >= k:
                break
            if buys_done >= max_buys:
                break
            if float(ranked[sym]) < buy_min:
                continue
            price = float(prices.get(sym, 0))
            budget = min(self.initial_capital * position_ratio, cash)
            new_cash = self._buy_symbol(
                dt=dt,
                sym=sym,
                budget=budget,
                price=price,
                bar=self._bar_meta(day_meta, sym),
                cash=cash,
                holdings=holdings,
                buy_dates=buy_dates,
                trades=trades,
            )
            if new_cash < cash:
                cash = new_cash
                buys_done += 1
        return cash
