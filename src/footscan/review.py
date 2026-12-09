"""Review packets: every new insole gets checked before anyone slices it.

The generator makes the geometry; nothing here changes it. When the studio
makes an insole, this module writes a *review packet* for it beside the data:

- ``review.json`` and ``packet.md``: the insole's own numbers (from its
  ``insole.json``), the shoe it has to fit (``review-spec.json``), and the
  result of each plain check below, PASS or FLAG, with the reason.
- ``top.png`` and ``side.png``: pictures of the insole drawn from its STL, so a
  reader (Brandon, or a Claude Code session in this folder) can see its shape
  without opening a slicer. ``pair.png`` when the other foot has an insole too.
- How it looks with the foot (look.py): shaded views from round it with height
  lines (``view-*.png``), the contact map (``contact.png``: how far the scanned
  sole is above the top, everywhere), cuts across and along it with the sole's
  line (``sections.png``, ``arch.png``), the build before drawn over the cuts,
  and ``look.html``, the same on one page for Brandon. The contact map is also a
  plain check (``foot_contact``): a midfoot that doesn't touch the foot is the
  "flat slab" Brandon rejected twice (docs/review-rejections.md).

The plain checks are arithmetic on the files, so they give the same answer
every time. What a picture is needed for (is the outline foot-shaped, is the
arch on the big-toe side, any spikes or holes) is left to the reader, and the
packet lists those questions. The Claude Code side is the ``review-insole``
skill in ``.claude/skills``; it writes its answer as ``claude-review.md`` in
the same folder and never edits the insole.

Packets live in ``<data>/reviews/<capture id>/<made>/``: one folder per
build, so a rebuild gets a fresh packet and the old one stays for comparison.
They hold pictures of a person's foot shape: ``data/`` is never committed.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = ROOT / "review-spec.json"
MM_PER_PX = 0.5
HEEL_RIM_MIN_MM = 10.0  # a heel cup whose rim stands under this on a side (or under the depth asked for, if less) is
                        # flagged: the project goal (30 Nov 2026), from lab catalogues' standard cups of 10-14 mm

DEFAULT_SPEC = dict(shoe="ASICS Gel Resolution X", size="US men's 9.5", target_length_mm=275.0,
                    target_length_source="size-chart insole length, not a ruler measurement",
                    length_tolerance_mm=1.0, pair_tolerance_mm=1.0, shoe_length_tolerance_mm=5.0,
                    tolerances_source="a judgment, not measured", slicer="Bambu Studio",
                    slicer_scale_percent=100, bed_mm=256.0,
                    # the same printer's no-print area ((x, y) points, mm): the X1/P1's wipe corner; [] for none (an A1)
                    bed_exclude=[[0.0, 0.0], [18.0, 0.0], [18.0, 28.0], [0.0, 28.0]],
                    # the shoe's own insole's thickness (RunRepeat's lab, ASICS Gel-Resolution X): the insole that
                    # replaces it is no thicker, cover included
                    stock_insole_mm=5.3,
                    # foot_contact (look.zones): a zone is flagged when the top is more than contact_gap_mm under
                    # the scanned sole over more than contact_max_share of it, or pressing in over more than
                    # contact_max_press. From Brandon's two rejections (docs/review-rejections.md)
                    contact_gap_mm=3.0, contact_max_share=0.20, contact_max_press=0.05,
                    contact_zones=["heel", "midfoot_inner", "midfoot_outer"],
                    # and over each of contact_edge_zones, the footprint's edge band over the insole's bed outline
                    # (look.zones "edge") more than contact_gap_mm off over more than contact_edge_max_share of it:
                    # Brandon 2026-12-09, the shoe-shaped prints "won't help the foot"; the first print comes up the
                    # forefoot's sides (scan 2349: 3% of the ball's edge off, the 6 Dec set 90%)
                    contact_edge_zones=["ball"], contact_edge_max_share=0.40,
                    # how far the edge must come up above the ball's middle: Brandon 2026-12-09 chose the stock
                    # insole's 5.3 mm (the unloaded ball's edges spread flat standing: no ridge under the big toe)
                    contact_edge_rise_mm={"ball": 5.3})

# Questions only a look at the pictures can answer. The packet asks them; the reader answers in
# claude-review.md. Each says what a wrong answer would look like, so it can be checked, not felt.
LOOK_CHECKS = [
    ("outline", "Top view: is the outline foot-shaped (rounded heel at the left, wider forefoot at the right, "
                "no notches, spikes or straight cut edges)?"),
    ("handedness", "Top view: the top of the picture is the foot's left. For a RIGHT foot the big-toe side and "
                   "the arch are at the top; for a LEFT foot they are at the bottom. Does the picture agree?"),
    ("heel_cup", "Side view: is there a heel cup (the outline rises at the heel end) and no wall anywhere else?"),
    ("arch", "Top and side views: is the highest fill under the arch (between heel and ball, on the big-toe side), "
             "not under the toes or the outer edge?"),
    ("surface", "Top view: is the top surface smooth, with no holes, pits, ridges or stray islands?"),
    ("pair", "pair.png (if present): do the left and right outlines (left mirrored) lie on top of each other, "
             "give or take the feet's own difference?"),
    ("views", "view-*.png (the insole turned round: inner side, outer side, heel, low along the arch, toes; a dark "
              "line every 2 mm of height): does the top rise and fall with the foot, height lines crowding up the "
              "arch and round the heel cup and over the outer midfoot, rather than lie flat with one hump? Name any "
              "view where it looks like a flat slab."),
    ("contact", "contact.png (if present; green touching the scanned sole, yellow close, orange more than the "
                "packet's contact limit off (contact_gap_mm, 3 mm today), red over 5 mm (or that limit, if more), purple "
                "pressing in, grey no "
                "foot over it): are the heel and the whole midfoot, inner "
                "and outer half, green, with orange or red only at the very edge and the toes? A red or orange patch "
                "across the midfoot is the flat slab Brandon rejected; any purple is the top pushing into the foot."),
    ("sections", "sections.png (cuts across at 15, 30, 40, 50 and 70% of the foot's length, seen from behind the heel) and "
                 "arch.png (cut lengthwise under the arch, heel at the left): does the orange top follow the blue line "
                 "of the scanned sole just under it in every cut, with no wide pink gap and no orange above the blue? "
                 "If a dark outline of the build before is drawn, is the new top as close to the blue line, or "
                 "closer?"),
]


def load_spec(path: Path | None = None) -> dict:
    """The shoe every insole is checked against; defaults if the file is missing."""
    p = Path(path) if path else SPEC_PATH
    spec = dict(DEFAULT_SPEC)
    if p.is_file():
        # utf-8-sig: also a file saved "UTF-8 with BOM" (Windows PowerShell 5.1's Set-Content -Encoding UTF8, Notepad)
        spec.update({k: v for k, v in json.loads(p.read_text(encoding="utf-8-sig")).items() if not k.startswith("_")})
    return spec


def packet_dir(data_dir: Path, capture_id: str, made: str) -> Path:
    """<data>/reviews/<capture>/<made>: one per build. ':' isn't allowed in Windows file names."""
    return Path(data_dir) / "reviews" / capture_id / re.sub(r"[^0-9A-Za-z._-]", "-", made)


def review_key(meta: dict) -> str:
    """Which review a capture's current insole needs: its build (insole "made") and, for another person's foot, whose
    (people.person_of). Whose foot decides what it's checked against (spec_for) and which foot it's paired with, so
    putting the name right afterwards needs a new packet, though the insole itself wasn't made again; the old packet
    is kept, no longer current."""
    from .people import person_of

    made, who = meta["insole"]["made"], person_of(meta)
    return f"{made}~{who}" if who else made


def _insole_captures(data_dir: Path):
    """(folder, capture.json) for each capture whose insole can be downloaded (built, and still current)."""
    from .server import insole_downloadable, read_json

    for cj in sorted((Path(data_dir) / "captures").glob("*/capture.json")):
        try:
            meta = read_json(cj)
        except (OSError, ValueError):
            continue
        ins = meta.get("insole") or {}
        if ins.get("made") and (cj.parent / "insole" / "insole.json").is_file() and insole_downloadable(cj.parent, meta):
            yield cj.parent, meta


