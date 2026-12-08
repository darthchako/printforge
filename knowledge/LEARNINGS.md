# Learnings

The project's memory. The librarian agent adds entries after each job; every
agent reads this before working. Keep entries short, specific and tested. When
an entry turns out wrong, strike it through and say why rather than silently
deleting it.

Format: `- [YYYY-MM-DD] [area] lesson. (job-id, confidence: high|medium|low)`

## Geometry and CAD
- [seed] [cad] Prefer build123d/CadQuery for parts with fillets, threads or STEP output; OpenSCAD for simple boolean shapes and anything the person may want to tweak by hand. (seed, confidence: medium)
- [seed] [cad] Add 0.2 mm clearance per side for parts that must fit together on a 0.4 mm nozzle. (seed, confidence: medium)
  - [2026-12-06] Scope: printed part to printed part. A printed cradle/clip that drops onto a *bought* round part (towel rail, pipe) whose real diameter varies needs ~0.4 mm/side, with the diameter as a top-level param. (20261206-205535-wall-hook-for-a-20-mm-towel-ra, not test-printed yet, confidence: low)
- [2026-12-06] [cad] build123d: a Face from a **clockwise** polygon (shapely output is often CW) extrudes toward −Z, so features placed at Z = W/2 (e.g. screw holes) silently miss the part. Run `shapely.geometry.polygon.orient(poly, 1.0)` before `Wire.make_polygon`, and assert the bbox Z range right after the extrude. (20261206-205535-wall-hook-for-a-20-mm-towel-ra, confidence: high)
- [2026-12-06] [cad] Extruded-profile parts (brackets, hooks): fillet the 2D profile in shapely (`buffer(+R).buffer(-R)` rounds concave roots, `buffer(-R).buffer(+R)` rounds convex tips) before extruding; it is more robust than build123d 3D fillets on acute lip tips. Rounding a tip shortens it (here the lip crest dropped from H≈43 to 39.5), so set the lip height *after* rounding and measure it. (20261206-205535-wall-hook-for-a-20-mm-towel-ra, confidence: medium)
  - [2026-12-06] Side effect: `buffer(+R).buffer(-R)` also **fills holes and slots narrower than 2R** (eye holes, grooves) and the V between close spikes (horn/ear, mane cusps). Apply decorative cuts *after* rounding, and build small spikes as separate polygons unioned on, rounded with R ≤ 1.2 mm. (20261206-223654-i-would-like-a-hanger-like-the, confidence: high)
- [2026-12-06] [cad] Rod hooks (hangers): wrap the hook ring past 180° (here 0°–190°, tip 10 mm below the rod centre) and run the far side straight down as the neck, giving a vertical entry slot as wide as the inner diameter. Verify by sweeping a rod-sized disc along the real insertion path and asserting zero overlap with the body. **Never subtract the rod corridor from the part**: in iteration 1 that silently deleted the retaining lip and QA failed the build. (20261206-223654-i-would-like-a-hanger-like-the, confidence: high)
- [2026-12-06] [cad] Decorative silhouettes on flat parts (animal heads, logos): QA judges likeness from the outer contour. Draw it with cubic Béziers, keep cut-outs to smooth closed shapes (almond eye): straight or kinked slots read as cracks. A gap between a head and the arc below it reads as an open mouth; shift the head or bridge it with a convex filler. (20261206-223654-i-would-like-a-hanger-like-the, confidence: medium)
- [2026-12-06] [cad] On a screw plate, keep concave root fillets clear of the countersink envelopes: web edge ≥ fillet R + countersink radius from each screw axis. M4: Ø4.5 clearance + 90° countersink Ø8.6, 8 mm plate leaves ~6 mm backing. (20261206-205535-wall-hook-for-a-20-mm-towel-ra, confidence: medium)

## Image / text to 3D
- [seed] [gen3d] Generators produce a better mesh from a clean, front-facing image on a plain background. Crop and remove the background before sending. (seed, confidence: medium)
- [seed] [gen3d] Tripo is the default backend (API v3). gen3d.py sends pbr=false (PBR maps are useless for printing) and texture=true only with --texture, so single-colour jobs spend fewer credits. Check the first real call and note the credits used. (seed, confidence: medium)
- [2026-12-06] [gen3d] Tripo v3 verified on the real API: text-to-model, model v3.1-20260211, texture=false, face_limit 150000 -> 65 s, 10 credits, 4.1 MB GLB. (manual test, confidence: high)
- [2026-12-06] [gen3d] Untextured Tripo GLBs carry one flat material colour, not per-vertex colours; pflib now treats that as "no colour". Tripo output is ~1 unit tall (metres-like): always scale with mesh_check --target-height. (manual test, confidence: medium)
- [seed] [gen3d] Figures under ~60 mm tall lose facial detail at 0.4 mm nozzle; suggest 0.2 mm nozzle or a larger size. (seed, confidence: medium)

## Repair and printability
- [seed] [repair] Run mesh_check with --orient auto, then compare overhang_ratio across orientations before adding supports. (seed, confidence: medium)
  - [2026-12-06] Exception: a functional part whose print orientation is chosen for strength (e.g. a bracket on its side so layers run along the bending load) should be exported from CAD already in print orientation and checked *without* `--orient auto`, which may stand it upright. State installed vs print axes in `params.md` so QA measures the right one. (20261206-205535-wall-hook-for-a-20-mm-towel-ra, confidence: medium)
- [2026-12-06] [repair] Large flat parts longer than the plate: rotate in XY before export. A 264 mm hanger fits the P2S at 32–34.5° (AABB ~221 × 221 mm); search the angle in 0.5° steps on the 2D convex hull. State true vs rotated size in `params.md`. (20261206-223654-i-would-like-a-hanger-like-the, confidence: high)
- [2026-12-06] [render] `render_views.py` front/side views of flat parts are edge-on slivers (and skewed when the STL is rotated to fit the plate), so QA cannot judge the shape. For flat parts add a top-down, unrotated `out/views_top.png` and put it on `preview.png`. Confirms the wall-hook job's render note. (20261206-223654-i-would-like-a-hanger-like-the, confidence: high)
- [2026-12-06] [tooling] Python on this Windows machine defaults to cp1252: `open(p, "w")` with →, ², Ø raises UnicodeEncodeError *after* truncating the file (params.md came out empty). Always pass `encoding="utf-8"` or run with `PYTHONUTF8=1`. (20261206-223654-i-would-like-a-hanger-like-the, confidence: high)
- [2026-12-06] [repair] `mesh_check.py` without `--export` only reports: actions such as "centred on plate" are not written back to the STL. (20261206-205535-wall-hook-for-a-20-mm-towel-ra, confidence: high)

## Colour
- [seed] [colour] Paint after the final subdivision; painting then subdividing loses the paint. (seed, confidence: high)
- [seed] [colour] The painted 3MF stores filament slot numbers per triangle (Bambu `paint_color`). Unverified until the first real print: confirm slot mapping in Bambu Studio on the first multicolour job and record the result here. (seed, confidence: low)

## Slicing and printing
- [seed] [slicer] Bambu Studio CLI multicolour slicing has been unreliable in some versions; if it fails, open out/model.3mf in the GUI, check the slot mapping, slice and send from there. (seed, confidence: medium)

## Routing
- (librarian adds which model did best per job type, with evidence)
