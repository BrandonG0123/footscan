# Models Brandon rejected, and the check that now catches each

> Not a medical device ([SAFETY.md](SAFETY.md)). These checks decide whether a file is worth slicing. They never
> clear an insole to be worn for sport.

Brandon judges a model by turning it round in Bambu Studio. The review packet used to show only a flat top view and a
side outline, so a model he rejected at a glance could pass it. This page is the record that closes that gap. Every
model he turns down goes here with his own words, what was wrong in numbers, and the check that now fails on it. A
check is kept only if it fails on the rejected model and passes on the ones he accepted. The checks themselves are in
`review.py` (the plain checks) and `look.py` (the pictures and zones), with limits in `review-spec.json`.

When he rejects a model:

1. Add a row below with the date, his words as he said them, the file, and what he said was wrong.
2. Run `footscan look` on the rejected file (and on one he accepted, if there is one) to see which zone or number
   shows the problem.
3. If no existing check fails on it, add one that measures what he described. Then prove it both ways: it fails on
   the rejected file and passes on the accepted one. Add a SYNTHETIC test that does the same (tests/test_look.py) and
   write down the real numbers here, naming the scan.
4. Add a question for whatever only a picture can show to `LOOK_CHECKS` in review.py.

## The rejections

| Date | Model | His words | Caught by |
|---|---|---|---|
| 2026-12-03 | 1 Dec set, 280 mm (`earlier-prints/print-2026-12-01/`), printed 2 Dec | "a flat slab"; the first print (28 Oct) was much more snug | `foot_contact`: inner midfoot 47%, outer midfoot 91% not touching |
| 2026-12-04 | 4 Dec firm set, 280 mm (`earlier-prints/print-2026-12-04-firm/`) | "completely flat other than the hump under the arch" | `foot_contact`: outer midfoot 60% not touching |
| 2026-12-09 | every shoe-shaped print since the first (6 Dec 275 mm set included) | "the first print is the most snug to the foot, but it wouldn't fit in a shoe. And then the next prints would fit in a shoe, but they won't help the foot at all" | `foot_contact`'s edge part: the ball's edge 90% more than 3 mm off on the 6 Dec set (first print 3%) |

## The numbers behind `foot_contact`

A real run on 9 Dec 2026 (cloud session) used scan `LIDAR_nwb_relaxed_R_20261027-151404-2349` (right foot, sole up,
read by the current code and placed as the studio's 3-D preview places it). It measured how much of each zone has the
printed top more than 3 mm under the scanned sole. The zones are shares of the foot's own length (the scan reads it
from -3.0 to 240.5 mm along the insole's frame), so a longer outline doesn't move them. It leaves out the 5 mm rim of
the footprint, where the foot curves up its sides.

| Model | Brandon's verdict | Heel | Inner midfoot | Outer midfoot | Ball (not held) |
|---|---|---|---|---|---|
| 28 Oct first print (foot outline) | liked: "much more snug" | 1% | 0% | 0% | 0% |
| 1 Dec set | rejected: "a flat slab" | 2% | 47% | 91% | 20% |
| 4 Dec firm set | rejected: "completely flat other than the hump" | 2% | 0% | 60% | 12% |
| 6 Dec 275 mm set (firm100) | printed 8 Dec, not yet judged | 0% | 0% | 0% | 10% |

The limit, 20% of a zone (`contact_max_share`), sits between the two groups. It is a judgment set from his verdicts,
not a clinical figure. The 28 Oct and 1 Dec prints were made by older code, and the sole placed against them comes
from today's reading of the scan, so their numbers are close, not exact. The ball isn't held to the limit because the
generator caps the forefoot's fill on purpose (`forefoot_cap_mm`), but its share is reported. On this scan the current
set leaves 10% of the ball off the foot against 0% for the first print. The first print's heel also
stands into the scanned sole over 3% of it (the limit is 5%).

The scan is the unloaded sole. Under weight the foot sits lower and wider than drawn, so a top that touches the
scanned sole everywhere is total contact with the foot at rest, not a measure of pressure.

## The edge part of `foot_contact` (added 9 Dec 2026)

`foot_contact` passed the 6 Dec 275 mm set, yet Brandon counts it among the prints that "won't help the foot". The
zones above leave out the footprint's 5 mm rim, and that rim is where the two kinds of print differ. The same run on
scan 2349 measured the rim: the footprint within 5 mm of its edge (holes in the scan filled), where the foot curves up
its sides. It is judged only where it is over the insole's outline on the bed and more than 4 mm inside it, past the
bevel and rounded corner the generator gives every outline on purpose, so a foot as wide as the shoe, or wider, isn't
held against the insole. The share more than 3 mm under the sole:

| Model | Heel edge | Outer midfoot edge | Ball edge (held) |
|---|---|---|---|
| 28 Oct first print | not measured (52 mm2) | 1% | 3% |
| 1 Dec set | 4% | 100% | 100% |
| 4 Dec firm set | 4% | 100% | 100% |
| 6 Dec 275 mm set | not measured (79 mm2) | 0% | 90% |

The first print comes up the forefoot's sides, and the shoe-shaped prints are flat there. The ball's edge is held at
40% (`contact_edge_zones`, `contact_edge_max_share`), a judgment between 3% and 90%. The heel's and the outer
midfoot's edges aren't held: the first print, the one he liked, is no better there. The inner midfoot's edge is not
measured on a shoe-shaped outline, because there the arch stands past the outline. The arch wall met it there until
23 Dec 2026; since then, by Brandon's choice that the insole look like the brands' from the top, there is no wall by
default and that part of the arch is left without support (docs/insole.md, *Seen from the top*).
A ball edge at or past the outline is reported, not failed (the shoe's limit). One not seen at all fails as the zones
do, except on a standing scan.

**Brandon's choice, 9 Dec 2026: the ball's sides come up to the stock insole's 5.3 mm, no further.** The unloaded
sole-up scan sees the ball's edges rising 8.6-9.0 mm (insole.py step 5c); standing, the ball spreads flat, and a
ridge that high would sit under the big toe's joint. So at the ball the edge counts as off only where the top is more than 3 mm under the sole AND more than 1 mm
under 5.3 mm above the ball's middle (worked out per position along the foot; `contact_edge_rise_mm`). The two
allowances aren't added: sides held at the old 3 mm cap stand 2.3 mm under the ceiling, which is still off. With
that ceiling the same run gives the ball's edge: first print 2%, 1 Dec and 4 Dec 100%, 6 Dec 90%, the shape
thread's candidate C (sides up to 9 mm) 9%, and D (sides up to 5.3 mm, merged as PR #76) 4%. contact.png still
colours the raw gap, so the unloaded edge above the ceiling shows red on purpose.

The heel's coverage differs too (92% of the heel's footprint under the first print, 84% under the 6 Dec set), but
that is the generic outline's heel at 275 mm being narrower than the scanned heel, a shoe-side limit, so it isn't held.
