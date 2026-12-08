"""Is the whole foot in the scan? Checks that the toes and the heel are there, before a scan is accepted.

A sole scan can lose a whole end of the foot and still pass the other checks: the toes curled
out of the scan or cut off at their bases, or the back of the heel never photographed. Object
Capture then closes the gap with a smooth guessed surface, so nothing is torn and the footprint
is still foot-sized, only shorter. An insole made from it is short, and its heel cup sits in the
wrong place.

Two things give it away, both read from the prepared foot (mat frame: toes toward +y, the floor at
z = 0), seen from above as the insole outline is (``insole.silhouette``, everything below
``insole.SILHOUETTE_HEIGHT_MM``):

1. **The shape of each end.** A foot narrows to both ends: the toes round off to the big toe, the
   heel rounds off to its back. Measured ``END_PROBE_MM`` in from each end, the outline is only a
   fraction as wide as the ball of the foot (at the toes) or the heel (at the heel). An end that
   was cut off is square instead: just as far in, it is nearly as wide as the foot there.
2. **The length against the person's other scans** (in the studio, which keeps them): an end that
   went missing makes the foot shorter than the other foot, or than an earlier scan of the same
   foot. The first real case: the left sole-up scan LIDAR_nwb_relaxed_L_20261027-151404-89df gave
   an outline of 227.0 x 86.3 mm, the right foot's scan the same afternoon 246.4 x 102.3 mm.

The thresholds are this module's own choices, set on the synthetic shapes above, not measured
limits of real feet: each is written next to the shape it was set on.
"""

from __future__ import annotations

import numpy as np

# Kinds of scan whose whole foot should be there: the sole scans. A foot standing on the floor and a
# foam print aren't checked (a print can be shallower than the toes; neither is the scan Brandon uses).
CHECKED_KINDS = ("sole_up", "sole_hanging")

END_PROBE_MM = 5.0        # how far in from each end the outline's width is measured
END_TURN_DEG = 8.0        # ...across lines up to this far off square to the foot's length
# Above these, an end is square: cut off. Set on SYNTHETIC sole-up scans (tests/synth.py's shaped_foot and
# curved_foot, 250 x 100 mm, heel 64 mm wide, both feet, prepared as Make insole prepares them), not on
# real feet. Toes (width 5 mm in / the ball's): whole 0.33; cut off 15 mm short 0.54 (missed: the length
# comparison is for that), 25 mm short 0.62, 50 mm short 0.83-0.84. Heel (width 5 mm in / the heel's):
# whole 0.47; cut off 8 mm in 0.66, 15 mm 0.75, 25-30 mm 0.79-0.80.
TOE_END_SQUARE = 0.6
HEEL_END_SQUARE = 0.65
HEEL_SHARE = 0.3          # the back of the foot that holds the heel
# The tips of the toes. A sole scan's phone looks down at the sole, so it sees the underside of the toes but not
# their tips, which round up from the toe pads to the nails and face away along the foot, nor the top of the toes,
# which faces the bed. Object Capture closes the model there with a guessed surface (a few long triangles) running
# from the last of the sole it saw back up over the top of the foot. The front of the model is then a thin edge
# where the guess meets the sole, and it is where the phone stopped seeing the sole, short of the real tips. A toe
# that was seen rounds off instead: it is nearly as thick a few millimetres from its front as further back.
# ``toe_tips``: the scan's thickness (top to bottom) END_PROBE_MM in from its front, as a share of its thickness
# TOE_BODY_MM in. Real scans (prepared as Make insole prepares them, 30 Nov 2026): the right foot's sole-up
# LIDAR_nwb_relaxed_R_20261027-151404-2349 0.25 (5.2 mm thick against 20.7), the left's sole-up
# ..._L_20261027-151404-89df 0.30 (8.8 against 29.3); in both, the top of the front 40 mm is triangles 16-27 mm long
# against 6 mm under the sole, and the sole runs straight to the edge without turning up into a tip. The left's
# legs-flat ..._L_20261027-151815-2190 (both feet in it, refused for that) reads 0.56 (20.4 against 36.7): its toe
# tops are long triangles too (a median of 18 mm), but its front isn't thin, so this doesn't catch it. SYNTHETIC
# whole toes (tests/synth.py, square fronts): 1.0; raised 20 and 35 degrees and laid flat, 0.92 and 0.68. Below
# TOE_TIPS_THIN the tips weren't scanned: a judgment between those (geometry, not a run: a toe 20 mm thick whose
# front is a half-circle of radius 10 mm is 2 * sqrt(10^2 - 5^2) = 17.3 mm thick 5 mm in, 0.87). Since 5 Dec 2026
# each cut reads only its piece in line with the front-most point (``_toe_tips``); the real-scan figures above were
# read across the whole cut before that and haven't been read again. The SYNTHETIC feet are one piece at both cuts,
# so theirs are unchanged. A note, never a refusal (``notes``).
TOE_BODY_MM = 30.0
TOE_TIPS_THIN = 0.5
# Shorter than another scan of the same person by more than this (mm) is a missing end. The one real
# case so far: 19.4 mm (89df against the right foot's 2349, insole outlines).
SHORTER_THAN_OTHER_MM = 12.0


