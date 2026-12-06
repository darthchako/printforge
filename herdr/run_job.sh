#!/usr/bin/env bash
# PrintForge conductor: runs one job through every phase using herdr agents.
#   bash herdr/run_job.sh jobs/<job-id>
# Must run inside a herdr pane. Re-running resumes after the last finished phase.
#
# Phases: council (A) -> judge picks plan + builder (B) -> build -> QA loop ->
#         finalize (views F, params G, colours H, optional slice) -> summary ->
#         retrospective (D)
set -euo pipefail

PF_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PF_ROOT
cd "$PF_ROOT"
# shellcheck source=lib.sh
source herdr/lib.sh
hd_require_env

JOB="${1:?usage: run_job.sh jobs/<job-id>}"
JOB="${JOB%/}"
[ -f "$JOB/request.md" ] || { echo "$JOB/request.md not found" >&2; exit 1; }
mkdir -p "$JOB"/{tasks,plans,critiques,work,out,qa}
STATE="$JOB/.state"; touch "$STATE"
ID="$(basename "$JOB")"
S="$(echo "$ID" | tr -cd 'a-z0-9' | tail -c 6)"; S="${S:-job}"

cfg()  { python3 tools/cfg.py config/models.md "$1"; }
pcfg() { python3 tools/cfg.py config/printer.md "$1"; }
plan() { python3 tools/cfg.py "$JOB/plan.json" "$1"; }
done_phase() { grep -qx "$1" "$STATE"; }
mark() { echo "$1" >>"$STATE"; hd_log "phase done: $1"; }
status() { echo "$1" >"$JOB/STATUS"; hd_log "STATUS: $1"; }
notify() {
  hd_log "NOTIFY: $1"
  if [ -n "${PF_NOTIFY_CMD:-}" ]; then bash -c "$PF_NOTIFY_CMD \"\$1\"" _ "$1" || true; fi
}

HD_TIMEOUT_MS="$(cfg roles.prompt_timeout_ms)"; HD_TIMEOUT_MS="${HD_TIMEOUT_MS:-1800000}"
COLORS="$(grep -m1 -i '^colors:' "$JOB/request.md" | cut -d: -f2 | tr -d ' ' || true)"
COLORS="${COLORS:-$(pcfg multicolor.default_mode)}"

# ---------------------------------------------------------------- helpers
WS=""
ensure_workspace() {
  [ -n "$WS" ] && return
  if [ -f "$JOB/.workspace" ] && herdr workspace list 2>/dev/null | grep -q "\"$(cat "$JOB/.workspace")\""; then
    WS="$(cat "$JOB/.workspace")"; return
  fi
  read -r WS _ < <(hd_workspace_create)
  echo "$WS" >"$JOB/.workspace"
}

# ensure_agent <agent-name> <config-key: claude|codex|gemini...>
ensure_agent() {
  local name=$1 key=$2 kind pane
  hd_agent_exists "$name" && return 0
  ensure_workspace
  kind="$(cfg "agents.$key.kind")"
  [ -n "$kind" ] || { echo "agent '$key' not defined in config/models.md" >&2; return 1; }
  read -r -a args <<<"$(cfg "agents.$key.args")"
  pane="$(hd_tab_create "$WS")"
  hd_pane_run "$pane" "cd '$PF_ROOT'"
  sleep 1
  hd_log "starting $name ($kind) in pane $pane"
  hd_agent_start "$name" "$kind" "$pane" "${args[@]}"
  echo "$name $kind $pane" >>"$JOB/agents.txt"
}

# render <template> <agent-key> <task-file> [KEY=VALUE...]
render() {
  local tpl=$1 agent=$2 out=$3; shift 3
  python3 - "$tpl" "$out" "JOB=$JOB" "AGENT=$agent" "COLORS=$COLORS" "$@" <<'EOF'
import sys, pathlib
tpl, out, *kv = sys.argv[1:]
s = pathlib.Path(tpl).read_text()
for pair in kv:
    k, v = pair.split("=", 1)
    s = s.replace("{{" + k + "}}", v)
pathlib.Path(out).write_text(s)
EOF
}

