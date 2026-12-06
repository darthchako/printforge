# Task: judge
Role: judge `{{AGENT}}` · Job: `{{JOB}}`

Read `{{JOB}}/request.md`, `{{JOB}}/input/`, all `{{JOB}}/plans/*.md` and
`{{JOB}}/critiques/*.md`, the routing table and scoreboard in `config/models.md`,
and `knowledge/LEARNINGS.md`.
Write `{{JOB}}/plan.md` and `{{JOB}}/plan.json` exactly as the judge section of
`skills/plan-council/SKILL.md` describes. Pick the builder ONLY from these
enabled agents: {{AVAILABLE}}. Colour mode for this job: `{{COLORS}}`
(ask = decide yourself but never exceed max_colors; off = single colour).
When both files are written, reply `DONE` and stop.
