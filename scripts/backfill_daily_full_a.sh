#!/usr/bin/env bash
# Backfill full A-share daily bars from Baostock when warehouse has partial days.
#
# quant-engine migrate copies historical partitions but does not keep recent dates
# fully current. Nightly ingest must use universe.source=baostock (not a stub list).
#
# Usage:
#   bash scripts/backfill_daily_full_a.sh
#   bash scripts/backfill_daily_full_a.sh 2026-06-08 2026-06-13
#   RESET_REFRESH=1 bash scripts/backfill_daily_full_a.sh
#
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export CK_SSD_ROOT="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"
export CK_LOCAL_ROOT="${CK_LOCAL_ROOT:-./runtime}"

if [[ ! -d "$CK_SSD_ROOT/warehouse/daily" ]]; then
  echo "ERROR: warehouse missing under $CK_SSD_ROOT" >&2
  exit 1
fi

run_py() {
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    PYTHONPATH="$ROOT/packages/ck-contracts/src:$ROOT/packages/ck-data/src${PYTHONPATH:+:$PYTHONPATH}" \
      "$ROOT/.venv/bin/python" "$@"
  elif command -v uv >/dev/null 2>&1; then
    uv run python "$@"
  else
    PYTHONPATH="$ROOT/packages/ck-contracts/src:$ROOT/packages/ck-data/src${PYTHONPATH:+:$PYTHONPATH}" \
      python3 "$@"
  fi
}

export BACKFILL_START="${1:-}"
export BACKFILL_END="${2:-}"

PLAN_FILE="$(mktemp)"
trap 'rm -f "$SYMS_FILE" "$PLAN_FILE"' EXIT

run_py - <<'PY' "$PLAN_FILE"
import json
import os
import sys
from datetime import date
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.paths import StoragePaths
from ck_data.pipeline import last_consensus_warehouse_date, resolve_universe
from ck_data.trading_calendar import last_closed_trading_day, next_trading_day
from ck_data.warehouse import Warehouse

start_arg = os.environ.get("BACKFILL_START", "")
end_arg = os.environ.get("BACKFILL_END", "")

paths = StoragePaths.from_env()
warehouse = Warehouse(paths=paths)
cfg = load_yaml(Path("config/data/ingest.yaml"))
symbols = resolve_universe(cfg)
if not symbols:
    raise SystemExit("universe empty — check config/data/ingest.yaml")

consensus = last_consensus_warehouse_date(warehouse)
end = end_arg or last_closed_trading_day().isoformat()
if start_arg:
    start = start_arg
elif consensus:
    start = next_trading_day(date.fromisoformat(consensus)).isoformat()
else:
    start = cfg.get("start_date", "2020-01-01")

payload = {
    "start": start,
    "end": end,
    "symbol_count": len(symbols),
    "skip": start > end,
}
Path(sys.argv[1]).write_text(json.dumps(payload), encoding="utf-8")
PY

START_DATE="$(run_py -c "import json,sys; print(json.load(open(sys.argv[1]))['start'])" "$PLAN_FILE")"
END_DATE="$(run_py -c "import json,sys; print(json.load(open(sys.argv[1]))['end'])" "$PLAN_FILE")"
SYMBOL_COUNT="$(run_py -c "import json,sys; print(json.load(open(sys.argv[1]))['symbol_count'])" "$PLAN_FILE")"
SKIP="$(run_py -c "import json,sys; print(json.load(open(sys.argv[1]))['skip'])" "$PLAN_FILE")"

if [[ "$SKIP" == "True" ]]; then
  echo "==> warehouse already covers through consensus date; nothing to backfill"
  exit 0
fi

if [[ -z "$SYMBOL_COUNT" || "$SYMBOL_COUNT" -lt 100 ]]; then
  echo "ERROR: universe too small ($SYMBOL_COUNT symbols)" >&2
  exit 1
fi

SYMS_FILE="$(mktemp)"
export SYMS_FILE

run_py - <<'PY'
import os
from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_data.pipeline import resolve_universe

cfg = load_yaml(Path("config/data/ingest.yaml"))
symbols = resolve_universe(cfg)
Path(os.environ["SYMS_FILE"]).write_text("\n".join(symbols), encoding="utf-8")
PY

echo "==> CK_SSD_ROOT=$CK_SSD_ROOT"
echo "==> backfill full A: $START_DATE .. $END_DATE ($SYMBOL_COUNT symbols)"

if [[ "${RESET_REFRESH:-0}" == "1" ]]; then
  echo "==> RESET_REFRESH: set last_refresh to last consensus warehouse date"
  run_py - <<'PY'
import json
from datetime import datetime, timezone

from ck_contracts.paths import StoragePaths, resolve_local_path
from ck_data.pipeline import last_consensus_warehouse_date
from ck_data.warehouse import Warehouse

paths = StoragePaths.from_env()
consensus = last_consensus_warehouse_date(Warehouse(paths=paths))
if not consensus:
    raise SystemExit("no consensus warehouse date")
path = resolve_local_path("ingest", "last_refresh.json")
path.parent.mkdir(parents=True, exist_ok=True)
payload = {
    "last_success_date": consensus,
    "last_run_at": datetime.now(timezone.utc).isoformat(),
    "status": "reset-for-backfill",
}
path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
print(consensus)
PY
fi

run_py -m ck_data backfill \
  --source baostock \
  --domain daily \
  --start "$START_DATE" \
  --end "$END_DATE" \
  --symbols-file "$SYMS_FILE"

echo "==> backfill_daily_full_a.sh OK — run: ck-data status && ck-sim score-batch --all"
