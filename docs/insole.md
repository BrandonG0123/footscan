# First-fit insole (Phase 4, part 1)

> Not a medical device. See [SAFETY.md](SAFETY.md). A first fit has **no
> posting and no correction**; it is for checking fit and walking-only
> break-in. Nothing is worn for sport until a clinician signs the summary
> sheet this step writes.

```bash
.venv/bin/footscan insole scan.ply --foot right -o reports/my-insole
```

The scan must be in the mat frame (z up, floor at z = 0), as footscan's own
reconstructions are; mm, cm or m are detected. It writes:

| File | What |
|---|---|
| `right-insole.3mf` | Open in Bambu Studio (or Orca, Prusa). Millimetres, one closed solid, already flat on the bed and centred; turned to the diagonal if it's too long to lie straight. Geometry only: you choose printer and filament settings. |
| `right-insole.stl` | The same shape, for other tools. |
| `right-insole-summary.html` | The clinician summary sheet (SAFETY.md requirement 1): device parameters (posting 0°), scan measurements, warnings, sign-off block, and SAFETY.md requirement 2 in full: the break-in schedule (walking only to day 14; sport only from day 15 after the clinician has signed, starting with a short, low-intensity session), the skin check's signs and the stop rule. Print it. |
| `print-notes.txt` | Starting points for TPU. Untested on this design (that's Phase 5). Starts "SYNTHETIC TEST GEOMETRY" when made from synthetic geometry. |
| `right-insole-template.pdf` | The insole at full size on paper (US Letter, or `--paper a4`): check the outline in the shoe before a long print. See *The paper template* below. |
| `right-insole-arch-trial.3mf` | Only with `--trial`: the insole's midfoot on its own, to print first. See *The arch trial* below. |
| `right-insole.json` | Everything above as data. |

`--pair` also writes the other foot's insole as this one's mirror image
(`left-insole.*` beside `right-insole.*`), for a matched pair when the other
foot has no usable scan (none of the owner's left sole scans could be used
so far). It is NOT that foot's own shape: two feet differ, and the owner's
flat feet differ more than most (worse on the right). Its sheet's title
and first warning say so, and the other foot's own scan replaces it as soon
as there is a good one. The outline is the same shape mirrored, as a
shoe's left and right insoles are.

## The outline is the shoe's: saved shoes

The insole's outline belongs to the shoe, not the foot: it has to go into
the shoe the way the stock insole came out, whoever wears it. So, as custom
insole makers do, the outline is kept **per shoe model and size**, and only
the top surface (the arch fill, the heel cup's depth) comes from the foot.
A foot's own outline also carries any error in the scan's size into the
insole: the right-foot sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349
measured 244.3 mm long and 94.3 mm wide, against the owner's ruler reading of
the same foot, 10.5 x 4 in (266.7 x 101.6 mm, 2026-11-01): 8.4% and 7.2% small.
An outline cut from it comes out too short and too narrow; a shoe's outline
doesn't move with the scan.

Save a shoe once, from a scan of its own stock insole lying flat (the app's
*Shoe's insole* card):

```bash
.venv/bin/footscan shoe add stock-insole.obj --name "ASICS Gel Resolution X" --size "US men's 9.5" --default
.venv/bin/footscan shoe list            # * marks the default
.venv/bin/footscan shoe default none    # back to the generic insole outline
```

In the studio: *Save as a shoe* on the shoe's-insole scan's card, then the
outline menu on any foot scan's card lists the saved shoes, the default
chosen. Saved shoes are small JSON files in `data/shoes/`, each holding the
outline in mm with the heel at the origin (`footscan/shoes.py`). A studio
started with `--data X` keeps them in `X/shoes`; point the command line at
the same folder with `--shoes X/shoes`. A shoe's insole isn't personal data.

With a default saved shoe, `footscan insole` and *Make insole* take its
outline unless told otherwise (`--shoe <another id or a scan>`, `--length`,
or `--foot-outline`; in the studio, the outline menu). The outline is placed
round the foot exactly as a scanned shoe's insole is (below) and keeps its
shape. On SYNTHETIC test feet (`tests/test_shoes.py`, 2026-11-04), a foot and
the same foot scaled to 93% got insole outlines of 22,847 mm2 each in the same
saved shoe; with their own outlines, 20,144 and 17,532 mm2 (13.0% less). Without any saved shoe the outline is the generic insole
outline (below).

Saving a shoe again (a better scan of it) makes insoles made from the old
outline stale in the studio, as a re-scanned foot does, and the studio says
it was the shoe that changed.

One saved outline serves both feet: it's kept as scanned (from the left or
the right shoe's insole) and mirrored for the other foot, so that insole's
sheet doesn't warn about mirroring. If the saved outline's side can't be told
(its toe end points nearly straight ahead), both feet use it as saved and the
sheet says to check each insole against its own stock insole.

A default saved shoe that can't be read (its file was edited by hand or is
gone) stops *Make insole* and `footscan insole` with a message saying so,
rather than quietly cutting the insole to the foot's own outline. Save it
again, choose another (`footscan shoe default <id>`), or ask for the foot's
own outline (`--foot-outline`). A saved shoe's id is its file's name.

The review packet (docs/ALWAYS-ON.md) checks an insole cut to a saved shoe
against that shoe's outline length, FLAGs `shoe` if the saved shoe isn't the
one the spec names, and FLAGs `shoe_length` if the outline is more than 5 mm
off the spec's chart length (a stock insole scanned at the wrong scale would
otherwise make insoles that match it exactly and pass).

A saved shoe's outline also hides a foot scan that reads small: the insole
still fits the shoe, but the arch support sits where the scan puts the arch.
When the foot reads more than 20 mm shorter than the shoe's insole (a
judgment: Brandon's ruler length, 266.7 mm, leaves about 8 mm in the 275 mm
chart insole), the sheet says so and asks for a ruler measurement of the foot.

Two different shoes can get the same id (the id keeps only a-z and 0-9, so
"Nike Pegasus 40", "US 9" and "Nike Pegasus", "40 US 9" meet). Saving the
second is refused with a message, rather than replacing the first; give it a
name that tells them apart. The same shoe saved again, written a little
differently, still replaces it.

No saved shoe exists yet: the stock ASICS insole hasn't been scanned.

