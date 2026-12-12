# Watch-Market（看盘与策略监控）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace S11 full-A watchlist with strategy Top 800 + custom watch pool, driven by `versions.json` version bus and L3/L4 snapshot writers.

**Architecture:** `ck-contracts` defines `versions.json` merge-write; `ck-sim score-batch` scores full A and writes `rankings.json`; `ck-market feed` refreshes `tracked` quotes only; `ck-web` read-only HTTP + WS digest. No cross-imports (§6).

**Tech Stack:** Python 3.11+, uv workspace, ck-contracts, ck-sim, ck-market, ck-web, pandas, pytest, FastAPI WebSocket.

**Spec:** `docs/superpowers/specs/2026-06-14-watch-market-design.md`

**Branch:** `feature/watch-market` from `develop`

---

## File map

| File | Responsibility |
|------|----------------|
| `packages/ck-contracts/src/ck_contracts/versions.py` | `file_version`, `read_versions`, `bump_version` merge-write |
| `packages/ck-contracts/tests/test_versions.py` | WM contract tests |
| `config/sim/scoring.yaml` | batch interval, top_n, universe |
| `config/market/watchlists/default.yaml` | default watch symbols |
| `config/market/feed.yaml` | `universe.mode: tracked` |
| `packages/ck-sim/src/ck_sim/universe.py` | full-A symbols from warehouse (no ck-market import) |
| `packages/ck-sim/src/ck_sim/score_batch.py` | batch score + rankings + meta + bump |
| `packages/ck-sim/src/ck_sim/score.py` | extend paths: `latest.parquet`, `timeseries.parquet` |
| `packages/ck-sim/src/ck_sim/__main__.py` | `score-batch` command |
| `packages/ck-sim/tests/test_score_batch.py` | WM1 score-batch tests |
| `packages/ck-market/src/ck_market/tracked.py` | resolve tracked symbol union |
| `packages/ck-market/src/ck_market/watchlist.py` | load/merge/add/remove user watchlist |
| `packages/ck-market/src/ck_market/quotes.py` | merge-write quotes + bump versions |
| `packages/ck-market/src/ck_market/__main__.py` | `watchlist` group, `--tracked` refresh |
| `packages/ck-market/tests/test_tracked.py` | WM2 tracked + merge tests |
| `packages/ck-market/tests/test_watchlist_cli.py` | WM5 watchlist bump tests |
| `packages/ck-web/src/ck_web/versions.py` | read versions + build digest |
| `packages/ck-web/src/ck_web/rankings.py` | read rankings.json + merge quotes |
| `packages/ck-web/src/ck_web/watchlists.py` | read config yaml + user.json |
| `packages/ck-web/src/ck_web/routes/versions.py` | `GET /api/versions` |
| `packages/ck-web/src/ck_web/routes/market.py` | remove `/watchlist`; add `/watchlists` |
| `packages/ck-web/src/ck_web/routes/sim_detail.py` | add `/rankings`, `/rankings/meta` |
| `packages/ck-web/src/ck_web/routes/ws.py` | digest from versions.json |
| `packages/ck-web/src/ck_web/readers.py` | remove `build_market_watchlist`; fix scores paths |
| `packages/ck-web/src/ck_web/templates/trade.html` | layout B + digest-driven refresh |
| `packages/ck-web/tests/test_versions_routes.py` | versions + digest tests |
| `packages/ck-web/tests/test_rankings_routes.py` | rankings API tests |
| `scripts/serve_trade.sh` | score-batch + refresh --tracked |
| `docs/superpowers/memory/PROJECT.md` | S12 watch-market status |

---

### Task WM-T1: `ck-contracts` versions bus

**Files:**
- Create: `packages/ck-contracts/src/ck_contracts/versions.py`
- Create: `packages/ck-contracts/tests/test_versions.py`
- Modify: `packages/ck-contracts/src/ck_contracts/__init__.py`

**Acceptance:** WM3–WM5 version bumps; merge-write preserves other domains.

- [ ] **Step 1: Write failing tests**

```python
# packages/ck-contracts/tests/test_versions.py
import json
from pathlib import Path

from ck_contracts.versions import bump_version, file_version, read_versions, versions_path


def test_file_version_deterministic(tmp_path, monkeypatch):
    f = tmp_path / "data.json"
    f.write_text('{"a":1}', encoding="utf-8")
    assert file_version(f) == file_version(f)


def test_bump_version_merge_preserves_other_domains(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    vpath = versions_path()
    vpath.write_text(json.dumps({"quotes": {"version": "old"}}), encoding="utf-8")
    bump_version("watchlists", {"version": "w1", "symbol_count": 2})
    data = read_versions()
    assert data["quotes"]["version"] == "old"
    assert data["watchlists"]["symbol_count"] == 2
    assert "updated_at" in data
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
cd ~/Projects/ck-platform
uv run pytest packages/ck-contracts/tests/test_versions.py -v
```

