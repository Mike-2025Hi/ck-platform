#!/usr/bin/env bash
# One-shot SSD scaffold + quant-engine warehouse migration for ck-platform.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export CK_SSD_ROOT="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"
export CK_LOCAL_ROOT="${CK_LOCAL_ROOT:-./runtime}"

FROM_QUANT_ENGINE="${FROM_QUANT_ENGINE:-$HOME/Projects/quant-engine}"
FROM_ARCHIVE="${FROM_ARCHIVE:-/Volumes/OWC4T/quant-data/warehouse/archive/daily_pre2020}"

echo "==> bootstrap: CK_SSD_ROOT=$CK_SSD_ROOT CK_LOCAL_ROOT=$CK_LOCAL_ROOT"

mkdir -p \
  "$CK_SSD_ROOT/warehouse/daily" \
  "$CK_SSD_ROOT/warehouse/valuation" \
  "$CK_SSD_ROOT/warehouse/archive/daily_pre2020" \
  "$CK_SSD_ROOT/backtest" \
  "$CK_SSD_ROOT/audit" \
  "$CK_SSD_ROOT/logs"

if [[ "${SKIP_MIGRATE:-0}" == "1" ]]; then
  echo "SKIP_MIGRATE=1 — directories created; skipping migrate and status"
  exit 0
fi

run_ck_data() {
  if command -v uv >/dev/null 2>&1; then
    uv run ck-data "$@"
  elif [[ -x "$ROOT/.venv/bin/ck-data" ]]; then
    "$ROOT/.venv/bin/ck-data" "$@"
  else
    PYTHONPATH="$ROOT/packages/ck-contracts/src:$ROOT/packages/ck-data/src${PYTHONPATH:+:$PYTHONPATH}" \
      python3 -m ck_data "$@"
  fi
}

MIGRATE_ARGS=(
  migrate
  --from-quant-engine "$FROM_QUANT_ENGINE"
  --from-archive "$FROM_ARCHIVE"
  --domains daily,valuation,archive
)

echo "==> ck-data migrate --dry-run"
run_ck_data "${MIGRATE_ARGS[@]}" --dry-run

if [[ "${DRY_RUN:-0}" == "1" ]]; then
  echo "DRY_RUN=1 — dry-run complete; skipping actual migrate"
else
  echo "==> ck-data migrate --yes"
  run_ck_data "${MIGRATE_ARGS[@]}" --yes
fi

echo "==> ck-data status"
if run_ck_data status; then
  :
else
  echo "WARN: ck-data status unavailable — skipped"
fi

echo "==> bootstrap_platform.sh OK"