# run_task <agent-name> <task-file> <expected-output-file>
run_task() {
  local name=$1 task=$2 expect=$3 state tries=0
  hd_log "$name <- $task"
  state="$(hd_agent_prompt "$name" "Read the task file $task (paths are relative to $PF_ROOT) and carry it out exactly. Reply DONE when the required files are written." || true)"
  while [ ! -s "$expect" ] && [ $tries -lt 3 ]; do
    tries=$((tries + 1))
    state="$(hd_agent_state "$name")"
    if [ "$state" = "blocked" ]; then
      notify "[$ID] agent $name is waiting for input - answer it in its herdr pane"
      while [ "$(hd_agent_state "$name")" = "blocked" ]; do sleep 20; done
      herdr agent wait "$name" --timeout "$HD_TIMEOUT_MS" >/dev/null 2>&1 || true
    else
      hd_log "$name finished ($state) but $expect is missing - nudging ($tries/3)"
      hd_agent_prompt "$name" "The required file $expect does not exist yet. Re-read $task and write it now. Reply DONE when it exists." >/dev/null || true
    fi
  done
  [ -s "$expect" ] || { hd_log "FAILED: $name did not produce $expect"; hd_agent_read "$name" 40 >"$JOB/work/$name.tail.txt" 2>/dev/null || true; return 1; }
}

fail() { status "FAILED: $1"; notify "[$ID] failed: $1"; exit 1; }

# ---------------------------------------------------------------- A) council
COUNCIL=($(cfg roles.council))
ROUNDS="$(cfg roles.council_rounds)"; ROUNDS="${ROUNDS:-2}"
status "running"

if ! done_phase council; then
  for k in "${COUNCIL[@]}"; do ensure_agent "plan-$k-$S" "$k"; done
  pids=()
  for k in "${COUNCIL[@]}"; do
    render herdr/prompts/propose.md "$k" "$JOB/tasks/propose-$k.md"
    run_task "plan-$k-$S" "$JOB/tasks/propose-$k.md" "$JOB/plans/$k.md" & pids+=($!)
  done
  ok=0; for p in "${pids[@]}"; do wait "$p" && ok=$((ok + 1)) || true; done
  [ $ok -ge 1 ] || fail "no council plan was written"
  if [ "$ROUNDS" -ge 2 ] && [ $ok -ge 2 ]; then
    pids=()
    for k in "${COUNCIL[@]}"; do
      [ -s "$JOB/plans/$k.md" ] || continue
      render herdr/prompts/critique.md "$k" "$JOB/tasks/critique-$k.md"
      run_task "plan-$k-$S" "$JOB/tasks/critique-$k.md" "$JOB/critiques/$k.md" & pids+=($!)
    done
    for p in "${pids[@]}"; do wait "$p" || true; done
  fi
  mark council
fi

# ---------------------------------------------------------------- B) judge
JUDGE="$(cfg roles.judge)"
if ! done_phase judge; then
  JNAME="plan-$JUDGE-$S"; ensure_agent "$JNAME" "$JUDGE"
  render herdr/prompts/judge.md "$JUDGE" "$JOB/tasks/judge.md"
  rm -f "$JOB/plan.json"
  run_task "$JNAME" "$JOB/tasks/judge.md" "$JOB/plan.json" || fail "judge did not write plan.json"
  python3 -c "import json;json.load(open('$JOB/plan.json'))" || fail "plan.json is not valid JSON"
  mark judge
fi

if [ "$(plan needs_human)" = "true" ] && [ ! -f "$JOB/ANSWERS.md" ]; then
  python3 -c "import json;q=json.load(open('$JOB/plan.json')).get('questions',[]);print('\n'.join('- '+x for x in q))" >"$JOB/QUESTIONS.md"
  status "waiting: questions in $JOB/QUESTIONS.md (answer with: ./pf answer $ID \"...\")"
  notify "[$ID] needs your input: $(tr '\n' ' ' <"$JOB/QUESTIONS.md")"
  exit 0
fi