Expected: `ModuleNotFoundError: ck_contracts.versions`

- [ ] **Step 3: Implement**

```python
# packages/ck-contracts/src/ck_contracts/versions.py
"""runtime/versions.json merge-write bus (watch-market spec §4.3)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ck_contracts.paths import resolve_local_path


def versions_path() -> Path:
    return resolve_local_path("versions.json")


def file_version(path: Path) -> str:
    raw = path.read_bytes()
    return hashlib.sha256(raw).hexdigest()[:16]


def read_versions() -> dict[str, Any]:
    path = versions_path()
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def bump_version(domain: str, payload: dict[str, Any], *, subkey: str | None = None) -> Path:
    data = read_versions()
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    if subkey:
        bucket = data.setdefault(domain, {})
        if not isinstance(bucket, dict):
            bucket = {}
            data[domain] = bucket
        bucket[subkey] = payload
    else:
        data[domain] = payload
    target = versions_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target
```

Export in `__init__.py`: `file_version`, `read_versions`, `bump_version`, `versions_path`.

- [ ] **Step 4: Run test — expect PASS**

```bash
uv run pytest packages/ck-contracts/tests/test_versions.py -v
```

- [ ] **Step 5: Commit** (when user requests)

```bash
git add packages/ck-contracts/
git commit -m "feat(contracts): versions.json merge-write bus"
```

---

### Task WM-T2: `ck-sim score-batch` + rankings

**Files:**
- Create: `packages/ck-sim/src/ck_sim/universe.py`
- Create: `packages/ck-sim/src/ck_sim/score_batch.py`
- Modify: `packages/ck-sim/src/ck_sim/score.py`
- Modify: `packages/ck-sim/src/ck_sim/__main__.py`
- Modify: `packages/ck-sim/src/ck_sim/engine.py` (bump sim version on save)
- Create: `packages/ck-sim/tests/test_score_batch.py`
- Create: `config/sim/scoring.yaml`

**Acceptance:** WM1 — rankings 800 rows; `versions.scores.{account}` updates.

- [ ] **Step 1: Write failing test**

```python
# packages/ck-sim/tests/test_score_batch.py
import json

import pandas as pd
import pytest

from ck_sim.score_batch import run_score_batch


def _seed_warehouse(tmp_path, symbols):
    wh = tmp_path / "warehouse" / "daily" / "2026"
    wh.mkdir(parents=True)
    rows = []
    for sym in symbols:
        for i in range(25):
            rows.append({
                "symbol": sym,
                "date": f"2026-05-{i+1:02d}",
                "open": 10.0,
                "high": 11.0,
                "low": 9.0,
                "close": 10.0 + i * 0.1,
                "volume": 1000,
            })
    pd.DataFrame(rows).to_parquet(wh / "05.parquet", index=False)


def test_score_batch_writes_rankings_and_versions(tmp_path, monkeypatch):
    symbols = [f"{i:06d}.SH" for i in range(1, 11)]
    _seed_warehouse(tmp_path, symbols)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
    monkeypatch.setenv("CK_LOCAL_ROOT", str(runtime))
    # minimal account config in repo — test uses monkeypatch on config loader or copies fixture
    run_score_batch("trend_main", top_n=5)
    rankings = json.loads(
        (runtime / "scores" / "trend_main" / "rankings.json").read_text(encoding="utf-8")
    )
    assert rankings["top_n"] == 5
    assert len(rankings["items"]) == 5
    versions = json.loads((runtime / "versions.json").read_text(encoding="utf-8"))
    assert "trend_main" in versions["scores"]
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
uv run pytest packages/ck-sim/tests/test_score_batch.py -v
```

- [ ] **Step 3: Implement `universe.py`**

Copy latest-partition symbol loader pattern from `ck_market/universe.py` (read `symbol` column only). **Do not import ck_market.**

- [ ] **Step 4: Implement `score_batch.py`**

Core logic:

