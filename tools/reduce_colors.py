#!/usr/bin/env python3
"""Reduce a coloured/textured mesh to at most N filament colours (point H).

Modes
  palette  snap each triangle to the closest LOADED filament (config/filaments.md)
  kmeans   find the N best colours, then match them to loaded + shelf spools and
           report suggested spool swaps

  python tools/reduce_colors.py work/raw_scaled.glb --mode palette --n 5 \
        --subdivide 1.0 --out-dir out/

Writes out/colored.ply (per-face colour + slot) and out/palette.json.
Preview it with: python tools/render_views.py out/colored.ply --colors --out-dir out/
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402


def subdivide_to(mesh, max_edge, face_budget):
    while True:
        t = mesh.tris
        longest = max(np.linalg.norm(t[:, i] - t[:, (i + 1) % 3], axis=1).max() for i in range(3))
        if longest <= max_edge or len(mesh.faces) * 4 > face_budget:
            return mesh
        mesh = pflib.subdivide_uniform(mesh)


def merge_small_islands(faces, labels, areas, min_area, rounds=4):
    adj = pflib.face_adjacency(faces)
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    n = len(faces)
    for _ in range(rounds):
        same = labels[adj[:, 0]] == labels[adj[:, 1]]
        e = adj[same]
        g = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
        ncomp, comp = connected_components(g, directed=False)
        comp_area = np.bincount(comp, weights=areas, minlength=ncomp)
        small = comp_area[comp] < min_area
        if not small.any():
            break
        # for each small face, vote among neighbours with a different label
        diff = adj[labels[adj[:, 0]] != labels[adj[:, 1]]]
        changed = 0
        new = labels.copy()
        for a, b in ((0, 1), (1, 0)):
            src, dst = diff[:, a], diff[:, b]
            m = small[src]
            # take neighbour label of the biggest-area neighbouring component
            for f, nb in zip(src[m], dst[m]):
                if comp_area[comp[nb]] > comp_area[comp[f]]:
                    new[f] = labels[nb]
                    changed += 1
        labels = new
        if not changed:
            break
    return labels


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mesh")
    ap.add_argument("--mode", choices=["palette", "kmeans"], default="palette")
    ap.add_argument("--n", type=int, help="max colours (default: multicolor.max_colors)")
    ap.add_argument("--subdivide", type=float, default=0.0, help="split triangles to this max edge (mm) first")
    ap.add_argument("--face-budget", type=int, default=1_500_000)
    ap.add_argument("--min-area", type=float, help="merge colour islands smaller than this (mm²)")
    ap.add_argument("--out-dir", default="out")
    a = ap.parse_args(argv)

    pcfg = pflib.printer_cfg()
    mc = pcfg.get("multicolor", {})
    max_colors = int(mc.get("max_colors", 5))
    n = min(a.n or max_colors, max_colors)
    min_area = a.min_area if a.min_area is not None else float(mc.get("min_region_area_mm2", 4))
    fil = pflib.filaments_cfg()
    loaded = fil.get("slots", [])[:max_colors]
    shelf = fil.get("shelf", [])

    mesh = pflib.load_mesh(a.mesh)
    if mesh.per_face_rgb() is None:
        raise SystemExit("mesh has no colour/texture information")
    if a.subdivide > 0:
        mesh = subdivide_to(mesh, a.subdivide, a.face_budget)
    rgb = mesh.per_face_rgb().astype(float)
    lab = pflib.rgb_to_lab(rgb)
    areas = mesh.face_areas()

    suggestions = []
    if a.mode == "palette":
        cands = loaded
        cand_lab = pflib.rgb_to_lab(np.array([pflib.hex_to_rgb(s["hex"]) for s in cands]))
        d = ((lab[:, None, :] - cand_lab[None]) ** 2).sum(-1)
        labels = d.argmin(1)
        # keep only the n most used if fewer colours are wanted than loaded
        use = np.bincount(labels, weights=areas, minlength=len(cands))
        keep = np.argsort(-use)[:n]
        mask = np.full(len(cands), np.inf)
        mask[keep] = 0
        labels = (d + mask[None]).argmin(1)
        slots = [dict(cands[i]) for i in range(len(cands))]
    else:
        from sklearn.cluster import KMeans
        from scipy.optimize import linear_sum_assignment
        # Weight faces by area, but damp large uniform regions so small, important
        # details (eyes, logos) still get a cluster of their own.
        q = np.round(lab / 6).astype(np.int64)
        _, inv = np.unique(q, axis=0, return_inverse=True)
        inv = inv.ravel()
        bin_area = np.bincount(inv, weights=areas)
        w = areas / np.sqrt(bin_area[inv])
        km = KMeans(n_clusters=n, n_init=4, random_state=0).fit(lab, sample_weight=w)
        centres = km.cluster_centers_
        pool = [dict(s, _src="loaded") for s in loaded] + [dict(s, _src="shelf") for s in shelf]
        pool_lab = pflib.rgb_to_lab(np.array([pflib.hex_to_rgb(s["hex"]) for s in pool]))
        cost = ((centres[:, None] - pool_lab[None]) ** 2).sum(-1)
        r, c = linear_sum_assignment(cost)
        cluster_to_pool = dict(zip(r, c))
        labels_k = km.labels_
        slots, labels = [], np.zeros(len(labels_k), int)
        free_slots = [s["slot"] for s in loaded]
        chosen = [pool[cluster_to_pool[k]] for k in range(n)]
        used_loaded = {p["slot"] for p in chosen if p["_src"] == "loaded"}
        swap_targets = [s for s in free_slots if s not in used_loaded]
        for k in range(n):
            p = dict(chosen[k])
            if p["_src"] == "shelf":
                tgt = swap_targets.pop(0)
                suggestions.append(f"Load '{p['name']}' into slot {tgt} (replaces "
                                   f"'{next(s['name'] for s in loaded if s['slot'] == tgt)}')")
                p["slot"] = tgt
            p.pop("_src", None)
            slots.append(p)
            labels[labels_k == k] = k

    labels = merge_small_islands(mesh.faces, labels, areas, min_area)
    slot_ids = np.array([s["slot"] for s in slots])
    mesh.face_slot = slot_ids[labels]
    mesh.face_colors = np.array([pflib.hex_to_rgb(slots[i]["hex"]) for i in labels], np.uint8)
    mesh.uv = mesh.texture = mesh.vertex_colors = None

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pflib.save_ply(mesh, out / "colored.ply")
    total = areas.sum()
    used = []
    for i, s in enumerate(slots):
        ar = float(areas[labels == i].sum())
        if ar > 0:
            used.append({"slot": int(s["slot"]), "name": s.get("name", ""), "hex": s["hex"],
                         "material": s.get("material", ""), "area_mm2": round(ar, 1),
                         "percent": round(100 * ar / total, 1)})
    used.sort(key=lambda x: x["slot"])
    low = [u for u in used if u["percent"] < 2]
    pflib.dump_json({"mode": a.mode, "max_colors": max_colors, "n_requested": n,
                     "slots_used": used, "suggested_swaps": suggestions,
                     "tiny_colours_consider_dropping": low, "faces": int(len(mesh.faces))},
                    out / "palette.json")
    print((out / "palette.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
