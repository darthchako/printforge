"""Shared helpers for PrintForge tools: config reading, mesh I/O, geometry.

Works with numpy only. If `trimesh` is installed it is used to read formats the
built-in readers do not cover (GLB/GLTF/3MF/OFF...) and for repairs.
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent

# Windows consoles default to a legacy code page; never crash on a non-ASCII print.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:  # optional
    import trimesh  # type: ignore
except Exception:  # pragma: no cover
    trimesh = None


# --------------------------------------------------------------------------- config
def read_md_yaml(path: str | Path) -> dict:
    """Return the merged contents of every ```yaml block in a markdown file."""
    import yaml

    text = Path(path).read_text(encoding="utf-8")
    data: dict = {}
    for block in re.findall(r"```yaml\s*\n(.*?)```", text, flags=re.S):
        part = yaml.safe_load(block) or {}
        data.update(part)
    return data


def printer_cfg() -> dict:
    return read_md_yaml(ROOT / "config" / "printer.md")


def filaments_cfg() -> dict:
    return read_md_yaml(ROOT / "config" / "filaments.md")


def models_cfg() -> dict:
    return read_md_yaml(ROOT / "config" / "models.md")


def enabled_agents(models: dict | None = None) -> dict:
    """Agents from config/models.md whose `enabled` is not false (missing = enabled)."""
    models = models if models is not None else models_cfg()
    return {k: v for k, v in (models.get("agents") or {}).items()
            if isinstance(v, dict) and v.get("enabled", True) is not False}


def set_agent_enabled(name: str, enabled: bool) -> None:
    """Flip `enabled:` for one agent in config/models.md, keeping comments and layout."""
    path = ROOT / "config" / "models.md"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    start = next((i for i, l in enumerate(lines) if re.match(rf"^  {re.escape(name)}:\s*$", l)), None)
    if start is None:
        raise SystemExit(f"agent '{name}' not found under agents: in config/models.md")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^\S|^  \S", lines[i])), len(lines))
    value = "true" if enabled else "false"
    for i in range(start + 1, end):
        if re.match(r"^    enabled\s*:", lines[i]):
            lines[i] = f"    enabled: {value}\n"
            break
    else:
        kind_i = next((i for i in range(start + 1, end) if re.match(r"^    kind\s*:", lines[i])), start)
        lines.insert(kind_i + 1, f"    enabled: {value}\n")
    path.write_text("".join(lines), encoding="utf-8")


SKILLS_COPY_MARKER = ".copied-by-printforge"


def link_skills(verbose: bool = True) -> str:
    """Make skills/ visible to Claude Code as .claude/skills.

    A junction (Windows) or symlink when the filesystem supports it; otherwise (exFAT,
    FAT32, some network drives) a copy marked with SKILLS_COPY_MARKER, refreshed on every
    call so it follows skills/. Never touches a real folder without the marker.
    Returns "linked", "copied", "refreshed" or "kept"."""
    import os
    import shutil
    import subprocess
    src, link = ROOT / "skills", ROOT / ".claude" / "skills"
    link.parent.mkdir(exist_ok=True)
    say = print if verbose else (lambda *_: None)
    is_copy = (link / SKILLS_COPY_MARKER).exists()
    if link.exists() and (link / "INDEX.md").exists() and not is_copy:
        return "kept"  # a working link (or a folder the owner made: leave it)
    if not is_copy:
        if link.is_symlink() or link.is_file():
            link.unlink()  # broken link, or a zip-extracted symlink stub ("../skills")
        try:
            if os.name == "nt":
                r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(src)], capture_output=True, text=True)
                if r.returncode != 0:
                    raise OSError((r.stdout + r.stderr).strip())
            else:
                link.symlink_to(Path("..") / "skills")
            say(f"linked {link} -> skills")
            return "linked"
        except OSError as e:
            say(f"cannot link here ({e}); using a copy of skills/ that PrintForge refreshes at every job")
    if link.exists():
        shutil.rmtree(link)
    shutil.copytree(src, link)
    (link / SKILLS_COPY_MARKER).write_text("Copy of skills/ (this drive cannot hold links). Edit skills/, not this.\n",
                                            encoding="utf-8")
    return "refreshed" if is_copy else "copied"


# --------------------------------------------------------------------------- mesh container
class Mesh:
    """Minimal triangle mesh. `face_colors` is (F,3) uint8 or None,
    `vertex_colors` (V,3) uint8 or None, `face_slot` (F,) int or None,
    `uv` (V,2) float + `texture` (PIL image) or None."""

    def __init__(self, vertices, faces, face_colors=None, vertex_colors=None,
                 face_slot=None, uv=None, texture=None):
        self.vertices = np.asarray(vertices, dtype=np.float64)
        self.faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
        self.face_colors = None if face_colors is None else np.asarray(face_colors, np.uint8)
        self.vertex_colors = None if vertex_colors is None else np.asarray(vertex_colors, np.uint8)
        self.face_slot = None if face_slot is None else np.asarray(face_slot, np.int64)
        self.uv = None if uv is None else np.asarray(uv, np.float64)
        self.texture = texture

    # geometry ---------------------------------------------------------------
    @property
    def tris(self):
        return self.vertices[self.faces]

    def face_normals_raw(self):
        t = self.tris
        return np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])

    def face_areas(self):
        return 0.5 * np.linalg.norm(self.face_normals_raw(), axis=1)

    def face_normals(self):
        n = self.face_normals_raw()
        ln = np.linalg.norm(n, axis=1, keepdims=True)
        ln[ln == 0] = 1
        return n / ln

    def bounds(self):
        return self.vertices.min(0), self.vertices.max(0)

    def extents(self):
        lo, hi = self.bounds()
        return hi - lo

    def volume(self):
        t = self.tris
        return float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6.0)

    def apply(self, matrix3=None, translate=None, scale=None):
        v = self.vertices
        if scale is not None:
            v = v * scale
        if matrix3 is not None:
            v = v @ np.asarray(matrix3).T
            if np.linalg.det(matrix3) < 0:
                self.faces = self.faces[:, ::-1]
        if translate is not None:
            v = v + np.asarray(translate)
        self.vertices = v
        return self

    def per_face_rgb(self):
        """Best available colour per face (uint8 Fx3) or None."""
        if self.face_colors is not None:
            return self.face_colors
        if self.uv is not None and self.texture is not None:
            return sample_texture(self.texture, self.uv[self.faces].mean(1))
        if self.vertex_colors is not None:
            # majority vote of the 3 vertex colours (averaging invents blend colours at borders)
            c = self.vertex_colors[self.faces].astype(np.int64)
            eq12 = np.all(c[:, 1] == c[:, 2], axis=1)
            return np.where(eq12[:, None], c[:, 1], c[:, 0]).astype(np.uint8)
        return None


def sample_texture(img, uv):
    arr = np.asarray(img.convert("RGB"))
    h, w = arr.shape[:2]
    u = np.mod(uv[:, 0], 1.0)
    v = np.mod(uv[:, 1], 1.0)
    x = np.clip((u * (w - 1)).round().astype(int), 0, w - 1)
    y = np.clip(((1 - v) * (h - 1)).round().astype(int), 0, h - 1)
    return arr[y, x].astype(np.uint8)


# --------------------------------------------------------------------------- readers
def load_mesh(path: str | Path) -> Mesh:
    path = Path(path)
    if not path.is_file():
        raise SystemExit(f"file not found: {path}")
    ext = path.suffix.lower()
    if ext == ".stl":
        return _read_stl(path)
    if ext == ".ply":
        return _read_ply(path)
    if ext == ".obj" and trimesh is None:
        return _read_obj(path)
    if trimesh is None:
        raise SystemExit(f"Reading {ext} needs trimesh: pip install 'trimesh[easy]'")
    return _from_trimesh(trimesh.load(str(path), force="mesh", process=False))


def _per_row(arr, n):
    """Return arr as (n,3) uint8 colours, or None if it is not one colour per row
    (untextured GLBs give a single material colour, which is no colour information)."""
    try:
        a = np.asarray(arr)
    except Exception:
        return None
    if a.ndim == 2 and a.shape[0] == n and a.shape[1] >= 3:
        return a[:, :3].astype(np.uint8)
    return None


def _from_trimesh(tm) -> Mesh:
    m = Mesh(tm.vertices, tm.faces)
    nv, nf = len(m.vertices), len(m.faces)
    vis = getattr(tm, "visual", None)
    if vis is None:
        return m
    kind = getattr(vis, "kind", None)
    try:
        if kind == "texture":
            uv = getattr(vis, "uv", None)
            mat = getattr(vis, "material", None)
            img = None
            for attr in ("image", "baseColorTexture"):
                img = getattr(mat, attr, None) if mat is not None else None
                if img is not None:
                    break
            if img is not None and uv is not None and len(uv) == nv:
                m.uv, m.texture = np.asarray(uv, np.float64), img
            else:
                m.vertex_colors = _per_row(vis.to_color().vertex_colors, nv)
        elif kind == "vertex":
            m.vertex_colors = _per_row(vis.vertex_colors, nv)
        elif kind == "face":
            m.face_colors = _per_row(vis.face_colors, nf)
    except Exception:  # colour is optional: never fail to load geometry because of it
        m.uv = m.texture = m.vertex_colors = m.face_colors = None
    if m.vertex_colors is not None and len(np.unique(m.vertex_colors, axis=0)) == 1:
        m.vertex_colors = None  # one flat colour carries no information
    return m


def _read_stl(path: Path) -> Mesh:
    data = path.read_bytes()
    if len(data) >= 84:
        n = struct.unpack("<I", data[80:84])[0]
        if 84 + n * 50 == len(data):
            rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                                count=n, offset=84)
            return _weld(rec["v"].reshape(-1, 3).astype(np.float64))
    pts = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
    return _weld(np.array(pts, dtype=np.float64).reshape(-1, 3))


def _weld(tri_vertices: np.ndarray, decimals: int = 6) -> Mesh:
    key = np.round(tri_vertices, decimals)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    return Mesh(uniq, inv.reshape(-1, 3))


def _read_obj(path: Path) -> Mesh:
    vs, cols, faces = [], [], []
    for line in path.read_text(errors="ignore").splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == "v":
            vs.append([float(x) for x in p[1:4]])
            if len(p) >= 7:
                cols.append([float(x) for x in p[4:7]])
        elif p[0] == "f":
            idx = [int(x.split("/")[0]) for x in p[1:]]
            idx = [i - 1 if i > 0 else len(vs) + i for i in idx]
            for k in range(1, len(idx) - 1):
                faces.append([idx[0], idx[k], idx[k + 1]])
    vc = None
    if cols and len(cols) == len(vs):
        c = np.array(cols)
        vc = (c * 255 if c.max() <= 1.0 else c).clip(0, 255).astype(np.uint8)
    return Mesh(vs, faces, vertex_colors=vc)


_PLY_TYPES = {"char": "i1", "uchar": "u1", "int8": "i1", "uint8": "u1", "short": "i2", "ushort": "u2",
              "int16": "i2", "uint16": "u2", "int": "i4", "uint": "u4", "int32": "i4", "uint32": "u4",
              "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}


def _read_ply(path: Path) -> Mesh:
    raw = path.read_bytes()
    end = raw.index(b"\n", raw.index(b"end_header")) + 1
    header = raw[:end].decode("ascii", "ignore").splitlines()
    fmt = next(l.split()[1] for l in header if l.startswith("format"))
    elements, cur = [], None
    for l in header:
        p = l.split()
        if not p:
            continue
        if p[0] == "element":
            cur = {"name": p[1], "count": int(p[2]), "props": []}
            elements.append(cur)
        elif p[0] == "property" and cur is not None:
            if p[1] == "list":
                cur["props"].append(("list", p[2], p[3], p[4]))
            else:
                cur["props"].append(("scalar", p[1], p[2]))
    body = raw[end:]
    if fmt == "ascii":
        return _read_ply_ascii(elements, body.decode().split())
    endian = "<" if fmt == "binary_little_endian" else ">"
    off, out = 0, {}
    for el in elements:
        if all(p[0] == "scalar" for p in el["props"]):
            dt = np.dtype([(p[2], endian + _PLY_TYPES[p[1]]) for p in el["props"]])
            arr = np.frombuffer(body, dtype=dt, count=el["count"], offset=off)
            off += dt.itemsize * el["count"]
            out[el["name"]] = arr
        else:  # faces: assume list of 3 followed by optional scalars
            props = el["props"]
            lp = props[0]
            cnt_t, idx_t = _PLY_TYPES[lp[1]], _PLY_TYPES[lp[2]]
            dt_fields = [("n", endian + cnt_t), ("idx", endian + idx_t, 3)]
            dt_fields += [(p[2], endian + _PLY_TYPES[p[1]]) for p in props[1:]]
            dt = np.dtype(dt_fields)
            arr = np.frombuffer(body, dtype=dt, count=el["count"], offset=off)
            if el["count"] and not np.all(arr["n"] == 3):
                raise SystemExit("PLY reader supports triangle meshes only (install trimesh for others)")
            off += dt.itemsize * el["count"]
            out[el["name"]] = arr
    return _ply_to_mesh(out)


def _read_ply_ascii(elements, tok):
    i, out = 0, {}
    for el in elements:
        rows = []
        for _ in range(el["count"]):
            row = {}
            for p in el["props"]:
                if p[0] == "list":
                    n = int(tok[i]); i += 1
                    row["idx"] = [int(x) for x in tok[i:i + n]]; i += n
                else:
                    row[p[2]] = float(tok[i]); i += 1
            rows.append(row)
        out[el["name"]] = rows
    v = out["vertex"]
    verts = [[r["x"], r["y"], r["z"]] for r in v]
    faces = [r["idx"][:3] for r in out.get("face", [])]
    m = Mesh(verts, faces)
    if v and "red" in v[0]:
        m.vertex_colors = np.array([[r["red"], r["green"], r["blue"]] for r in v], np.uint8)
    f = out.get("face", [])
    if f and "red" in f[0]:
        m.face_colors = np.array([[r["red"], r["green"], r["blue"]] for r in f], np.uint8)
    if f and "slot" in f[0]:
        m.face_slot = np.array([r["slot"] for r in f], np.int64)
    return m


def _ply_to_mesh(out):
    v = out["vertex"]
    m = Mesh(np.stack([v["x"], v["y"], v["z"]], 1), out["face"]["idx"].astype(np.int64))
    names = v.dtype.names
    if "red" in names:
        m.vertex_colors = np.stack([v["red"], v["green"], v["blue"]], 1).astype(np.uint8)
    f = out["face"]
    if "red" in f.dtype.names:
        m.face_colors = np.stack([f["red"], f["green"], f["blue"]], 1).astype(np.uint8)
    if "slot" in f.dtype.names:
        m.face_slot = f["slot"].astype(np.int64)
    return m


# --------------------------------------------------------------------------- writers
def save_stl(mesh: Mesh, path: str | Path):
    t = mesh.tris.astype(np.float32)
    n = mesh.face_normals().astype(np.float32)
    rec = np.zeros(len(t), dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["n"], rec["v"] = n, t
    with open(path, "wb") as fh:
        fh.write(b"PrintForge binary STL".ljust(80, b" "))
        fh.write(struct.pack("<I", len(t)))
        fh.write(rec.tobytes())


def save_ply(mesh: Mesh, path: str | Path):
    """Binary PLY with optional per-face colour and slot."""
    fc = mesh.per_face_rgb()
    has_slot = mesh.face_slot is not None
    hdr = ["ply", "format binary_little_endian 1.0", f"element vertex {len(mesh.vertices)}",
           "property float x", "property float y", "property float z",
           f"element face {len(mesh.faces)}", "property list uchar int vertex_indices"]
    if fc is not None:
        hdr += ["property uchar red", "property uchar green", "property uchar blue"]
    if has_slot:
        hdr += ["property uchar slot"]
    hdr += ["end_header"]
    fields = [("n", "u1"), ("idx", "<i4", 3)]
    if fc is not None:
        fields += [("red", "u1"), ("green", "u1"), ("blue", "u1")]
    if has_slot:
        fields += [("slot", "u1")]
    fa = np.zeros(len(mesh.faces), dtype=np.dtype(fields))
    fa["n"], fa["idx"] = 3, mesh.faces
    if fc is not None:
        fa["red"], fa["green"], fa["blue"] = fc[:, 0], fc[:, 1], fc[:, 2]
    if has_slot:
        fa["slot"] = mesh.face_slot
    with open(path, "wb") as fh:
        fh.write(("\n".join(hdr) + "\n").encode("ascii"))
        fh.write(mesh.vertices.astype("<f4").tobytes())
        fh.write(fa.tobytes())


def save_mesh(mesh: Mesh, path: str | Path):
    ext = Path(path).suffix.lower()
    if ext == ".stl":
        return save_stl(mesh, path)
    if ext == ".ply":
        return save_ply(mesh, path)
    if trimesh is None:
        raise SystemExit(f"Writing {ext} needs trimesh")
    tm = trimesh.Trimesh(mesh.vertices, mesh.faces, process=False)
    fc = mesh.per_face_rgb()
    if fc is not None:
        tm.visual.face_colors = np.c_[fc, np.full(len(fc), 255, np.uint8)]
    tm.export(str(path))


# --------------------------------------------------------------------------- topology
def edge_stats(mesh: Mesh) -> dict:
    f = mesh.faces
    directed = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    und = np.sort(directed, axis=1)
    _, counts = np.unique(und, axis=0, return_counts=True)
    _, dcounts = np.unique(directed, axis=0, return_counts=True)
    return {
        "boundary_edges": int((counts == 1).sum()),
        "nonmanifold_edges": int((counts > 2).sum()),
        "watertight": bool(len(counts) and np.all(counts == 2)),
        "winding_consistent": bool(np.all(dcounts == 1)),
    }


def face_adjacency(faces: np.ndarray):
    """Pairs of face indices that share an edge (manifold edges only)."""
    f = faces
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    e = np.sort(e, axis=1)
    fid = np.tile(np.arange(len(f)), 3)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, fid = e[order], fid[order]
    same = np.all(e[1:] == e[:-1], axis=1)
    return np.stack([fid[:-1][same], fid[1:][same]], 1)


def drop_degenerate(mesh: Mesh) -> Mesh:
    f = mesh.faces
    ok = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
    ok &= mesh.face_areas() > 1e-12
    mesh.faces = f[ok]
    for attr in ("face_colors", "face_slot"):
        val = getattr(mesh, attr)
        if val is not None:
            setattr(mesh, attr, val[ok])
    return mesh


def subdivide_uniform(mesh: Mesh) -> Mesh:
    """Conforming 1-to-4 split. Interpolates uv / vertex colours, keeps face attrs."""
    v, f = mesh.vertices, mesh.faces
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    key = np.sort(edges, axis=1)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    mid_idx = len(v) + inv.reshape(3, -1).T  # (F,3) midpoint ids of edges 01,12,20
    nv = np.vstack([v, v[uniq].mean(1)])
    a, b, c = f[:, 0], f[:, 1], f[:, 2]
    ab, bc, ca = mid_idx[:, 0], mid_idx[:, 1], mid_idx[:, 2]
    nf = np.concatenate([np.stack([a, ab, ca], 1), np.stack([ab, b, bc], 1),
                         np.stack([ca, bc, c], 1), np.stack([ab, bc, ca], 1)])
    out = Mesh(nv, nf, texture=mesh.texture)
    if mesh.uv is not None:
        out.uv = np.vstack([mesh.uv, mesh.uv[uniq].mean(1)])
    if mesh.vertex_colors is not None:
        out.vertex_colors = np.vstack([mesh.vertex_colors, mesh.vertex_colors[uniq].mean(1)]).astype(np.uint8)
    if mesh.face_colors is not None:
        out.face_colors = np.tile(mesh.face_colors, (4, 1))
    if mesh.face_slot is not None:
        out.face_slot = np.tile(mesh.face_slot, 4)
    return out


def vertex_cluster(mesh: Mesh, cell: float) -> Mesh:
    """Fast, crude decimation for previews: snap vertices to a grid and merge."""
    q = np.floor(mesh.vertices / cell).astype(np.int64)
    uniq, inv = np.unique(q, axis=0, return_inverse=True)
    sums = np.zeros((len(uniq), 3))
    np.add.at(sums, inv, mesh.vertices)
    cnt = np.bincount(inv, minlength=len(uniq))[:, None]
    fc = mesh.per_face_rgb()
    out = Mesh(sums / cnt, inv[mesh.faces], face_colors=fc, face_slot=mesh.face_slot)
    return drop_degenerate(out)


def hex_to_rgb(h: str):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], 1)


def dump_json(obj, path):
    Path(path).write_text(json.dumps(obj, indent=2), encoding="utf-8")
