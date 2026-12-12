# Trade Dashboard UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port quant-engine trading dashboard UX (看盘 / 看分 / 模拟交易) into `ck-web` as read-only APIs + UI, without embedding trading logic.

**Architecture:** `ck-web` reads runtime snapshots only (`runtime/market/quotes.json`, `runtime/sim/{id}/account.json`, `runtime/scores/{id}.parquet`). No imports of `ck_research`, `ck_data.ingest`, or `ck_market`. UI adapts `quant_engine/web/templates/dashboard.html` layout; APIs are thinner than old `server.py` (~1700 lines). WebSocket polls snapshots every 3s for live feel — no trade execution in Web.

**Tech Stack:** FastAPI, Jinja-less inline HTML+JS (match existing ck-web templates), ECharts CDN, pandas (parquet read only in route handlers).

**Branch:** `feature/s11-trade-ui` from `develop`; merge to `main` after `bash scripts/ci.sh` + acceptance.

---

## File map

| File | Responsibility |
|------|----------------|
| `packages/ck-web/src/ck_web/routes/market.py` | `GET /api/market/quotes` |
| `packages/ck-web/src/ck_web/routes/sim_detail.py` | account detail, positions, trades, watchlist, scores |
| `packages/ck-web/src/ck_web/routes/ws.py` | `WebSocket /ws` snapshot broadcast |
| `packages/ck-web/src/ck_web/app.py` | register routers, `/trade` page route |
| `packages/ck-web/src/ck_web/templates/trade.html` | trading dashboard UI |
| `packages/ck-web/tests/test_market_routes.py` | market API tests |
| `packages/ck-web/tests/test_sim_detail_routes.py` | sim detail API tests |
| `packages/ck-web/tests/test_web_routes.py` | extend smoke tests |

---

### Task S11-T1: Market quotes read API

**Files:**
- Create: `packages/ck-web/src/ck_web/routes/market.py`
- Create: `packages/ck-web/tests/test_market_routes.py`
- Modify: `packages/ck-web/src/ck_web/app.py`

**Spec:** §16.4 — Web HTTP reads `quotes.json`; no outbound Tencent HTTP from Web.

- [ ] **Step 1: Write failing test**

```python
# packages/ck-web/tests/test_market_routes.py
import json
from pathlib import Path

from fastapi.testclient import TestClient

from ck_web.app import app


def test_market_quotes_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_RUNTIME_ROOT", str(tmp_path / "runtime"))
    client = TestClient(app)
    resp = client.get("/api/market/quotes")
    assert resp.status_code == 200
    data = resp.json()
    assert data["quotes"] == {}
    assert "updated_at" in data


def test_market_quotes_returns_payload(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    market_dir = runtime / "market"
    market_dir.mkdir(parents=True)
    payload = {
        "updated_at": "2026-06-14T10:00:00+00:00",
        "quotes": {
            "600519.SH": {
                "symbol": "600519.SH",
                "name": "贵州茅台",
                "price": 1500.0,
                "change_pct": 1.2,
            }
        },
    }
    (market_dir / "quotes.json").write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setenv("CK_RUNTIME_ROOT", str(runtime))
    client = TestClient(app)
    resp = client.get("/api/market/quotes")
    assert resp.status_code == 200
    data = resp.json()
    assert data["quotes"]["600519.SH"]["price"] == 1500.0
```

- [ ] **Step 2: Run test — expect FAIL**

Run: `uv run pytest packages/ck-web/tests/test_market_routes.py -v`

- [ ] **Step 3: Implement**

```python
# packages/ck-web/src/ck_web/routes/market.py
from __future__ import annotations

import json

from ck_contracts.paths import resolve_local_path
from fastapi import APIRouter

router = APIRouter(prefix="/api/market", tags=["market"])


@router.get("/quotes")
def get_quotes() -> dict:
    path = resolve_local_path("market", "quotes.json")
    if not path.exists():
        return {"updated_at": None, "quotes": {}}
    return json.loads(path.read_text(encoding="utf-8"))
```

Register in `app.py`: `from ck_web.routes.market import router as market_router` + `app.include_router(market_router)`.

- [ ] **Step 4: Run test — expect PASS**

- [ ] **Step 5: Commit** `feat(web): add read-only market quotes API`

---

### Task S11-T2: Sim detail APIs (account, positions, trades, watchlist)

**Files:**
- Create: `packages/ck-web/src/ck_web/routes/sim_detail.py`
- Create: `packages/ck-web/tests/test_sim_detail_routes.py`
- Modify: `packages/ck-web/src/ck_web/app.py`

**Spec:** §16.10 SA6 — sim disclaimer on display; Web reads `account.json` + account yaml symbols for watchlist.

- [ ] **Step 1: Write failing tests** covering:
  - `GET /api/sim/accounts/{id}/detail` — cash, initial_capital, position_count, disclaimer
  - `GET /api/sim/accounts/{id}/positions` — merges account positions with quotes.json prices
  - `GET /api/sim/accounts/{id}/trades` — reads trades.json
  - `GET /api/sim/accounts/{id}/watchlist` — symbols from account yaml + quote + latest score

