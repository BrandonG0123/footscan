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
  model (arcs in radius form, filaments of different diameters, an extruding move with no feed rate set before
  it) fails the file rather than passing it unchecked.

The limits come from the settings block the slicer writes into the file, so they are the slicer's own (with
several filaments, the strictest one's, as which filament prints which line isn't tracked); one the file
doesn't give is reported as a problem, never passed unchecked. `--max-flow` can only lower the flow limit, and
must be a number above 0 (`inf` is refused: with no limit in the file it would pass every move). PrusaSlicer's
print-wide `max_volumetric_speed` counts too, alongside the filament's (0 in either means no limit there).

What it measures, per zone (`--project`: our project's firm arch zone and the rest of the insole, on that
plate's bed; `--zones`: any plan outlines as JSON):

- **infill**: the sparse infill's fill fraction between the bottom and top shells, to set beside the slicer's
  setting;
- **solid infill**: the share of that space the slicer laid as solid infill instead, which is left out of the
  infill's space: on a sloping top it lays solid infill under each step, which counted as infill read a slope
  firmer than its setting; and a zone set to 100% is printed as solid infill, so it shows here, near 100%;
- **all plastic**: every line laid there, shells and walls included, over the zone's volume. Where the insole is
  thin (forefoot, heel), shells are most of it and the infill setting changes little.

All come from the toolpaths on a 4 mm grid: the infill over the space between the shells, less the squares walls run
through on each layer. A shell counts as at least its layer count and its minimum thickness
(`top_shell_thickness`), as the slicer makes it, counted up from the lowest layer printed in each square: the bed,
or where an overhang starts (the arch wall leans out over the insole's edge), so the air under an overhang isn't
counted as empty infill space. On the SYNTHETIC curved-foot insole sliced by PrusaSlicer 2.7.2 in the cloud, the
firm zone set to 100% read 87%, 6 mm rings set to 70, 50 and 35% read 57, 49 and 36%, and the rest at 20% read
21%: measured before 5 Dec 2026, when solid infill still counted as infill and the space under the arch wall as
infill space. Not run again since (no slicer where these fixes were made); the 100% zone now reads as solid
infill, not as infill. Use the figures to compare zones of one file, not as lab numbers.

`--plate` counts from 1 (`--plate 0` is refused), and a `--zones` file that isn't an object of point rings, or a
`--project` that isn't one of footscan's Bambu projects, is a one-line error.

## Checking a firmness pair

Export the two sliced files separately and check each with the same `--project` and **its own `--plate` number**.
The check can catch a firm file on the softer plate. The reverse can still pass.

The report shows each zone's **asked** infill beside its measured **firmness**. Firmness counts the space
between the shells filled by solid infill plus the sparse infill in the space left over. In this SYNTHETIC
example the project asks for a 20% base and the rest of the insole reads 20%.

| Plate | Arch infill asked for | Lowest arch firmness that passes | Highest allowed by the pair check |
| --- | --- | --- | --- |
| 1 (softer) | 60% | 40% | 80% |
| 2 (firmer) | 100% | 60% | No ceiling |

An arch reading 100% on plate 1 fails with a message saying the G-code looks like the other plate's.
An arch reading 60% on plate 2 lands exactly on that plate's minimum, so the softer file passes there.

The check compares the arch with the **measured rest of the insole** in the same file. Both cutoffs are
judgments from the SYNTHETIC PrusaSlicer comparison above.

- Each firm arch must gain at least half the difference between its requested infill and the base infill.
  A smaller gain can mean the slicer lost the modifier.
- On the softer plate the ceiling is halfway between the two requested arch infills, measured as an increase
  over the base. In the example, the arch may read up to 60 percentage points above the rest. Only a larger
  increase fails. If the softer plate has one infill throughout, the check borrows the arch outline from the
  identical piece in the same position and uses the base as the softer arch's request.

Infill problems name the zone. If the firm arch leaves no rest of the insole to compare against, the check
fails. It also flags a zone it couldn't measure or a sliced base setting that differs from the project's.

This check has yet to run on G-code sliced by Bambu Studio. Bambu Studio's command line crashes on the Mac
(version 02.04.00.70), so export the sliced file from the app with **Slice**, then
**File > Export > Export plate sliced file**. Nothing it passed has been printed.