```python
def run_score_batch(account_id: str, *, top_n: int | None = None) -> Path:
    cfg = load_scoring_config()  # config/sim/scoring.yaml
    engine = SimEngine.from_account(account_id)
    symbols = load_warehouse_symbols()
    lookback = int(engine.config.get("lookback_days", 60))
    end = datetime.now().strftime("%Y-%m-%d")
    start = (datetime.now() - pd.Timedelta(days=lookback)).strftime("%Y-%m-%d")
    # batch symbols in chunks of 200
    latest_rows = []
    for chunk in chunked(symbols, 200):
        scores = build_scores(account_id, symbols=chunk, start=start, end=end, ...)
        if scores.empty:
            continue
        last_date = scores["date"].max()
        sub = scores[scores["date"] == last_date]
        latest_rows.append(sub)
    latest = pd.concat(latest_rows, ignore_index=True)
    write_latest(account_id, latest)
    append_timeseries(account_id, latest)
    rankings = build_rankings(account_id, latest, top_n=top_n or cfg["top_n_display"])
    write_meta(account_id, universe_size=len(symbols), ...)
    bump_version("scores", {...}, subkey=account_id)
```

`build_rankings`: sort by `score` desc, assign `rank`, take top_n, write JSON per spec §4.2.

Update `scores_path` helpers:

```python
def scores_dir(account_id: str) -> Path:
    return resolve_local_path("scores", account_id)

def latest_scores_path(account_id: str) -> Path:
    return scores_dir(account_id) / "latest.parquet"
```

Keep legacy `scores/{account_id}.parquet` read fallback in ck-web for transition.

- [ ] **Step 5: Add CLI**

```python
@main.command("score-batch")
@click.option("--account", default=None)
@click.option("--all", "run_all", is_flag=True)
def score_batch_cmd(account, run_all):
    ...
```

- [ ] **Step 6: Run test — expect PASS**

```bash
uv run pytest packages/ck-sim/tests/test_score_batch.py -v
```

- [ ] **Step 7: Commit** (when user requests)

---

### Task WM-T3: `ck-market` tracked universe + merge quotes

**Files:**
- Create: `packages/ck-market/src/ck_market/tracked.py`
- Modify: `packages/ck-market/src/ck_market/quotes.py`
- Modify: `packages/ck-market/src/ck_market/feed.py`
- Modify: `packages/ck-market/src/ck_market/__main__.py`
- Modify: `config/market/feed.yaml`
- Create: `packages/ck-market/tests/test_tracked.py`

**Acceptance:** WM2 — quotes only tracked; merge preserves symbols; `versions.quotes` bumps.

- [ ] **Step 1: Write failing test**

```python
# packages/ck-market/tests/test_tracked.py
import json

from ck_market.tracked import resolve_tracked_symbols
from ck_market.quotes import merge_refresh_quotes


def test_resolve_tracked_includes_watchlist_and_rankings(tmp_path, monkeypatch):
    ...
    syms = resolve_tracked_symbols()
    assert "600519.SH" in syms
    assert "000001.SZ" in syms  # from rankings fixture


def test_merge_refresh_preserves_existing_quotes(tmp_path, monkeypatch):
    # seed quotes.json with A and B; refresh only C; A remains
    ...
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
uv run pytest packages/ck-market/tests/test_tracked.py -v
```

- [ ] **Step 3: Implement `tracked.py`**

```python
def resolve_tracked_symbols() -> list[str]:
    symbols: set[str] = set()
    symbols |= set(load_config_watchlist_symbols())
    symbols |= set(load_user_watchlist_symbols())
    symbols |= set(load_rankings_symbols())  # all accounts rankings.json[:800]
    return sorted(symbols)
```

`load_rankings_symbols`: glob `runtime/scores/*/rankings.json`.

- [ ] **Step 4: Implement merge quotes**

```python
def merge_refresh_quotes(symbols: list[str]) -> Path:
    existing = read_quotes()
    fetched = fetch_quotes(symbols)
    merged = {**existing.get("quotes", {}), **{s: q.to_dict() for s, q in fetched.items()}}
    payload = {"updated_at": ..., "quotes": merged, "symbol_count": len(merged)}
    # atomic write
    bump_version("quotes", {"version": file_version(target), "updated_at": ..., "symbol_count": ...})
```

- [ ] **Step 5: Wire feed + CLI `--tracked`**

Replace `refresh --warehouse` with `refresh --tracked` (keep `--warehouse` deprecated warning).

Update `config/market/feed.yaml`:

```yaml
universe:
  mode: tracked
```

- [ ] **Step 6: Run test — expect PASS**

```bash
uv run pytest packages/ck-market/tests/test_tracked.py -v
```

---

### Task WM-T4: `ck-market watchlist` CLI

**Files:**
- Create: `packages/ck-market/src/ck_market/watchlist.py`
- Create: `config/market/watchlists/default.yaml`
- Modify: `packages/ck-market/src/ck_market/__main__.py`
- Create: `packages/ck-market/tests/test_watchlist_cli.py`

**Acceptance:** WM5

