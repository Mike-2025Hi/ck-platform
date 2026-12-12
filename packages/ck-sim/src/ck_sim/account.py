"""ck-sim account state."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ck_contracts.paths import resolve_local_path


@dataclass
class Position:
    symbol: str
    shares: int
    avg_cost: float
    buy_date: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Position:
        return cls(
            symbol=data["symbol"],
            shares=int(data["shares"]),
            avg_cost=float(data["avg_cost"]),
            buy_date=str(data.get("buy_date", "")),
        )


@dataclass
class SimAccount:
    account_id: str
    cash: float
    initial_capital: float
    positions: dict[str, Position] = field(default_factory=dict)
    max_positions: int = 5
    last_rebalance_date: str = ""
    last_signal_buy_date: str = ""
    last_signal_sell_date: str = ""
    trades: list[dict] = field(default_factory=list)

    @classmethod
    def state_path(cls, account_id: str) -> Path:
        return resolve_local_path("sim", account_id, "account.json")

    @classmethod
    def trades_path(cls, account_id: str) -> Path:
        return resolve_local_path("sim", account_id, "trades.json")

    @classmethod
    def load(cls, account_id: str) -> SimAccount:
        path = cls.state_path(account_id)
        if not path.exists():
            return cls(account_id=account_id, cash=0.0, initial_capital=0.0)
        data = json.loads(path.read_text(encoding="utf-8"))
        positions = {k: Position.from_dict(v) for k, v in data.get("positions", {}).items()}
        trades_path = cls.trades_path(account_id)
        trades: list[dict] = []
        if trades_path.exists():
            trades = json.loads(trades_path.read_text(encoding="utf-8")).get("trades", [])
        last_rebalance = str(data.get("last_rebalance_date", ""))
        last_signal_buy = str(data.get("last_signal_buy_date", ""))
        last_signal_sell = str(data.get("last_signal_sell_date", ""))
        if last_rebalance and not last_signal_buy and not last_signal_sell:
            last_signal_buy = last_rebalance
            last_signal_sell = last_rebalance
        return cls(
            account_id=account_id,
            cash=float(data.get("cash", 0)),
            initial_capital=float(data.get("initial_capital", 0)),
            positions=positions,
            max_positions=int(data.get("max_positions", 5)),
            last_rebalance_date=last_rebalance,
            last_signal_buy_date=last_signal_buy,
            last_signal_sell_date=last_signal_sell,
            trades=trades,
        )

    def save(self) -> Path:
        path = self.state_path(self.account_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "account_id": self.account_id,
            "cash": self.cash,
            "initial_capital": self.initial_capital,
            "max_positions": self.max_positions,
            "last_rebalance_date": self.last_rebalance_date,
            "last_signal_buy_date": self.last_signal_buy_date,
            "last_signal_sell_date": self.last_signal_sell_date,
            "positions": {k: v.to_dict() for k, v in self.positions.items()},
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def save_trades(self) -> Path:
        path = self.trades_path(self.account_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"account_id": self.account_id, "trades": self.trades}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    def record_trade(self, trade: dict) -> None:
        self.trades.append(trade)

    def apply_buy(self, symbol: str, shares: int, price: float, commission: float, trade_date: str) -> None:
        cost = shares * price + commission
        self.cash -= cost
        if symbol in self.positions:
            pos = self.positions[symbol]
            total_shares = pos.shares + shares
            pos.avg_cost = (pos.avg_cost * pos.shares + price * shares) / total_shares
            pos.shares = total_shares
        else:
            self.positions[symbol] = Position(symbol, shares, price, trade_date)

    def apply_sell(self, symbol: str, shares: int, price: float, commission: float) -> None:
        pos = self.positions[symbol]
        pos.shares -= shares
        self.cash += shares * price - commission
        if pos.shares <= 0:
            del self.positions[symbol]