Use `tmp_path` + `monkeypatch.setenv("CK_RUNTIME_ROOT")` and write minimal `config/sim/accounts/test_acct.yaml`.

- [ ] **Step 2: Run tests — expect FAIL**

- [ ] **Step 3: Implement `sim_detail.py`**

Key logic:
- Load account config via existing `load_yaml` pattern from `app.py`
- Load `account.json` from `resolve_local_path("sim", account_id, "account.json")`
- Load quotes from `resolve_local_path("market", "quotes.json")`
- Positions: compute `market_value`, `pnl`, `pnl_pct` from quote price or avg_cost fallback
- Watchlist: iterate `cfg["symbols"]`, attach quote fields + score from latest parquet row if exists
- Return 404 if account yaml missing

- [ ] **Step 4: Run tests — expect PASS**

- [ ] **Step 5: Commit** `feat(web): sim account detail and watchlist APIs`

---

### Task S11-T3: Scores read API

**Files:**
- Modify: `packages/ck-web/src/ck_web/routes/sim_detail.py`
- Modify: `packages/ck-web/tests/test_sim_detail_routes.py`

- [ ] **Step 1: Write failing tests** for:
  - `GET /api/sim/accounts/{id}/scores?symbol=600519.SH&start=&end=` — filter parquet
  - `GET /api/sim/accounts/{id}/scores/top` — latest date top-N by score
  - `GET /api/sim/accounts/{id}/scores/changes` — symbols where |delta| >= 5 vs prior date

- [ ] **Step 2: Run tests — expect FAIL**

- [ ] **Step 3: Implement** — read `resolve_local_path("scores", f"{account_id}.parquet")` with pandas; JSON-safe records (`date` as str).

- [ ] **Step 4: Run tests — expect PASS**

- [ ] **Step 5: Commit** `feat(web): sim scores read API`

---

### Task S11-T4: Trade dashboard UI

**Files:**
- Create: `packages/ck-web/src/ck_web/templates/trade.html`
- Modify: `packages/ck-web/src/ck_web/templates/dashboard.html` — add nav link to `/trade`
- Modify: `packages/ck-web/src/ck_web/templates/sim.html` — link to `/trade`, keep disclaimer table
- Modify: `packages/ck-web/src/ck_web/app.py` — `GET /trade` route
- Modify: `packages/ck-web/tests/test_web_routes.py`

**Reference:** `quant_engine/web/templates/dashboard.html` (visual patterns only).

UI sections (single page `/trade`):
1. Header — market status from quotes `updated_at`, account selector dropdown
2. Summary cards — total asset, position count, cash, disclaimer snippet
3. Positions table — `/api/sim/accounts/{id}/positions`
4. Watchlist (看盘) — `/api/sim/accounts/{id}/watchlist` grouped flat table with price/change/score
5. Scores panel (看分) — symbol input + date range + canvas chart from scores API
6. Trade history — `/api/sim/accounts/{id}/trades`
7. Nav links: Dashboard · Research · Compare · Sim

Style: reuse quant CSS variables (`--bg`, `--surface`, `--accent`, etc.) inline in template.

- [ ] **Step 1: Write failing test**

```python
def test_trade_page_loads():
    client = TestClient(app)
    resp = client.get("/trade")
    assert resp.status_code == 200
    assert "交易仪表盘" in resp.text
    assert "监控池" in resp.text
```

- [ ] **Step 2: Run test — expect FAIL**

- [ ] **Step 3: Implement trade.html + route**

- [ ] **Step 4: Run test — expect PASS**

- [ ] **Step 5: Commit** `feat(web): trade dashboard UI (看盘/看分/模拟交易)`

---

### Task S11-T5: WebSocket live snapshot + CI gate

**Files:**
- Create: `packages/ck-web/src/ck_web/routes/ws.py`
- Modify: `packages/ck-web/src/ck_web/app.py`
- Modify: `packages/ck-web/src/ck_web/templates/trade.html`
- Create: `packages/ck-web/tests/test_ws.py`

- [ ] **Step 1: Write failing test** — WebSocket connects, receives JSON with keys `quotes`, `account_id`, `positions_count` within timeout.

- [ ] **Step 2: Implement** — `WebSocket /ws?account_id=trend_main`; every 3s push merged snapshot from read-only helpers (no asyncio trading loops).

- [ ] **Step 3: Wire trade.html** — WebSocket reconnect like quant dashboard; fallback to 5s HTTP poll.

- [ ] **Step 4: Run full CI**

Run: `bash scripts/ci.sh` — must pass (118+ tests).

- [ ] **Step 5: Update TASK-LEDGER + PROJECT.md changelog**

- [ ] **Step 6: Commit** `feat(web): WebSocket snapshot push for trade dashboard`

---

## Acceptance checklist

- [ ] Web import tree still has no `ck_research` / `ck_data.ingest` / `ck_market` (contract tests pass)
- [ ] `/trade` shows positions, watchlist, scores chart, trade history
- [ ] All new APIs are read-only (no POST trade endpoints)
- [ ] `bash scripts/ci.sh` green
- [ ] Merge `feature/s11-trade-ui` → `develop` → `main` after user acceptance
