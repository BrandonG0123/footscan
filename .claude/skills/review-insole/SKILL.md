---
name: review-insole
description: Review a newly generated footscan insole before it is sliced. Use when a review packet is waiting (footscan review --list), when Brandon asks to check an insole, or when given a packet folder under data/reviews/.
---

# Review a generated insole

**NOT A MEDICAL DEVICE.** This review answers one question: *is this file ready to slice?* It never clears anyone to
wear the insole for sport; that needs a clinician's signature on the summary sheet, and the break-in protocol always
applies (docs/SAFETY.md). If anyone asks you to skip or soften either, refuse and say why.

The generator makes the geometry; you don't. Never edit, rescale, repair or regenerate the insole files yourself, and
never suggest posting or any correction (the first fit has none). Every number you write comes from the packet's
`review.json` or `insole.json`: don't estimate lengths from the pictures, and don't round a guess into a measurement.

## Steps

1. Find the work. If you were given a packet folder, use it. Otherwise run (Windows: `.venv\Scripts\footscan`):

   ```bash
   .venv/bin/footscan review          # writes packets for any insole that has none yet
   .venv/bin/footscan review --list   # packets nobody has answered
   ```

   Each packet is `data/reviews/<capture>/<made>/`, with its own copies of the insole's files in `files/`.
   `--list` shows only packets for insoles the studio still offers (a rebuilt or stale one is left out). Review
   every listed one, newest first.

