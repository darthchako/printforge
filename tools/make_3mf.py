#!/usr/bin/env python3
"""Build the printable file for the slicer.

  python tools/make_3mf.py out/colored.ply --out out/model.3mf     # multicolour (painted)
  python tools/make_3mf.py out/model.stl   --out out/model.3mf     # single colour

Multicolour output, two forms (use whichever imports correctly; record the
result in knowledge/LEARNINGS.md):
  1. model.3mf – one watertight mesh, every triangle painted with its filament
     slot using Bambu's per-triangle `paint_color` attribute (the same data the
     colour-painting tool in Bambu Studio saves).
  2. model_colored.obj + .mtl – one material per slot. Bambu Studio's coloured
     OBJ import maps materials to filaments in a dialog. Fallback if (1) fails.
"""
from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
 <Default Extension="config" ContentType="text/xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>"""


def paint_code(slot: int) -> str:
    """Bambu/Orca TriangleSelector encoding for an unsplit triangle of one filament."""
    if slot <= 0:
        return ""
    if slot == 1:
        return "4"
    if slot == 2:
        return "8"
    return f"{slot - 3:X}C"


def model_xml(mesh, name, painted):
    v = mesh.vertices
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<model unit="millimeter" xml:lang="en-US" '
           'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
           f' <metadata name="Title">{name}</metadata>',
           ' <metadata name="Application">PrintForge</metadata>',
           ' <resources>', '  <object id="1" type="model">', '   <mesh>', '    <vertices>']
    out += [f'     <vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in v]
    out += ['    </vertices>', '    <triangles>']
    if painted:
        codes = [paint_code(int(s)) for s in mesh.face_slot]
        out += [f'     <triangle v1="{a}" v2="{b}" v3="{c}" paint_color="{p}"/>'
                for (a, b, c), p in zip(mesh.faces, codes)]
    else:
        out += [f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in mesh.faces]
    out += ['    </triangles>', '   </mesh>', '  </object>', ' </resources>',
            ' <build>', '  <item objectid="1"/>', ' </build>', '</model>']
    return "\n".join(out)


def settings_xml(name, default_slot):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<config>
  <object id="1">
    <metadata key="name" value="{name}"/>
    <metadata key="extruder" value="{default_slot}"/>
    <part id="1" subtype="normal_part">
      <metadata key="name" value="{name}"/>
      <metadata key="extruder" value="{default_slot}"/>
    </part>
  </object>
</config>"""


def write_obj(mesh, path: Path, slots_meta: dict):
    mtl = path.with_suffix(".mtl")
    with open(mtl, "w") as fh:
        for s in sorted(set(mesh.face_slot.tolist())):
            r, g, b = slots_meta.get(s, (128, 128, 128))
            fh.write(f"newmtl slot_{s}\nKd {r/255:.4f} {g/255:.4f} {b/255:.4f}\n\n")
    with open(path, "w") as fh:
        fh.write(f"mtllib {mtl.name}\n")
        np.savetxt(fh, mesh.vertices, fmt="v %.5f %.5f %.5f")
        order = np.argsort(mesh.face_slot, kind="stable")
        cur = None
        for i in order:
            s = int(mesh.face_slot[i])
            if s != cur:
                fh.write(f"usemtl slot_{s}\n")
                cur = s
            a, b, c = mesh.faces[i] + 1
            fh.write(f"f {a} {b} {c}\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mesh")
    ap.add_argument("--out", default="out/model.3mf")
    ap.add_argument("--name", default="model")
    ap.add_argument("--no-obj", action="store_true", help="skip the OBJ+MTL fallback")
    a = ap.parse_args(argv)

    mesh = pflib.load_mesh(a.mesh)
    painted = mesh.face_slot is not None
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    default_slot = int(np.bincount(mesh.face_slot).argmax()) if painted else 1
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("3D/3dmodel.model", model_xml(mesh, a.name, painted))
        z.writestr("Metadata/model_settings.config", settings_xml(a.name, default_slot))
    msg = {"3mf": str(out), "painted": painted, "faces": int(len(mesh.faces))}
    if painted:
        msg["slots"] = sorted(set(int(s) for s in mesh.face_slot))
        if not a.no_obj:
            meta = {}
            for s, c in zip(mesh.face_slot, mesh.face_colors if mesh.face_colors is not None else []):
                meta.setdefault(int(s), tuple(int(x) for x in c))
            obj = out.with_name(out.stem + "_colored.obj")
            write_obj(mesh, obj, meta)
            msg["obj_fallback"] = str(obj)
    print(msg)


if __name__ == "__main__":
    main()
