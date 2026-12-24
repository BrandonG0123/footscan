# PROJECT_HANDOFF: footscan → Claude Code Project

Prepared 2026-10-26 from a long local session (desktop app, Code tab, on the owner's Mac). Facts below were
checked against git and the files; anything that couldn't be is marked **UNVERIFIED**. No secret values appear
in this file.

## A. Project

**Name:** footscan

**Goal:** turn a phone scan of a foot into a 3D-printed TPU first-fit insole that fits the shoe, with honest,
measured accuracy and the safety workflow (clinician sign-off, break-in, no medical claims) built in.

## B. Context to add

### Repositories

| Repo | Add to project? | Notes |
|---|---|---|
| `footscan` (this folder, `~/code/footscan`) | **Yes, the only one** | **Not on GitHub yet: it has no remote at all.** You create `BrandonG0123/footscan` (private recommended) and push it first; see G. Default branch: `main`. |
| `BrandonG0123/brandongreene-site` | No (name it in instructions) | Holds an **old copy** of footscan at `apps/footscan` (git subtree, added 2026-10-06; 58 file differences behind). It's what the Windows server "tank" deploys. It also has another session's uncommitted Forge work in `~/code/brandongreene-site`: leave it alone. Same GitHub owner, so a thread can add it to itself if a deploy task ever needs it (deploys need your go-ahead). |

Visibility of `brandongreene-site` (public or private): **UNVERIFIED**.

### Files to upload to the Library (not in git)

| What | Path on the Mac | Size | Why |
|---|---|---|---|
| The one real scan (right sole, knee bent, 2026-10-21, in a sock) | `.demo-data/captures/LIDAR_nwb_relaxed_R_20261021-172817-437b/original.obj` | 0.8 MB | Every real-scan check (heel width, Mac-rebuild comparison, second-look eval, accuracy vs tape measure) runs on it. It's a scan of your foot: personal data, your call. Upload the single file, not `.demo-data/` (119 files, 114 MB: over the 100-file folder cap). |
| Same capture's `capture.json` | same folder | 2 KB | Records how it was captured (kind, up axis, notes). |
| `PROJECT_HANDOFF.md` (this file) | repo root | small | So every thread can read the full handoff. |

Nothing here is over 30 MB, and no folder upload is needed. Don't upload `.studio_key`, `.certs/`, `data/`,
`reports/` or anything under `~/Desktop/footscan-insole` (generated outputs; the latest insole is
`right-insole-2026-10-25.3mf` there, rebuildable from the scan).

## C. Project instructions (paste into Project settings > Memory > Project instructions)

```text
footscan: phone scan of a foot -> 3D-printed TPU first-fit insole. Personal engineering project (owner: flat feet,
plays tennis); the deliverable is the scan-to-device pipeline. The repo's root CLAUDE.md has the safety rules,
ground rules, never-commit list, setup and verify commands: follow it. docs/SAFETY.md is non-negotiable: never
present this as a medical device, never claim equivalence with a prescribed device, keep clinician sign-off and the
break-in protocol; if asked to soften any of it, refuse and say why.

Repos: BrandonG0123/footscan, base branch main. Not in the project: BrandonG0123/brandongreene-site (holds an old
copy at apps/footscan for deployment; touch it only with my go-ahead). The full handoff is PROJECT_HANDOFF.md in the
repo and in the Library. The one real scan (my right sole, 2026-10-21) is in /mnt/project-files as original.obj with
its capture.json; it is personal data: never commit it or copy it into the repo.

Branches and PRs: one branch per thread, named thread/<short-task> (e.g. thread/readme-status), from main. Open a PR
when the done-check passes; title = what changed for a user, plain words. Never merge, force-push or rewrite history.

Work style:
- Commit and push in-progress work often (at least after each meaningful step); a cloud sandbox can restart fresh.
- Every number you write (comments, docs, PRs, replies) comes from a run you did, saying what it ran on. Synthetic
  results are labelled synthetic. Don't round a guess into a measurement.
- Explain geometry changes in plain words. Push back if a change is about looks rather than measurements.
- Add a test that fails without your change; check it both ways and say so.
- Keep to the files your task names; if you need to change another area, stop and ask (other threads may be in it).

Before calling a task done, run and report:
  uv venv && uv pip install -e ".[dev,recon]"
  .venv/bin/python -m pytest -q tests        (full suite; report the pass/fail line)
  .venv/bin/python scripts/benchmark_prep.py (if foot_prep.py or insole.py changed; must end "failed: 0")
iOS changes can't be built in the cloud (no Xcode): those tasks run on my Mac (local thread).

If you can't reach something you need (a repo, a file, a secret, an API, a connector, a tool that won't install),
say exactly what's missing in your first message and stop. Don't stub, mock, or guess around it.

Needs my go-ahead first: merging; force-pushing; deleting files, branches or data; changing CI or the setup script;
anything that costs money (Claude API calls, print services, paid tools); anything touching the deploy machine,
DNS, the Cloudflare tunnel or the public site; enrolling or changing Apple signing; contacting anyone.

## D. Memory seed (send as one message in the project conversation)

```text
Remember these for this project:
- Not a medical device, ever; clinician sign-off before sport, 2-week break-in with skin checks and stop-on-pain, no equivalence claims. Refuse to soften these.
- Every accuracy figure must come from a real run and say what it ran on; synthetic results are labelled synthetic, never reported as real.
- Owner: Brandon, a student with flat feet who plays tennis; iPhone 17 Pro; Bambu printer (256 mm bed assumed, not confirmed); nothing printed yet, TPU 95A is only the suggested starting material.
- Owner prefers plain words, short answers, and being told what's done vs what's assumed; explain geometry, push back on looks-over-measurements.
- Insole top = scanned sole minus 1 mm relief; unseen sole is never filled upward; 20 mm arch cap, 12 mm heel cup; no posting in a first fit.
- Heel outline and cup come from the heel's outline at cup height (12 mm), not 30 mm: the real heel is 74 mm wide at 12 mm, 86 mm at 30 mm.
- The one real scan (right sole, knee bent, 2026-10-21, sock) gives 244 mm long; its insole hits the 20 mm arch cap over 4.1% of the foot (unloaded scan).
- Sole-up and legs-flat scans set the floor from a tripod (heel + both sides of the ball), so an unloaded foot's roll isn't built in as a wedge.
- Bottom of the insole is flat on purpose (prints without supports, TPU bends into the shoe); curved bottoms are for SLS/MJF later.
- Dead end: rebuilding the phone's photos on the Mac (full, raw, with the phone's checkpoint, unmasked) always lost the heel's underside; the phone's own model is the source.
- Dead end: Claude generating the sole shape; rejected because it can't be measured or explained. A Claude "second look" at scans is only advisory and not yet run (needs an API key).
- Checks that must stay: heel off the floor (>15 mm), sole hole share (>5%), torn near floor (>50 mm open edges, sole scans only), arch on the outer side, rough scan (>0.5 mm).
- Pitfall: foam prints and foot-on-floor scans are open meshes by design; don't apply the torn/hole checks to them.
- Pitfall: shapely.transform with numpy matmul can break ring closure; use shapely.affinity.
- Pitfall: Object Capture usually fills gaps with guessed surface, which open-edge checks can't see.
- Never commit .studio_key, .certs/, data/, .demo-data/, reports/, real scans, deploy env files, tunnel credentials, or the Xcode team ID (project.pbxproj DEVELOPMENT_TEAM).
- Site stays noindex; no port forwarding; never touch MX/DNS; no internet exposure of the studio without the owner's go-ahead.
- Apple Developer enrollment is blocked: the Apple ID's birthday is wrong (reads as under 18); owner may enroll with a second Apple ID. Free signing expires every 7 days.
- Phone-to-studio sending fails on the home Wi-Fi; cause unknown (possibly client isolation); waiting on the owner's Safari test.
- Codex review (/codex:review) was run after every change in the old session; it only works on the owner's Mac.
```

## E. Setup migration

Cloud threads load only the root `CLAUDE.md`, `.claude/CLAUDE.md` and `.claude/rules/` from the repo. Everything
else from the Mac stays behind unless it's moved somewhere below.

| Local piece | What it is here | New home |
|---|---|---|
| Rules from this chat (safety, ground rules, never-commit, verify commands) | Only in the conversation until now | **Root `CLAUDE.md`** (added on this branch) + project instructions (C) + memory (D) |
| Subfolder `CLAUDE.md` files, path-specific rules | None in this repo | Nothing to move |
| `.claude/launch.json` | Desktop-app preview servers (`footscan serve` on ports 8765-8769) | **Local threads only** (cloud threads run `footscan serve` themselves if a task needs it) |
| `.mcp.json`, repo skills, agents, commands | None in this repo | Nothing to move |
| Codex plugin (`/codex:review`, a Node script under `~/.claude/plugins`) | Second-opinion review after each change | **Local threads only**. In cloud threads, ask for a review thread instead, or run it on the Mac before merging |
| Your other local plugins and hooks (Cache Keeper, Recording Mode, Goal Meter, Collision Guard, next-steps-desktop) | Personal Claude Code mods | **Local threads only** (they're from local marketplaces; add to **Project settings > Plugins** only if they're published, **UNVERIFIED**) |
| Permission rules in your user settings | Local approvals | **Local threads only**; cloud threads ask for approval in the thread |
| Built-in browser pane, iOS Simulator tool | Desktop-app tools used to check the studio and the app | **Local threads only** |
| `claude-api` skill | Built into Claude Code | Nothing to move |
| Env vars | The code reads none | Nothing to move |
| `ANTHROPIC_API_KEY` (name only) | Needed only by `scripts/second_look_eval.py`, which costs money | **Cloud environment network secret**, only if you approve that task; otherwise local |
| `.studio_key`, `.certs/` | Studio login key and the self-signed HTTPS certificate | **Stay on the Mac / deploy machine.** Tests make their own temporary ones |
| `.demo-data/`, `data/captures/` | Real and demo scans | **Stay on the Mac**; the one real scan file goes to the Library (B) |
| Python ≥ 3.11 + uv + `.[dev,recon]` | The Python environment (3.14 here) | **Cloud environment setup script** (below) |
| Node | Used by one optional test (skips without it) | Setup script, optional |
| Xcode, `xcodebuild`, `xcrun simctl`, `xcrun devicectl`, `swiftc` | iOS build, tests, install on the iPhone, Mac rebuild tool | **Local threads only** (macOS) |
| Your iPhone (paired) and Bambu Studio | Installing the app; opening 3MFs | **Local threads only** |
| Extra domains | pypi.org and files.pythonhosted.org (in the default allowlist); github.com / objects.githubusercontent.com if uv has to download a Python; api.anthropic.com only for the second-look eval | **Cloud environment > allowed domains** |

### Draft setup script (cloud environment)

```bash
#!/usr/bin/env bash
# footscan cloud thread setup: tools only. Each thread then runs, in the repo:
#   uv venv && uv pip install -e ".[dev,recon]"
set -euo pipefail
if ! command -v uv >/dev/null 2>&1; then
  python3 -m pip install --quiet --user uv || pip install --quiet uv
