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
