# shellcheck shell=bash
# Thin wrapper around the herdr CLI. Every herdr call PrintForge makes goes
# through these functions, so if your herdr version uses different flags you
# fix them here only. Run `bash herdr/selftest.sh` after installing or updating
# herdr; it exercises every function below.
#
# Reference: `herdr --help`, `herdr pane --help`, `herdr agent --help`,
# and `herdr --skill` (the official agent guide).

HD_TIMEOUT_MS="${HD_TIMEOUT_MS:-1800000}"

hd_log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*" >&2; }

hd_require_env() {
  if [ "${HERDR_ENV:-}" != 1 ]; then
    echo "Run this inside a herdr pane (HERDR_ENV is not 1). Start herdr, open a pane in the printforge folder, and retry." >&2
    exit 1
  fi
  command -v jq >/dev/null || { echo "jq is required" >&2; exit 1; }
}

# hd_workspace_create -> prints "<workspace_id> <root_pane_id>"
hd_workspace_create() {
  local j
  j=$(herdr workspace create) || return 1
  echo "$(jq -r '.result.workspace.workspace_id // .result.workspace.id' <<<"$j") $(jq -r '.result.root_pane.pane_id // .result.root_pane.id' <<<"$j")"
}

# hd_tab_create <workspace_id> -> prints the new tab's root pane id
hd_tab_create() {
  local j
  j=$(herdr tab create --workspace "$1" 2>/dev/null) || j=$(herdr tab create) || return 1
  jq -r '.result.root_pane.pane_id // .result.root_pane.id' <<<"$j"
}

# hd_split <pane_id> <right|down> -> prints new pane id (splits the CURRENT pane if target flag unsupported)
hd_split() {
  local j
  j=$(herdr pane split --pane "$1" --direction "$2" --cwd "$PF_ROOT" --no-focus 2>/dev/null) \
    || j=$(herdr pane split --current --direction "$2" --cwd "$PF_ROOT" --no-focus) || return 1
  jq -r '.result.pane.pane_id' <<<"$j"
}

# hd_pane_run <pane_id> <command>
hd_pane_run() { herdr pane run "$1" "$2" >/dev/null; }

# hd_agent_start <name> <kind> <pane_id> [args...]
hd_agent_start() {
  local name=$1 kind=$2 pane=$3; shift 3
  if [ $# -gt 0 ]; then
    herdr agent start "$name" --kind "$kind" --pane "$pane" -- "$@" >/dev/null
  else
    herdr agent start "$name" --kind "$kind" --pane "$pane" >/dev/null
  fi
}

# hd_agent_prompt <name> <text>  (blocks until idle/done/blocked or timeout)
# prints the settled state
hd_agent_prompt() {
  local j
  j=$(herdr agent prompt "$1" "$2" --wait --timeout "$HD_TIMEOUT_MS" 2>&1) || { echo "error"; hd_log "prompt $1 failed: $j"; return 1; }
  jq -r '.result.state // .result.agent.state // "unknown"' <<<"$j" 2>/dev/null || echo unknown
}

hd_agent_state() { herdr agent get "$1" 2>/dev/null | jq -r '.result.state // .result.agent.state // "unknown"'; }

hd_agent_read() { herdr agent read "$1" --source recent-unwrapped --lines "${2:-80}"; }

hd_agent_exists() { herdr agent get "$1" >/dev/null 2>&1; }

hd_agent_stop() { herdr agent send-keys "$1" ctrl+c >/dev/null 2>&1 || true; }