def _width_at(poly, y: float) -> float:
    """How wide the outline is (mm, across x) on the line at ``y``: the total length inside it."""
    from shapely.geometry import LineString

    x0, _, x1, _ = poly.bounds
    return float(poly.intersection(LineString([(x0 - 1.0, y), (x1 + 1.0, y)])).length)


def _along_its_length(poly):
    """The outline turned about its centre so its own length runs along y, toes still toward +y.

    Its length is the outline's principal axis (the line it's spread out along most, from the second
    moments of its area). The preparation points the toes along +y from the footprint, which can sit a
    few degrees off this (the arch is missing from the footprint), and seen at a slant a square end
    looks pointed."""
    import shapely
    from shapely import affinity

    tri = [t for t in shapely.delaunay_triangles(poly.segmentize(5.0)).geoms if t.centroid.within(poly)]
    c = np.array([[t.centroid.x, t.centroid.y] for t in tri])
    a = np.array([t.area for t in tri])
    mu = np.average(c, axis=0, weights=a)
    w, v = np.linalg.eigh(np.cov((c - mu).T, aweights=a))
    axis = v[:, np.argmax(w)]
    axis = axis if axis[1] >= 0 else -axis
    return affinity.rotate(poly, np.degrees(np.arctan2(axis[0], axis[1])), origin=tuple(mu))


def _outline(placed):
    """A prepared foot seen from above (``insole.silhouette``) turned along its own length (``_along_its_length``),
    and its width (``_width_at``) every millimetre along it: (outline, where along y, widths there)."""
    from .. import insole

    poly = _along_its_length(insole.silhouette(placed))
    _, y0, _, y1 = poly.bounds
    ys = np.arange(y0 + 0.5, y1, 1.0)
    return poly, ys, np.array([_width_at(poly, y) for y in ys])


def _end_share(poly, end: int, width: float) -> float:
    """How square one end is: the outline's width ``END_PROBE_MM`` in from that end (``end`` +1 the toes,
    -1 the heel), as a share of ``width`` (the toes: the widest the foot is anywhere; the heel: the widest
    the heel is, in the back ``HEEL_SHARE`` of the length). Taken at the turn, within
    ``END_TURN_DEG`` of the length, where it's widest: an end cut off at a slant is still square."""
    from shapely import affinity

    best = 0.0
    for deg in np.arange(-END_TURN_DEG, END_TURN_DEG + 0.5, 1.0):
        q = affinity.rotate(poly, deg, origin="centroid")
        _, y0, _, y1 = q.bounds
        best = max(best, _width_at(q, y1 - END_PROBE_MM if end > 0 else y0 + END_PROBE_MM))
    return best / width


