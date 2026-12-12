"""E2 reconciliation — research backtest vs sim trades (R-11)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from ck_contracts.paths import StoragePaths, resolve_local_path

from ck_validate.report import CheckResult, render_summary_html
from ck_validate.run_loader import RunLoader


@dataclass
class ReconcileReport:
    lane_id: str
    account_id: str
    run_id: str
    week_start: str
    week_end: str
    research_trade_count: int = 0
    sim_trade_count: int = 0
    matched: int = 0
    drift_ratio: float = 0.0
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def overall(self) -> str:
        if any(c.status == "FAIL" for c in self.checks):
            return "FAIL"
        return "PASS"

    def to_dict(self) -> dict:
        return {
            "lane_id": self.lane_id,
            "account_id": self.account_id,
            "run_id": self.run_id,
            "week_start": self.week_start,
            "week_end": self.week_end,
            "research_trade_count": self.research_trade_count,
            "sim_trade_count": self.sim_trade_count,
            "matched": self.matched,
            "drift_ratio": self.drift_ratio,
            "overall": self.overall,
            "checks": [c.to_dict() for c in self.checks],
        }


def _week_bounds(week: str) -> tuple[str, str]:
    ref = datetime.strptime(week[:10], "%Y-%m-%d").date()
    start = ref - timedelta(days=ref.weekday())
    end = start + timedelta(days=6)
    return str(start), str(end)


def _trade_key(trade: dict) -> tuple[str, str, str]:
    side = str(trade.get("side") or trade.get("action", "")).lower()
    return (str(trade.get("date", ""))[:10], str(trade.get("symbol", "")), side)


def _in_week(trade: dict, start: str, end: str) -> bool:
    day = str(trade.get("date", ""))[:10]
    return start <= day <= end if day else False


def _load_sim_trades(account_id: str) -> list[dict]:
    path = resolve_local_path("sim", account_id, "trades.json")
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return list(payload.get("trades", []))


def _best_combo_trades(loader: RunLoader, run_id: str) -> list[dict]:
    ctx = loader.load(run_id)
    if ctx.results.empty or "combo_id" not in ctx.results.columns:
        details = ctx.iter_combo_details()
        return details[0].get("trades", []) if details else []
    best = ctx.results.sort_values("total_return", ascending=False).iloc[0]
    combo_id = best["combo_id"]
    for detail in ctx.iter_combo_details():
        if detail.get("combo_id") == combo_id:
            return detail.get("trades", [])
    return ctx.all_trades()


def reconcile_week(
    lane_id: str,
    account_id: str,
    *,
    week: str,
    run_id: str | None = None,
    drift_threshold: float = 0.25,
    paths: StoragePaths | None = None,
) -> ReconcileReport:
    storage = paths or StoragePaths.from_env()
    loader = RunLoader(lane_id, storage)
    if not run_id:
        pending = loader.list_pending_run_ids()
        runs = sorted(p.stem for p in loader.runs_dir.iterdir() if p.is_dir())
        run_id = pending[0] if pending else (runs[-1] if runs else "")
    if not run_id:
        report = ReconcileReport(lane_id, account_id, "", "", "")
        report.checks.append(CheckResult("E2", "FAIL", "no research run found"))
        return report

    week_start, week_end = _week_bounds(week)
    try:
        research_trades = [t for t in _best_combo_trades(loader, run_id) if _in_week(t, week_start, week_end)]
    except FileNotFoundError:
        report = ReconcileReport(lane_id, account_id, run_id, week_start, week_end)
        report.checks.append(CheckResult("E2", "FAIL", f"run {run_id} not found"))
        return report
    sim_trades = [t for t in _load_sim_trades(account_id) if _in_week(t, week_start, week_end)]

    research_keys = {_trade_key(t) for t in research_trades}
    sim_keys = {_trade_key(t) for t in sim_trades}
    matched = len(research_keys & sim_keys)
    union = len(research_keys | sim_keys) or 1
    drift = 1.0 - (matched / union)

    report = ReconcileReport(
        lane_id=lane_id,
        account_id=account_id,
        run_id=run_id,
        week_start=week_start,
        week_end=week_end,
        research_trade_count=len(research_trades),
        sim_trade_count=len(sim_trades),
        matched=matched,
        drift_ratio=round(drift, 4),
    )
    if drift <= drift_threshold:
        report.checks.append(
            CheckResult(
                "E2",
                "PASS",
                f"drift={drift:.2%} <= {drift_threshold:.0%} "
                f"(matched={matched}, research={len(research_trades)}, sim={len(sim_trades)})",
            )
        )
    else:
        report.checks.append(
            CheckResult(
                "E2",
                "FAIL",
                f"drift={drift:.2%} > {drift_threshold:.0%}",
            )
        )
    return report


def write_reconcile_report(report: ReconcileReport, paths: StoragePaths | None = None) -> Path:
    storage = paths or StoragePaths.from_env()
    out_dir = storage.audit_root / "reconcile" / report.lane_id / report.account_id
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{report.week_start}_{report.run_id}"
    json_path = out_dir / f"{stem}.json"
    json_path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    html_checks = [
        CheckResult("E2", c.status, c.detail) for c in report.checks
    ]
    from ck_validate.report import AuditReport

    audit = AuditReport(report.run_id, report.lane_id, html_checks)
    html_path = out_dir / f"{stem}.html"
    html_path.write_text(render_summary_html(audit), encoding="utf-8")
    return json_path