def pending(data_dir: Path) -> list[tuple[Path, dict]]:
    """Captures whose current insole has no review packet yet."""
    return [(f, m) for f, m in _insole_captures(data_dir)
            if not (packet_dir(data_dir, f.name, review_key(m)) / "review.json").is_file()]


def unreviewed(data_dir: Path) -> list[Path]:
    """Packets nobody has answered yet (no claude-review.md beside review.json), for insoles that are
    still current. A packet for a build that has since been rebuilt or gone stale is left out: its
    answer would be about a file the studio no longer offers."""
    current = {packet_dir(data_dir, f.name, review_key(m)) for f, m in _insole_captures(data_dir)}
    return sorted(p.parent for p in (Path(data_dir) / "reviews").glob("*/*/review.json")
                  if p.parent in current and not (p.parent / "claude-review.md").is_file())


def _other_foot(data_dir: Path, folder: Path, meta: dict) -> tuple[Path, dict] | None:
    """The most recently made insole of the same person's other foot (people.person_of), if any."""
    from .people import person_of

    other = {"left": "right", "right": "left"}.get(meta.get("foot"))
    who = person_of(meta)
    best = None
    for f, m in _insole_captures(data_dir):
        if (f != folder and m.get("foot") == other and person_of(m) == who
                and (best is None or m["insole"]["made"] > best[1]["insole"]["made"])):
            best = (f, m)
    return best


def spec_for(spec: dict, meta: dict) -> dict:
    """review-spec.json is the owner's: their shoe, its size-chart length, its own insole's thickness. Another
    person's capture (people.person_of) is held to their entry under the spec's "people" (by name, any case:
    {"shoe", "size", "target_length_mm", "target_length_source", "stock_insole_mm"}, whichever are known), or, with
    none, to the shoe's insole length asked for at Make insole, with no shoe named and no stock insole thickness. The
    printer, the tolerances and the bed stay the spec's."""
    from .people import person_of

    who = person_of(meta)
    if not who:
        return spec
    entry = {person_of(dict(person=k)): v for k, v in (spec.get("people") or {}).items()}.get(who)
    base = dict(spec, person=meta.get("person"), shoe=None, size=None, stock_insole_mm=None,
                target_length_mm=(meta.get("insole") or {}).get("shoe_length_mm"),
                target_length_source="the shoe's insole length given at Make insole")
    base.pop("people", None)
    return dict(base, **entry) if entry else base


