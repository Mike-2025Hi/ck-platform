"""Read research run/combo data from SSD backtest layout (no ck-research imports)."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import StoragePaths

DEFAULT_INITIAL_CAPITAL = 1_000_000.0
TRADING_DAYS = 252
ENRICH_COLUMNS = (
    "sharpe",
    "ann_return",
    "max_dd",
    "is_sharpe",
    "is_ann_return",
    "is_max_dd",
    "oos_sharpe",
    "oos_ann_return",
    "oos_max_dd",
)


def project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def storage_paths() -> StoragePaths:
    return StoragePaths.from_env()


def _run_dir(lane_id: str, run_id: str) -> Path:
    return storage_paths().backtest_root / "lanes" / lane_id / "runs" / run_id


def _load_manifest(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"manifest missing: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _as_date_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _normalize_selection_window(
    selection: dict[str, Any],
    window: dict[str, Any] | None = None,
) -> dict[str, str | None]:
    window = window or {}
    return {
        "train_start": _as_date_str(selection.get("train_start") or window.get("start")),
        "train_end": _as_date_str(selection.get("train_end") or window.get("end")),
        "oos_start": _as_date_str(selection.get("oos_start")),
        "oos_end": _as_date_str(selection.get("oos_end") or window.get("end")),
    }


def resolve_selection_window(
    lane_id: str,
    manifest: dict[str, Any],
    *,
    config_root: Path | None = None,
) -> dict[str, str | None]:
    """Resolve IS/OOS bounds from manifest or lane grid yaml."""
    if selection := manifest.get("selection_window"):
        return _normalize_selection_window(
            selection,
            {
                "start": manifest.get("window_start"),
                "end": manifest.get("window_end"),
            },
        )

    for key in ("is_start", "is_end", "oos_start", "oos_end"):
        if manifest.get(key):
            return {
                "train_start": manifest.get("is_start") or manifest.get("window_start"),
                "train_end": manifest.get("is_end") or manifest.get("window_end"),
                "oos_start": manifest.get("oos_start"),
                "oos_end": manifest.get("oos_end") or manifest.get("window_end"),
            }

    root = config_root or project_root()
    lane_dir = root / "config" / "research" / "lanes" / lane_id
    for grid_name in ("e2e_final.yaml", "grid.yaml"):
        grid_path = lane_dir / grid_name
        if not grid_path.exists():
            continue
        grid_cfg = load_yaml(grid_path)
        if selection := grid_cfg.get("selection_window"):
            return _normalize_selection_window(selection, grid_cfg.get("window", {}))

    return {
        "train_start": _as_date_str(manifest.get("window_start")),
        "train_end": _as_date_str(manifest.get("window_end")),
        "oos_start": None,
        "oos_end": None,
    }


def _period_block(start: str | None, end: str | None) -> dict[str, str | None]:
    return {"start": start, "end": end}


def _enrich_status(columns: list[str]) -> str:
    if all(col in columns for col in ("is_sharpe", "oos_sharpe")):
        return "ready"
    return "pending"


def _resolve_sort_col(sort: str, columns: list[str]) -> str:
    if sort in columns:
        return sort
    fallback = {
        "is_sharpe": "sharpe",
        "is_ann_return": "ann_return",
        "is_max_dd": "max_dd",
        "oos_sharpe": "sharpe",
        "oos_ann_return": "ann_return",
        "oos_max_dd": "max_dd",
    }.get(sort)
    if fallback and fallback in columns:
        return fallback
    return "total_return"


def _load_detail(details_dir: Path, combo_id: str) -> dict[str, Any]:
    path = details_dir / f"{combo_id}.json.gz"
    if not path.exists():
        raise FileNotFoundError(f"detail missing for combo {combo_id}: {path}")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _price_panel_from_trades(trades: list[dict[str, Any]]) -> pd.DataFrame:
    rows = [
        {
            "date": trade["date"],
            "symbol": str(trade["symbol"]),
            "close": float(trade["price"]),
        }
        for trade in trades
    ]
    if not rows:
        return pd.DataFrame(columns=["date", "symbol", "close"])
    return pd.DataFrame(rows).drop_duplicates(["date", "symbol"], keep="last")


def _summarize_metrics(equity_series: pd.Series) -> dict[str, float]:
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

    return {"sharpe": sharpe, "ann_return": ann_return, "max_dd": max_dd}


def _equity_curve_from_trades(
    trades: list[dict[str, Any]],
    initial_capital: float,
    price_panel: pd.DataFrame,
) -> pd.Series:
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

    trades_by_date: dict[pd.Timestamp, list[dict[str, Any]]] = {}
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


def _as_list(value: Any) -> list[Any]:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, (tuple, np.ndarray)):
        return list(value)
    return [value]


def _combo_record(row: pd.Series) -> dict[str, Any]:
    factors = _as_list(row.get("factors"))
    record: dict[str, Any] = {
        "combo_id": str(row["combo_id"]),
        "strategy_id": row.get("strategy_id"),
        "factors": factors,
        "scoring_mode": row.get("scoring_mode"),
        "total_return": _round_metric(row.get("total_return")),
        "total_trades": int(row["total_trades"]) if pd.notna(row.get("total_trades")) else None,
    }
    for col in ENRICH_COLUMNS:
        if col in row.index and pd.notna(row[col]):
            record[col] = _round_metric(row[col])
    return record


def _round_metric(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    return round(float(value), 6)


def list_runs(lane_id: str) -> list[dict[str, Any]]:
    runs_dir = storage_paths().backtest_root / "lanes" / lane_id / "runs"
    if not runs_dir.exists():
        return []

    runs: list[dict[str, Any]] = []
    for run_dir in sorted(runs_dir.iterdir(), reverse=True):
        if not run_dir.is_dir():
            continue
        manifest_path = run_dir / "manifest.json"
        if not manifest_path.exists():
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        runs.append({
            "run_id": run_dir.name,
            "mode": manifest.get("mode"),
            "base_combo_id": manifest.get("base_combo_id"),
            "validation_status": manifest.get("validation_status"),
            "n_combos": manifest.get("n_combos"),
            "window_start": manifest.get("window_start"),
            "window_end": manifest.get("window_end"),
            "created_at": manifest.get("created_at"),
        })
    return runs[:50]


def load_run_detail(lane_id: str, run_id: str) -> dict[str, Any]:
    run_dir = _run_dir(lane_id, run_id)
    if not run_dir.exists():
        raise FileNotFoundError(f"run not found: {lane_id}/{run_id}")

    manifest = _load_manifest(run_dir)
    selection = resolve_selection_window(lane_id, manifest)

    return {
        "run_id": run_id,
        "lane_id": lane_id,
        "mode": manifest.get("mode"),
        "validation_status": manifest.get("validation_status"),
        "n_combos": manifest.get("n_combos"),
        "period": _period_block(
            _as_date_str(manifest.get("window_start")),
            _as_date_str(manifest.get("window_end")),
        ),
        "is": _period_block(selection["train_start"], selection["train_end"]),
        "oos": _period_block(selection["oos_start"], selection["oos_end"]),
    }


def load_combos(
    lane_id: str,
    run_id: str,
    *,
    sort: str = "oos_sharpe",
    order: str = "desc",
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    run_dir = _run_dir(lane_id, run_id)
    if not run_dir.exists():
        raise FileNotFoundError(f"run not found: {lane_id}/{run_id}")

    results_path = run_dir / "results.parquet"
    if not results_path.exists():
        raise FileNotFoundError(f"results.parquet missing for run {run_id}")

    df = pd.read_parquet(results_path)
    columns = list(df.columns)
    enrich_status = _enrich_status(columns)

    sort_col = _resolve_sort_col(sort, columns)
    ascending = order.lower() == "asc"
    if sort_col in df.columns:
        df = df.sort_values(sort_col, ascending=ascending, na_position="last")

    total = len(df)
    page = df.iloc[offset : offset + limit]
    combos = [_combo_record(row) for _, row in page.iterrows()]

    return {
        "run_id": run_id,
        "lane_id": lane_id,
        "combos": combos,
        "total": total,
        "offset": offset,
        "limit": limit,
        "sort": sort_col,
        "order": order,
        "_meta": {"enrich_status": enrich_status},
    }


def _load_analysis_file(run_dir: Path, prefix: str, combo_id: str) -> dict[str, Any] | None:
    path = run_dir / "analysis" / f"{prefix}_{combo_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def load_weights_analysis(lane_id: str, run_id: str, combo_id: str) -> dict[str, Any]:
    run_dir = _run_dir(lane_id, run_id)
    if not run_dir.exists():
        raise FileNotFoundError(f"run not found: {lane_id}/{run_id}")
    payload = _load_analysis_file(run_dir, "weights", combo_id)
    if payload is None:
        raise FileNotFoundError(f"weight analysis missing for combo {combo_id}")
    return {
        "run_id": run_id,
        "lane_id": lane_id,
        "combo_id": combo_id,
        **payload,
    }


def top_combos_for_run(
    lane_id: str,
    run_id: str,
    *,
    limit: int = 5,
) -> list[dict[str, Any]]:
    run_dir = _run_dir(lane_id, run_id)
    results_path = run_dir / "results.parquet"
    if not results_path.exists():
        return []

    df = pd.read_parquet(results_path)
    if df.empty:
        return []

    sort_col = "oos_sharpe"
    if sort_col not in df.columns:
        sort_col = "sharpe" if "sharpe" in df.columns else "total_return"
    if sort_col not in df.columns:
        return []

    page = df.sort_values(sort_col, ascending=False, na_position="last").head(limit)
    return [_combo_record(row) for _, row in page.iterrows()]


def load_ic_analysis(lane_id: str, run_id: str, combo_id: str) -> dict[str, Any]:
    run_dir = _run_dir(lane_id, run_id)
    if not run_dir.exists():
        raise FileNotFoundError(f"run not found: {lane_id}/{run_id}")
    payload = _load_analysis_file(run_dir, "ic", combo_id)
    if payload is None:
        raise FileNotFoundError(f"IC analysis missing for combo {combo_id}")
    return {
        "run_id": run_id,
        "lane_id": lane_id,
        "combo_id": combo_id,
        **payload,
    }


def load_regime_ic_analysis(lane_id: str, run_id: str, combo_id: str) -> dict[str, Any]:
    run_dir = _run_dir(lane_id, run_id)
    if not run_dir.exists():
        raise FileNotFoundError(f"run not found: {lane_id}/{run_id}")
    payload = _load_analysis_file(run_dir, "regime_ic", combo_id)
    if payload is None:
        raise FileNotFoundError(f"regime IC analysis missing for combo {combo_id}")
    return {
        "run_id": run_id,
        "lane_id": lane_id,
        "combo_id": combo_id,
        **payload,
    }


def load_llm_advise(lane_id: str, run_id: str, combo_id: str) -> dict[str, Any]:
    from ck_contracts.paths import resolve_local_path

    path = resolve_local_path("research", "llm", f"{combo_id}.json")
    if not path.exists():
        raise FileNotFoundError(f"LLM advise missing for combo {combo_id}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        "run_id": run_id,
        "lane_id": lane_id,
        "combo_id": combo_id,
        **payload,
    }


def load_combo_detail(lane_id: str, run_id: str, combo_id: str) -> dict[str, Any]:
    run_dir = _run_dir(lane_id, run_id)
    if not run_dir.exists():
        raise FileNotFoundError(f"run not found: {lane_id}/{run_id}")

    detail = _load_detail(run_dir / "details", combo_id)
    results_path = run_dir / "results.parquet"
    metrics: dict[str, Any] = dict(detail.get("metrics") or {})
    if results_path.exists():
        df = pd.read_parquet(results_path)
        match = df[df["combo_id"].astype(str) == combo_id]
        if not match.empty:
            row = match.iloc[0]
            metrics.update(_combo_record(row))

    result = {
        "run_id": run_id,
        "lane_id": lane_id,
        "combo_id": combo_id,
        "strategy_id": detail.get("strategy_id"),
        "factors": detail.get("factors", []),
        "scoring_mode": detail.get("scoring_mode"),
        "metrics": metrics,
        "trade_count": len(detail.get("trades") or []),
    }
    if marginal := _load_analysis_file(run_dir, "marginal", combo_id):
        result["marginal"] = marginal
    return result


def load_equity_curve(lane_id: str, run_id: str, combo_id: str) -> dict[str, Any]:
    run_dir = _run_dir(lane_id, run_id)
    if not run_dir.exists():
        raise FileNotFoundError(f"run not found: {lane_id}/{run_id}")

    detail = _load_detail(run_dir / "details", combo_id)
    trades = detail.get("trades") or []
    manifest = _load_manifest(run_dir)
    initial_capital = float(manifest.get("initial_capital", DEFAULT_INITIAL_CAPITAL))
    price_panel = _price_panel_from_trades(trades)
    equity = _equity_curve_from_trades(trades, initial_capital, price_panel)

    if equity.empty:
        return {
            "run_id": run_id,
            "lane_id": lane_id,
            "combo_id": combo_id,
            "initial_capital": initial_capital,
            "series": [],
            "metrics": _summarize_metrics(equity),
        }

    base = float(equity.iloc[0])
    series = []
    for dt, value in equity.items():
        equity_val = float(value)
        nav = equity_val / base if base > 0 else 1.0
        series.append({
            "date": dt.strftime("%Y-%m-%d"),
            "equity": round(equity_val, 2),
            "nav": round(nav, 6),
        })

    return {
        "run_id": run_id,
        "lane_id": lane_id,
        "combo_id": combo_id,
        "initial_capital": initial_capital,
        "series": series,
        "metrics": {k: round(v, 6) for k, v in _summarize_metrics(equity).items()},
    }
