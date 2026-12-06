# Loaded filaments

What is physically loaded in the printer right now. Update this whenever you
swap a spool. The colour-reduction step snaps model colours to these slots
when a job runs in `palette` mode, and the 3MF is painted with these slot
numbers.

```yaml
slots:
  - {slot: 1, where: "AMS A1", material: "PLA", name: "Bambu PLA Basic White",  hex: "#FFFFFF"}
  - {slot: 2, where: "AMS A2", material: "PLA", name: "Bambu PLA Basic Black",  hex: "#000000"}
  - {slot: 3, where: "AMS A3", material: "PLA", name: "Bambu PLA Basic Red",    hex: "#C12E1F"}
  - {slot: 4, where: "AMS A4", material: "PLA", name: "Bambu PLA Basic Beige",  hex: "#F7E6DE"}
  - {slot: 5, where: "External", material: "PLA", name: "Bambu PLA Basic Blue", hex: "#0A2989"}

# Colours you own but have not loaded. In "kmeans" mode the pipeline may suggest
# swapping one of these in when it would match the model much better.
shelf:
  - {material: "PLA", name: "Bambu PLA Basic Yellow", hex: "#F4EE2A"}
  - {material: "PLA", name: "Bambu PLA Basic Green",  hex: "#00AE42"}
  - {material: "PLA", name: "Bambu PLA Basic Grey",   hex: "#8E9089"}
```
