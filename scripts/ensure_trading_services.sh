#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export CK_SSD_ROOT="${CK_SSD_ROOT:-/Volumes/OWC4T/ck-platform-data}"
export CK_LOCAL_ROOT="${CK_LOCAL_ROOT:-$ROOT/runtime}"

weekday="$(date +%u)"
if [[ "$weekday" -ge 6 ]]; then
  echo "ensure_trading_services: weekend — skip"
  exit 0
fi

now_hm="$(date +%H:%M)"
if [[ "$now_hm" < "09:00" || "$now_hm" > "15:30" ]]; then
  echo "ensure_trading_services: outside 09:00-15:30 — skip"
  exit 0
fi

mkdir -p "$CK_SSD_ROOT/logs/"{market,sim}

_uid="$(id -u)"
_domain="gui/${_uid}"

_start_via_launchctl() {
  local label="$1"
  if launchctl list 2>/dev/null | grep -q "$label"; then
    launchctl kickstart -k "$_domain/$label" 2>/dev/null || true
    return 0
  fi
  return 1
}

if ! pgrep -f "ckplatform-market|ck_market.*feed" >/dev/null 2>&1; then
  if ! _start_via_launchctl "com.ckplatform.market"; then
    echo "ensure: starting ckplatform-market (nohup fallback)"
    nohup bash "$ROOT/scripts/launchd/ckplatform-market" >>"$CK_SSD_ROOT/logs/market/ensure.log" 2>&1 &
    disown
  fi
fi

if ! pgrep -f "ckplatform-sim|ck_sim.*session" >/dev/null 2>&1; then
  if ! _start_via_launchctl "com.ckplatform.sim"; then
    echo "ensure: starting ckplatform-sim (nohup fallback)"
    nohup bash "$ROOT/scripts/launchd/ckplatform-sim" >>"$CK_SSD_ROOT/logs/sim/ensure.log" 2>&1 &
    disown
  fi
fi

echo "ensure_trading_services: sim + market checked"
