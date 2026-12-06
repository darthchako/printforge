---
name: remix-mesh
description: Modify an existing STL/3MF/STEP the person supplied (rescale, cut, add/remove features, combine).
---

# Remix an existing file

1. `python tools/mesh_check.py input/<file> --report-only` — know its size,
   watertightness and units first. Files in inches look 25.4× too small.
2. STEP files: load in build123d (`import_step`) and edit as CAD. This is far
   more precise than mesh edits.
3. Meshes: use trimesh in a script in `work/` (scaling, `slice_plane` to cut,
   boolean union/difference with `manifold3d` engine, adding text from a CAD
   part). Keep every step in the script so it is repeatable.
4. "Similar to this file" requests: describe the original's key dimensions in
   `plan.md`, then rebuild parametrically when the shape is simple — a clean
   rebuild beats a patched mesh.
5. Text or logo changes on a mesh ("change the name from X to Y"): locate the
   old feature (it is usually a raised or sunken region on one face), cut it
   away with a box difference down to the surrounding surface, then add the
   new text as a CAD extrusion of the same depth/height and font size, and
   union it. Render a close-up view of that face to check the result.
6. Respect licences: if the source file has one (e.g. from Printables/MakerWorld),
   note it in `summary.md`.
6. Finish with `mesh-repair` and `render-preview`.