**Which length (decided 6 Dec 2026).** Insoles for the owner's shoe are made
at **275 mm**, the length `review-spec.json` checks them against. It comes
from the ASICS size chart (US men's 9.5 = 27.5 cm), not from a ruler on the
stock insole. The pairs printed from 18 Nov to 4 Dec were made at 280 mm, a
working length nothing recorded a source for, and the review flagged their
length every time. 275 has a source; it leaves 15 mm past the owner's right
foot (260 mm standing, by ruler, 5 Nov); and an insole a little short still
drops into the shoe, where one a little long rides up at the toe. The stock
ASICS insole measured with a ruler (or scanned as a saved shoe) is what would
confirm it; if it reads otherwise, that number replaces 275 in the spec.

## Without a saved shoe: the generic insole outline

With no saved shoe (and no shoe's-insole scan), the outline is the
**generic insole outline** (`insole.generic_outline`), not the foot's. It's
one fixed shoe-insole shape, the same for every foot: a rounded heel, the
widest part across the ball, the big-toe end furthest forward, and an inner
side that runs nearly straight from the heel to the ball (a flat foot's arch
reaches the floor there, and the arch support has to sit on the insole, not
past its edge). Its proportions are a judgment, not measured from a shoe:
drawn to a men's running-shoe sock liner, 275 mm long, 78 mm across the heel
(the first real foot scan's heel was 71 mm across near the floor, 74 mm at
the cup's height: below) and about 103 mm across the ball (0.38 of the
length). For comparison, Menz
et al. 2014 (J Foot Ankle Res 7:3) measured shoe lasts 278.7 mm long and
95.6 mm across the ball (0.343); an insole is a little wider than its last's
bottom. A saved shoe (a scan of the real stock insole) replaces it for that
shoe.

It's sized, never stretched: the whole shape is scaled to the length, so
a 300 mm insole is the 275 mm one made 9% bigger every way. The length is:

- `--length 275` (in the studio, the *shoe insole, mm* box): the shoe's
  insole length. Use this: the outline is then the shoe's size whatever the
  scan reads.
- nothing: the foot's length as scanned plus 12 mm past the toes (a
  judgment: the owner's right foot, 260 mm standing by ruler on 2026-11-05, in its 275 mm chart
  insole leaves 15). The sheet and the studio say it was sized from the
  scan and ask for the shoe's length: a scan that reads short makes it short
  too (the right-foot sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349,
  243.7 mm, read about 12 mm, 5%, short of the owner's careful ruler
  measurement of 2026-11-05, 256 mm seated in the same sock; the rough
  reading of 2026-11-01, 10.5 in, made it 8.4%).

It's placed round the foot as a saved shoe's outline is (below); where the
foot is wider than it, the insole stops at its edge and the sheet says where
and by how much. A length shorter than the foot is refused. On the SYNTHETIC
test foot (synth.curved_foot, unusually wide at 0.40 of its length) the
foot is over the edge by 4-6 mm, and 17-22 mm when made 25% wider
(2026-11-09): a foot that wide needs its shoe's own outline (a saved shoe).
The highest fill given everywhere (sheet, studio, review, command line) is
the printed one; when the foot's own is past the outline's edge, the sheet
and the studio give that too (SYNTHETIC, 25% wider at 275 mm: 11.71 mm
printed, 13.99 mm under the foot).

Why: the foot's own outline gave insoles the foot's proportions, and worse
ones when lengthened. On SYNTHETIC test feet (`tests/test_insole_shape.py`,
synth.curved_foot, 2026-11-09): a foot 25% longer at the same width got an
insole 0.33 of its length across the ball; the same foot at 80% size,
lengthened to 275 mm at the front, 0.28 (76 mm across the ball: the "french
fry"). With the generic outline every one of them is 0.375-0.381 (and 0.284-0.287
across the heel), left or right, sized from the foot or at 275 mm; the tests
hold every outline to 0.33-0.42 across the ball and 0.22-0.29 across the
heel (a judgment of a normal insole's plan shape).

`--foot-outline` (in the studio, *Outline: the foot's own*) still cuts the
insole to the foot's own outline, and with `--length` lengthens only its
flat front: the shape under the heel, arch and ball stays where the foot
is. Insoles made before the generic outline was the default and cut to the
foot's own outline show as stale in the studio ("made again, it gets the
generic insole outline"), lengthened to a shoe's length or not: that was
the only outline there was, and lengthened it made the long, thin insoles
this fixes. Made again with *the foot's own* chosen, they keep it.

`--shoe shoe-insole.obj` goes further: the insole takes the outline of the
shoe's own insole, from a scan of it lying flat on a table (the app's
*Shoe's insole* card; in the studio, *Fit to the shoe's insole* on the
scan's card). How (`src/footscan/recon/shoe.py`):

- **Reading the scan.** If the model kept the table, it's cut away (the
  lowest big level surface whose cut leaves something insole-shaped above
  it); the outline is then everything seen from above, heel (the narrower
  end) at the back. On synthetic insoles it comes out within 0.8 mm of the
  true outline everywhere, 0.3 mm outside it on average.
- **Which shoe.** A shoe's last curves in toward the big toe, so the toe
  end lies to the big-toe side of the line from the heel's middle through
  the ball's. An insole from the other shoe, or scanned upside down, is the
  mirror image of the one wanted: it's mirrored back, and the sheet says so.
  A straight shoe (toe end within 4 mm of the line) is used as scanned,
  with a warning to check.
- **Placing it.** Against the foot's outline within 10 mm of the floor,
  which is what stands on an insole (higher up, the heel bulges out over it,
  inside the shoe's counter: on the first real scan, 71 mm across near the
  floor against 86 mm at 30 mm up). The shoe's heel goes 3 mm behind the
  foot's, then it's turned (up to 10 degrees) and slid sideways (up to 8 mm)
  to where the least of the foot hangs over its edge.
- **Inside it,** the top is made exactly as without it (the same grid
  points, so the same heights to the hundredth of a millimetre). Where the
  foot is wider than the shoe's insole, the insole stops at the shoe's edge,
  and a warning says where and by how much; the heel cup wall only exists
  where the shoe's outline leaves room for it outside the heel.

Not yet tried on a real shoe's insole.

## A Bambu Studio project with TPU settings

```bash
.venv/bin/python -m footscan.bambu reports/my-insole/right-insole.3mf -o right-insole-tpu.3mf \
  --profiles /Applications/BambuStudio.app/Contents/Resources/profiles/BBL --bed-type "High Temp Plate"
```

turns the plain 3MF into a Bambu Studio project (`src/footscan/bambu.py`):
opening it selects the printer (default X1 Carbon 0.4 mm nozzle), Bambu's own
TPU 95A HF filament profile, the plate type, and a process with 3 walls,
20% gyroid infill and slow speeds (40 mm/s infill, 25 mm/s outer wall and
top surface). An insole with a firm arch zone (see "A firm arch zone" below)
gets a modifier over it at that zone's own infill. The shape is copied unchanged at scale 1; it is only turned
and moved to lie on the bed clear of the printer's no-print corner. The
settings are starting points, not yet checked on a printed insole. Use the
profile folder of the Bambu Studio that will open the file, and
`--app-version` no newer than that app.

Give it both insoles (`left.3mf right.3mf -o pair.3mf`) for one project with
the left on plate 1 and the right on plate 2 (at most two). The project is
always the `-o` file: it must be a new `.3mf` or an earlier project this made,
never one of the insole files, a plain insole 3MF or any other Bambu Studio
project, so a forgotten name can't overwrite an insole or someone's other
work. A project that has been saved again from Bambu Studio (it then carries
a modification date) counts as someone's work and is refused too: give a new
name. The insole files must be the plain 3MF or STL `footscan insole` wrote; a
Bambu project, a 3MF whose placement mirrors or scales, or the same file given
twice, is refused. For a different spool pick its profile with `--filament`
(e.g. `"Bambu TPU 95A @BBL X1C"`, Bambu's standard, not-HF TPU; presets in
Bambu's sub-folders, such as the P1P's, are found through Bambu's own
`BBL.json` index) and slow the whole print with `--max-flow 2.5` (mm³/s,
more than 0 and no more than the filament profile's own limit, which it only
ever lowers), which caps every speed at what the spool can melt. Two insoles
for the same foot are refused (the 3MF's notes, or the `.json` beside an STL,
say which foot); an STL of synthetic test geometry keeps that label in the
project, from the same `.json`.

The project's notes always carry the not-a-medical-device line (no posting;
walking-only break-in; no sport until a clinician has signed the summary
sheet; check both feet after every wear and stop on any new pain, numbness or
tingling), from an STL too, which has no notes of its own. The no-print area
comes from the printer profile as Bambu draws it (its own shape, not a box
round it). The plain 3MF from `footscan insole` is placed by the same search,
with the X1/P1's corner, so opened as it is on one of those printers it also
keeps clear of that corner.


## From the iPhone app

The insole is the shape of the bottom of the foot, so the app's first
scans are the two that show it:

- **Right / Left sole**: lie face down, bend the knee so the sole faces the
  ceiling, ankle relaxed with the ball of the foot level; someone else scans
  over the sole and down the sides, two laps. What goes wrong and how to
  avoid it: [scanning-guide.md](scanning-guide.md). Nothing presses on the foot, so the arch is as high as it is
  unloaded (the generator's 20 mm arch cap still applies). Available today,
  no equipment.
- **Right / Left sole, legs flat**: the same, but lying with both legs flat
  on the bed and the feet just past its end. The bed holds the leg, so the
  foot may hold stiller; the helper sweeps a half circle under and behind
  the foot (the bed blocks the rest), and it needs 40 photos. Which pose
  scans better is measured, not assumed: see *Comparing two scans* below.
- **Right / Left foam print**: press the foot into a foam impression box
  while seated, lift it out, scan the print from all round with the box on
  a table. Partly loaded, the way many orthotic labs take a foot's shape,
  and the print holds still for as long as the scan takes. The studio
  reports the print's depth (`print_deepest_mm`), so it can be checked with
  calipers at the heel.

*Whole right / left foot* (seated, foot on the floor) is still there for
size and shape, but it can't see the sole (see the warning below).

Scan with Footscan on the iPhone, send it to the studio,
then in the studio's **Research library** press **Make insole** on that
scan's card. It shows the size, the arch fill and any warnings, with
buttons for the 3MF, the summary sheet, the print notes and an STL. The 3MF
and STL download named by the scan, the foot and the insole's length
(`<scan>-insole-left-261mm.3mf`), so a pair can't be mixed up; the length is
the insole's own, and a slicer's box differs when the insole is turned on the
bed to fit.

**Insoles to make again.** An insole that no longer matches what it was made
from (the foot's model replaced, the shoe it was cut to saved again, the way
sole scans are prepared changed, or the foot's own outline from before the
generic one) can't be downloaded; its card says why. The top of the library
counts them, with **Make the out-of-date ones again**: each is made again, one
at a time, with the outline and length it was made with. One cut to a shoe
that is no longer saved is left alone for you to choose an outline, never cut
to another shoe instead. A sole scan with a rolled forefoot, whether Make
insole refused it or an insole was made from it before that refusal, is
counted apart, first, as one to scan again, and never made again from there:
made again, that scan makes no insole. Its card has a **Scan again** badge,
offers no Make insole, Remake or printed shoe, and says what to do (scan that
foot again), what was found and why, and the retake steps. A printed shoe
made from that capture before is not offered to open or make again there: the
card says it was made before such a scan was refused and not to print it (or,
from an earlier model, that it no longer matches). A new scan is a new
capture; the old one stays in the library (there is no way to remove it from
the studio yet). The status page counts these apart too, and a scan Make
insole refused apart from the insoles (no insole was made from it): "1 scan to
take again", on a row of its own (it may be a photo reconstruction marked as a
sole scan, which the Sole scans row, imported sole scans only, doesn't count),
linking the library's Show only these. A refused scan whose kind of scan is prepared another way since
is counted to make again, and **Make the out-of-date ones again** makes it.
A capture with no insole made whose printed shoe Make shoe refused for a
rolled forefoot is a scan to take again the same way (Make insole would
refuse it by the same rule): one notion for the card, the summary and the
status page (`server.scan_again`, `scanAgainFirst` in
`web/assets/insole-attention.js`). That holds for a refusal prepared another
way since too, once Make shoe has refused the scan as it is prepared now: its
card says to scan again, not to make the insole again.
**Show only these** hides the rest.

**3D preview** (the card's *3D preview* button, `studio/insole.html`): the
insole coloured by how much it fills under the foot (light where flat, deep
teal at the 20 mm cap), with the scanned sole it was made from, which can be
lifted off to compare the two shapes. The summary sheet says how the foot
was captured (scan kind, load on the foot, scan noise, how the floor was
set) and, for a foam print, the scanned depth with a box for the calipers. Above
the files, in a warning box (and the same on the library's insole card), the
page says in bold that there is no sport until a clinician has signed the
summary sheet, then gives the break-in in short, one line each
(`web/assets/break-in.js`: 1 hour on day one building up over two weeks, a
skin check after every wear, the stop rule, not wearing it again until it has
been looked at, a link to the break-in tracker at `/care.html`).

Behind the button (`src/footscan/recon/foot_prep.py`):

1. **Level**: the app's Y-up model becomes Z-up. If the scan kept the floor,
   the floor is found, levelled and cut away; if not, the lowest scanned
   points stand in for it (the arch then comes out about 0.5 mm low).
2. **Densify**: the phone's quick model is coarse (points ~5 mm apart); its
   triangles are split to 2 mm (adds points, not shape).
3. **Point the foot**: the footprint's length gives the line, the leg (or,
   without one, the taller ankle end) marks the heel.
4. **Trim the leg** above 70 mm and close the cut, so the shin can't be
   taken for foot and the cut isn't read as holes.

Two loud warnings say when not to print:
- **DOESN'T LOOK LIKE A FOOT ON THE FLOOR**: the part touching the floor
  isn't foot-sized or foot-shaped (adult: about 180-330 mm long, 0.28-0.50
  as wide as long).
- **THE SOLE MAY BE INVENTED**: the model has a surface under almost all
  of the footprint. A foot resting on the floor hides most of its sole, and
  Object Capture closes a model's bottom by itself, so that underside is
  probably guessed. The arch shape can't be trusted.

Two more, for the sole scans:
- **THE FOREFOOT WAS ROLLED ONTO ONE EDGE**: once the floor is set, one side
  of the ball of the foot sits more than 5 mm above the other. Standing,
  both rest on the floor, so the insole would fill under the raised side: a
  wedge. The first real left sole-up scan had 8.6 mm (its right pair 1.2 mm)
  until 25 Nov; that came from where the floor was put, not from the foot
  (below: rested where the sole stands, it reads 1.0 mm, and 2349 0.0 mm).
  A sole scan this rolled is refused when it arrives (see below), and Make
  insole (and `footscan repeat`) makes no insole from one kept before that
  check: no files, and the error leads with what to do ("No insole from this
  scan: the forefoot was rolled onto one edge. Scan this foot again."), then
  how much higher one side of the ball was and why that stops it (a wedge
  under the raised side is posting, and a first fit never adds posting or
  correction), then the arrival check's retake steps
  (`foot_prep.rolled_forefoot_refusal`, by `completeness.ball_roll_mm`, the
  one rule both use). The studio keeps that refusal as a reason (`refused:
  "rolled"`, with the roll and the preparation that read it), so the card
  says to scan again instead of offering Make insole, and the 3D preview
  gives the same words; if the way sole scans are prepared changes, Make
  insole is offered again (the new preparation may read the ball level), and
  the library counts it with the insoles to make again. An
  insole made from such a scan before Make insole refused one (its saved
  warnings include this one) can't be downloaded either, and its card reads
  the same: scan that foot again, with the same retake steps
  (`server.insole_stale_reason`, "rolled"; `server.rolled_rescan`). If its
  model was replaced or the preparation has changed since, it says that
  instead (made again, the new reading may find the ball level), and still
  can't be downloaded. A capture marked as a sole scan whose model is a
  photo reconstruction (only the API makes one) makes no insole or shoe at
  all: a reconstruction is read as a foot standing on the mat, never prepared
  as a sole scan, so the roll can't be checked (`server.sole_scan_read_as_standing`). The refusal is
  kept with the reason (refused "standing", `server.STANDING_REFUSED`), so
  the library lists that capture to scan again, never as a failed attempt
  with Make insole offered again. An insole or
  printed shoe made from such a capture before that refusal can't be
  downloaded either (409): the library lists it to scan again, not to make
  again ("standing", `server.STANDING_RESCAN`), and the shoe's page says the
  same (`server.CLOG_STALE_MESSAGES`). Such a shoe is never offered to open
  or make again, whatever the capture's insole is (none yet, or a failed
  attempt): the library's card shows the shoe's reason with no link and no
  Make printed shoe button (`makesNoShoe` in `web/assets/insole-attention.js`),
  and the shoe's page has no Make button, only why. Make shoe refusing such
  a capture keeps why too (the shoe's refused "standing"; refused "rolled"
  for a rolled forefoot), and the library lists for every capture whether
  it is such a photo reconstruction (`sole_scan_read_as_standing`), so
  neither pressing Make shoe again, nothing made yet, nor opening the
  shoe's page directly brings a Make button back. With nothing made yet,
  its card leads with the words Make insole would refuse it with
  (`standing_rescan`) and offers no Make insole; so it does when the last
  insole attempt failed for another reason. Either is counted as a scan to
  take again, in the library's summary, **Show only these** and on the
  status page, never as a failed insole (`server.scan_again`). A kept "standing" is
  dropped only once the capture is known to have changed (no longer marked
  as a sole scan, or an imported model now), never just because its
  reconstruction is missing. The other arrival
  refusals (an end missing, torn) are still warnings here.
- A legs-flat scan with **both feet** in it keeps only the chosen foot: the
  two are cut apart down the gap between the shins, and the result says so.
  Where the feet touched, the inner side is missing, which the torn-scan
  warning reports. When they touched, that tear means the scan is refused
  on arrival (the side that lay against the other foot was never scanned);
  only feet that were apart in the scan get through to Make insole.

A sole-up scan is turned over (the phone knows which way was up), cut
below the bed and rested on its heel and ball: the floor is the face of
the scan's convex hull that the most of the sole stands on (the area facing
it within 4 mm), so a foot tipped by its own relaxed ankle lands flat. Only
faces within 55 degrees of square to the leg count: no ankle holds a foot
further round than that, and a face along the leg has a long strip of calf
on it.

Until 25 Nov the floor was the hull's face right under the whole scan's
centre. With up to 300 mm of shin kept, that centre sits over the heel, and
on a real scan's rounded, uneven underside the face under it changed with
how the foot was held. Turned a few degrees (up to 5, any way round) before
preparing, the left sole-up scan `LIDAR_nwb_relaxed_L_20261027-151404-89df`
read 228.5 to 250.2 mm long with its ball "rolled" 7.9 to 16.9 mm; the right
one, `LIDAR_nwb_relaxed_R_20261027-151404-2349`, 243.2 to 243.9 mm, rolled 0
to 2.3 mm (12 and 16 turns, 2026-11-25). Rested where the sole stands, every
turn reads the same: 89df 225.1 x 80.5 mm with the ball level to 1.0 mm (its
heel and both sides of the ball on the floor), 2349 243.1 x 90.2 mm, level to
0.0 mm (`scripts/pose_spread.py`, 8 turns each, with the foot's axis change
below too). So 89df's 9 mm "rolled forefoot" came from the old floor, not the
foot; it is still refused on arrival, by length, 18 mm shorter than 2349.
The synthetic test feet have a flat heel and ball, so the old floor found
them whatever the turn; `tests/test_sole_floor.py` has a shape it fails on
(a heavy shin leaning back over round pads). Relaxed in the air, the toes hang up off the
line of the sole (gravity pulls them toward the top of the foot); standing,
they lie flat. Hung up, they look shorter from above and their tips can rise
past the 30 mm the outline is read at, so the outline comes out short
(SYNTHETIC, the 250 mm test foot with its toes bent up 35 degrees: 14.6-20.6
mm short, depending on where they bend). So a sole scan's toes are laid flat
first (`_lay_toes_flat`): from the last point past the ball still on the
floor, the toes' angle is read off the underside, and the front of the foot
is turned down by it round a 10 mm joint just behind that point (toes bend at
their joints, not at the skin; 10 mm is a judgment, to be set from a ruler
measurement). Laid flat, the same foot reads -4.1 to +6.6 mm at 35 degrees.
The table of runs is beside `TOES_JOINT_UP_MM` in `foot_prep.py`; the
decision is recorded as `toes_laid_flat` (angle, pivot, joint, length before
and after). A front rising more than 60 degrees isn't laid flat and gets a
warning. Toes that curl as well as bend (their tips still rising after
that) are laid flat again from where the first joint left them on the
floor, up to three joints in all, as a toe has (`TOES_JOINTS`). SYNTHETIC
(scripts/benchmark_prep.py, curved_foot, sole up, right foot), toes bent up
20 degrees and their tips 30 more: 7.9 mm short with one joint, 5.3 mm with
up to three (7.4 since 25 Nov, when the foot's axis moved to the middle of its
footprint: docs/benchmark.md). Toes bent once about a line well above the skin are laid
flat at two joints too, and read long (SYNTHETIC: 60 degrees about a line
18 mm up, 11.9 mm long); two bends close together at the skin look the same
from underneath and need both (docs/benchmark.md). If the toes' tip is still more than 8 mm
off the floor after all that, Make insole warns that the insole may be
short and the arrival check refuses the scan (`TOES_STILL_UP_MM`). Curls that start near the tip or are much steeper still read
short with no warning (docs/benchmark.md). With the toes hung up, the floor's heel and ball are also placed
along the whole underside, toes included: along the contact areas alone,
which end at the ball, the "ball" was the arch and tipped the floor
(SYNTHETIC, toes bent up 20 degrees: 1.6 degrees across the left foot).
A foam print is cut out of the box (below the
foam's flat top, inside its outline, facing up), its triangles turned to
face down the way the sole did, and rested the same way; the heel is its
narrower end. Both add warnings if less than 60% of the sole was scanned,
if the arch comes out on the outer side ("is this really the right foot?")
or, for a print, if the two ends are almost the same width.

### Refused on arrival: a sole scan missing its toes or heel

A sole scan (*sole* or *legs flat*) that's missing a whole end of the foot
never gets as far as Make insole: the studio checks it the moment it arrives
(`src/footscan/recon/completeness.py`, called from the model upload, so the
iPhone app and Import 3D both go through it), keeps nothing, and answers with
what's missing and how to scan again. (A new model sent to a capture that
already had one leaves the earlier model, and what was made from it, as it
was.) The phone shows that on the scan's
page, marks the scan *Scan again*, and never sends it again (not even with
"send automatically" on). With each refusal line the answer carries what to
change on the next scan (`retake`: a title and numbered steps per problem,
from `completeness.RETAKE_STEPS`), which the phone shows before and during
the retake and Import 3D lists under the error. What refuses a scan:

- **The toes are missing**: seen from above (the insole outline), a foot
  rounds off to its toes. 5 mm in from the front, the outline is only a third
  as wide as the ball of the foot on the synthetic test feet (0.33); cut off
  25-50 mm short, it's square, 0.62-0.84 (15 mm short, 0.54: left to the
  length check below). Over 0.6 is refused.
