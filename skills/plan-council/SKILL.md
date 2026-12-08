---
name: plan-council
description: Propose, critique or judge the plan for a PrintForge job. Use in the council and judge phases.
---

# Plan council

## Round 1 – propose (write `plans/<your-agent>.md`)
Look at the request and every file in `input/` (open images; for 3D files run
`python tools/mesh_check.py <file> --report-only`). Then write:

1. **Job type** – one row of the routing table in `config/models.md`.
2. **Interpretation** – what the person wants, including what they did not say
   (size, orientation, which side is the "front", must it fit something?).
   Requests often combine inputs. Give each file a role, using its note in
   `request.md` when there is one: the **base** to modify (a 3D file, or a render
   of the model to change), a **reference** (a photo showing where it must fit,
   a measurement, a drawing, a style example), or the **subject** to turn into
   3D. Only subjects go to a 3D generator; references inform dimensions and
   details. Edits like "change the name from X to Y" on a mesh mean cutting the
   old feature and adding a new one: say how (see `remix-mesh`). A photo plus a
   description asking to change its subject: classify the change as geometric
   or organic and route it as `image-to-mesh` step 1b says. If two inputs
   contradict each other, say which wins and why.
3. **Route** – step-by-step geometry route (CAD script / gen3d backend / mesh ops),
   naming the tools and skills. Any recognisable outline (animal, character,
   bow, logo) or a shape copied from a reference photo comes from tracing
   (`outline-2d`: the person's image, an emoji, or a generated mesh): name the
   source. Never plan "draw it with Bezier control points".
   When recreating from a reference, say which features must match it.
4. **Size and orientation** – final bounding box in mm and how it sits on the plate.
5. **Colour** – single, or multicolour with N ≤ `max_colors` and which slots.
6. **Print strategy** – layer height, supports, material (refer to `print-params`).
7. **Risks** – the 2–3 things most likely to go wrong, and how to detect them.
8. **Builder** – which agent should build it and why (check the scoreboard).
9. **Questions** – only if the plan would truly change with the answer.

Keep it under ~60 lines. Do not build anything.

## Round 2 – critique (write `critiques/<your-agent>.md`)
Read all `plans/*.md`. For each plan give a score 1–10 on: fidelity to the
request, printability, effort/risk. Name the single best idea in each plan and
the biggest flaw. End with the plan you would pick, possibly merged.

## Judge (write `plan.md` and `plan.json`)
Merge the best ideas into one plan using the same 9 headings. Then write
`plan.json` exactly in this shape (the conductor parses it):

```json
{
  "job_type": "functional | remix | figure | multicolor_figure | relief | hybrid",
  "builder": "claude | codex | gemini",
  "route": "cad | gen3d | remix | hybrid",
  "target_bbox_mm": [80, 40, 25],
  "colors": {"mode": "off | palette | kmeans", "n": 1},
  "material": "PLA",
  "skills": ["cad-parametric", "mesh-repair", "render-preview", "print-params"],
  "needs_human": false,
  "questions": []
}
```

Set `needs_human: true` only if the request is unbuildable without an answer
(the conductor will then pause the job and show `questions`).
