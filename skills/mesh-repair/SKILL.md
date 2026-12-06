---
name: mesh-repair
description: Check and fix a mesh so it slices cleanly - watertight, right size, fits the plate, good orientation.
---

# Mesh repair and printability

```
python tools/mesh_check.py <in> --repair --orient auto [--target-height MM | --target-max MM | --scale F] --export out/model.stl --out out/report.json
```

Read `report.json`:

| Field | Must be | If not |
|---|---|---|
| `watertight` | true | `--repair`; if still false, rebuild the part or voxel-remesh (trimesh `voxelized(pitch).marching_cubes`) |
| `fits_bed` | true | scale down, or split into parts with alignment pins (note it in the plan) |
| `overhang_ratio` | < 0.15 ideally | try `--orient auto`; otherwise supports (print-params decides) |
| `min_dim_mm` | ≥ 2 | thin object: check it will not snap |
| `bed_contact_mm2` | ≥ 50 for tall parts | add brim or a flat base |
| `faces` | < 1,000,000 | decimate (trimesh `simplify_quadric_decimation`) |

`--orient auto` tries the 6 axis-aligned orientations and keeps the one with the
least overhang area and a stable base. For figures, prefer upright even if
another orientation scores better; say so in `notes.md`. For functional parts
whose orientation the plan chose for strength (e.g. a bracket on its side),
skip `--orient auto` and keep the CAD export orientation.

Without `--export`, mesh_check only reports: its actions are not written to the STL.
