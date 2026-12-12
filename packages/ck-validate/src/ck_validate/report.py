"""Audit report types."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CheckResult:
    id: str
    status: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "status": self.status, "detail": self.detail}


@dataclass
class AuditReport:
    run_id: str
    lane_id: str
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def overall(self) -> str:
        if any(c.status == "FAIL" for c in self.checks):
            return "FAIL"
        if any(c.status == "WARN" for c in self.checks):
            return "WARN"
        return "PASS"

    def failed_ids(self) -> list[str]:
        return [c.id for c in self.checks if c.status == "FAIL"]

    def skip_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "SKIP")

    def regime_stability_summary(self) -> dict | None:
        return getattr(self, "_regime_ic_summary", None)

    def to_dict(self) -> dict:
        d = {
            "run_id": self.run_id,
            "lane_id": self.lane_id,
            "overall": self.overall,
            "checks": [c.to_dict() for c in self.checks],
            "skip_count": self.skip_count(),
        }
        if summary := self.regime_stability_summary():
            d["regime_stability"] = summary
        return d


def _regime_ic_high_low(by_regime: dict) -> dict | None:
    if not by_regime:
        return None
    items = [
        (label, float(stats.get("ic_mean", 0.0)))
        for label, stats in by_regime.items()
        if stats.get("n_days", 0) > 0
    ]
    if not items:
        return None
    best = max(items, key=lambda x: x[1])
    worst = min(items, key=lambda x: x[1])
    return {
        "highest_regime": best[0],
        "highest_ic_mean": round(best[1], 4),
        "lowest_regime": worst[0],
        "lowest_ic_mean": round(worst[1], 4),
    }


def render_summary_html(report: AuditReport, *, regime_ic: dict | None = None) -> str:
    regime_section = ""
    summary = _regime_ic_high_low((regime_ic or {}).get("by_regime") or {})
    if summary:
        regime_section = f"""
<h2>Regime stability</h2>
<p>Highest IC: <strong>{summary['highest_regime']}</strong> ({summary['highest_ic_mean']}) ·
Lowest IC: <strong>{summary['lowest_regime']}</strong> ({summary['lowest_ic_mean']})</p>
"""
    skip_note = ""
    skip_n = report.skip_count()
    if skip_n:
        skip_note = f"<p>Skipped checks: {skip_n}</p>"

    rows = "".join(
        f"<tr class='{c.status.lower()}'><td>{c.id}</td><td>{c.status}</td><td>{c.detail}</td></tr>"
        for c in report.checks
    )
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Audit {report.run_id}</title>
<style>
body {{ font-family: sans-serif; margin: 2rem; }}
.fail {{ color: #b00020; }} .pass {{ color: #1b5e20; }} .warn {{ color: #e65100; }} .skip {{ color: #666; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ border: 1px solid #ddd; padding: 8px; }}
</style></head>
<body>
<h1>Audit {report.lane_id} / {report.run_id}</h1>
<p>Overall: <strong class="{report.overall.lower()}">{report.overall}</strong></p>
{skip_note}
{regime_section}
<table><tr><th>ID</th><th>Status</th><th>Detail</th></tr>{rows}</table>
</body></html>"""
