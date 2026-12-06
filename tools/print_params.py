#!/usr/bin/env python3
"""Baseline Bambu Studio settings for one model on the printer in
config/printer.md (point G). Rule-based: an agent reviews and adjusts the
result, writing every change and its reason into params.md.

  python tools/print_params.py out/report.json --job-type figure --material PLA \
        [--palette out/palette.json] --out-dir out/

Writes params.json (presets + overrides in Bambu Studio key names, used by
tools/slice.sh) and params.md (each setting with its reason).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pflib  # noqa: E402

DETAIL_TYPES = {"figure", "multicolor_figure", "relief"}
FUNCTIONAL_TYPES = {"functional", "hybrid"}


def decide(rep: dict, job_type: str, material: str, palette: dict | None, cfg: dict, quality: str):
    d = cfg.get("defaults", {})
    out, why = {}, {}

    def put(key, val, reason):
        out[key] = str(val)
        why[key] = reason

    h = rep["bbox_mm"][2]
    # layer height
    if quality == "draft":
        lh, r = d.get("draft_layer_height_mm", 0.28), "draft requested: speed over surface finish"
    elif job_type in DETAIL_TYPES:
        lh = d.get("detail_layer_height_mm", 0.12)
        r = "detailed/organic surface: thin layers hide stair-stepping on curves"
        if h > 150:
            lh, r = 0.16, "detailed model but tall (>150 mm): 0.16 mm balances detail and print time"
    else:
        lh, r = d.get("layer_height_mm", 0.20), "functional part: 0.20 mm is the strength/speed sweet spot"
    put("layer_height", f"{lh:.2f}", r)
    put("initial_layer_print_height", "0.2", "thicker first layer for reliable adhesion")

    # walls / shells / infill
    if job_type in FUNCTIONAL_TYPES:
        put("wall_loops", d.get("functional_wall_loops", 4), "functional: walls carry most of the load")
        put("sparse_infill_density", f"{d.get('functional_infill_percent', 35)}%", "functional: stiffer core")
        put("sparse_infill_pattern", "gyroid", "gyroid: strong in every direction, quiet, no layer collisions")
    elif job_type == "relief":
        put("wall_loops", 3, "relief/lithophane: solid-looking surface")
        put("sparse_infill_density", "100%", "thin relief should print solid for even light/strength")
        put("sparse_infill_pattern", "zig-zag", "solid infill pattern")
    else:
        put("wall_loops", d.get("wall_loops", 2) + (1 if job_type in DETAIL_TYPES else 0),
            "decorative: 3 walls keep thin details intact and allow light sanding")
        put("sparse_infill_density", f"{max(10, d.get('infill_percent', 15) - 5)}%", "decorative: low infill saves time/filament")
        put("sparse_infill_pattern", "lightning" if job_type in DETAIL_TYPES else "grid",
            "lightning only supports top surfaces: fastest for figures" if job_type in DETAIL_TYPES else "default")
    put("top_shell_layers", max(4, math.ceil(0.9 / lh)), "≥0.9 mm solid top so infill does not show through")
    put("bottom_shell_layers", max(3, math.ceil(0.7 / lh)), "≥0.7 mm solid bottom")

    # supports
    ov = rep.get("overhang_ratio", 0)
    if ov > 0.03:
        put("enable_support", 1, f"overhang_ratio {ov:.2f} > 0.03: unsupported areas would sag")
        put("support_type", d.get("support_style", "tree(auto)"),
            "tree supports touch the model at few points: easier removal, fewer marks on organic shapes")
        put("support_threshold_angle", d.get("support_threshold_deg", 30), "printer.md default")
        put("support_on_build_plate_only", 0 if job_type in DETAIL_TYPES else 1,
            "figures often need support on the model (arms, chin)" if job_type in DETAIL_TYPES
            else "functional: avoid scarring functional faces")
    else:
        put("enable_support", 0, f"overhang_ratio {ov:.2f}: no significant overhangs")

    # adhesion
    contact = rep.get("bed_contact_mm2", 0)
    slender = rep.get("slenderness", 1)
    if contact < 150 or slender > 3:
        put("brim_type", "outer_only", f"small footprint ({contact:.0f} mm²) or tall/slender ({slender}): brim prevents tipping")
        put("brim_width", 5, "5 mm brim")
    else:
        put("brim_type", d.get("brim", "auto_brim"), "footprint is large enough; let the slicer decide")

    # cosmetic
    put("seam_position", "back" if job_type in DETAIL_TYPES else "aligned",
        "hide the seam at the back of figures" if job_type in DETAIL_TYPES else "aligned seam is predictable on parts")
    if rep.get("top_flat_mm2", 0) > 400 and job_type not in DETAIL_TYPES:
        put("ironing_type", "top", f"large flat top ({rep['top_flat_mm2']:.0f} mm²): ironing gives a smooth finish")
    if slender > 4:
        put("outer_wall_speed", 120, "tall slender part: slower outer wall reduces wobble")

    # multicolour
    slots = []
    if palette:
        slots = palette.get("slots_used", [])
        if len(slots) > 1:
            mc = cfg.get("multicolor", {})
            put("enable_prime_tower", 1 if mc.get("prime_tower", True) else 0, "multicolour: clean colour changes")
            put("prime_tower_width", 35, "default tower width")
            put("flush_multiplier", mc.get("flush_multiplier", 1.0), "printer.md multicolor.flush_multiplier")
    return out, why, slots, lh


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report")
    ap.add_argument("--job-type", default="functional",
                    choices=["functional", "remix", "figure", "multicolor_figure", "relief", "hybrid"])
    ap.add_argument("--material", default=None)
    ap.add_argument("--palette")
    ap.add_argument("--quality", choices=["normal", "draft"], default="normal")
    ap.add_argument("--out-dir", default="out")
    a = ap.parse_args(argv)

    cfg = pflib.printer_cfg()
    rep = json.loads(Path(a.report).read_text(encoding="utf-8"))
    palette = json.loads(Path(a.palette).read_text(encoding="utf-8")) if a.palette else None
    material = a.material or cfg.get("defaults", {}).get("material", "PLA")
    over, why, slots, lh = decide(rep, a.job_type, material, palette, cfg, a.quality)

    p = cfg.get("printer", {})
    mat = cfg.get("materials", {}).get(material, {})
    params = {
        "printer": p.get("model"),
        "nozzle_mm": p.get("nozzle_mm"),
        "plate": p.get("plate"),
        "material": material,
        "presets": {"machine": p.get("slicer", {}).get("machine_preset"),
                    "process": p.get("slicer", {}).get("process_preset")},
        "filament_slots": slots or [{"slot": 1, "material": material}],
        "overrides": over,
        "material_notes": mat,
    }
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pflib.dump_json(params, out / "params.json")

    lines = [f"# Print parameters – {p.get('model')}", "",
             f"- Material: **{material}** ({mat.get('nozzle_c', '?')} °C nozzle / {mat.get('bed_c', '?')} °C bed, "
             f"chamber: {mat.get('chamber', '?')})",
             f"- Nozzle: {p.get('nozzle_mm')} mm · Plate: {p.get('plate')}",
             f"- Base presets: `{params['presets']['machine']}` + `{params['presets']['process']}`", ""]
    if slots:
        lines += ["## Filament slots", "", "| Slot | Filament | Share |", "|---|---|---|"]
        lines += [f"| {s['slot']} | {s.get('name', '')} | {s.get('percent', '')}% |" for s in slots]
        lines += [""]
    lines += ["## Overrides", "", "| Setting | Value | Why |", "|---|---|---|"]
    lines += [f"| `{k}` | {v} | {why[k]} |" for k, v in over.items()]
    lines += ["", "## Agent adjustments", "", "_(builder: list any change you make to the table above, with the reason)_", ""]
    (out / "params.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(params, indent=2))


if __name__ == "__main__":
    main()
