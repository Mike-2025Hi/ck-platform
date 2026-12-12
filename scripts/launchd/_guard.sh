# Shared helpers for ckplatform launchd wrappers (source, do not execute).

# Redirect wrapper stdout/stderr to SSD logs. Never fails — launchd plist must not
# set StandardOutPath/StandardErrorPath (EX_CONFIG when SSD paths are unavailable).
_ckplatform_redirect_logs() {
  local service="$1"
  local log_dir="${CK_SSD_ROOT}/logs/${service}"
  if ! mkdir -p "$log_dir" 2>/dev/null; then
    echo "ckplatform: cannot create $log_dir — continuing without wrapper log redirect" >&2
    return 0
  fi
  local out="${log_dir}/launchd.stdout.log"
  local err="${log_dir}/launchd.stderr.log"
  if ! ( : >>"$out" 2>/dev/null && : >>"$err" 2>/dev/null ); then
    echo "ckplatform: cannot write $log_dir — continuing without wrapper log redirect" >&2
    return 0
  fi
  exec >>"$out" 2>>"$err"
}

_ckplatform_skip_weekend() {
  local weekday
  weekday="$(date +%u)"
  if [[ "$weekday" -ge 6 ]]; then
    echo "ckplatform: weekend — skip"
    exit 0
  fi
}

_ckplatform_singleton() {
  local label="$1"
  local pattern="$2"
  if pgrep -f "$pattern" >/dev/null 2>&1; then
    echo "ckplatform: ${label} already running — skip duplicate launch"
    exit 0
  fi
}
