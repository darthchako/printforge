---
name: cad-parametric
description: Build functional or precise parts as code (build123d, CadQuery or OpenSCAD) and export a watertight STL.
---

# Parametric CAD

1. Write the model as a script in `work/` with every dimension as a named
   parameter at the top (the person may want to tweak it later). Copy the
   final script to `out/source.py` or `out/source.scad`.
2. Choose the library:
   - **build123d / CadQuery** (Python): fillets, chamfers, threads, STEP export.
     Export: `export_stl(part, "out/model.stl", tolerance=0.01, angular_tolerance=0.1)`.
   - **OpenSCAD**: simple CSG, quick text. Export:
     `openscad -o out/model.stl work/model.scad`. Set `$fn` ≥ 96 for visible curves.
   - **Recognisable organic outlines** (animal, character, bow, logo) are never
     typed as coordinates or Beziers: trace them with skill `outline-2d`
     (`tools/trace_outline.py`) and union the result. Same for recreating an
     object from a reference photo: trace the reference.
3. Design for FDM on the P2S:
   - minimum wall 1.2 mm (3 lines at 0.4 mm); minimum feature 0.8 mm
   - put the largest flat face on the plate; avoid overhangs > 45° or add a chamfer
   - holes printed vertically come out ~0.2 mm undersize: add it
   - mating parts: 0.2 mm clearance per side; press fit: 0.1 mm
   - text: ≥ 0.6 mm deep/high, ≥ 5 mm tall letters
   - screw holes: M3 clearance 3.4 mm, M3 heat-set insert 4.0–4.2 mm;
     M4 clearance 4.5 mm, 90° countersink Ø8.6 mm (keep fillets clear of it)
   - drop-in fit on a *bought* part (rail, pipe): ~0.4 mm/side, diameter as a param
   - parts printed on their side for strength: export the STL already in print
     orientation and do not run `--orient auto`; write installed vs print axes
     in `params.md`
   - extruding a 2D profile (build123d): make the polygon counter-clockwise
     (`shapely.geometry.polygon.orient(poly, 1.0)`), otherwise it extrudes
     toward −Z; assert the bbox right after the extrude
   - shapely rounding (`buffer(+R).buffer(-R)`) fills holes/slots narrower
     than 2R: cut decorative holes and grooves *after* rounding
   - hooks that hang on a rod: wrap past 180° and leave a straight entry slot;
     check by sweeping a rod-sized disc along the insertion path (assert zero
     overlap). Never subtract the corridor from the part: it removes the lip
   - flat parts longer than the plate: rotate in XY (0.5° search on the
     convex hull) and give true and rotated size in `params.md`
   - text: build123d `Text(..., font_path=...)` takes any TTF; measure the cap
     height (Segoe Script Bold: ≈ 0.76 × font_size)
   - write every text file with `encoding="utf-8"` (Windows defaults to
     cp1252 and truncates the file on →, ², Ø)
4. Run `python tools/mesh_check.py out/model.stl --out out/report.json`. Without
   `--export` it only reports; its actions (e.g. centring) are not saved.
5. Run `render-preview`.

Record any dimension trick that worked or failed in `notes.md`.