def _toe_tips(placed) -> float | None:
    """How thick the front of a prepared foot (toes toward +y, floor z = 0) is ``END_PROBE_MM`` in from its front,
    as a share of how thick it is ``TOE_BODY_MM`` in (see ``TOE_TIPS_THIN``). Thickness: the height of the mesh's
    cross-section square to the foot's length there (its top less its bottom), cut through the triangles, so a
    guessed top of long triangles is read where it is, not where its corners happen to be; toes laid flat or still
    raised read the same. At both cuts only the piece of the cross-section in line with the front-most point is
    read (the toe that reaches furthest), not separate toes or anything else the cut crosses, whether that piece is
    a closed loop or open runs where the scan is open. None when either cut finds no surface (too short to be
    toes)."""
    from .. import insole

    V = np.asarray(placed.vertices)
    low = V[V[:, 2] < insole.SILHOUETTE_HEIGHT_MM]
    x_front, front = low[np.argmax(low[:, 1]), :2]

    def thick(back: float, toe: tuple[float, float] | None = None) -> tuple[float, tuple[float, float]] | None:
        cut = placed.section(plane_origin=[0.0, front - back, 0.0], plane_normal=[0.0, 1.0, 0.0])
        if cut is None or len(cut.vertices) == 0:
            return None
        # Only the piece of the cut at the toe that reaches furthest forward: the connected piece (or pieces) of the
        # cut whose span across the foot holds that toe's x, else the nearest. Toes scanned apart from each other,
        # or the other foot beside this one, are other pieces, and their tops and bottoms aren't this toe's. A piece
        # is a closed loop or, where the scan is open across the cut, an open run of the cut: so a toe whose own
        # cut is open is still read, not a closed loop of something else beside it. Where that toe's cut is open,
        # it can come in more than one run (the sole under the toe, and the guessed top apart from it where both
        # sides are open), so the other open runs across that toe's span are read with it: its span at this cut, or
        # (``toe``, for the cut further back) at the cut near the front, where only that toe reaches. Further back
        # the sole can be one open run under every toe, and a run over another toe isn't this toe's top. Pieces are
        # built from the cut's lines only: a point no line uses isn't a piece. Returns the thickness and the span of
        # the toe's own piece (or pieces) across the foot.
        import trimesh

        P = np.asarray(cut.vertices)
        lines = [np.column_stack([e.points[:-1], e.points[1:]]) for e in cut.entities if len(e.points) > 1]
        if not lines:
            return None
        edges = np.concatenate(lines)
        degree = np.bincount(edges.ravel(), minlength=len(P))
        pieces = [(P[c], bool((degree[c] == 2).all()))  # (its points, closed: every point joins two lines)
                  for c in trimesh.graph.connected_components(edges, min_len=2)]
        if not pieces:
            return None
        off = np.array([max(d[:, 0].min() - x_front, x_front - d[:, 0].max(), 0.0) for d, _ in pieces])
        read = [i for i in range(len(pieces)) if off[i] == off.min()]
        span = (min(pieces[i][0][:, 0].min() for i in read), max(pieces[i][0][:, 0].max() for i in read))
        if not any(pieces[i][1] for i in read):
            lo, hi = toe or span
            read += [i for i, (d, closed) in enumerate(pieces)
                     if i not in read and not closed and d[:, 0].min() <= hi and d[:, 0].max() >= lo]
        z = np.concatenate([pieces[i][0][:, 2] for i in read])
        return float(z.max() - z.min()), span

    tip = thick(END_PROBE_MM)
    body = None if tip is None else thick(TOE_BODY_MM, toe=tip[1])
    return None if body is None or not body[0] else tip[0] / body[0]


def measure(placed, kind: str | None = None) -> dict:
    """A prepared foot (toes toward +y) -> the outline's length and width, and how square each end is.

    ``toe_end`` and ``heel_end``: see ``_end_share``. ``ball_at``: where the foot is widest, as a share
    of the length from the heel. ``toe_tip_above_floor_mm``: the lowest point of the front
    ``END_PROBE_MM`` (recorded, not judged: relaxed toes hang up off the floor in a sole scan). ``toe_tips``: how
    thick the front is near its end against further back (``_toe_tips``; below ``TOE_TIPS_THIN`` the tips of the
    toes weren't scanned)."""
    from .. import insole

    poly, ys, widths = _outline(placed)
    _, y0, _, y1 = poly.bounds
    L = y1 - y0
    W = float(widths.max())
    W_heel = float(widths[ys < y0 + HEEL_SHARE * L].max())  # the heel, narrower than the ball
    V = np.asarray(placed.vertices)
    ymax = V[V[:, 2] < insole.SILHOUETTE_HEIGHT_MM, 1].max()
    front = V[(V[:, 1] > ymax - END_PROBE_MM) & (V[:, 2] < insole.SILHOUETTE_HEIGHT_MM)]
    return dict(
        length_mm=round(float(L), 1), width_mm=round(W, 1),
        toe_end=round(_end_share(poly, +1, W), 2), heel_end=round(_end_share(poly, -1, W_heel), 2),
        ball_at=round(float((ys[int(np.argmax(widths))] - y0) / L), 2),
        toe_tip_above_floor_mm=round(float(front[:, 2].min()), 1) if len(front) else None,
        toe_tips=None if (t := _toe_tips(placed)) is None else round(t, 2),
        measured_as=measure_version(kind),  # see server.other_scans: measures taken another way are taken again
    )


