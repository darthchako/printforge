# Task: fix after QA (iteration {{ITER}})
Role: builder `{{AGENT}}` · Job: `{{JOB}}`

QA failed the build. Read `{{JOB}}/qa/iter-{{PREV}}.md` and fix every problem in
"Fix instructions". Regenerate all outputs in `{{JOB}}/out/` (model, report,
views, preview, params). Add what you learned to `{{JOB}}/notes.md`.
When done, reply `DONE` and stop.