# ---------------------------------------------------------------------------
# the plain checks
# ---------------------------------------------------------------------------
def checks(ins_dir: Path, meta: dict, report: dict, mesh, spec: dict, other: dict | None,
           contact: tuple[bool, str] | None = None) -> list[dict]:
    """Arithmetic on the insole's files (``mesh``: its STL). Each: name, ok (True/False), what was found.
    ``contact``: foot_contact's result (contact_check), from the packet's look; None leaves it out."""
    from .insole import read_3mf

    out = []

    def add(name, ok, found):
        out.append(dict(name=name, ok=bool(ok), found=found))

    tol = float(spec["length_tolerance_mm"])
    length = float(report["length_mm"])
    fit, shoe_name = report.get("shoe_fit"), report.get("shoe_name")
    if fit and report.get("outline_from") == "generic":
        # The generic insole outline (the same shape for every foot, scaled to a length): made at the shoe's length
        # it matches the spec's chart length. Its own length, not along the foot (it's turned to the foot by up to
        # 10 degrees, which shortens it along the foot by a few mm). Sized from the foot instead, it misses: rebuild
        # it with the shoe's length
        # The file against the outline it was cut to, as placed along the foot, too: a file scaled or built another
        # way misses that, whatever the outline's own length says
        own, placed = outline_length(fit), float(fit["shoe_length_mm"])
        if spec.get("target_length_mm") is None:  # another person's foot, sized from the foot (spec_for)
            add("length", False, f"the generic insole outline is {own:.1f} mm long, sized from {spec.get('person')}'s "
                                 "foot: no shoe's insole length was given. Make insole again with their shoe's length")
        else:
            target = float(spec["target_length_mm"])
            shoe = f"{spec['shoe']}, {spec['size']}" if spec.get("shoe") else f"{spec.get('person')}'s shoe"
            add("length", abs(own - target) <= tol and abs(length - placed) <= tol,
                f"the generic insole outline is {own:.1f} mm long; {shoe}: {target:.1f} mm "
                f"({spec['target_length_source']}); the file is {length:.1f} mm along the foot, the outline as placed "
                f"{placed:.1f} mm; allowed ±{tol:g} mm")
    elif fit:
        # Cut to a shoe's outline (a saved shoe, or a shoe's-insole scan): the insole is checked against that
        # outline, the one it was made to match, not the spec's size-chart length. A miss means the file was
        # scaled or built another way.
        target = float(fit["shoe_length_mm"])
        which = f"the saved shoe {shoe_name}" if shoe_name else "the shoe's insole scan"
        add("length", abs(length - target) <= tol,
            f"{length:.1f} mm long; cut to the outline of {which}, {target:.1f} mm long; allowed ±{tol:g} mm")
        named = ", ".join(str(spec[k]) for k in ("shoe", "size") if spec.get(k))
        is_spec_shoe = bool(spec.get("shoe"))  # another person with no shoe in the spec: nothing to hold it to
        if shoe_name and is_spec_shoe:
            from .shoes import same_shoe, slug

            saved = (meta.get("insole") or {}).get("shoe") or {}
            if saved.get("model") is not None and saved.get("size") is not None and not spec.get("size"):
                # another person's entry naming a shoe but no size (spec_for): the model is all there is to match
                is_spec_shoe = same_shoe(dict(name=saved["model"]), dict(name=spec["shoe"]))
            elif saved.get("model") is not None and saved.get("size") is not None:
                # name and size apart, compared as the shoe library tells shoes apart (two that share an id,
                # "Nike Pegasus 40", "US 9" and "Nike Pegasus", "40 US 9", are different shoes)
                is_spec_shoe = same_shoe(dict(name=saved["model"], size=saved["size"]),
                                         dict(name=spec["shoe"], size=spec["size"]))
            else:  # made before the server kept them apart: the label
                is_spec_shoe = slug(shoe_name) == slug(named)
            add("shoe", is_spec_shoe, f"cut to the saved shoe {shoe_name}; review-spec.json names {named}")
        if is_spec_shoe and spec.get("target_length_mm") is not None:  # (another person's entry may give no length)
            # The insole matches its outline by construction, so that alone can't catch a wrong outline: a stock
            # insole scanned a few percent small (LIDAR_nwb_relaxed_R_20261027-151404-2349 read the foot 8.4%
            # shorter than a ruler) saves a short shoe, and every insole cut to it would pass. So the outline is
            # checked against the spec's chart length too, more loosely (shoe_length_tolerance_mm, a judgment):
            # a stock insole isn't exactly its size chart's length.
            # The outline's own length (as saved), not along this foot: it's turned up to 10 degrees to the foot,
            # which shortens it along the foot by a few mm
            stol = float(spec["shoe_length_tolerance_mm"])
            chart = float(spec["target_length_mm"])
            own = outline_length(fit)
            add("shoe_length", abs(own - chart) <= stol,
                f"the outline of {which} is {own:.1f} mm long; review-spec.json's chart length for {named} is "
                f"{chart:.1f} mm ({spec['target_length_source']}); allowed ±{stol:g} mm")
    elif spec.get("target_length_mm") is None:  # another person's foot, no shoe length given (spec_for)
        add("length", False, f"{length:.1f} mm long; the outline is the foot's own and no shoe's insole length was "
                             f"given for {spec.get('person')}. Make insole again with their shoe's length")
    else:
        target = float(spec["target_length_mm"])
        shoe = f"{spec['shoe']}, {spec['size']}" if spec.get("shoe") else f"{spec.get('person')}'s shoe"
        add("length", abs(length - target) <= tol,
            f"{length:.1f} mm long; the outline is the foot's own (no shoe's outline), checked against "
            f"{shoe}: {target:.1f} mm ({spec['target_length_source']}); allowed ±{tol:g} mm")

    add("foot", report.get("foot") == meta.get("foot"),
        f"insole made for the {report.get('foot')} foot; the capture is a {meta.get('foot')} foot")

    posting = [k for k in ("posting_rearfoot_deg", "posting_forefoot_deg") if (report["params"].get(k) or 0) != 0]
    add("no_posting", not posting, "no posting" if not posting else f"posting set: {', '.join(posting)}")

    cap = float(report["params"]["max_arch_fill_mm"])
    add("fill_cap", float(report["max_fill_mm"]) <= cap + 0.01,
        f"highest fill {report['max_fill_mm']} mm (cap {cap:g} mm)")

    # The heel cup as printed (insole.heel_cup_rim): its wall only stands where the outline leaves room outside the
    # heel, so a shoe's or the generic outline as narrow as the heel leaves a cup that is the heel's own rounded
    # underside alone on that side. Under HEEL_RIM_MIN_MM (or the depth asked for, if less) on either side is
    # flagged for a look: the sheet still says the depth asked for. Insoles made before the rim was recorded skip it
    rim = report.get("heel_cup_rim_mm") or {}
    if rim.get("inner") is not None and rim.get("outer") is not None:
        depth = float(report["params"]["heel_cup_depth_mm"])
        low = min(rim["inner"], rim["outer"])
        least = min(HEEL_RIM_MIN_MM, depth)
        add("heel_cup_rim", low >= least - 0.05,
            f"the heel cup's rim stands {rim['inner']} mm on the inner side, {rim.get('back')} mm at the back, "
            f"{rim['outer']} mm on the outer side above the base (asked for {depth:g} mm; flagged under "
            f"{least:g} mm on a side)")

    # The top cover (insole.BUILDS): every commercial custom insole has a soft cover over a firmer shell, so a bare
    # shell is flagged, and a covered one's forefoot must come to its build's range (insole.FOREFOOT_TOTAL_MM).
    # Insoles made before builds were recorded skip it
    st = report.get("stack")
    if st:
        from .insole import FOREFOOT_TOTAL_MM

        rng = FOREFOOT_TOTAL_MM.get(st.get("build"))
        lo, hi = rng if rng else (None, None)
        ok = bool(st.get("cover_mm")) and rng is not None and all(
            lo - 0.01 <= st[k] <= hi + 0.01 for k in ("total_ball_mm", "total_toes_mm"))
        # and no thicker than the shoe's own insole it replaces (spec stock_insole_mm), at the forefoot or the heel
        stock = spec.get("stock_insole_mm")
        thick = [k for k in ("total_ball_mm", "heel_total_mm") if stock is not None and st.get(k, 0) > stock + 0.01]
        add("top_cover", ok and not thick,
            f"a {st.get('cover_mm')} mm top cover (build {st.get('build')}): {st.get('total_ball_mm')} mm at the ball, "
            f"{st.get('total_toes_mm')} mm at the toes, {st.get('heel_total_mm')} mm under the heel with it"
            + (f" (drawn to {lo:g}-{hi:g} mm)" if rng else ": no cover, a bare shell")
            + (f"; the shoe's own insole is {stock:g} mm" if stock is not None else "")
            + (" (thicker than it)" if thick else ""))

    # The bed and its no-print area both from the spec (the printer actually used), not the generator's
    # defaults: one printer's bed with another's corner would answer for neither
    from .insole import bed_fit_shape

    bed = bed_fit_shape(np.asarray(mesh.vertices)[:, :2], float(spec["bed_mm"]),
                        exclude=[tuple(map(float, pt)) for pt in spec.get("bed_exclude") or ()])
    add("bed", bed["fits"], f"{bed['how']} on a {spec['bed_mm']:g} mm bed")

    # The 3MF is what Bambu Studio opens: millimetres, a placement that only turns and moves it (no
    # scale or mirror), and the same length as the STL and insole.json. A file that passes this
    # prints at the right size at 100%.
    m = read_3mf(ins_dir / "insole.3mf")
    # no transform on the build item: 3MF places it as it is (the identity), which only turns and moves it
    R = np.asarray(m["transform"][:9]).reshape(3, 3) if m["transform"] else np.eye(3)
    turn_only = bool(np.allclose(R @ R.T, np.eye(3), atol=1e-4) and abs(np.linalg.det(R) - 1) < 1e-4)
    tm_len = float(np.ptp(m["vertices"][:, 0])) if len(m["vertices"]) else 0.0
    stl_len = float(np.ptp(np.asarray(mesh.vertices)[:, 0]))
    add("3mf_size", m["unit"] == "millimeter" and turn_only and abs(tm_len - length) <= 0.15
        and abs(stl_len - length) <= 0.15,
        f"3MF in {m['unit']}, placement {'turns and moves only' if turn_only else 'SCALES OR MIRRORS'}, "
        f"{tm_len:.1f} mm long; STL {stl_len:.1f} mm; insole.json says {length:.1f}")

    # SAFETY.md requirement 1: the sheet a clinician signs, with the break-in protocol on it
    summary = (ins_dir / "summary.html").read_text(encoding="utf-8", errors="replace") if (ins_dir / "summary.html").is_file() else ""
    parts = {"the not-a-medical-device notice": "NOT A MEDICAL DEVICE" in summary,
             "the signature line": "<th>Signature</th>" in summary,
             "the break-in section": "Break-in" in summary}
    missing = [k for k, ok in parts.items() if not ok]
    add("summary_sheet", summary and not missing,
        "summary.html is missing" if not summary else
        "clinician summary sheet with " + ", ".join(parts) if not missing else f"summary.html lacks {', '.join(missing)}")

    if report.get("synthetic"):
        add("real_scan", False, "SYNTHETIC test geometry, not a foot: never print or wear it")

    if contact is not None:
        add("foot_contact", *contact)

    if other is not None:
        if fit and other.get("outline_length_mm") is not None:
            # both cut to a shoe's outline: the outlines' own lengths. Each is turned to its own foot, so the
            # insoles' lengths along the foot can differ by a mm or two for one and the same outline
            mine, theirs = outline_length(fit), float(other["outline_length_mm"])
            diff = mine - theirs
            add("pair_length", abs(diff) <= float(spec["pair_tolerance_mm"]),
                f"cut to an outline {mine:.1f} mm long; the {other['foot']} insole ({other['capture']}) to one "
                f"{theirs:.1f} mm long; difference {diff:+.1f} mm")
        else:
            diff = length - float(other["length_mm"])
            add("pair_length", abs(diff) <= float(spec["pair_tolerance_mm"]),
                f"{other['foot']} insole ({other['capture']}) is {other['length_mm']:.1f} mm; difference {diff:+.1f} mm")
    return out


