# PrintForge – development handoff

Read this first when you are working ON PrintForge (changing code, skills,
config or docs), not running a job. It records how the project was built, what
is verified, how to test, and what is still open. Keep it current: when you
finish a change, update the "Status" and "Open items" sections.

Last updated: 2026-12-06 (Claude Code session: first real job post-mortem, herdr 0.9.5 state fix, auto modes).

## The owner's setup

- Windows, PowerShell, project at `D:\CODE\ia-projects\printforge`, Python venv in `.venv`.
  **D: is an exFAT removable drive**: no junctions or symlinks (see quirks).
- herdr **desktop app** (not the TUI). Its PowerShell panes set **no** `HERDR_*`
  variables; the conductor detects herdr by calling the herdr CLI instead.
- Printer: Bambu Lab P2S, AMS with 4 slots + external spool = 5 colours.
- Agents: Claude Code (`claude`), Gemini through Google's Antigravity CLI
  (`agy`, herdr kind `antigravity-cli`). Codex is installed in config but
  `enabled: false` (no subscription).
- 3D generator: Tripo API v3 (`TRIPO_API_KEY` set with `setx`). Bambu Studio at
  `C:/Program Files/Bambu Studio/bambu-studio.exe`.
- The owner writes in Spanish and English; answer in the language they use.

## Goals (the owner's original points)

A. several models debate the plan · B. the best model builds · C. agents vs
skills (decided: few role agents, many skills, see `knowledge/decisions.md`) ·
D. learn in md files · E. input → print-ready model · F. 3 views + preview PNG ·
G. optimal printer parameters · H. optional reduction to ≤ 5 colours, with
printer parameters in a separate md (`config/printer.md`).
Plus: fully automated in herdr, runnable from the herdr GUI.

## Architecture

```
pf.ps1 / pf  ->  pf.py (CLI: new, go, run, answer, status, follow, watch,
                  feedback, learn, agents, setup, selftest, dryrun)
                     |
                     v
              herdr/conductor.py   Job.run(): council -> judge -> build/QA loop
                     |              -> finalize -> summary -> metrics -> retro
                     |   Herdr class = every herdr CLI call (only place to fix flags)
                     v
              herdr agents in tabs of a per-job herdr workspace ("space")
              each gets a task file rendered from herdr/prompts/*.md
              and must WRITE a file; the conductor checks the file exists
                     |
                     v
              tools/*.py (mesh_check, render_views, reduce_colors, make_3mf,
              print_params, gen3d, slice, cfg, demo_mesh) ; pflib.py = shared
```

- Agents talk only through files in `jobs/<id>/` (decision D2).
- Config = markdown with a fenced YAML block (`config/*.md`); scripts read the
  YAML only (decision D3). `tools/cfg.py` reads one key.
- `AGENTS.md` = rules for pipeline agents (CLAUDE.md and GEMINI.md point to it).
- Skills in `skills/*/SKILL.md`; `.\pf.ps1 setup` links `.claude/skills` (junction).
- The librarian agent edits `knowledge/`, skills and the scoreboard in
  `config/models.md`; it must never edit `config/printer.md` or `filaments.md`.

## How to test (run after every change)

```powershell
.\pf.ps1 selftest --tools     # Python pipeline, no AI
.\pf.ps1 dryrun               # whole job with tests/mock_herdr.py, no tokens
.\pf.ps1 selftest             # inside herdr: real herdr + each enabled agent writes a file
```

The dry run must end with `QA PASS after 2 iteration(s)` (the fake QA fails
iteration 1 on purpose). `tests/mock_herdr.py` simulates herdr 0.9.5 (same JSON
shapes, e.g. `result.agent.agent_status`). Scenarios, set before `pf dryrun`
(`$env:MOCK_BLOCK = "claude"`; clear with `Remove-Item Env:MOCK_BLOCK`):

- `MOCK_STALL=claude` – Windows "prompt typed but not submitted": expect one
  "pressing Enter" per Claude task and no nudges.
- `MOCK_BLOCK=claude` (or `antigravity-cli`) – each agent of that kind opens a
  permission dialog on its first task: expect "waiting for input" + "dialog
  answered" and still QA PASS, with no nudges.
- `MOCK_RESUME=1` – runs the job, rolls it back to "judge done", runs it again: the
  second run must close the first run's workspace and pass again.

When the mock answers differently from real herdr, the dry run proves nothing:
copy real answers (`herdr agent get <name>`) into the mock when herdr changes. Test outputs go to `results/` (git-ignored); jobs to `jobs/<id>/`.

## Status: verified on the owner's machine

- [x] Python pipeline (`selftest --tools`): trimesh, colour demo, 3MF, preview, params, slicer path
- [x] Tripo text-to-model on the real API: 65 s, 10 credits, 4.1 MB GLB; render of that GLB works
- [x] herdr reachable from the GUI's PowerShell panes; workspace + tab creation
- [x] Gemini via `agy` (kind `antigravity-cli`) receives a prompt and writes a file
- [x] `selftest` 9 ok / 0 failed (after the Enter fix for Claude)
- [x] first real job (`Wall hook...`, `jobs/20261206-205535-...`): council (2 plans + 2 critiques) and judge
      worked well (good merged plan). **Build failed**: see "First real job" below. Fixed; resume pending.
- [x] dry run after the fixes: normal, `MOCK_STALL=claude`, `MOCK_BLOCK=claude`, `MOCK_BLOCK=antigravity-cli`,
      `MOCK_RESUME=1` (all QA PASS, no spurious nudges)