- **The heel is cut off**: the same at the back, against the heel's own
  width (0.47 whole on the test feet, 0.66-0.80 cut 8-30 mm short). Over 0.65
  is refused.
- **The heel is missing** or **the scan is torn near the floor**: the two
  older checks below (the back of the scan far above the floor; open edges
  near the floor), which only warned before.
- **The forefoot was rolled onto one edge** (more than 5 mm between the two
  sides of the ball once the floor is set): the insole would put a wedge
  under the raised side, and a first fit has no posting. The only one of
  these that Make insole refuses too, for a scan kept before the check.
- **Much shorter than another scan**: more than 12 mm shorter than the
  newest kept sole scan of the other foot, or of the same foot. Object
  Capture closes a gap it never saw with a guessed surface, and an end that
  curled or was cut off only a little doesn't look square, but it does make
  the foot short. The case that started this: the left sole-up scan
  `LIDAR_nwb_relaxed_L_20261027-151404-89df` made a 227.0 x 86.3 mm
  outline against 246.4 x 102.3 mm for the right foot's scan that afternoon,
  and passed every check before this one.
- **Not one whole foot**: the outline's length or width/length is outside an
  adult foot's (180-330 mm, 0.28-0.50), e.g. both feet caught together. Also
  a sole scan in more than one large piece (the second at least a fifth of
  the biggest's area): each is prepared and the one whose arch is on this
  foot's inner side is kept, as with two foam prints. Until 5 Dec 2026 the
  biggest was always kept with a warning and never refused. Now, when no
  single piece looks like this foot, the scan is refused if the biggest could
  be the wrong foot: two pieces both look like this foot, the biggest looks
  like the other foot, or two or more pieces are the size of a foot (those
  same limits). A very flat foot's arch reads level, so with both flat feet
  in view neither says which foot it is: refused, unless the biggest reads
  level and every other piece reads as the other foot (then the biggest is
  this foot, kept with a warning). A piece whose outline can't be measured
  (almost nothing of it near the floor) isn't counted as foot-sized. With only one foot-sized
  piece (a flat foot beside part of the bed) the biggest is kept with a
  warning to check it is this foot, not refused. Make insole doesn't refuse:
  it keeps the biggest and warns, and says not to print it where the arrival
  check would refuse. SYNTHETIC (tests/test_completeness.py): a right and a
  4% bigger left `shaped_foot` side by side, asked for the right, used to
  keep the left; now the right. Two flat slab feet side by side (one
  mirrored, 4% bigger): refused; a flat foot beside a 200 x 150 mm slab:
  kept with a warning; a flat foot made 4% bigger beside a left
  `shaped_foot`, asked for the right: the flat foot kept with a warning.
- **The studio couldn't prepare it at all** (no foot found on the floor).

The end-shape thresholds were set on SYNTHETIC scans (tests/synth.py's
`shaped_foot` and `curved_foot` with an end cut off and closed over, as
sole-up scans in metres, Y up), not on real feet; the numbers above are from
those runs.

First run on real scans (`scripts/check_completeness.py` on the studio's
captures, 2026-10-28): the right sole-up scan
`LIDAR_nwb_relaxed_R_20261027-151404-2349` is kept (244.1 x 89.6 mm, toe end
0.23, heel end 0.48). The left sole-up scan 89df and its duplicate 537f
(228.2 x 79.8 mm, toe end 0.46, heel end 0.59, toe tip 17.8 mm up) are
refused, by the length check: 16 mm shorter than 2349. Their ends weren't
square enough for the shape checks. The legs-flat scan
`LIDAR_nwb_relaxed_L_20261027-151815-2190`, which caught both feet merged,
read 264.9 x 254.3 mm and was kept by that first version; the *not one whole
foot* check was added for it. Four real scans: the thresholds aren't proven
by them.
Those lengths predate laying hung-up toes flat (29 Oct): 89df's toe tip was
17.8 mm up, so it may read longer now; not yet rerun. Saved measures from
before are measured again before a length comparison, and a sole scan's
insole made before then shows as out of date until it's made again
(`foot_prep.prep_version(kind)`, one per scan kind: changed again on 30 Oct
for both sole kinds, and legs-flat scans also for how one leg is read; on
25 Nov for resting where the sole stands; and on 8 Dec 2026 for both sole
kinds, because a scan with more than one large piece (both feet, say) now
keeps the piece that looks like the chosen foot rather than the biggest, so
an insole or printed shoe made before from a two-foot scan whose other foot
was the bigger piece shows as out of date and has to be made again).
Saved measures are also taken again when the measuring itself changes
(`completeness.MEASURES_VERSION`, saved with the preparation's as
`measured_as`; changed on 6 Dec 2026 for the toe-tips reading and the
two-foot-sized-pieces refusal); that doesn't make an insole out of date,
which goes by the preparation alone.

**Noted, not refused: the tips of the toes weren't scanned** (30 Nov 2026).
Looking down at a sole that faces the ceiling, the phone sees the underside of
the toes but not their tips, and Object Capture closes the model there with a
guessed top that meets the sole in a thin edge, short of where the toes end
(docs/scanning-guide.md, "Where the right foot's length goes"). The outline
can't see it: the underside is all there. `completeness.measure` reads
`toe_tips`, the scan's thickness 5 mm from its front against 30 mm back:
whole SYNTHETIC toes 1.0 (0.92 and 0.68 raised 20 and 35 degrees and laid
flat); the real sole-up scans 2349 0.25 and 89df 0.30. The legs-flat 2190
(refused anyway: both feet in it) reads 0.56, not caught though its toe tops
look guessed too. The thickness is read from a cut through the mesh, so long
guessed triangles count where they are. Since 5 Dec 2026 each cut reads only
its connected piece in line with the toe that reaches furthest (a closed loop,
or, where the scan is open there, the open runs across that toe's span: its
sole and a guessed top apart from it; 30 mm back, its span 5 mm back, as the
sole there can be one open run under every toe), not separate toes or the
other foot beside it; the real-scan figures above were read across the whole cut
before that and haven't been read again. Below 0.5 Make
insole says the scan reads short and to check its length with a ruler, and the
arrival check keeps the line under `completeness.notes` with the scan (it isn't
sent back to the phone, nor shown to Claude's look on arrival). It refuses
nothing yet: both real sole-up scans so far have it, and the toe lap meant
to fix it (the second lap's last part) hasn't been tried on a real foot. Once a
real scan with that lap reads its tips whole, it can refuse. 0.5 is a judgment:
a toe that rounds off over half its thickness is still about 0.8 thick 5 mm in.

A standing foot and a foam print aren't checked. Make insole on a
scan kept before this check still lists the same problems as warnings. To see
what the check makes of the scans already in the studio, without changing
them: `.venv/bin/python scripts/check_completeness.py`.

### Whose foot: another person's scans

Every scan belongs to someone: its *person* (capture.json `person`), blank
for the studio's owner. The checks that compare one scan with another stay
within one person's scans (`src/footscan/people.py`): the arrival check
above ("shorter than your other foot's scan"), *Compare scans*, and the
review's left/right pairing. Before this, a second person's smaller foot
was refused on arrival as "25 mm shorter than your right foot's scan"
(SYNTHETIC foot at 90% beside one at 100%, 30 Nov 2026).

- Import 3D has a *Whose foot?* box (blank: yours). The iPhone app doesn't
  send a name yet, so its scans are the owner's; to scan someone else's foot
  with it, import their model on Import 3D for now.
- `PUT /api/captures/<id>/person {person}` puts the name right afterwards.
- The owner's default saved shoe isn't put on another person's foot: with no
  shoe or length given, theirs gets the generic outline sized from their
  foot.
- The review (`review.spec_for`) holds another person's insole to their own
  entry under `people` in review-spec.json, if there is one
  (`{"Sam": {"shoe", "size", "target_length_mm", ...}}`), else to the
  shoe's insole length given at Make insole; sized from the foot, it is
  flagged until a length is given. The owner's shoe, and its stock insole's
  thickness, apply to the owner's foot only.

### Claude's look on arrival (off unless asked for)

The checks above only catch what someone thought to measure. Object Capture
usually closes a part it never saw with a smooth guessed surface, which none
of them sees. Started with `footscan serve --check-scans-with-claude` (and
`pip install anthropic`, `ANTHROPIC_API_KEY` on that computer), the studio
then shows Claude each sole scan that passes them
(`src/footscan/second_look.py`): the prepared foot drawn from six sides, the
model as it arrived from two, and the measures above. Claude answers *keep*
or *scan again*, naming each problem from a fixed list (the ones above, plus
*parts of the sole look guessed* and *this doesn't look like a sole scan*)
with one short sentence on what it saw. A *scan again* is refused exactly
like the studio's own refusals: the phone shows *Scan again* with the
studio's own steps for each problem (`completeness.RETAKE_STEPS`), so the app
needs no update for it. Claude never changes the shape and makes no insole:
Make insole still makes it, with the generator, from the scan as it is. It
is told to judge the scan, never the foot (its shape, arch or health).

If Claude can't be reached, declines, or answers in another form, the scan is
kept and why is saved under `completeness.second_look`. Every look, kept or
refused, is one line in `data/second-looks.jsonl` (never committed), so how
often it refuses, and for what, can be checked. A scan it refuses can't be
taken anyway: start the studio without the flag to keep one.

What is sent to Anthropic: the eight pictures (grey renderings of the 3-D
model, no photographs) and the measures. Not the capture's name, the
person's, the phone's, or the model file.

**Not tried on a real scan yet (2026-11-19).** No API key has been used with
it: the tests use a stand-in for Claude. Before trusting a refusal, run
`scripts/second_look_eval.py --foot left|right` on a real sole scan (it cuts
known damage into it, and asks Claude only about cases the arrival check
lets through, as the studio does), and send scans known good and bad through a studio with the flag on.

Before either is rested, scan noise is measured and, if there is any, blurred
out (over about 4 mm), and on a noisy scan the floor is set from smooth fits
under the heel and both sides of the ball of the foot rather than from the
noise's lowest specks. How well all this reads a sole, clean and noisy, and
how that compares with published foot scanners: [benchmark.md](benchmark.md).

Checked on synthetic feet with a 12 mm arch (tests/test_insole.py): sole
up, tipped 25 degrees, with a bed in the scan, and a print pressed 30 mm
into a foam block on a table with the box 1.5 degrees off level, each in
metres, Y up, turned. Both give 11.0 mm of fill (12 minus the 1 mm relief)
on the inner side for each foot, the tip and tilt are recovered (25.0 and
1.5 degrees) and the print's depth reads 30.0 mm. Not yet checked on a
real scan of either kind.

Checked on the phone's real shoe scan: both warnings fire (its floor
contact is 165 x 48 mm, and its whole underside is closed), as they should
for something that isn't a foot.

## Comparing two scans

```bash
.venv/bin/footscan compare scan-1.obj scan-2.obj --foot right --kind sole_up --kind-b sole_hanging
```

(or *Compare scans* in the research library). Each scan is prepared exactly
as Make insole prepares it; the two soles' height maps are lined up flat on
the table (turn and slide only, heights and tilts left as they are) and
compared at every point both scans saw, more than 6 mm in from the edge:
typical and 95% height difference, bias, arch top and outline gap, in mm.
Two scans of the same foot in the same pose that agree closely mean the
foot held still; it's how to choose between the knee-bent and legs-flat
poses, and the same repeat-scan measure foot-scanner makers publish
([benchmark.md](benchmark.md)).

## Is the insole repeatable?

```bash
.venv/bin/footscan repeat data/captures/<id>                    # the same scan, made 3 times
.venv/bin/footscan repeat data/captures/<id> data/captures/<id2>  # two scans of one foot
```

`footscan compare` asks whether two *scans* agree; `footscan repeat`
(`src/footscan/insole_repeat.py`) asks the same of the *insoles* made from them,
made as the studio makes them (its top and build), at one length for both
(`--length`, default 275 mm, the review spec's shoe, so the outline is the
same shape and passes its own length check; `--from-foot` sizes each from its
own foot instead).

- **One scan**: the insole is made three times, each in a fresh Python
  process with a different hash seed, and every file it writes (3MF, STL,
  JSON, summary sheet, paper template, print notes, 3-D preview) is
  compared byte for byte. The 3MF's model is hashed on its own too
  (*shape*), so two computers can be compared even if their zip compression
  differs. The first run of this check found one difference: a 3MF is a
  zip, and zip stamps each entry with the time it was written, so the same
  insole made seconds apart was two different files. Entries now carry a
  fixed date (`insole.ZIP_DATE_TIME`; the Bambu project too).
- **Two scans**: both insoles are lined up flat by their outlines (turn and
  slide only) and compared on the arch support as printed (height above the
  base, and where along the foot it peaks), the heel cup's rim (back, inner,
  outer) and the printed top at every point 3 mm or more in from the edge
  (typical, 95%, largest). The goal's target is 1 mm on the arch support and
  each heel cup rim. Exit code 0 within it, 2 outside it.

Measured 30 Nov 2026 on PR #12's designed top (heel cup hugging the heel's
side, 514aa35) with the standard build, 280 mm:

- Right sole-up scan `LIDAR_nwb_relaxed_R_20261027-151404-2349`, made 3
  times: every file the same, byte for byte, in the cloud container (Linux)
  and on the owner's Mac (Apple chip, Python 3.14; checked on the commit
  before the heel cup change: the same 8 hashes on both computers). Checked
  again on 2 Dec 2026 on main with PR #12 and #62 merged (cloud): 3 runs,
  all 9 files the same, byte for byte.
