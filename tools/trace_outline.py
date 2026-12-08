#!/usr/bin/env python3
"""Trace a clean 2D outline (in mm) from an image, an emoji or a 3D mesh.

Use it for organic flat shapes - animals, characters, bows, logos - instead of
typing Bezier coordinates by hand (that gives blobby, unrecognisable shapes).

  python tools/trace_outline.py input/unicorn.png --height 60 --out work/unicorn.json --preview work/unicorn.png
  python tools/trace_outline.py "emoji:unicorn face" --height 60 --out work/unicorn.json --preview work/unicorn.png
  python tools/trace_outline.py emoji:U+1F380 --width 70 --regions 4 --out work/bow.json
  python tools/trace_outline.py work/raw.glb --view side --height 60 --out work/head.json
  python tools/trace_outline.py input/photo.jpg --pick 420,310 --width 230 --out work/ref.json --preview work/ref.png

SOURCE
  image file    the subject is the opaque part (alpha) or, without alpha, whatever
                differs from the background colour (read from the image border).
                Busy photo (a part on a build plate, a screenshot)? Use --pick with
                the subject's colour or a pixel on it, and --crop to drop clutter.
                A photo taken at an angle is traced in perspective: use it for the
                shape's character, take real proportions from the plan.
  emoji:NAME    a colour emoji drawn by a designer: "emoji:unicorn face",
                emoji:U+1F984 or the character itself. Names are Unicode names
                (unicorn face, ribbon, cat face, dog face, rocket, star, heart...).
                Uses the system emoji font (Windows: Segoe UI Emoji).
  mesh file     .glb .gltf .obj .stl .ply: the silhouette seen from --view

Output JSON (units mm, y up, min corner at 0,0):
  {"geometry": GeoJSON MultiPolygon, "size_mm": [w, h], "regions": [...], ...}
  Load it with:  shapely.geometry.shape(json.load(open(p))["geometry"])
  "regions" (with --regions N): N colour areas, each {"color", "geometry"},
  clipped to the outline - use them for raised/engraved details or AMS colours.
The preview PNG shows the outline (and regions) with mm axes: LOOK at it.
"""
from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402,F401  (UTF-8 console)

