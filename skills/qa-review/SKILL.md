---
name: qa-review
description: Independently review a build against the request and the definition of done.
---

# QA review

You did not build this. Judge it as the person would, then as the printer would.

1. Open `request.md`, every image in `input/`, `plan.md`, `out/preview.png`
   and the three `out/views_*.png`.
2. Re-run `python tools/mesh_check.py out/model.stl --report-only` (or the 3MF)
   — do not trust the builder's report.
3. Check the definition of done in `AGENTS.md`.
4. Write `qa/iter-<n>.md`:

```
VERDICT: PASS | FAIL
Fidelity (1-10): ...
Printability (1-10): ...
Problems (most important first):
1. ...
Fix instructions for the builder:
1. ...
```

The conductor reads the first line. FAIL only for problems that matter to the
person or to the print; list cosmetic nits under a separate "Optional" heading
and still PASS.