# How ``measure`` reads a prepared foot, apart from the preparation itself (foot_prep.prep_version). Change it, always
# to a string never used before, when a change here (or to what the arrival check refuses for, saved with the
# measures) would read a saved scan differently: saved measures are then taken again (server.other_scans), and
# insoles, which go by foot_prep.prep_version alone, aren't made stale for nothing.
# 2026-12-06: toe tips read from the cut's piece in line with the front-most toe, open runs included (R4-2, R5-6,
# R5-7); two foot-sized pieces of a sole scan refused (R4-1, R5-3). Again 6 Dec: open runs further back read only
# over the front-most toe's span near the front (R6-4); a level biggest piece kept only beside exactly one piece that
# reads as the other foot (R6-2)
MEASURES_VERSION = "2026-12-06 (2): toe tips read over the front-most toe's own span at each cut"


def measure_version(kind: str | None = None) -> str:
    """What saved measures of a scan of this ``kind`` were taken with: the preparation (foot_prep.prep_version)
    and the measuring (``MEASURES_VERSION``). Saved as ``measured_as``."""
    from . import foot_prep

    return f"{foot_prep.prep_version(kind)}; measured {MEASURES_VERSION}"


def foot_sized(length_mm: float, width_mm: float) -> bool:
    """Is an outline this long and this wide one adult foot? foot_prep's limits (``FOOT_LENGTH_MM``, ``FOOT_RATIO``
    of width to length), the same ones Make insole warns with and the arrival check refuses with (``problems``)."""
    from . import foot_prep

    lo, hi = foot_prep.FOOT_RATIO
    return (foot_prep.FOOT_LENGTH_MM[0] <= length_mm <= foot_prep.FOOT_LENGTH_MM[1]
            and lo <= width_mm / max(length_mm, 1e-9) <= hi)


def outline_size(placed) -> tuple[float, float]:
    """A prepared piece's outline seen from above (``insole.silhouette``, turned along its own length): its length
    and its widest width (mm), measured and rounded as ``measure`` measures them, so the two agree at the limits."""
    poly, _, widths = _outline(placed)
    _, y0, _, y1 = poly.bounds
    return round(float(y1 - y0), 1), round(float(widths.max()), 1)


def problems(m: dict) -> list[str]:
    """What's missing from a scan, in plain words (each ends with what to do), from ``measure``'s result.

    The toes and the heel first. Then, if both ends look whole, is the outline one foot at all? Its length
    and width against foot_prep's limits for an adult foot (the same ones Make insole warns with). The
    legs-flat scan LIDAR_nwb_relaxed_L_20261027-151815-2190 caught both feet merged into one piece:
    264.9 x 254.3 mm, its ends round. (In that order because a foot without its toes is short for its
    width too: the synthetic foot cut 50 mm short is 200 x 100 mm, wider for its length than the limit.)"""
    from . import foot_prep

    out = []
    if m["toe_end"] > TOE_END_SQUARE:
        out.append(f"THE TOES ARE MISSING: the front of the scan ends square ({m['toe_end']:.0%} of the foot's width "
                   f"{END_PROBE_MM:.0f} mm from its end), where toes would round off. They were cut off or curled up "
                   "out of the scan, so the insole would be too short. Scan again with the toes relaxed and flat, "
                   "and the phone going all the way round them.")
    if m["heel_end"] > HEEL_END_SQUARE:
        out.append(f"THE HEEL IS CUT OFF: the back of the scan ends square ({m['heel_end']:.0%} of the foot's width "
                   f"{END_PROBE_MM:.0f} mm from its end), where a heel rounds off. Its back wasn't scanned, so the "
                   "insole's length and heel cup would be wrong. Scan again, taking the phone round behind the heel.")
    L, W = m["length_mm"], m["width_mm"]
    lo, hi = foot_prep.FOOT_RATIO
    if not out and not foot_sized(L, W):
        out.append(f"THIS ISN'T ONE WHOLE FOOT: seen from above the scan is {L:.0f} x {W:.0f} mm, but a foot is about "
                   f"{foot_prep.FOOT_LENGTH_MM[0]:.0f}-{foot_prep.FOOT_LENGTH_MM[1]:.0f} mm long and {lo:.2f}-{hi:.2f} "
                   "times as wide as long. Both feet may have been caught together, or part of the bed or leg. Scan "
                   "again with only this foot in view, the other foot well out of the way.")
    return out


