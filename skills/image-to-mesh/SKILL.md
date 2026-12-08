---
name: image-to-mesh
description: Turn a photo or description into an organic mesh (figures, busts, animals) with a 3D generator, then make it printable.
---

# Image or text to mesh

LLMs cannot sculpt organic shapes in code. Use a 3D generator through
`tools/gen3d.py` and spend your effort on preparing the input and fixing the output.

0. Several photos of the same subject: pick the clearest front view for
   generation and use the others to check proportions in the renders.
1. **Prepare the image** (in `work/`): crop to the subject, plain background,
   front-facing, good light. If the request is text only, write a precise
   prompt: subject, pose, style ("stylised figurine", "realistic bust"),
   "single object, no base, neutral pose, full body".
1b. **Photo + a requested change** ("like this, but with a hat", "...with a
   keyring hole"). Image-to-model takes **no text** (Tripo ignores the prompt
   when an image is sent), so the change never comes from the generator.
   Classify the change first and say which class in the plan:
   - **Geometric / functional** (hole, loop, base or stand, magnet pocket, flat
     back, text, cut-away, scale one part): generate from the *unchanged* photo,
     then apply the change with mesh ops or a CAD part unioned/subtracted
     (`remix-mesh`, `cad-parametric`). Route `hybrid`. Best likeness.
   - **Organic, to the subject itself** (pose, expression, clothing, an added
     accessory that must look sculpted): write a text prompt that describes the
     subject *as seen in the photo* (species/person type, proportions, colours,
     style, distinctive features) plus the change, and use `--prompt`. Likeness
     to the photo drops: list it as a risk and compare the renders against the
     photo. If an accessory is simple (hat, crown, bow), consider generating it
     separately with `--prompt` and unioning it onto the photo-based mesh
     instead: it keeps the likeness.
   - Both: do the organic part first, then the geometric part.
   - **Flat part** (hanger, keychain, sign, cookie cutter): the "organic" piece
     is a 2D outline. Use skill `outline-2d` (trace an image, emoji or a
     generated mesh's side view), not a 3D generation.
   No image-editing backend is configured, so do not plan to edit the photo.
2. **Generate**:
   `python tools/gen3d.py --image work/clean.png --out work/raw.glb`
   or `--prompt "..."`. Add `--texture` only for multicolour jobs (it costs more
   credits). The backend comes from `config/models.md` (default: Tripo, which
   needs `TRIPO_API_KEY`); `--backend local` uses your own generator. The run
   writes `work/raw.gen3d.json` with the task id and credits used: mention the
   credits in `notes.md`.
3. **Inspect** `work/raw.glb` with `tools/render_views.py`. Regenerate (max 3
   attempts, vary the image or prompt) if the shape is clearly wrong. Note what
   changed the result in `notes.md`.
4. **Make printable**:
   `python tools/mesh_check.py work/raw.glb --repair --orient auto --target-height <mm> --out out/report.json --export out/model.stl`
5. **Figures**: add a base if the contact area is small (a 2–3 mm disc or
   plinth unioned at the feet) and say so in the plan. Thin parts (fingers,
   swords, tails) under 1.5 mm will break: thicken or warn.
6. Multicolour: keep the textured GLB and go to `color-reduce`.
7. Run `render-preview`.
