#!/usr/bin/env bash
# Test lane: baostock_fetch_v2 + heartbeat watchdog.
# Does NOT touch ck_data backfill / _fetch_batch.py / backfill_monitor.sh.
#
# Usage:
#   bash scripts/run_backfill_v2_test.sh 2026-06-08 2026-06-12          # start if needed
#   FORCE=1 bash scripts/run_backfill_v2_test.sh 2026-06-08 2026-06-12  # kill + restart
#   bash scripts/run_backfill_v2_test.sh 2026-06-08 2026-06-12 kick    # kill worker only
#
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

START="${1:?start date YYYY-MM-DD}"
END="${2:?end date YYYY-MM-DD}"
MODE="${3:-start}"  # start | kick

export CK_SSD_ROOT="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"
export CK_LOCAL_ROOT="${CK_LOCAL_ROOT:-$ROOT/runtime}"
export PYTHONUNBUFFERED=1

FORCE="${FORCE:-0}"
[[ "$MODE" == "kick" ]] && FORCE=0

TAG="${START//-/}_${END//-/}"
LOG_DIR="$ROOT/runtime/logs"
PERSIST_SYMS="$ROOT/runtime/cache/baostock_v2_symbols_${TAG}.txt"
HEARTBEAT="$ROOT/runtime/cache/baostock_v2_heartbeat.json"
WATCHDOG_HB="$ROOT/runtime/cache/baostock_v2_watchdog_hb.json"
STALL_WORKER="${STALL_WORKER:-180}"
PY="$ROOT/.venv/bin/python"

mkdir -p "$LOG_DIR" "$ROOT/runtime/cache"

watchdog_pgrep() {
  pgrep -f "baostock_fetch_v2_watchdog.py --start ${START} --end ${END}" >/dev/null 2>&1
}

hb_age() {
  local file="$1"
  "$PY" - <<PY 2>/dev/null || echo "none"
import json
from datetime import datetime, timezone
from pathlib import Path
p = Path("$file")
if not p.exists():
    raise SystemExit(0)
h = json.loads(p.read_text())
at = datetime.fromisoformat(h["at"])
if at.tzinfo is None:
    at = at.replace(tzinfo=timezone.utc)
print(int((datetime.now(timezone.utc) - at).total_seconds()))
PY
}

kill_v1() {
  for pat in \
    "backfill_daily_full_a.sh ${START}" \
    "ck_data backfill.*--start ${START}" \
    "backfill_monitor.sh" \
    "_fetch_batch.py.*${START}"; do
    pkill -f "$pat" 2>/dev/null || true
  done
}

kill_worker() {
  pkill -f "baostock_fetch_v2.py --start ${START}" 2>/dev/null || true
}

kill_watchdog() {
  pkill -f "baostock_fetch_v2_watchdog.py --start ${START} --end ${END}" 2>/dev/null || true
}

ensure_symbols_cache() {
  if [[ -f "$PERSIST_SYMS" ]]; then
    _n="$(wc -l < "$PERSIST_SYMS" | tr -d ' ')"
    if [[ "$_n" -gt 100 ]]; then
      echo "==> using cached symbols: $_n ($PERSIST_SYMS)"
      return 0
    fi
  fi
  echo "==> refreshing symbol cache from baostock..."
  PYTHONPATH="$ROOT/packages/ck-contracts/src:$ROOT/packages/ck-data/src${PYTHONPATH:+:$PYTHONPATH}" \
    "$PY" - <<PY
from pathlib import Path
from ck_contracts.config_loader import load_yaml
from ck_data.pipeline import resolve_universe
from ck_data.sources.baostock import get_baostock_source

out = Path("$PERSIST_SYMS")
cfg = load_yaml(Path("config/data/ingest.yaml"))
symbols = resolve_universe(cfg)
if len(symbols) < 100:
    src = get_baostock_source()
    symbols = src.fetch_universe()
    src.close()
if len(symbols) < 100:
    raise SystemExit(f"universe too small: {len(symbols)}")
out.write_text("\n".join(symbols), encoding="utf-8")
print(len(symbols))
PY
}

launch_watchdog() {
  local expected
  expected="$(wc -l < "$PERSIST_SYMS" | tr -d ' ')"
  echo "==> start v2 watchdog  CK_SSD_ROOT=$CK_SSD_ROOT"
  echo "    fetch log:  $LOG_DIR/baostock_v2_${TAG}.log"
  echo "    watchdog:   $LOG_DIR/baostock_v2_watchdog_${TAG}.log"
  nohup "$PY" "$ROOT/scripts/baostock_fetch_v2_watchdog.py" \
    --start "$START" \
    --end "$END" \
    --symbols-file "$PERSIST_SYMS" \
    --expected-total "$expected" \
    >> "$LOG_DIR/baostock_v2_watchdog_${TAG}.log" 2>&1 &
  echo "==> v2 watchdog pid=$!"
}

kill_v1

if [[ "$MODE" == "kick" ]]; then
  echo "==> kick worker only (watchdog stays)"
  kill_worker
  exit 0
fi

worker_age="$(hb_age "$HEARTBEAT")"
wd_age="$(hb_age "$WATCHDOG_HB")"

if [[ "$FORCE" != "1" ]] && watchdog_pgrep; then
  if [[ "$worker_age" != "none" && "$worker_age" -lt "$STALL_WORKER" ]]; then
    echo "==> healthy: watchdog up, worker hb=${worker_age}s — skip"
    exit 0
  fi
  if [[ "$wd_age" != "none" && "$wd_age" -lt 90 ]]; then
    echo "==> watchdog alive (hb=${wd_age}s), worker hb=${worker_age}s — kick worker"
    kill_worker
    exit 0
  fi
fi

if [[ "$FORCE" == "1" ]]; then
  echo "==> FORCE restart v2 lane"
  kill_worker
  kill_watchdog
  sleep 2
elif watchdog_pgrep; then
  echo "==> stale watchdog/worker — restart watchdog"
  kill_worker
  kill_watchdog
  sleep 2
fi

if watchdog_pgrep; then
  echo "==> watchdog already running after cleanup — skip launch"
  exit 0
fi

ensure_symbols_cache
launch_watchdog
echo "==> v2 test lane running"
