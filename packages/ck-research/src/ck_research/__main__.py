"""ck-research CLI."""
from __future__ import annotations

from pathlib import Path

import click

from ck_contracts.config_loader import load_repo_dotenv

from ck_research.analyze.ic import analyze_ic
from ck_research.analyze.marginal import analyze_marginal
from ck_research.analyze.regime_ic import analyze_regime_ic
from ck_research.llm.advise import run_llm_advise
from ck_research.deep_dive import run_deep_dive, run_deep_dive_batch
from ck_research.enrich import enrich_run
from ck_research.materialize import run_materialize
from ck_research.promote import export_combo_snapshot
from ck_research.runner import run_e2e_final, run_grid_baseline, run_oos


load_repo_dotenv()


@click.group()
def main() -> None:
    """Research lane runner — grid, OOS, and validation handoff."""


@main.group("promote")
def promote_group() -> None:
    """Promotion helpers."""


@promote_group.command("export")
@click.option("--lane", required=True)
@click.option("--combo-id", required=True)
@click.option("--run-id", required=True)
@click.option("--account", required=True)
@click.option("--audit-report", required=True, type=click.Path(exists=True, path_type=Path))
@click.option("--dry-run", is_flag=True, default=False)
def promote_export(
    lane: str,
    combo_id: str,
    run_id: str,
    account: str,
    audit_report: Path,
    dry_run: bool,
) -> None:
    """Export a validated combo snapshot to sim account yaml."""
    code = export_combo_snapshot(
        lane_id=lane,
        combo_id=combo_id,
        run_id=run_id,
        account_id=account,
        audit_report_path=audit_report,
        dry_run=dry_run,
    )
    raise SystemExit(code)


@main.command("materialize")
@click.option("--lane", required=True)
@click.option("--factors", default="auto", help="Comma-separated names or 'auto' for lane pool")
@click.option("--start", required=True)
@click.option("--end", required=True)
@click.option("--refresh-factors", is_flag=True, default=False)
@click.option("--warehouse-snapshot-id", default=None)
def materialize_cmd(
    lane: str,
    factors: str,
    start: str,
    end: str,
    refresh_factors: bool,
    warehouse_snapshot_id: str | None,
) -> None:
    """Precompute lane factor matrix to SSD cache (R-08)."""
    raise SystemExit(
        run_materialize(
            lane,
            factors=factors,
            start=start,
            end=end,
            refresh_factors=refresh_factors,
            warehouse_snapshot_id_override=warehouse_snapshot_id,
        )
    )


@main.command("run")
@click.option("--lane", required=True)
@click.option(
    "--mode",
    default="grid_baseline",
    type=click.Choice(["grid_baseline", "e2e_final"]),
)
@click.option("--workers", default=None, type=int, help="Parallel combo workers (default from config)")
def run_lane(lane: str, mode: str, workers: int | None) -> None:
    """Run a research lane in the given mode."""
    if mode == "grid_baseline":
        raise SystemExit(run_grid_baseline(lane, workers=workers))
    if mode == "e2e_final":
        raise SystemExit(run_e2e_final(lane, workers=workers))
    raise click.ClickException(f"unsupported mode {mode!r}")


@main.command("oos")
@click.option("--lane", required=True)
def oos(lane: str) -> None:
    """Run out-of-sample evaluation for a lane."""
    raise SystemExit(run_oos(lane))


@main.command("deep-dive")
@click.option("--lane", required=True)
@click.option("--base-combo-id", required=True)
@click.option("--add-factor", default=None, help="Single factor to add")
@click.option(
    "--add-factors",
    default=None,
    help="Comma-separated factors to add, e.g. rsi_14,momentum_20",
)
def deep_dive(
    lane: str,
    base_combo_id: str,
    add_factor: str | None,
    add_factors: str | None,
) -> None:
    """Extend a base combo with one or more factors and evaluate."""
    if add_factors is not None:
        factors = [f.strip() for f in add_factors.split(",") if f.strip()]
        raise SystemExit(
            run_deep_dive_batch(lane, base_combo_id=base_combo_id, add_factors=factors)
        )
    if add_factor is not None:
        raise SystemExit(run_deep_dive(lane, base_combo_id=base_combo_id, add_factor=add_factor))
    raise click.ClickException("specify --add-factor or --add-factors")