def contact_check(zones: dict | None, spec: dict, standing: bool = False, why_not: str = "") -> tuple[bool, str]:
    """foot_contact: does the top meet the foot? ``zones``: look.zones, measured against the spec's contact_gap_mm.
    Over each of the spec's contact_zones, the share where the top is more than contact_gap_mm under the scanned sole
    must be at most contact_max_share, and the share pressing in (look.PRESS_MM or more above it) at most
    contact_max_press. A flat midfoot under a high-arched sole fails the first (Brandon's two rejections,
    docs/review-rejections.md); a top pushing into the foot fails the second. The ball's middle is reported, not held
    to it: the forefoot's fill is capped by design (insole forefoot_cap_mm).

    Over each of the spec's contact_edge_zones (the ball), the edge band (look.zones "edge": the footprint's rim,
    where the foot curves up its sides, over the insole's bed outline only) more than contact_gap_mm off must be at
    most contact_edge_max_share. A forefoot cut flat to the shoe's outline under a foot that curves up there fails
    it: the shoe-shaped prints Brandon said "won't help the foot" (scan 2349: 90% of the ball's edge off, the snug
    first print 3%). A ball edge at or past the outline (look.zones "outside") is the shoe's limit and is reported;
    one not seen at all is not measured, which fails as the zones do.

    Not measured is not a pass: no zones at all (``why_not`` says why: no sole saved, the pictures failed), or a held
    zone with too little sole seen over it (under look.MIN_ZONE_POINTS mm2), fails. Except for a foot scanned
    ``standing`` on the floor: there a zone with too little sole seen is where the foot stood on the floor, which hid
    it, and the top meets the floor and the foot alike there (a flat arch on the floor included)."""
    from . import look

    if zones is None:
        return False, f"how the top meets the foot couldn't be measured: {why_not or 'no zones'}. Not checked is not a pass"
    gap, most, press = float(spec["contact_gap_mm"]), float(spec["contact_max_share"]), float(spec["contact_max_press"])
    label = look.ZONE_LABELS.get
    held = [z for z in spec["contact_zones"] if "off" in (zones.get(z) or {})]
    unmeasured = [z for z in spec["contact_zones"] if z not in held]
    if not held and not any((zones.get(z) or {}).get("points") for z in spec["contact_zones"]):
        return False, "no zone of the insole has the scanned sole over it: the foot and the insole don't line up"
    if not held and not standing:
        return False, (f"not measured: under {look.MIN_ZONE_POINTS} mm2 of sole seen over each of the "
                       f"{', '.join(label(z, z) for z in spec['contact_zones'])}. Not checked is not a pass; the scan "
                       "should show the whole sole")
    off = [z for z in held if zones[z]["off"] > most]
    pressing = [z for z in held if zones[z]["pressing"] > press]
    edge_most = float(spec.get("contact_edge_max_share", 1.0))
    edge_zones = list(spec.get("contact_edge_zones", []))
    edge_held = [z for z in edge_zones if "off" in ((zones.get(z) or {}).get("edge") or {})]
    edge_unseen = [z for z in edge_zones if z not in edge_held]
    # the rim seen but at or past the insole's outline: the foot is as wide as the shoe there, or wider, which the
    # insole can't change (a remake or a new scan wouldn't either), so it's reported, not failed
    edge_at_outline = [z for z in edge_unseen if ((zones.get(z) or {}).get("edge") or {}).get("outside")]
    edge_unmeasured = [z for z in edge_unseen if z not in edge_at_outline]
    edge_off = [z for z in edge_held if zones[z]["edge"]["off"] > edge_most]

    def share(z):
        v = zones[z]
        return f"{label(z, z)} {v['off']:.0%}" + (f" (pressing in {v['pressing']:.0%})" if v["pressing"] >= 0.005 else "")

    shown = [z for z in zones if "off" in (zones.get(z) or {})]
    found = (f"the top is more than {gap:g} mm under the scanned sole over: " + "; ".join(share(z) for z in shown)
             + f". Flagged over {most:.0%} of the {', '.join(label(z, z) for z in spec['contact_zones'])}"
             f", or pressing in over {press:.0%}")
    if unmeasured:
        found += (f". Not measured in the {', '.join(label(z, z) for z in unmeasured)} (under "
                  f"{look.MIN_ZONE_POINTS} mm2 of sole seen there)"
                  + (": the foot stood on the floor, which hid the part it stood on" if standing
                     else ": NOT CHECKED there, so not a pass; the scan should show the whole sole"))
    if edge_zones:
        edges = [f"{label(z, z)} {zones[z]['edge']['off']:.0%}" for z in zones
                 if "off" in ((zones.get(z) or {}).get("edge") or {})]
        if edges:
            found += (f". At the footprint's edge (its outer {look.EDGE_IN_MM:g} mm, over the insole's outline on the "
                      f"bed and more than {look.EDGE_DESIGNED_MM:g} mm inside it, past its bevel), more than {gap:g} mm under the sole: " + "; ".join(edges)
                      + f". Flagged over {edge_most:.0%} of the {', '.join(label(z, z) for z in edge_zones)} edge")
        rise = spec.get("contact_edge_rise_mm")
        if rise:
            held_to = rise.items() if isinstance(rise, dict) else [(z, rise) for z in edge_zones]
            found += "; " + "; ".join(f"the {label(z, z)} edge only has to come up {float(r):g} mm above the "
                                      f"{label(z, z)}'s middle (Brandon's ceiling: the unloaded scan's edges spread "
                                      "flat standing), so a sole standing higher counts as met there"
                                      for z, r in held_to)
        if edge_at_outline:
            found += (f". The {', '.join(label(z, z) for z in edge_at_outline)} edge not measured: the foot's edge "
                      "there is at or past the insole's outline (the foot is as wide as the shoe there), so it isn't "
                      "held against the insole")
        if edge_unmeasured:
            found += (f". The {', '.join(label(z, z) for z in edge_unmeasured)} edge not measured (under "
                      f"{look.MIN_EDGE_POINTS} mm2 of the footprint's edge seen there)"
                      + (": the foot stood on the floor" if standing else ": NOT CHECKED there, so not a pass"))
    if off:
        found += f". NOT TOUCHING the foot in the {', '.join(label(z, z) for z in off)}: the flat slab"
    if pressing:
        found += f". PRESSING INTO the foot in the {', '.join(label(z, z) for z in pressing)}"
    if edge_off:
        found += (f". FLAT UNDER THE FOOT'S SIDES at the {', '.join(label(z, z) for z in edge_off)}: the foot curves "
                  "up there and the top doesn't follow it")
    return (not off and not pressing and not edge_off and (standing or not (unmeasured or edge_unmeasured))), found


def outline_length(fit: dict) -> float:
    """A shoe outline's own length (as saved or scanned), not its length along the foot it was turned to."""
    return float(fit.get("outline_length_mm", fit["shoe_length_mm"]))


# ---------------------------------------------------------------------------
# pictures (plain numpy: no plotting library needed on the server)
# ---------------------------------------------------------------------------
def write_png(path: Path, rgb: np.ndarray) -> None:
    """An 8-bit RGB PNG (pictures.png_bytes)."""
    from .pictures import png_bytes

    Path(path).write_bytes(png_bytes(rgb))


def _points(mesh, per_mm2: float = 40.0) -> tuple[np.ndarray, np.ndarray]:
    """Points spread over the surface (and the face each lies on), about 10 per 0.5 mm pixel of the
    top, so that no pixel of it is missed. Sampled once per insole; every picture reuses them."""
    import trimesh

    n = int(min(max(mesh.area * per_mm2, 20_000), 4_000_000))
    pts, face = trimesh.sample.sample_surface(mesh, n, seed=0)
    return pts, face


def _raster(u: np.ndarray, v: np.ndarray, val: np.ndarray, lo, hi, pad: int = 20):
    """Highest ``val`` per pixel of the (u, v) plane (u right, v up), 0.5 mm per pixel; NaN where empty."""
    w = int(np.ceil((hi[0] - lo[0]) / MM_PER_PX)) + 2 * pad
    h = int(np.ceil((hi[1] - lo[1]) / MM_PER_PX)) + 2 * pad
    c = np.clip(((u - lo[0]) / MM_PER_PX).astype(int) + pad, 0, w - 1)
    r = np.clip(h - 1 - (((v - lo[1]) / MM_PER_PX).astype(int) + pad), 0, h - 1)
    img = np.full(h * w, -np.inf)
    np.maximum.at(img, r * w + c, val)
    img = img.reshape(h, w)
    # close pinholes between samples: an empty pixel with at least 3 of its 4 neighbours filled takes
    # their highest. The outline's own edge (at most 2 filled neighbours) doesn't grow.
    near = np.stack([np.roll(img, 1, 0), np.roll(img, -1, 0), np.roll(img, 1, 1), np.roll(img, -1, 1)])
    hole = ~np.isfinite(img) & (np.isfinite(near).sum(0) >= 3)
    img[hole] = near.max(0)[hole]
    return np.where(np.isfinite(img), img, np.nan)


