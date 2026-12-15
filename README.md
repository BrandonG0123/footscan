# footscan — phone scan to printed foot orthotic

> ## ⚠️ This is not a medical device
>
> It must never be presented as one. A foot orthotic changes how load
> travels through the whole kinetic chain; posting an arch wrong can move a
> problem to the knee, hip or back rather than solving it, and playing tennis
> on a bad device compounds it fast.
>
> - **A clinician reviews anything worn for sport.** The pipeline produces a
>   summary sheet for a podiatrist, sports-medicine physician, physical
>   therapist or certified athletic trainer to sign off. No sign-off, no sport.
> - **Break-in protocol:** 1 hour on day one, ramping over two weeks, skin check
>   after every session, and **stop immediately on any new pain**.
> - **No equivalence claims.** This device is never compared to, or described
>   as equivalent to, a prescribed orthotic.
> - **n = 1, unblinded.** Results are a case study, not evidence.
>
> Full requirements: [docs/SAFETY.md](docs/SAFETY.md). They are not optional
> and are not removed in later revisions.

A personal engineering project: I have flat feet and play tennis. The
deliverable is the **scan-to-device pipeline**, not a single insole, and it
starts with proving the measurements are repeatable before any CAD.

## Phases

| # | Phase | Status |
|---|-------|--------|
| 0 | Measurement protocol + repeatability study | **built — awaiting real data** |
| 1 | Marker board PDF + guided capture page (+ LiDAR path) | **built — untested on a real printed mat** |
| 2 | Reconstruction (COLMAP) + accuracy study ([docs/phase2-reconstruction.md](docs/phase2-reconstruction.md)) | **built — awaiting real scans** |
| 3 | Landmark viewer ([docs/phase3-landmarks.md](docs/phase3-landmarks.md)) | **built — awaiting real scans** |
| 4 | Insole generator: first fit built ([docs/insole.md](docs/insole.md)); posting + zonal lattice not started | **first fit built — tested on synthetic feet only** |
| 5 | Lattice coupon compression testing | not started |
| 6 | Pressure validation | not started |
| 7 | Fit iteration + writeup ([docs/fit-log.md](docs/fit-log.md)) | not started |

## Website (local)

Two sides, served from your own computer:

- **Scan page** (`/`) for the person being fitted: confirm the safety points,
  scan each foot with guided capture, send. That's all they see, plus a
  break-in guide (`/care.html`).
- **Studio** (`/studio/`) for you: incoming submissions with photos and scan
  quality, status tracking, the insole pipeline, and the Phase 0 research
  capture tools. The studio only answers this computer, or your own phone once
  you've opened the private studio link.

```bash
.venv/bin/footscan serve --host 0.0.0.0 --https
```

It prints three addresses: the studio on this computer, the scan page to
share with people on your Wi-Fi, and a private studio link for your phone.
Phones need HTTPS for the camera, so each phone shows a certificate warning
once.

To keep it running on an always-on computer (and have each new insole
checked before slicing), see [docs/ALWAYS-ON.md](docs/ALWAYS-ON.md).

Try the scan flow on a laptop with a simulated camera (nothing is sent):
http://localhost:8765/?demo=1

**Scan mat.** Scans need the printed mat (`web/mat/`, Letter or A4) in view:
its markers turn photos into millimetres and tell the scanner exactly where
the camera is. People measure its 100 mm check bar before scanning, which
catches printers that shrink the page. After changing the layout in
`src/footscan/mat.py`, regenerate the served files:

```bash
.venv/bin/footscan mat
```

**Object scans.** The studio's research capture has an *Object* condition:
any object, no mat, no foot. It exercises the camera, quality checks and
upload when a foot or a printed mat isn't available, and is marked
unmeasurable so it never enters foot measurement data.

