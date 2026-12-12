"""Research lane/run/combo read-only HTTP routes."""
from __future__ import annotations

import json
import subprocess

from ck_contracts.paths import resolve_local_path
from ck_web import job_runner
from ck_web.research_readers import (
    list_runs as reader_list_runs,
    load_combo_detail,
    load_combos,
    load_equity_curve,
    load_ic_analysis,
    load_llm_advise,
    load_regime_ic_analysis,
    load_run_detail,
    load_weights_analysis,
    project_root,
    top_combos_for_run,
)
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api/research", tags=["research"])


def _parse_job_request(body: dict) -> tuple[str, dict]:
    job_type = body.get("type")
    lane_id = body.get("lane_id")
    run_id = body.get("run_id")
    combo_id = body.get("combo_id")

    if job_type == "enrich_run":
        if not lane_id or not run_id:
            raise HTTPException(status_code=422, detail="lane_id and run_id are required")
        return job_type, {"lane_id": lane_id, "run_id": run_id}

    if job_type in ("analyze_ic", "analyze_marginal", "analyze_regime_ic", "llm_advise", "weight_optimize"):
        if not lane_id or not run_id or not combo_id:
            raise HTTPException(
                status_code=422,
                detail="lane_id, run_id, and combo_id are required",
            )
        return job_type, {
            "lane_id": lane_id,
            "run_id": run_id,
            "combo_id": combo_id,
        }

    if job_type == "deep_dive_batch":
        base_combo_id = body.get("base_combo_id")
        add_factors = body.get("add_factors")
        if not lane_id or not base_combo_id or not add_factors:
            raise HTTPException(
                status_code=422,
                detail="lane_id, base_combo_id, and add_factors are required",
            )
        return job_type, {
            "lane_id": lane_id,
            "base_combo_id": base_combo_id,
            "add_factors": add_factors,
        }

    raise HTTPException(status_code=400, detail=f"unsupported job type: {job_type!r}")


def _run_summary(lane_id: str, run_id: str) -> dict:
    from ck_web.research_readers import storage_paths

    paths = storage_paths()
    run_dir = paths.backtest_root / "lanes" / lane_id / "runs" / run_id
    if not run_dir.exists():
        raise HTTPException(status_code=404, detail="run not found")
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    summary = {
        "run_id": run_id,
        "lane_id": lane_id,
        "mode": manifest.get("mode"),
        "validation_status": manifest.get("validation_status"),
        "n_combos": manifest.get("n_combos"),
        "best_return": None,
        "trade_count": 0,
    }
    results_path = run_dir / "results.parquet"
    if results_path.exists():
        import pandas as pd

        results = pd.read_parquet(results_path)
        if not results.empty and "total_return" in results.columns:
            summary["best_return"] = round(float(results["total_return"].max()), 4)
    from ck_validate.run_loader import RunLoader

    try:
        ctx = RunLoader(lane_id, paths).load(run_id)
        summary["trade_count"] = len(ctx.all_trades())
    except FileNotFoundError:
        pass
    return summary


@router.get("/lanes")
def list_lanes() -> dict:
    lanes_dir = project_root() / "config" / "research" / "lanes"
    lanes = sorted(p.name for p in lanes_dir.iterdir() if p.is_dir())
    return {"lanes": lanes}


@router.get("/lanes/{lane_id}/pending-validation")
def pending_validation(lane_id: str) -> dict:
    path = resolve_local_path("research", "lanes", lane_id, "pending_validation.json")
    if not path.exists():
        return {"runs": []}
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/lanes/{lane_id}/runs")
def list_runs(lane_id: str) -> dict:
    return {"runs": reader_list_runs(lane_id)}


def _compare_run_payload(lane_id: str, run_id: str) -> dict:
    summary = _run_summary(lane_id, run_id)
    summary["top_combos"] = top_combos_for_run(lane_id, run_id, limit=5)
    return summary


