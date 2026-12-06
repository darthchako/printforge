# Printer parametrization

This file is the single source of truth for the machine. Humans edit the prose;
scripts read **only** the YAML block below (`tools/cfg.py`). When something
changes on the machine (new AMS, different nozzle, new plate), change it here
and nowhere else.

```yaml
printer:
  model: "Bambu Lab P2S"
  build_volume_mm: [256, 256, 256]
  safe_margin_mm: 5            # keep parts this far from the plate edges
  nozzle_mm: 0.4               # swap to 0.2 for miniatures, 0.6 for big/fast parts
  max_nozzle_temp_c: 300
  enclosed: true
  plate: "Textured PEI Plate"
  slicer:
    # Windows default install path. macOS: /Applications/BambuStudio.app/Contents/MacOS/BambuStudio
    binary: "C:/Program Files/Bambu Studio/bambu-studio.exe"
    machine_preset: "Bambu Lab P2S 0.4 nozzle"
    process_preset: "0.20mm Standard @BBL P2S"
    # folder holding machine/ process/ filament/ JSON presets, usually
    # "C:/Program Files/Bambu Studio/resources/profiles/BBL" (see guide step 6)
    profiles_dir: ""

multicolor:
  # Number of filaments the printer can switch between WITHOUT human intervention.
  # P2S + one AMS 2 Pro = 4 slots + external spool. Change this if you add/remove an AMS.
  max_colors: 5
  default_mode: "ask"          # ask | auto | off   (auto = council decides, off = always single colour)
  min_region_area_mm2: 4       # colour islands smaller than this get merged into their neighbour
  prime_tower: true
  flush_multiplier: 1.0

defaults:
  material: "PLA"
  layer_height_mm: 0.20
  detail_layer_height_mm: 0.12 # figures / faces / text
  draft_layer_height_mm: 0.28
  wall_loops: 2
  functional_wall_loops: 4
  infill_percent: 15
  functional_infill_percent: 35
  support_style: "tree(auto)"
  support_threshold_deg: 30
  brim: "auto_brim"

materials:
  PLA:  {nozzle_c: 220, bed_c: 55, chamber: "door open or closed", fan: 100}
  PETG: {nozzle_c: 250, bed_c: 70, chamber: "closed", fan: 40}
  TPU:  {nozzle_c: 230, bed_c: 35, chamber: "open", fan: 100, note: "external spool only, not through AMS"}
  ABS:  {nozzle_c: 260, bed_c: 90, chamber: "closed, preheat", fan: 20}
  ASA:  {nozzle_c: 260, bed_c: 90, chamber: "closed, preheat", fan: 20}
```

## Notes for humans

- `max_colors` is what the colour-reduction step (H) uses as its ceiling. It is
  deliberately separate from `config/filaments.md`, which says *which* colours
  are loaded right now.
- Temperatures above are starting points; the slicer's filament preset wins
  unless a job overrides it. Record any override that works in
  `knowledge/LEARNINGS.md`.
