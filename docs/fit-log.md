# Fit log

> Not a medical device. Every revision worn for more than a walking test
> needs the break-in protocol and, for sport, clinician sign-off
> ([SAFETY.md](SAFETY.md)).

One entry per revision. Record failures as carefully as successes — the
revision history is the evidence.

## Template

### Rev N — YYYY-MM-DD

- **Built from:** scan IDs, condition, Phase 0 gate status at the time
- **Parameter changes vs Rev N-1:** (one line each: parameter, old → new, why)
- **Measurement that motivated the change:**
- **Print:** printer, material, shore hardness, lattice map version
- **Clinician review:** name/credential, date, approved for — or "not reviewed"
- **Break-in:** days completed, skin-check findings
- **What it felt like:**
- **What failed / stop rule triggered?:**
- **Next change:**

---

## Test prints before Rev 1

Whether these test prints count as Rev 1 is the owner's open decision, so
they are not numbered as revisions. Phase 0 (measurement repeatability) has
not passed, and it must pass before Rev 1.

Every fact about these prints is copied from docs/insole.md, and each entry
names the section it comes from. docs/benchmark.md and docs/SAFETY.md say
nothing about them. "Not recorded" means no doc says. Most numbers were
measured later on the right-foot sole-up scan
`LIDAR_nwb_relaxed_R_20261027-151404-2349`, not on a print; each says what
it ran on. No doc records a clinician review of any of them, so none is
approved for sport (SAFETY.md, Requirement 1).

'Which length (decided 6 Dec 2026)' says the pairs printed from 18 Nov to
4 Dec were made at 280 mm. No doc describes a print made on 18 Nov, or any
other between 28 Oct and 2 Dec, so there is no entry for one. Since 6 Dec, insoles for the owner's
shoe are made at 275 mm.

Two lines in docs/insole.md read as if nothing was printed. 'What's been
checked' says the one insole from a real foot (a right sole-up scan,
21 Oct 2026) is "not yet printed or worn"; the docs don't say whether the
28 Oct print was made from that scan. The end of 'How the shape is made'
(measured 2026-11-30) says "Nothing designed has been printed or worn yet",
written before the 2 Dec print. The entries below go by the dated sections.

### Test print 1: the first print, 28 Oct 2026

- **Source:** docs/insole.md, 'The arch: total contact and the arch wall'
  (the list after its first paragraph), 'Closer under the arch's border
  (4 Dec 2026)' and 'The outer side too (4 Dec 2026)'.
- **Built from:** the foot's own outline and the scan top, on a 3.0 mm
  base. Scan ID: not recorded for the print itself. Length: not recorded.
  Phase 0: not passed.
