# PrintForge

Automated 3D-model factory for a **Bambu Lab P2S**, run by several LLM agents
inside **herdr**. Give it an image, a description or an existing 3D file; it
returns a model ready to print, three preview renders, tuned print settings and
(optionally) a ≤ 5-colour painted 3MF for the AMS.

```
request ──► council (Claude · Codex · Gemini propose, then critique)   A
        ──► judge writes plan.md/plan.json and picks the builder        B
        ──► builder (best model for the job type + skills)              B, C
        ──► QA by a different model ──► fix loop (max 3)
        ──► previews (3 views + sheet) · print params · colour reduction F, G, H
        ──► optional Bambu Studio CLI slice
        ──► librarian updates knowledge/ and the routing scoreboard     D
```

Everything runs on Windows (PowerShell), macOS and Linux. The logic is Python;
`pf.ps1` (Windows) and `pf` (macOS/Linux) are thin launchers.

## Quick start (Windows PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\pf.ps1 selftest --tools     # pipeline works without any LLM
.\pf.ps1 dryrun               # whole job with a fake herdr, no tokens
# inside a herdr pane, in this folder:
.\pf.ps1 selftest             # herdr + every agent CLI
.\pf.ps1 go --image photo.jpg --desc "bust of my dad" --size "120 mm tall" --colors kmeans
.\pf.ps1 watch                # or: drop folders into inbox\
```

On macOS/Linux use `./pf` instead of `.\pf.ps1`.

## Where things live

| Path | What |
|---|---|
| `AGENTS.md` | rules every agent follows (CLAUDE.md / GEMINI.md point here) |
| `config/printer.md` | machine parametrization: build volume, nozzle, **max_colors**, slicer path, defaults |
| `config/filaments.md` | spools loaded now (slots 1–5) and on the shelf |
| `config/models.md` | agent CLIs, roles, routing table, scoreboard, 3D-generator backends |
| `knowledge/` | LEARNINGS, decisions, print feedback, runs.csv — the project's memory |
| `skills/` | how-to knowledge every model can load |
| `herdr/` | `conductor.py` (runs a job; all herdr commands are in its `Herdr` class), prompts, `selftest.py` |
| `tools/` | Python pipeline: mesh_check, render_views, reduce_colors, make_3mf, print_params, gen3d, slice |
| `tests/` | fake herdr + dry run |
| `jobs/<id>/` | everything about one job; `out/` holds the deliverables |

See the setup guide for the full step-by-step.
