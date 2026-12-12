"""ck-validate CLI."""
from __future__ import annotations

import json

import click

from ck_validate.runner import audit_pending, audit_run
from ck_validate.reconcile import reconcile_week, write_reconcile_report


@click.group()
def main() -> None:
    """Post-run audit and promotion gates."""


@main.command("audit")
@click.option("--lane", required=True)
@click.option("--run-id", default=None)
@click.option("--pending", is_flag=True, help="Audit all pending runs for lane")
def audit(lane: str, run_id: str | None, pending: bool) -> None:
    if pending:
        reports = audit_pending(lane)
        for report in reports:
            click.echo(json.dumps(report.to_dict(), ensure_ascii=False))
        raise SystemExit(0 if all(r.overall == "PASS" for r in reports) else 1)
    if not run_id:
        raise click.ClickException("provide --run-id or --pending")
    report = audit_run(lane, run_id)
    click.echo(json.dumps(report.to_dict(), ensure_ascii=False))
    raise SystemExit(0 if report.overall == "PASS" else 1)


@main.command("reconcile")
@click.option("--lane", required=True)
@click.option("--account", required=True)
@click.option("--week", required=True, help="Any date within target ISO week (YYYY-MM-DD)")
@click.option("--run-id", default=None)
@click.option("--drift-threshold", default=0.25, type=float)
def reconcile(lane: str, account: str, week: str, run_id: str | None, drift_threshold: float) -> None:
    report = reconcile_week(
        lane,
        account,
        week=week,
        run_id=run_id,
        drift_threshold=drift_threshold,
    )
    path = write_reconcile_report(report)
    click.echo(json.dumps({**report.to_dict(), "report_path": str(path)}, ensure_ascii=False))
    raise SystemExit(0 if report.overall == "PASS" else 1)


if __name__ == "__main__":
    main()