def notes(m: dict) -> list[str]:
    """What a scan is short of without being refused for it, in plain words (each ends with what to do), from
    ``measure``'s result: the tips of the toes not scanned (``TOE_TIPS_THIN``).

    Not a refusal: both real sole-up scans so far have it, the phone's laps don't yet show the tips, and the lap that
    should (docs/scanning-guide.md) hasn't been tried. Once a real scan with that lap reads its tips whole, this can
    refuse. Measures saved before ``toe_tips`` existed have no reading: nothing is said."""
    t = m.get("toe_tips")
    if t is None or t >= TOE_TIPS_THIN:
        return []
    return [f"the tips of the toes weren't scanned: {END_PROBE_MM:.0f} mm from its front the scan is {t:.0%} as thick "
            f"as {TOE_BODY_MM:.0f} mm back, a thin edge where toes would round off. The phone saw the underside of "
            "the toes but not their tips, so this scan reads the foot shorter than it is. Measure the foot with a ruler before trusting its length; next time, add the low lap round "
            "the toes."]


def against_others(m: dict, others: list[dict]) -> list[str]:
    """Compared with the person's other scans: ``others`` is [{"foot", "same_foot", "capture_id", "length_mm"}].

    Shorter by more than ``SHORTER_THAN_OTHER_MM`` than any of them: an end is probably missing from
    this one. (Longer is not judged here: then the other scan is the one to doubt.)"""
    out = []
    for o in others:
        d = o["length_mm"] - m["length_mm"]
        if d > SHORTER_THAN_OTHER_MM:
            whose = f"an earlier scan of the same foot ({o['capture_id']})" if o["same_foot"] else \
                f"your {o['foot']} foot's scan ({o['capture_id']})"
            out.append(f"THIS FOOT IS {d:.0f} MM SHORTER than {whose}: {m['length_mm']:.0f} against "
                       f"{o['length_mm']:.0f} mm. The toes or the heel are probably missing from this scan. "
                       "Scan again with the whole foot in view, toes flat and the heel included.")
    return out