@router.get("/lanes/{lane_id}/runs/compare")
def compare_runs(lane_id: str, run_a: str, run_b: str) -> dict:
    a = _compare_run_payload(lane_id, run_a)
    b = _compare_run_payload(lane_id, run_b)
    delta = {}
    for key in ("best_return", "trade_count", "n_combos"):
        va, vb = a.get(key), b.get(key)
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            delta[key] = round(float(vb) - float(va), 4)
    return {"run_a": a, "run_b": b, "delta": delta}


@router.get("/lanes/{lane_id}/compare")
def compare_runs_legacy(lane_id: str, run_a: str, run_b: str) -> dict:
    return compare_runs(lane_id, run_a, run_b)


@router.get("/lanes/{lane_id}/runs/{run_id}")
def run_detail(lane_id: str, run_id: str) -> dict:
    try:
        return load_run_detail(lane_id, run_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lanes/{lane_id}/runs/{run_id}/combos")
def run_combos(
    lane_id: str,
    run_id: str,
    sort: str = "oos_sharpe",
    order: str = "desc",
    offset: int = 0,
    limit: int = 100,
) -> dict:
    try:
        return load_combos(
            lane_id,
            run_id,
            sort=sort,
            order=order,
            offset=offset,
            limit=limit,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lanes/{lane_id}/runs/{run_id}/combos/{combo_id}")
def combo_detail(lane_id: str, run_id: str, combo_id: str) -> dict:
    try:
        return load_combo_detail(lane_id, run_id, combo_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lanes/{lane_id}/runs/{run_id}/combos/{combo_id}/ic")
def combo_ic(lane_id: str, run_id: str, combo_id: str) -> dict:
    try:
        return load_ic_analysis(lane_id, run_id, combo_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lanes/{lane_id}/runs/{run_id}/combos/{combo_id}/regime-ic")
def combo_regime_ic(lane_id: str, run_id: str, combo_id: str) -> dict:
    try:
        return load_regime_ic_analysis(lane_id, run_id, combo_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lanes/{lane_id}/runs/{run_id}/combos/{combo_id}/llm-advise")
def combo_llm_advise(lane_id: str, run_id: str, combo_id: str) -> dict:
    try:
        return load_llm_advise(lane_id, run_id, combo_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lanes/{lane_id}/runs/{run_id}/combos/{combo_id}/equity")
def combo_equity(lane_id: str, run_id: str, combo_id: str) -> dict:
    try:
        return load_equity_curve(lane_id, run_id, combo_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lanes/{lane_id}/runs/{run_id}/combos/{combo_id}/weights")
def combo_weights(lane_id: str, run_id: str, combo_id: str) -> dict:
    try:
        return load_weights_analysis(lane_id, run_id, combo_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/lanes/{lane_id}/runs/{run_id}/summary")
def run_summary(lane_id: str, run_id: str) -> dict:
    return _run_summary(lane_id, run_id)


@router.post("/jobs")
def create_research_job(body: dict) -> dict:
    job_type, params = _parse_job_request(body)
    job = job_runner.create_job(job_type, params)
    job_runner.start_job(job)
    return job


@router.get("/jobs/{job_id}")
def get_research_job(job_id: str) -> dict:
    job = job_runner.read_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@router.post("/lanes/{lane_id}/runs/{run_id}/audit")
def trigger_audit(lane_id: str, run_id: str) -> JSONResponse:
    root = project_root()
    python = root / ".venv" / "bin" / "python"
    cmd = [str(python), "-m", "ck_validate", "audit", "--lane", lane_id, "--run-id", run_id]
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True)
    if proc.returncode != 0 and not proc.stdout.strip():
        raise HTTPException(status_code=500, detail=proc.stderr or "audit failed")
    try:
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        payload = {"stdout": proc.stdout, "stderr": proc.stderr, "code": proc.returncode}
    return JSONResponse(payload, status_code=200 if proc.returncode == 0 else 422)