- [x] first real job resumed after the fixes: QA PASS after 1 iteration (fidelity 9, printability 10)
- [ ] Tripo image-to-model (only text-to-model tested)
- [ ] photo + requested change ("like this, but..."): routing rules added in `image-to-mesh` step 1b and
      `plan-council`; untested on a real job. Image-to-model takes no text, so the change is either a mesh/CAD
      edit (geometric) or a text prompt describing the photo + change (organic, lower likeness)
- [ ] Bambu Studio reading the per-triangle `paint_color` in our 3MF (fallback: `model_colored.obj`)
- [ ] Bambu Studio CLI slicing (`tools/slice.py`) and the Bambu key names in `params.json`
- [x] `agy` auto-approve flag: `--mode auto` (also `--dangerously-skip-permissions`); now in `config/models.md`
- [ ] Claude `--permission-mode auto` and agy `--mode auto` in a real `selftest` (the selftest now makes each
      agent run a python command, which is what the first job stalled on)

## First real job: what went wrong (2026-12-06)

1. Claude ran with `--permission-mode acceptEdits`: file edits are approved, **shell commands are not**. The
   builder's first `python ...` opened "Do you want to proceed?" and sat there.
2. herdr 0.9.5 reports the state as `result.agent.agent_status`; the conductor read `result.state` /
   `result.agent.state`, so every state was `unknown`. It never saw `working` or `blocked`: council and judge
   worked only because `prompt --wait` returned after they had finished. For the builder it sent 3 nudges at
   once (herdr refused them: `agent_blocked`) and failed within seconds instead of notifying.
3. The old self-test only asked agents to *write* a file, which acceptEdits allows, so it passed 9/9.
4. The mock herdr answered in the same wrong shape as the conductor expected, so the dry run passed too.
5. `.claude/skills` was still the zip's symlink stub: `pf setup` had not run, and on exFAT it cannot make a
   junction anyway.

Fixes: `Herdr.STATE_PATHS` reads `agent_status`; `agent_prompt` returns `refused` on `agent_blocked`;
`run_task` waits for a human on `blocked` (notifies, saves the dialog to `work/<agent>.blocked.txt`, not
counted as a try, time limit paused), gives `unknown` a 2-min grace, and nudges only idle/done agents. Agents
use auto modes. Selftest requires a python command and reports dialogs. Mock speaks herdr 0.9.5 and has a lock
(parallel council calls lost each other's state). Resuming a job closes the job's previous herdr workspace and
starts fresh agents; job workspaces are labelled `pf <job name>`. Selftest closes its workspace when all
pass (old ones, w2...w9 on 2026-12-06, must be closed by hand). `pf setup` falls back to a copy of skills/.

## Known Windows / herdr quirks (already handled)

| Quirk | Handling |
|---|---|
| herdr GUI panes have no `HERDR_*` env vars | `conductor.herdr_reachable()` falls back to `herdr workspace list` |
| Claude Code on Windows: herdr types the prompt but Enter is not registered (`agent_prompt_stalled`) | `Herdr.agent_prompt` presses Enter via `agent send-keys`, then `wait_until_settled` |
| `setx` values are not seen by an already-running herdr | restart herdr fully after `setx` |
| CLIs ask "trust this folder" per folder | run each CLI once in the project folder |
| zip symlinks break on Windows | `pf setup` creates `.claude/skills` as a junction |
| Windows console encoding | `pflib` reconfigures stdout/stderr to UTF-8; all file I/O uses `encoding="utf-8"` |
| Untextured Tripo GLB = one flat colour | `pflib._from_trimesh` treats it as "no colour" |
| Tripo output is ~1 unit tall | always scale with `mesh_check.py --target-height` |
| herdr 0.9.5 state field is `result.agent.agent_status` | `Herdr.STATE_PATHS` (keeps older names as fallback) |
| herdr refuses `agent prompt` while a dialog is open (`agent_blocked`) | `run_task` waits for a human, then resends |
| `acceptEdits` blocks every shell command | agents use `auto` modes; selftest checks a python command |
| exFAT drive: `mklink /J` fails ("Local NTFS volumes are required") | `pflib.link_skills` copies skills/ to `.claude/skills` (marker `.copied-by-printforge`), refreshed at each job start |
| Editing conductor.py while a job runs has no effect on that job | the running process keeps the old code; resume the job to pick up changes |

## Open items / ideas (in rough priority order)

1. Run `.\pf.ps1 selftest` (real herdr) to confirm both auto modes run a command unattended; then resume
   the towel-rail job (`.\pf.ps1 run 20261206-205535-wall-hook-for-a-20-mm-towel-ra`) and watch build -> QA
   -> summary -> retro. Fix whatever the agents trip over (prompts in `herdr/prompts/`, skills).
2. Verify the painted 3MF in Bambu Studio on the first multicolour job; record the result in LEARNINGS.
3. Tripo multiview-to-model when the owner supplies several photos of one object.
4. Optional: send to printer (e.g. a Bambu MCP server) behind a human approval.
5. Golden test jobs in `tests/golden/` to measure routing/skill changes.
6. Cost tracking per job (tokens, Tripo credits) in `knowledge/runs.csv`.

## Conventions

- All commands the owner runs are PowerShell; no bash, no `\` line continuations in docs or skills.
- Logic in Python (cross-platform); `pf.ps1` / `pf` are thin launchers.
- New herdr calls go in the `Herdr` class only. New agent CLI = an entry in
  `config/models.md` (`kind`, `command`, `enabled`, `args`).
- Keep `tests/mock_herdr.py` in step with any new herdr call, so `pf dryrun` keeps passing.
- A setup guide for the owner exists as a Claude Doc (claude.ai); this file is for developers.