def from_prep(info: dict) -> list[str]:
    """What the preparation (foot_prep) already found missing or wrong, worded for a retake: the heel's
    underside (the back of the scan far above the floor), open edges near the floor (a torn-off part), a
    front too steep to be toes hanging up (left as scanned, so short), more than one large piece with none
    clearly this foot (foot_prep._finish_unloaded), and a forefoot rolled onto one edge
    (the insole would fill under the raised side: a wedge, which a first fit must not have). On arrival they refuse
    the scan. Make insole refuses the rolled forefoot too, by the same rule (``ball_roll_mm``) in its own words
    (foot_prep.rolled_forefoot_refusal, foot_prep.rolled_forefoot_words), and warns about the rest
    (foot_prep.plausibility)."""
    from . import foot_prep

    out = []
    if info.get("heel_back_above_floor_mm", 0.0) > foot_prep.HEEL_OFF_FLOOR_MM:
        out.append(f"THE HEEL IS MISSING: the back of the scan is {info['heel_back_above_floor_mm']:.0f} mm above the "
                   "floor, but a heel rests on it, so the underside of the heel wasn't scanned. Scan again, taking the "
                   "phone round behind and under the heel.")
    if "toes_warning" in info:
        out.append(info["toes_warning"])
    if info.get("open_edges_near_floor_mm", 0.0) > foot_prep.OPEN_EDGE_WARN_MM:
        if info.get("two_feet", {}).get("touching"):
            # cut apart from the other foot (foot_prep._one_foot): the side they touched along was never scanned
            out.append(f"PART OF THE FOOT IS MISSING: both feet were in the scan, touching, so the side of this one "
                       f"that lay against the other wasn't scanned ({info['open_edges_near_floor_mm']:.0f} mm of "
                       "open edges near the floor once they were cut apart). Scan again with the other foot out of "
                       "the box.")
        else:
            out.append(f"PART OF THE FOOT IS MISSING: the scan is torn open near the floor "
                       f"({info['open_edges_near_floor_mm']:.0f} mm of open edges), where the toes, the heel or a side "
                       "should be. Scan again, covering the whole foot.")
    if info.get("pieces_unclear"):
        out.append("THIS ISN'T ONE WHOLE FOOT: the scan is in more than one large piece, and it isn't clear which "
                   "one is this foot. Both feet may have been caught, or part of the bed. Scan again with only this "
                   "foot in view, the other foot well out of the way.")
    rolled = rolled_forefoot(info)
    if rolled:
        out.append(rolled)
    return out


def ball_roll_mm(info: dict) -> float | None:
    """How much higher one side of the ball of the foot sits than the other once the floor is set (mm), when that
    is more than foot_prep.BALL_ROLL_WARN_MM: the forefoot was rolled onto one edge. None when it isn't, or the
    preparation didn't measure the two sides. The one rule the arrival check (``rolled_forefoot``) and Make insole
    (foot_prep.rolled_forefoot_refusal) both use."""
    from . import foot_prep

    sides = info.get("ball_sides_above_floor_mm")
    if not sides:
        return None
    roll = abs(sides["plus_x"] - sides["minus_x"])
    return roll if roll > foot_prep.BALL_ROLL_WARN_MM else None


def rolled_forefoot(info: dict) -> str | None:
    """The refusal for a forefoot rolled onto one edge (one side of the ball of the foot more than
    foot_prep.BALL_ROLL_WARN_MM above the other once the floor is set), or None. One of ``from_prep``'s. Make insole
    refuses the same scans by the same rule (``ball_roll_mm``), not with this line: in its own words
    (foot_prep.rolled_forefoot_refusal, foot_prep.rolled_forefoot_words). Standing, both sides rest on the floor,
    so the insole would fill under the raised side, a wedge, and a first fit never adds posting."""
    roll = ball_roll_mm(info)
    if roll is not None:
        return (f"THE FOREFOOT WAS ROLLED ONTO ONE EDGE: one side of the ball of the foot is "
                f"{roll:.0f} mm higher than the other, so the insole would put "
                "a wedge under it. Scan again with the ball of the foot level: a book laid across it touches both "
                "sides.")
    return None


def refusals(measures: dict | None, info: dict) -> list[str]:
    """Everything one sole scan is refused for by itself: its ends (``problems``, where they could be measured)
    and what its preparation found (``from_prep``). The studio's arrival check asks this, and so does the shoe
    generator, which makes no shoe from such a scan (footwear.unfit_for_a_footbed): one list, so the two can't
    drift apart. (Compared with the person's other scans, ``against_others``, is the studio's alone.)"""
    return (problems(measures) if measures else []) + from_prep(info)