fi
export PATH="$HOME/.local/bin:$PATH"
uv --version
# footscan needs Python >= 3.11; if the image's python3 is older, let uv fetch one:
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || uv python install 3.13
# optional, for the one test that uses node (it skips without it):
command -v node >/dev/null 2>&1 || true
```

**UNVERIFIED:** whether `pycolmap` and `pymeshlab` wheels install in the cloud image. If they don't, the thread
reports it (per the instructions). The fallback is
`uv pip install -e ".[dev]" manifold3d rtree shapely opencv-python-headless`: the insole, shoe, compare and server
code needs those four but not COLMAP or MeshLab, and `tests/test_recon.py` skips itself without `pymeshlab`.

## F. Backlog (thread-sized)

Tasks in the same "lane" touch the same files: run them one after another. Tasks in different lanes can run at
the same time. "Cloud" needs only the repo and the Library files; "Local" needs the Mac (Xcode, the iPhone, the
LAN, or a secret that stays there).

| # | Task | Outcome | Files | Done-check | Where | Depends on | Lane |
|---|---|---|---|---|---|---|---|
| F1 | **PILOT: bring the README's status up to date** | The phase table and the "First-fit insole" paragraph say what exists now: one insole made from a real scan (2026-10-21), shoe fit, legs-flat pose, scan comparison, the heel/hole/torn checks. Every figure copied from `docs/insole.md` or `docs/benchmark.md`, none new. | `README.md` only | Each claim traceable to a doc or commit; full test suite still passes (doc-only change). | Cloud | none | docs-readme |
| F2 | **Check the scan's size against the tape measure** | Once Brandon sends standing length and width: the real scan's footprint length and widest width, measured by a small script, compared with his numbers (standing is expected a few mm larger than an unloaded scan); written up in `docs/benchmark.md` under "Measuring it end to end". | new `scripts/measure_scan.py`, `docs/benchmark.md` | Script prints both numbers from `/mnt/project-files/original.obj`; doc states the method, both measurements and the difference; no number without its source. | Cloud | Brandon's two measurements | docs-benchmark |
| F3 | **Fit-test outline** | `python -m footscan.fit_test INSOLE.3mf` writes a flat 1.5 mm sheet in the insole's bottom outline, to within 0.5 mm (3MF), a short print to check the bottom's length and width in the shoe before a long TPU print. | new `src/footscan/fit_test.py`, `src/footscan/cli.py`, new `tests/test_fit_test.py` | Test: the sheet's outline matches the insole's within 0.5 mm, is 1.5 mm thick, is closed, and fits the bed; full suite passes. | Cloud | none | cli |
| F4 | **Read the shoe's footbed from its insole scan** | From a shoe's-insole scan: its thickness at heel, arch and forefoot and its heel-to-toe drop, in the fit report; a warning where the printed insole would be thicker than the stock one by more than a set margin. Report and warn only, no geometry change yet. | `src/footscan/recon/shoe.py`, `tests/test_shoe.py`, `tests/synth.py` (`shoe_insole` gets a thickness profile) | Synthetic insole with a known profile reads back within 0.5 mm; tests fail without the change; benchmark `failed: 0`. | Cloud | none (real check needs Brandon's shoe-insole scan) | shoe |
| F5 | **Curved-bottom insole for SLS/MJF printing** | A second export whose bottom follows the shoe's footbed (from F4), for powder-bed printing; the flat-bottomed file stays the default for the Bambu. | `src/footscan/insole.py`, `tests/test_insole.py` | Bottom matches the synthetic footbed within 0.5 mm; top unchanged to 0.01 mm; flat export's mesh unchanged (same vertices and faces as before). | Cloud | F4 | shoe |
| F6 | **Studio buttons for F3 and F4** | The scan card offers the fit-test sheet download and shows the footbed report. | `src/footscan/server.py`, `web/studio/captures.html`, `tests/test_server.py` | Server tests cover the new endpoints; page checked in a browser (local) or with the server tests (cloud). | Cloud (browser check local) | F3, F4 | studio |
| F7 | **Run the Claude "second look" evaluation** | `scripts/second_look_eval.py` on the real scan and its damaged copies; does Claude catch anything footscan's checks miss? Results added to `docs/benchmark.md`. | `docs/benchmark.md` (results only) | Script's score line for both, with the date and model; no claims beyond the 7 cases. | Local, or cloud with `ANTHROPIC_API_KEY` as a secret | **Your go-ahead (costs money)**; after F2 (same doc) | docs-benchmark |
| F8 | **Fix sending scans from the phone to the studio** | The app's scan reaches the studio on the home network, or a clear diagnosis of why the network blocks it. | `ios/FootscanCapture/FootscanCapture/Studio.swift`, maybe `src/footscan/server.py` | A real scan sent from the phone appears in the studio. | Local (iPhone + LAN) | Brandon's Safari test of the studio address | phone |
| F9 | **Reinstall the app before free signing expires (every 7 days)**, later **move signing to the paid team** | App keeps working on the phone; once enrolled, signed for a year. | build only (team ID stays out of git) | App launches on the phone. | Local | for the paid team: Apple enrollment (blocked, see D) | phone |
| F10 | **Knee bent vs legs flat: which pose holds still?** | Brandon takes 2 scans per pose; `footscan compare` on each pair; the pose whose scans agree more becomes the app's first choice. | `docs/benchmark.md`; later the app's subject order (local) | Both comparisons reported with their numbers. | Cloud (scans uploaded) | Brandon's 4 scans; after F2/F7 (same doc) | docs-benchmark |
| F11 | **Bring the website's copy of footscan up to date and deploy** | `apps/footscan` in brandongreene-site matches footscan `main`; the deploy machine updated. | other repo + deploy machine | Site serves the new version behind Cloudflare Access. | Local | **Your go-ahead**; hosting decisions | deploy |
| F12 | **Fit log: Rev 1** | After printing and wearing: the first entry in `docs/fit-log.md`. Open question for Brandon: the fit log says Phase 0 must pass before Rev 1; does the walking-only first fit count as Rev 1 or as a pre-Rev-1 test? | `docs/fit-log.md` | Entry filled from what Brandon reports, nothing invented. | Cloud | Brandon prints and wears it | docs-fitlog |

Runnable now with no input from you: **F1 (pilot)**, F3, F4 (different lanes, so any two together).

## G. Your transfer steps (this is a local session on your Mac)

1. **Put the repo on GitHub** (nothing has been pushed; the repo has no remote).
   - On github.com, create an **empty, private** repo `BrandonG0123/footscan` (no README, no licence, no .gitignore).
   - Then, in `~/code/footscan` (or tell Claude in this session to run it; SSH to GitHub already works on this Mac):
     ```bash
     git remote add origin git@github.com:BrandonG0123/footscan.git
     ```
     ```bash
     git push -u origin main project-handoff/footscan
     ```
2. **Merge the handoff branch into `main` first.** Threads branch from the default branch, and the handoff branch
   is `main` plus documentation commits only (`CLAUDE.md`, `PROJECT_HANDOFF.md`), so a fast-forward is safe:
   ```bash
   git switch main && git merge --ff-only project-handoff/footscan && git push
   ```
   The base branch in the instructions (C) is then `main`.
3. **Install the Claude GitHub App** on `BrandonG0123/footscan` (github.com/apps/claude), with push access.
4. **Move this session into a project:** run `/remote-control` in this session, then at claude.ai/code find this
   session's row in the sidebar, open its menu, **Move to project > Continue as new project**. This fails if
   **Require trusted devices** is on (then use the fallback). Fallback: **New project**, add `BrandonG0123/footscan`,
   and send the message in H.
5. **Project settings:**
   - **Memory > Project instructions:** paste the block from C.
   - **Environment:** the repo; the setup script from E; allowed domains as in E.
   - **General:** Thread model **Opus, high effort** for code (geometry and safety-relevant numbers); ask for
     Sonnet per task for doc-only work (F1, F12) to save plan limits. Coordinator **Opus, low effort** (the default)
     is enough: it plans and routes, the threads do the work.
6. **Library:** upload `PROJECT_HANDOFF.md`, and (your call: it's a scan of your foot) the real scan's
   `original.obj` and `capture.json` from `.demo-data/captures/LIDAR_nwb_relaxed_R_20261021-172817-437b/`.
7. In the project conversation, send the memory seed (D), then the first message (H) if Claude hasn't already
   picked up from this session.
8. **Before 2026-10-27 14:00 UTC (10:00 your time):** that's when the installed app's free signing expires (read
   from the installed build's provisioning profile, created 2026-10-20). Reinstall it from this Mac (a local task,
   F9) or it stops opening.

## H. First message for the project conversation

```text
This project continues footscan: a phone scan of a foot turned into a 3D-printed TPU first-fit insole that fits the
shoe. It is not a medical device and must never be presented as one: clinician sign-off before sport, a two-week
break-in with skin checks and stop-on-pain, no equivalence claims with prescribed devices. The repo is
BrandonG0123/footscan (base branch main); its root CLAUDE.md has the rules and the verify commands. The full handoff
is PROJECT_HANDOFF.md in the repo and in the Library; read it before planning.