- The same scan re-placed on the mat (`insole_repeat.moved`: turned 5 to 180
  degrees, slid up to 64 mm, tipped up to 3 degrees): the insole's vertices
  came out the same to the last bit. Where the foot sat on the mat changes
  nothing.
- The same scan with SYNTHETIC noise added to every vertex (3 seeds each):
  0.25 and 0.5 mm, all within 1 mm (arch support at most 0.59 mm apart, heel
  cup rims at most 0.9 mm); 1 mm, two seeds out: the outer rim 5.2 and
  5.7 mm apart, the arch support 1.68 mm in the third. (Before the cup hugged
  the heel, 0.5 mm already put the outer rim 1.3 mm out.)
- The only real pair of scans of one foot, left `..._L_20261027-151404-89df`
  (sole up) and `..._L_20261027-151815-2190` (sole hanging, both feet in it,
  torn near the floor): arch support 0.27 mm apart, heel cup rims 0.0 back,
  3.8 inner (8.2 against 12.0), 0.1 outer; the top within 0.01 mm at a
  typical point, 2.3 mm over 95%, up to 8.7 mm inside the back 20%. Sized
  from the foot instead, the inner rim was 10.0 mm apart. Two scans of
  different kinds, both flawed (89df is refused on arrival): not yet a
  measure of repeat scans, which need three sole-up scans of one foot in a
  row.

