#!/usr/bin/env bash
# Check that everything PrintForge needs works on this machine.
#   bash herdr/selftest.sh            # tools + herdr + every agent in config/models.md
#   bash herdr/selftest.sh --tools    # only the Python pipeline (no herdr needed)
set -uo pipefail
PF_ROOT="$(cd "$(dirname "$0")/.." && pwd)"; export PF_ROOT
cd "$PF_ROOT"
pass=0; failn=0
ok()  { echo "  ✔ $*"; pass=$((pass + 1)); }
bad() { echo "  ✘ $*"; failn=$((failn + 1)); }

echo "1. Python pipeline"
python3 -c "import numpy, matplotlib, PIL, yaml, scipy, sklearn" 2>/dev/null && ok "core packages" || bad "pip install -r requirements.txt"
python3 -c "import trimesh" 2>/dev/null && ok "trimesh (GLB/OBJ import, repair)" || bad "trimesh missing: pip install 'trimesh[easy]' (needed for GLB from 3D generators)"
T=$(mktemp -d)
python3 tools/demo_mesh.py --out-dir "$T" >/dev/null &&
python3 tools/mesh_check.py "$T/figure.ply" --repair --orient auto --target-height 70 --export "$T/s.ply" --out "$T/r.json" >/dev/null &&
python3 tools/reduce_colors.py "$T/s.ply" --mode palette --subdivide 1.5 --out-dir "$T/o" >/dev/null &&
python3 tools/make_3mf.py "$T/o/colored.ply" --out "$T/o/model.3mf" >/dev/null &&
python3 tools/render_views.py "$T/o/colored.ply" --colors --out-dir "$T/o" >/dev/null &&
python3 tools/print_params.py "$T/r.json" --job-type multicolor_figure --palette "$T/o/palette.json" --out-dir "$T/o" >/dev/null &&
ok "demo figure -> check -> 5 colours -> 3MF -> preview -> params ($T/o/preview.png)" || bad "pipeline demo failed (run the commands in this script by hand to see why)"
command -v openscad >/dev/null && ok "openscad" || echo "  · openscad not found (optional, for OpenSCAD builds)"
python3 -c "import build123d" 2>/dev/null && ok "build123d" || echo "  · build123d not found (optional, recommended for CAD builds)"
BIN="$(python3 tools/cfg.py config/printer.md printer.slicer.binary)"
command -v "$BIN" >/dev/null 2>&1 || [ -x "$BIN" ] && ok "slicer: $BIN" || echo "  · slicer '$BIN' not found (optional: jobs stop at a 3MF you open in Bambu Studio)"
[ "${1:-}" = "--tools" ] && { echo; echo "$pass ok, $failn failed"; exit $failn; }

echo "2. herdr"
[ "${HERDR_ENV:-}" = 1 ] && ok "running inside herdr" || { bad "not inside a herdr pane - start herdr and run this from a pane"; echo "$pass ok, $failn failed"; exit 1; }
command -v jq >/dev/null && ok "jq" || bad "install jq"
source herdr/lib.sh
read -r WS ROOTPANE < <(hd_workspace_create) && [ -n "$WS" ] && [ "$WS" != null ] && ok "workspace create -> $WS" || bad "workspace create (check 'herdr workspace --help', fix hd_workspace_create in herdr/lib.sh)"
PANE="$(hd_tab_create "$WS")" && [ -n "$PANE" ] && [ "$PANE" != null ] && ok "tab create -> $PANE" || bad "tab create (fix hd_tab_create in herdr/lib.sh)"

echo "3. agents (each gets one tiny prompt)"
for key in $(python3 -c "
import sys; sys.path.insert(0,'tools'); import pflib
print(' '.join(pflib.models_cfg()['agents'].keys()))"); do
  P="$(hd_tab_create "$WS")"; hd_pane_run "$P" "cd '$PF_ROOT'"; sleep 1
  kind="$(python3 tools/cfg.py config/models.md "agents.$key.kind")"
  read -r -a args <<<"$(python3 tools/cfg.py config/models.md "agents.$key.args")"
  name="selftest-$key-$RANDOM"
  if hd_agent_start "$name" "$kind" "$P" "${args[@]}"; then
    HD_TIMEOUT_MS=180000 st="$(hd_agent_prompt "$name" "Reply with the single word PRINTFORGE_OK and nothing else.")"
    if hd_agent_read "$name" 30 | grep -q PRINTFORGE_OK; then ok "$key ($kind) answered [state: $st]"
    else bad "$key ($kind) did not answer (state: $st) - look at its pane: login needed? trust-folder prompt?"; fi
    hd_agent_stop "$name"
  else
    bad "$key: 'herdr agent start --kind $kind' failed - is the CLI installed and logged in? (herdr agent start --help lists kinds)"
  fi
done
echo
echo "$pass ok, $failn failed. Close the selftest workspace ($WS) from herdr when done."
exit $failn
