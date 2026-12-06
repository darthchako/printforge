#!/usr/bin/env python3
"""Slice a finished job with the Bambu Studio command line (optional step of point G).

  python tools/slice.py jobs/<job-id>

Uses config/printer.md (printer.slicer.*) for the binary and presets, and the
overrides in out/params.json. Writes out/model.gcode.3mf and out/slice.log.
If the CLI fails (multicolour CLI slicing is unreliable in some Bambu Studio
versions) open out/model.3mf in the Bambu Studio window instead; the job is
complete without this step. Always exits 0.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 1:
        raise SystemExit(__doc__)
    job = Path(argv[0])
    out = job / "out"
    logf = out / "slice.log"
    sl = pflib.printer_cfg().get("printer", {}).get("slicer", {})

    def skip(msg):
        print(msg)
        logf.write_text(msg + "\n", encoding="utf-8")
        return 0

    binary = sl.get("binary") or "bambu-studio"
    exe = binary if Path(binary).exists() else shutil.which(binary)
    if not exe:
        return skip(f"slicer '{binary}' not found; skipping (set printer.slicer.binary in config/printer.md)")
    prof = Path(sl.get("profiles_dir") or "")
    if not str(sl.get("profiles_dir") or "") or not prof.exists():
        return skip("printer.slicer.profiles_dir is not set or does not exist; skipping")

    model = out / "model.3mf"
    if not model.exists():
        model = out / "model.stl"
    params = json.loads((out / "params.json").read_text(encoding="utf-8"))
    material = params.get("material", "PLA")

    fils = []
    for s in sorted(params.get("filament_slots", []), key=lambda s: s["slot"]):
        m = s.get("material", material)
        cand = prof / "filament" / f"Bambu {m} Basic @BBL P2S.json"
        if not cand.exists():
            cand = prof / "filament" / f"Generic {m} @BBL P2S.json"
        fils.append(str(cand))

    cmd = [exe,
           "--load-settings", f"{prof / 'machine' / (sl['machine_preset'] + '.json')};"
                              f"{prof / 'process' / (sl['process_preset'] + '.json')}",
           "--load-filaments", ";".join(fils),
           *[f"--{k}={v}" for k, v in params.get("overrides", {}).items()],
           "--slice", "0",
           "--export-3mf", str(out / "model.gcode.3mf"),
           str(model)]
    with open(logf, "w", encoding="utf-8") as fh:
        fh.write(" ".join(cmd) + "\n\n")
        fh.flush()
        r = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT)
    if r.returncode == 0 and (out / "model.gcode.3mf").exists():
        print(f"sliced: {out / 'model.gcode.3mf'}")
    else:
        print(f"slicing failed (code {r.returncode}) - see {logf}; open {model} in Bambu Studio instead")
    return 0


if __name__ == "__main__":
    sys.exit(main())
