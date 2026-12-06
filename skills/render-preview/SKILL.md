---
name: render-preview
description: Produce the three-angle PNG views and the preview sheet for a model (point F).
---

# Preview renders

```
python tools/render_views.py out/model.stl --out-dir out/            # single colour
python tools/render_views.py out/colored.ply --out-dir out/ --colors # multicolour
```

Writes `views_front.png`, `views_side.png`, `views_iso.png` and `preview.png`
(the three views on one sheet with dimensions and the plate outline).
Add `--jpg` for JPEG copies.

Open `preview.png` yourself (you can read images) and check it against the
request before saying you are done. If the model looks wrong, fix the model,
not the render.
