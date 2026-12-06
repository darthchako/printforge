# Architecture decisions

## D1 – Agents or skills? (point C) → hybrid: few role agents, many skills

**Decision.** Use a small, fixed set of *role* agents and put all *know-how* in
skills.

- An **agent** in PrintForge is a model running in its own herdr pane with its
  own fresh context. We create one only when we need either a *different model*
  or an *independent context*:
  - council members (different models → different ideas)
  - judge (reads everything, decides)
  - builder (does the work; the model is picked per job)
  - QA reviewer (must not be the builder, so the work does not grade itself)
  - librarian (turns job notes into lasting knowledge)
- A **skill** (`skills/<name>/SKILL.md`) is how-to knowledge: CAD, image-to-mesh,
  repair, colour reduction, print parameters, previews. Every model can load any
  skill, so the knowledge lives in one place and improves once for all models.

**Why not one agent per task** (a "CAD agent", a "colour agent"…): the same
knowledge would be copied into several prompts and drift apart; every new task
type would need a new agent; and routing would be fixed instead of chosen per
job from the scoreboard.

**Why not one model with skills only:** the planning debate (point A) and the
independent QA both depend on different models disagreeing with each other.

**Revisit when:** a skill grows so large that it crowds the builder's context
(split it), or a job type needs a tool only one CLI has (then that becomes a
dedicated agent).

## D2 – Files, not chat, are the interface between agents
Agents communicate only through files in the job folder. Pane scrollback is for
watching, not for passing results. This makes every job reproducible and lets
the conductor verify each phase by checking that a file exists.

## D3 – Markdown with a YAML block for configuration
`config/*.md` are readable by people and by agents, and the scripts read only
the fenced YAML block. One file, no drift between docs and config.
