"""Thin FastAPI app — no ck-research / ck-data ingest imports."""
from __future__ import annotations

import json
import os
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

from ck_contracts.config_loader import load_repo_dotenv, load_yaml
from ck_contracts.paths import StoragePaths, resolve_local_path
from ck_web.routes.market import router as market_router
from ck_web.routes.research import router as research_router
from ck_web.routes.sim_detail import router as sim_detail_router
from ck_web.routes.versions import router as versions_router
from ck_web.routes.ws import router as ws_router
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

load_repo_dotenv()


def _project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def _web_lock_path() -> Path:
    return resolve_local_path("web", "web.lock")


def _ensure_web_lock() -> None:
    path = _web_lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return
    path.write_text(str(os.getpid()), encoding="utf-8")


def _spawn_logd_once() -> None:
    root = _project_root()
    try:
        subprocess.Popen(
            [str(root / ".venv" / "bin" / "python"), "-m", "ck_logd", "serve", "--once"],
            cwd=str(root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _ensure_web_lock()
    _spawn_logd_once()
    yield
    lock = _web_lock_path()
    if lock.exists():
        lock.unlink(missing_ok=True)


app = FastAPI(title="ck-platform", lifespan=lifespan)
app.include_router(market_router)
app.include_router(research_router)
app.include_router(sim_detail_router)
app.include_router(versions_router)
app.include_router(ws_router)


@app.get("/api/health")
def health() -> dict:
    paths = StoragePaths.from_env()
    refresh_path = resolve_local_path("ingest", "last_refresh.json")
    quotes_path = resolve_local_path("market", "quotes.json")
    payload = {"status": "ok"}
    if refresh_path.exists():
        payload["last_refresh"] = json.loads(refresh_path.read_text(encoding="utf-8"))
    if quotes_path.exists():
        payload["quotes_mtime"] = quotes_path.stat().st_mtime
    manifest_path = paths.warehouse_root / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        payload["warehouse_snapshot_id"] = manifest.get("warehouse_snapshot_id")
    return payload


@app.get("/api/sim/accounts/{account_id}/ic-report")
def sim_ic_report(account_id: str) -> dict:
    path = resolve_local_path("sim", account_id, "ic_report.json")
    if not path.exists():
        return {"account_id": account_id, "weeks": [], "status": "missing"}
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/sim/accounts")
def sim_accounts() -> dict:
    accounts_dir = _project_root() / "config" / "sim" / "accounts"
    accounts = []
    defaults = load_yaml(_project_root() / "config" / "sim" / "defaults.yaml")
    for path in sorted(accounts_dir.glob("*.yaml")):
        cfg = {**defaults, **load_yaml(path)}
        account_id = path.stem
        state_path = resolve_local_path("sim", account_id, "account.json")
        state = {}
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
        accounts.append({
            "account_id": account_id,
            "lane_id": cfg.get("lane_id"),
            "cash": state.get("cash"),
            "positions": len(state.get("positions", {})),
            "disclaimer": cfg.get("accuracy", {}).get("disclaimer", defaults.get("accuracy", {}).get("disclaimer", "")),
        })
    return {"accounts": accounts}


@app.get("/api/logs/tail")
def logs_tail(service: str = "research", lines: int = 50) -> dict:
    paths = StoragePaths.from_env()
    log_dir = paths.logs_root / service
    if not log_dir.exists():
        return {"lines": []}
    files = sorted(log_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return {"lines": []}
    content = files[0].read_text(encoding="utf-8", errors="replace").splitlines()
    return {"file": str(files[0]), "lines": content[-lines:]}


@app.get("/", response_class=HTMLResponse)
def dashboard() -> HTMLResponse:
    template = _project_root() / "packages" / "ck-web" / "src" / "ck_web" / "templates" / "dashboard.html"
    if not template.exists():
        return HTMLResponse("<h1>ck-platform</h1><p>dashboard template missing</p>")
    return HTMLResponse(template.read_text(encoding="utf-8"))


@app.get("/trade", response_class=HTMLResponse)
def trade_page() -> HTMLResponse:
    template = _project_root() / "packages" / "ck-web" / "src" / "ck_web" / "templates" / "trade.html"
    if not template.exists():
        return HTMLResponse("<h1>Trade dashboard missing</h1>")
    return HTMLResponse(template.read_text(encoding="utf-8"))


@app.get("/sim", response_class=HTMLResponse)
def sim_page() -> HTMLResponse:
    template = _project_root() / "packages" / "ck-web" / "src" / "ck_web" / "templates" / "sim.html"
    defaults = load_yaml(_project_root() / "config" / "sim" / "defaults.yaml")
    disclaimer = defaults.get("accuracy", {}).get("disclaimer", "")
    html = template.read_text(encoding="utf-8") if template.exists() else "<h1>Sim</h1>"
    html = html.replace("{{ disclaimer }}", disclaimer)
    return HTMLResponse(html)


@app.get("/research", response_class=HTMLResponse)
def research_page() -> HTMLResponse:
    template = _project_root() / "packages" / "ck-web" / "src" / "ck_web" / "templates" / "research.html"
    if not template.exists():
        return HTMLResponse("<h1>Research</h1>")
    return HTMLResponse(template.read_text(encoding="utf-8"))


@app.get("/compare", response_class=HTMLResponse)
def compare_page() -> HTMLResponse:
    template = _project_root() / "packages" / "ck-web" / "src" / "ck_web" / "templates" / "compare.html"
    if not template.exists():
        return HTMLResponse("<h1>Run Compare</h1>")
    return HTMLResponse(template.read_text(encoding="utf-8"))
