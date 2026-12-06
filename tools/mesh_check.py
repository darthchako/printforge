#!/usr/bin/env python3
"""Check (and optionally repair, scale and orient) a mesh for printing on the
printer described in config/printer.md.

Examples
  python tools/mesh_check.py in.stl --report-only
  python tools/mesh_check.py raw.glb --repair --orient auto --target-height 120 \
        --export out/model.stl --out out/report.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402
from pflib import Mesh  # noqa: E402

ORIENTATIONS = {  # name -> rotation matrix (which original direction ends up pointing down)
    "-Z_down(original)": np.eye(3),
    "+Z_down": np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]]),
    "+Y_down": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]]),
    "-Y_down": np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]]),
    "+X_down": np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]]),
    "-X_down": np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]]),
}


def weld(mesh: Mesh, decimals: int = 5) -> Mesh:
    fc = mesh.per_face_rgb()
    key = np.round(mesh.vertices, decimals)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    out = Mesh(uniq, inv.reshape(-1)[mesh.faces], face_colors=fc, face_slot=mesh.face_slot)
    return pflib.drop_degenerate(out)


def repair(mesh: Mesh) -> tuple[Mesh, list[str]]:
    log = []
    n0 = len(mesh.faces)
    mesh = weld(mesh)
    log.append(f"welded vertices, removed {n0 - len(mesh.faces)} degenerate faces")
    if pflib.trimesh is not None:
        tm = pflib.trimesh.Trimesh(mesh.vertices, mesh.faces, process=False)
        if mesh.face_colors is not None:
            tm.visual.face_colors = np.c_[mesh.face_colors, np.full(len(mesh.faces), 255, np.uint8)]
        tm.update_faces(tm.unique_faces())
        tm.remove_unreferenced_vertices()
        pflib.trimesh.repair.fix_normals(tm)
        if not tm.is_watertight:
            pflib.trimesh.repair.fill_holes(tm)
            log.append("trimesh fill_holes")
        fc = np.asarray(tm.visual.face_colors)[:, :3] if mesh.face_colors is not None else None
        mesh = Mesh(tm.vertices, tm.faces, face_colors=fc)
        log.append("trimesh fix_normals")
    elif mesh.volume() < 0:
        mesh.faces = mesh.faces[:, ::-1]
        log.append("flipped inverted winding")
    return mesh, log


def overhang_stats(mesh: Mesh, threshold_deg: float = 45.0):
    n = mesh.face_normals()
    a = mesh.face_areas()
    zmin = mesh.vertices[:, 2].min()
    fz = mesh.tris[:, :, 2].max(1)
    on_bed = (n[:, 2] < -0.99) & (fz - zmin < 0.3)
    over = (n[:, 2] < -np.cos(np.radians(threshold_deg))) & ~on_bed
    total = a.sum() or 1.0
    return float(a[over].sum() / total), float(a[on_bed].sum()), float(a[over].sum())


def choose_orientation(mesh: Mesh):
    scores = []
    for name, R in ORIENTATIONS.items():
        m = Mesh(mesh.vertices @ np.asarray(R, float).T, mesh.faces)
        if np.linalg.det(R) < 0:
            m.faces = m.faces[:, ::-1]
        ratio, contact, over_area = overhang_stats(m)
        h = m.extents()[2]
        score = over_area - 0.5 * contact + 0.01 * h * h
        scores.append((score, name, ratio, contact))
    scores.sort()
    return scores


def place_on_bed(mesh: Mesh):
    lo, hi = mesh.bounds()
    centre = (lo + hi) / 2
    mesh.apply(translate=[-centre[0], -centre[1], -lo[2]])
    return mesh


def analyse(mesh: Mesh, pcfg: dict) -> dict:
    p = pcfg.get("printer", {})
    vol = p.get("build_volume_mm", [256, 256, 256])
    margin = p.get("safe_margin_mm", 5)
    ext = mesh.extents()
    es = pflib.edge_stats(mesh)
    ratio, contact, _ = overhang_stats(mesh, 45.0)
    limit = np.array(vol, float) - np.array([2 * margin, 2 * margin, 0])
    area = mesh.face_areas().sum()
    n = mesh.face_normals()
    fa = mesh.face_areas()
    top_z = mesh.vertices[:, 2].max()
    top_flat = float(fa[(n[:, 2] > 0.99) & (top_z - mesh.tris[:, :, 2].min(1) < 0.3)].sum())
    return {
        "faces": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "bbox_mm": [round(float(x), 2) for x in ext],
        "min_dim_mm": round(float(ext.min()), 2),
        "volume_cm3": round(abs(mesh.volume()) / 1000.0, 2),
        "surface_cm2": round(float(area) / 100.0, 2),
        **es,
        "fits_bed": bool(np.all(ext <= limit + 1e-6)),
        "bed_limit_mm": [float(x) for x in limit],
        "overhang_ratio": round(ratio, 3),
        "bed_contact_mm2": round(contact, 1),
        "top_flat_mm2": round(top_flat, 1),
        "slenderness": round(float(ext[2] / max(min(ext[0], ext[1]), 1e-6)), 2),
        "has_colour": mesh.per_face_rgb() is not None,
        "looks_like_inches": bool(ext.max() < 12 and ext.max() > 0.5),
        "looks_like_metres": bool(ext.max() < 0.5),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mesh")
    ap.add_argument("--report-only", action="store_true", help="analyse, change nothing")
    ap.add_argument("--repair", action="store_true")
    ap.add_argument("--orient", choices=["keep", "auto"], default="keep")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--target-height", type=float, help="scale so Z height = MM (after orienting)")
    g.add_argument("--target-max", type=float, help="scale so the largest dimension = MM")
    g.add_argument("--scale", type=float, help="uniform scale factor")
    ap.add_argument("--export", help="write the processed mesh (.stl, or .ply to keep colours)")
    ap.add_argument("--out", help="write report JSON here")
    a = ap.parse_args(argv)

    pcfg = pflib.printer_cfg()
    mesh = pflib.load_mesh(a.mesh)
    report = {"input": str(a.mesh), "actions": []}

    if not a.report_only:
        if a.repair:
            mesh, log = repair(mesh)
            report["actions"] += log
        if a.orient == "auto":
            scores = choose_orientation(mesh)
            best = scores[0][1]
            R = np.asarray(ORIENTATIONS[best], float)
            mesh.apply(matrix3=R)
            report["orientation"] = best
            report["orientation_candidates"] = [
                {"name": n, "overhang_ratio": round(r, 3), "bed_contact_mm2": round(c, 1)} for _, n, r, c in scores]
            report["actions"].append(f"oriented: {best}")
        ext = mesh.extents()
        if a.target_height:
            s = a.target_height / ext[2]
        elif a.target_max:
            s = a.target_max / ext.max()
        else:
            s = a.scale or 1.0
        if s != 1.0:
            mesh.apply(scale=s)
            report["actions"].append(f"scaled x{s:.4f}")
        place_on_bed(mesh)
        report["actions"].append("centred on plate, Z min = 0")

    report.update(analyse(mesh, pcfg))
    if a.export:
        Path(a.export).parent.mkdir(parents=True, exist_ok=True)
        pflib.save_mesh(mesh, a.export)
        report["exported"] = a.export
    text = json.dumps(report, indent=2)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    ok = report["watertight"] and report["fits_bed"]
    sys.exit(0 if ok else 3)


if __name__ == "__main__":
    main()
