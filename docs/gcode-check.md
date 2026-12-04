# Checking sliced G-code (`python -m footscan.gcode_check`)

Nothing in footscan writes G-code: Bambu Studio slices our projects (`footscan.bambu`). This check reads what a
slicer wrote, before it goes to the printer, and measures how firm each zone was actually filled.

```bash
# In Bambu Studio: Slice all, then File > Export > Export plate sliced file (don't press Print).
.venv/bin/python -m footscan.gcode_check insole.gcode.3mf --plate 1 --project insole-pair-...-2plates.3mf
```

What it checks, on every extruding move of the model (the printer's own start and end sequences, such as the
X1's purge into the chute at negative x, are left out):

- inside the bed's printable area and height, and outside the no-print corner (`bed_exclude_area`), checked at
  points 1 mm apart along every line and arc, not only at their ends;
- not at or below the bed;
- no nozzle or bed temperature above what the file's own filament settings say (the printer's own purge may heat to
  the filament's top temperature, `nozzle_temperature_range_high`, but the model is never printed at it; the bed
  is held to the plate in use, `curr_bed_type`);
- no move pushing plastic faster than the filament's flow limit (`filament_max_volumetric_speed`; soft TPU
  buckles in the extruder when pushed harder), speed and flow overrides (M220, M221) included. Each move is given the
  benefit of the file's rounding (X and Y to 3 decimals, E to 5), so a tiny rounded move isn't mistaken for speed;
- prime and wipe towers are held to all of these like the model, and left out of the zone measures;
- coordinate resets (G92 X/Y/Z) are followed, and the file's filament diameter sets the plastic. What it doesn't
  model (arcs in radius form, filaments of different diameters) fails the file rather than passing it unchecked.

The limits come from the settings block the slicer writes into the file, so they are the slicer's own (with
several filaments, the strictest one's, as which filament prints which line isn't tracked); one the file
doesn't give is reported as a problem, never passed unchecked. `--max-flow` can only lower the flow limit.

What it measures, per zone (`--project`: our project's firm arch zone and the rest of the insole, on that
plate's bed; `--zones`: any plan outlines as JSON):

- **infill**: the infill's fill fraction between the bottom and top shells, to set beside the slicer's setting;
- **all plastic**: every line laid there, shells and walls included, over the zone's volume. Where the insole is
  thin (forefoot, heel), shells are most of it and the infill setting changes little.

Both come from the toolpaths on a 4 mm grid: the infill over the space between the shells, less the squares walls run
through on each layer. A shell counts as at least its layer count and its minimum thickness
(`top_shell_thickness`), as the slicer makes it. On the SYNTHETIC curved-foot insole sliced by PrusaSlicer 2.7.2 in the cloud, the firm zone set
to 100% read 87%, 6 mm rings set to 70, 50 and 35% read 57, 49 and 36%, and the rest at 20% read 21%. Use the
figures to compare zones of one file, not as lab numbers.

Not verified yet: it has not been run on G-code that Bambu Studio itself sliced (its command line crashes on the
Mac, 02.04.00.70, so that needs a file exported from the app), and nothing it passed has been printed.