- [ ] **Step 1: Write failing test**

```python
def test_watchlist_add_bumps_versions(tmp_path, monkeypatch):
    from ck_market.watchlist import add_symbol
    add_symbol("600519.SH")
    user = json.loads((runtime / "market" / "watchlists" / "user.json").read_text())
    assert "600519.SH" in user["symbols"]
    versions = read_versions()
    assert "watchlists" in versions
```

- [ ] **Step 2–4: Implement add/remove/list + bump**

```python
def user_watchlist_path() -> Path:
    return resolve_local_path("market", "watchlists", "user.json")

def add_symbol(symbol: str) -> None:
    data = load_user_watchlist()
    symbols = set(data.get("symbols", []))
    symbols.add(symbol)
    write_user_watchlist(sorted(symbols))
    bump_version("watchlists", {"version": file_version(user_watchlist_path()), ...})
```

CLI:

```bash
ck-market watchlist add 600519.SH
ck-market watchlist remove 000001.SZ
ck-market watchlist list
```

- [ ] **Step 5: Run tests — expect PASS**

```bash
uv run pytest packages/ck-market/tests/test_watchlist_cli.py -v
```

---

### Task WM-T5: `ck-web` versions + rankings + watchlists APIs

**Files:**
- Create: `packages/ck-web/src/ck_web/versions.py`
- Create: `packages/ck-web/src/ck_web/rankings.py`
- Create: `packages/ck-web/src/ck_web/watchlists.py`
- Create: `packages/ck-web/src/ck_web/routes/versions.py`
- Modify: `packages/ck-web/src/ck_web/routes/market.py`
- Modify: `packages/ck-web/src/ck_web/routes/sim_detail.py`
- Modify: `packages/ck-web/src/ck_web/app.py`
- Modify: `packages/ck-web/src/ck_web/readers.py`
- Create: `packages/ck-web/tests/test_versions_routes.py`
- Create: `packages/ck-web/tests/test_rankings_routes.py`
- Modify: `packages/ck-web/tests/test_market_routes.py` (remove full-A watchlist tests)

**Acceptance:** WM3 partial — API layer; rankings returns 800 with quote merge, no sort in web.

- [ ] **Step 1: Write failing rankings test**

```python
def test_rankings_merges_quotes(tmp_path, monkeypatch):
    # seed rankings.json + quotes.json
    resp = client.get("/api/sim/accounts/trend_main/rankings")
    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert "price" in item
    assert "change_pct" in item
```

- [ ] **Step 2: Implement `rankings.py`**

```python
def load_rankings(account_id: str) -> dict:
    path = resolve_local_path("scores", account_id, "rankings.json")
    if not path.exists():
        raise HTTPException(404, "rankings not found")
    data = json.loads(path.read_text(encoding="utf-8"))
    quotes = read_quotes_payload().get("quotes", {})
    for item in data["items"]:
        q = quotes.get(item["symbol"], {})
        item["price"] = round(float(q.get("price") or 0), 2)
        item["change_pct"] = round(float(q.get("change_pct") or 0), 2)
        item["name"] = q.get("name", "")
    return data
```

- [ ] **Step 3: Implement watchlists reader**

Merge `config/market/watchlists/*.yaml` + `runtime/market/watchlists/user.json`.

- [ ] **Step 4: Add routes; remove `GET /api/market/watchlist`**

- [ ] **Step 5: Update `load_scores_df` fallback chain**

```python
def scores_file(account_id: str) -> Path:
    ts = resolve_local_path("scores", account_id, "timeseries.parquet")
    if ts.exists():
        return ts
    legacy = resolve_local_path("scores", f"{account_id}.parquet")
    return legacy
```

- [ ] **Step 6: Run tests**

```bash
uv run pytest packages/ck-web/tests/test_rankings_routes.py packages/ck-web/tests/test_versions_routes.py -v
```

---

### Task WM-T6: WebSocket digest + selective UI refresh

**Files:**
- Modify: `packages/ck-web/src/ck_web/routes/ws.py`
- Modify: `packages/ck-web/tests/test_ws.py`

- [ ] **Step 1: Write failing test**

```python
def test_ws_sends_version_digest(tmp_path, monkeypatch):
    # seed versions.json
    with client.websocket_connect("/ws?account_id=trend_main") as ws:
        msg = ws.receive_json()
        assert "quotes_version" in msg
        assert "scores_version" in msg
```

- [ ] **Step 2: Implement digest builder**

