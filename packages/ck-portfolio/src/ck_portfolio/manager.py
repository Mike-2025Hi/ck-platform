"""Portfolio-level risk manager (R-14 port)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class RiskConfig:
    max_position_pct: float = 0.20
    max_drawdown: float = 0.15
    daily_loss_limit: float = 0.05
    max_trade_count: int = 50
    max_sector_pct: float = 0.40


@dataclass
class RiskContext:
    cash: float = 0.0
    total_equity: float = 0.0
    positions: dict[str, int] = field(default_factory=dict)
    sector_weights: dict[str, float] = field(default_factory=dict)
    daily_pnl: float = 0.0
    daily_trade_count: int = 0
    max_equity: float = 0.0
    current_prices: dict[str, float] = field(default_factory=dict)


class RiskManager:
    def __init__(self, config: RiskConfig | None = None):
        self.config = config or RiskConfig()
        self._context = RiskContext()
        self._today = date.today()

    def update_context(self, **kwargs) -> None:
        for key, value in kwargs.items():
            setattr(self._context, key, value)
        today = date.today()
        if today != self._today:
            self._context.daily_trade_count = 0
            self._context.daily_pnl = 0.0
            self._today = today

    def allow_order(
        self,
        symbol: str,
        side: str,
        shares: int,
        price: float,
        *,
        sector: str = "",
    ) -> tuple[bool, str]:
        ctx = self._context
        side = side.lower()
        if ctx.daily_trade_count >= self.config.max_trade_count:
            return False, "daily_trade_limit"

        if side == "buy" and ctx.total_equity > 0 and price > 0:
            proposed = price * shares
            existing = price * ctx.positions.get(symbol, 0)
            pct = (existing + proposed) / ctx.total_equity
            if pct > self.config.max_position_pct:
                return False, "position_limit"

        if sector and ctx.total_equity > 0:
            sector_pct = ctx.sector_weights.get(sector, 0.0)
            if sector_pct > self.config.max_sector_pct:
                return False, "sector_limit"

        if ctx.max_equity > 0 and ctx.total_equity > 0:
            drawdown = (ctx.total_equity - ctx.max_equity) / ctx.max_equity
            if abs(drawdown) > self.config.max_drawdown:
                return False, "drawdown_limit"

        if ctx.total_equity > 0:
            daily_loss = abs(ctx.daily_pnl) / ctx.total_equity
            if daily_loss > self.config.daily_loss_limit:
                return False, "daily_loss_limit"

        return True, "ok"

    def on_fill(self) -> None:
        self._context.daily_trade_count += 1