def _shade(height: np.ndarray, colour=(0.85, 0.55, 0.30)) -> np.ndarray:
    """Height map -> RGB: lit from the top left (slopes show as light and dark), white background."""
    z = np.nan_to_num(height, nan=0.0)
    gy, gx = np.gradient(z, MM_PER_PX)
    n = np.dstack([-gx, gy, np.ones_like(z)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    light = np.array([-0.5, 0.5, 0.7]) / np.linalg.norm([-0.5, 0.5, 0.7])
    lam = np.clip(n @ light, 0, 1)
    hz = (z - np.nanmin(height)) / max(np.nanmax(height) - np.nanmin(height), 1e-6)  # higher = brighter
    base = (0.35 + 0.65 * lam)[..., None] * (0.55 + 0.45 * hz)[..., None] * np.array(colour)
    rgb = np.where(np.isnan(height)[..., None], 1.0, base)
    return (rgb * 255).astype(np.uint8)


def _scale_bar(rgb: np.ndarray, mm: float = 50.0) -> np.ndarray:
    """A black bar ``mm`` long in the bottom left corner, with 10 mm ticks."""
    h = rgb.shape[0]
    n = int(mm / MM_PER_PX)
    rgb[h - 8:h - 5, 10:10 + n] = 0
    for k in range(0, n + 1, int(10 / MM_PER_PX)):
        rgb[h - 14:h - 5, 10 + min(k, n - 1)] = 0
    return rgb


def top_view(mesh, pts=None) -> np.ndarray:
    """Looking down: heel at the left, toes at the right, the foot's left at the top. 0.5 mm per pixel."""
    pts, face = pts if pts is not None else _points(mesh)
    # Only points on faces that can be seen from above (not the bottom): a pixel the samples happen to
    # miss is then empty, and filled from its neighbours, instead of showing the bottom face as a false pit.
    p = pts[mesh.face_normals[face, 2] > -0.05]
    lo, hi = mesh.bounds[0, :2], mesh.bounds[1, :2]
    return _scale_bar(_shade(_raster(p[:, 0], p[:, 1], p[:, 2], lo, hi)))


SIDE_STRETCH = 2.0


def side_view(mesh, pts=None) -> np.ndarray:
    """From the foot's left: heel at the left, the bed along the bottom. Heights are drawn
    ``SIDE_STRETCH`` times taller than lengths, so a few millimetres of heel cup or arch show."""
    p = (pts if pts is not None else _points(mesh))[0]
    lo, hi = mesh.bounds[0, [0, 2]] * [1, SIDE_STRETCH], mesh.bounds[1, [0, 2]] * [1, SIDE_STRETCH]
    h = _raster(p[:, 0], p[:, 2] * SIDE_STRETCH, p[:, 1], lo, hi)  # nearest the viewer (largest y) wins
    rgb = np.where(np.isnan(h)[..., None], 255, np.array([110, 110, 120])).astype(np.uint8)
    return _scale_bar(rgb)


def pair_view(this_pts: np.ndarray, this_foot: str, other_pts: np.ndarray) -> np.ndarray:
    """Both outlines from above (surface points of each), the left foot's mirrored so a matched pair
    lies on top of itself. This foot's in orange, the other's in blue, where they overlap dark grey."""
    def foot_xy(p, foot):
        p = p[:, :2] * ([1, -1] if foot == "left" else [1, 1])
        return p - [p[:, 0].min(), 0]  # both heels at x = 0

    other_foot = "left" if this_foot == "right" else "right"
    a, b = foot_xy(this_pts, this_foot), foot_xy(other_pts, other_foot)
    allp = np.vstack([a, b])
    lo, hi = allp.min(0), allp.max(0)
    ra = np.isfinite(_raster(a[:, 0], a[:, 1], np.ones(len(a)), lo, hi))
    rb = np.isfinite(_raster(b[:, 0], b[:, 1], np.ones(len(b)), lo, hi))
    rgb = np.full(ra.shape + (3,), 255, np.uint8)
    rgb[ra & ~rb] = (230, 140, 60)
    rgb[rb & ~ra] = (70, 120, 220)
    rgb[ra & rb] = (90, 90, 90)
    return _scale_bar(rgb)


# ---------------------------------------------------------------------------
# the packet
# ---------------------------------------------------------------------------
SNAPSHOT = ("insole.json", "insole.stl", "insole.3mf", "summary.html", "insole-preview-sole.bin")
LOOK_PICTURES = ("view-above_inner", "view-above_outer", "view-heel", "view-inner_low", "view-toes", "contact",
                 "sections", "arch")
SAME_BUILD = ("length_mm", "width_mm", "height_mm", "max_fill_mm")


class Superseded(Exception):
    """The insole was rebuilt while its packet was being written: try again on the next round."""


def _identity(folder: Path) -> tuple:
    """Which insole/ folder and which files are there now: each one's file id, size and modification time.
    A rebuild renames a whole new folder into place, so every id changes."""
    ids = [(".", folder.stat().st_ino)]
    for name in SNAPSHOT:
        f = folder / name
        if f.is_file():
            st = f.stat()
            ids.append((name, st.st_ino, st.st_size, st.st_mtime_ns))
    return tuple(ids)


def build_packet(data_dir: Path, folder: Path, meta: dict, spec: dict | None = None) -> Path:
    """Write the review packet for one capture's current insole; returns its folder.

    The insole's files are copied into the packet first (``files/``) and everything is read from
    those copies, so the numbers, the checks and the pictures are all of one build, and stay so if
    the studio rebuilds the insole later. Two things prove the copies are one build: the insole/
    folder and its files are the very same ones after copying as before (a rebuild swaps in a new
    folder), and capture.json still names this build with the copied insole.json's own numbers. If
    not, the packet is dropped (``Superseded``) and the next round picks up the new build.

    The packet is written in a temporary folder beside its final place and renamed into place only
    when whole. If another writer (the server's watcher and a ``footscan review`` at once) got there
    first, its packet is kept and this one thrown away: a finished packet, or a review written
    into it, is never deleted.
    """
    import secrets
    import shutil

    from .server import read_json

    spec = spec or load_spec()
    made = meta["insole"]["made"]
    out = packet_dir(data_dir, folder.name, review_key(meta))
    out.parent.mkdir(parents=True, exist_ok=True)
    work = out.parent / f".{out.name}.part-{secrets.token_hex(4)}"
    try:
        _write_packet(data_dir, folder, meta, made, spec, work, out, read_json)
        try:
            work.rename(out)
        except OSError:
            if (out / "review.json").is_file():
                return out  # another writer finished first: keep theirs
            if not out.exists():
                raise  # nothing was in the way: the rename failed for its own reason, so say that one
            shutil.rmtree(out)  # a folder without review.json was never a finished packet
            work.rename(out)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _write_packet(data_dir, folder, meta, made, spec, work, out, read_json) -> None:
    """The packet's contents, into ``work``; ``out`` is where it will live (the paths it lists)."""
    import shutil

    import trimesh

    ins = folder / "insole"
    before = _identity(ins)
    snap_w = work / "files"
    snap_w.mkdir(parents=True)
    for name in SNAPSHOT:
        if (ins / name).is_file():
            shutil.copy2(ins / name, snap_w / name)
    report = read_json(snap_w / "insole.json")
    from .people import person_of

    cap = read_json(folder / "capture.json")
    now = cap.get("insole") or {}
    if (_identity(ins) != before or now.get("made") != made
            or any(now.get(k) != report.get(k) for k in SAME_BUILD)):
        raise Superseded(f"{folder.name}: the insole was rebuilt while its packet was being written")
    if person_of(cap) != person_of(meta):  # whose foot was put right meanwhile: that's another packet (review_key)
        raise Superseded(f"{folder.name}: whose foot it is changed while its packet was being written")
    snap = out / "files"  # where the copies will be once the packet is in place
    spec = spec_for(spec, meta)  # another person's foot isn't held to the owner's shoe

    other = _other_foot(data_dir, folder, meta)
    other_info = other_pts = other_note = None
    if other is not None:
        try:
            orep = read_json(other[0] / "insole" / "insole.json")
            other_info = dict(capture=other[0].name, foot=other[1]["foot"], length_mm=orep["length_mm"],
                              width_mm=orep["width_mm"], made=other[1]["insole"]["made"],
                              outline_length_mm=outline_length(orep["shoe_fit"]) if orep.get("shoe_fit") else None)
            other_pts = _points(trimesh.load(other[0] / "insole" / "insole.stl", force="mesh"), 12.0)[0]
        except Exception as e:  # noqa: BLE001 - the other foot's broken files mustn't stop this foot's packet
            other_note = f"the other foot's insole ({other[0].name}) couldn't be read ({type(e).__name__})"

    mesh = trimesh.load(snap_w / "insole.stl", force="mesh")
    pts = _points(mesh)
    write_png(work / "top.png", top_view(mesh, pts))
    write_png(work / "side.png", side_view(mesh, pts))
    if other_pts is not None:
        write_png(work / "pair.png", pair_view(pts[0], meta["foot"], other_pts))

    seen, look_note = _look(data_dir, folder.name, snap_w, mesh, meta["foot"], made, work, report, spec)
    # a capture with no scan kind is a standing foot, as everywhere else (server.py, foot_prep)
    contact = contact_check(seen.get("zones") if seen else None, spec,
                            standing=(meta.get("scan_kind") or "foot") == "foot", why_not=look_note)
    results = checks(snap_w, meta, report, mesh, spec, other_info, contact)
    has_pair = (work / "pair.png").is_file()
    packet = dict(
        capture=folder.name, foot=meta.get("foot"), scan_kind=meta.get("scan_kind"), made=made,
        synthetic=bool(report.get("synthetic")), spec=spec,
        insole=dict(length_mm=report["length_mm"], width_mm=report["width_mm"], height_mm=report["height_mm"],
                    volume_cm3=report.get("volume_cm3"), max_fill_mm=report["max_fill_mm"],
                    max_fill_at_mm=report.get("max_fill_at_mm"), foot_max_fill_mm=report.get("foot_max_fill_mm"),
                    foot_max_fill_at_mm=report.get("foot_max_fill_at_mm"), sole=report.get("sole"),
                    shoe_fit=report.get("shoe_fit"), shoe_name=report.get("shoe_name"),
                    outline_from=report.get("outline_from"), warnings=report.get("warnings", []),
                    heel_cup_rim_mm=report.get("heel_cup_rim_mm"), edge_beyond_heel=report.get("edge_beyond_heel"),
                    arch_fill=report.get("arch_fill"), foot_max_fill_past_edge=report.get("foot_max_fill_past_edge"),
                    arch_wall=report.get("arch_wall"), bottom_width_mm=report.get("bottom_width_mm"),
                    frame=report.get("frame")),
        other_foot=other_info, other_note=other_note,
        look=dict(zones=seen.get("zones"), cuts=seen["cuts"], arch_cut_y_mm=seen["arch_cut_y_mm"],
                  captions=seen["captions"], reference=seen.get("reference"), note=look_note,
                  gap_mm=seen["gap_mm"], along_mm=seen["along_mm"]) if seen else
        dict(note=look_note),
        checks=results, flags=[c["name"] for c in results if not c["ok"]],
        look_checks=[dict(name=n, question=q) for n, q in LOOK_CHECKS
                     if (n != "pair" or has_pair) and (n not in ("views", "sections") or seen)
                     and (n != "contact" or (seen and seen.get("zones")))],
        files=dict(studio_insole=str(folder / "insole"), **{n: str(snap / n) for n in SNAPSHOT if (snap_w / n).is_file()},
                   top=str(out / "top.png"), side=str(out / "side.png"),
                   pair=str(out / "pair.png") if has_pair else None,
                   **{n: str(out / f"{n}.png") for n in LOOK_PICTURES if (work / f"{n}.png").is_file()},
                   look_page=str(out / "look.html") if seen else None),
        written=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    )
    (work / "packet.md").write_text(packet_markdown(packet), encoding="utf-8")
    if seen:
        (work / "look.html").write_text(look_page(packet), encoding="utf-8")
    (work / "review.json").write_text(json.dumps(packet, indent=2), encoding="utf-8")


def _previous_build(data_dir: Path, capture: str, made: str) -> tuple[Path, str] | None:
    """The insole of this capture's most recent packet made before ``made`` (files/insole.stl, its made), to draw
    over the new one's cuts: the same scan, so the same frame. None if there is none."""
    best = None
    for rj in (Path(data_dir) / "reviews" / capture).glob("*/review.json"):
        try:
            prev = json.loads(rj.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        stl = rj.parent / "files" / "insole.stl"
        if prev.get("made") and prev["made"] < made and stl.is_file() and (best is None or prev["made"] > best[1]):
            best = (stl, prev["made"])
    return best


def _look(data_dir, capture, snap_w, mesh, foot, made, work, report, spec) -> tuple[dict | None, str]:
    """look.look for the packet, its pictures written into ``work``: (what it found, a note for the packet). The
    sole is the one the studio drew beside this build (insole-preview-sole.bin, already in place); zones and cuts
    are shares of the foot's own length (insole.json base_taper_x_mm), measured against the spec's contact_gap_mm.
    An insole saved without a sole gets the pictures without the foot, and foot_contact fails as not measured. A
    failure here (an unreadable sole, a picture that can't be drawn) costs the packet its look pictures and fails
    foot_contact, never the packet."""
    import trimesh

    from . import look
    from .recon import viewer_data

    notes, sole = [], None
    if (snap_w / "insole-preview-sole.bin").is_file():
        try:
            d = viewer_data.read(snap_w / "insole-preview-sole.bin")
            sole = trimesh.Trimesh(np.asarray(d["vertices"], float), np.asarray(d["faces"], int), process=False)
        except Exception as e:  # noqa: BLE001 - a damaged sole file: the pictures without the foot
            notes.append(f"the scanned sole saved beside this insole couldn't be read ({type(e).__name__}): the pictures "
                         "show the insole alone. Make insole again")
    else:
        notes.append("no scanned sole was saved beside this insole (insole-preview-sole.bin): the pictures show the "
                     "insole alone. Make insole again")
    ref = _previous_build(data_dir, capture, made)
    try:
        reference = trimesh.load(ref[0], force="mesh") if ref else None
        seen = look.look(mesh, foot, sole, reference, along=report.get("base_taper_x_mm"),
                         gap_mm=float(spec["contact_gap_mm"]), edge_rise_mm=spec.get("contact_edge_rise_mm"))
        for name, img in seen.pop("pictures").items():
            write_png(work / f"{name}.png", img)
    except Exception as e:  # noqa: BLE001 - the other checks and pictures still stand
        for name in LOOK_PICTURES:
            (work / f"{name}.png").unlink(missing_ok=True)
        return None, "; ".join(notes + [f"the look pictures couldn't be drawn ({type(e).__name__}: {e})"]) + "."
    if ref:
        seen["reference"] = dict(made=ref[1], stl=str(ref[0]))
    notes.append(f"the build before ({ref[1]}) is drawn as a dark outline over the cuts" if ref else
                 "no earlier build of this capture to compare with")
    return seen, "; ".join(notes) + "."


def outline_line(i: dict) -> str:
    """Where the insole's outline came from, for the packet: the shoe it was cut to, or the foot's own."""
    fit = i.get("shoe_fit")
    if not fit:
        return "the foot's own (no shoe's outline): trim it to the shoe's stock insole, or rebuild it with a saved shoe."
    if i.get("outline_from") == "generic":
        return (f"the generic insole outline (the same shape for every foot), {outline_length(fit):g} mm long: check it "
                f"against the shoe's stock insole, or rebuild it with a saved shoe.")
    which = f"the saved shoe {i['shoe_name']}" if i.get("shoe_name") else "a scan of the shoe's own insole"
    return f"{which}, {outline_length(fit):g} mm long{' (mirrored for this foot)' if fit.get('mirrored') else ''}."


def spec_line(s: dict) -> str:
    """The packet's line on what the insole's length is held to (spec_for: the owner's shoe, or another person's)."""
    who = f"{s['person']}'s foot (not the owner's): " if s.get("person") else ""
    shoe = f"{s['shoe']}, {s['size']}" if s.get("shoe") else "no shoe named"
    if s.get("target_length_mm") is None:
        return f"- review-spec.json: {who}{shoe}, and no shoe's insole length given"
    return f"- review-spec.json: {who}{shoe}, insole length {s['target_length_mm']:g} mm ({s['target_length_source']})"


def packet_markdown(p: dict) -> str:
    """The packet as a page a person or Claude reads top to bottom."""
    from . import insole as insole_mod

    s, i = p["spec"], p["insole"]
    lines = [f"# Insole review: {p['foot']} foot, capture {p['capture']}", ""]
    if p["synthetic"]:
        lines += ["**SYNTHETIC test geometry, not a foot. Never print or wear it.**", ""]
    lines += ["NOT A MEDICAL DEVICE. This review decides whether the file is ready to slice. It does not clear "
              "anyone to wear it for sport: that needs a clinician's signature on the summary sheet "
              "(docs/SAFETY.md), and the break-in protocol still applies.", "",
              f"Made {p['made']}. Packet written {p['written']}.", "",
              "## The shoe", "",
              f"- Outline: {outline_line(i)}",
              spec_line(s)
              + (f". An insole cut to a shoe's outline is checked against that outline's length, and the outline against "
                 f"this length within ±{s['shoe_length_tolerance_mm']:g} mm"
                 if (i.get("shoe_fit") and i.get("outline_from") != "generic" and s.get("shoe")
                     and s.get("target_length_mm") is not None)
                 else "."),
              f"- Slice in {s['slicer']} at **{s['slicer_scale_percent']}% scale**. Never rescale the model in the "
              "slicer: if the size is wrong, rebuild the insole with the right length instead.", "",
              "## The insole (from insole.json)", "",
              f"- {i['length_mm']} x {i['width_mm']} x {i['height_mm']} mm, {i['volume_cm3']} cm3.",
              f"- Highest fill {i['max_fill_mm']} mm at x {i['max_fill_at_mm']['x']}, y {i['max_fill_at_mm']['y']} mm "
              f"({i['frame']}).",
              *([f"- The foot's own highest fill is {i['foot_max_fill_mm']} mm, at x {i['foot_max_fill_at_mm']['x']}, "
                 f"y {i['foot_max_fill_at_mm']['y']} mm: past the outline's edge, so not printed."]
                if i.get("foot_max_fill_past_edge") is not False
                and (i.get("foot_max_fill_mm") or 0) > i["max_fill_mm"] + insole_mod.FILL_PAST_EDGE_MM else []),
              *([f"- Arch support as printed: {i['arch_fill']['max_mm']} mm above the base at most, "
                 f"{i['arch_fill']['side']} side, {i['arch_fill']['share']:.0%} of the foot's length from the heel"
                 + (f"; {i['arch_fill']['off_table_mm']} mm off the table at its highest on the inner side (published "
                    "commercial figures, not our runs: most 14-36 mm, docs/insole.md)"
                    if i['arch_fill'].get("off_table_mm") is not None else "") + "."]
                if i.get("arch_fill") else []),
              *([f"- Arch wall: leans out over the outline's inner edge from {i['arch_wall']['from_mm']} to "
                 f"{i['arch_wall']['to_mm']} mm from the heel, up to {i['arch_wall']['reach_mm']} mm past it, its rim up "
                 f"to {i['arch_wall'].get('rim_mm')} mm off the table; the bottom on the bed is {i['bottom_width_mm']} mm "
                 f"wide (the outline), {i['width_mm']} mm with the wall."]
                if i.get("arch_wall") else []),
              *([f"- Heel cup rim as printed: {i['heel_cup_rim_mm'].get('inner')} mm inner side, "
                 f"{i['heel_cup_rim_mm'].get('back')} mm back, {i['heel_cup_rim_mm'].get('outer')} mm outer side, above "
                 "the base."] if i.get("heel_cup_rim_mm") else []),
              *([f"- Tallest edge forward of the heel: {i['edge_beyond_heel']['max_mm']} mm (base included), {i['edge_beyond_heel']['side']} "
                 f"side, {i['edge_beyond_heel'].get('at_mm', i['edge_beyond_heel']['x'])} mm from the heel"
                 + (" (measured forward of {inner} mm from the heel on the inner side, {outer} mm on the outer side)."
                    .format(**i['edge_beyond_heel']['from_mm'])
                    if i['edge_beyond_heel'].get('from_mm') else ".")] if i.get("edge_beyond_heel") else []),
              f"- Sole seen by the scan: {i['sole']['seen']:.0%} of the footprint, "
              f"{i['sole']['seen_under_arch']:.0%} under the arch." if i.get("sole") else "- Sole coverage: not recorded."]
    if p["other_foot"]:
        o = p["other_foot"]
        lines.append(f"- Other foot: {o['foot']} insole from capture {o['capture']}, "
                     f"{o['length_mm']} x {o['width_mm']} mm, made {o['made']}.")
    if p.get("other_note"):
        lines.append(f"- {p['other_note']}")
    lines += ["", "## Generator warnings", ""]
    lines += [f"- {w}" for w in i["warnings"]] or ["- none"]
    lines += ["", "## Plain checks (arithmetic on the files)", "", "| check | result | found |", "|---|---|---|"]
    lines += [f"| {c['name']} | {'PASS' if c['ok'] else '**FLAG**'} | {c['found']} |" for c in p["checks"]]
    lines += look_markdown(p.get("look") or {})
    lines += ["", "## Look at the pictures", "",
              "top.png and side.png are drawn from insole.stl at 0.5 mm per pixel (side.png's heights drawn "
              f"{SIDE_STRETCH:g} times taller, so they show); the bar at the bottom left is 50 mm with 10 mm ticks. "
              "Read sizes from the numbers above, not from the pictures.", ""]
    lines += [f"- [ ] **{c['name']}**: {c['question']}" for c in p["look_checks"]]
    lines += ["", "## Files", "",
              "Copies of this build, taken when the packet was written (the studio's own insole/ folder is the same "
              "build only while this packet is the newest for the capture):", ""]
    lines += [f"- {k}: `{v}`" for k, v in p["files"].items() if v]
    return "\n".join(lines) + "\n"


def _edge_cell(v: dict) -> str:
    """A zone's edge share for the packet's table (look.zones "edge")."""
    e = v.get("edge") or {}
    return f"{e['off']:.0%}" if "off" in e else "at the outline (shoe's limit)" if e.get("outside") else "not measured"


def look_markdown(lk: dict) -> list[str]:
    """The packet's section on how the insole meets the foot (look.py), from what _look found."""
    from . import look

    out = ["", "## How it meets the foot (look.py)", ""]
    if lk.get("note"):
        out.append(f"- {lk['note'][0].upper()}{lk['note'][1:]}")
    z = lk.get("zones")
    if z:
        gap = lk.get("gap_mm", look.GAP_MM)
        far = max(look.FAR_MM, gap)
        out += [f"- Where the scanned sole is over the insole (leaving out a {look.EDGE_IN_MM:g} mm rim, where the foot "
                f"curves up its sides), the share where the top is more than {gap:g} mm under it, the median "
                "gap, and the share pressing in (the top above the sole). Zones are shares of the foot's own length"
                + (f" ({lk['along_mm'][0]} to {lk['along_mm'][1]} mm)" if lk.get("along_mm") else
                   " (here the insole's: the foot's wasn't recorded)") + ":", "",
                f"| zone | over {gap:g} mm off | over {far:g} mm off | median gap | pressing in | edge over {gap:g} mm off |",
                "|---|---|---|---|---|---|"]
        out += [(f"| {look.ZONE_LABELS.get(k, k)} | {v['off']:.0%} | {v['far']:.0%} | {v['median_gap_mm']} mm | "
                 f"{v['pressing']:.0%} |" if "off" in v else f"| {look.ZONE_LABELS.get(k, k)} | not measured | | | |")
                + f" {_edge_cell(v)} |" for k, v in z.items()]
        out += ["", f"  Edge: the footprint's outer {look.EDGE_IN_MM:g} mm, where the foot curves up its sides, counted "
                f"only over the insole's outline on the bed and more than {look.EDGE_DESIGNED_MM:g} mm inside it (its "
                "designed bevel); not measured where the foot's edge is at or past the outline, such as the arch past "
                "a shoe-shaped outline."
                + "".join(f" The {look.ZONE_LABELS.get(k, k)} edge is held only up to {float(r):g} mm above its middle "
                          "(Brandon's ceiling); contact.png still colours the raw gap, so a rim drawn red above that is "
                          "meant." for k, r in (lk.get("edge_rise_mm") or {}).items())]
        out += ["", "  The top is designed 1 mm (relief_mm) under the scanned sole where it follows it; the scan is the "
                "unloaded sole, so under weight the foot sits lower and wider than drawn."]
    if lk.get("cuts"):
        out.append("- Cuts across (sections.png, top to bottom): " + ", ".join(
            f"{c['at_mm']} mm from the heel end (top {c['top_mm']} mm)" for c in lk["cuts"])
            + f"; arch.png cuts lengthwise at y = {lk['arch_cut_y_mm']} mm (the insole's frame: y toward the foot's "
            "left, 0 on the heel's middle line), halfway between the footprint's middle and its inner edge.")
    if lk.get("captions"):
        out.append("- Views: " + "; ".join(f"{k}.png {v}" for k, v in lk["captions"].items()) + ".")
    return out


LOOK_PAGE_CSS = ("body{font:15px/1.45 -apple-system,Segoe UI,sans-serif;max-width:1100px;margin:24px auto;padding:0 12px;"
                 "color:#1d2321}h1{font-size:22px}h2{font-size:17px;margin-top:28px;border-bottom:1px solid #ccc}"
                 "img{max-width:100%;border:1px solid #ddd;margin:6px 0}table{border-collapse:collapse}"
                 "td,th{border:1px solid #ccc;padding:4px 8px;text-align:left}.flag{color:#b0271f;font-weight:700}"
                 ".key span{display:inline-block;width:14px;height:14px;vertical-align:-2px;margin:0 4px 0 12px}")


def look_page(p: dict) -> str:
    """look.html: the packet's pictures of how the insole looks and meets the foot, on one page for Brandon (the
    pictures sit beside it in the packet folder)."""
    import html

    from . import look

    lk = p.get("look") or {}
    flagged = [c for c in p["checks"] if not c["ok"]]
    gap = lk.get("gap_mm", look.GAP_MM)
    far = max(look.FAR_MM, gap)
    key = "".join(f'<span style="background:rgb{c}"></span>{html.escape(t)}' for c, t in (
        (look.GREEN, "touching"), (look.YELLOW, f"up to {gap:g} mm off"), (look.ORANGE, f"{gap:g}-{far:g} mm off"),
        (look.RED, f"over {far:g} mm off"), (look.PURPLE, "pressing in"), (look.NO_FOOT_RGB, "no foot over it")))
    rows = "".join((f"<tr><td>{html.escape(look.ZONE_LABELS.get(k, k))}</td><td>{v['off']:.0%}</td><td>{v['far']:.0%}</td>"
                    f"<td>{v['median_gap_mm']} mm</td><td>{v['pressing']:.0%}</td>" if "off" in v else
                    f"<tr><td>{html.escape(look.ZONE_LABELS.get(k, k))}</td><td colspan=4>not measured</td>")
                   + f"<td>{_edge_cell(v)}</td></tr>" for k, v in (lk.get("zones") or {}).items())
    views = "".join(f"<h3>{html.escape(lk['captions'][n])}</h3><img src='{n}.png' alt='{n}'>"
                    for n in LOOK_PICTURES if n.startswith("view-") and n in (lk.get("captions") or {}))
    ref = lk.get("reference")
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="robots" content="noindex">
<title>How it looks: {html.escape(str(p['foot']))} insole, {html.escape(p['capture'])}</title><style>{LOOK_PAGE_CSS}</style></head><body>
<h1>How it looks: {html.escape(str(p['foot']))} insole, capture {html.escape(p['capture'])}</h1>
{"<p class=flag>SYNTHETIC test geometry, not a foot. Never print or wear it.</p>" if p['synthetic'] else ""}
<p>NOT A MEDICAL DEVICE. Walking-only break-in; no sport until a clinician has signed the summary sheet.</p>
<p>Made {html.escape(p['made'])}. {p['insole']['length_mm']} x {p['insole']['width_mm']} x {p['insole']['height_mm']} mm.
Plain checks: {"<span class=flag>FLAG " + html.escape(", ".join(c['name'] for c in flagged)) + "</span>" if flagged else "all passed"}.
{html.escape(lk.get('note') or '')}</p>
{"<h2>Does it touch the foot?</h2><p class=key>" + key + "</p><img src='contact.png' alt='contact map'>"
 "<p>From above: heel at the left, the foot's left side at the top. Black lines across: where the heel, midfoot and "
 "ball zones end (shares of the foot's length); dotted: the middle of the foot.</p><table><tr><th>zone</th>"
 f"<th>over {gap:g} mm off</th><th>over {far:g} mm off</th><th>median gap</th><th>pressing in</th>"
 f"<th>edge over {gap:g} mm off</th></tr>" + rows
 + "</table>" if rows else ""}
<h2>Cuts across, with the foot</h2><p>Orange: the insole. Blue: the scanned sole. Pink: more than {gap:g} mm between
them.{" Dark outline: " + html.escape(ref['made']) + "." if ref else ""} Seen from behind the heel; cuts at
{", ".join(f"{s:.0%}" for s in look.SECTION_SHARES)} of the foot's length, heel cut at the top. Grid every 10 mm, drawn 1:1.</p><img src='sections.png' alt='cuts across'>
<h2>Cut along the arch</h2><p>Heel at the left. Same colours.</p><img src='arch.png' alt='cut along the arch'>
<h2>Turned round</h2><p>A dark line every {look.LINE_EVERY_MM:g} mm of height (1, 3, 5 ... mm above the bed): lines crowd where the top
rises, and a flat top has none.</p>{views}
</body></html>
"""


def run_once(data_dir: Path, spec: dict | None = None, log=print) -> list[Path]:
    """Write a packet for every insole that lacks one. A broken insole is logged and skipped, never fatal."""
    made = []
    for folder, meta in pending(data_dir):
        try:
            made.append(build_packet(data_dir, folder, meta, spec))
            log(f"review packet: {made[-1]}")
        except Superseded as e:
            log(f"review packet: {e}; trying again next round")
        except Exception as e:  # noqa: BLE001 - one bad file mustn't stop the others (or the server)
            log(f"review packet for {folder.name} failed: {type(e).__name__}: {e}")
    return made


def watch(data_dir: Path, interval_s: float = 20.0, spec_path: Path | None = None, on_new=None,
          stop=None, log=print) -> None:
    """Poll for new insoles every ``interval_s`` and write their packets.

    ``on_new(packet_dir)`` is called once for every packet still waiting for an answer, whoever wrote
    it (this loop, the server's, or an earlier run), so a reviewer started after the server still
    gets the packets the server made. ``stop``: a threading.Event that ends the loop. Nothing in one
    round (a mistyped review-spec.json, an unreadable capture) ends the loop: it is logged and the
    next round tries again."""
    handed: set[Path] = set()
    while stop is None or not stop.is_set():
        try:
            run_once(data_dir, load_spec(spec_path), log=log)
            if on_new is not None:
                for out in unreviewed(data_dir):
                    if out in handed:
                        continue
                    handed.add(out)
                    try:
                        on_new(out)
                    except Exception as e:  # noqa: BLE001
                        log(f"after-packet command failed for {out}: {type(e).__name__}: {e}")
        except Exception as e:  # noqa: BLE001 - a thread that dies quietly would stop every later packet
            log(f"review packets: this round failed ({type(e).__name__}: {e}); trying again in {interval_s:g} s")
        if stop is not None:
            stop.wait(interval_s)
        else:
            time.sleep(interval_s)