- **Parameter changes vs the print before:** none; the first print.
- **Measurement that motivated the change:** none; the first print.
- **Print:** printer, material and infill not recorded.
- **Measured later, on the scan:** made again on the right-foot sole-up
  scan `LIDAR_nwb_relaxed_R_20261027-151404-2349`. Cloud, 3 Dec 2026: its
  outline reached about 15 mm further in under the arch than the shoe's,
  and the arch stood 19.7 mm above the base (22.4 mm off the table).
  Cloud, 4 Dec 2026: 1.0-1.5 mm under the foot at the arch's inner border
  ('Closer under the arch's border'); along the outer half of the midfoot
  about 0.2 mm between the scanned sole and the top, as it followed the
  scan across the whole width ('The outer side too'). The same section,
  same scan, no date restated: the outer side stood up to 10.3 mm above
  the base at 20-35% of the foot's length and 9.2 mm at 35-60%.
- **Clinician review:** not recorded.
- **Break-in:** not recorded.
- **What it felt like:** not recorded at the time. On 2 Dec 2026 Brandon
  found it much more snug than the designed pair (the doc's words, not
  quoted as his).
- **What failed / stop rule triggered?:** not recorded.
- **Next change:** not recorded as coming from this print. The next print
  the docs describe (2 Dec) has the generic insole outline and the designed
  top; docs/insole.md gives their reasons in 'Without a saved shoe: the
  generic insole outline' and 'How the shape is made', not this print.

### Test print 2: the designed pair, 2 Dec 2026

- **Source:** docs/insole.md, 'The arch: total contact and the arch wall'
  (its first paragraph and list); 'The arch trial' for why the insole was
  printed and not the trial; 'Which length (decided 6 Dec 2026)' for the
  length; 'The outline is the shoe's: saved shoes', 'Without a saved shoe:
  the generic insole outline' and 'How the shape is made' for the
  measurements behind the outline and the top.
- **Built from:** the right-foot sole-up scan
  `LIDAR_nwb_relaxed_R_20261027-151404-2349`; the generic insole outline;
  the designed top; 280 mm, "a working length nothing recorded a source
  for", and the review flagged the length every time. Build: not recorded.
  How the left insole was made: not recorded. Phase 0: not passed.
- **Parameter changes vs the print before:**
  - outline: the foot's own → the generic insole outline. Why: a foot's own
    outline carries the scan's size error into the insole, and the outline
    belongs to the shoe. No saved shoe exists (the stock insole hasn't been
    scanned), so the outline is the generic one.
  - top: scan → designed. Why: the scan top carried every bump in the
    phone's model; the designed top is smooth and never stands into the
    foot.
  - length: not recorded → 280 mm. Why: not recorded ("a working length
    nothing recorded a source for").
- **Measurement that motivated the change:** none from test print 1; no
  doc ties either change to how it felt. Both rest on measurements of the
  scan, not of a print:
  - outline ('The outline is the shoe's: saved shoes'): the scan
    `LIDAR_nwb_relaxed_R_20261027-151404-2349` measured 244.3 mm long and
    94.3 mm wide, against the owner's ruler reading of the same foot,
    10.5 x 4 in (266.7 x 101.6 mm, 2026-11-01): 8.4% and 7.2% small. The
    doc gives no date or computer for the scan's reading. 'Without a saved
    shoe: the generic insole outline' adds: the same scan, 243.7 mm, read
    about 12 mm, 5%, short of the owner's careful ruler measurement of
    2026-11-05, 256 mm seated in the same sock.
  - top ('How the shape is made'): read straight off the scan, slopes up
    to 11.6 mm per mm and 367 grid cells steeper than 2 mm per mm past the
    heel, and a flat slab out to the outline beyond the scanned foot.
    Brandon compared it with a commercial custom insole and called it a
    major problem (the doc's words, not quoted as his). On the same scan,
    generic outline at 280 mm (2026-11-30, the Mac): roughness past the
    heel zone (RMS of the top's Laplacian) 1.448 per mm for scan, 0.051 for
    designed; steepest slope 11.6 and 0.94 mm per mm (367 and 0 cells
    steeper than 2). Designed: arch support 9.10 mm as printed at 39% of
    the foot's length on the inner side (fitted 11.09, room 9.52); the top
    at most 0.5 mm above the seen sole less the relief. The doc says the
    choice "rests on the measured smoothness and on its never standing into
    the foot", and that whether it fits and feels better is not known until
    one is worn.
- **Print:** printed instead of the 50 mm arch trial piece, because the
  trial's notes didn't say where it goes ('The arch trial'). Printer,
  material and infill not recorded.
- **Measured later, on the scan:** same scan, cloud, 3 Dec 2026. The
  generic outline's inner edge stops at the arch's border, where the
  scanned sole is only 9-12 mm up; the rest of the arch hangs past it, up
  to 25-29 mm. The designed ridge stood 9.1 mm above the base, 11.3 mm off
  the table at its highest. Across 25-60% of the foot's length the top lay
  on average 3.5 mm under the scanned sole less the relief (90% within
  6.1 mm).
- **Clinician review:** not recorded.
- **Break-in:** not recorded.
- **What it felt like:** "basically a flat slab" beside the first print,
  which was much more snug.
- **What failed / stop rule triggered?:** the arch (above). Stop rule: not
  recorded.
- **Next change:** total contact and the arch wall (test print 3).

### Test print 3: the arch wall set, by 4 Dec 2026

- **Source:** docs/insole.md, 'The arch: total contact and the arch wall'
  (from "Two changes"), 'Closer under the arch's border (4 Dec 2026)' and
  'A firm arch zone (4 Dec 2026)'.
- **Built from:** the right-foot sole-up scan
  `LIDAR_nwb_relaxed_R_20261027-151404-2349`; the generic insole outline;
  280 mm; standard build; the designed top with total contact and the arch
  wall. On that scan: arch support 18.4 mm off the table (9.3 mm above the
  base inside the outline); the wall from 69.5 to 138.5 mm from the heel,
  reaching up to 15.4 mm past the edge, its rounded rim up to 16.3 mm off
  the table; bottom 98.5 mm wide, 99.5 mm across with the wall, 18.4 mm
  tall. The docs give no date or computer for that run. How the left
  insole was made: not recorded. Phase 0: not passed.
- **Parameter changes vs the print before:**
  - total contact (`_contact_weight`): off → on. Over the inner side and
    the middle of the midfoot the top is the scanned sole's smooth lower
    envelope wherever that stands above the ridge. Not the outer side.
  - the arch wall (`_arch_wall`): none → on. Along the inner side of the
    midfoot (growing in from 24% to 32% of the foot's length, full to 52%,
    gone by the ball at 62%) the top goes on past the outline's inner edge,
    up the inside of the shoe.
  - why: the 2 Dec pair's arch, "basically a flat slab".
- **Measurement that motivated the change:** test print 2's, on the same
  scan, cloud, 3 Dec 2026 (above).
- **Print:** TPU, the project's 20% gyroid. Printer: not recorded. Print
  date: not recorded (the sections reporting it are dated 4 Dec 2026).
- **Measured later, on the scan:** same scan, cloud, 4 Dec 2026. Unloaded,
  the inner border of the arch stands 16-20 mm above the floor at 35-50% of
  the foot's length. There the top stood 2.2-3.5 mm under the foot 6-12 mm
  in from the foot's edge (1 mm of it the relief) and 3-8 mm under it 3 mm
  in, and the wall stopped 2 mm short of the foot's edge, its 4 mm rounded
  rim under the arch's highest part. The first print was 1.0-1.5 mm under
  the foot there.
- **Clinician review:** not recorded.
- **Break-in:** not recorded.
- **What it felt like:** the arch "still pretty low". Standing on it,
  Brandon felt "no support at all" on either foot. The doc adds: "The shape
  was there; the print gave under his weight." Read here as one print: the
  doc gives the print stood on as the 18.4 mm arch, this set's; it doesn't
  say whether it was the same print that felt "still pretty low".
- **What failed / stop rule triggered?:** the arch stood further under its
  border than the first print, and the print gave under the owner's weight.
  Stop rule: not recorded.
- **Next change:** two, both 4 Dec 2026. Neither is recorded as printed and
  stood on.
  - Closer under the arch's border: under total contact the top is the
    scanned sole less the relief, smoothed, held under a ceiling made from
    the scan itself (no longer its lower envelope), and the wall may reach
    2 mm past the foot's scanned edge. Same scan, 280 mm, standard, no date
    restated: the top 1.2-1.3 mm under the foot from 12 mm in to 3 mm in
    from its edge at 40-50% (1.2-2.1 mm at 35%); arch 22.0 mm off the
    table; 280.0 x 100.0 x 21.6 mm. A higher arch than the scan's would be
    a correction, which a first fit does not make; this is the unloaded
    arch's own height.
  - A firm arch zone: the inner half of the midfoot, the arch wall
    included, printed at its own infill (`--firm-infill`, default 100),
    the rest at the project's 20%. Same shape, same height. On the same
    scan (right, 280 mm, standard; cloud, 4 Dec 2026) the zone runs
    54.0-150.5 mm from the heel and covers 45.7 cm². How firm is right is
    not known; the doc says to compare two settings, for example 60 and
    the default 100 (the firmness pair below).

### Not a print: the outer side, 4 Dec 2026

- **Source:** docs/insole.md, 'The outer side too (4 Dec 2026)'.
- Brandon looked at the firm set's models, not a print, and found them
  "completely flat other than the hump under the arch".
- Measured on the same scan at 280 mm, standard (cloud, 4 Dec 2026): along
  the outer half of the midfoot (20-60% of the foot's length) the gap
  between the scanned sole and the top was 3.5 mm on average (90% within
  6.6-7.8 mm), against about 0.2 mm on the first print.
- Change: `InsoleParams.contact_outer` (default on) carries total contact
  across the whole width from the heel's bowl to the ball. Same scan: 0.7 mm
  under the foot on the outer side at 20-35% and 0.4 at 35-60% (on average;
  90% within 1.2 and 0.6 mm); the outer side up to 10.5 mm above the base
  at 20-35% and 9.8 mm at 35-60%, as on the first print (10.3 and 9.2). No
  date restated for this run.
  The skin check now names the outer border of the midfoot.
- Printed or worn: not recorded.

### Arch firmness pair, not yet printed

For the two-plate project from

```bash
python -m footscan.bambu <insole or arch trial> -o pair.3mf --profiles ... --firmness-pair 60,100
```

It prints the same piece twice, for the same foot, softer first: plate 1
with the arch zone at 60%, plate 2 at 100%. Only the arch zone's infill
changes; the shape does not. 60 and the default 100 are the two settings
'A firm arch zone (4 Dec 2026)' suggests comparing. From
src/footscan/bambu.py, docs/gcode-check.md, docs/SAFETY.md and the
docs/insole.md sections named below. Fill the fields in after the print.

- **Source:**
- **Built from:**
- **Parameter changes vs the print before:**
- **Measurement that motivated the change:**
- **Print:**
- **Clinician review:**
- **Break-in:**
- **What it felt like:**
- **What failed / stop rule triggered?:**
- **Next change:**

Read these safety rules before trying either one. They are copied
word for word from docs/SAFETY.md and not changed here; SAFETY.md is the
source.

From 'Requirement 1 — Clinician review before any on-court use':

> Nothing produced by this pipeline is worn for tennis (or any sport) until a
> podiatrist, sports-medicine physician, physical therapist, or certified
> athletic trainer has reviewed it and signed the handoff sheet.

> If no clinician is available, the device is **not approved for sport**. The
> pipeline can still be used for measurement and research, and the device can
> be worn for walking under the break-in protocol below.

From 'Requirement 2 — Break-in protocol (shown in the UI)':

> Default schedule. A clinician may replace it; nobody else may shorten it.
>
> | Day   | Wear time                      | Activity                         |
> |-------|--------------------------------|----------------------------------|
> | 1     | 1 hour                         | Walking only                     |
> | 2–3   | 2 hours                        | Walking only                     |
> | 4–5   | 3 hours                        | Walking only                     |
> | 6–7   | 4 hours                        | Walking only                     |
> | 8–10  | 6 hours                        | Walking only                     |
> | 11–14 | All day                        | Walking only                     |
> | 15+   | —                              | Sport **only** after clinician sign-off, starting with a short, low-intensity hitting session |
>
> **Skin check — after every wear session, both feet:**
> look for redness that has not faded after 20 minutes, blisters, hot spots,
> calluses forming, or pressure marks at the arch edge, heel cup rim, the outer
> border of the midfoot, and under the met heads. Log it (Phase 5 comfort log).
>
> **Stop rule — explicit:**
> Stop wearing the device immediately and do not resume until reviewed if any
> of the following occur:
>
> - **any new pain** — foot, ankle, shin, knee, hip or back — that was not
>   present before starting to wear the device
> - a skin check finding that has not resolved by the next day
> - numbness, tingling, or burning
> - any existing pain that gets worse
>
> "Push through it" is never the right answer for a new device. A stop is not a
> failure; it is a data point for `docs/fit-log.md`.

What to write down:

- **The piece:** arch trial or whole insole; which foot; the scan ID,
  outline, length and build it was made from. Insoles for the owner's shoe
  are made at 275 mm since 6 Dec 2026 ('Which length (decided 6 Dec
  2026)').
- **Each plate's infill**, marked on its underside as it comes off the
  plate. The two look the same.
- **The G-code check's reading for each plate**, before printing it
  (docs/gcode-check.md, 'Checking a firmness pair'). In Bambu Studio:
  Slice all, then File > Export > Export plate sliced file (don't press
  Print). Export each plate's sliced file separately, one file per plate.
  Check each file with the same `--project` and its own `--plate`:

  ```bash
  .venv/bin/python -m footscan.gcode_check <plate 1 file>.gcode.3mf --plate 1 --project pair.3mf
  .venv/bin/python -m footscan.gcode_check <plate 2 file>.gcode.3mf --plate 2 --project pair.3mf
  ```

  Never give both commands the same file. If it answers that the file has
  no `Metadata/plate_2.gcode` (or `plate_1`), that file is not the plate's
  own export: export that plate again. A plate is not printed until its
  own file has been checked and the two plates' readings compared (below).

  Write down, for each plate: the file's name, the Bambu Studio version
  that sliced it, and every line the check prints. For each zone (`firm
  arch zone` and `rest of the insole`) that is: **asked** (the infill the
  project asked for: the arch 60% on plate 1 and 100% on plate 2, the rest
  the project's 20% on both), **firmness** (the share of the space between
  the shells filled with plastic: the solid infill plus the sparse infill
  in the space left over), infill, solid infill and all plastic. A zone
  set to 100% shows as solid infill, near 100%, not as infill. Copy every
  `PROBLEM:` and `note:` line, and the last line, `OK to send` or
  `NOT OK: fix the problems above before printing`. The check flags a
  different base infill in the sliced file's settings, a zone it couldn't
  measure, and an arch that reads firmer than the rest by less than half
  the difference the project asked for (a lost modifier or the wrong
  file). A plate that reads NOT OK is not printed; write down why.

  Then, before printing either plate, set the two plates' readings side
  by side. Each plate's check holds it only to its own minimum, and
  docs/gcode-check.md ('Checking a firmness pair') says "The same file can
  clear both minimums, so a pass alone can't tell you which plate the file
  came from." So both can read `OK to send` and still be the same plate's
  G-code, or swapped. Plate 2's `firm arch zone` must read a higher
  **firmness** than plate 1's. If it reads the same, or lower, print
  neither. Look at what went wrong: the two file names, which plate each
  file was exported from, and the `--plate` each command was given. Export both plates again, check both
  again and compare again. Write down both readings and what you found.

  docs/gcode-check.md says the check has not yet been run on G-code that
  Bambu Studio itself sliced, and nothing it passed has been printed. So
  these readings may be its first: use them to compare the zones and the
  two plates, not as lab numbers, and set them beside how each plate felt.
- **Which one felt like support:**
  - arch trial: pressed with a thumb. It is a test piece: never stand or
    walk on it.
  - whole insole: stood on for a few minutes in the shoe, one at a time.
    Never one on each foot.

  Write which plate, and the owner's own words.
- **The skin check, after the stand and after every wear session, both
  feet.** The signs and places are in the safety rules above. Being the
  firmest part, the inner arch is the place to check the skin
  (docs/insole.md, 'A firm arch zone (4 Dec 2026)'). Write what you found
  for each foot, or "nothing found", under *Break-in*.
- **The stop rule.** If any of its triggers above occurs, write which one,
  when, and on which plate under *What failed / stop rule triggered?*.
- **Break-in.** Write the days of the schedule above completed, for each
  plate, under *Break-in*.
- **Clinician review.** Fill it in only from a signed handoff sheet: name,
  credential, date and what it is approved for. Until then write "not
  reviewed".