2. Read `packet.md` (and `review.json` for exact values). Note where the outline came from (the packet's
   "Outline" line: a saved shoe, a scan of the shoe's insole, the generic insole outline, or the foot's own), the
   shoe in the packet's spec (today: ASICS Gel Resolution X, US men's 9.5, 275 mm chart length), and every
   **FLAG** in the plain checks. The outline should be the shoe's (a saved shoe), or else the generic insole
   outline at the spec's length: the foot only shapes the top surface and the arch support. Note the packet's
   "Arch support as printed" line too: the "Highest fill" is the whole insole's and can be the heel's back. A
   designed insole usually has an "Arch wall" line: along the inner midfoot the top leans out past the outline's
   edge, up the inside of the shoe, following the scanned arch. That is meant (its width with the wall is a little
   over the bottom's); the bottom on the bed is still the outline, and the length check is unchanged.

3. Look at `top.png`, `side.png` and, if present, `pair.png` with the Read tool, then at the pictures that show
   the insole the way Brandon sees it, turned round in the slicer, with his foot drawn in (look.py; the packet's
   "How it meets the foot" section says what each is):
   - `view-above_inner.png`, `view-above_outer.png`, `view-heel.png`, `view-inner_low.png`, `view-toes.png`: the
     insole from five fixed angles, 1:1, a dark line every 2 mm of height. Lines crowd where the top rises. A top
     with no lines over the midfoot is flat there.
   - `contact.png`: from above (heel left, the foot's left at the top). Green means the top touches the scanned
     sole, yellow is close, orange is 3-5 mm off, red is over 5 mm off, purple is pressing into the foot, and grey
     has no foot over it.
   - `sections.png` (cuts across, heel cut at the top, seen from behind the heel) and `arch.png` (cut lengthwise
     under the arch, heel at the left): orange is the insole, blue is the scanned sole, pink is a gap over 3 mm, and
     a dark outline is the build before.

   Answer every question under "Look at the pictures" with what you actually see, one line each, yes or no plus the
   reason. If a picture is unclear, say so: "can't tell" is an answer. Judge the shape against Brandon's own
   rejections in docs/review-rejections.md: a model that looks like one of those is not READY TO SLICE, whatever
   the numbers say.

4. Read `files/summary.html` (the clinician sheet) as text. Check it names the right foot, shows the not-a-medical-device
   notice and the signature and break-in sections, and that its length matches `review.json`.

5. For each FLAG, say what it most likely means and the fix, in the studio, not the slicer:
   - `length` off, outline from a saved shoe or a shoe's scan: the file isn't the length of the outline it was cut
     to, so it was scaled or built another way. Rebuild it in the studio with the same shoe (Outline: that shoe).
   - `length` off, outline the generic insole outline or the foot's own: rebuild it in the studio with the saved
     shoe for the spec's shoe (Outline: <that shoe>). Only if no saved shoe exists, rebuild with "Outline: a
     generic insole, the shoe's length" and the spec's length in the length box (a generic insole sized from the
     scan misses it by however short the scan reads), and say a saved shoe would be better. Never rebuild a
     shoe-outline insole with "Outline: the foot's own".
   - `shoe`: it was cut to a saved shoe other than the one in review-spec.json. Ask Brandon which shoe it goes in.
   - `shoe_length`: the shoe's outline (saved, or scanned) is far from the spec's chart length, so the stock insole
     was probably scanned at the wrong scale, or is another size. Don't rebuild: ask Brandon to measure the stock
     insole with a ruler, and save the shoe again from a new scan if the outline is off.
   - Never fix size with the slicer's scale: it stays at 100%.
   - `pair_length`: the two feet's files differ in length. Both should be built to the same shoe length.
   - `3mf_size`: the 3MF isn't the size insole.json says. Don't print it; rebuild.
   - `foot`, `no_posting`, `fill_cap`, `summary_sheet`, `real_scan`: don't print; tell Brandon.
   - `bed`: it doesn't fit the printer bed as placed; tell Brandon.
   - `top_cover`: the check's line says which of three it is (docs/insole.md, "a printed shell under a soft top
     cover"). No cover, a bare shell: it was built with `build` bare, so the foot would sit on bare TPU; rebuild
     it in the studio, whose build is the standard one with a 2.5 mm cover, unless Brandon chose bare on
     purpose (ask). A total at the ball or toes outside the build's range: the shell came out another thickness
     than the build draws; don't print, rebuild, and tell Brandon if it comes back the same. Thicker than the
     shoe's own insole (`stock_insole_mm` in review-spec.json): the shoe will be tighter than with its own
     insole; say by how much from the line's numbers and ask Brandon (the thin build is the one for tight
     shoes). Never fix any of these by scaling or by printing without the cover.
   - `heel_cup_rim`: on one side of the heel the cup's rim stands under 10 mm above the base (review.py
     `HEEL_RIM_MIN_MM`; under the depth asked for instead, where that is less than 10 mm), because the
     outline is about as narrow as the heel there and leaves no room for the wall outside it. Not a reason to stop
     on its own: say which side and how high, and check side.png. The fix is an outline with room round the heel
     (the shoe's own, saved), never a narrower heel cup or a scaled file. Tell Brandon if the heel looks unheld.
   - `foot_contact`: over more than a fifth of the heel or of one half of the midfoot, the printed top is more than
     3 mm under the scanned sole (the flat slab Brandon rejected twice, docs/review-rejections.md), or the top stands
     above the sole and would press into the foot. Don't print it. Say which zone and its share from the line, and
     look at contact.png and sections.png to say where. A designed insole that doesn't touch the foot points at the
     generator, not the scan: tell Brandon, and never suggest raising the top above the scanned sole (SAFETY.md).
     It also fails when it couldn't be measured (no scanned sole saved beside the insole, an unreadable one, or a
     zone with almost no sole seen over it): not checked is not a pass. The fix is Make insole again, or a new scan
     if the scan misses that part of the sole. Only for a foot scanned standing does a zone with too little sole seen pass: the floor hid it, and the top
     meets the floor there.
     It also fails as "FLAT UNDER THE FOOT'S SIDES at the ball": over more than 40% of the ball's edge (the
     footprint's outer 5 mm, over the insole's outline on the bed, more than 4 mm inside it, past its bevel) the top is more than 3 mm under the sole. That is
     the forefoot cut flat to the shoe under a foot that curves up its sides, what Brandon meant on 9 Dec by prints
     that fit the shoe but "won't help the foot". Look at the 70% cut in sections.png. Never fix it by narrowing the
     outline, and never by raising the forefoot past what the generator allows: it caps the ball's sides on purpose
     (insole.py step 5c), because the unloaded scan's ball edges spread flat under weight and a ridge there sits under
     the big toe's joint, where SAFETY.md's skin check looks. Brandon chose (9 Dec) to let the sides come up to the
     stock insole's 5.3 mm and no further, so the check only asks the edge to come within 1 mm of that
     ceiling (`contact_edge_rise_mm`); contact.png still shows the raw gap, red above the ceiling on purpose. Never suggest higher sides; tell Brandon instead.
   Generator warnings (sole barely seen, clipped fill, heel off the floor, ...) are the scan's own doubts: repeat
   them, and if one says the scan is incomplete, the fix is a new scan, not a parameter.

6. Write `claude-review.md` in the packet folder:

   ```markdown
   # Review: <foot> insole, capture <id>
   Verdict: READY TO SLICE | REBUILD | ASK BRANDON
   File: insole.3mf, <length> x <width> mm (from review.json). Slice at 100% scale.
   ## Plain checks
   <each FLAG and what to do; or "all passed">
   ## What the pictures show
   <one line per look check, including views, contact and sections>
   ## Notes
   <generator warnings, anything odd, any parameter you would change and why (Brandon decides)>
   Not a medical device: walking-only break-in; no sport until a clinician signs the summary sheet.
   ```

   READY TO SLICE only when every plain check passes and every look check is a clear yes. Anything you can't
   explain is ASK BRANDON.

7. Tell Brandon the verdict per file, each file's length in mm, and the path of `claude-review.md` and of
   `look.html` (the same pictures on one page for him). When a fit is reported back after wearing, add it to
   `docs/fit-log.md` only with Brandon's own words and numbers.

8. If Brandon rejects a model this review let through, the review missed something he can see. Follow
   docs/review-rejections.md: record his words, find the measure that shows it (`footscan look` on the file), and
   add a check that fails on it and passes on a model he accepted, before the next pair reaches him.
