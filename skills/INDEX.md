# Skills index

Open only what your task needs. Each skill is a folder with a `SKILL.md`.
Claude Code also loads them natively through `.claude/skills` (a link to this
folder, or a copy refreshed at each job on drives without links); other CLIs read them because AGENTS.md tells them to.

| Skill | Use when | Used by |
|---|---|---|
| `plan-council` | proposing, critiquing or judging a plan | council, judge |
| `cad-parametric` | functional parts, exact dimensions, text, lithophanes | builder |
| `outline-2d` | recognisable flat shapes (animal, bow, logo) or a reference object's outline: trace, never type coordinates | council, builder |
| `image-to-mesh` | figures, organic shapes, anything from a photo | builder |
| `remix-mesh` | the input is an existing STL/3MF/STEP to modify | builder |
| `mesh-repair` | every mesh before it leaves the builder | builder, QA |
| `color-reduce` | multicolour jobs (≤ max_colors filaments) | builder |
| `render-preview` | making the 3 views and preview sheet | builder, QA |
| `print-params` | choosing slicer settings | builder, judge |
| `qa-review` | reviewing a build | QA |
| `retrospective` | turning job notes into knowledge | librarian |