**Rescans.** In the studio, open a submission and use *Ask for new photos*: pick
the scans to redo and it makes a link. The person's link skips the questions,
asks for the mat check again, and goes straight to those scans; the link can't
redo any other scan. Old photos are kept in `_previous/` (they don't count
towards the submission's 1 GB of photos).

**3D model import.** *Import 3D* in the studio takes OBJ, PLY, STL, GLB or OFF
files from scanning apps (e.g. LiDAR scans from Polycam or Scaniverse), detects
metres vs millimetres, and stores the model in the research library for
comparison with photo scans.

**iPhone LiDAR test app.** `ios/FootscanCapture` scans with Apple's Object
Capture on an iPhone/iPad with LiDAR and sends the model to the Mac;
`footscan accuracy-mesh model.obj` runs it through the same accuracy study as
the photo scans. Setup (free Apple ID is enough) and steps:
[docs/iphone-capture.md](docs/iphone-capture.md).

**3D models (Phase 2).** In the studio, *3D model* on a capture or a
customer's scan builds a surface in millimetres in the background (several
minutes) and shows how well it went together. For the accuracy study, print
the calibration object (Project page), scan it as *Calibration object*,
enter your caliper readings, build. From the command line:

```bash
.venv/bin/pip install -e ".[recon]"     # COLMAP, MeshLab, Manifold
.venv/bin/footscan calib-object -o calibration-object.stl
.venv/bin/footscan reconstruct data/captures/<id> [--calibration-object]
```

**Landmarks (Phase 3).** *Landmarks* on a foot capture opens the 3-D model:
click each skin-marker sticker (clicks snap to the sticker's centre), save,
and the Phase 0 measurements appear. `footscan export-measures -o
data/raw/scan_trials.csv` collects every pick for the repeatability report.
See [docs/phase3-landmarks.md](docs/phase3-landmarks.md).

See [docs/phase2-reconstruction.md](docs/phase2-reconstruction.md) for every
step, what the error numbers mean, and what has (and hasn't) been tested.
To try the studio on test data without touching your library:
`footscan serve --data .demo-data`.

**On the internet.** See [docs/HOSTING.md](docs/HOSTING.md): use `--public`
behind a tunnel, and read the checklist first. For the real setup (tank,
Windows 11, `footscan.brandongreene.dev` on the existing Cloudflare Tunnel),
follow [docs/DEPLOY-TANK.md](docs/DEPLOY-TANK.md). With `--public` the app is
always hidden from search engines (noindex): `--public --allow-indexing` is
refused and the studio doesn't start.

**First-fit insole (Phase 4, part 1):** *Make insole* in the studio turns a
foot scan into a clinician summary sheet and files to print (see
[docs/insole.md](docs/insole.md)). The main download is **TPU project for
Bambu Studio (firm arch zone)**: a Bambu Studio project made from Bambu
Studio's own profiles (X1 Carbon 0.4 nozzle, Bambu TPU 95A HF, Textured PEI
Plate). Its settings are starting points, not checked on a printed insole.
**Plain 3MF (one infill)** is the shape alone, for any slicer; it prints at
one infill throughout, with no firm arch zone. The insole's top is a smooth designed footbed
(heel cup, arch support, flat forefoot) whose arch height and position are
measured from the scanned sole, never standing above it; no posting. The
only stiffness zone is the firm arch zone (the same shape, printed at a
firmer infill); others wait for the Phase 0 repeatability gate and the
Phase 5 material tests.

**The studio's library and Status page.** Each imported 3D model's card shows
a picture of the model from above (drawn by the studio the first time, kept
beside the model), so a bad scan (the other foot in the frame, a torn sole)
shows at a glance; nothing is measured from it. Its **3D model** page says what
the studio read from the file (size, faces, units) and downloads the model as
the studio keeps it (PLY in millimetres). A search box finds captures by name,
session or notes, and each card's notes can be added or changed (the iPhone
app's notes say only how it scanned, not which sock or how the foot stood). The top of the library lists
insoles that need making again, with a button to remake them all (see
[docs/insole.md](docs/insole.md)). *Status* in the studio's menu shows which
commit the studio runs, since when, its free disk, what it holds, the newest capture to arrive (so a scan just sent can be seen to have landed), the 3D model it is building (one at a time), and which
options are on (Claude's look, the description reader, whether an API key is
set; never the key itself), and when the iPhone app last got through and from
which network (home network or Tailscale), or was turned away for an old key
(scan the connect code again), and the last 20 requests that hit a problem the
studio didn't expect (what was asked, the error, where in the code, with a button to copy the list into a message; the studio's
log has the rest). That is kept in memory from the studio's start.
`GET /api/studio/status` answers the same.