@main.command("enrich-run")
@click.option("--lane", required=True)
@click.option("--run-id", required=True)
def enrich_run_cmd(lane: str, run_id: str) -> None:
    """Enrich an existing run with full-period and IS/OOS metrics."""
    raise SystemExit(enrich_run(lane, run_id))


@main.group("optimize")
def optimize_group() -> None:
    """Post-run optimizers (weight grid search)."""


@optimize_group.command("weights")
@click.option("--lane", required=True)
@click.option("--run-id", required=True)
@click.option("--combo-id", required=True)
@click.option("--step", default=0.1, type=float, show_default=True, help="Simplex grid step")
def optimize_weights_cmd(lane: str, run_id: str, combo_id: str, step: float) -> None:
    """Grid-search factor weights on IS Sharpe; write analysis JSON."""
    from ck_research.optimize.weights import analyze_optimize_weights

    raise SystemExit(analyze_optimize_weights(lane, run_id, combo_id, step=step))


@main.group("analyze")
def analyze_group() -> None:
    """Post-run analyzers (IC, marginal contribution)."""


@analyze_group.command("ic")
@click.option("--lane", required=True)
@click.option("--run-id", required=True)
@click.option("--combo-id", required=True)
def analyze_ic_cmd(lane: str, run_id: str, combo_id: str) -> None:
    """Compute lightweight IC for a combo."""
    raise SystemExit(analyze_ic(lane, run_id, combo_id))


@analyze_group.command("regime-ic")
@click.option("--lane", required=True)
@click.option("--run-id", required=True)
@click.option("--combo-id", required=True)
@click.option("--regime-set", default=None, help="Override regime set from lane config")
def analyze_regime_ic_cmd(
    lane: str,
    run_id: str,
    combo_id: str,
    regime_set: str | None,
) -> None:
    """Compute regime-conditioned IC for a trend-lane combo."""
    raise SystemExit(analyze_regime_ic(lane, run_id, combo_id, regime_set=regime_set))


@analyze_group.command("marginal")
@click.option("--lane", required=True)
@click.option("--run-id", required=True)
@click.option("--combo-id", required=True)
def analyze_marginal_cmd(lane: str, run_id: str, combo_id: str) -> None:
    """Compute leave-one-out marginal Sharpe contribution."""
    raise SystemExit(analyze_marginal(lane, run_id, combo_id))


@analyze_group.command("alphalens")
@click.option("--lane", required=True)
@click.option("--run-id", required=True)
@click.option("--combo-id", required=True)
def analyze_alphalens_cmd(lane: str, run_id: str, combo_id: str) -> None:
    """Full Alphalens tearsheet — deferred to RUI-5 (spec §5.3)."""
    del lane, run_id, combo_id
    click.echo("Not implemented — see spec §5.3", err=True)
    raise SystemExit(2)


@main.group("llm")
def llm_group() -> None:
    """LLM advisors for combo suggestions."""


@llm_group.command("advise")
@click.option("--lane", required=True)
@click.option("--run-id", required=True)
@click.option("--combo-id", required=True)
@click.option(
    "--output-id",
    default=None,
    help="Output filename stem (default combo_id; jobs pass job_id)",
)
def llm_advise_cmd(lane: str, run_id: str, combo_id: str, output_id: str | None) -> None:
    """Gather combo context and write DeepSeek advise JSON."""
    raise SystemExit(
        run_llm_advise(lane, run_id, combo_id, output_id=output_id)
    )


if __name__ == "__main__":
    main()
