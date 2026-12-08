# Task: summary for the person
Role: `{{AGENT}}` · Job: `{{JOB}}`

Write `{{JOB}}/summary.md` (max 40 lines): what was built, final size, colours
and slots, the key print settings with reasons, estimated print time if
`out/model.gcode.3mf` exists, anything the person must do by hand (load a
spool, glue parts, check slot mapping), what changed in each review round
(`review/round-*.md`), and known risks. Link the files in
`out/` by relative path. When done, reply `DONE` and stop.
