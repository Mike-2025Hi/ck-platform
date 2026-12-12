"""Portfolio metrics from trades and daily equity curves."""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def summarize_metrics(equity_series: pd.Series) -> dict[str, float]:
    """Summarize Sharpe, annualized return, and max drawdown from daily equity."""
    equity = equity_series.dropna().astype(float)
    if len(equity) < 2:
        return {"sharpe": 0.0, "ann_return": 0.0, "max_dd": 0.0}

    returns = equity.pct_change().dropna()
    if returns.empty:
        return {"sharpe": 0.0, "ann_return": 0.0, "max_dd": 0.0}

    std = float(returns.std(ddof=1))
    if std <= 0.0 or np.isnan(std):
        sharpe = 0.0
    else:
        sharpe = float(returns.mean() / std * np.sqrt(TRADING_DAYS))

    n = len(returns)
    ann_return = float((equity.iloc[-1] / equity.iloc[0]) ** (TRADING_DAYS / n) - 1.0)

    running_max = equity.cummax()
    drawdown = (equity - running_max) / running_max
    max_dd = float(drawdown.min())

    return {
        "sharpe": sharpe,
        "ann_return": ann_return,
        "max_dd": max_dd,
    }


def equity_curve_from_trades(
    trades: list[dict],
    initial_capital: float,
    price_panel: pd.DataFrame,
) -> pd.Series:
    """Build a daily portfolio value series from executed trades and close prices."""
    panel = price_panel.copy()
    panel["date"] = pd.to_datetime(panel["date"])
    close_prices = (
        panel.drop_duplicates(["date", "symbol"])
        .set_index(["date", "symbol"])["close"]
        .astype(float)
    )

    dates = sorted(close_prices.index.get_level_values("date").unique())
    if not dates:
        return pd.Series(dtype=float)

    trades_by_date: dict[pd.Timestamp, list[dict]] = {}
    for trade in trades:
        dt = pd.Timestamp(trade["date"])
        trades_by_date.setdefault(dt, []).append(trade)

    cash = float(initial_capital)
    holdings: dict[str, int] = {}
    values: list[float] = []

    for dt in dates:
        for trade in trades_by_date.get(dt, []):
            sym = str(trade["symbol"])
            qty = int(trade["quantity"])
            price = float(trade["price"])
            commission = float(trade.get("commission", 0.0))
            gross = qty * price
            if trade["side"] == "buy":
                cash -= gross + commission
                holdings[sym] = holdings.get(sym, 0) + qty
            else:
                cash += gross - commission
                remaining = holdings.get(sym, 0) - qty
                if remaining > 0:
                    holdings[sym] = remaining
                elif sym in holdings:
                    del holdings[sym]

        day_prices = close_prices.xs(dt, level="date")
        position_value = sum(
            qty * float(day_prices[sym])
            for sym, qty in holdings.items()
            if sym in day_prices.index
        )
        values.append(cash + position_value)

    return pd.Series(values, index=pd.DatetimeIndex(dates), name="equity")
