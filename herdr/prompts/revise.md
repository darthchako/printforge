# Task: revise after the person's review (round {{ROUND}})
Role: builder `{{AGENT}}` · Job: `{{JOB}}`

The person looked at the result and wrote `{{JOB}}/review/round-{{ROUND}}.md`.
Images they attached are in `{{JOB}}/review/round-{{ROUND}}/`: open every one.
Read the earlier `review/round-*.md` too; their points still apply.

Their feedback outranks `plan.md` and QA: apply every point. If a point would
make the part unprintable or weak, do the closest safe thing and say so.
Start from the current design (`out/source.*`, `work/`) and keep what they did
not mention. If the feedback shows the method was wrong (for example a shape
drawn as coordinates that does not read), change the method: see the skills in
`skills/INDEX.md` (`outline-2d` for recognisable outlines).

Regenerate every output in `{{JOB}}/out/` (model, report, views, preview,
params). In `{{JOB}}/notes.md` add `## Review round {{ROUND}}` listing each of
their points and what you did. Look at `out/preview.png` yourself before
finishing. When done, reply `DONE` and stop.