**Printed clog (first shape, untested):** `footscan footwear` makes a one-piece
slip-on clog for one foot, sized by ruler or by the sole scan, with that
foot's first-fit footbed built into its floor, and its walls let out where
the sole scan shows the foot wider than the standard shape (see
[docs/footwear.md](docs/footwear.md)). In the studio, a foot capture's *Make
printed shoe* button opens a page with the same preferences as a form, a 3-D preview
of the shoe (whole, or cut open to show the footbed in its floor), and a box
for a description that is read into the form's settings (on this computer by
default; by Claude only with `footscan serve --describe-with-claude`). The
page also keeps what the shoe's print-trial pieces showed and suggests a
cushioning or a fit from it by fixed rules (never a change to the footbed,
and nothing once anything hurt), and shows the other foot's shoe so a pair
is made alike. Walking and casual wear only, never sport; nothing from it
has been printed or worn yet.

JavaScript tests (frame quality, coverage, and camera position from the mat):

```bash
node --test "tests/js/*.test.mjs"
```

## Phase 0

Read [docs/phase0-protocol.md](docs/phase0-protocol.md) first: capture
conditions, why podiatry disagrees about them, marker placement, manual
reference measurements, study design, and the go/no-go gate.

```bash
uv venv && uv pip install -e ".[dev]"
```

```bash
.venv/bin/python -m pytest -q
```

**Manual measurements** (can start today, no scanner needed): copy
`data/templates/manual_trials.csv` into `data/raw/`, fill it in, then

```bash
.venv/bin/footscan repeatability data/raw/manual_trials.csv -o reports/phase0-manual.md
```

**Scan measurements** (once Phases 1–3 produce meshes + landmarks): one JSON
per scan following `data/templates/scan_landmarks.json`, then

```bash
.venv/bin/footscan measure data/scans/*.json -o data/raw/scan_trials.csv
```

```bash
.venv/bin/footscan repeatability data/raw/*.csv -o reports/phase0.md --target ahi=0.02 --device-condition swb
```

### Code map

- `src/footscan/frame.py` — foot coordinate frame (reference plane, long
  axis, medial axis); explains plane fitting and projection
- `src/footscan/measures.py` — AHI, navicular height, rearfoot,
  calcaneal and forefoot–rearfoot angles; explains mesh slicing and
  frontal-plane angles
- `src/footscan/repeatability.py` — SD with confidence intervals, MDC95,
  nested variance decomposition (session / capture / pick), condition
  differences, arch height flexibility, gate
- `src/footscan/report.py` — markdown report, safety banner included
- `web/assets/fx.js`, `scene.js`, `ruler.js`, `interact.js` — the customer pages' movement,
  built on [Motion](https://motion.dev) (vendored in `web/vendor/motion/`):
  the hero scene (it plays by itself, or you drag the phone round the foot
  and light all twelve sides), tick and tap feedback, view transitions,
  scroll parallax, step rails that light as you read, the live ruler for the
  mat check, the self-taping mat drawing, the two-week wearing chart, the
  upload deck and the finish. With "reduce
  motion" on, or if Motion fails to load, the pages work the same and stand
  still
- `tests/` — geometry checked against hand-built feet with known answers
  under random scanner poses and left/right mirroring; statistics checked
  against simulated data with known variance components

The tests use synthetic geometry and simulated data to verify the maths.
**No repeatability or accuracy number exists for this project yet** — they
will come only from real captures.