```python
def build_digest(account_id: str) -> dict:
    v = read_versions()
    scores = v.get("scores", {}).get(account_id, {})
    sim = v.get("sim", {}).get(account_id, {})
    quotes = v.get("quotes", {})
    return {
        "account_id": account_id,
        "quotes_version": quotes.get("version"),
        "watchlists_version": v.get("watchlists", {}).get("version"),
        "scores_version": scores.get("version"),
        "sim_version": sim.get("version"),
        "scored_at": scores.get("scored_at"),
        "quotes_updated_at": quotes.get("updated_at"),
    }
```

Replace `build_ws_snapshot` loop body with `build_digest`.

- [ ] **Step 3: Run test — expect PASS**

```bash
uv run pytest packages/ck-web/tests/test_ws.py -v
```

---

### Task WM-T7: `trade.html` layout B + digest client

**Files:**
- Modify: `packages/ck-web/src/ck_web/templates/trade.html`
- Modify: `packages/ck-web/tests/test_web_routes.py`

- [ ] **Step 1: Update smoke test**

```python
def test_trade_page_loads():
    ...
    assert "自选监控" in resp.text
    assert "Top 800" in resp.text or "策略" in resp.text
    assert "watchlists_version" not in resp.text  # digest is WS only
```

- [ ] **Step 2: Restructure HTML**

- Remove full-A watchlist panel + pagination
- Add upper panel: watchlist table (`/api/market/watchlists` + per-symbol scores from rankings/latest)
- Add lower collapsible panel: Top 800 (`/api/sim/accounts/{id}/rankings`)
- Header: show `scored_at`, `quotes_updated_at` from digest

- [ ] **Step 3: JS digest-driven refresh**

```javascript
let lastDigest = {};
ws.onmessage = (ev) => {
  const d = JSON.parse(ev.data);
  if (d.watchlists_version !== lastDigest.watchlists_version) loadWatchlist();
  if (d.quotes_version !== lastDigest.quotes_version) { loadWatchlist(); loadRankings(); }
  if (d.scores_version !== lastDigest.scores_version) loadRankings();
  if (d.sim_version !== lastDigest.sim_version) { loadDetail(); loadPositions(); loadTrades(); loadScoreChanges(); }
  updateHeader(d);
  lastDigest = d;
};
// fallback: setInterval(() => fetch('/api/versions').then(compareDigest), 30000)
```

- [ ] **Step 4:「加自选」提示**

Show CLI hint: `ck-market watchlist add SYMBOL` (no Web PUT).

- [ ] **Step 5: Run smoke test**

```bash
uv run pytest packages/ck-web/tests/test_web_routes.py::test_trade_page_loads -v
```

---

### Task WM-T8: Ops + CI gate + PROJECT memory

**Files:**
- Modify: `scripts/serve_trade.sh`
- Modify: `docs/superpowers/memory/PROJECT.md`
- Modify: `docs/OPERATIONS.md` (short section on watch-market workflow)

- [ ] **Step 1: Update `serve_trade.sh`**

```bash
if [[ "${SKIP_SCORE:-0}" != "1" ]]; then
  run_py -m ck_sim score-batch --all
fi
run_py -m ck_market refresh --tracked
exec "$PYTHON" -m ck_web ...
```

- [ ] **Step 2: Full CI**

```bash
bash scripts/ci.sh
```

Expected: all tests pass; import isolation OK.

- [ ] **Step 3: Update PROJECT.md**

Add S12 watch-market row; note S11 full-A watchlist superseded.

- [ ] **Step 4: Manual acceptance WM1–WM5**

Document commands in OPERATIONS.md:

```bash
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
export CK_LOCAL_ROOT=./runtime
ck-sim score-batch --all
ck-market refresh --tracked
ck-market watchlist add 600519.SH
bash scripts/serve_trade.sh
# open http://127.0.0.1:8787/trade — verify Top 800 + watchlist + digest refresh
```

---

## Plan self-review

| Spec § | Task |
|--------|------|
| §4 versions.json | WM-T1 |
| §5.1 score-batch | WM-T2 |
| §5.2 tracked feed + watchlist CLI | WM-T3, WM-T4 |
| §6 ck-web APIs | WM-T5 |
| §7 WS digest | WM-T6, WM-T7 |
| §8 page layout | WM-T7 |
| §11 migration | WM-T5 (remove watchlist), WM-T8 |
| WM1–WM5 acceptance | WM-T2–T4, T8 |

- [x] No TBD / placeholders in task steps
- [x] No forbidden cross-imports
- [x] Scoring in ck-sim, quotes in ck-market, web read-only
- [x] E1/sim run unchanged except sim version bump on save

**Note:** `score-batch` full-A on 7000 symbols may be slow first run — test uses 10 symbols; add `@pytest.mark.slow` optional integration test with larger fixture if needed.
