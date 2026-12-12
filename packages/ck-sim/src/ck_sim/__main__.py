"""ck-sim CLI."""
from __future__ import annotations

import click
from pathlib import Path

from ck_sim.engine import SimEngine
from ck_sim.ic_report import write_ic_report
from ck_sim.score import build_scores, write_scores
from ck_sim.session import run_session
from ck_sim.supervisor import list_accounts, run_supervisor


@click.group()
def main() -> None:
    """Paper trading simulation."""


@main.command("run")
@click.option("--account", required=True)
def run_cmd(account: str) -> None:
    raise SystemExit(SimEngine.from_account(account).run_once())


@main.command("score-batch")
@click.option("--account", default=None)
@click.option("--all", "run_all", is_flag=True)
def score_batch_cmd(account: str | None, run_all: bool) -> None:
    from ck_sim.score_batch import run_score_batch

    if run_all:
        targets = list_accounts()
    elif account:
        targets = [account]
    else:
        raise SystemExit("specify --account ID or --all")
    for acct in targets:
        path = run_score_batch(acct)
        click.echo(str(path))


@main.command("score")
@click.option("--account", required=True)
@click.option("--start", default="2024-01-01")
@click.option("--end", default="2024-06-30")
def score_cmd(account: str, start: str, end: str) -> None:
    engine = SimEngine.from_account(account)
    symbols = list(engine.config.get("symbols", ["600519.SH"]))
    factors = list(engine.config.get("factors", ["momentum_20"]))
    scores = build_scores(
        account,
        symbols=symbols,
        start=start,
        end=end,
        factors=factors,
        combo_id=engine.config.get("combo_id", "sim"),
    )
    path = write_scores(account, scores)
    click.echo(str(path))


@main.command("ic-report")
@click.option("--account", required=True)
def ic_report_cmd(account: str) -> None:
    path = write_ic_report(account)
    click.echo(str(path))


@main.command("supervisor")
def supervisor_cmd() -> None:
    raise SystemExit(run_supervisor())


@main.command("session")
@click.option("--config", "config_path", default=None, type=click.Path(path_type=Path))
@click.option("--once", is_flag=True)
def session_cmd(config_path: Path | None, once: bool) -> None:
    raise SystemExit(run_session(once=once, config_path=config_path))


@main.command("list-accounts")
def list_accounts_cmd() -> None:
    for account_id in list_accounts():
        click.echo(account_id)


if __name__ == "__main__":
    main()
