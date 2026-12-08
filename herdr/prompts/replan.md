# Task: re-plan after the person's review (round {{ROUND}})
Role: judge `{{AGENT}}` · Job: `{{JOB}}`

The person rejected the current design and asked for a new plan. Read
`{{JOB}}/review/round-{{ROUND}}.md` (and its images in `review/round-{{ROUND}}/`),
the earlier `review/round-*.md`, `request.md`, `input/`, the current `plan.md`,
the latest `qa/iter-*.md`, and look at `out/preview.png` and `out/views_*.png`.

Fix the cause, not the symptoms: if a shape looks bad because of how it was
made, change how it is made (skills in `skills/INDEX.md`; `outline-2d` for
recognisable outlines). Write a new `{{JOB}}/plan.md` and `{{JOB}}/plan.json`
as the judge section of `skills/plan-council/SKILL.md` describes. Start
`plan.md` with `## What changes and why`, one line per feedback point. Pick the
builder ONLY from these enabled agents: {{AVAILABLE}}. Colour mode: `{{COLORS}}`.
When both files are written, reply `DONE` and stop.