# ---------------------------------------------------------------- build + QA loop
BUILDER="$(plan builder)"
cfg "agents.$BUILDER.kind" >/dev/null && [ -n "$(cfg "agents.$BUILDER.kind")" ] || BUILDER="$JUDGE"
QA="$(cfg roles.qa)"
if [ "$QA" = "$BUILDER" ]; then
  QA="$(cfg roles.qa_fallback)"
  if [ "$QA" = "$BUILDER" ]; then for k in "${COUNCIL[@]}"; do [ "$k" != "$BUILDER" ] && QA="$k" && break; done; fi
fi
BNAME="build-$BUILDER-$S"; QNAME="qa-$QA-$S"
MAXIT="$(cfg roles.max_build_iterations)"; MAXIT="${MAXIT:-3}"

if ! done_phase build; then
  ensure_agent "$BNAME" "$BUILDER"
  ensure_agent "$QNAME" "$QA"
  iter=1; outcome="FAIL"
  render herdr/prompts/build.md "$BUILDER" "$JOB/tasks/build.md"
  run_task "$BNAME" "$JOB/tasks/build.md" "$JOB/out/preview.png" || fail "builder produced no preview"
  while :; do
    render herdr/prompts/qa.md "$QA" "$JOB/tasks/qa-$iter.md" "ITER=$iter"
    run_task "$QNAME" "$JOB/tasks/qa-$iter.md" "$JOB/qa/iter-$iter.md" || fail "QA wrote no verdict"
    if head -1 "$JOB/qa/iter-$iter.md" | grep -q "PASS"; then outcome="PASS"; break; fi
    [ "$iter" -ge "$MAXIT" ] && break
    prev=$iter; iter=$((iter + 1))
    render herdr/prompts/fix.md "$BUILDER" "$JOB/tasks/fix-$iter.md" "ITER=$iter" "PREV=$prev"
    rm -f "$JOB/out/preview.png"
    run_task "$BNAME" "$JOB/tasks/fix-$iter.md" "$JOB/out/preview.png" || fail "builder fix produced no preview"
  done
  echo "$outcome $iter" >"$JOB/.build_result"
  mark build
fi
read -r OUTCOME ITERS <"$JOB/.build_result"

# ---------------------------------------------------------------- finalize (deterministic)
if ! done_phase finalize; then
  if [ ! -f "$JOB/out/model.3mf" ] && [ -f "$JOB/out/model.stl" ]; then
    python3 tools/make_3mf.py "$JOB/out/model.stl" --out "$JOB/out/model.3mf" --name "$ID" || true
  fi
  for f in front side iso; do
    [ -f "$JOB/out/views_$f.png" ] || hd_log "WARNING: views_$f.png missing"
  done
  if [ "${PF_SLICE:-1}" = 1 ]; then bash tools/slice.sh "$JOB" || true; fi
  mark finalize
fi

if ! done_phase summary; then
  render herdr/prompts/summary.md "$BUILDER" "$JOB/tasks/summary.md"
  run_task "$BNAME" "$JOB/tasks/summary.md" "$JOB/summary.md" || hd_log "no summary written"
  mark summary
fi

# ---------------------------------------------------------------- D) retrospective
JT="$(plan job_type)"
if ! done_phase metrics; then
  [ -f knowledge/runs.csv ] || echo "date,job,job_type,builder,qa,iterations,outcome" >knowledge/runs.csv
  echo "$(date +%F),$ID,$JT,$BUILDER,$QA,$ITERS,$OUTCOME" >>knowledge/runs.csv
  mark metrics
fi
if ! done_phase retro; then
  LIB="$(cfg roles.librarian)"; LNAME="lib-$LIB-$S"
  ensure_agent "$LNAME" "$LIB"
  render herdr/prompts/retro.md "$LIB" "$JOB/tasks/retro.md" "OUTCOME=$OUTCOME after $ITERS iteration(s)"
  run_task "$LNAME" "$JOB/tasks/retro.md" "$JOB/retro.md" || hd_log "retrospective not written"
  mark retro
fi

if [ "$OUTCOME" = PASS ]; then
  status "done: QA PASS after $ITERS iteration(s) - see $JOB/summary.md and $JOB/out/preview.png"
else
  status "done with QA FAIL after $ITERS iteration(s) - review $JOB/qa/ before printing"
fi
notify "[$ID] $(cat "$JOB/STATUS")"
