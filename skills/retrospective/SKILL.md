---
name: retrospective
description: Librarian skill - turn one job's notes, QA results and metrics into lasting knowledge (point D).
---

# Retrospective

Inputs: the whole job folder, especially `notes.md`, `qa/*.md`, `plan.json`,
`critiques/`, and `knowledge/runs.csv`.

1. **LEARNINGS.md** – add 0–5 entries. Only lessons that would change what an
   agent does next time, with job id and confidence. Upgrade the confidence of
   an existing entry when this job confirms it; strike through one it disproved.
2. **config/models.md → Scoreboard** – update the row for (job type, builder):
   jobs, first-pass QA pass rate, average iterations. If one builder now clearly
   wins a job type (≥ 5 jobs), change the routing table's default and explain.
3. **Skills** – if a skill was wrong or missing a step, edit that `SKILL.md`
   directly (small, precise edits). If a new repeatable procedure appeared
   twice in different jobs, create a new skill and add it to `skills/INDEX.md`.
4. **Tools** – do not edit tools; list proposed tool changes in
   `knowledge/tool-requests.md` for the person to approve.
5. Write `retro.md` in the job folder listing exactly what you changed.

Never change `config/printer.md` or `config/filaments.md`: those describe the
physical machine and only the person changes them.
