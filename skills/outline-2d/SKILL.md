---
name: outline-2d
description: Get a recognisable 2D outline (animal, character, bow, logo, or a reference object's shape) by tracing an image, emoji or mesh, never by typing coordinates. Use for flat decorative parts and silhouettes on functional parts.
---

# Organic 2D outlines

**Never hand-type coordinates or Bezier control points for a shape people must
recognise** (an animal, a character, a bow, a logo, a heart with style). An LLM
drawing blind produces blobby, lumpy outlines that nobody recognises: the first
unicorn hanger came out like a seahorse and QA scored fidelity 4/10. Simple
geometric parts (bars, rings, hooks, slots) are still fine in CAD code.

Trace instead, with `tools/trace_outline.py` (run `--help`):

## 1. Get a source (in this order)
1. **The person's own image** of that subject in `input/` (or one added at review).
2. **An emoji**: a professional, instantly readable design.
   `python tools/trace_outline.py "emoji:unicorn face" --height 60 --mirror --out work/unicorn.json --preview work/unicorn.png`
   Use the Unicode name (unicorn face, ribbon, cat face, dog face, rocket, star,
   red heart, rabbit face, dinosaur...). Try 2–3 candidates and pick the one whose
   silhouette alone reads best. Emoji art belongs to the font maker: fine for
   personal prints; for anything sold, say so in `summary.md`.
3. **A 3D generator, seen from one side**: `tools/gen3d.py --prompt "..."` (costs
   credits), then `trace_outline.py work/raw.glb --view side`. Try `--view front`
   too and pick the more readable one.
4. None fits: state it in the plan and continue with the best available. The
   person can supply an image at the review step.

## 2. Trace and look
- `--height`/`--width` set the size in mm. `--mirror` turns it to face the other way.
- Busy photo or screenshot: `--pick x,y` (a pixel on the subject; keeps only
  the connected area under it) and `--crop`. `--fill-holes` closes lettering or
  colour patches inside the subject but keeps real openings.
- **Open the preview PNG and look at it.** Write one line in `notes.md`: what
  you see without context. If that is not the subject, try another source.
- A `thin_area_mm2` warning means horn, tail or ear tips under ~1.6 mm wide: make
  the outline bigger or thicken them (`buffer(+0.6)` on that part).

## 3. Use it in CAD
```python
import json
from shapely.geometry import shape
from shapely import affinity
d = json.load(open("jobs/<id>/work/unicorn.json", encoding="utf-8"))
uni = shape(d["geometry"])                      # MultiPolygon in mm, min corner at 0,0
uni = affinity.translate(uni, x0, y0)           # place it
part = frame.union(uni).buffer(1).buffer(-1)    # union with >= 5 mm overlap, round the joint
```
- Notches that cut deep into a joint or a load path (an open mouth over the hook)
  weaken the part: close them (`buffer(+r).buffer(-r)`) or move the outline.
- `--regions N` gives the emoji or drawing's colour areas (mane, horn, eye). Use
  them as 0.6–1.0 mm raised or engraved details, or as AMS colours when the
  colour mode allows. Details make the silhouette read far better than an
  outline alone.

## 4. Recreating an object from a reference photo
Trace the reference itself (`--pick` on it, `--fill-holes`) and keep the traced
outline next to your design: the curves, end shapes, notches and proportions
come from it, not from primitives. A photo taken at an angle is in perspective:
use the trace for character and take real dimensions from the plan. Before
finishing, render your top view and the traced reference side by side at the
same scale (`work/compare.png`) and fix what differs.
