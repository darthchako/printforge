#!/usr/bin/env bash
# Slice a finished job with the Bambu Studio CLI (optional step of point G).
#   bash tools/slice.sh jobs/<job-id>
# Uses config/printer.md (slicer.*) for presets and out/params.json overrides.
# Writes out/model.gcode.3mf and out/slice.log. If the CLI fails (multicolour
# CLI slicing is unreliable in some Bambu Studio versions) open out/model.3mf
# in the GUI instead; the job is still complete without this step.
set -uo pipefail
JOB="${1:?usage: slice.sh jobs/<job-id>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CFG="python3 $ROOT/tools/cfg.py $ROOT/config/printer.md"
BIN="$($CFG printer.slicer.binary)"
PROFILES="$($CFG printer.slicer.profiles_dir)"
MACHINE="$($CFG printer.slicer.machine_preset)"
PROCESS="$($CFG printer.slicer.process_preset)"
OUT="$JOB/out"

command -v "$BIN" >/dev/null 2>&1 || [ -x "$BIN" ] || { echo "slicer '$BIN' not found; skip slicing" | tee "$OUT/slice.log"; exit 0; }
[ -n "$PROFILES" ] || { echo "printer.slicer.profiles_dir not set in config/printer.md; skip slicing" | tee "$OUT/slice.log"; exit 0; }

MODEL="$OUT/model.3mf"; [ -f "$MODEL" ] || MODEL="$OUT/model.stl"

# filament presets: one per slot used, in slot order
FILS=$(python3 - "$OUT/params.json" "$PROFILES" <<'EOF'
import json, sys, pathlib
p = json.load(open(sys.argv[1])); prof = pathlib.Path(sys.argv[2])
mat = p.get("material", "PLA")
names = []
for s in sorted(p.get("filament_slots", []), key=lambda s: s["slot"]):
    m = s.get("material", mat)
    cand = prof / "filament" / f"Bambu {m} Basic @BBL P2S.json"
    if not cand.exists():
        cand = prof / "filament" / f"Generic {m} @BBL P2S.json"
    names.append(str(cand))
print(";".join(names))
EOF
)

# per-key overrides from params.json -> --key=value flags
FLAGS=()
while IFS= read -r line; do FLAGS+=("$line"); done < <(python3 -c "
import json
for k,v in json.load(open('$OUT/params.json'))['overrides'].items(): print(f'--{k}={v}')")

set -x
"$BIN" \
  --load-settings "$PROFILES/machine/$MACHINE.json;$PROFILES/process/$PROCESS.json" \
  --load-filaments "$FILS" \
  "${FLAGS[@]}" \
  --slice 0 \
  --export-3mf "$OUT/model.gcode.3mf" \
  "$MODEL" >"$OUT/slice.log" 2>&1
rc=$?
set +x
if [ $rc -eq 0 ] && [ -f "$OUT/model.gcode.3mf" ]; then
  echo "sliced: $OUT/model.gcode.3mf"
else
  echo "slicing failed (rc=$rc) - see $OUT/slice.log; open $MODEL in Bambu Studio instead"
fi
exit 0
