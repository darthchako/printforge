#!/usr/bin/env python3
"""Render a mesh from three angles (front, side, isometric) and build a preview
sheet with dimensions. Point F of the project.

  python tools/render_views.py out/model.stl --out-dir out/
  python tools/render_views.py out/colored.ply --out-dir out/ --colors --jpg
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402

VIEWS = [("front", 0, -90), ("side", 0, 0), ("iso", 28, -50)]  # name, elev, azim
BASE = np.array([176, 184, 196], float)  # neutral grey-blue for single colour


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # old Pillow
        return ImageFont.load_default()


def prepare(mesh, max_faces):
    if len(mesh.faces) <= max_faces:
        return mesh
    ext = mesh.extents().max()
    cell = ext / 400
    m = mesh
    for _ in range(12):
        m = pflib.vertex_cluster(mesh, cell)
        if len(m.faces) <= max_faces:
            break
        cell *= 1.4
    return m


def render(mesh, path, elev, azim, use_colors, size_px=900):
    tris = mesh.tris
    n = mesh.face_normals()
    e, a = np.radians(elev), np.radians(azim)
    view = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
    light = view + np.array([0.3, -0.2, 0.8])
    light /= np.linalg.norm(light)
    shade = 0.30 + 0.70 * np.clip(n @ light, 0, 1)
    # faces pointing away from the camera get a dimmer, flat shade (inside visible through gaps)
    shade = np.where(n @ view < -0.05, 0.25, shade)
    fc = mesh.per_face_rgb() if use_colors else None
    base = fc.astype(float) if fc is not None else np.tile(BASE, (len(tris), 1))
    rgb = np.clip(base * shade[:, None] / 255.0, 0, 1)

    fig = plt.figure(figsize=(size_px / 150, size_px / 150), dpi=150)
    ax = fig.add_subplot(111, projection="3d")
    ax.set_proj_type("ortho")
    coll = Poly3DCollection(tris, facecolors=rgb, edgecolors="none", linewidths=0)
    ax.add_collection3d(coll)
    lo, hi = mesh.bounds()
    c = (lo + hi) / 2
    r = (hi - lo).max() / 2 * 1.05
    ax.set_xlim(c[0] - r, c[0] + r)
    ax.set_ylim(c[1] - r, c[1] + r)
    ax.set_zlim(c[2] - r, c[2] + r)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev=elev, azim=azim)
    ax.set_axis_off()
    fig.subplots_adjust(0, 0, 1, 1)
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def sheet(out_dir: Path, name: str, report: dict, palette: list | None, jpg: bool):
    imgs = [Image.open(out_dir / f"views_{v}.png").convert("RGB") for v, _, _ in VIEWS]
    w, h = imgs[0].size
    head = 110
    foot = 60 if palette else 0
    canvas = Image.new("RGB", (w * 3, h + head + foot), "white")
    d = ImageDraw.Draw(canvas)
    for i, im in enumerate(imgs):
        canvas.paste(im, (i * w, head))
        d.text((i * w + 20, head + 10), VIEWS[i][0].upper(), fill=(90, 90, 90), font=_font(26))
    bx, by, bz = report["bbox_mm"]
    d.text((20, 18), name, fill=(20, 20, 20), font=_font(34))
    d.text((20, 64), f"{bx:.1f} x {by:.1f} x {bz:.1f} mm   ·   {report['faces']:,} faces   ·   "
                     f"watertight: {report['watertight']}   ·   fits P2S plate: {report['fits_bed']}",
           fill=(70, 70, 70), font=_font(22))
    if palette:
        x = 20
        y = head + h + 15
        for p in palette:
            col = tuple(pflib.hex_to_rgb(p["hex"]))
            d.rectangle([x, y, x + 30, y + 30], fill=col, outline=(0, 0, 0))
            label = f"slot {p['slot']}  {p.get('name', '')}  {p.get('percent', 0):.1f}%"
            d.text((x + 40, y + 4), label, fill=(40, 40, 40), font=_font(20))
            x += 40 + int(d.textlength(label, font=_font(20))) + 30
    canvas.save(out_dir / "preview.png")
    if jpg:
        canvas.save(out_dir / "preview.jpg", quality=92)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mesh")
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--colors", action="store_true", help="use per-face colours from the file")
    ap.add_argument("--name", help="title on the preview sheet")
    ap.add_argument("--max-faces", type=int, default=150_000)
    ap.add_argument("--jpg", action="store_true", help="also write JPEG copies")
    a = ap.parse_args(argv)

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    full = pflib.load_mesh(a.mesh)
    es = pflib.edge_stats(full)
    ext = full.extents()
    report = {"bbox_mm": [float(x) for x in ext], "faces": len(full.faces), "watertight": es["watertight"]}
    pcfg = pflib.printer_cfg().get("printer", {})
    lim = np.array(pcfg.get("build_volume_mm", [256] * 3), float) - np.array([2, 2, 0]) * pcfg.get("safe_margin_mm", 5)
    report["fits_bed"] = bool(np.all(ext <= lim))

    mesh = prepare(full, a.max_faces)
    for name, elev, azim in VIEWS:
        p = out / f"views_{name}.png"
        render(mesh, p, elev, azim, a.colors)
        if a.jpg:
            Image.open(p).convert("RGB").save(p.with_suffix(".jpg"), quality=92)
    palette = None
    pal_file = out / "palette.json"
    if a.colors and pal_file.exists():
        palette = json.loads(pal_file.read_text(encoding="utf-8"))["slots_used"]
    sheet(out, a.name or Path(a.mesh).stem, report, palette, a.jpg)
    print(json.dumps({"views": [f"views_{v}.png" for v, _, _ in VIEWS], "preview": "preview.png",
                      "rendered_faces": len(mesh.faces)}, indent=2))


if __name__ == "__main__":
    main()
