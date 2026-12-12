"""Sim trading engine — uses ck_contracts.execution (§16.10)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.execution import cap_by_depth, execute_trade, is_tradable, round_lot_shares
from ck_contracts.logging import setup_service_logging
from ck_contracts.paths import resolve_local_path
from ck_contracts.quotes_freshness import is_quotes_fresh, load_quotes_payload
from ck_contracts.session import is_session_open
from ck_contracts.versions import bump_version, file_version
from loguru import logger

from ck_sim.account import SimAccount
from ck_sim.trading_rules import should_run_signal_trades


def _rankings_path(account_id: str) -> Path:
    return resolve_local_path("scores", account_id, "rankings.json")


def _project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def _load_account_config(account_id: str) -> dict:
    path = _project_root() / "config" / "sim" / "accounts" / f"{account_id}.yaml"
    defaults = load_yaml(_project_root() / "config" / "sim" / "defaults.yaml")
    if not path.exists():
        return {**defaults, "account_id": account_id}
    cfg = load_yaml(path)
    merged = {**defaults, **cfg}
    merged["account_id"] = account_id
    return merged


def _load_quotes() -> dict[str, dict]:
    return load_quotes_payload().get("quotes", {})


def _resolve_trading_freq(config: dict) -> str:
    if rules := config.get("trading_rules"):
        return str(rules).strip().lower()
    return str(config.get("rebalance_freq", "daily")).strip().lower()


def _load_score_snapshot(account_id: str) -> pd.DataFrame:
    path = _rankings_path(account_id)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        items = data.get("items", [])
        if items:
            return pd.DataFrame(items)

    latest_path = resolve_local_path("scores", account_id, "latest.parquet")
    if not latest_path.exists():
        return pd.DataFrame()
    df = pd.read_parquet(latest_path)
    if df.empty:
        return df
    df = df.sort_values("score", ascending=False)
    df["rank"] = range(1, len(df) + 1)
    return df[["symbol", "score", "rank"]]


def _execute_sell(
    acct: SimAccount,
    sym: str,
    *,
    trade_date: str,
    quotes: dict[str, dict],
    commission_rate: float,
    slippage_rate: float,
    use_bid_ask: bool,
) -> bool:
    q = quotes.get(sym, {})
    price = float(q.get("price", 0))
    bid1 = float(q.get("bid1", 0))
    bid1_vol = int(q.get("bid1_vol", 0))
    ok, _ = is_tradable(
        "sell",
        limit_status="normal",
        buy_date=acct.positions[sym].buy_date,
        trade_date=trade_date,
        bid1=bid1,
    )
    if not ok or price <= 0:
        return False
    shares = cap_by_depth("sell", acct.positions[sym].shares, bid1_vol=bid1_vol)
    if shares <= 0:
        return False
    exec_price, _, commission = execute_trade(
        "sell",
        shares,
        close=price,
        bid1=bid1,
        use_bid_ask=use_bid_ask,
        commission_rate=commission_rate,
        slippage_rate=slippage_rate,
    )
    acct.apply_sell(sym, shares, exec_price, commission)
    acct.record_trade({
        "date": trade_date,
        "symbol": sym,
        "side": "sell",
        "quantity": shares,
        "price": exec_price,
        "commission": commission,
    })
    return True


@dataclass
class SimEngine:
    account_id: str
    config: dict

    @classmethod
    def from_account(cls, account_id: str) -> SimEngine:
        return cls(account_id=account_id, config=_load_account_config(account_id))

    def ensure_account(self) -> SimAccount:
        acct = SimAccount.load(self.account_id)
        if acct.initial_capital <= 0:
            acct.cash = float(self.config.get("initial_capital", 100_000))
            acct.initial_capital = acct.cash
            acct.max_positions = int(self.config.get("max_positions", 5))
            acct.save()
        return acct

    def run_once(self) -> int:
        setup_service_logging("sim", account_id=self.account_id)
        acct = self.ensure_account()
        now = datetime.now()
        trade_date = now.strftime("%Y-%m-%d")

        if not is_session_open(now):
            logger.info(f"sim run outside session: {self.account_id}")
            acct.save()
            return 0

        quotes_payload = load_quotes_payload()
        quotes = quotes_payload.get("quotes", {})
        max_age = int(self.config.get("quotes_max_age_sec", 120))
        fresh, stale_reason = is_quotes_fresh(
            quotes_payload,
            now=now,
            max_age_sec=max_age,
            require_today=True,
        )
        if not fresh:
            logger.warning(
                f"sim quotes stale ({stale_reason}) — skipping price-dependent trades: "
                f"{self.account_id}"
            )
            acct.save()
            return 0

        commission_rate = float(self.config.get("commission_rate", 0.0003))
        slippage_rate = float(self.config.get("slippage_rate", 0.001))
        use_bid_ask = bool(self.config.get("use_bid_ask", True))
        stop_loss_pct = float(self.config.get("stop_loss_pct", -8.0))
        take_profit_pct = float(self.config.get("take_profit_pct", 15.0))

        signal_sells = 0
        signal_buys = 0

        for sym in list(acct.positions):
            pos = acct.positions[sym]
            if pos.buy_date == trade_date:
                continue
            q = quotes.get(sym, {})
            price = float(q.get("price", 0))
            if price <= 0 or pos.avg_cost <= 0:
                continue
            pnl_pct = (price / pos.avg_cost - 1) * 100
            if pnl_pct <= stop_loss_pct:
                if _execute_sell(
                    acct,
                    sym,
                    trade_date=trade_date,
                    quotes=quotes,
                    commission_rate=commission_rate,
                    slippage_rate=slippage_rate,
                    use_bid_ask=use_bid_ask,
                ):
                    logger.info(f"stop-loss sell {sym} pnl={pnl_pct:.1f}%")
            elif pnl_pct >= take_profit_pct:
                if _execute_sell(
                    acct,
                    sym,
                    trade_date=trade_date,
                    quotes=quotes,
                    commission_rate=commission_rate,
                    slippage_rate=slippage_rate,
                    use_bid_ask=use_bid_ask,
                ):
                    logger.info(f"take-profit sell {sym} pnl={pnl_pct:.1f}%")

        trading_freq = _resolve_trading_freq(self.config)
        can_buy, can_sell, skip_reason = should_run_signal_trades(acct, now, trading_freq)
        if not can_buy and not can_sell:
            logger.info(f"sim signal trades skipped: {skip_reason}")

        snapshot = _load_score_snapshot(self.account_id)
        if snapshot.empty:
            if can_buy or can_sell:
                logger.warning("no rankings snapshot; run score-batch first")
                acct.save()
                return 1
        else:
            max_positions = int(self.config.get("max_positions", 5))
            sell_score_max = float(self.config.get("sell_score_max", 0))
            buy_score_min = float(self.config.get("buy_score_min", 0))
            max_buys = int(self.config.get("max_buys_per_cycle", max_positions))
            position_ratio = float(self.config.get("position_ratio", 1.0 / max_positions))

            score_map = {str(row["symbol"]): float(row["score"]) for _, row in snapshot.iterrows()}
            ranked = snapshot.sort_values("score", ascending=False)
            top_symbols = set(ranked.head(max_positions)["symbol"].astype(str))

            if can_sell:
                for sym in list(acct.positions):
                    score = score_map.get(sym, 0.0)
                    if sym in top_symbols and score > sell_score_max:
                        continue
                    if _execute_sell(
                        acct,
                        sym,
                        trade_date=trade_date,
                        quotes=quotes,
                        commission_rate=commission_rate,
                        slippage_rate=slippage_rate,
                        use_bid_ask=use_bid_ask,
                    ):
                        signal_sells += 1

            if can_buy:
                buys_done = 0
                candidates = ranked[
                    ranked["score"].astype(float) >= buy_score_min
                ]["symbol"].astype(str).tolist()

                for sym in candidates:
                    if sym in acct.positions:
                        continue
                    if len(acct.positions) >= max_positions:
                        break
                    if buys_done >= max_buys:
                        break
                    q = quotes.get(sym, {})
                    price = float(q.get("price", 0))
                    ask1 = float(q.get("ask1", 0))
                    ask1_vol = int(q.get("ask1_vol", 0))
                    ok, _ = is_tradable("buy", limit_status="normal", ask1=ask1)
                    if not ok or price <= 0:
                        continue
                    budget = acct.initial_capital * position_ratio
                    budget = min(budget, acct.cash)
                    qty = round_lot_shares(budget, price)
                    qty = cap_by_depth("buy", qty, ask1_vol=ask1_vol)
                    if qty <= 0:
                        continue
                    exec_price, gross, commission = execute_trade(
                        "buy",
                        qty,
                        close=price,
                        ask1=ask1,
                        use_bid_ask=use_bid_ask,
                        commission_rate=commission_rate,
                        slippage_rate=slippage_rate,
                    )
                    if gross + commission > acct.cash:
                        continue
                    acct.apply_buy(sym, qty, exec_price, commission, trade_date)
                    acct.record_trade({
                        "date": trade_date,
                        "symbol": sym,
                        "side": "buy",
                        "quantity": qty,
                        "price": exec_price,
                        "commission": commission,
                    })
                    buys_done += 1
                    signal_buys += 1

        if signal_buys:
            acct.last_signal_buy_date = trade_date
        if signal_sells:
            acct.last_signal_sell_date = trade_date
        acct.last_rebalance_date = trade_date
        acct.save()
        acct.save_trades()

        acct_path = acct.state_path(self.account_id)
        bump_version(
            "sim",
            {
                "version": file_version(acct_path),
                "updated_at": datetime.now().isoformat(),
            },
            subkey=self.account_id,
        )
        logger.info(f"sim run complete: cash={acct.cash:.2f}, positions={len(acct.positions)}")
        return 0

    def latest_scores_mtime(self) -> float | None:
        path = _rankings_path(self.account_id)
        return path.stat().st_mtime if path.exists() else None
