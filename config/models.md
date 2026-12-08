# Models, agents and routing

Which LLM does what. The YAML block is read by `herdr/conductor.py`; the tables
below it are read by the judge agent when it assigns the build. The librarian
agent updates the **Scoreboard** after every job, so routing gets better with
use (point D).

```yaml
# Agent CLIs that herdr will start. `kind` must be a kind herdr recognises
# (check with: herdr agent start --help). `args` are passed after `--`.
# `command` = the program name when it differs from the agent name (PATH check).
# `enabled: false` switches a model off everywhere (council, builder, QA...)
# without deleting its settings. Toggle from PowerShell:
#   .\pf.ps1 agents --disable codex      .\pf.ps1 agents --enable codex
# Jobs run unattended, so every agent needs a mode that runs shell commands
# without asking. "auto" (claude, agy) lets a safety classifier approve routine
# actions and still asks before risky ones; "acceptEdits" is NOT enough (it
# approves file edits only: the first real job stalled at the builder's first
# python command). If an agent still asks, the conductor notifies you
# (PF_NOTIFY_URL) and waits until you answer in its herdr pane.
# Full bypass (claude --dangerously-skip-permissions, agy
# --dangerously-skip-permissions) only in its own user account, VM or container.
agents:
  claude:
    kind: claude
    enabled: true
    args: ["--permission-mode", "auto"]
    strengths: [planning, judging, python, cadquery, build123d, vision-qa]
  codex:
    kind: codex
    enabled: false
    args: ["--full-auto"]
    strengths: [python, openscad, geometry-math, scripting]
  gemini:
    # Gemini through Google's Antigravity CLI. herdr integration: antigravity-cli;
    # the command is `agy`. If the self-test says the kind is wrong, it prints
    # the kinds your herdr accepts: put the right one here.
    kind: antigravity-cli
    command: agy        # program name, used to check it is on PATH
    enabled: true
    args: ["--mode", "auto"]   # agy --help: --mode accept-edits|auto|plan
    strengths: [vision-qa, image-understanding, long-context]
  # opencode can drive any other model (DeepSeek, Kimi, Qwen, a local Ollama model...)
  # opencode:
  #   kind: opencode
  #   enabled: true
  #   args: []
  #   strengths: [cheap-drafts]

roles:
  council: [claude, codex, gemini]   # A) everyone proposes, then critiques (disabled agents are skipped)
  council_rounds: 2                  # 1 = propose only, 2 = propose + critique
  judge: claude                      # writes the final plan and picks the builder (B)
  qa: gemini                         # must differ from the builder; the conductor swaps if equal
  qa_fallback: claude
  librarian: claude                  # updates knowledge/*.md after each job (D)
  max_build_iterations: 3          # QA verdicts per build (and per review round)
  human_review: true                 # pause after QA so you approve or revise (pf approve / pf revise);
                                     # a request can override it with `review: off` (pf go --review off)
  prompt_timeout_ms: 1800000         # 30 min per agent turn

# 3D generation backends used by tools/gen3d.py (organic shapes, figures, image input).
gen3d:
  default: tripo
  backends:
    tripo:
      type: tripo_api
      api_key_env: TRIPO_API_KEY
      base_url: "https://openapi.tripo3d.ai/v3"   # international site; China: https://openapi.tripo3d.com/v3
      model: "v3.1-20260211"                       # see developers.tripo3d.com; v2.5 is retired
      geometry_quality: "standard"                 # "detailed" = finer shape, more credits
      texture_quality: "standard"                  # only used when colour is requested (--texture)
    meshy:
      type: meshy_api
      api_key_env: MESHY_API_KEY
    local:
      type: command
      # Any local generator (Hunyuan3D, TRELLIS 2, ComfyUI workflow...). Placeholders:
      # {image} {prompt} {out}. It must write a GLB/OBJ/STL to {out}.
      command: "python C:/hunyuan3d/run.py --image {image} --out {out}"
```

## Routing table (judge reads this)

Only agents with `enabled: true` can be picked. When a row's default builder is
disabled, the judge picks the best enabled agent instead.

| Job type | Typical input | Geometry route | Default builder | Why |
|---|---|---|---|---|
| Functional / mechanical part (bracket, box, adapter, holder) | description, sketch, measurements | Parametric CAD: build123d/CadQuery or OpenSCAD script | codex or claude | Exact dimensions, editable, always watertight |
| Remix of an existing file | STL/3MF/STEP + "make it like this but…" | Mesh ops (scale, cut, boolean, add text) or STEP→CAD edit | claude | Needs careful reasoning about the source file |
| Figure / character / bust / organic shape | photo or description | gen3d backend → repair → scale → base | claude (orchestrates tools) | LLMs cannot sculpt organic shapes in code; a 3D generator can |
| Multicolour figure | photo | gen3d with texture → colour reduction → painted 3MF | claude | Needs texture-to-filament mapping |
| Lithophane / relief / sign / logo | image, text | heightmap or 2D extrude in code | codex | Pure geometry maths |
| Flat part with a recognisable shape (hanger topper, keychain, cookie cutter, silhouette sign) | photo, reference, description | CAD frame + traced outline (`outline-2d`: person's image, emoji or gen3d side view), extrude | claude | Shapes typed as coordinates come out unrecognisable; tracing a designed source does not |
| Hybrid (organic + functional, e.g. figure on a stand with a screw hole) | mixed | gen3d for organic part + CAD for functional part, boolean union | claude | Two routes merged |

## Scoreboard (librarian updates this)

| Job type | Builder | Jobs | First-pass QA pass | Avg iterations | Notes |
|---|---|---|---|---|---|
| functional | codex | 0 | – | – | |
| functional | claude | 2 | 50 % (1/2) | 1.5 | 20261206-205535-wall-hook-for-a-20-mm-towel-ra: wall hook, build123d; QA gemini 9/10 fidelity, 10/10 printability. 20261206-223654-i-would-like-a-hanger-like-the: flat hanger with unicorn top + script name, shapely+build123d; iter 1 FAIL (hook lip cut away, unicorn unclear), iter 2 PASS 8/10 fidelity, 10/10 printability |
| figure | claude | 0 | – | – | |

When one builder clearly beats another for a job type after ~5 jobs, the
librarian changes the *Default builder* column above and writes why in
`knowledge/LEARNINGS.md`.