# What to change on the next scan, for each refusal above (and the preparation's, from_prep): its headline (the
# capitalised start of the line, which every refusal of that kind shares), a short name for it, a title the phone
# can show in a sentence, and the steps, in the order to do them. The refusal itself says what was found and
# how much; these say only what to do. Steps are about the scan, never the foot's shape.
RETAKE_STEPS = (
    ("THE TOES ARE MISSING", "toes_missing", "The toes were cut off", [
        "Let the toes relax and lie straight: wiggle them, then let go. Don't pull them back.",
        "Before you tap Start, make sure the box reaches past the tips of the toes.",
        "At the end of the second lap, hold the phone level with the toes and go slowly round their tips.",
    ]),
    ("THE HEEL IS CUT OFF", "heel_cut_off", "The back of the heel was cut off", [
        "Before you tap Start, make sure the box reaches past the back of the heel.",
        "Take the phone right round behind the heel, low enough to see its back.",
    ]),
    ("THE HEEL IS MISSING", "heel_missing", "The underside of the heel wasn't scanned", [
        "Keep the box over the whole sole, from the toes to the back of the heel, with a hand's width of the leg.",
        "On each lap, look at the heel as well as the toes: the heel pad is part of the sole.",
    ]),
    ("THIS ISN'T ONE WHOLE FOOT", "not_one_foot", "More than this foot was in the scan", [
        "Move the other foot well out of the way: a forearm's width between the feet.",
        "Drag the box's edges in so it holds only this foot and a hand's width of the leg.",
    ]),
    ("THIS FOOT IS", "shorter_than_other", "This foot came out shorter than your other scan", [
        "Let the toes relax and lie straight, not curled.",
        "Before you tap Start, make sure the box reaches past the tips of the toes and the back of the heel.",
        "Go all the way round until the ring is full, then a second lap, closer, over the toes and the heel.",
    ]),
    ("THE FRONT OF THE FOOT RISES", "toes_curled", "The toes were curled up", [
        "Relax the ankle: don't point the foot.",
        "Wiggle the toes and let them go, so they lie straight along the sole.",
    ]),
    ("PART OF THE FOOT IS MISSING: both feet", "feet_touching", "The other foot hid one side of this one", [
        "Move the other foot well out of the way: a forearm's width between the feet.",
        "Drag the box's edges in so it holds only this foot and a hand's width of the leg.",
    ]),
    ("PART OF THE FOOT IS MISSING", "torn", "Part of the foot wasn't scanned", [
        "Keep the whole foot inside the box.",
        "Go all the way round until the ring is full, then a second lap, closer.",
    ]),
    ("THE FOREFOOT WAS ROLLED ONTO ONE EDGE", "forefoot_rolled", "The ball of the foot wasn't level", [
        "Relax the ankle at a right angle: don't point the foot.",
        "Before you tap Start, lay a book (anything flat and stiff) across the ball of the foot. The big-toe "
        "side and the little-toe side should both touch it.",
        "If one side doesn't, turn the foot gently until it does. Then take the book away and keep still.",
    ]),
    # Claude's look on arrival (second_look.py) uses the headlines above for what they also catch, and these two
    # for what only a look at pictures of the model can.
    ("PARTS OF THE SOLE LOOK GUESSED", "guessed_surface", "Parts of the sole were guessed", [
        "Scan in even, bright light, with no strong shadow over the sole.",
        "Move the phone slowly and keep the sole in view the whole way round.",
        "Go all the way round until the ring is full, then a second lap, closer, over the toes and the heel.",
    ]),
    ("THIS DOESN'T LOOK LIKE A SOLE SCAN", "not_a_sole", "The scan didn't look like the sole of a foot", [
        "Choose the scan for what you're scanning: Right sole or Left sole for a foot, sole to the ceiling.",
        "Drag the box's edges in so it holds only this foot and a hand's width of the leg.",
    ]),
    ("THE STUDIO COULDN'T FIND THE WHOLE FOOT", "foot_not_found", "The studio couldn't find the whole foot", [
        "Keep the whole foot inside the box, with a hand's width of the leg.",
        "Go all the way round until the ring is full.",
    ]),
)


def retake_advice(problem: str) -> dict:
    """One refusal line (``problems``, ``from_prep``, ``against_others``, or the server's own) -> what to change
    on the next scan: {"code", "title", "steps"}, from ``RETAKE_STEPS``. The first headline the line starts
    with wins (the longer ones come first where two share a start). A line no headline matches (a refusal
    added without steps here) keeps its own words: its headline as the title, and its "Scan again ..." ending
    as the one step."""
    for head, code, title, steps in RETAKE_STEPS:
        if problem.startswith(head):
            return dict(code=code, title=title, steps=list(steps))
    head, _, rest = problem.partition(":")
    again = rest[rest.find("Scan again"):].strip() if "Scan again" in rest else "Scan again."
    return dict(code="other", title=head.strip().capitalize(), steps=[again])