### Copies of one scan with known changes (`scripts/noise_spread.py`)

Until there are three sole-up scans of one foot in a row, the same question
can be asked of one scan and copies of it changed in known ways, each made
into an insole as Make insole makes it (275 mm, designed top, standard build)
and compared with the first: SYNTHETIC noise on the scan as the app sent it
(`synth.speckle`: offsets along the surface, blurred to 2 mm across), the
scan turned on the mat, and, for sole-up scans only, the prepared foot's front
cut off by a plane across it and handed over again as a sole-up scan, as when
the phone misses the toe tips (the cut is capped flat where the mesh round it
is closed). A copy the studio would refuse is a "not measured" row and the run
goes on. Every copy is SYNTHETIC; the scan file is only read.

```bash
.venv/bin/python scripts/noise_spread.py data/captures/<id> --sigma 0.25 0.5 1.0 --seeds 3 [--detail] [--json out.json]
.venv/bin/python scripts/noise_spread.py --synthetic     # tests/synth.py's curved foot
```

Measured 10 Dec 2026 on main 9c9c057 (the 9 Dec "medium" shape, PR #75 and
#76), on the owner's Mac:

- Right sole-up scan `LIDAR_nwb_relaxed_R_20261027-151404-2349` (rims 11.9
  inner / 12.0 back / 10.0 outer, arch support 9.93 mm above the base):
  turned -25 and 40 degrees, nothing moved. Front cut 5, 10 and 16 mm short:
  within 1 mm (arch 0.04 mm at most, outer rim 0.4 mm); the top 95% within
  0.31-0.85 mm, largest 1.7, 3.0 and 4.4 mm. What is placed at a share of the
  scanned length (the arch wall's end, the ball's raised sides from 62%) moves
  back with a short front: 16 mm short is about 10 mm at the ball.
  Noise 0.25 mm: arch 0.21-0.78 mm, outer rim 0.3, 0.4 and 1.3 mm (one copy
  out); 0.5 mm: outer rim 1.3, 1.3 and 1.8 mm (all out, arch under 0.7 mm);
  1 mm: outer rim 1.1, 3.6 and 0.8 mm. The outer heel rim is the weak spot:
  it stands on the scanned heel's side plus the hug (`HEEL_HUG_MM`), and the
  noise mostly lifts it (to 11.1-11.8 mm), once dropping it to 6.4 mm.
- Left sole-up scan `..._L_20261027-151404-89df` (refused on arrival; rims
  8.0 inner / 12.0 / 11.9, arch support 18.14 mm): noise 0.25 and 0.5 mm put
  the arch support 1.6-2.1 mm and the inner rim 0.8-2.1 mm out in 5 of 6
  copies. Its front cuts were made from the prepared foot handed over again,
  which by itself read it 252.8 mm long instead of 221.7: a flawed scan's
  front-cut rows say little.
- The SYNTHETIC curved foot (`--synthetic`, cloud): front cut up to 16 mm,
  arch 0.06 mm and rims 0.1 mm at most; noise 0.25 mm all within, 0.5 and
  1 mm a heel rim 1.5-3.1 mm out in 4 of 6.

How rough each copy's sole reads (`roughness`, the sole less itself smoothed
over 3 mm) is printed beside each noise level, but it does not rise steadily
with the noise added (2349: 0.22 mm as scanned, 0.29, 0.23 and 0.25 mm at
0.25, 0.5 and 1 mm), so it can't yet say which noise level a real repeat scan
matches. Only repeat scans can.

## How the shape is made

The bottom of the foot is the input that matters: the insole's top surface
*is* the scanned underside of the foot, set 1 mm below it. The generator
looks straight up from under the floor every 0.5 mm. Where the scan saw the
sole (a downward-facing surface), its height is used; where it didn't (the
sole was pressed on the mat, or a hole), the insole is flat. **Unseen sole is
never guessed upward**, and the report says how much of the sole, and of the
arch, the scan actually saw. If it saw almost none of the arch, it warns:
scan again with a low lap aimed under the inner arch.

### How it's built: a printed shell under a soft top cover

Every commercial custom insole (16 makers compared, 30 Nov 2026) is a
firmer shell under a soft top cover, usually 2-3 mm of EVA foam or a
foam-backed fabric, and comes to 4.5-5 mm at the forefoot in all (thin
versions 3-3.5 mm). So the insole is now built the same way
(`InsoleParams.build`, `footscan insole --build`, the studio's
`STUDIO_BUILD`):

| Build | Cover | Shell (heel, ball, toes) | With the cover (heel, ball, toes) |
|---|---|---|---|
| standard (the studio's and the command's default) | 2.5 mm | 2.5, 2.35, 2.0 mm | 5.0, 4.85, 4.5 mm |
| thin (tight shoes) | 1.0 mm | 2.5, 2.35, 2.0 mm | 3.5, 3.35, 3.0 mm |
| bare (the shell alone, as before) | none | 3.0, 2.7, 2.0 mm | |