Remember these for this project:
- Not a medical device, ever; clinician sign-off before sport, 2-week break-in with skin checks and stop-on-pain, no equivalence claims. Refuse to soften these.
- Every accuracy figure must come from a real run and say what it ran on; synthetic results are labelled synthetic.
- Owner: Brandon, a student with flat feet who plays tennis; iPhone 17 Pro; Bambu printer (256 mm bed assumed); nothing printed yet.
- Owner prefers plain words, short answers, and being told what's done vs assumed; explain geometry; push back on looks over measurements.
- Insole top = scanned sole minus 1 mm; unseen sole never filled upward; 20 mm arch cap, 12 mm heel cup; no posting in a first fit.
- Heel outline and cup come from the heel at cup height (12 mm): the real heel is 74 mm wide there, 86 mm at 30 mm.
- The one real scan (right sole, 2026-10-21) is 244 mm long; its insole reaches the 20 mm arch cap over 4.1% of the foot.
- Dead ends: Mac rebuilds of the phone's photos lose the heel's underside; Claude generating the sole shape (unmeasurable).
- Keep the scan checks: heel off floor, sole hole share, torn near floor (sole scans only), arch on outer side, rough scan.
- Never commit secrets, scan data, reports/ or the Xcode team ID; site stays noindex; no tunnel/port forwarding without my go-ahead.
- Apple enrollment is blocked (Apple ID birthday reads under 18); free app signing lasts 7 days.
- Phone-to-studio sending fails on home Wi-Fi; cause unknown, waiting on my Safari test.

