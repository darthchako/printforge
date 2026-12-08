---
name: qa-review
description: Independently review a build against the request and the definition of done.
---

# QA review

You did not build this. Judge it as the person would, then as the printer would.

1. **Blind look first.** Before reading anything else, open `out/preview.png`
   and the `out/views_*.png` and write one line: what is this object, and what
   does any figure on it depict? If a stranger would not name the requested
   subject (a unicorn, a bow...), that is a fidelity FAIL.
   Then open `request.md`, every image in `input/`, `plan.md` and, if present,
   `review/round-*.md` (the person's own feedback: every point there must be
   fixed, and it outranks the plan).
2. Re-run `python tools/mesh_check.py out/model.stl --report-only` (or the 3MF)
   — do not trust the builder's report.
3. Check the definition of done in `AGENTS.md`.
4. Write `qa/iter-<n>.md`:

```
VERDICT: PASS | FAIL
Blind look: <what a stranger sees>
Fidelity (1-10): ...
Design (1-10): ...
Printability (1-10): ...
Person's feedback (review rounds only): <each point: fixed / not fixed>
Problems (most important first):
1. ...
Fix instructions for the builder:
1. ...
```

The conductor reads the first line. FAIL only for problems that matter to the
person or to the print; list cosmetic nits under a separate "Optional" heading
and still PASS.

**Design** is how good it looks as a product: smooth, deliberate curves (no
lumps, sawtooth edges, kinks or stray slits), consistent widths, clean joints,
balanced proportions. Ask: next to the reference in `input/`, or next to a
popular model of this kind on MakerWorld, would the person pick this one?
**FAIL when Design < 7, or when the reference is clearly nicer.**
When a shape is unrecognisable or lumpy because it was drawn as coordinates,
the fix instruction is to trace it (skill `outline-2d`), not to "draw better
Beziers".
