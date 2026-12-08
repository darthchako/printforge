# Tool change requests

The librarian proposes changes to `tools/` here; a person approves and applies them.

## [2026-12-06] from 20261206-205535-wall-hook-for-a-20-mm-towel-ra
1. **print_params.py – ironing on functional parts.** It sets `ironing_type: top`
   for any large flat top, including functional parts lying on their side, and the
   builder had to switch it off by hand. Proposal: no ironing by default for
   `--job-type functional` (the print-params skill already says "functional: no ironing").
2. **mesh_check.py – report-only actions.** Without `--export` it lists
   "centred on plate, Z min = 0" in `actions` even though nothing is written.
   Proposal: label them `would_do` (or a note "not saved, use --export") in report-only mode.
3. **render_views.py – installed-orientation views.** For parts exported in print
   orientation (lying on their side), front/side views are edge-on and only the ISO
   shows the hook profile (QA noted it). Proposal: an optional `--rotate` / `--up` flag
   so views can be rendered in the installed orientation.
4. **conductor (herdr/) – QA file missing.** The gemini QA agent stopped "done" without
   writing `qa/iter-1.md` and needed one nudge. Not a failure, but if it repeats,
   make the QA task file end with an explicit "write the file before you stop" line.

## [2026-12-06] from 20261206-223654-i-would-like-a-hanger-like-the
1. **render_views.py – top view for flat parts.** Front/side views of a flat
   part (7.2 mm thick hanger) are edge-on slivers, and skewed when the STL is
   rotated to fit the plate. The builder wrote its own `work/top_view.py`.
   Proposal: a `--views top` option (or auto-add a top view when Z extent
   < ~10 % of XY) that writes `views_top.png` and includes it on `preview.png`,
   optionally un-rotated by a `--rotate-z` angle. Raises the priority of
   request 3 above (second job in a row).
2. **make_3mf.py – text encoding.** Lines 88 and 92 open text files with
   `open(..., "w")` and no encoding. On this Windows machine that is cp1252, which
   fails on non-ASCII names. Proposal: add `encoding="utf-8"` to both.
3. **New helper – fit-to-plate rotation.** Both the builder's 0.5° XY-rotation
   search and the rod-sweep clearance check were written by hand. Proposal: a
   `mesh_check.py --fit-rotate` option that finds the smallest XY rotation
   that fits the safe zone and reports the angle.
