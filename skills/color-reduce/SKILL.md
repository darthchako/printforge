---
name: color-reduce
description: Reduce a textured/coloured mesh to at most max_colors filaments and write a painted 3MF for the AMS.
---

# Colour reduction (point H)

Ceiling: `multicolor.max_colors` in `config/printer.md` (5 on the current setup).
Loaded colours: `config/filaments.md`.

Two modes (the plan's `colors.mode`):

- **palette** – snap every triangle to the closest *loaded* filament (perceptual
  Lab distance). No spool swaps needed. Use by default.
- **kmeans** – find the N best colours for the model, then match each to the
  closest loaded filament *or* shelf spool, and list any suggested swaps in
  `summary.md`. Use when palette mode looks wrong (e.g. skin tones).

```
python tools/reduce_colors.py work/raw_scaled.glb --mode palette --n 5 --subdivide 1.0 --out-dir out/
python tools/make_3mf.py out/colored.ply --out out/model.3mf
```

`--subdivide 1.0` splits triangles to ≤ 1 mm edges first so colour borders are
not blocky. `reduce_colors.py` writes `out/colored.ply` (per-face colours),
`out/palette.json` (colour → slot) and a colour preview.

Rules:
- Merge colour islands smaller than `min_region_area_mm2` (the script does this).
- Fewer colours print faster and waste less filament in purge: if a colour covers
  < 2 % of the surface, consider dropping it and say so.
- Faces and eyes usually need black + white + a skin tone; check `palette.json`.
- After the first real multicolour print, record in LEARNINGS whether the slot
  mapping in Bambu Studio matched `palette.json`.
