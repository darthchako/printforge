# PrintForge – instructions for every agent

> **No task file from the conductor?** Then you are not a pipeline agent: you
> are a development session working on PrintForge itself (for example Claude
> Code in VS Code). Stop reading here and read `docs/DEVELOPMENT.md` instead.

You are one agent in PrintForge, an automated pipeline that turns a request
(an image, a description, or an existing 3D file) into a model that is ready to
print on a **Bambu Lab P2S**. Several different LLMs work on each job, each in
its own herdr pane. A conductor (`herdr/conductor.py`) gives you one task
at a time through a task file.

## Ground rules

1. **Read your task file first.** It tells you your role, the job folder and
   the exact files you must write. Write those files; the conductor checks for
   them. When you have written them, stop and wait: do not start the next phase
   yourself.
2. **Read before you work:**
   - `config/printer.md` – machine limits and defaults (never hard-code them)
   - `config/filaments.md` – the colours loaded right now
   - `knowledge/LEARNINGS.md` – what earlier jobs discovered. Follow it.
   - `skills/INDEX.md` – then open only the skills your task needs.
3. **Stay inside the job folder** (`jobs/<job-id>/`) for all outputs. Shared
   tools live in `tools/`; improve them only when your task says so.
4. **Use the tools, don't reinvent them.** `tools/mesh_check.py`,
   `tools/render_views.py`, `tools/reduce_colors.py`, `tools/make_3mf.py`,
   `tools/print_params.py`, `tools/gen3d.py`, `tools/trace_outline.py`. Run any of them with `--help`.
5. **Commands:** run tools as `python tools/<tool>.py ...` (one line, no `\`
   line continuations: the machine may be Windows/PowerShell). Use forward
   slashes in paths.
6. **Units are millimetres.** Z is up. The model sits on the plate at Z = 0.
7. **Be honest in your outputs.** If something failed or you guessed, say so in
   the file you write. A wrong "PASS" costs a failed print.
8. **Record discoveries.** Anything you learn that would make the next job
   faster or better goes in `jobs/<job-id>/notes.md` under `## Learnings`.
   The librarian promotes the good ones to `knowledge/`. Never edit
   `knowledge/` yourself unless you are the librarian.

## Job folder layout

```
jobs/<job-id>/
  request.md          what the person asked for (+ options: size, colours, material)
  input/              images, reference files
  tasks/              task files the conductor writes for each agent
  plans/<agent>.md    council proposals (round 1)
  critiques/<agent>.md council critiques (round 2)
  plan.md + plan.json final plan from the judge
  work/               builder scratch space (scripts, intermediate meshes)
  out/                deliverables: model.stl / model.3mf, views_*.png, preview.png,
                      params.json, params.md, report.json
  qa/iter-<n>.md      QA verdicts (numbered across the whole job)
  REVIEW.md           what the person should look at (written when the job pauses for review)
  review/round-<n>.md the person's feedback on a build (+ images in review/round-<n>/);
                      it outranks plan.md and QA. review/APPROVED = accepted
  notes.md            learnings from this job
  summary.md          final summary for the person
```

## Definition of done (what QA checks)

- `out/model.stl` (single colour) or `out/model.3mf` (multicolour) exists
- `tools/mesh_check.py` reports `watertight: true` and `fits_bed: true`
- the size matches the request (or the plan's chosen size)
- `out/preview.png` plus three `out/views_*.png` exist and look like the request
- `out/params.json` and `out/params.md` exist
- multicolour jobs use at most `multicolor.max_colors` colours
