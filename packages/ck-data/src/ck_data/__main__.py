"""ck-data CLI."""
from __future__ import annotations

from pathlib import Path

import click

from ck_data.backfill import default_config_path as default_backfill_config
from ck_data.backfill import run_backfill
from ck_data.ingest import default_config_path as default_ingest_config
from ck_data.ingest import run_ingest
from ck_data.migrate import DEFAULT_QUANT_ENGINE_ROOT, run_migrate
from ck_data.sources.registry import get_source, list_sources
from ck_data.status import run_status
from ck_data.valuation_backfill import run_valuation_backfill


@click.group()
def main() -> None:
    """Ingest, backfill, and warehouse maintenance."""


@main.group()
def source() -> None:
    """DataSource plugin commands."""


@source.command("list")
def source_list() -> None:
    """Print registered sources and supported domains."""
    for row in list_sources():
        domains = ", ".join(row["domains"])
        click.echo(f"{row['name']}: domains=[{domains}]")


@source.command("doctor")
@click.option("--source", "source_name", required=True, help="Registry key")
def source_doctor(source_name: str) -> None:
    """Check connectivity for a data source."""
    try:
        src = get_source(source_name)
    except KeyError as exc:
        raise click.ClickException(str(exc)) from exc
    try:
        ok, message = src.doctor()
    finally:
        src.close()
    if not ok:
        raise click.ClickException(message)
    click.echo(f"{source_name}: {message}")


@main.command()
@click.option("--config", "config_path", type=click.Path(path_type=Path), default=None)
@click.option("--mode", type=click.Choice(["incremental", "full"]), default=None)
@click.option("--yes", is_flag=True, help="Confirm destructive full ingest")
@click.option("--catch-up-only", is_flag=True)
def ingest(config_path: Path | None, mode: str | None, yes: bool, catch_up_only: bool) -> None:
    """Run nightly incremental ingest."""
    path = config_path or default_ingest_config()
    code = run_ingest(path, mode=mode, yes=yes, catch_up_only=catch_up_only)
    raise SystemExit(code)


@main.command()
@click.option("--source", default="baostock")
@click.option("--domain", default="daily")
@click.option("--start", required=True)
@click.option("--end", default=None, help="End date (defaults to today for valuation)")
@click.option("--symbols", multiple=True)
@click.option("--symbols-file", type=click.Path(path_type=Path), default=None)
@click.option("--config", "config_path", type=click.Path(path_type=Path), default=None)
@click.option("--resume", is_flag=True, help="Resume valuation backfill progress")
@click.option("--force", is_flag=True, help="Refetch all symbols (valuation only)")
@click.option("--limit", type=int, default=0, help="Max symbols (valuation only)")
def backfill(
    source: str,
    domain: str,
    start: str,
    end: str | None,
    symbols: tuple[str, ...],
    symbols_file: Path | None,
    config_path: Path | None,
    resume: bool,
    force: bool,
    limit: int,
) -> None:
    """Backfill a date range for a domain."""
    if domain == "valuation":
        code = run_valuation_backfill(
            start=start,
            end=end,
            resume=resume,
            force=force,
            limit=limit,
        )
        raise SystemExit(code)
    if end is None:
        raise click.ClickException("--end is required for non-valuation backfill")
    code = run_backfill(
        source=source,
        domain=domain,
        start=start,
        end=end,
        symbols=list(symbols),
        symbols_file=symbols_file,
        config_path=config_path or default_backfill_config(),
    )
    raise SystemExit(code)


@main.command()
@click.option("--json", "json_output", is_flag=True)
def status(json_output: bool) -> None:
    """Show warehouse freshness and row counts."""
    raise SystemExit(run_status(json_output=json_output))


@main.command("migrate")
@click.option(
    "--from-quant-engine",
    "quant_engine_root",
    type=click.Path(path_type=Path),
    default=DEFAULT_QUANT_ENGINE_ROOT,
    show_default=True,
)
@click.option(
    "--from-archive",
    "archive_root",
    type=click.Path(path_type=Path),
    default=None,
    help="Source archive root (daily_pre2020)",
)
@click.option(
    "--domains",
    default="daily,valuation,archive",
    show_default=True,
    help="Comma-separated domains to migrate",
)
@click.option("--dry-run", is_flag=True, help="Plan only; do not copy files")
@click.option("--yes", is_flag=True, help="Confirm actual file copy")
@click.option("--resume", is_flag=True, help="Skip dest files with matching size")
def migrate(
    quant_engine_root: Path,
    archive_root: Path | None,
    domains: str,
    dry_run: bool,
    yes: bool,
    resume: bool,
) -> None:
    """Copy warehouse partitions from quant-engine (read-only)."""
    domain_list = [part.strip() for part in domains.split(",") if part.strip()]
    code = run_migrate(
        quant_engine_root=quant_engine_root,
        archive_root=archive_root,
        domains=domain_list,
        dry_run=dry_run,
        yes=yes,
        resume=resume,
    )
    raise SystemExit(code)


if __name__ == "__main__":
    main()