The ball is at 72% of the foot's length, where nothing is filled. These
are **judgments** drawn to the commercial ranges, not measured on a worn
insole. The ASICS Gel-Resolution X's own insole is 5.3 mm thick
(RunRepeat's lab), so the standard build is no thicker than the insole it
replaces (`review-spec.json` `stock_insole_mm`; the review packet's
`top_cover` check flags a bare shell, a total outside its build's range,
or one thicker than the stock insole).

The cover is **not printed**: cut it from a sheet with the paper template
(the same outline; the template says so; where the designed top has an
arch wall, along the arch it follows the template's long dashes instead, so
it covers the wall's top too) and glue it over the whole top, heel cup and
arch included. The print notes say what to buy and how. The
shell's top is the finished top less the cover: worn without it, the foot
sits lower on bare TPU, so the notes say not to. The summary sheet gives
the cover and the thickness with it, and tells the wearer to take the
shoe's own insole out first (this insole replaces it, never goes on top).



Read straight off the scan, the top carries every bump in the phone's
model: on the scan below, slopes up to 11.6 mm per mm and 367 grid cells
steeper than 2 mm per mm past the heel, ledges a foot would stand on, not
the foot's shape. A flat slab stood beyond the scanned foot out to the
outline (the "rim" round the bottom). Brandon compared it with a
commercial custom insole and called it a major problem. So the top now
has three shapes (`InsoleParams.surface`, `footscan insole --surface`):

- **designed** (what the studio and `footscan insole` make; `InsoleParams`
  itself still defaults to scan): a smooth standard footbed. A heel cup bowl,
  flat in the middle and rising to the cup's depth at the outline's edge
  over 18 mm, full back to 18% of the foot's length and gone by 24% on the
  outer half (22% to 34% along the inner edge, where it hands over to the
  arch); an arch ridge along the inner side, from 12% of the length to the
  ball, peaking where the scan's arch is highest (33-55%); the forefoot and
  toes flat. Only the arch's height and where it peaks are **measured**
  (least squares against the scanned fill, never taller than the scan
  leaves room for over half its top, capped at `max_arch_fill_mm`); the
  rest is a **judgment**, drawn to look like a footbed, not measured from
  any device. The sheet says so.
- **scan**: the scanned sole set 1 mm below, lightly smoothed (below).
- **smoothed**: the scan smoothed over a few mm and carried out to the
  outline's edge.

The smoothed and designed tops are held under a **ceiling** made from the
scan: the scanned sole's lowest point within 3 mm, smoothed, plus 0.5 mm,
and no more than 1 mm above the sole smoothed as the scan top is; in the
heel it may also rise to the scan top itself (so the cup can climb the
heel's curved-up sides where the outline runs inside the heel); past the
foot's edge it rises at 45 degrees (steeper round the heel). A ring of
missed rays along the foot's own outline (they graze its steep side) is
read as the seen sole beside it, not as height 0. So the top can be lower
than the foot: it is held under the scanned sole less the relief, smoothed,
and only where the sole has a narrow pit or a sharp step can the smoothing
stand it up to 1.5 mm above that line (so closer to the foot than the
relief there). The heel cup wall under the foot is never more than 0.5 mm
above the sole, as with the scan top.

**The designed heel cup hugs the heel's side** (Brandon's choice,
2026-11-30, over widening the heel past the 75.6 mm heel-seat limit): round
the heel, where the generic outline runs inside the heel, the cup could only
stand as high as the scanned heel's side, 7-9 mm on scan 2349, under the
10-14 mm a lab calls a standard cup. So there the designed top may stand
up to 3.0 mm (`HEEL_HUG_MM`; 2.5 until 9 Dec 2026, below) above the scanned heel at the outline's edge,
fading to none 6 mm in (`HEEL_HUG_BAND_MM`), only over sole the scan saw,
and never under the heel's middle. It sits under the 2.5 mm soft cover,
which at 3.0 mm it is thicker than, and the sheet says to check the heel's
sides for pressure marks. For the
designed top the separate heel cup wall (step 4 below) is no longer added:
the bowl itself reaches the cup's depth at the outline, so the rim comes
from the outline and the cup's depth, not from the scanned heel's noisy
sides (two scans of one foot gave walls up to 10 mm apart). Single missed rays among seen sole
(under 4 mm²) are read as the sole beside them; real gaps stay at 0.

Whether the designed top fits and feels better than the scan top is not
known until one is worn: the choice rests on the measured smoothness and
on its never standing into the foot, and the scan top stays available
(`--surface scan`). The printed clog's footbed keeps the scan top
(docs/footwear.md).

On the right-foot sole-up scan `LIDAR_nwb_relaxed_R_20261027-151404-2349`,
generic outline at 280 mm (2026-11-30, the Mac): roughness past the heel
zone (RMS of the top's Laplacian) 1.448 per mm for scan, 0.181 for
smoothed (before the ring change; with it the smoothed top rose along the
whole edge, so smoothed does not read over the ring) and 0.051 for
designed; steepest slope 11.6, 1.9 and 0.94 mm per mm (367, 0 and 0 cells
steeper than 2). Designed: arch support 9.10 mm as printed at 39% of the
foot's length on the inner side (fitted 11.09, room 9.52); heel cup rim
12.0 mm at the back, 9.6 inner, 7.9 outer (the scan top on the same
outline: 12.0, 10.5, 0.7); the top at most 0.5 mm above the seen sole less
the relief. The review packet's checks all pass on it except length, which
fails only because the spec is for a 275 mm shoe. Nothing designed has
been printed or worn yet; the 50 mm arch trial piece (below) is the first
thing to print.

### The arch: total contact and the arch wall

Brandon printed the designed pair above (280 mm, 2 Dec 2026) and found it
"basically a flat slab" beside his first print, which was much more snug.
Measured on the same scan, `LIDAR_nwb_relaxed_R_20261027-151404-2349`
(cloud, 3 Dec 2026):

- His first print (28 Oct) had the foot's own outline and the scan top. Its
  outline reached about 15 mm further in under the arch than the shoe's,
  and the arch stood 19.7 mm above the base (22.4 mm off the table).
- The shoe-shaped (generic) outline's inner edge stops at the arch's border,
  where the scanned sole is only 9-12 mm up; the rest of the arch hangs
  past it, up to 25-29 mm. The designed ridge then stood 9.1 mm above the
  base, 11.3 mm off the table at its highest. Published figures for
  commercial arch supports, not our runs (the commercial comparison doc,
  30 Nov 2026): OutdoorGearLab measured 13 aftermarket insoles at 10-32 mm
  off the table, most 14-27; Tread Labs gives 27-36 mm; CURREX's own chart
  gives the AcePro 31.75 mm; taken together, most stand 14-36 mm. Across 25-60% of the foot's length its top lay on average
  3.5 mm under the scanned sole less the relief (90% within 6.1 mm).

Two changes, both on the designed top only, and the bottom on the bed is
still the outline (the insole still drops into the shoe):

- **Total contact** (`_contact_weight`): over the inner side and the
  middle of the midfoot (from 10-18% of the foot's length to the ball, and
  from the inner edge to the middle, fading out to none on the outer 30% of
  the insole's width) the top is the scanned sole's smooth lower envelope (the
  ceiling less its 0.5 mm), wherever that stands above the ridge. Not the
  outer side: an unloaded sole-up scan holds the foot's outer border
  curled up off the floor (5.6-7.7 mm along the outer midfoot on this
  scan); standing, it spreads onto the floor, and filled it would tip the
  foot outward, a posting a first fit must not have.
- **The arch wall** (`_arch_wall`, `InsoleParams.arch_wall`,
  `footscan insole --no-arch-wall` to leave it off): along the inner side of
  the midfoot (growing in from 24% to 32% of the foot's length, full to
  58%, fading out under the start of the ball and gone by 72%, where the
  ball's cap is whole; until 9 Dec 2026 full to 52% and gone by 62%) the
  top goes on past the outline's inner
  edge, leaning out up the inside of the shoe, as a commercial arch
  support's side does. Its top is the designed top there, the scanned
  underside of the arch less the relief, never above it; its underside
  rises 1 mm per mm out from the edge (45 degrees: it prints without
  supports and lies along the curve where a shoe's footbed meets its
  upper). It reaches out as far as it stays at least 3 mm thick (top to
  underside, straight up), at most 16 mm, smoothed along the foot; its rim
  is rounded to the same 4 mm radius as the outline's edge, and where it
  goes on from the outline the edge is neither bevelled nor rounded, so
  the top has no step there. Where and how far are **judgments**; the
  height comes from the scan.

On that scan at 280 mm, standard build: arch support 18.4 mm off the table
(9.3 mm above the base inside the outline), the wall from 69.5 to
138.5 mm from the heel, reaching up to 15.4 mm past the edge, its rounded
rim up to 16.3 mm off the table; bottom 98.5 mm wide (the outline,
unchanged), 99.5 mm across with the wall, 18.4 mm tall; heel cup rim 12.0
back, 11.8 inner, 10.3 outer (unchanged); roughness past the heel 0.050,
steepest slope 0.83 mm per mm. The arch's height off the table is taken on
the inner half past the heel cup (from 34% of the foot's length), so it is
never the cup's rim. Inside the
outline the top stands at most 0.24 mm above the seen sole less the relief
over 99% of it, as before; on the wall it is everywhere at least 0.99 mm
under it (2.5 mm under on average), so about 2 mm under the skin.
Nothing with the wall has been printed or worn: SAFETY.md's break-in and
skin check apply (the sheet says to check the inner arch for pressure
marks), and a higher arch than the last print is no reason to skip them.

**Closer under the arch's border (4 Dec 2026).** Brandon printed from that
set and found the arch "still pretty low". Measured on the same scan
(cloud, 4 Dec 2026): unloaded, the inner border of his arch stands
16-20 mm above the floor at 35-50% of the foot's length, rising about 1 mm
per mm toward the foot's edge. There the top stood 2.2-3.5 mm under the
foot 6-12 mm in from the foot's edge (1 mm of it the relief), 3-8 mm
under it 3 mm in, and the wall stopped 2 mm short of the foot's edge, its
4 mm rounded rim under the arch's highest part; the first print was
1.0-1.5 mm under the foot there. The cause: total contact was held to the
ceiling's lower envelope (the lowest sole within 3 mm, smoothed), which
sits well below a sole that rises that steeply. Two changes:

- Under total contact the ceiling is the scan itself, smoothed as the
  "scan" top is (as round the heel's sides already), never more than
  0.5 mm above the scanned sole less the relief; the contact top is the
  scanned sole less the relief, smoothed the same way (so it keeps the
  whole relief on flat sole too), held under that ceiling. The ridge and
  the heel cup stay under the lower envelope as before.
- The wall may reach `ARCH_WALL_PAST_FOOT_MM` (2 mm, the foot outline's
  own margin) past the foot's scanned edge, so its rounded rim is beside
  the arch's border, not under it; only where the foot itself reaches past
  the outline's edge (where it doesn't, there is no wall, as before).

Result, same scan, 280 mm, standard: the top 1.2-1.3 mm under the foot
from 12 mm in to 3 mm in from its edge at 40-50% (1.2-2.1 mm at 35%),
1.12 mm under at the closest on the inner half; arch 22.0 mm off the table
(the first print: 22.4, on a 3.0 mm base against this one's 2.5), rim up
to 18.5 mm, the wall reaching 15.9 mm past the outline's edge; 280.0 x
100.0 x 21.6 mm; bottom 98.5 mm wide and heel cup rim 12.0/11.8/10.3 mm,
unchanged; roughness past the heel 0.050, steepest slope 0.96 mm per mm.
On the wall the top is everywhere at least 0.09 mm under the scanned sole
less the relief (0.7 mm on average). This is the unloaded arch's own
height, not above it: standing, the arch comes down
onto it, and pushing it higher than the scan would be a correction, which
a first fit does not make (SAFETY.md).

**A firm arch zone (4 Dec 2026).** Standing on the print from that set
(18.4 mm arch, TPU, the project's 20% gyroid), Brandon felt no support at
all on either foot. The shape was there; the print gave under his weight. A
commercial arch support is a firm shell under a soft cover, so the arch is
now printed firmer than the rest, without changing its shape:
`InsoleParams.firm_infill_pct` (`footscan insole --firm-infill PERCENT`,
default 100; 0 for one density everywhere) sets the infill of the inner
half of the midfoot, from `FIRM_ZONE_FROM` (22% of the foot's length, past
the heel cup's middle) to the ball (`forefoot_from`), from the outline's
middle line out over the inner edge, the arch wall included (`_firm_zone`;
where the wall goes on a little way under the start of the ball, since
9 Dec 2026, the zone takes in that part of the wall alone, so the ball
itself isn't printed firmer).
The insole 3MF carries that zone as a note (`footscan:firm_zone`), and
`python -m footscan.bambu` turns it into a Bambu Studio modifier: a block
straight up through the insole over the zone, with its own
`sparse_infill_density`, so the slicer fills it denser and prints the rest
at the project's 20%. Another slicer ignores the note and prints the insole
uniform, and so does the plain file opened in Bambu Studio itself; the
print notes and the sheet say so. The infill must be above the project's
20% (or 0): a zone softer than the print round it would not be firm. The
zone starts at 22% so that it takes in the whole arch wall (from 24%); that
also takes in the heel cup's inner rim where it runs into the arch (to
34%), which the sheet names as a place to check. On scan 2349 (right, 280 mm, standard;
cloud, 4 Dec 2026) the zone runs 54.0-150.5 mm from the heel and covers
45.7 cm². How firm is right is not known: nothing printed this way has
been stood on yet, so the first prints should compare two settings (for
example `--firm-infill 60` and the default 100) by pressing and standing. It
is the same shape at the same height, not a higher arch, so it is not a
correction (SAFETY.md); being the firmest part, the inner arch is the place
to check the skin during the break-in.

**The outer side too (4 Dec 2026).** Brandon looked at the firm set's
models and found them "completely flat other than the hump under the
arch". Measured on the same scan at 280 mm, standard (cloud, 4 Dec 2026),
as the gap between the scanned sole and the top: along the outer half of
the midfoot (20-60% of the foot's length) it was 3.5 mm on average (90%
within 6.6-7.8 mm), against about 0.2 mm on his first print, which
followed the scan across the whole width. Total contact had been kept off
the outer side on purpose: unloaded, the foot's outer border curls up off
the floor (4.4-4.8 mm on average there, more at the very edge), and
standing it spreads onto the floor. But that is the same as the arch on
the inner side, which comes down onto its support standing, and following
the scanned sole is what a first fit does; nothing is built above it.

So `InsoleParams.contact_outer` (default on) carries total contact across
the whole width from the heel's bowl to the ball. On the outer side it is
held under the lower envelope (built without the heel cup's weight), not
the scan itself, and it only adds to the inner side's total contact, which
is exactly as before (the two are added across the middle, where each
weighs part: taking the larger of the two left a trough there, Codex
review): held to the scan, it
climbed the foot's steep outer side to a 13-15 mm lip at the foot's edge,
with a groove between that and the outline's edge. It is carried flat from
the foot's edge to the outline's. Result, same scan: 0.7 mm under the
foot on the outer side at 20-35% and 0.4 at 35-60% (on average; 90% within
1.2 and 0.6 mm), 0.3 mm across the middle; the inner side, the arch wall (22.0 mm off the table),
the heel cup rim (12.0/11.8/10.3 mm), the size (280.0 x 100.0 x 21.6 mm)
and the bottom (98.5 mm wide) unchanged. The outer side now stands up to
10.5 mm above the base at 20-35% and 9.8 mm at 35-60%, as on the first
print (10.3 and 9.2). The
sheet's arch support is now read on the inner half only, so the outer
border isn't reported as the arch. The skin check (SAFETY.md, and the
sheet's break-in line) now names the outer border of the midfoot.
`footscan insole --no-outer-contact` makes the earlier shape. The report's
`outer_side` gives the outer side's highest point off the table past the
heel cup's outer side (24% of the length) and where it is, and the sheet
says the outer side is followed and how high it stands: 13.22 mm off the
table 59 mm from the back of the heel on the same scan (cloud, 4 Dec 2026).
The sheet's Edge row (the insole's side at its tallest beyond the heel)
measured the outer edge only from 45% of the length, as the inner, and said
7.0 mm on the inner side at 136 mm (the Mac's run of the same scan); with
the outer side followed it now measures the outer edge from where the heel
cup's outer side ends (24%), says where each side was measured from, and
reads 13.2 mm on the outer side 58 mm from the back of the heel (cloud, 4
Dec 2026). That is the edge a shoe's side meets, and where to look for
pressure marks. That 13.2 mm edge was square: the edge's rounding and bevel
started only at 30% of the length (the heel zone's end), so from 24% to
30% the outer edge stood as tall as the followed top beside it, while the
sheet said the edge was rounded (code review, 5 Dec 2026). On the designed
top they now start on the outer side where its heel cup ends (24%; see
the rounding below).

**The front of the arch and the heel's outer rim (9 Dec 2026).** Brandon:
his first print (28 Oct, the foot's own outline and the scan's top) was the
most snug to his foot but didn't fit a shoe, and the later prints fit the
shoe but "won't help the foot at all"; he asked for the medium between the
two, and for the review thread to agree it is reached before it is done.
Measured on the right sole-up scan `LIDAR_nwb_relaxed_R_20261027-151404-2349`
at 275 mm, standard (the scanned sole placed as `sole_in_place` places it,
on a 1 mm grid; cloud), the 6 Dec set already met the first print from the
heel to the middle of the arch. Two places fell short.

Just behind the ball, the arch wall was gone by 62% of the length while the
foot's inner border still hangs past the outline's edge there: of the
footprint's 5 mm edge band on the inner side at 54-62%, 100% was more than
3 mm under the sole, against about 19% on the first print (the review
thread's run). The wall now stays whole to 58% and fades out by 72%
(`ARCH_WALL_ALONG`, `_arch_wall_along`, gone where the ball's cap is whole):
23% at 54-62% (14% at 46-54%, 33% at 38-46%), the wall 5.2 mm past the
outline at 62% and none by 66%. So the wall may now reach a little way under
the start of the ball (look.py's ball zone starts at 62%); nothing but this
fade keeps it from going further on another foot, up to 72%. There the
forefoot's cap is blending in, so the wall's thickness is measured against
the top as capped (`forefoot()`, ahead of step 4b), and the firm zone takes
in the wall's part there (to 66% of the foot's length on this scan, 160.5
mm from the heel) but not the ball beside it.
Ending the wall by 62% instead, however late it starts to fade (whole to
52, 56, 58 or 60%), left 73-100% of that band more than 3 mm under the
sole: the wall's reach falls to nothing a few mm before its end.

The heel cup's outer rim stood 9.5 mm at 275 mm (10.3 at 280), under the
10 mm lab band, where the generic outline meets the heel's side low, 31-38
mm from the heel. The hug round the heel's side (`HEEL_HUG_MM`, Brandon's
choice of 30 Nov) goes from 2.5 to 3.0 mm: the rim is 11.9 inner, 12.0 back
and 10.0 outer (10.8 outer at 280 mm). In the heel the top now stands at
most 2.4 mm above the scanned heel, and 1 mm or more above it over 3.4% of
the heel (1.9 mm and 2.2% at 2.5). 3.5 mm gave a 10.5 mm rim but 4.8%, too
close to the review's 5%. The heel's coverage (85% of the footprint over
the insole, 92% on the first print) is the outline's: the generic heel at
275 mm is up to 1.4 mm narrower than the scanned heel. Size unchanged:
275.1 x 99.0 x 21.5 mm.

**The ball's sides (9 Dec 2026, Brandon's choice).** With the ball flat
from 72% on, 87% of the footprint's 5 mm edge band over the ball stood more
than 3 mm under the unloaded sole (25% on the first print). Following the
ball's sides up all the way, as the first print did, brings back the lip
the forefoot cap removes (standing, the ball spreads onto them, by the big
toe's joint). Brandon chose the middle: follow them, but to at most the
stock insole's 5.3 mm above the base (`InsoleParams.forefoot_sides_mm`,
review-spec.json's `stock_insole_mm`; `_forefoot_sides_weight`). From 62%
of the length, as the midfoot's total contact goes out, the top follows the
scanned sole across the whole width, under the scan's own ceiling, and is
gone by 88%, before the toes, where the shoe is lowest. The middle of the
ball lies on the floor, so it stays at the base (2.54 mm off the table
printed, unchanged). The forefoot's cap (`forefoot_cap_mm`, 3 mm) is raised
to 5.3 mm for this top, only along the stretch where the sides are followed
(back to 3 mm by 88%). The 5.3 mm is above the base, as the 3 mm cap and
the first print's 9 mm Brandon chose between are: off the table it would
be 2.8 mm above the base, under the flat cap. The sides are worked out
under the scan's own ceiling, as total contact under the arch is. Same
scan, 275 mm, standard: the sides stand at most 5.3 mm above the base
(7.6 mm off the table) from 67% to 80% (3.9 at 80-84%), highest on the
inner side 189.5 mm from the heel, never above the scanned sole; the cut at
70% stands 7.4 mm off the table (2.9 flat, 12.2 on the first print); 36%
of the ball's edge band more than 3 mm under the unloaded sole by this
document's measure (the review thread counts the band as met at the 5.3 mm
ceiling: 0% on its run of this top before the code-review fixes); the interior of the ball went from 10% to 0% more than 3 mm
off, and nothing presses in. Behind 62% nothing changes on this scan; on another, the raised sides
can leave the arch wall thick enough to go on a little further (it is measured against the top as capped). The sheet's *Under the
ball* line gives how high the sides stand and where, and the skin check
(SAFETY.md, the sheet, the iPhone app) looks along them. A 9 mm cap (the
first print's height) was tried: sides to 7.5 mm, the edge band 34-38%.
`footscan insole --flat-ball` makes the flat forefoot.

The rest of this section describes the scan top and what all three share
(caps, outline, heel cup wall, base, edges).

Then: light smoothing that may only lower the surface; safety caps (20 mm
arch fill, 12 mm heel); the outline (the foot's silhouette + 2 mm; round
the heel, the heel as it is at the cup's 12 mm height + 3 mm, kept small
because a shoe's heel counter is firm); a heel cup wall *outside* the
scanned heel, rising over 2.5 mm, so it holds without pressing in. The heel
is measured at the cup's height because heels bulge out higher up: on the
first real scan, 74 mm across at 12 mm and 86 mm at 30 mm. Measured at
30 mm, that insole's heel came out 92.6 mm wide with its cup wall standing
about 6 mm off the heel each side; measured at 12 mm, 80.2 mm, the wall
against the heel; a flat 3 mm base tapering to 2 mm at the toes. For a sole-up or
legs-flat scan, no fill under the toes from 78% of the length on (a relaxed
unloaded foot curls its toes; standing, they lie flat).

To slide into a shoe: beyond the heel, the base thins toward the outline's
edge to 1.2 mm over the last 4 mm (a smooth S-curve, the distance from the
edge measured at every grid point), so the edge tucks under a shoe's
curving sides instead of riding up them. The heel keeps its full base.

Beyond the heel, the top's corner at the edge is rounded as well: a
quarter circle of 4 mm (`edge_roll_mm`, a judgment) takes the fill down
by 4 mm at the outline, about a third of that 1 mm in, and nothing from
4 mm in. Where the outline cuts through the arch fill (a shoe's or the
generic outline is narrower than a flat foot's arch), the edge stood as a
square wall as tall as the fill, with a sharp corner right under the
arch's border, which is where the skin check (SAFETY.md) looks for
pressure marks, and the corner a shoe's upper catches on the way in.
SYNTHETIC (curved_foot, right, generic outline at 275 mm, 2026-11-25):
the tallest edge forward of the heel, at the inner midfoot, went from
13.7 to 11.4 mm, and the highest printed fill from 12.45 to 12.07 mm (its
peak is near that edge). On the right-foot sole-up scan
`LIDAR_nwb_relaxed_R_20261027-151404-2349` at 280 mm: 12.7 to 10.5 mm. Rounding only lowers the top, so it never comes
closer than the relief to the sole; the heel zone keeps its cup wall as
it was (the rounding fades in with the heel's weight). The sheet's *Edge*
line gives the tallest edge forward of the heel and on which side.

On the designed top the heel cup's outer side is gone by 24% of the
length (`DESIGN_CUP_TO`), sooner than the heel zone's 30%, so on the outer
half the rounding and the bevel start there instead: the same fade over
15% of the length, from 24% (whole by 39%, where it was 45%). Nothing
behind 24% changes (the heel cup and its rim), nor does the inner half,
whose cup reaches on to 34%, nor anything forward of 45%; between 30% and
45% the outer edge is lowered a little more than before, since the fade
is further along there. It only ever lowers the top. The sheet's *Edge*
line says where the rounding and bevel start on each side (the bevel's
start alone when the edge isn't rounded, `edge_roll_mm` 0; no bevel when
the base, tapering toward the toes, is already no thicker than `edge_mm`
by 24%). SYNTHETIC
(curved_foot, right, outer border curled 6 mm, designed, generic outline
at 275 mm; foot 250 mm long, 6 Dec 2026), the outer edge's top just
inside the outline: at 24-27% of the length at most 5.99 mm off the table
before (as tall as with a square, unbevelled edge) and 5.38 mm after; at
27-30%, 6.60 and 5.01 mm; at 30-36%, 6.59 and 4.64 mm. The sheet's
tallest edge went from 6.7 mm at 74 mm from the heel to 5.3 mm at 62 mm,
on the outer side; the heel cup rim (11.6 inner, 12.0 back, 11.9 outer)
and the inner edge are unchanged. Not yet run on a real scan.

Under the ball of the foot, no lip. An unloaded foot (sole up, legs
flat) is scanned with the ball's edges rounding up off the floor, and where
the outline is narrower than the foot those edges became a lip along the
insole's side: on the right-foot sole-up scan
`LIDAR_nwb_relaxed_R_20261027-151404-2349`, generic outline at 280 mm
(2026-11-25), the top stood 8.6-9.0 mm above the base at the inner edge
from 62% to 70% of the foot's length and 7.1-8.6 mm from 70% to 78%.
Standing, the ball spreads wider and would land on it, by the big toe's
joint (SAFETY.md's skin check looks under the met heads). So from 62% of
the foot's length the top's rise is drawn down toward 3 mm, all the way by
72% (`forefoot_cap_mm`, `forefoot_from`, `forefoot_full_at`: a judgment,
past the arch and before the ball), blended smoothly over that tenth of
the length: on that scan, 8.6, 7.8, 6.5, 5.0, 3.6 and then 3.0 mm in 2%
steps from 62%. Only ever lowered; behind 62% (the arch, the heel) nothing
changes. The sheet's *Under the ball* line says so. The printed clog's
footbed (footwear.py) doesn't take this yet.

The sheet also gives the heel cup **as printed**: how high its rim
stands above the base at the back and along each side (the lowest point
of the wall along the heel's side). The wall only stands where the
outline leaves room outside the heel, and a shoe's or the generic outline
can be as narrow as the heel. On that same scan at 280 mm: 10.5 mm on the
inner side, 12.0 at the back, and 0.7 mm on the outer side, where the
generic outline's heel (73.5 mm across at 280) is no wider than the heel
standing; the review packet flags a side under 10 mm, the bottom of the
lab standard band (or under the depth asked for, if less) (`heel_cup_rim`). A saved shoe's own outline, with room round the heel,
is the fix; a wider generic heel was tried (80 mm) and judged too wide
for the shoe.

The sheet's *Highest fill* is the whole insole's, and on a flat foot it
can be the heel's rounded back rather than the arch: on that same scan
(generic outline, 2026-11-25) it is 12.0 mm at the heel's back edge, at
275 and at 280 mm. So the sheet and the review packet also give the
**arch support as printed** (`arch_fill`): the highest printed fill
between the heel zone and the ball's cap (30% to 62% of the foot's
length), where it is and on which side. On that scan: 10.51 mm at 275 mm
and 10.66 mm at 280 mm, on the inner side at 40% of the foot's length, near
the outline's inner edge (the foot's own highest fill, 20 mm at the cap,
hangs past that edge and isn't printed). Where the highest fill is behind
the arch and taller than the arch support, the sheet's *Highest fill* says
"at the heel, behind the arch support".

On the bed: the outline is turned in 0.5 degree steps to find the angle
where it fits the 256 mm bed with the most room to spare, clear of the edges
by 3 mm and of the X1/P1's 18 x 28 mm no-print corner (`bed_exclude` in
the parameters; an empty list for a printer with no such corner, such as an
A1), and the 3MF is placed at that angle. The report's bed line (the studio,
the review packet's `bed` check) is that same search, so it names the angle
the file lies at and its `margin_mm`, the room left at the tightest point;
an outline that can't fit says how far it is short there (`short_by_mm`). Both
are at one point: centred between two edges, an insole 20 mm too long is short
by about 10 mm at each end. When two angles leave the same room (an outline
too long for the bed is held by the bed's edges, and the other diagonal
reaches them just as far), the one further from the no-print corner wins,
so a file that can't fit at least doesn't lie in the wipe corner. The review
packet's `bed` check takes the bed and its no-print area together from
`review-spec.json` (`bed_mm`, `bed_exclude`), the printer actually used; the
clog takes them from its own `bed_mm` and `bed_exclude`. Full detail in
`src/footscan/insole.py`.

## The paper template

A TPU insole takes hours to print, and its outline is only right if it goes
into the shoe. `right-insole-template.pdf` is the insole at full size on
paper (`src/footscan/template.py`), to check first:

- lay the shoe's stock insole on it: the outlines should match, give or take
  the stock insole's own heel cup and the edge it curls up into the shoe;
- put it in the shoe: it should lie flat, heel at the back, without buckling;
- stand on it in the sock the insole will be worn with: the scanned foot near
  the floor is drawn dashed, so where the real toes land against it shows how
  far a scan reads short (the first right-foot scan read about 12 mm short).

Also drawn: thin lines where the top stands 3, 6, 9 ... mm above the base
(the arch support and the heel cup, from the generator's own heights after
the edge is rounded), a ring at the highest printed fill (and one at the
arch support as printed, where that is elsewhere), and dotted lines
5 and 10 mm in from the toe end, to see what a little trimming leaves before
cutting anything. Toes point up the page and it's drawn looking down, so a
right insole's arch is on the page's left.

**Check the scale before trusting it**: print at *Actual size* (100%, not
*fit to page*) and measure the 50 mm square and the 100 mm scale. A page
that was scaled makes the template no check of anything. An insole longer
than the page goes on two (or more) pages; the line marked *A* crosses the
overlap on both: cut the upper page along it, lay it on line A of the page
below so the outline meets, and tape.

The PDF is written by footscan itself (no plotting library), next to every
insole the generator writes, from the command line (`--paper letter|a4`) or
the studio. The studio puts it in the insole's folder but doesn't link it on
its page yet; the header names the page the 50 mm square is on. When it
can't be drawn, the insole's other files are still written, `<name>.json`
says why under `template`, and a template an earlier run left under the same
name is removed first, so an old size is never printed for the new insole.
Checked on SYNTHETIC insoles (`tests/test_template.py`): the outline's width
on the page is the insole's to 0.2 mm, the square and the scale are 50 and
100 mm, and a left insole's arch lands on the page's right.

## The arch trial

`footscan insole --trial` also writes `right-insole-arch-trial.3mf` (and
`.stl`, and a `.txt` of what to look at): the insole between two flat cuts
50 mm apart (`ARCH_TRIAL_MM`, a judgment), centred on the arch support as
printed (kept inside the insole; if that moves it off the arch's top, its
notes say so). Nothing else is changed, so it is the insole there: the
arch, the rounded edge, the base, placed on the bed at the insole's own
angle so the walls and infill run the same way across the arch. Printed first, with
the filament and settings the insole will get and at 100%, it shows the
arch's height and firmness in TPU and whether the rounded edge prints
cleanly. On the right-foot sole-up scan
`LIDAR_nwb_relaxed_R_20261027-151404-2349`, generic outline at 280 mm
(2026-11-25): 50.0 x 79.8 x 15.0 mm, 32.8 cm3, 31% of the insole's
106.5 cm3, from 69 to 119 mm forward of the back of the heel. Print time
wasn't measured (the slicer is on the Mac).

It is a test piece with cut ends, not an insole: its sheet says never to
stand or walk on it. The checks are a thumb on the arch for firmness, and,
seated, the foot resting on it to see whether the high side meets the
arch. Its notes say where it goes (the owner printed the insole instead,
2026-12-02, because they didn't): high side to the big-toe side, its back
end the stated distance forward of the back of the heel. The paper
template marks the piece's two cuts across the outline ("arch trial back"
and "front"); laid between them on the template, with the heel at the
heel end of the dashed scanned-foot line, the piece sits where the
insole's arch would. If it is too hard or too soft, the infill changes, not the shape.
Each run clears a trial left from an earlier one under the same name, and
a trial that can't be cut never stops the insole's own files being
written. The studio doesn't offer it yet.

## The fit-test sheet

A flat sheet, 1.5 mm thick, in the insole's bottom outline, to print first
and lay in the empty shoe: it shows the length and width of the insole's
bottom there before the long TPU print. **It is not a medical device and not an insole:
a flat test piece, never stood or walked on.**

```bash
.venv/bin/python -m footscan.fit_test reports/my-insole/right-insole.3mf
```

It takes the `.3mf` that `footscan insole` wrote, which says itself which
foot it is for (an `.stl` can't, and is refused), and writes a new file
beside it, named after the foot, the insole's length and width, and a mark
made from the outline: `fit-test-right-275.2x96.3mm-98e0ae7c.3mf`. An insole
made again with another outline gets a sheet with another name, and the
command lists the other fit-test files in the folder.
Print it at 100%, take the shoe's own insole out, and lay the sheet flat
with the side that was on the print bed facing down: turned over, it is the
other foot's shape.

- **What the shape is.** The part of the insole that lies on the bed, pushed
  straight up. The heel cup and an arch wall stand above it and aren't shown.
  So its width is the bottom's: an arch wall makes the insole wider above
  that. The width in the file's name is the whole insole's.
  The file holds triangles, not the outline, so the outline is worked out
  from them. The tests hold it to within 0.5 mm of the outline the insole
  was made with.
- **What it checks.** That the file has footscan's own label and the notes of
  a whole insole, with its foot; that the shape is one closed solid; and that
  its flat bottom is in one piece, without a hole (tried down to 0.01 mm
  wide). It doesn't check that nobody changed the file since: one that still
  passes these is taken as it is.
- **The hole it can miss.** One within about 2 mm of an arch wall's edge,
  where the outline is worked out from the wall: it can come out as a dent in
  the sheet's edge, as deep as the hole reaches in, or not show at all.
  `footscan insole` makes no holes, so this takes a file changed since.
- **What it never does.** Replace or delete a file. The same sheet made again
  is left as it is; if a file of that name holds anything else, the command
  stops and says so. It also stops, and writes nothing, if the insole's file
  changes while the sheet is being made.
- **Not checked.** No sheet has been printed, opened in a slicer or laid in
  a shoe. The studio doesn't offer it yet.

Checked on SYNTHETIC feet only (`tests/test_fit_test.py`).

## What's been checked

- Synthetic feet only (`tests/test_insole.py`): on a test foot with a 12 mm
  arch, the insole's arch comes out at exactly 11 mm (12 minus the 1 mm
  relief), on the inner side only; flat where the foot rests; the heel wall
  only outside the heel; left is the mirror of right; a foot whose arch the
  scan can't see gives a flat insole and a warning; posting is refused; the
  3MF is millimetres, one closed object, on the bed. Validated with the
  official 3MF library (lib3mf) in strict mode: no warnings, manifold.
- **From a real foot: one so far** (a right sole-up scan, 21 Oct 2026). Made,
  opened in Bambu Studio, not yet printed or worn. Its accuracy against the
  real foot hasn't been measured (see benchmark.md, *Measuring it end to
  end*).
- The edge rounding, the ball's cap, the heel cup and arch support as
  printed, the mirrored pair, the paper template and the arch trial
  (2026-11-25): SYNTHETIC feet in `tests/test_insole_edge.py`,
  `tests/test_insole_pair.py`, `tests/test_template.py` and
  `tests/test_insole_trial.py`; their numbers on the right-foot sole-up
  scan `LIDAR_nwb_relaxed_R_20261027-151404-2349` are in the sections on
  each. None of these files has been printed, opened
  in Bambu Studio, or laid in a shoe yet.
- Bambu Studio's command-line mode crashed on every file tried, including a
  plain cube, so the open-in-Bambu check is by hand: open the 3MF.
