---
name: print-params
description: Choose optimal Bambu Studio settings for this model on the P2S (point G).
---

# Print parameters

1. Generate a baseline from the geometry and the job type:
   `python tools/print_params.py out/report.json --job-type <type> --material PLA --out-dir out/`
   This writes `params.json` (Bambu Studio keys, used by `tools/slice.py`) and
   `params.md` (the same settings, each with a one-line reason).
2. Review and adjust with judgment. The script is rule-based; you know the
   context. Typical adjustments:
   - figures: 0.12 mm layers, tree supports, `seam_position: back`, 2 walls
   - functional: 4 walls, 35–50 % gyroid infill, 0.20 mm layers, no ironing
   - flat tops that show: `ironing_type: top`
   - tall thin parts: brim 5 mm, slower outer walls
   - multicolour: prime tower on; put colour changes at fewer layers if possible
3. Every change you make goes in `params.md` with its reason.
4. Optional slice: `python tools/slice.py jobs/<id>` (needs Bambu Studio installed).
   It writes `out/model.gcode.3mf` with time and filament estimates when it works.

Learnings about settings that worked on real prints belong in `notes.md`.