MESH_EXT = {".glb", ".gltf", ".obj", ".stl", ".ply"}
EMOJI_FONTS = [  # (path, size): COLR vector fonts scale freely; bitmap fonts need their native size
    ("C:/Windows/Fonts/seguiemj.ttf", 512),
    ("/System/Library/Fonts/Apple Color Emoji.ttc", 160),
    ("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109),
    ("/usr/share/fonts/noto/NotoColorEmoji.ttf", 109),
]


# --------------------------------------------------------------------------- sources -> RGBA
def emoji_char(spec: str) -> str:
    s = spec.strip()
    if s.upper().startswith("U+"):
        return chr(int(s[2:], 16))
    if len(s) <= 2 and not s.isascii():
        return s
    try:
        return unicodedata.lookup(s.upper())
    except KeyError:
        raise SystemExit(f"unknown emoji name '{s}'. Use the Unicode name (e.g. 'unicorn face') or U+1F984")


def render_emoji(spec: str) -> Image.Image:
    ch = emoji_char(spec)
    for path, size in EMOJI_FONTS:
        if not Path(path).exists():
            continue
        font = ImageFont.truetype(path, size)
        im = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((size // 4, size // 4), ch, font=font, embedded_color=True)
        if im.getbbox():
            im = im.crop(im.getbbox())
            if size < 400:  # small bitmap glyph: upsample so contours come out smooth
                im = im.resize((im.width * 4, im.height * 4), Image.LANCZOS)
            return im
    raise SystemExit("no colour emoji font found (Windows: C:/Windows/Fonts/seguiemj.ttf)")


def render_mesh(path: Path, view: str, px: int = 1400) -> Image.Image:
    import trimesh
    m = trimesh.load(str(path), force="mesh")
    v = np.asarray(m.vertices, dtype=float)
    axes = {"front": (0, 2), "back": (0, 2), "side": (1, 2), "left": (1, 2), "right": (1, 2), "top": (0, 1)}[view]
    p = v[:, axes]
    if view in ("back", "right"):
        p[:, 0] = -p[:, 0]
    lo, hi = p.min(0), p.max(0)
    scale = (px - 20) / max(hi - lo)
    q = (p - lo) * scale + 10
    w, h = int(q[:, 0].max()) + 11, int(q[:, 1].max()) + 11
    im = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(im)
    for tri in np.asarray(m.faces):
        pts = q[tri]
        draw.polygon([(x, h - y) for x, y in pts], fill=255)
    rgba = Image.new("RGBA", (w, h), (90, 90, 90, 0))
    rgba.putalpha(im)
    return rgba


def load_source(src: str, view: str) -> tuple[Image.Image, str]:
    if src.lower().startswith("emoji:"):
        return render_emoji(src[6:]), "emoji"
    p = Path(src)
    if not p.exists():
        raise SystemExit(f"{src} not found")
    if p.suffix.lower() in MESH_EXT:
        return render_mesh(p, view), "mesh"
    return Image.open(p).convert("RGBA"), "image"


# --------------------------------------------------------------------------- mask -> polygons
def subject_mask(im: Image.Image, threshold: int | None, invert: bool, pick: str | None = None) -> np.ndarray:
    a = np.asarray(im).astype(float)
    alpha = a[..., 3]
    if pick:  # subject = pixels close to one colour ("#f4a6d0" or the x,y of a pixel on the subject)
        if pick.startswith("#"):
            ref = np.array([int(pick[i:i + 2], 16) for i in (1, 3, 5)], dtype=float)
        else:
            x, y = (int(v) for v in pick.split(","))
            ref = a[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3, :3].reshape(-1, 3).mean(0)
        dist = np.sqrt(((a[..., :3] - ref) ** 2).sum(-1))
        mask = (dist < (threshold if threshold is not None else 45)) & (alpha > 128)
        if invert:
            mask = ~mask
        if not pick.startswith("#"):  # keep only the connected area under the picked pixel
            from scipy.ndimage import label
            lab, _ = label(mask)
            if lab[y, x]:
                mask = lab == lab[y, x]
            else:
                print("WARNING: the --pick pixel is not inside the selection; raise --threshold", file=sys.stderr)
        return mask
    if alpha.min() < 250:  # real transparency: use it
        mask = alpha > 128
    else:  # opaque photo/drawing: subject = differs from the border colour
        rgb = a[..., :3]
        border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
        bg = np.median(border, axis=0)
        dist = np.sqrt(((rgb - bg) ** 2).sum(-1))
        t = threshold if threshold is not None else _otsu(dist)
        mask = dist > t
    return ~mask if invert else mask


def _otsu(values: np.ndarray) -> float:
    hist, edges = np.histogram(values, bins=256)
    w = np.cumsum(hist)
    mu = np.cumsum(hist * edges[:-1])
    wt, mt = w[-1], mu[-1]
    between = (mt * w - mu * wt) ** 2 / np.maximum(w * (wt - w), 1)
    return float(edges[np.argmax(between)])


def mask_to_geom(mask: np.ndarray):
    """Even-odd polygons of a boolean mask, in pixel units with y up."""
    import contourpy
    from scipy.ndimage import gaussian_filter
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    z = gaussian_filter(np.pad(mask.astype(float), 2), 1.0)  # padded: every contour closes
    h = z.shape[0]
    geom = None
    for line in contourpy.contour_generator(z=z, line_type="Separate").lines(0.5):
        if len(line) < 4:
            continue
        ring = Polygon([(x - 2, h - 1 - y - 2) for x, y in line])
        if not ring.is_valid:
            ring = ring.buffer(0)
        if ring.area < 4:
            continue
        geom = ring if geom is None else geom.symmetric_difference(ring)
    if geom is None:
        raise SystemExit("no shape found: check the image (or try --invert / --threshold)")
    return unary_union(geom)


def clean(geom, scale: float, smooth_mm: float, simplify_mm: float, parts: str, min_frac=0.002):
    from shapely import affinity
    from shapely.geometry import MultiPolygon, Polygon
    g = affinity.scale(geom, scale, scale, origin=(0, 0))
    if smooth_mm > 0:  # opening + closing: removes pixel noise and slivers below ~smooth_mm
        g = g.buffer(smooth_mm, join_style="round").buffer(-2 * smooth_mm, join_style="round") \
             .buffer(smooth_mm, join_style="round")
    if simplify_mm > 0:
        g = g.simplify(simplify_mm, preserve_topology=True)
    polys = [p for p in (g.geoms if hasattr(g, "geoms") else [g]) if isinstance(p, Polygon)]
    total = sum(p.area for p in polys) or 1
    polys = [p for p in polys if p.area >= min_frac * total]
    if parts == "largest" and polys:
        polys = [max(polys, key=lambda p: p.area)]
    return MultiPolygon(polys)


def regions(im: Image.Image, mask: np.ndarray, n: int, scale, outline, smooth_mm, simplify_mm):
    rgb = Image.alpha_composite(Image.new("RGBA", im.size, (255, 255, 255, 255)), im).convert("RGB")
    q = rgb.quantize(colors=n, method=Image.Quantize.MEDIANCUT)
    idx = np.asarray(q)
    pal = q.getpalette()[: 3 * n]
    out = []
    for i in range(n):
        m = (idx == i) & mask
        if m.sum() < 0.005 * mask.sum():
            continue
        g = clean(mask_to_geom(m), scale, smooth_mm, simplify_mm, "all").intersection(outline)
        if g.is_empty:
            continue
        r, gg, b = pal[3 * i: 3 * i + 3]
        out.append({"color": f"#{r:02x}{gg:02x}{b:02x}", "area_mm2": round(g.area, 1), "geom": g})
    return sorted(out, key=lambda d: -d["area_mm2"])


def save_preview(path: Path, outline, regs, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath

    def patch(poly, **kw):
        verts, codes = [], []
        for ring in [poly.exterior, *poly.interiors]:
            c = list(ring.coords)
            verts += c
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(c) - 2) + [MPath.CLOSEPOLY]
        return PathPatch(MPath(verts, codes), **kw)

    fig, ax = plt.subplots(figsize=(7, 7))
    for p in outline.geoms:
        ax.add_patch(patch(p, facecolor="#dddddd", edgecolor="black", lw=1.2))
    for r in regs:
        for p in getattr(r["geom"], "geoms", [r["geom"]]):
            if p.geom_type == "Polygon":
                ax.add_patch(patch(p, facecolor=r["color"], edgecolor="none", alpha=0.85))
    x0, y0, x1, y1 = outline.bounds
    ax.set_xlim(x0 - 3, x1 + 3)
    ax.set_ylim(y0 - 3, y1 + 3)
    ax.set_aspect("equal")
    ax.grid(alpha=0.3)
    ax.set_title(title)
    ax.set_xlabel("mm")
    fig.savefig(path, dpi=110, bbox_inches="tight")
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--out", required=True, help="JSON output")
    size = ap.add_mutually_exclusive_group()
    size.add_argument("--height", type=float, help="scale so the outline is this tall (mm)")
    size.add_argument("--width", type=float, help="scale so the outline is this wide (mm)")
    ap.add_argument("--view", default="side", choices=["front", "back", "side", "left", "right", "top"],
                    help="mesh sources: which way to look (default side)")
    ap.add_argument("--mirror", action="store_true", help="flip left-right (e.g. make the head face right)")
    ap.add_argument("--invert", action="store_true", help="the subject is the background colour")
    ap.add_argument("--threshold", type=int,
                    help="colour distance from the background (default: automatic) or, with --pick, "
                         "from the picked colour (default 45)")
    ap.add_argument("--pick", help='subject colour "#rrggbb", or "x,y" = a pixel on the subject (after --crop)')
    ap.add_argument("--crop", help="x0,y0,x1,y1 in source pixels: trace only this box")
    ap.add_argument("--smooth", type=float, default=0.4, help="remove details smaller than this (mm, default 0.4)")
    ap.add_argument("--simplify", type=float, default=0.05, help="max deviation when simplifying (mm)")
    ap.add_argument("--parts", default="largest", choices=["largest", "all"],
                    help="keep the biggest piece only (default) or every piece")
    ap.add_argument("--fill-holes", type=float, nargs="?", const=5.0, default=0.0, metavar="PERCENT",
                    help="fill holes smaller than PERCENT of the outline area (default 5): lettering or a "
                         "different-colour patch inside the subject; real openings are bigger and stay")
    ap.add_argument("--regions", type=int, default=0, help="also split the subject into N colour regions")
    ap.add_argument("--preview", help="PNG with the traced outline and mm axes")
    a = ap.parse_args(argv)

    from shapely.geometry import mapping
    im, kind = load_source(a.source, a.view)
    if a.crop:
        im = im.crop(tuple(int(v) for v in a.crop.split(",")))
    if a.mirror:
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    print(f"source image: {im.width} x {im.height} px", file=sys.stderr)
    mask = subject_mask(im, a.threshold, a.invert, a.pick)
    raw = mask_to_geom(mask)
    x0, y0, x1, y1 = raw.bounds
    scale = (a.height / (y1 - y0)) if a.height else (a.width / (x1 - x0)) if a.width else 0.1
    outline = clean(raw, scale, a.smooth, a.simplify, a.parts)
    if outline.is_empty:
        raise SystemExit("the outline vanished after smoothing: lower --smooth")
    if a.fill_holes:
        from shapely.geometry import MultiPolygon, Polygon
        limit = a.fill_holes / 100 * outline.area
        outline = MultiPolygon([Polygon(p.exterior, [r for r in p.interiors if Polygon(r).area >= limit])
                                for p in outline.geoms])
    from shapely import affinity
    bx, by = outline.bounds[:2]
    outline = affinity.translate(outline, -bx, -by)
    regs = []
    if a.regions:
        full = affinity.translate(clean(raw, scale, 0, 0, "all"), -bx, -by)
        regs = regions(im, mask, a.regions, scale, outline.buffer(0), a.smooth, a.simplify)
        for r in regs:
            r["geom"] = affinity.translate(r["geom"], -bx, -by).intersection(outline) if not full.is_empty else r["geom"]
    w, h = outline.bounds[2], outline.bounds[3]
    thin = outline.buffer(-0.8).buffer(0.8)  # parts narrower than ~1.6 mm vanish here
    lost = outline.area - thin.area
    data = {
        "source": a.source, "kind": kind, "units": "mm",
        "size_mm": [round(w, 2), round(h, 2)], "area_mm2": round(outline.area, 1),
        "parts": len(outline.geoms), "holes": sum(len(p.interiors) for p in outline.geoms),
        "thin_area_mm2": round(lost, 1),
        "geometry": mapping(outline),
        "regions": [{"color": r["color"], "area_mm2": r["area_mm2"], "geometry": mapping(r["geom"])} for r in regs],
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(data), encoding="utf-8")
    if a.preview:
        save_preview(Path(a.preview), outline, regs, f"{a.source}  {w:.1f} x {h:.1f} mm")
    print(json.dumps({k: v for k, v in data.items() if k not in ("geometry", "regions")}
                     | {"regions": [{"color": r["color"], "area_mm2": r["area_mm2"]} for r in regs]}))
    if lost > 0.02 * outline.area:
        print(f"WARNING: {lost:.0f} mm2 of the outline is narrower than ~1.6 mm (thin horn/tail tips?): "
              "thicken them or make the outline bigger", file=sys.stderr)


if __name__ == "__main__":
    main()
