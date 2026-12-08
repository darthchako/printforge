# Task: build
Role: builder `{{AGENT}}` · Job: `{{JOB}}`

Follow `{{JOB}}/plan.md`. Load the skills listed in `{{JOB}}/plan.json`
(see `skills/INDEX.md`). Work in `{{JOB}}/work/`, deliver to `{{JOB}}/out/`.
If `{{JOB}}/review/` exists, read every `round-*.md` in it (and open its images):
that is the person's feedback on earlier builds, and it outranks the plan.

Required outputs (definition of done in `AGENTS.md`):
- `out/model.stl` or, for multicolour, `out/model.3mf` (+ `out/colored.ply`)
- `out/report.json` from `tools/mesh_check.py`
- `out/views_front.png`, `out/views_side.png`, `out/views_iso.png`, `out/preview.png`
- `out/params.json`, `out/params.md` (skill print-params)
- `{{JOB}}/notes.md` with a `## Learnings` section

Look at `out/preview.png` yourself before finishing.
When everything is written, reply `DONE` and stop.
