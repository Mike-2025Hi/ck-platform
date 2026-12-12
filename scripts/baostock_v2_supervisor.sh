#!/usr/bin/env bash
# Progress supervisor for baostock_fetch_v2 test lane.
# Restarts based on heartbeat age, NOT "process exists".
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
START="${1:-2026-06-08}"
END="${2:-2026-06-12}"
TAG="${START//-/}_${END//-/}"
INTERVAL="${INTERVAL:-60}"
STALL_WORKER="${STALL_WORKER:-180}"

export CK_SSD_ROOT="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"
export CK_LOCAL_ROOT="${CK_LOCAL_ROOT:-$ROOT/runtime}"

LOG="$ROOT/runtime/logs/baostock_v2_supervisor_${TAG}.log"
LOCKDIR="$ROOT/runtime/cache/baostock_v2_supervisor_${TAG}.lock"
PY="$ROOT/.venv/bin/python"
PROGRESS="$ROOT/runtime/cache/baostock_v2_${TAG}.json"
HEARTBEAT="$ROOT/runtime/cache/baostock_v2_heartbeat.json"
WATCHDOG_HB="$ROOT/runtime/cache/baostock_v2_watchdog_hb.json"
RUN="$ROOT/scripts/run_backfill_v2_test.sh"

if ! mkdir "$LOCKDIR" 2>/dev/null; then
  if [[ -f "$LOCKDIR/pid" ]] && kill -0 "$(cat "$LOCKDIR/pid")" 2>/dev/null; then
    echo "supervisor already running pid=$(cat "$LOCKDIR/pid")" >&2
    exit 0
  fi
  rm -rf "$LOCKDIR"
  mkdir "$LOCKDIR" || exit 1
fi
echo $$ > "$LOCKDIR/pid"
trap 'rm -rf "$LOCKDIR"' EXIT

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') | $*" >> "$LOG"; }

watchdog_up() {
  pgrep -f "baostock_fetch_v2_watchdog.py --start ${START} --end ${END}" >/dev/null 2>&1
}

read_status() {
  "$PY" - <<PY
import json
from datetime import datetime, timezone
from pathlib import Path

def age(path):
    p = Path(path)
    if not p.exists():
        return None
    try:
        h = json.loads(p.read_text())
        at = datetime.fromisoformat(h["at"])
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return int((datetime.now(timezone.utc) - at).total_seconds())
    except Exception:
        return None

progress = Path("$PROGRESS")
done = total = skipped = 0
pct = 0.0
last_sym = pending = status = "-"
if progress.exists():
    d = json.loads(progress.read_text())
    done = len(d.get("done", []))
    total = int(d.get("total") or 0)
    skipped = len([s for s in d.get("failed", {}) if s not in d.get("done", [])])
    pct = done / total * 100 if total else 0
    last_sym = d.get("last_symbol") or "-"
    pending = d.get("pending_count", "?")
    status = d.get("status", "?")

whb = age("$WATCHDOG_HB")
whb_s = whb if whb is not None else "none"
hb = age("$HEARTBEAT")
hb_s = hb if hb is not None else "none"
print(f"{done}|{total}|{pct:.1f}|{last_sym}|{pending}|{status}|{hb_s}|{whb_s}|{skipped}")
PY
}

reconcile() {
  local worker_age="$1"
  local wd_age="$2"

  if watchdog_up; then
    if [[ "$worker_age" != "none" && "$worker_age" -lt "$STALL_WORKER" ]]; then
      return 0
    fi
    if [[ "$wd_age" != "none" && "$wd_age" -lt 90 ]]; then
      log "kick worker (watchdog hb=${wd_age}s worker hb=${worker_age}s)"
      bash "$RUN" "$START" "$END" kick >> "$LOG" 2>&1 || true
      return 0
    fi
    log "FORCE restart (watchdog up but stale wd_hb=${wd_age}s worker_hb=${worker_age}s)"
    FORCE=1 bash "$RUN" "$START" "$END" >> "$LOG" 2>&1 || true
    return 0
  fi

  log "watchdog down — start lane (worker_hb=${worker_age}s)"
  bash "$RUN" "$START" "$END" >> "$LOG" 2>&1 || true
}

log "supervisor start ${START}..${END} interval=${INTERVAL}s stall_worker=${STALL_WORKER}s"
reconcile "none" "none"
sleep 5

while true; do
  IFS='|' read -r done total pct last_sym pending status worker_age wd_age skipped <<< "$(read_status)"

  if [[ "$total" -gt 0 ]] && awk -v d="$done" -v s="$skipped" -v t="$total" 'BEGIN{exit !((d + s) >= t * 0.999)}'; then
    log "COMPLETE ${done}/${total} skipped=${skipped} (${pct}%) last=${last_sym} status=${status}"
    exit 0
  fi
  if [[ "$status" == "done" ]]; then
    log "COMPLETE status=done ${done}/${total} skipped=${skipped} last=${last_sym}"
    exit 0
  fi

  log "progress ${done}/${total} (${pct}%) last=${last_sym} worker_hb=${worker_age}s wd_hb=${wd_age}s wd_up=$(watchdog_up && echo yes || echo no)"

  need_action=0
  if ! watchdog_up; then
    need_action=1
  elif [[ "$worker_age" == "none" || "$worker_age" -ge "$STALL_WORKER" ]]; then
    need_action=1
  elif [[ "$wd_age" != "none" && "$wd_age" -ge 90 ]]; then
    need_action=1
  fi

  if [[ "$need_action" -eq 1 ]]; then
    reconcile "$worker_age" "$wd_age"
    sleep 15
  fi

  sleep "$INTERVAL"
done