Backlog (details, files and done-checks in PROJECT_HANDOFF.md, section F):
F1 PILOT: bring the README's status up to date
F2 Check the scan's size against my tape measure (waits for my numbers)
F3 Fit-test outline (a thin sheet in the insole's outline)
F4 Read the shoe's footbed from its insole scan (thickness, drop)
F5 Curved-bottom insole for SLS/MJF (after F4)
F6 Studio buttons for F3 and F4 (after both)
F7 Run the Claude second-look evaluation (needs my go-ahead: costs money)
F8 Fix sending scans from the phone (local, waits on my test)
F9 Keep the app installed / move to the paid Apple team (local)
F10 Knee bent vs legs flat comparison (waits for my scans)
F11 Update the website's copy and deploy (needs my go-ahead)
F12 Fit log Rev 1 (after I print and wear it)

How to run this: propose threads and wait for my go-ahead before starting any; run at most two at a time, never two
in the same files (the lanes in section F); start with the pilot F1. Local tasks run on my Mac through Work locally.
```

## I. Where the work stands (reconstructed from git, docs and files)

**Done** (commits 2026-09-16 to 2026-10-24, 88 on `main`, last `58551bd`):
- Phases 0-3 (measurement protocol, capture mat and pages, COLMAP reconstruction, landmark viewer) are built and
  waiting for real data (README phase table).
- iPhone app: Object Capture scanning with a coverage gate (Finish only once every side has photos); scan kinds:
  sole up (knee bent), sole legs flat, foam print, shoe's insole, whole foot, calibration object; animated
  instructions; sending to the studio; unit tests pass in the simulator.
- Studio: research library, Make insole (optional shoe length or a scanned shoe insole), 3-D preview, Compare scans.
- Insole generator: sole height map, caps, toes flat, outline, heel shaped at cup height, heel cup wall that never
  rises where no sole was seen, edge bevel, bed fit at any angle, 3MF/STL, clinician summary sheet.
- Scan checks: not foot-shaped, invented sole, little sole seen, heel off the floor, hole in the sole, torn near the
  floor, arch on the outer side, rough scan.
- Synthetic benchmark: 58 cases, 0 failed, p95 at most 0.97 mm (`docs/benchmark.md`). Full test suite: 240 passed
  on 2026-10-24.
- One insole from the real scan: `~/Desktop/footscan-insole/right-insole-2026-10-25.3mf` (270 mm, US men's 9 length
  assumed). Not printed or worn.

**Half done:**
- Shoe fit: built and tested on synthetic insoles; never tried on a real shoe insole.
- Legs flat vs knee bent: the comparison tool exists; no real pairs of scans yet.
- Claude second look: `scripts/second_look_eval.py` built; only dry-run (footscan's own checks: 7 of 7 cases right);
  the Claude part never ran (no API key on the Mac).
- Hosting: `docs/HOSTING.md` and `docs/DEPLOY-TANK.md` written; the tunnel stage waits for your go-ahead. Whether
  anything is running on the deploy machine now: **UNVERIFIED**.
- README status table is out of date (F1).
- Apple Developer enrollment blocked by the Apple ID's birthday.
- Sending from the phone to the studio fails on the home network (cause **UNVERIFIED**).

**Left:** the backlog in F, and these that only you can do: tape-measure the foot, scan the shoe's insole, print and
wear the insole, clinician sign-off, the Safari test, enrollment.

**Decisions and why:**
- Sole-first scanning (knee bent, legs flat, foam print) over whole-foot scans: a foot standing on the floor hides
  its sole, and Object Capture invents an underside.
- Flat insole bottom: prints without supports; TPU bends into the shoe. Curved bottoms wait for SLS/MJF.
- Heel at cup height (12 mm), not 30 mm: on the real scan the old outline made a 92.6 mm heel with the wall about
  6 mm off the heel; now 80.2 mm.
- Which shoe an insole comes from is read from its toe end (shoe lasts curve toward the big toe), not from which
  way fits the foot best: on the real scan, best-fit mirroring picked the wrong side.
- Shoe fit compares the foot's outline within 10 mm of the floor (what stands on an insole).
- A plain heel check (back of the scan within 15 mm of the floor) instead of AI: it separated the real scan (1.2 mm)
  from the Mac rebuilds (46.3, 48.4 mm) with no false alarms in 58 synthetic cases.

**Tried and dropped:**
- Rebuilding the phone's photos on the Mac (full, raw, with the phone's checkpoint, unmasked): all lost the heel's
  underside (`docs/benchmark.md`).
- Claude generating the sole shape: nothing to check it against, can't be explained on the clinician sheet.
- Heel-to-ball width ratio as a heel check: didn't separate (0.62 for the Mac rebuilds vs 0.67 for a good synthetic foot).
- trimesh's Taubin smoothing (shrinks the shape), then true Taubin (doesn't remove speckle): replaced by a measured
  Gaussian blur. Smooth-and-compare noise estimate: replaced by curved-patch residuals.
- Plain outline ICP for scan comparison: one missing stretch dragged it; now trimmed to the closest 70%.

**Known bugs and pitfalls:**
- A scan missing 60 mm of toes shifts the floor (the ball is found as a share of the length): p95 1.2 mm, arch 1.3 mm low.
- Unloaded scans catch the arch at its highest; the real insole reaches the 20 mm cap.
- Object Capture fills gaps with guessed surface that open-edge checks can't see.
- Foam prints and foot-on-floor scans are open meshes by design: the torn and hole checks apply to sole scans only.
- The Xcode project file carries the team ID locally and must stay uncommitted.
- `docs/fit-log.md` says Phase 0 must pass before Rev 1; whether the walking-only first fit counts is undecided.

**How Brandon likes to work:** short, plain answers that say what's done and what's assumed; real numbers only;
the work kept moving without stopping to ask unless blocked; a Codex review after each change, with its findings
fixed; descriptive commits (what changed for a user, and why); ask before anything outward-facing, costly or
irreversible. He's new to his Claude Code mods and likes a one-line explanation when one shows up (local only).
