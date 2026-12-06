#!/usr/bin/env python3
"""Write small test meshes for self-tests: a coloured 'figure' (PLY with vertex
colours) and a plain watertight bracket-like block (STL).

  python tools/demo_mesh.py --out-dir /tmp/pf_demo
"""
import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402


def uv_sphere(r=1.0, nu=48, nv=24, centre=(0, 0, 0), scale=(1, 1, 1)):
    verts = [[0, 0, r]]
    for i in range(1, nv):
        th = np.pi * i / nv
        for j in range(nu):
            ph = 2 * np.pi * j / nu
            verts.append([r * np.sin(th) * np.cos(ph), r * np.sin(th) * np.sin(ph), r * np.cos(th)])
    verts.append([0, 0, -r])
    v = np.array(verts) * np.array(scale) + np.array(centre)
    faces = []
    for j in range(nu):
        faces.append([0, 1 + j, 1 + (j + 1) % nu])
    for i in range(nv - 2):
        a0 = 1 + i * nu
        b0 = 1 + (i + 1) * nu
        for j in range(nu):
            a, b = a0 + j, a0 + (j + 1) % nu
            c, d = b0 + j, b0 + (j + 1) % nu
            faces += [[a, c, b], [b, c, d]]
    last = len(v) - 1
    base = 1 + (nv - 2) * nu
    for j in range(nu):
        faces.append([base + j, last, base + (j + 1) % nu])
    return v, np.array(faces)


def box(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    f = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return v, f


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="/tmp/pf_demo")
    a = ap.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    # "figure": body ellipsoid + head sphere (two shells), coloured by region
    vb, fb = uv_sphere(1, 64, 32, centre=(0, 0, 22), scale=(14, 10, 22))
    vh, fh = uv_sphere(1, 64, 32, centre=(0, 0, 52), scale=(10, 10, 10))
    v = np.vstack([vb, vh])
    f = np.vstack([fb, fh + len(vb)])
    col = np.zeros((len(v), 3), np.uint8)
    z = v[:, 2]
    col[:] = (40, 70, 160)                       # blue trousers
    col[z > 22] = (200, 40, 40)                  # red shirt
    col[len(vb):] = (240, 205, 180)              # skin head
    eyes = (np.arange(len(v)) >= len(vb)) & (v[:, 1] < -8) & (np.abs(np.abs(v[:, 0]) - 3.5) < 1.6) & (np.abs(z - 54) < 1.6)
    col[eyes] = (15, 15, 15)
    hair = (np.arange(len(v)) >= len(vb)) & (z > 57)
    col[hair] = (110, 70, 30)
    fig = pflib.Mesh(v, f, vertex_colors=col)
    pflib.save_ply(fig, out / "figure.ply")

    # plain L-bracket from two boxes is not one shell; use a single block with a notch via 2 boxes far apart -> keep simple
    vb2, fb2 = box((0, 0, 0), (60, 20, 5))
    pflib.save_stl(pflib.Mesh(vb2, fb2), out / "plate.stl")
    print(f"wrote {out/'figure.ply'} and {out/'plate.stl'}")


if __name__ == "__main__":
    main()
