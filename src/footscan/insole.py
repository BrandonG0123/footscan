"""First-fit insole: the shape of the bottom of the scanned foot, as a printable solid.

Not a medical device. A first-fit insole follows the scanned sole and adds
nothing else: **no posting** (no deliberate tilt of heel or forefoot), no
correction. Its one stiffness choice is the firm arch zone (``_firm_zone``):
the same shape, printed at a denser infill under the arch, listed on the
sheet's Stiffness row; it never makes the arch higher. It is for checking fit
and for walking-only break-in; posting waits for the Phase 0 repeatability
study, how firm is right for the Phase 5 material tests, and anything worn for
sport needs the clinician sign-off sheet (written next to the model, see
``summary_html``).

The bottom of the foot is the input that matters
------------------------------------------------
The insole's top surface *is* the underside of the foot, so the generator
asks one question everywhere under the foot: how high is the sole above the
floor here? It answers it by casting a ray straight up from under the floor
(every 0.5 mm) and looking at the first surface it hits:

- a **downward-facing** surface: that is the sole, seen by the scan; its
  height is the answer (under the arch, around the heel's rounded edge).
- an **upward-facing** surface: the ray went up through an opening in the
  bottom and hit the inside of the top of the foot. The sole wasn't scanned
  there, which in a standing or seated scan means it was pressed on the
  mat: height 0.
- **nothing**: a hole in the scan. Also taken as 0, and counted.

Unseen sole is never guessed upward: a missing arch gives a flat insole
there, not an invented arch. The coverage report says how much of the sole
was actually seen, and warns when the arch region wasn't.

From heights to a solid
-----------------------
1. **Fill** = the sole height minus a small *relief* (default 1 mm), so the
   insole sits at or just below the scanned sole, never above it.
   Smoothed with a 1.5 mm Gaussian to take out scan noise, but the smoothing
   may only lower the surface (or raise it by at most 0.5 mm): the result is
   ``min(smoothed, raw + 0.5)``.
2. **Caps**: fill above ``max_arch_fill_mm`` (20) or, in the heel, above the
   heel cup depth, is clipped and reported. They are safety limits on a
   first fit, not design choices.
3. **Outline**: a shoe insole's shape, not the foot's. The foot's shape
   must not change the insole's outline, because the insole has to go into
   a shoe: the foot only shapes the top (the arch fill, the heel cup). So
   the outline is the shoe's own stock insole's, when one was scanned
   (``shoe_outline``), or else the **generic insole outline**
   (``generic_outline``): one fixed insole shape, scaled as a whole to the
   shoe's insole length if given (``target_length_mm``), else to the
   foot's length plus 12 mm for the toes. Scaled as a whole, never only
   lengthened: a very long foot gets a big insole of the usual shape, not a
   long thin one, and a scan that reads small can't narrow it. Either is
   placed round the foot (``recon/shoe.py``, ``fit_to_foot``: heel 3 mm
   behind the foot's, turned up to 10 degrees and slid up to 8 mm to cover
   it best); where the foot is wider than the outline, the insole stops at
   the outline's edge and the sheet says where and by how much.

   Only with ``foot_outline`` (an escape hatch, e.g. for comparing scans):
   the foot seen from above (its plan-view silhouette below
   30 mm), plus a margin (2 mm). Round the heel (the back 30%), the heel
   as it is at the cup's height instead (its silhouette below the cup
   depth, 12 mm), plus 3 mm for the cup wall: a heel bulges out higher up,
   over the cup, inside the shoe's counter (on the first real scan, 74 mm
   across at 12 mm, 86 mm at 30 mm), so the 30 mm outline made the heel
   12 mm wider than anything the cup held. It widens in straight lines
   into the rest over the next 10% of the length. Corners are rounded.
   With ``target_length_mm`` too, only its front is lengthened.
4. **Heel cup wall**: outside the heel's cup-height silhouette, the top
   rises to the cup depth over 2.5 mm (the outline allows 3 mm there: a
   shoe's heel counter is firm, so the wall stays slim). The wall is
   entirely outside the scanned heel up to the cup's height, and never
   closer than the relief to any part of the sole the scan saw, so it holds
   the heel without pressing into it; inside, the scanned heel's own
   rounded underside forms the cup.
5. **Base**: a flat bottom (it prints flat on the bed), 3 mm thick under
   the foot, tapering to 2 mm at the toes; beyond the heel it thins to
   1.2 mm over the last 4 mm to the edge (a bevel), so it follows the
   curve where a shoe's footbed meets its sides instead of digging in.
   Beyond the heel the top's corner at the edge is rounded too (a 4 mm
   quarter circle, ``edge_roll_mm``): where the outline cuts through the
   arch fill, the edge would otherwise be a square wall with a sharp
   corner right under the arch's border. Rounding only lowers the top.
   Both fade in from the heel zone's end (30% of the length); on the
   designed top's outer half from where its heel cup ends (24%), so no
   stretch of edge past the cup stands square.
6. **Solid**: the outline is extruded 1 mm, refined to 1.5 mm triangles,
   and every vertex's height is scaled by the top-surface height at its
   (x, y): z -> z * top(x, y). The bottom stays at 0, the top lands on the
   surface, the sides follow, and the result is a single closed solid.

Coordinates of the output: millimetres, x forward from the back of the
heel, y toward the foot's left, z up, bottom on z = 0. A left foot's insole
is a mirror image of a right foot's, as it should be.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .recon import plantar

GRID_MM = 0.5
REFINE_MM = 1.5           # the solid's top is lifted from vertices this far apart (at most)
SILHOUETTE_HEIGHT_MM = 30.0
DOWNWARD_FACING = -0.1   # cos: a hit counts as "sole" if its normal points at least this much down
SMOOTH_SIGMA_MM = 1.5
SMOOTH_MAY_RAISE_MM = 0.5
HOLE_ABOVE_FLOOR_MM = 3.0  # an unseen hit higher than this: the inside of the foot, through its open bottom

# The generic insole outline (generic_outline): a shoe insole's plan shape, the same for every foot, scaled as a whole
# to the insole's length. Each row is (distance from the back of the heel, half-width to the inner side, half-width
# to the outer side), all as shares of the length, for a right shoe. A JUDGMENT, not measured from any shoe: drawn to
# slide into most shoes of its size, at 280 mm long about 75 mm across the heel and 99 mm across the ball. Redrawn
# 2026-11-10 after the owner saw the first version (80 mm heel, a centred round toe) at 280 mm and said it
# wouldn't fit any shoe. What makes it a shoe's shape:
# - the heel end is round (38 mm across 2% in), not squared off, so it sits in a shoe's curved heel seat;
# - the heel is about 75 mm across, as wide as the owner's heel at the cup's height (71-74 mm on the first real
#   foot scan, docs/insole.md) and no wider; a wider heel stops fitting a shoe's heel seat;
# - the toe end points to the big toe: the outer side runs back from about 75% of the length (a shoe's toe box is
#   shorter on the little-toe side), the tip sits 4% of the length to the inner side;
# - the inner side runs nearly straight from the heel to the ball, without the inward curve a high-arched
#   footprint has: a flat foot's arch reaches the floor there (the owner's feet are flat, CLAUDE.md), and the arch
#   support has to sit on the insole, not past its edge.
# For comparison, Menz et al. 2014 (J Foot Ankle Res 7:3, table 3) measured shoe lasts 278.7 mm long and 95.6 mm
# across the ball (0.343 of the length); an insole is a little wider than its last's bottom, as it reaches up into
# the shoe's sides. A scan of the real shoe's stock insole (a saved shoe) replaces it for that shoe.
GENERIC_STATIONS = (
    (0.02, 0.0679, 0.0679), (0.05, 0.1000, 0.1000), (0.10, 0.1214, 0.1250), (0.16, 0.1286, 0.1357),
    (0.25, 0.1286, 0.1393), (0.35, 0.1286, 0.1429), (0.45, 0.1321, 0.1536), (0.55, 0.1393, 0.1607),
    (0.65, 0.1643, 0.1714), (0.72, 0.1786, 0.1679), (0.80, 0.1786, 0.1464), (0.85, 0.1714, 0.1214),
    (0.90, 0.1571, 0.0893), (0.94, 0.1321, 0.0571), (0.97, 0.1000, 0.0286),
)
GENERIC_TOE_TIP = 0.04       # the very front sits this share of the length to the inner side (the big toe's end)
GENERIC_ROOM_MM = 12.0       # no length given: the insole reaches this far past the scanned toes. A judgment: the
                             # owner's right foot (260 mm standing, by ruler, 2026-11-05) in its shoe's 275 mm size-chart insole
                             # leaves 15; a scan that reads short gets less (give the shoe's length, or save the shoe)


@dataclass
class InsoleParams:
    """First-fit choices. Recorded on the summary sheet; none is derived from a measurement."""
    relief_mm: float = 1.0          # top sits this far below the scanned sole
    base_mm: float = 3.0            # thickness under the foot
    toe_base_mm: float = 2.0        # tapering to this at the toes
    taper_from: float = 0.6         # fraction of length where the taper starts
    margin_mm: float = 2.0          # outline beyond the foot's silhouette
    heel_cup_depth_mm: float = 12.0
    heel_wall_margin_mm: float = 3.0    # outline beyond the heel, for the cup wall: kept small, a shoe's heel counter is firm
    heel_wall_ramp_mm: float = 2.5      # the wall reaches the cup depth this far out from the heel
    edge_mm: float = 1.2                # beyond the heel, the base thins to this at the outline's edge...
    edge_bevel_mm: float = 4.0          # ...over this width, so it follows a shoe's curved toe box
    edge_roll_mm: float = 4.0           # beyond the heel, the top's corner at the outline is rounded to this radius:
                                        # no square edge under the arch's border, see build()
    heel_zone: float = 0.30         # back fraction of the foot that gets the cup wall
    max_arch_fill_mm: float = 20.0
    posting_rearfoot_deg: float = 0.0   # first fit: no posting, always
    posting_forefoot_deg: float = 0.0
    toes_flat_from: float | None = None  # if set, fill tapers to none under the toes, from this share of the length
    forefoot_cap_mm: float | None = 3.0  # under the ball of the foot, the top rises no more than this above the base,
    forefoot_from: float = 0.62          # eased in between these shares of the foot's length (the ball's edges,
    forefoot_full_at: float = 0.72       # captured unloaded, would stand as a lip): see build()
    target_length_mm: float | None = None  # if set, the outline reaches this length (a shoe's insole), see build()
    shoe_outline: tuple | None = None   # if set, the outline is this shoe's own insole's ((x, y), ...) mm, heel at
                                        # the origin (recon/shoe.py), fitted round the foot; see build()
    foot_outline: bool = False          # the foot's own outline (lengthened at the front to target_length_mm, if
                                        # given) instead of the generic insole outline; see build()
    shoe_name: str | None = None        # which shoe that outline is (a saved shoe, footscan/shoes.py), for the sheet
    shoe_saved: bool = False            # that outline is a saved shoe's, kept once for both feet: mirroring it for
                                        # the other foot is expected, not a sign the scan was upside down
    # How the top is shaped from the scan (SURFACES): "scan" follows the scanned sole closely (smoothed over 1.5 mm);
    # "smoothed" is the scan smoothed over a few mm and carried out to the outline's edge; "designed" is a smooth
    # standard footbed whose arch height and position are measured from the scan. See build() step 3. The studio
    # (server.STUDIO_SURFACE) and `footscan insole` make "designed"; "scan" here keeps the generator's own tests on it
    surface: str = "scan"
    # "designed" only: along the inner side of the midfoot the top climbs on past the outline's edge, up the inside of
    # the shoe, following the scanned arch (_arch_wall). The bottom stays the outline: only the wall leans out over it.
    # Off by default since 23 Dec 2026, the owner's choice: seen from the top the insole is to look like the large
    # brands' insoles, a plain outline with nothing past its edge, though that leaves the arch where the outline's
    # inner edge cuts the scanned sole (right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349, 275 mm, standard,
    # cloud, 16 Dec 2026: 11.5 mm off the table; with the wall 21.7, its bump 16 mm past the outline seen from above)
    arch_wall: bool = False
    # with arch_wall, how far past the outline's edge the wall may reach, seen from above (mm). 16: as it was from
    # 4 Dec to 23 Dec 2026 (on that scan: 8 mm gives the arch 17.3 mm off the table)
    arch_wall_reach_mm: float = 16.0
    # "designed" only: total contact across the whole width of the heel-to-ball, the outer side included (held to the
    # "scan" top there), as the owner's first print followed it; False: the inner side and the middle only
    contact_outer: bool = True
    # "designed" only: under the ball the top follows the forefoot's sides up as they round up off the floor, under
    # the scan's own ceiling and to at most this above the base (the cap under the ball, forefoot_cap_mm, is raised
    # to it there); the middle, where the ball is on the floor, stays at the base. None: flat from the ball on, as
    # before 9 Dec 2026 (_forefoot_sides_weight). 5.3: the stock insole's thickness (review-spec.json's
    # stock_insole_mm), the owner's choice of 9 Dec 2026 over the first print's 9 mm, to keep the lip low
    forefoot_sides_mm: float | None = 5.3
    # the firm zone (_firm_zone): the inner half of the midfoot, the arch support and its wall, printed at this
    # infill (percent) while the rest keeps the print's own (bambu.TPU_INSOLE_PROCESS, 20%); 0: no zone, one
    # density everywhere. A Bambu Studio modifier over that zone (bambu.write_project), not a change to the shape
    firm_infill_pct: int = 100
    # the soft top cover that goes on the printed shell (not printed: cut from the paper template), and which build
    # (BUILDS) set it with the shell's base; 0 and None: a bare shell, as before the cover
    cover_mm: float = 0.0
    build: str | None = None
    bed_mm: float = 256.0           # printer bed (Bambu X1/P1/A1): where the plain 3MF is placed, and the fit check
    # the printer's no-print area (its profile's bed_exclude_area, (x, y) points, mm): the X1/P1's wipe corner by
    # default (the owner's X1 Carbon); () for a printer with none, such as an A1
    bed_exclude: tuple = ((0.0, 0.0), (18.0, 0.0), (18.0, 28.0), (0.0, 28.0))


class InsoleError(ValueError):
    pass


def with_build(params: "InsoleParams", build: str) -> "InsoleParams":
    """``params`` built as ``build`` (BUILDS): the cover's thickness and the shell's base under it."""
    from dataclasses import replace

    if build not in BUILDS:
        raise InsoleError(f"unknown build {build!r}: one of {', '.join(BUILDS)}")
    return replace(params, build=build, **BUILDS[build])


def stack(p: "InsoleParams") -> dict:
    """How thick the insole is at the forefoot where nothing is filled, shell and cover: at the ball (forefoot_full_at)
    and at the toes, from the base's taper (base_mm from taper_from to toe_base_mm at the toes)."""
    t_ball = np.clip((p.forefoot_full_at - p.taper_from) / (1 - p.taper_from), 0, 1)
    shell_ball = p.base_mm + (p.toe_base_mm - p.base_mm) * t_ball
    return dict(build=p.build, cover_mm=p.cover_mm, shell_ball_mm=round(float(shell_ball), 2),
                shell_toes_mm=p.toe_base_mm, total_ball_mm=round(float(shell_ball + p.cover_mm), 2),
                total_toes_mm=round(p.toe_base_mm + p.cover_mm, 2), heel_total_mm=round(p.base_mm + p.cover_mm, 2))


@dataclass
class Insole:
    mesh: object                    # trimesh.Trimesh, output frame (mm)
    foot: str
    params: InsoleParams
    report: dict = field(default_factory=dict)
    sole: object = None             # the scan in the insole's own frame (for the 3-D preview)
    surface: dict | None = None     # the fill as a grid, before the base goes under it (xs, ys, fill), the foot's
                                    # outline it was read under, and the heel zone's weight along xs (1 in the
                                    # heel, fading to 0 past it: where the caps changed): footwear.py builds a
                                    # shoe's footbed from the same heights and caps. Also the printed outline
                                    # (outline) and the foot's outline near the floor it was placed against
                                    # (standing; None with the foot's own outline), for the paper template


# ---------------------------------------------------------------------------
# the sole
# ---------------------------------------------------------------------------
def output_frame(foot_mesh, foot: str):
    """Foot frame (x forward, y medial) -> output frame (x forward, y the foot's left)."""
    m = foot_mesh.copy()
    if foot == "left":  # medial is the foot's right: mirror y (trimesh re-winds the faces)
        m.apply_transform(np.diag([1.0, -1.0, 1.0, 1.0]))
    return m


def sole_heights(mesh, xs: np.ndarray, ys: np.ndarray, inside: np.ndarray, with_hit_z: bool = False):
    """Height of the sole above the floor at each grid point inside the outline.

    Returns (height grid, state grid) where state is 1 = sole seen, 0 = sole
    not seen (resting on the floor), -1 = no surface (hole), and nan outside.
    With ``with_hit_z``, also the height of whatever the ray hit first (nan for
    none): an unseen hit well above the floor is the inside of the foot, seen
    through its open bottom. For a foot standing on the floor that's expected;
    for a scan that should show the whole sole, it's a hole (see build()).
    """
    X, Y = np.meshgrid(xs, ys, indexing="xy")
    pts = np.c_[X[inside], Y[inside]]
    origins = np.c_[pts, np.full(len(pts), -5.0)]
    dirs = np.tile([0.0, 0.0, 1.0], (len(pts), 1))
    loc, ray_idx, tri_idx = mesh.ray.intersects_location(origins, dirs, multiple_hits=False)
    h = np.zeros(len(pts))
    state = np.full(len(pts), -1, dtype=int)
    normals_z = mesh.face_normals[tri_idx, 2]
    seen = normals_z < DOWNWARD_FACING
    h[ray_idx[seen]] = np.maximum(0.0, loc[seen, 2])
    state[ray_idx] = np.where(seen, 1, 0)
    H = np.full(X.shape, np.nan)
    S = np.full(X.shape, np.nan)
    H[inside] = h
    S[inside] = state
    if not with_hit_z:
        return H, S
    z = np.full(len(pts), np.nan)
    z[ray_idx] = loc[:, 2]
    Z = np.full(X.shape, np.nan)
    Z[inside] = z
    return H, S, Z


def silhouette(mesh, notes: list | None = None, height: float = SILHOUETTE_HEIGHT_MM):
    """The foot seen from above (below ``height``, SILHOUETTE_HEIGHT_MM unless given), as a polygon.

    If GEOS can't make the concave outline, the convex one (the rubber band
    round the foot) is used instead: always filled, never smaller than the
    foot, a few mm wider along the inner arch. A note saying so goes in
    ``notes``."""
    import shapely
    from shapely.geometry import MultiPoint

    V = np.asarray(mesh.vertices)
    low = V[V[:, 2] < height][:, :2]
    if len(low) < 50:
        raise InsoleError("almost nothing of the foot near the floor: is this a standing or seated scan on the mat?")
    # one point per 0.5 mm square: dense scans repeat and line up points, which can trip GEOS's
    # concave hull up (it has thrown "Tri::getAdjacent - invalid index" on them); the outline
    # doesn't need finer than that
    low = np.unique(np.round(low / 0.5) * 0.5, axis=0)
    try:
        poly = shapely.concave_hull(MultiPoint(low), ratio=0.15)
    except shapely.errors.GEOSException:
        poly = shapely.convex_hull(MultiPoint(low))
        if notes is not None:
            notes.append("the outline is the foot's convex outline (the exact one couldn't be made from this scan): "
                         "the insole is a few mm wider along the inner arch than the foot")
    poly = poly.buffer(4.0).buffer(-4.0)  # close small gaps between scan points
    if poly.geom_type != "Polygon":
        poly = max(poly.geoms, key=lambda g: g.area)
    return poly


def _to_length(outline, x_from: float, target: float):
    """The outline made ``target`` mm long by stretching only its front, past ``x_from`` (beyond the
    ball of the foot), forward. -> (outline, mm added).

    For a shoe's insole: the part shaped to the foot (heel, arch, ball) stays
    exactly where the foot is; only the flat front, under and past the toes,
    reaches further, to the shoe's length. Never shorter than the foot: a
    shoe shorter than this outline is refused.
    """
    import shapely

    ox0, _, ox1, _ = outline.bounds
    now = ox1 - ox0
    if target < now - 0.5:
        raise InsoleError(f"the shoe's insole ({target:.0f} mm) is shorter than this foot's outline ({now:.0f} mm)")
    if target - now < 0.05:  # nothing worth adding (and nothing the sheet's and warning's 0.1 mm could show)
        return outline, 0.0
    k = (target - (x_from - ox0)) / (ox1 - x_from)

    def stretch(xy):
        xy = np.array(xy, dtype=float, copy=True)
        front = xy[:, 0] > x_from
        xy[front, 0] = x_from + (xy[front, 0] - x_from) * k
        return xy

    return shapely.transform(outline, stretch), float(target - now)


# A normal shoe insole's plan shape, as shares of its length: across the ball (60-75% of the length from the heel)
# and across the heel (10-20%). A JUDGMENT, not measured from shoes (Menz et al. 2014 measured lasts at 0.343 across
# the ball; an insole is a little wider than its last's bottom). tests/test_insole_shape.py and
# scripts/benchmark_prep.py hold the generic outline, and every default insole, to these.
INSOLE_BALL_SHARE = (0.33, 0.42)
INSOLE_HEEL_SHARE = (0.22, 0.29)


def plan_widths(points_xy, turned_deg: float = 0.0) -> tuple[float, float, float]:
    """(length, width across the heel, width across the ball) in mm of an outline's points, measured along the
    outline's own length: turned back by ``turned_deg`` first (an insole's outline is turned to lie along the
    foot), then across 10-20% and 60-75% of the length from the heel."""
    a = np.radians(turned_deg)
    P = np.asarray(points_xy, dtype=float)[:, :2] @ np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    x0, x1 = P[:, 0].min(), P[:, 0].max()
    length = x1 - x0

    def width(lo, hi):
        band = P[(P[:, 0] >= x0 + lo * length) & (P[:, 0] <= x0 + hi * length)]
        return float(band[:, 1].max() - band[:, 1].min())

    return float(length), width(0.10, 0.20), width(0.60, 0.75)


def generic_outline(length_mm: float):
    """The generic insole outline, ``length_mm`` long, for a right shoe: heel at the origin, toes along +x, the
    heel's middle at y = 0, the inner side toward +y (as ``recon/shoe.py`` keeps a shoe's insole outline). A left
    foot gets its mirror image (``fit_to_foot`` mirrors it).

    It's the whole outline scaled to the length (``GENERIC_STATIONS``): a 300 mm insole is a 275 mm one made 9%
    bigger every way, never only longer, so a long foot gets a big insole, not a long thin one. The edge is a
    smooth closed curve (a periodic cubic spline) through the stations, rounded at the heel and the toe end."""
    import shapely
    import shapely.affinity
    from scipy.interpolate import CubicSpline

    inner = [(s, a) for s, a, _ in GENERIC_STATIONS]
    outer = [(s, -b) for s, _, b in GENERIC_STATIONS][::-1]
    P = np.array([(0.0, 0.0), *inner, (1.0, GENERIC_TOE_TIP), *outer, (0.0, 0.0)]) * length_mm
    d = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    edge = CubicSpline(d, P, bc_type="periodic")(np.linspace(0.0, d[-1], 720, endpoint=False))
    poly = shapely.Polygon(edge)
    x0, _, x1, _ = poly.bounds  # the curve bulges a hair past the end points: back to heel at 0 and exactly length_mm
    poly = shapely.affinity.scale(poly, length_mm / (x1 - x0), 1.0, origin=(x0, 0.0))
    return shapely.affinity.translate(poly, -x0, 0.0)


# ---------------------------------------------------------------------------
# the top's shape: as scanned, smoothed, or designed (InsoleParams.surface)
# ---------------------------------------------------------------------------
SURFACES = ("scan", "smoothed", "designed")
# How the insole is built (InsoleParams.build, with_build): a printed shell under a soft top cover, as every commercial
# custom insole is (2-3 mm of EVA, foam or fabric over a firmer shell; their forefoot is 4.5-5 mm in all, a thin
# version 3-3.5 mm: comparison of 16 makers, 30 Nov 2026). The cover is NOT printed: it is cut from a sheet with the
# paper template and glued on. Totals at the forefoot, where nothing is filled: standard 2.5 + 2.35 (ball, 72%) =
# 4.85 mm, 2.5 + 2.0 (toes) = 4.5; thin 1.0 + 2.35 = 3.35, 1.0 + 2.0 = 3.0. JUDGMENTS from those ranges, not measured
# on a worn insole; "bare" is the shell alone, as before the cover
BUILDS = {
    "standard": dict(cover_mm=2.5, base_mm=2.5, toe_base_mm=2.0),
    "thin": dict(cover_mm=1.0, base_mm=2.5, toe_base_mm=2.0),
    "bare": dict(cover_mm=0.0, base_mm=3.0, toe_base_mm=2.0),
}
FOREFOOT_TOTAL_MM = {"standard": (4.5, 5.0), "thin": (3.0, 3.5)}   # the ranges the builds are drawn to
SMOOTHED_MEDIAN_MM = 4.0    # "smoothed": a median over this square first (drops single bumps and pits of the scan)...
SMOOTHED_SIGMA_MM = 3.0     # ...then a Gaussian of this width (the "scan" surface uses SMOOTH_SIGMA_MM, 1.5 mm)
CEILING_SIGMA_MM = 3.0      # smoothed and designed: never above the scanned sole smoothed over this, plus
                            # SMOOTH_MAY_RAISE_MM (the scan surface holds to the sole smoothed over 1.5 mm)
CEILING_OVER_MM = 1.0       # ...and at most this above the sole smoothed over SMOOTH_SIGMA_MM (+ SMOOTH_MAY_RAISE_MM)
SOFT_MIN_MM = 0.5           # where the top meets a ceiling, the corner is rounded off over about this much
CEILING_SLOPE = 1.0         # past the foot's edge the ceiling rises this many mm per mm out (45 degrees)...
CEILING_SLOPE_HEEL = 4.0    # ...and this steeply round the heel, where the cup's wall stands beside the heel (the
                            # "scan" surface's wall rises 12 mm over 2.5 mm: about 5)
EDGE_MISS_MM = 1.0          # missed rays this close to the foot's outline graze its side (_edge_misses), not a gap
HEEL_HUG_MM = 3.0           # the designed cup may stand this far above the scanned heel's side, at the outline (_heel_hug):
                            # 2.5 left the outer rim 9.5 mm at 275 mm (10.3 at 280), right sole-up scan
                            # LIDAR_nwb_relaxed_R_20261027-151404-2349, standard; 3.0: 10.0, the top at most 2.4 mm above
                            # the scanned heel and 3.4% of the heel 1 mm or more above it (2.5: 1.9 mm, 2.2%; cloud, 9 Dec 2026)
HEEL_HUG_BAND_MM = 6.0      # ...fading to none this far in from the outline's edge
SEEN_SPECK_MM2 = 4.0        # unseen patches of sole smaller than this (16 grid cells) are the scan's speckle: seen
CUP_SMOOTH_MM = 4.0         # "smoothed": the heel's outline at the cup's height is rounded off over this radius
# "designed": the standard footbed's shape. JUDGMENTS, drawn to look like a footbed, not measured from any device;
# only the arch's height and where along the foot it peaks are measured from the scan
DESIGN_CUP_WALL_MM = 18.0   # the heel cup rises from the heel's middle to its full depth at the edge over this width,
DESIGN_CUP_TO = (0.18, 0.24)  # full depth back to this share of the foot's length, gone by this one: the heel itself.
                              # Full depth through the whole heel side the review measures (heel_cup_rim, 4-18%):
                              # fading from 16%, the outer rim stood 9.1 mm in the last 2 mm of it, the rest 10.3-12.0
                              # (round 10, 514aa35, same scan as below, generic outline at 280 mm).
                              # Reaching on to 38%, the wall stood 11 mm tall along the outer midfoot, over the
                              # unloaded foot's outer border curling up (52-70 mm from the heel, right sole-up scan
                              # LIDAR_nwb_relaxed_R_20261027-151404-2349); standing, that border spreads onto the floor
DESIGN_CUP_TO_INNER = (0.22, 0.34)  # ...on the outer side; along the inner edge it reaches on into the arch support:
                              # ending at 24% there too, the inner edge dipped to 1.1 mm between the cup and the arch
                              # ridge (52 mm from the heel, same scan), a notch in the rim where the arch begins
DESIGN_ARCH_FROM = 0.12     # the arch support starts this share of the foot's length from the heel...
DESIGN_ARCH_PEAK = (0.33, 0.55)  # ...peaks somewhere in here (where the scan's arch is highest)...
DESIGN_ARCH_ROOM_PCT = 50   # the ridge is no taller than the ceiling leaves room for at this percentile of its top part
DESIGN_ARCH_SIDE = -0.2     # ...and rises across the insole from this far toward the outer side (-1 outer edge,
                            # 0 the middle, +1 the inner edge) to its full height at the inner edge
# Total contact (_contact_weight): over the inner side and the middle of the midfoot the designed top is the scanned
# sole's smooth lower envelope itself, not only the fitted ridge. The ridge alone left the top on average 3.5 mm under
# the scanned sole there (90% of it within 6.1 mm; 25-60% of the length, right sole-up scan
# LIDAR_nwb_relaxed_R_20261027-151404-2349, generic outline at 280 mm, 2026-12-03): the owner found the print "a flat
# slab" beside his first, scan-shaped one. JUDGMENTS where it starts and how far across it reaches
DESIGN_CONTACT_ALONG = (0.10, 0.18)  # fades in between these shares of the foot's length (the heel cup's bowl before)
DESIGN_CONTACT_SIDE = (-0.4, 0.0)    # ...and across the insole between these: full from the middle to the inner edge,
                                     # none on the outer 30% of the width (v -1 to -0.4)
# The arch wall (_arch_wall, InsoleParams.arch_wall). JUDGMENTS: where along the foot, how far out and how thin
ARCH_WALL_ALONG = (0.24, 0.32, 0.58)  # grows in from 24% to 32% of the foot's length (past the heel cup's inner side,
                                      # which ends by 34%), full to 58%, gone by forefoot_full_at (where the ball's
                                      # cap is whole). Until 9 Dec 2026 full to 52% and gone by forefoot_from (62%):
                                      # that left the inner edge band at 54-62% of the length 100% more than 3 mm
                                      # under the sole, where the first print's was about 19%; full to 58%: 23%
                                      # (right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349, 275 mm,
                                      # standard, cloud, 9 Dec 2026), the wall 5.2 mm out at 62%, none by 66%
ARCH_WALL_RISE = 1.0        # its underside rises this many mm per mm out from the edge: 45 degrees, an overhang FDM
                            # prints without supports
ARCH_WALL_MIN_MM = 3.0      # it ends where it would be thinner than this, top to underside straight up (2.1 mm
                            # square to its 45-degree underside)
ARCH_WALL_LEAST_MM = 1.0    # a wall reaching less far than this past the edge is left off (a sliver)
FIRM_ZONE_FROM = 0.22   # the firm zone runs from this share of the foot's length to the ball (forefoot_from): the
                        # arch support's band, its wall included from where it starts (ARCH_WALL_ALONG, 24%). So it
                        # takes in the heel cup's inner side where that runs on into the arch (DESIGN_CUP_TO_INNER, to
                        # 34%): the sheet names that rim as a place to check. A JUDGMENT
FIRM_ABOVE_PCT = 20     # the zone must be firmer than the print around it: the Bambu project's own infill
                        # (bambu.TPU_INSOLE_PROCESS, 20%), or it would be a soft zone the sheet calls firm
ARCH_WALL_PAST_FOOT_MM = 2.0  # it may reach this far past the foot's scanned edge (the foot outline's own margin_mm),
                              # so its rounded rim is beside the arch's border, not under it
ARCH_WALL_THINNEST_MM = 1.0  # past the outline, the wall's top stays at least this far above its underside (only its
                             # rounded rim's corner gets this thin; inside the outline the bed is the bottom and the
                             # base and bevel settings alone set the thickness)
ARCH_WALL_SMOOTH_MM = 6.0   # its reach is smoothed along the foot over this
ARCH_WALL_RIM_MM = 4.0      # the top's corner at its rim is rounded to this radius (edge_roll_mm's)...
ARCH_WALL_BLEND_MM = 6.0    # ...blending from the outline's edge_roll_mm where the wall reaches less than this


def _firm_zone(footprint, in_out, X, Y, x0, length, foot, p, wall=None):
    """Where the insole is printed firmer (InsoleParams.firm_infill_pct): the inner half of the midfoot, from
    FIRM_ZONE_FROM of the foot's length to the ball (forefoot_from), from the outline's middle line out over the
    inner edge, the arch wall included: where the wall (``wall``, its plan past the outline) goes on a little way
    under the start of the ball, the zone takes in that part of the wall alone, not the insole inside the outline
    beside it, so the ball itself isn't printed firmer. Its shape is unchanged; only the slicer fills it denser (a modifier in
    the Bambu project). Why: TPU at the print's own 20% infill gave under the arch: Brandon stood on the
    2026-12-04 print and felt no support at all, though its arch stood 18.4 mm off the table. A commercial arch
    support is a firm shell under a soft cover. -> a Polygon (mm, the insole's own frame), or None."""
    import shapely

    if not p.firm_infill_pct:
        return None
    if not FIRM_ABOVE_PCT < p.firm_infill_pct <= 100:
        raise InsoleError(f"firm_infill_pct {p.firm_infill_pct}: the firm arch zone's infill is above the print's own "
                          f"{FIRM_ABOVE_PCT}% and at most 100% (0 for none)")
    xs = X[0]
    s = (xs - x0) / length
    mids = []
    for j in np.flatnonzero((s >= FIRM_ZONE_FROM) & (s <= p.forefoot_from)):
        col = in_out[:, j]
        if col.any():
            ys_in = Y[col, j]
            mids.append((float(xs[j]), float((ys_in.min() + ys_in.max()) / 2)))
    if len(mids) < 2:
        return None
    sign = 1.0 if foot == "right" else -1.0     # the inner side is the foot's left (+y) for a right foot
    out = sign * 1000.0
    half = shapely.Polygon(mids + [(x, m + out) for x, m in reversed(mids)])
    zone = half.intersection(footprint.buffer(1.0))
    if zone.is_empty:
        return None
    if wall is not None:   # the wall's part past the ball's start (from just behind it, so the two join)
        ff = x0 + p.forefoot_from * length
        ahead = wall.intersection(shapely.box(ff - 1.0, -1e4, 1e4, 1e4))
        if not ahead.is_empty:
            zone = shapely.union(zone, ahead.buffer(0.5))
    if zone.geom_type != "Polygon":
        zone = max(zone.geoms, key=lambda g: g.area)
    return zone.simplify(0.25)


def _soft_min(a, b, k):
    """The smaller of a and b, rounded off where they cross (within k ln 2 below the true minimum, never above it)."""
    return -k * np.logaddexp(-a / k, -b / k)


def _smooth01(t):
    """0 below 0, 1 above 1, an S-curve between (no corner at either end)."""
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _carried(raw, in_sil, seen_sil=None):
    """The sole (``raw``) with the foot's edge carried outward over the floor beyond it (each point past the foot
    takes the nearest seen sole's value), so smoothing doesn't pull the sole down along the foot's edge."""
    from scipy import ndimage

    _, (iy, ix) = ndimage.distance_transform_edt(~(in_sil if seen_sil is None else seen_sil), return_indices=True)
    return raw[iy, ix]


def _ceiling(raw, in_sil, slope=CEILING_SLOPE, heel=None, seen_sil=None):
    """The highest the smoothed or designed top may stand: under the foot, the scanned sole's lower envelope (its
    lowest point within CEILING_SIGMA_MM) smoothed over CEILING_SIGMA_MM, plus SMOOTH_MAY_RAISE_MM. Smoother than the raw sole, so a top held under it stays smooth,
    yet never far above what the scan saw (a few tenths of a mm at a narrow crease).

    ``heel`` (0 to 1, the heel cup's weight): there the ceiling may also rise to the "scan" top itself (the sole
    smoothed over SMOOTH_SIGMA_MM, never more than SMOOTH_MAY_RAISE_MM above the raw sole): the heel's sides
    curve up steeply, and the lower envelope took the low middle of the heel as the ceiling right beside them.

    ``seen_sil``: the foot less the ring of rays that grazed its side (_edge_misses); the sole is read from there
    and carried out over the ring as over the floor beyond the foot, but the ring is still under the foot (the
    ceiling doesn't start rising there)."""
    from scipy import ndimage

    # smoothed with the foot's edge carried outward, not with zeros past it: zeros would pull the sole down along
    # the foot's edge, where the heel and the arch's border curve up
    if not in_sil.any():
        return np.full(raw.shape, np.inf)
    d = ndimage.distance_transform_edt(~in_sil)
    # the lowest sole within CEILING_SIGMA_MM first, then smoothed: smoothing alone spread the foot's steep sides
    # (where the sole curves up at its edge) several mm inward and let the top rise up to 9 mm above the sole
    # there (right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349, generic outline at 280 mm, 2026-11-30)
    out = _carried(raw, in_sil, seen_sil)
    low = ndimage.minimum_filter(out, size=int(round(2 * CEILING_SIGMA_MM / GRID_MM)) | 1)
    c = ndimage.gaussian_filter(low, CEILING_SIGMA_MM / GRID_MM) + SMOOTH_MAY_RAISE_MM
    # and no more than CEILING_OVER_MM above the sole smoothed only as the "scan" top is: where the scan dips
    # narrowly (between the toes, a pit), the wider smoothing above still stood up to 2.9 mm over it (same scan,
    # outer forefoot). A soft minimum, so where the two cross there's no crease
    fine = ndimage.gaussian_filter(out, SMOOTH_SIGMA_MM / GRID_MM) + SMOOTH_MAY_RAISE_MM + CEILING_OVER_MM
    c = _soft_min(c, fine, SOFT_MIN_MM)
    if heel is not None:
        # where the generic outline runs inside the heel's own outline, the cup's rim is under the heel's curved-up
        # side: held to the lower envelope it stood 4.2-5.0 mm at the back-outer corner and as a thin lip at the
        # very back, under seen sole 15.6-18.3 mm high (right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349)
        as_scan = np.minimum(ndimage.gaussian_filter(out, SMOOTH_SIGMA_MM / GRID_MM), out + SMOOTH_MAY_RAISE_MM)
        c = c + heel * np.maximum(as_scan - c, 0.0)
    # past the foot's edge nothing is in the way, but a top let loose there would stand up as a cliff beside a
    # top held down under the foot: it may rise from the foot's edge at up to ``slope`` (mm per mm out; an array
    # for a slope that changes along the insole)
    return c + slope * d * GRID_MM


def _out_to_edge(fill, in_sil, in_out, d_in):
    """Carry the fill out from the foot's edge to the outline's: each point of the insole outside the foot takes
    the fill at the nearest point of the foot, faded to nothing at the outline's edge (an S-curve over the gap
    between the two). Before, the top dropped to the bare base wherever the outline reached past the foot (a flat
    ledge round the foot, and a step where a short scan ended before the insole's front)."""
    from scipy import ndimage

    if in_sil.all() or not in_sil.any():
        return fill
    d_foot, (iy, ix) = ndimage.distance_transform_edt(~in_sil, return_indices=True)
    near = fill[iy, ix]
    e = d_foot * GRID_MM                      # how far outside the foot
    k = _smooth01(d_in / np.maximum(d_in + e, 1e-6))   # 1 at the foot's edge, 0 at the outline's
    return np.where(in_sil, fill, np.where(in_out, near * k, 0.0))


def _smoothed_surface(raw, in_sil, in_out, d_in, cap, seen_sil=None):
    """The "smoothed" top: the scanned sole with its noise taken out (a median over SMOOTHED_MEDIAN_MM, then a
    Gaussian over SMOOTHED_SIGMA_MM), held under _ceiling, capped as before, and carried out to the outline's edge
    (_out_to_edge)."""
    from scipy import ndimage

    _, (iy, ix) = ndimage.distance_transform_edt(~(in_sil if seen_sil is None else seen_sil), return_indices=True)
    out = raw[iy, ix]   # the foot's edge carried outward, so the smoothing doesn't pull the edge down to 0
    med = ndimage.median_filter(out, size=int(round(SMOOTHED_MEDIAN_MM / GRID_MM)) | 1)
    fill = ndimage.gaussian_filter(med, SMOOTHED_SIGMA_MM / GRID_MM)
    fill = np.minimum(np.where(in_sil, fill, 0.0), _ceiling(raw, in_sil, seen_sil=seen_sil))
    fill = np.minimum(np.maximum(fill, 0.0), cap)
    return _out_to_edge(fill, in_sil, in_out, d_in)


def _cup_weight(X, v, x0, length):
    """How much of the heel cup's depth stands at each point along the foot: 1 over the heel, fading to 0 between
    DESIGN_CUP_TO on the outer half and DESIGN_CUP_TO_INNER toward the inner edge (v from _across), so along the
    inner edge the cup hands over to the arch support instead of dipping between them."""
    k = _smooth01(np.nan_to_num(v, nan=-1.0))   # 0 on the outer half and the middle, 1 at the inner edge
    c0 = DESIGN_CUP_TO[0] + (DESIGN_CUP_TO_INNER[0] - DESIGN_CUP_TO[0]) * k
    c1 = DESIGN_CUP_TO[1] + (DESIGN_CUP_TO_INNER[1] - DESIGN_CUP_TO[1]) * k
    return _smooth01((x0 + c1 * length - X) / ((c1 - c0) * length))


def _seen_sole(S, in_sil):
    """1 where the scan saw the sole, 0 where it didn't, smoothed over SMOOTH_SIGMA_MM so the two meet gently.
    Unseen patches under SEEN_SPECK_MM2 are counted as seen: single missed rays among seen sole are the scan's
    speckle, not a gap in it (counted, they pulled the heel cup's rim down to 2.8 mm at the back of the heel, where
    the scan saw the sole, right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349). Off the foot counts as
    seen, so the foot's own edge doesn't read as half unseen."""
    from scipy import ndimage

    return 1.0 - ndimage.gaussian_filter(_unseen_gaps(S, in_sil).astype(float), SMOOTH_SIGMA_MM / GRID_MM)


def _unseen_gaps(S, in_sil):
    """The patches of sole under the foot (``in_sil``) the scan didn't see, less the specks under SEEN_SPECK_MM2."""
    from scipy import ndimage

    unseen = in_sil & (S != 1)
    lab, n = ndimage.label(unseen)
    if n:
        area = ndimage.sum(unseen, lab, index=np.arange(1, n + 1)) * GRID_MM * GRID_MM
        unseen = np.isin(lab, 1 + np.flatnonzero(area >= SEEN_SPECK_MM2))
    return unseen


def _edge_misses(S, in_sil):
    """Cells within EDGE_MISS_MM of the foot's outline where the ray saw no sole: there the ray grazes the foot's
    steep side and misses it (with seen sole within EDGE_MISS_MM too), so the scan's missing sole there is a ring
    round the foot, not a gap in the sole. Left
    as raw 0, that ring was smoothed into the seen sole beside it and held the heel cup's rim down to 4-6 mm where
    the scan saw the sole at 9.6-18 mm 0.5 mm further in (right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349,
    generic outline at 280 mm). The smoothed and designed tops read the sole beside them instead. A wider gap
    reaching the edge stays a gap: its own unseen cells further in are what the ring then reads."""
    from scipy import ndimage

    near_edge = ndimage.distance_transform_edt(in_sil) * GRID_MM <= EDGE_MISS_MM
    near_seen = ndimage.distance_transform_edt(~(in_sil & (S == 1))) * GRID_MM <= EDGE_MISS_MM
    return in_sil & near_edge & near_seen & (S != 1)


def _read_from(S, in_sil):
    """Where the smoothed and designed tops read the sole: under the foot less the ring of rays that grazed its side
    (_edge_misses) and less single missed rays among seen sole (specks under SEEN_SPECK_MM2); each of those reads the
    seen sole beside it. Real gaps stay in, at height 0: unseen sole is never guessed upward."""
    specks = in_sil & (S != 1) & ~_unseen_gaps(S, in_sil)
    return in_sil & ~_edge_misses(S, in_sil) & ~specks


def _heel_hug(S, seen_sil, d_in, X, x0, length):
    """How far the designed heel cup may stand above the scanned heel round its side (mm): HEEL_HUG_MM at the
    outline's edge over the heel (DESIGN_CUP_TO), fading to none HEEL_HUG_BAND_MM in, and only over sole the scan saw.

    Brandon's choice (30 Nov 2026), over widening the heel past the 75.6 mm heel-seat limit: where the generic outline
    runs inside the heel, the cup can only reach 10 mm by hugging the heel's side, as a deep commercial cup does. On the
    right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349 at 280 mm the heel's scanned side stands only 7-9 mm
    at the outline from 30 to 42 mm from the heel, and the cup's rim stood 7.9 mm there. Under the 2.5 mm soft cover
    (BUILDS), which takes up some of it; at 3.0 mm (since 9 Dec 2026) the hug is more than the cover is thick, so the
    sheet's check of the heel's sides for pressure marks matters. Never under the heel's middle, where the foot
    stands."""
    w = _cup_weight(X, np.full(X.shape, -1.0), x0, length) * (1 - _smooth01(d_in / HEEL_HUG_BAND_MM))
    return HEEL_HUG_MM * w * _seen_sole(S, seen_sil)


def _wall_limit(raw, S, seen_sil):
    """The highest the smoothed and designed heel cup wall may stand under the foot: the sole smoothed over
    CEILING_SIGMA_MM, + SMOOTH_MAY_RAISE_MM (the raw sole made the rim ragged; the top's lower-envelope ceiling
    flattened it: 3.9 mm inner, 0.8 outer, right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349), never more
    than SMOOTH_MAY_RAISE_MM above the sole itself, as the "scan" wall (smoothing alone reached up a steep heel side and
    stood the wall over the lower sole beside it: code review, 30 Nov), and only where the scan saw the sole
    (_seen_sole: without it the wall stood 3-7 mm over unseen sole along the heel's outer side, same scan). The sole
    is read from ``seen_sil`` (_read_from), carried outward past the foot's edge."""
    from scipy import ndimage

    _, (iy, ix) = ndimage.distance_transform_edt(~seen_sil, return_indices=True)
    sole = raw[iy, ix]
    flank = ndimage.gaussian_filter(sole, CEILING_SIGMA_MM / GRID_MM) + SMOOTH_MAY_RAISE_MM
    flank = _soft_min(flank, sole + SMOOTH_MAY_RAISE_MM, SOFT_MIN_MM)
    return flank * _seen_sole(S, seen_sil)


def _across(in_out, Y, foot):
    """Where each point lies across the insole at its x: -1 at the outer edge, 0 the middle, +1 the inner edge
    (from the printed outline, column by column of the grid; held at +-1 past the edges). nan beyond its ends."""
    import warnings

    rows = np.where(in_out, Y, np.nan)
    with warnings.catch_warnings():   # columns past the outline's ends have no points: nan, as they should
        warnings.simplefilter("ignore", RuntimeWarning)
        lo, hi = np.nanmin(rows, axis=0), np.nanmax(rows, axis=0)
    half = np.maximum((hi - lo) / 2, 1e-6)
    v = (Y - (lo + hi) / 2) / half
    v = v if foot == "right" else -v    # the inner side is the foot's left (+y) for a right foot
    return np.clip(v, -1.0, 1.0)   # past the edge too (as at the edge), so the edge is sampled smoothly


def _contact_weight(s, v, p, outer=False):
    """Where the designed top follows the scanned sole itself (total contact), 0 to 1: from DESIGN_CONTACT_ALONG on
    along the foot to the ball (fading out as the forefoot's cap comes in, forefoot_from to forefoot_full_at), and
    across the insole from the inner edge out to the middle, fading to none over DESIGN_CONTACT_SIDE (none on the outer
    30% of the insole's width). ``outer``: across the whole width (InsoleParams.contact_outer), for the outer side,
    which _designed_surface holds lower (under the lower envelope, not the scan).

    The outer side was left out at first: a foot scanned sole up, unloaded, holds its outer border curled up off the
    floor (5.6-7.7 mm along the outer midfoot, 20-55% of the length, right sole-up scan
    LIDAR_nwb_relaxed_R_20261027-151404-2349), and standing that border spreads onto the floor. But cut down, the top
    stood 3.5 mm under the foot on average along the outer midfoot (up to 8 mm; same scan, 280 mm, standard,
    4 Dec 2026), and the owner found the print flat but for the arch; his first print, which followed the scan across
    the whole width (0.2 mm there), was the one he found snug. Following the scan is what a first fit does (no
    posting: nothing is built above the scanned sole); standing, the outer border settles onto it as the arch does on
    the inner side, so the break-in's skin check covers the outer border too."""
    along = _smooth01((s - DESIGN_CONTACT_ALONG[0]) / (DESIGN_CONTACT_ALONG[1] - DESIGN_CONTACT_ALONG[0]))
    along = along * (1 - _smooth01((s - p.forefoot_from) / max(p.forefoot_full_at - p.forefoot_from, 1e-6)))
    if outer:   # InsoleParams.contact_outer: across the whole width
        return along
    side = _smooth01((np.nan_to_num(v, nan=-1.0) - DESIGN_CONTACT_SIDE[0]) / (DESIGN_CONTACT_SIDE[1] - DESIGN_CONTACT_SIDE[0]))
    return along * side


def _arch_wall_along(s, p):
    """How much of its reach (0 to 1) the arch wall may have at each share ``s`` of the foot's length: growing in
    over ARCH_WALL_ALONG's first two shares, whole to its third (or the ball's start, forefoot_from, if that comes
    first), then fading out under the start of the ball and gone where the ball's cap is whole (forefoot_full_at)."""
    a0, a1, b0 = ARCH_WALL_ALONG
    b0 = min(b0, p.forefoot_from)
    return _smooth01((s - a0) / (a1 - a0)) * (1 - _smooth01((s - b0) / max(p.forefoot_full_at - b0, 1e-6)))


FOREFOOT_SIDES_EDGE_MM = 20.0     # the report's "sides": within this of the outline's edge (the ball's middle further in)
FOREFOOT_SIDES_TO = (0.80, 0.88)   # the forefoot's sides are followed to this share of the foot's length, gone by
                                   # the second: the ball (look.ZONES, 62-80%), not the toes, where the shoe is lowest


def _forefoot_sides_weight(s, p):
    """Where the designed top follows the forefoot's sides (InsoleParams.forefoot_sides_mm), 0 to 1: coming in as
    total contact over the midfoot goes out (forefoot_from to forefoot_full_at), so the two add to one across the
    ball's back edge, and gone between FOREFOOT_SIDES_TO, before the toes. Across the whole width: the middle of the
    ball lies on the floor, so following it there leaves it at the base."""
    come = _smooth01((s - p.forefoot_from) / max(p.forefoot_full_at - p.forefoot_from, 1e-6))
    go = 1 - _smooth01((s - FOREFOOT_SIDES_TO[0]) / (FOREFOOT_SIDES_TO[1] - FOREFOOT_SIDES_TO[0]))
    return come * go


def _arch_wall(outline, in_out, in_sil, top, X, Y, x0, length, foot, p):
    """The arch wall: along the inner side of the midfoot, the insole goes on past the outline's edge, leaning out
    up the inside of the shoe, its top the designed top there (the scanned underside of the arch less the relief,
    never above it) and its underside rising ARCH_WALL_RISE mm per mm out from the edge (45 degrees: it prints
    without supports and lies along the curve where a shoe's footbed meets its upper). It reaches out as far as it
    stays at least ARCH_WALL_MIN_MM thick (measured straight up) over the foot and up to ARCH_WALL_PAST_FOOT_MM past
    its scanned edge (so the rim's rounding is beside the arch's border, not under it), at most p.arch_wall_reach_mm,
    along ARCH_WALL_ALONG.

    Why: a shoe's outline is narrower than the foot under the arch. On a flat foot the arch's border hangs past the
    outline's inner edge, so a top held to the outline can only reach the arch as high as the sole stands at that
    edge: 9-12 mm off the table on the right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349 at 280 mm, where
    the foot's own outline reached 15 mm further in and its scan top stood 19.7 mm (the owner's first print, the
    one he found snug). Commercial arch supports are published at 14-36 mm off the table (docs/insole.md, "The
    arch": figures from the makers and a review site, not our runs): their arch side, too, rises up the inside of
    the shoe above the footbed's edge. The bottom on the bed stays the outline,
    so the insole still drops into the shoe; only the wall leans out over it.

    ``top``: the top's height off the table at each grid point without the edge's bevel or rounding (base + fill).
    Returns None (no wall: nothing of the foot past the inner edge there, or it would be too thin) or a dict: the
    wall's plan shape (``polygon``, outside the outline but for a 0.5 mm overlap), and along the grid's x the
    inner edge's y (``edge``), how far out the wall reaches (``reach``, mm in y) and the outline's middle line
    (``middle``), from which ``attached`` says where the inner edge carries the wall (no bevel or rounding there)."""
    import shapely
    from scipy import ndimage

    xs = X[0]
    sign = 1.0 if foot == "right" else -1.0     # the inner side is the foot's left (+y) for a right foot
    s = (xs - x0) / length
    allowed = p.arch_wall_reach_mm * _arch_wall_along(s, p)
    e = np.where(in_out, 0.0, shapely.distance(outline, shapely.points(X, Y)))   # how far outside the outline
    thick = top - ARCH_WALL_RISE * e
    past_foot = ndimage.distance_transform_edt(~in_sil) * GRID_MM   # how far past the foot's scanned edge
    edge, middle, reach = np.full(len(xs), np.nan), np.full(len(xs), np.nan), np.zeros(len(xs))
    for j in range(len(xs)):
        col = in_out[:, j]
        if not col.any():
            continue
        ys_in = Y[col, j]
        middle[j] = (ys_in.min() + ys_in.max()) / 2
        edge[j] = ys_in.max() if sign > 0 else ys_in.min()
        if allowed[j] <= 0:
            continue
        past = np.flatnonzero(sign * (Y[:, j] - edge[j]) > 0)   # past the inner edge, outward in order
        past = past if sign > 0 else past[::-1]
        if not len(past) or not in_sil[past[0], j]:   # the foot doesn't reach past the edge here: no wall
            continue
        for i in past:
            if (past_foot[i, j] > ARCH_WALL_PAST_FOOT_MM or thick[i, j] < ARCH_WALL_MIN_MM
                    or abs(Y[i, j] - edge[j]) > allowed[j]):
                break
            reach[j] = abs(Y[i, j] - edge[j])
    # smoothed along the foot, never further out than it was found to stay thick enough (a minimum first, so the
    # smoothing doesn't carry a long reach on into a short one)
    k = max(int(round(ARCH_WALL_SMOOTH_MM / GRID_MM)), 1)
    smooth = ndimage.gaussian_filter1d(ndimage.minimum_filter1d(reach, size=3 * k + 1), k / 2.0)
    reach = np.where(smooth >= ARCH_WALL_LEAST_MM, np.minimum(smooth, reach), 0.0)
    js = np.flatnonzero(reach > 0)
    if not len(js):
        return None
    # one wall: the longest run of columns that carry one
    runs = np.split(js, np.flatnonzero(np.diff(js) > 1) + 1)
    js = max(runs, key=len)
    keep = np.zeros(len(xs), bool)
    keep[js] = True
    reach = np.where(keep, reach, 0.0)
    inner = [(xs[j], edge[j] - sign * 0.5) for j in js]
    outer = [(xs[j], edge[j] + sign * reach[j]) for j in js[::-1]]
    poly = shapely.Polygon(inner + outer).buffer(0)
    if poly.geom_type != "Polygon":
        poly = max(poly.geoms, key=lambda g: g.area)
    ok = np.isfinite(middle)
    return dict(polygon=poly, xs=xs, edge=np.interp(xs, xs[ok], edge[ok]), reach=reach,
                middle=np.interp(xs, xs[ok], middle[ok]), sign=sign)


def _wall_weight(wall, Xa, Ya):
    """0 to 1: how much the insole's edge on the inner half at (Xa, Ya) is the arch wall's rim (_arch_wall) rather than
    the outline's edge: 1 where the wall reaches ARCH_WALL_BLEND_MM or more past the outline, fading with its reach
    to none where it ends. There the edge is not bevelled, and its corner is rounded to ARCH_WALL_RIM_MM instead of
    edge_roll_mm (steps 5, 5b): the wall's top goes on smoothly from the insole's, and where it ends the edge
    turns back into the outline's edge as smoothly. The outer half is the outline's edge everywhere (the middle,
    where the two halves meet, is far from either edge)."""
    if wall is None:
        return np.zeros(np.shape(Xa))
    r = np.interp(Xa, wall["xs"], wall["reach"], left=0.0, right=0.0)
    mid = np.interp(Xa, wall["xs"], wall["middle"])
    return _smooth01(r / ARCH_WALL_BLEND_MM) * (wall["sign"] * (Ya - mid) > 0)


def _designed_surface(raw, fill, in_sil, in_out, d_in, X, Y, x0, length, foot, p, seen_sil=None, hug=None):
    """The "designed" top: a standard footbed shape, not the scan's surface. Three smooth parts:

    - the heel cup: a bowl over the whole heel, flat in the middle and rising to the cup's full depth
      (heel_cup_depth_mm) at the outline's edge over DESIGN_CUP_WALL_MM, faded out along the foot over
      DESIGN_CUP_TO, later along the inner edge (_cup_weight; the heel cup wall beside the heel, from build()
      step 4, still stands as with the others);
    - the arch support: a ridge along the inner side, rising across the insole from DESIGN_ARCH_SIDE to the inner
      edge, and along it from DESIGN_ARCH_FROM to the ball (forefoot_from) as a smooth hump. Its peak is put
      where the scan's arch is highest (within DESIGN_ARCH_PEAK) and its height is the best fit of that shape to
      the scanned fill under the foot (least squares), capped at max_arch_fill_mm;
    - total contact (_contact_weight): over the inner side and the middle of the midfoot, the scanned sole itself
      (less the relief, smoothed as the "scan" top is: steep as the arch's inner border rises), wherever it stands
      above the ridge, so the top lies close under the whole arch and not only along the ridge (capped at
      max_arch_fill_mm too); with contact_outer (the default) over the outer side as well, held there under the
      lower envelope (it does not climb the foot's steep outer side) and carried flat to the outline's edge.

    With forefoot_sides_mm (the default) the ball's sides are followed too (_forefoot_sides_weight), its middle and
    the toes left flat; without it the forefoot and toes are flat. Under the foot it is held under _ceiling (never above the scanned sole's
    smoothed height), so it can only be lower than the foot, never pushing into it. Returns (fill, what was
    measured)."""
    s = (X - x0) / length                          # share of the foot's length from its heel
    v = _across(in_out, Y, foot)
    w_heel = _cup_weight(X, v, x0, length)
    cup = p.heel_cup_depth_mm * (1 - _smooth01(d_in / DESIGN_CUP_WALL_MM)) * w_heel

    side = _smooth01((np.nan_to_num(v, nan=-1.0) - DESIGN_ARCH_SIDE) / (1.0 - DESIGN_ARCH_SIDE))
    # where the scan's arch is highest along the foot: the inner half's mean fill, column by column
    band = in_sil & in_out & (np.nan_to_num(v, nan=-1.0) > 0.3)
    import warnings

    prof = np.where(band, fill, np.nan)
    with warnings.catch_warnings():   # columns with none of the inner half under the foot: nan, skipped below
        warnings.simplefilter("ignore", RuntimeWarning)
        along = np.nanmean(prof, axis=0)
    ss = s[0]
    ok = np.isfinite(along) & (ss >= DESIGN_ARCH_PEAK[0]) & (ss <= DESIGN_ARCH_PEAK[1])
    peak = float(ss[ok][np.argmax(along[ok])]) if ok.any() else float(np.mean(DESIGN_ARCH_PEAK))
    a0, a1 = DESIGN_ARCH_FROM, p.forefoot_from
    hump = np.where(s <= peak, 0.5 - 0.5 * np.cos(np.pi * np.clip((s - a0) / (peak - a0), 0, 1)),
                    0.5 + 0.5 * np.cos(np.pi * np.clip((s - peak) / (a1 - peak), 0, 1)))
    shape = hump * side
    fit = in_sil & in_out & (shape > 0.2)
    height = float(np.sum(shape[fit] * fill[fit]) / np.sum(shape[fit] ** 2)) if fit.any() else 0.0
    fitted = height
    slope = CEILING_SLOPE + (CEILING_SLOPE_HEEL - CEILING_SLOPE) * w_heel
    # the heel proper only (DESIGN_CUP_TO on both sides): the arch's room is measured under the lower envelope
    heel_w = _cup_weight(X, np.full(X.shape, -1.0), x0, length)
    ceiling = _ceiling(raw, in_sil, slope, heel=heel_w, seen_sil=seen_sil)
    room_ceiling = ceiling
    # under the arch's total contact the ceiling is the scan itself, as round the heel's sides (_ceiling's ``heel``):
    # the lower envelope over CEILING_SIGMA_MM sits below a sole that rises steeply, and the arch's inner border
    # rises about 1 mm per mm. Held to it, the top stood 2.2-3.5 mm under the foot 6-12 mm in from the foot's inner
    # edge at 35-50% of its length (1 mm of it the relief); held to the scan, 1.2-1.3 mm, as close as the owner's
    # first print (1.0-1.5 mm there; right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349, 280 mm, standard,
    # 2026-12-04). Never more than SMOOTH_MAY_RAISE_MM above the scanned sole less the relief, as the "scan" top.
    # Only total contact is held under it (below); the ridge and the cup stay under the lower envelope
    contact_w = _contact_weight(s, v, p)
    close = _ceiling(raw, in_sil, slope, heel=np.maximum(heel_w, contact_w), seen_sil=seen_sil)
    if hug is not None:   # round the heel's side the cup may stand above the scanned heel (_heel_hug)
        ceiling = ceiling + hug
    # no higher than the scan leaves room for over most of the ridge: held under the ceiling as it was, the fitted
    # ridge was cut into a flat-topped plateau with a visible edge (fitted 11.5 mm, printed 9.5, same scan)
    top_part = in_sil & in_out & (shape > 0.5)
    room = float(np.percentile(room_ceiling[top_part] / shape[top_part], DESIGN_ARCH_ROOM_PCT)) if top_part.any() else 0.0
    height = float(np.clip(min(height, room), 0.0, p.max_arch_fill_mm))
    top = np.maximum(cup, height * shape)
    # total contact under the arch, across the inner side and the middle of the midfoot: the scanned sole less the
    # relief, smoothed as the "scan" top (never higher than that, nor than the ceiling just above), so it keeps the
    # whole relief on flat sole and on steep alike. Outside the outline only (where the arch wall can be), carried
    # on flat ARCH_WALL_PAST_FOOT_MM past the foot's edge, where the wall's rim is rounded off; inside the outline
    # there is nothing to carry it to, as before
    from scipy import ndimage

    if in_sil.any():
        scan = ndimage.gaussian_filter(_carried(raw, in_sil, seen_sil), SMOOTH_SIGMA_MM / GRID_MM)
        contact = np.clip(np.minimum(close, scan), 0.0, p.max_arch_fill_mm)
        out_d, (iy, ix) = ndimage.distance_transform_edt(~in_sil, return_indices=True)
        beside = ~in_out & (out_d * GRID_MM <= ARCH_WALL_PAST_FOOT_MM)
        contact = np.where(in_sil, contact, np.where(beside, contact[iy, ix], 0.0))
    else:
        contact = np.zeros(raw.shape)
    # the ridge and the cup held under the ceiling as before, total contact under the scan's own (close)
    # the outer side follows the scan too (_contact_weight with outer=True; contact_outer), but under the lower
    # envelope: held only to the scan, it climbed the foot's steep outer side to a 13-15 mm lip at the
    # foot's edge, and with the "scan" top's own edge a 6 mm step down to a groove before the outline's (right sole-up
    # scan LIDAR_nwb_relaxed_R_20261027-151404-2349, 280 mm, standard, 4 Dec 2026). Under the lower envelope and
    # carried flat to the outline: 0.4-0.7 mm under the foot along the outer midfoot on average (3.5 mm without)
    # The outer term weighs (1 - the inner term's share across) and is added to the inner one, a blend across the
    # middle (taken as the larger of the two, at a quarter of the way out from the middle both weighed half: a trough
    # at half the height; Codex review). Where the inner term is whole the sum is the inner term alone, under the same
    # ceiling (heel weight max(heel_w, contact_w) = along there), so the inner side is exactly as without it. Its lower
    # envelope is built without the heel's weight (round the heel's sides that is the scan itself, steep)
    if p.contact_outer:
        along = _contact_weight(s, v, p, outer=True)
        outer_w = along - contact_w                      # along * (1 - the inner term's share across)
        lower = _ceiling(raw, in_sil, slope, seen_sil=seen_sil)
        held = np.clip(np.minimum(contact, lower), 0.0, p.max_arch_fill_mm)
        if in_sil.any():   # carried on flat past the foot's edge to the outline's (no groove between the two)
            held = np.where(in_sil, held, held[iy, ix])
        close = _ceiling(raw, in_sil, slope, heel=np.maximum(heel_w, along), seen_sil=seen_sil)
        contact_top = contact_w * contact + outer_w * held
    else:
        contact_top = contact_w * contact
    if p.forefoot_sides_mm and in_sil.any():
        ff = _forefoot_sides_weight(s, p)
        # held under the scan's own ceiling there, as total contact under the arch is (the ceiling built with the
        # sides' weight as its heel weight, and the sides worked out under it, not under the lower envelope that
        # ``contact`` was held to under the ball)
        close = _ceiling(raw, in_sil, slope, heel=np.maximum.reduce([heel_w, contact_w + (outer_w if p.contact_outer
                                                                    else 0.0), ff]), seen_sil=seen_sil)
        sides = np.clip(np.minimum(close, scan), 0.0, p.forefoot_sides_mm)
        # carried on flat past the foot's edge to the outline's, as the outer side is
        sides = np.where(in_sil, sides, sides[iy, ix])
        contact_top = contact_top + ff * sides
    top = np.maximum(_soft_min(top, ceiling, SOFT_MIN_MM),   # past the outline too: the edge is sampled across it
                     _soft_min(contact_top, close, SOFT_MIN_MM))
    return np.maximum(top, 0.0), dict(arch_height_mm=round(height, 2), arch_fitted_mm=round(fitted, 2),
                                      arch_room_mm=round(room, 2), arch_peak_share=round(peak, 3))


# ---------------------------------------------------------------------------
# the solid
# ---------------------------------------------------------------------------
def build(foot_mesh, foot: str, params: InsoleParams | None = None) -> Insole:
    """First-fit insole from a foot mesh already in the foot frame (see plantar.run)."""
    import shapely
    import trimesh
    from scipy import ndimage

    p = params or InsoleParams()
    if p.posting_rearfoot_deg or p.posting_forefoot_deg:
        raise InsoleError("a first-fit insole has no posting; posting waits for clinician review")
    if foot not in ("left", "right"):
        raise InsoleError("foot must be 'left' or 'right'")
    if p.surface not in SURFACES:
        raise InsoleError(f"surface must be one of {', '.join(SURFACES)}, not {p.surface!r}")
    m = output_frame(foot_mesh, foot)
    outline_notes: list[str] = []
    sil = silhouette(m, outline_notes)
    x0, y0, x1, y1 = sil.bounds
    length = x1 - x0
    try:  # the foot at the heel cup's height: what the cup holds
        cup_sil = silhouette(m, height=p.heel_cup_depth_mm).intersection(sil)
        if cup_sil.geom_type != "Polygon":
            cup_sil = max(cup_sil.geoms, key=lambda g: g.area)
    except (InsoleError, shapely.errors.GEOSException, ValueError):
        cup_sil = sil

    extended, shoe_fit, outline_from, standing = 0.0, None, "foot", None
    if p.shoe_outline is not None and p.foot_outline:
        raise InsoleError("give the shoe's insole or the foot's own outline, not both")
    if not p.foot_outline:
        # a shoe's outline, placed round the foot (heel against the counter): the shoe's own insole's, or else the
        # generic insole outline. The foot-shaped top inside it is made exactly as with the foot's own outline; the
        # foot never changes the outline's shape (the insole has to go into the shoe)
        from .recon import shoe as shoe_mod

        # against the foot's outline near the floor: what stands on the insole (the heel bulges out above it)
        standing = silhouette(m, height=shoe_mod.FIT_HEIGHT_MM)
        if p.shoe_outline is not None:
            if p.target_length_mm is not None:
                raise InsoleError("give the shoe's insole or a length, not both (the insole's outline sets the length)")
            shape, outline_from = shapely.Polygon(p.shoe_outline), "shoe"
        else:
            # the generic outline, the shoe's length if given, else the foot's plus room for the toes; the foot's
            # length can only choose its size: a long foot gets a big insole, not a long thin one
            sx0, _, sx1, _ = standing.bounds
            room_from = sx1 - sx0 + p.heel_wall_margin_mm  # the outline's heel sits that far behind the foot's
            want = p.target_length_mm if p.target_length_mm is not None else room_from + GENERIC_ROOM_MM
            if want < room_from - 0.5:
                raise InsoleError(f"the shoe's insole ({want:.0f} mm) is shorter than this foot ({room_from:.0f} mm "
                                  f"with the heel cup's wall)")
            shape, outline_from = generic_outline(want), "generic"
        outline, shoe_fit = shoe_mod.fit_to_foot(shape, standing, foot, p.heel_wall_margin_mm)
        outline = outline.simplify(0.2)
    else:
        # outline: margin all round; round the heel, the heel at the cup's height plus the cup wall's margin
        # (higher up, the heel bulges out over the cup), widening straight into the rest over the next 10%
        hx = x0 + p.heel_zone * length
        jx = hx + 0.10 * length
        heel = cup_sil.intersection(shapely.box(x0 - 50, y0 - 50, hx, y1 + 50))
        join = shapely.convex_hull(shapely.union_all([  # straight from the heel's end to the midfoot's
            cup_sil.intersection(shapely.box(hx - 1.0, y0 - 50, hx, y1 + 50)),
            sil.intersection(shapely.box(jx, y0 - 50, jx + 1.0, y1 + 50))]))
        heel = shapely.union_all([heel, join])
        front = sil.intersection(shapely.box(jx, y0 - 50, x1 + 50, y1 + 50))
        outline = heel.buffer(p.heel_wall_margin_mm).union(front.buffer(p.margin_mm))
        outline = outline.buffer(3.0).buffer(-3.0).simplify(0.2)
        if outline.geom_type != "Polygon":
            outline = max(outline.geoms, key=lambda g: g.area)
        if p.target_length_mm is not None:
            outline, extended = _to_length(outline, x0 + 0.7 * length, p.target_length_mm)

    # grid over the outline and the whole foot (a shoe's or the generic outline can be narrower than the foot:
    # the smoothing still sees all of the sole, not a sole cut off at the grid's edge), on whole multiples of the
    # grid step: the sole is sampled at the same points whatever the outline (the foot's own, lengthened, a
    # shoe's or the generic one), so the shape under the foot is exactly the same
    ox0, oy0, ox1, oy1 = shapely.union_all([outline, sil]).bounds
    xs = np.arange(np.floor((ox0 - 1) / GRID_MM), np.ceil((ox1 + 1) / GRID_MM) + 1) * GRID_MM
    ys = np.arange(np.floor((oy0 - 1) / GRID_MM), np.ceil((oy1 + 1) / GRID_MM) + 1) * GRID_MM
    X, Y = np.meshgrid(xs, ys, indexing="xy")
    in_sil = shapely.contains_xy(sil, X, Y)
    in_cup = shapely.contains_xy(cup_sil, X, Y)
    in_out = shapely.contains_xy(outline, X, Y)  # printed: the outline itself

    # 1. the sole, under the foot only
    H, S, Zhit = sole_heights(m, xs, ys, in_sil, with_hit_z=True)
    raw = np.where(in_sil, np.maximum(0.0, np.nan_to_num(H) - p.relief_mm), 0.0)
    smooth = ndimage.gaussian_filter(raw, SMOOTH_SIGMA_MM / GRID_MM)
    fill = np.minimum(smooth, raw + SMOOTH_MAY_RAISE_MM)
    fill[~in_sil] = 0.0

    # 2. safety caps
    w_heel = np.clip((x0 + (p.heel_zone + 0.15) * length - X) / (0.15 * length), 0, 1)  # 1 in the heel, 0 by mid-foot
    cap = np.where(w_heel >= 1, p.heel_cup_depth_mm, p.max_arch_fill_mm)
    clipped = fill > cap + 1e-6
    fill = np.minimum(fill, cap)
    if p.toes_flat_from is not None:
        # toes: they lie flat when standing, whatever the scan caught them doing
        w_toe = np.clip((X - (x0 + p.toes_flat_from * length)) / (0.08 * length), 0, 1)
        fill = fill * (1 - w_toe)

    # 3. the surface's shape (p.surface): as scanned, smoothed and carried out to the edge, or designed
    scanned = fill   # the fill as the "scan" surface has it: what the others are measured against
    # distance in from the outline's edge, exact (0 off the insole). Counted in whole grid steps it went up in 0.5 mm
    # jumps, and the rounded edge (5b), steep right at the edge, came out as a row of jagged facets along the side
    d_in = np.where(in_out, shapely.distance(outline.exterior, shapely.points(X, Y)), 0.0)
    design = None
    # the smoothed and designed tops read the foot as the scan saw it (_read_from). Left in at height 0, one missed ray
    # took the lower envelope down over a 6.5 mm square, a pit 5 mm deep in a flat 10 mm sole (code review, 30 Nov)
    specks = in_sil & (S != 1) & ~_unseen_gaps(S, in_sil)
    seen_sil = _read_from(S, in_sil)
    hug = np.zeros_like(raw)   # how far the designed heel cup stands above the scanned heel's side (_heel_hug)
    if p.surface == "smoothed":
        # not over the ring here: carried over it, the smoothed top rose along the foot's whole edge (a 13.3 mm lump
        # on the outer midfoot, 329 cells steeper than 2 mm per mm, right sole-up scan
        # LIDAR_nwb_relaxed_R_20261027-151404-2349), where the designed top is held flat by its own shape
        fill = _smoothed_surface(raw, in_sil, in_out, d_in, cap, in_sil & ~specks)
    elif p.surface == "designed":
        hug = _heel_hug(S, seen_sil, d_in, X, x0, length)
        fill, design = _designed_surface(raw, fill, in_sil, in_out, d_in, X, Y, x0, length, foot, p, seen_sil, hug=hug)
    if p.surface != "scan":   # the caps' warning is about what is printed: only where this top reaches a cap too
        clipped = clipped & (fill >= cap - 0.05)
        if p.toes_flat_from is not None:
            # the toes laid flat again: the smoothed top is made afresh from the raw sole, and printed 3 mm under toes
            # bent up 30 degrees on a SYNTHETIC foot where the sheet promises none (Codex review, 30 Nov)
            fill = fill * (1 - w_toe)

    # 4. heel cup wall, outside the heel at the cup's height only, and nowhere under the foot higher than
    # the fill itself: never closer than the relief to any sole the scan saw (higher up, the heel's flank
    # can bulge out over the wall), and flat where it saw none (unseen sole is never guessed upward).
    # "smoothed" and "designed": the heel's outline at the cup's height is smoothed first (the scan's noisy flank
    # made the rim ragged), and the wall is held under the same smooth ceiling as their top
    if p.surface != "scan":
        cup_sil = cup_sil.buffer(CUP_SMOOTH_MM).buffer(-2 * CUP_SMOOTH_MM).buffer(CUP_SMOOTH_MM).simplify(0.5)
        if cup_sil.geom_type != "Polygon":
            cup_sil = max(cup_sil.geoms, key=lambda g: g.area)
        in_cup = shapely.contains_xy(cup_sil, X, Y)
    outside = ~in_cup
    if p.surface == "scan":
        d_out = ndimage.distance_transform_edt(outside) * GRID_MM
    else:   # exact, as d_in: in whole grid steps the steep wall came out as a sawtooth along its top
        d_out = np.where(outside, shapely.distance(cup_sil, shapely.points(X, Y)), 0.0)
    ramp = np.clip(d_out / p.heel_wall_ramp_mm, 0, 1)
    ramp = ramp * ramp * (3 - 2 * ramp)  # smoothstep: a rounded rim, no sharp corner
    if p.surface == "scan":
        wall = np.where(outside, p.heel_cup_depth_mm * ramp * w_heel, 0.0)
        wall = np.where(in_sil, np.minimum(wall, raw), wall)
    else:
        # the heel only (DESIGN_CUP_TO, later on the inner side: _cup_weight): reaching on to 45% of the foot as the "scan" wall does, its fading end stood
        # as a short steep step along the outer midfoot edge (6.6 mm per mm, 85 mm from the heel, same scan). Under
        # the foot, no higher than _wall_limit
        w_cup = _cup_weight(X, _across(in_out, Y, foot), x0, length)
        wall = np.where(outside, p.heel_cup_depth_mm * ramp * w_cup, 0.0)
        wall = np.where(in_sil, _soft_min(wall, _wall_limit(raw, S, seen_sil), SOFT_MIN_MM), wall)
        if p.surface == "designed":
            # the designed top's own heel cup (its bowl, rising to the cup's depth at the outline, with _heel_hug)
            # is the wall: drawn from the outline, not from the scanned heel's flank, which moved the wall with each
            # scan (two scans of one left foot, 89df and 2190, differed by up to 10 mm within 20% of the heel: the
            # "Prove insoles come out repeatable" thread, 30 Nov). The SYNTHETIC curved and wide-heeled feet's rims
            # come out the same without it
            wall = np.zeros_like(wall)

    # 5. base, tapering toward the toes, and thinning toward the edge beyond the heel (a bevel):
    # a shoe's footbed curves up into its sides, and a square-edged insole would dig into the curve
    # Steps 5-5c are worked out from x, the distance in from the edge and the top's rise before them (``rise``), so
    # they can be worked out at the solid's own vertices too (step 6): the rounded edge is steepest right at the
    # edge, and read off the 0.5 mm grid it came out as a sawtooth along the insole's side, up to 2 mm high
    # The heel's weight keeps the edge square and full-based where the heel cup stands: 1 back to heel_zone (30%),
    # fading to 0 over the next 15% of the length. The designed top's heel cup ends sooner on its outer side
    # (DESIGN_CUP_TO, 24%), and from 24% to 30% its outer edge stood square and unbevelled with no cup to hold, under a
    # top that follows the outer side (contact_outer): the sheet's Edge row read 13.2 mm there, 58 mm from the heel, on
    # the right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349 at 280 mm (cloud, 4 Dec 2026), while it said
    # the edge was rounded. So on the designed top's outer half the same fade starts where its cup ends instead: the
    # rounding and bevel begin at 24% and are whole by 39% (by 45% before). The inner half (where the cup reaches on
    # to 34%) and the heel cup itself are as before. ``outer_share``: 0 on the middle line and the whole inner half,
    # rising smoothly on the outer half to 0.5 a quarter of the way out from the middle line to the outer edge and to
    # 1 halfway out, 1 from there to the outer edge (at each edge, where its rounding lies, it is exactly 1 or 0)
    outer_share = None
    if p.surface == "designed":
        from scipy.interpolate import RegularGridInterpolator

        o_grid = _smooth01(-2.0 * np.nan_to_num(_across(in_out, Y, foot), nan=0.0))
        outer_share = RegularGridInterpolator((ys, xs), o_grid, bounds_error=False, fill_value=0.0)

    def heel_weight(Xa, Ya):
        start = np.full(np.shape(Xa), p.heel_zone)
        if outer_share is not None:
            o = outer_share(np.c_[np.ravel(Ya), np.ravel(Xa)]).reshape(np.shape(Xa))
            start = start + (min(DESIGN_CUP_TO[1], p.heel_zone) - p.heel_zone) * o
        return np.clip((x0 + (start + 0.15) * length - Xa) / (0.15 * length), 0, 1)

    def base_full(Xa):   # the base's thickness along the foot, tapering to the toes, before any bevel
        t = np.clip((Xa - (x0 + p.taper_from * length)) / ((1 - p.taper_from) * length), 0, 1)
        return p.base_mm + (p.toe_base_mm - p.base_mm) * t

    def base_at(Xa, Ya, d, walled=0.0):
        base = base_full(Xa)
        b = np.clip(d / p.edge_bevel_mm, 0, 1)
        bevel = p.edge_mm + (base - p.edge_mm) * b * b * (3 - 2 * b)
        # the heel keeps its full base under the cup wall, blended into the bevel along the heel's weight (switched
        # over where the weight reached 0, the side stepped 1.8 mm down there, just past the heel); so does the arch
        # wall (_wall_weight: its underside is already off the shoe's footbed, leaning out)
        w = np.maximum(heel_weight(Xa, Ya), walled)
        return np.minimum(base, bevel) + (base - np.minimum(base, bevel)) * w

    # 5c. under the ball of the foot, no lip. A scan of an unloaded foot (sole up, legs flat) sees the ball's edges
    # rounding up off the floor, and where the outline is narrower than the foot those edges become a lip along the
    # insole's side under the ball: on the right-foot sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349, generic
    # outline at 280 mm, 8.6-9.0 mm high at the inner edge from 62% to 70% of the foot's length and 7.1-8.6 mm from
    # 70% to 78% (2026-11-25). Standing, the ball spreads wider and would land on it, by the big toe's joint:
    # SAFETY.md's skin check looks under the met heads. So from forefoot_from the top's rise above the base is
    # drawn down toward forefoot_cap_mm, all of the way by forefoot_full_at (a JUDGMENT: past the arch, before the
    # ball): a smooth blend between the rise as scanned and
    # the rise capped, over about a tenth of the foot's length, so it slopes down gently instead of stepping. Only
    # ever lowered; the arch itself, behind forefoot_from, is untouched. footwear.py's clog reads ``fill``, which
    # this leaves as it was. Defined here, ahead of 4b, because the arch wall (which may reach a little way under the
    # start of the ball) is measured against the capped top
    # The designed top with forefoot_sides_mm (the default since 9 Dec 2026) takes that cap up to forefoot_sides_mm:
    # with the ball flat from 72% on the owner found his prints fit the shoe but didn't help the foot, and the first
    # print, which followed the ball's sides (25% of the ball's 5 mm edge band more than 3 mm under the scanned sole,
    # against 87% flat; right sole-up scan above, 275 mm, the review thread's run, 9 Dec 2026), the one that was snug.
    # The lip is still the risk, so the owner chose a cap at the stock insole's 5.3 mm (review-spec.json's
    # stock_insole_mm): the sheet's "Under the ball" line gives how high the sides stand and where, and the skin check
    # looks along them
    # the 5.3 mm is above the base, as forefoot_cap_mm's 3 mm and the first print's 9 mm the owner chose between are
    # (2.54 mm off the table at the ball's middle, standard build, so 7.8 mm off the table at most): off the table it
    # would be 2.8 mm above the base, under the flat cap, and no different from keeping the ball flat. Raised only
    # along the stretch where the sides are followed (_forefoot_sides_weight): back to forefoot_cap_mm by 88%
    sides_cap = (p.forefoot_cap_mm is not None and p.surface == "designed" and p.forefoot_sides_mm
                 and p.forefoot_sides_mm > p.forefoot_cap_mm)

    def forefoot(rise, Xa=X):
        if p.forefoot_cap_mm is None:
            return rise
        f0, f1 = x0 + p.forefoot_from * length, x0 + p.forefoot_full_at * length
        t = np.clip((Xa - f0) / max(f1 - f0, 1e-6), 0, 1)
        t = t * t * (3 - 2 * t)
        cap = p.forefoot_cap_mm
        if sides_cap:
            cap = cap + (p.forefoot_sides_mm - cap) * _forefoot_sides_weight((Xa - x0) / length, p)
        return rise * (1 - t) + np.minimum(rise, cap) * t

    # 4b. the arch wall ("designed"): past the inner edge along the midfoot, the top goes on up the inside of the shoe
    # over the scanned arch (_arch_wall); the bottom on the bed stays the outline
    arch_wall = None
    if p.surface == "designed" and p.arch_wall:
        # against the top as printed under the start of the ball (5c's cap), so the wall's thickness there is the
        # printed top's, not the uncapped one's (5d would otherwise prop a thinner wall's top up, a lip outward)
        arch_wall = _arch_wall(outline, in_out, in_sil, base_full(X) + forefoot(np.maximum(fill, wall)), X, Y, x0,
                               length, foot, p)
    footprint = outline if arch_wall is None else shapely.union(outline, arch_wall["polygon"])
    if footprint.geom_type != "Polygon":
        footprint = max(footprint.geoms, key=lambda g: g.area)
    # steps 5-5c measure in from the edge of the insole's plan, the arch wall's rim included: where there is no wall
    # it is the outline's edge, as before
    d_fp = d_in if arch_wall is None else np.where(shapely.contains_xy(footprint, X, Y),
                                                   shapely.distance(footprint.exterior, shapely.points(X, Y)), 0.0)
    walled = _wall_weight(arch_wall, X, Y)
    base = base_at(X, Y, d_fp, walled)

    # 5b. the top's corner at the outline, rounded (beyond the heel). Where the outline cuts through the arch fill
    # (a shoe's or the generic outline is narrower than the foot's arch, as on a flat foot), the edge stood as a
    # square wall as tall as the fill there (SYNTHETIC curved_foot at 275 mm: 13.7 mm tall, base included, at the
    # inner midfoot), with a sharp corner on top, right under the arch's border: the place SAFETY.md's skin check
    # looks for pressure marks, and the corner a shoe's upper catches on the way in. So the fill (never the base)
    # is lowered within edge_roll_mm of the edge by a quarter circle of that radius: at the edge by the whole
    # radius, 1 mm in by about a third of it, nothing from the radius in. Only ever lowered, never raised, so the insole still never
    # comes closer than the relief to the sole. The heel zone keeps its cup wall as it is (the radius fades in
    # with the heel's weight), so the cup holds the heel to its full depth
    # Along the arch wall the rim is rounded to ARCH_WALL_RIM_MM instead (_wall_weight blends the two radii)
    def roll_at(Xa, Ya, d, walled=0.0):
        r_roll = p.edge_roll_mm * (1.0 - heel_weight(Xa, Ya)) * (1.0 - walled) + ARCH_WALL_RIM_MM * walled
        k = np.clip(r_roll - d, 0.0, None)  # how far inside the rounded band a point is, from its inner end
        return r_roll - np.sqrt(np.clip(r_roll * r_roll - k * k, 0.0, None))

    roll = roll_at(X, Y, d_fp, walled)
    rise = np.maximum(fill, wall)
    above = np.maximum(rise - roll, 0.0)

    above = forefoot(above)   # 5c (above)
    top = base + above

    # 5d. the arch wall's underside: off the bed past the outline's edge, rising ARCH_WALL_RISE mm per mm out (0 on
    # the outline: the bottom there is the bed). The top stays at least ARCH_WALL_THINNEST_MM above it (_arch_wall ends
    # the wall where it would be thinner than ARCH_WALL_MIN_MM, so this only holds the rounded rim's corner)
    def underside(Xa, Ya):
        return ARCH_WALL_RISE * shapely.distance(outline, shapely.points(Xa, Ya))

    on_wall = np.zeros(X.shape, bool)
    if arch_wall is not None:
        on_wall = shapely.contains_xy(footprint, X, Y) & ~in_out
        top[on_wall] = np.maximum(top[on_wall], underside(X[on_wall], Y[on_wall]) + ARCH_WALL_THINNEST_MM)
    top = np.where(in_out | on_wall, top, np.nan)

    # 6. the solid: extrude the outline (with the arch wall's plan) 1 mm, refine, and lift every vertex: the top
    # ones to the surface, the bottom ones to the bed, or on the arch wall to its underside
    from scipy.interpolate import RegularGridInterpolator
    import manifold3d as m3

    interp = RegularGridInterpolator((ys, xs), rise, bounds_error=False, fill_value=None)
    rings = [np.asarray(footprint.exterior.coords)[:-1]]
    if footprint.exterior.is_ccw is False:
        rings = [r[::-1] for r in rings]
    cs = m3.CrossSection(rings, m3.FillRule.Positive)
    solid = m3.Manifold.extrude(cs, 1.0).refine_to_length(REFINE_MM)

    def lift(v):   # the top at each vertex: the rise read off the grid, steps 5-5d worked out right there
        v = np.array(v, dtype=float, copy=True)
        d = shapely.distance(footprint.exterior, shapely.points(v[:, 0], v[:, 1]))
        w = _wall_weight(arch_wall, v[:, 0], v[:, 1])
        h = base_at(v[:, 0], v[:, 1], d, w) + forefoot(
            np.maximum(interp(np.c_[v[:, 1], v[:, 0]]) - roll_at(v[:, 0], v[:, 1], d, w), 0.0), v[:, 0])
        low = np.zeros(len(v)) if arch_wall is None else underside(v[:, 0], v[:, 1])
        # only on the wall, past the outline (low > 0): elsewhere the requested base and edge stand as they are
        h = np.where(low > 0, np.maximum(h, low + ARCH_WALL_THINNEST_MM), h)
        v[:, 2] = low + v[:, 2] * (h - low)
        return v

    solid = solid.warp_batch(lift)
    mm = solid.to_mesh()
    mesh = trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts), process=True)
    if not mesh.is_watertight or mesh.volume <= 0:
        raise InsoleError("the insole solid came out broken (not closed); please report the scan")

    # report: what the bottom of the foot gave us
    st = S[in_sil]
    seen, contact, holes = (float(np.mean(st == 1)), float(np.mean(st == 0)), float(np.mean(st == -1)))
    # unseen, and what's above is the inside of the foot well off the floor: through an open bottom (a foot
    # standing on the floor) or a hole in the sole (any scan that should show it all; foot_prep warns)
    inside_seen = float(np.mean((st == 0) & (Zhit[in_sil] > HOLE_ABOVE_FLOOR_MM)))
    arch_band = in_sil & (X > x0 + 0.3 * length) & (X < x0 + 0.65 * length)
    arch_seen = float(np.mean(S[arch_band] == 1)) if arch_band.any() else 0.0
    # what's printed: under the foot and inside the outline (where the foot hangs over a shoe's or the generic
    # outline nothing is). Its highest fill is the one the sheet, the studio, the review and the command line give,
    # and the clipped-fill note counts only there. The foot's own peak, printed or not, is kept for which side the
    # arch is on (the plausibility checks): where the outline ends doesn't move the arch
    on = in_sil & in_out
    # the foot's own peak, from the scan's own fill (a designed top's highest point is its heel cup, not the foot's)
    peak = np.unravel_index(np.argmax(np.where(in_sil, scanned, -1)), fill.shape)
    if not on.any():  # fit_to_foot places an outline round the foot: one that misses it is a broken fit
        raise InsoleError("the insole's outline doesn't cover the foot; please report the scan")
    printed = forefoot(np.maximum(fill - roll, 0.0))  # the fill as printed: the rounded edge and the forefoot's cap
    # can lower it
    top_at = np.unravel_index(np.argmax(np.where(on, printed, -1)), fill.shape)
    past_edge = not bool(in_out[peak])  # the foot's own highest point hangs over the outline's edge: not printed
    arch_fill = arch_support(printed, on, X, Y, x0 + p.heel_zone * length, x0 + p.forefoot_from * length,
                             x0, length, outline, foot)
    # the arch as it stands off the table, base and arch wall included, over the foot: the figure commercial insoles
    # are given by (published figures, not our runs: docs/insole.md, "The arch"); arch_fill is the top above the base
    # inside the outline
    # Only on the inner half, and only past the heel cup (whose inner side reaches on to DESIGN_CUP_TO_INNER): the heel
    # cup's rim, or the base's full heel thickness, is not the arch
    if arch_fill is not None:
        inner = _across(in_out, Y, foot) > 0
        from_s = max(p.heel_zone, DESIGN_CUP_TO_INNER[1])
        band = (in_sil & (in_out | on_wall) & inner & (X >= x0 + from_s * length)
                & (X <= x0 + p.forefoot_from * length))
        if band.any():
            at = np.unravel_index(np.argmax(np.where(band, np.nan_to_num(top, nan=-1.0), -1.0)), top.shape)
            arch_fill["off_table_mm"] = round(float(top[at]), 2)
            arch_fill["off_table_at_mm"] = dict(x=round(float(X[at]), 1), y=round(float(Y[at]), 1))
            arch_fill["off_table_from_share"] = round(from_s, 2)
    # the outer side where the designed top follows it (contact_outer): its highest point off the table, base
    # included, from the end of the heel cup's outer side (DESIGN_CUP_TO) to the ball, for the sheet (the heel cup's
    # rim is reported on its own, heel_cup_rim). Up to 13 mm off the bed 55-65 mm from the heel on the right sole-up
    # scan LIDAR_nwb_relaxed_R_20261027-151404-2349 at 280 mm, standard, which the sheet didn't say
    outer_report = None
    if p.surface == "designed" and p.contact_outer:
        # the part only the outer term covers (the inner one is gone by DESIGN_CONTACT_SIDE[0]), to where the outer
        # term has faded out (forefoot_full_at)
        band = (in_out & (_across(in_out, Y, foot) < DESIGN_CONTACT_SIDE[0]) & (X >= x0 + DESIGN_CUP_TO[1] * length)
                & (X <= x0 + p.forefoot_full_at * length))
        if band.any():
            at = np.unravel_index(np.argmax(np.where(band, np.nan_to_num(top, nan=-1.0), -1.0)), top.shape)
            outer_report = dict(off_table_mm=round(float(top[at]), 2), at_mm=round(float(X[at] - x0), 1),
                                y_mm=round(float(Y[at]), 1), from_share=DESIGN_CUP_TO[1])
    # the forefoot's sides followed up under the ball (forefoot_sides_mm): the highest the top stands above the base
    # there, where, and on which side, for the sheet's "Under the ball" line and its skin check
    sides_report = None
    if p.surface == "designed" and p.forefoot_sides_mm:
        # from where the ball's cap is whole (forefoot_full_at): before it the arch's own tail is still blending out
        # (8.5 mm above the base at 62% on the right sole-up scan LIDAR_nwb_relaxed_R_20261027-151404-2349 at 275 mm,
        # with or without the sides), which isn't the ball's sides
        # and along the sides only (within FOREFOOT_SIDES_EDGE_MM of the outline's edge), so the place the sheet sends
        # the skin check to is a side of the ball, not its middle
        band = (in_out & (X >= x0 + p.forefoot_full_at * length) & (X <= x0 + FOREFOOT_SIDES_TO[1] * length)
                & (d_in <= FOREFOOT_SIDES_EDGE_MM))
        if band.any():
            lift = np.where(band, np.nan_to_num(top - base, nan=-1.0), -1.0)
            at = np.unravel_index(np.argmax(lift), lift.shape)
            sides_report = dict(above_base_mm=round(float(lift[at]), 1), off_table_mm=round(float(top[at]), 1),
                                at_mm=round(float(X[at] - x0), 1), y_mm=round(float(Y[at]), 1),
                                side="inner" if _across(in_out, Y, foot)[at] > 0 else "outer",
                                cap_mm=p.forefoot_sides_mm)
    firm = _firm_zone(footprint, in_out, X, Y, x0, length, foot, p,
                      wall=None if arch_wall is None else arch_wall["polygon"])
    firm_report = None if firm is None else dict(
        infill_pct=int(p.firm_infill_pct), from_mm=round(float(firm.bounds[0] - x0), 1),
        to_mm=round(float(firm.bounds[2] - x0), 1),
        polygon=[[round(float(a), 2), round(float(b), 2)] for a, b in np.asarray(firm.exterior.coords)[:-1]])
    wall_report = None
    if arch_wall is not None:
        reached = arch_wall["xs"][arch_wall["reach"] > 0]
        wall_report = dict(reach_mm=round(float(arch_wall["reach"].max()), 1),
                           from_mm=round(float(reached.min() - x0), 1), to_mm=round(float(reached.max() - x0), 1),
                           top_mm=round(float(np.nanmax(np.where(on_wall, top, np.nan))), 1) if on_wall.any() else None,
                           # its rim (the insole's side there): how tall it stands off the table at most
                           rim_mm=_rim_height(mesh, outline, footprint))
    warnings = []
    if arch_seen < 0.05:
        warnings.append("the scan saw almost none of the sole under the arch, so the insole is flat there. "
                        "If the arch isn't actually flat on the floor, scan again with a low lap aimed under the inner arch.")
    if holes > 0.05:
        warnings.append(f"{holes:.0%} of the area under the foot is a hole in the scan (taken as flat).")
    warnings += outline_notes
    if shoe_fit is not None:
        # the generic outline: one outline for both feet, mirrored for a left one (as a saved shoe's). Sized from the
        # foot (no length given), the sheet's and the studio's outline line say so and ask for the shoe's length
        generic = outline_from == "generic"
        warnings += shoe_mod.fit_warnings(shoe_fit, saved=p.shoe_saved or generic, generic=generic)
    if extended:
        warnings.append(f"lengthened to {p.target_length_mm:.0f} mm for the shoe: the flat front was extended by "
                        f"{extended:.0f} mm past the toes; the shape under the heel, arch and ball is unchanged")
    if clipped[on].any():  # on the insole: where the foot hangs over the outline nothing is printed, clipped or not
        warnings.append(f"the fill was clipped by the safety caps over {clipped[on].mean():.1%} of the foot on the insole "
                        f"(arch {p.max_arch_fill_mm} mm, heel {p.heel_cup_depth_mm} mm).")
    ext = mesh.extents
    report = dict(
        foot=foot,
        stack=stack(p),
        length_mm=round(float(ext[0]), 1), width_mm=round(float(ext[1]), 1), height_mm=round(float(ext[2]), 1),
        volume_cm3=round(float(mesh.volume) / 1000, 1),
        triangles=int(len(mesh.faces)),
        sole=dict(seen=round(seen, 3), resting_on_floor=round(contact, 3), holes=round(holes, 3),
                  open_above=round(inside_seen, 3),
                  seen_under_arch=round(arch_seen, 3)),
        max_fill_mm=round(float(printed[top_at]), 2),
        max_fill_at_mm=dict(x=round(float(X[top_at]), 1), y=round(float(Y[top_at]), 1)),
        # under the whole foot, printed or not: where the foot's highest point hangs over the outline's edge, its
        # height there (higher than max_fill_mm: not printed); where it is on the insole, the printed highest fill
        # (the rounded edge and the forefoot's cap may lower the printed top a little, which is no overhang). Where
        # it is says which side the arch is on (foot_prep.plausibility)
        foot_max_fill_mm=round(float(scanned[peak] if past_edge else printed[top_at]), 2),
        foot_max_fill_past_edge=past_edge,
        foot_max_fill_at_mm=dict(x=round(float(X[peak]), 1), y=round(float(Y[peak]), 1)),
        # the arch support as printed: the highest printed fill between the heel zone and the ball (max_fill_mm is
        # the whole insole's, and on a flat foot it is the heel's rounded back, not the arch)
        arch_fill=arch_fill,
        # the insole's side at its tallest beyond the heel (the cup's wall is meant to be tall): how high its edge
        # stands where a shoe's side meets it, after the rounding (5b). With the designed top's outer side
        # (contact_outer) the outer edge is measured from where the heel cup's outer side ends (DESIGN_CUP_TO): the
        # top stands tallest there: 13.2 mm with the base, 58 mm from the back of the heel, on the right sole-up scan
        # LIDAR_nwb_relaxed_R_20261027-151404-2349 at 280 mm, standard (cloud, 4 Dec 2026), where measuring from the
        # heel zone's end alone said 7.0 mm on the inner side. That run was before the outer edge's rounding and bevel
        # started at 24% (step 5): it stood square there then
        edge_beyond_heel=edge_height(
            mesh, outline, x0 + (p.heel_zone + 0.15) * length, foot, footprint,
            outer_from_x=(x0 + DESIGN_CUP_TO[1] * length if p.surface == "designed" and p.contact_outer else None),
            heel_x=x0),
        # the heel cup as printed: how high its rim stands above the base at the back and along each side
        heel_cup_rim_mm=heel_cup_rim(mesh, outline, x0, length, foot, p.base_mm),
        bed_fit=bed_fit_shape(np.asarray(mesh.vertices)[:, :2], p.bed_mm, exclude=p.bed_exclude),
        shoe_fit=shoe_fit,
        lengthened_mm=round(float(extended), 1),  # added to the front to reach the shoe's length (0: none needed)
        # the foot's own heel and toe (x): the base tapers along these, not along the outline (which a shoe's
        # insole, the generic outline or a lengthened front makes longer); the preview tapers the same way
        base_taper_x_mm=[round(float(x0), 2), round(float(x1), 2)],
        # where the outline came from: a shoe's insole, the generic insole outline (both the same for every foot), or
        # this foot's own
        outline_from=outline_from,
        surface=p.surface,
        design=design,   # "designed": the arch height and peak it measured from the scan (None otherwise)
        # the arch wall ("designed"): how far past the outline's inner edge it reaches at most, from where to where
        # along the foot (mm from the back of the heel) and its highest top off the table; None without one. The
        # bottom on the bed is the outline alone (bottom_width_mm); width_mm includes the wall leaning out over it
        arch_wall=wall_report,
        # the firm zone (_firm_zone): its infill, from where to where along the foot (mm from the back of the heel)
        # and its plan (the insole's own frame); the Bambu project prints it at that infill. None: one density
        firm_zone=firm_report,
        # the designed top's outer side (contact_outer): its highest point off the table past the heel cup, and where
        # (x and y in the insole's frame: x from the back of the heel, as the Edge row's); None without it
        outer_side=outer_report,
        # the forefoot's sides under the ball (forefoot_sides_mm): the highest above the base, where; None without
        forefoot_sides=sides_report,
        bottom_width_mm=round(float(outline.bounds[3] - outline.bounds[1]), 1),
        shoe_name=p.shoe_name if outline_from == "shoe" else None,
        warnings=warnings,
        frame="mm; x forward from the back of the heel, y toward the foot's left, z up; bottom at z = 0",
    )
    return Insole(mesh=mesh, foot=foot, params=p, report=report, sole=m,
                  surface=dict(xs=xs, ys=ys, fill=fill, under_foot=in_sil, foot_outline=sil, heel_weight=w_heel[0],
                               outline=outline, standing=standing, scanned=scanned,
                               footprint=footprint,  # the outline and the arch wall's plan (the outline without one)
                               top=top,              # the top off the table, base included (nan off the insole)
                               on_wall=on_wall,      # the arch wall: on the insole, outside the outline
                               seen_sole=seen_sil,   # under the foot less the ring of rays that grazed its side
                               sole=raw,             # the scanned sole less the relief (0 where unseen)
                               hug=hug,              # the designed heel cup's allowance above the heel's side
                               rise=np.where(in_out, above, np.nan)))  # the top above the base, as printed


def heel_cup_rim(mesh, outline, x0: float, length: float, foot: str, base_mm: float) -> dict | None:
    """How high the heel cup's rim stands above the base as printed, in mm: at the back (the highest point of the
    side within 3% of the length of the outline's back end) and along each side of the heel, from 4% to 18% of the
    foot's ``length`` from its heel ``x0``: the lowest of the side's highest points, 2 mm slice by slice (the weakest
    place along the cup's wall). The cup's wall only stands where the outline leaves room for it outside the heel
    (a shoe's or the generic outline can be as narrow as the heel), and inside it the scanned heel's own rounded
    underside forms the cup: this says what that adds up to, rather than the depth asked for. None for a side the
    outline has no edge on there."""
    import shapely

    V = np.asarray(mesh.vertices)
    E = V[shapely.distance(outline.exterior, shapely.points(V[:, :2])) < 0.05]
    if not len(E):
        return None
    sides: dict[str, list[float]] = {"inner": [], "outer": []}
    for a in np.arange(x0 + 0.04 * length, x0 + 0.18 * length, 2.0):
        b = E[(E[:, 0] >= a) & (E[:, 0] < a + 2.0)]
        if len(b) < 4:
            continue
        left = b[:, 1] > _middle_at(outline, a + 1.0, (b[:, 1].min() + b[:, 1].max()) / 2)  # the foot's left half
        for side, sel in (("inner", left == (foot == "right")), ("outer", left != (foot == "right"))):
            if sel.any():
                sides[side].append(float(b[sel][:, 2].max()))
    back = E[E[:, 0] < E[:, 0].min() + 0.03 * length]

    def above(z):
        return None if z is None else round(max(z - base_mm, 0.0), 1)

    return dict(inner=above(min(sides["inner"]) if sides["inner"] else None),
                back=above(float(back[:, 2].max()) if len(back) else None),
                outer=above(min(sides["outer"]) if sides["outer"] else None))


def edge_height(mesh, outline, from_x: float, foot: str, footprint=None, outer_from_x: float | None = None,
                heel_x: float = 0.0) -> dict | None:
    """How tall the insole's side stands at the outline, forward of ``from_x`` (mm, from the bed: the base
    included, as a shoe's side meets it): the highest point of the side wall there (its vertices lie on the
    outline: the solid is the outline extruded and lifted, never moved sideways), where it is, and whether that's
    on the inner (arch) or outer side of the outline's middle line at that point (the output frame's y is toward
    the foot's left: the inner side is +y for a right foot, -y for a left). None if the outline has no edge forward of ``from_x``.
    ``footprint`` (the outline with the arch wall's plan): only where the outline's edge is the insole's side, not
    where the arch wall goes on from it (the wall's rim is reported with the wall).
    ``outer_from_x``: the outer side's edge is taken from there instead (the inner side's still from ``from_x``):
    where the heel cup's outer side ends earlier than its inner side, and the top beyond it stands high. The result
    says where each side was measured from (``from_mm``, inner and outer) and where the tallest point is
    (``at_mm``), both in mm forward of ``heel_x`` (the back of the foot's heel, as the sheet's other rows); ``x``
    and ``y`` are the tallest point's place on the bed."""
    import shapely

    V = np.asarray(mesh.vertices)
    on_edge = shapely.distance(outline.exterior, shapely.points(V[:, :2])) < 0.05
    if footprint is not None:   # the outline's edge where it is the insole's side: not where the arch wall goes on
        on_edge &= shapely.distance(footprint.exterior, shapely.points(V[:, :2])) < 0.05
    start = from_x if outer_from_x is None else min(from_x, outer_from_x)
    E = V[on_edge & (V[:, 0] >= start)]
    if not len(E):
        return None
    _, y0, _, y1 = outline.bounds
    mids = {}

    def inner(x, y):   # which side of the outline's middle line (the middle found once per x along the outline)
        k = round(x, 2)
        if k not in mids:
            mids[k] = _middle_at(outline, x, (y0 + y1) / 2)
        return (y > mids[k]) == (foot == "right")

    if outer_from_x is not None:   # each side from its own start
        keep = np.array([x >= (from_x if inner(x, y) else outer_from_x) for x, y in E[:, :2]], dtype=bool)
        E = E[keep]
        if not len(E):
            return None
    i = int(np.argmax(E[:, 2]))
    x, y, z = (float(v) for v in E[i])
    side = "inner" if inner(x, y) else "outer"
    return dict(max_mm=round(z, 1), x=round(x, 1), y=round(y, 1), side=side, at_mm=round(x - heel_x, 1),
                from_mm=dict(inner=round(from_x - heel_x, 1),
                             outer=round((from_x if outer_from_x is None else outer_from_x) - heel_x, 1)))


def _rim_height(mesh, outline, footprint) -> float | None:
    """How tall the arch wall's rim stands off the table at most (mm): the solid's side where it is the wall's, not
    the outline's edge."""
    import shapely

    V = np.asarray(mesh.vertices)
    P = shapely.points(V[:, :2])
    rim = (shapely.distance(footprint.exterior, P) < 0.05) & (shapely.distance(outline.exterior, P) > 0.05)
    return round(float(V[rim, 2].max()), 1) if rim.any() else None


def arch_support(printed, on, X, Y, from_x: float, to_x: float, x0: float, length: float, outline, foot: str):
    """The arch support as printed: the highest printed fill (mm above the base) on the insole and under the foot
    between ``from_x`` and ``to_x`` (the end of the heel zone and the start of the ball's cap: the midfoot, where the
    arch is), where it is (mm, and as a share of the foot's length from its heel), and on which side of the
    outline's middle line. Only the inner half: the arch is on the inner side, and a top that follows the scan across
    the whole width (InsoleParams.contact_outer, the "scan" top) can stand higher at the outer edge, where the
    unloaded foot's outer border curls up (10.3 mm above the base at 31% on the right sole-up scan
    LIDAR_nwb_relaxed_R_20261027-151404-2349, 280 mm), which is not the arch support. None if no part of the
    insole's inner half lies under the foot there."""
    band = on & (X >= from_x) & (X <= to_x)
    _, y0, _, y1 = outline.bounds
    for j in np.flatnonzero(band.any(axis=0)):   # the outer half of each column out of the band
        mid = _middle_at(outline, float(X[0, j]), (y0 + y1) / 2)
        band[:, j] &= (Y[:, j] > mid) == (foot == "right")
    if not band.any():
        return None
    at = np.unravel_index(np.argmax(np.where(band, printed, -1.0)), printed.shape)
    x, y = float(X[at]), float(Y[at])
    _, y0, _, y1 = outline.bounds
    mid = _middle_at(outline, x, (y0 + y1) / 2)
    return dict(max_mm=round(float(printed[at]), 2), x=round(x, 1), y=round(y, 1),
                share=round((x - x0) / length, 2), side="inner" if (y > mid) == (foot == "right") else "outer")


def _middle_at(outline, x: float, fallback: float) -> float:
    """The outline's middle line at ``x``: halfway between its two sides there (from the polygon itself, so a point
    near the rounded toe or heel end, where the vertices nearby lie on one side only, still gets the right side).
    ``fallback`` if a line across at ``x`` misses the outline."""
    import shapely

    _, y0, _, y1 = outline.bounds
    cut = outline.intersection(shapely.LineString([(x, y0 - 1.0), (x, y1 + 1.0)]))
    if cut.is_empty:
        return fallback
    _, cy0, _, cy1 = cut.bounds
    return (cy0 + cy1) / 2


def bed_fit_shape(xy, bed: float, clearance: float = 3.0, exclude=None) -> dict:
    """Does this footprint (points, mm) fit a square bed, and turned how? The answer the plain 3MF is placed
    by (``place_on_bed``, the same search with the same no-print corner), so what the report, the studio and
    the review packet say is where the file lies when the slicer opens it.

    The insole's own outline, not a rectangle round it: a foot's rounded heel
    and toes leave the bed's corners free, so a longer insole fits along the
    diagonal than a rectangle of the same length would. Straight whenever it
    fits (easiest to check by eye), else the turn that leaves the most room.
    ``exclude``: the printer's no-print area (points, mm; default the X1/P1
    corner, ``()`` for none). ``margin_mm``: the room left past ``clearance``
    at the closest point (an edge or the no-print area); ``short_by_mm``: how
    far short of ``clearance`` the closest point is. Both are measured at that
    one point: a footprint centred between two edges has the same gap at each
    end, so an insole 20 mm too long for the bed is short by about 10 mm at
    each end, not 20. ``shift_mm``: where
    write_3mf moves it after turning, so it needn't search again.
    """
    exclude = BAMBU_NO_PRINT_CORNER if exclude is None else exclude
    at = place_on_bed(xy, (0.0, 0.0), (bed, bed), exclude, clearance)
    deg, margin = at["angle_deg"], at["room_mm"] - clearance
    out = dict(angle_deg=deg, shift_mm=[round(v, 4) for v in at["shift"]], bed_mm=bed,
               exclude=[list(map(float, p)) for p in exclude])
    if margin < 0:
        return dict(fits=False, how="too long for this bed", short_by_mm=round(-margin, 1), **out)
    return dict(fits=True, how="straight" if deg == 0.0 else f"turned {deg:g} degrees", margin_mm=round(margin, 1), **out)


def bed_fit(length: float, width: float, bed: float, clearance: float = 3.0) -> dict:
    """Does it fit the bed, lying straight or along the diagonal? Picks whichever leaves more room."""
    usable = bed - 2 * clearance
    straight = usable - max(length, width)
    a = np.radians(45)
    diagonal = usable - (length * np.cos(a) + width * np.sin(a))
    if max(straight, diagonal) < 0:
        return dict(fits=False, how="too long for this bed", bed_mm=bed)
    how = "straight" if straight >= 0 else "diagonal"  # straight whenever it fits: easiest to check by eye
    return dict(fits=True, how=how, spare_mm=round(float(straight if how == "straight" else diagonal), 1), bed_mm=bed)


# ---------------------------------------------------------------------------
# from a scan
# ---------------------------------------------------------------------------
def from_scan(mesh, foot: str, params: InsoleParams | None = None) -> Insole:
    """A scan in the mat frame (mm, z up, the floor at z = 0) -> first-fit insole."""
    run = plantar.run(mesh, foot)
    insole = build(run["foot_mesh"], foot, params)
    s = run["summary"]
    insole.report["scan"] = dict(
        frame=s["method"], provisional=s["provisional"], notes=s["notes"],
        footprint_length_mm=s["footprint_length_mm"], footprint_width_mm=s["footprint_width_mm"],
        highest_medial_point=s["highest_medial_point"],
    )
    return insole


def mirrored(insole: Insole) -> Insole:
    """The same insole for the other foot: its mirror image (y -> -y), for a matched pair from one foot's scan when
    the other foot's scans can't be used. NOT made from the other foot's scan, and its sheet and warnings say so
    first: two feet are not mirror images (their arches differ), so the other foot's own scan replaces it as soon
    as there is a good one. The outline is the same shape mirrored, as a shoe's left and right insoles are."""
    import copy

    import shapely.affinity
    import trimesh

    other = "left" if insole.foot == "right" else "right"
    V = np.array(insole.mesh.vertices, dtype=float)
    V[:, 1] *= -1.0
    mesh = trimesh.Trimesh(V, np.asarray(insole.mesh.faces)[:, ::-1], process=True)  # faces turned back outward
    r = copy.deepcopy(insole.report)
    r["foot"] = other
    r["mirrored_from"] = insole.foot
    for k in ("max_fill_at_mm", "foot_max_fill_at_mm", "edge_beyond_heel", "arch_fill"):
        if r.get(k):
            r[k]["y"] = -r[k]["y"]  # the inner side stays the inner side: the edge's "side" is unchanged
    if (r.get("arch_fill") or {}).get("off_table_at_mm"):
        r["arch_fill"]["off_table_at_mm"]["y"] = -r["arch_fill"]["off_table_at_mm"]["y"]
    if r.get("outer_side"):   # the outer side's highest point: still the outer side, on the other y
        r["outer_side"]["y_mm"] = -r["outer_side"]["y_mm"]
    if r.get("forefoot_sides"):   # likewise the forefoot's sides' highest point
        r["forefoot_sides"]["y_mm"] = -r["forefoot_sides"]["y_mm"]
    if r.get("firm_zone"):   # its plan, mirrored
        r["firm_zone"]["polygon"] = [[x, -y] for x, y in r["firm_zone"]["polygon"]]
    if r.get("shoe_fit"):  # the outline, placed as the source's mirrored: turned and slid the other way
        from .recon import shoe as shoe_mod

        f = r["shoe_fit"]
        generic = r.get("outline_from") == "generic"
        saved = insole.params.shoe_saved or generic
        before = shoe_mod.fit_warnings(f, saved=saved, generic=generic)
        f["mirrored"] = not f["mirrored"]
        f["turned_deg"], f["slid_mm"] = -f["turned_deg"], -f["slid_mm"]
        # the fit's own warnings, said again for the flipped fit (whether the outline had to be mirrored is the
        # other way round for the other foot), in the place the source's stood
        after = shoe_mod.fit_warnings(f, saved=saved, generic=generic)
        at = next((j for j, w in enumerate(r["warnings"]) if w in before), len(r["warnings"]))
        kept = [w for w in r["warnings"] if w not in before]
        r["warnings"] = kept[:at] + after + kept[at:]
    r["bed_fit"] = bed_fit_shape(V[:, :2], insole.params.bed_mm, exclude=insole.params.bed_exclude)
    r["warnings"] = [f"this {other} insole is the {insole.foot} insole's mirror image: its arch fill and heel cup are the "
                     f"{insole.foot} foot's, not made from a scan of the {other} foot. Two feet differ; make it again "
                     f"from the {other} foot's own scan before relying on it."] + r["warnings"]

    def flip(geom):
        return None if geom is None else shapely.affinity.scale(geom, 1.0, -1.0, origin=(0.0, 0.0))

    surface = None
    if insole.surface is not None:
        surface = dict(insole.surface)
        surface["ys"] = -np.asarray(insole.surface["ys"])[::-1]
        for k in ("fill", "under_foot", "rise", "scanned", "seen_sole", "sole", "hug", "top", "on_wall"):
            if k in surface:
                surface[k] = np.asarray(surface[k])[::-1, :]
        for k in ("foot_outline", "outline", "standing", "footprint"):
            if k in surface:
                surface[k] = flip(surface[k])
    sole = None
    if insole.sole is not None:
        sole = insole.sole.copy()
        sole.apply_transform(np.diag([1.0, -1.0, 1.0, 1.0]))  # trimesh re-winds the faces
    return Insole(mesh=mesh, foot=other, params=insole.params, report=r, sole=sole, surface=surface)


# ---------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------
THREEMF_CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"

# The corner of the bed a Bambu X1 or P1 keeps for its nozzle wipe and flow check (``bed_exclude_area`` in its
# printer profile: 0,0 to 18,28 mm, front left). Nothing may be printed there, so the plain 3MF keeps clear of it
# too: Bambu Studio opens that file where it was placed. Other printers have their own (an A1: none), given as
# InsoleParams.bed_exclude.
BAMBU_NO_PRINT_CORNER = InsoleParams.bed_exclude


def _bed_outline(xy, step: float = 0.5) -> np.ndarray:
    """The footprint's convex outline (points, mm), with points every ``step`` mm along it."""
    from scipy.spatial import ConvexHull

    P = np.asarray(xy, float)[:, :2]
    hull = P[ConvexHull(P).vertices]
    pts = []
    for a, b in zip(hull, np.roll(hull, -1, axis=0)):
        n = max(int(np.ceil(np.linalg.norm(b - a) / step)), 1)
        pts.append(a + (b - a) * np.linspace(0, 1, n, endpoint=False)[:, None])
    return np.vstack(pts)


def _no_print_area(points):
    """A printer's no-print area (points, mm) prepared for _room_on_bed, or None for none."""
    import shapely

    P = np.asarray(points, float).reshape(-1, 2) if points is not None and len(points) else None
    if P is None or len(P) < 3:
        return None
    poly = shapely.Polygon(P)
    return dict(poly=poly, edge=poly.exterior, lo=P.min(0), hi=P.max(0), corners=P)


def _inside_convex(outline: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """Which of ``pts`` lie inside the convex outline (its points in order round it)."""
    a, b = outline, np.roll(outline, -1, axis=0)
    cross = ((b - a)[None, :, 0] * (pts[:, None, 1] - a[None, :, 1])
             - (b - a)[None, :, 1] * (pts[:, None, 0] - a[None, :, 0]))
    return np.all(cross >= 0, axis=1) | np.all(cross <= 0, axis=1)


def _room_on_bed(outline: np.ndarray, lo, hi, area) -> float:
    """Smallest gap (mm) from a placed outline to the bed's edge or the no-print area; < 0 = overlaps, by how
    deep the outline reaches into it (so a placement a little into the area ranks above one far into it).

    ``area`` from _no_print_area. Only outline points near the area are measured exactly; an area lying wholly
    inside the outline (one that isn't against the bed's edge) counts as an overlap too."""
    import shapely

    gap = float(min((outline - lo).min(), (hi - outline).min()))
    if area is None:
        return gap
    box = np.maximum(np.maximum(area["lo"] - outline, outline - area["hi"]), 0.0)
    box_d = np.linalg.norm(box, axis=1)  # never more than the distance to the area itself
    near = box_d <= max(gap, 0.0) + 1e-9
    if near.any():
        pts = outline[near]
        x, y = pts[:, 0], pts[:, 1]
        inside = shapely.contains_xy(area["poly"], x, y)
        d = np.where(inside, -shapely.distance(area["edge"], shapely.points(pts)),
                     shapely.distance(area["poly"], shapely.points(pts)))
        gap = min(gap, float(d.min()))
    if _inside_convex(outline, area["corners"]).all():  # the area under the insole, no outline point in it
        depth = float(np.linalg.norm(outline[:, None, :] - area["corners"][None], axis=2).min())
        gap = min(gap, -depth)
    return gap


def place_on_bed(xy, lo, hi, exclude=None, clearance: float = 3.0) -> dict:
    """Where a footprint (points, mm) goes on a bed from ``lo`` to ``hi`` (x, y), clear of ``exclude`` (a
    no-print area, its points; None or () for none): turned about z, then moved so its middle is the bed's
    middle. Never scaled.

    Straight (0 degrees) when that leaves ``clearance`` all round, as that's easiest to check by eye;
    otherwise the half-degree turn that leaves the most room. Turns that leave the same room (a footprint too
    long for the bed is held by the bed's edges, and its half turn reaches them just as far) are told apart by
    how far each keeps from the no-print area: the closest the bed's edges allow would otherwise go to
    whichever was tried first, even with its toe in the corner the printer wipes its nozzle in. -> angle_deg,
    cos/sin, shift (x, y) to apply after turning, room_mm (the gap left; below ``clearance`` when nothing
    fits)."""
    outline0 = _bed_outline(xy)
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    centre = (lo + hi) / 2
    area = _no_print_area(exclude)
    best = None
    # centred, a half turn lies on the same spot: with no no-print area, 0-180 degrees tries every placement
    for deg in np.arange(0.0, 360.0 if area is not None else 180.0, 0.5):
        a = np.radians(deg)
        c, s = np.cos(a), np.sin(a)
        turned = outline0 @ np.array([[c, s], [-s, c]])
        shift = centre - (turned.min(0) + turned.max(0)) / 2
        placed = turned + shift
        room = _room_on_bed(placed, lo, hi, area)
        tie = best is not None and abs(room - best["room_mm"]) <= 1e-6
        if tie and area is not None:   # the same room: the one further from the no-print area
            clear = _room_on_bed(placed, lo - BIG_MM, hi + BIG_MM, area)
            if best["area_mm"] is None:
                best["area_mm"] = _room_on_bed(best["placed"], lo - BIG_MM, hi + BIG_MM, area)
        if best is None or (room > best["room_mm"] and not tie) or (tie and area is not None and clear > best["area_mm"]):
            best = dict(angle_deg=float(deg), cos=float(c), sin=float(s), shift=(float(shift[0]), float(shift[1])),
                        room_mm=float(room), placed=placed, area_mm=clear if tie and area is not None else None)
        if deg == 0.0 and room >= clearance:
            break
    del best["placed"], best["area_mm"]
    return best


BIG_MM = 1e6   # a bed far bigger than any footprint: _room_on_bed then measures the gap to the no-print area alone


def write_3mf(mesh, path: Path, title: str, notes: str, bed_mm: float = 256.0, exclude=None,
              placement: dict | None = None, angle_deg: float | None = None, metadata: dict | None = None) -> None:
    """A plain 3MF (core spec): one object, millimetres, placed in the middle of the bed.

    Slicers (Bambu Studio, Orca, Prusa) open this as geometry; it carries no
    printer or filament settings. If it doesn't fit straight, it is turned
    to whichever angle leaves the most room to the bed's edges and, on a
    printer's no-print area (``exclude``, default the X1/P1 corner;
    ``place_on_bed``), so a long insole opened as it is doesn't sit over the
    corner the printer wipes its nozzle in. Only turned and moved, never
    scaled. Too long for the bed even so, it is written at the turn that
    comes closest, and the report's ``bed_fit`` (the same search) says it
    doesn't fit. ``placement``: that bed_fit, for this mesh on this bed, so
    the search isn't run again.
    ``angle_deg``: turn it by this instead and centre it (a piece printed the way a larger one
    is, e.g. the arch trial at its insole's angle).
    ``metadata``: more named notes for the file (``footscan:firm_zone``: the firm zone, as JSON, in the mesh's own
    coordinates, for bambu.py).
    """
    import zipfile
    from xml.sax.saxutils import escape, quoteattr

    V = np.asarray(mesh.vertices, dtype=float)
    F = np.asarray(mesh.faces, dtype=int)
    exclude = BAMBU_NO_PRINT_CORNER if exclude is None else exclude
    if angle_deg is not None:   # a given turn, centred on the bed
        a = np.radians(float(angle_deg))
        c, s = float(np.cos(a)), float(np.sin(a))
        turned = V[:, :2] @ np.array([[c, s], [-s, c]])
        at = dict(cos=c, sin=s, shift=tuple(bed_mm / 2 - (turned.min(0) + turned.max(0)) / 2))
    elif placement and placement.get("bed_mm") == bed_mm and placement.get("exclude") == [list(map(float, p)) for p in exclude]:
        a = np.radians(placement["angle_deg"])
        at = dict(cos=float(np.cos(a)), sin=float(np.sin(a)), shift=tuple(placement["shift_mm"]))
    else:
        at = place_on_bed(V[:, :2], (0.0, 0.0), (bed_mm, bed_mm), exclude)
    c, s = at["cos"], at["sin"]
    # build transform (3MF: 3 x 4, row vectors): rotate about z, then move the turned footprint's
    # middle to the bed's middle, bottom on z = 0
    tx, ty = at["shift"]
    tz = -V[:, 2].min()
    transform = f"{c:.6f} {s:.6f} 0 {-s:.6f} {c:.6f} 0 0 0 1 {tx:.4f} {ty:.4f} {tz:.4f}"

    verts = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in V)
    tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{d}"/>' for a, b, d in F)
    # a metadata name with a prefix (footscan:...) needs that prefix declared on the model (3MF core spec)
    ns = f' xmlns:footscan="{FOOTSCAN_3MF_NS}"' if metadata else ""
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{THREEMF_CORE}"{ns}>'
        f'<metadata name="Title">{escape(title)}</metadata>'
        '<metadata name="Application">footscan</metadata>'
        f'<metadata name="Description">{escape(notes)}</metadata>'
        # attribute values quoted by quoteattr: a title with a quote in it stays well formed
        + "".join(f'<metadata name={quoteattr(k)}>{escape(v)}</metadata>' for k, v in (metadata or {}).items())
        + '<resources><object id="1" type="model" name=' + quoteattr(title) + '><mesh>'
        f"<vertices>{verts}</vertices><triangles>{tris}</triangles>"
        "</mesh></object></resources>"
        f'<build><item objectid="1" transform="{transform}"/></build></model>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        "</Relationships>"
    )
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zip_entry("[Content_Types].xml"), content_types)
        z.writestr(zip_entry("_rels/.rels"), rels)
        z.writestr(zip_entry("3D/3dmodel.model"), model)
    tmp.replace(path)


# Every entry of a zip footscan writes (a 3MF is a zip) carries this date, not the time it was written: zip stamps
# each entry with the clock by default, so the same insole made twice a few seconds apart came out as two different
# files although every triangle was the same (insole_repeat.same_scan, right scan 2349, 2026-11-30). 1980-01-01 is
# the earliest date a zip can hold. The file's own modification time on disk still says when it was made.
ZIP_DATE_TIME = (1980, 1, 1, 0, 0, 0)


def zip_entry(name: str):
    """A zip entry for ``name`` that is the same whenever it is written: ZIP_DATE_TIME, deflated, plain
    read-write permissions."""
    import zipfile

    info = zipfile.ZipInfo(name, date_time=ZIP_DATE_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    return info


def read_3mf(path: Path):
    """Read back a 3MF written by write_3mf (vertices, faces, unit, build transform). For checking."""
    import xml.etree.ElementTree as ET
    import zipfile

    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        root = ET.fromstring(z.read("3D/3dmodel.model"))
    ns = {"m": THREEMF_CORE}
    V = np.array([[float(v.get(k)) for k in "xyz"] for v in root.iterfind(".//m:vertex", ns)])
    F = np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")] for t in root.iterfind(".//m:triangle", ns)])
    objects = list(root.iterfind(".//m:resources/m:object", ns))
    items = list(root.iterfind(".//m:build/m:item", ns))
    item = items[0] if items else None
    return dict(names=names, unit=root.get("unit"), vertices=V, faces=F,
                transform=[float(x) for x in item.get("transform").split()] if item is not None and item.get("transform") else None,
                # one object with its own mesh and one build item: the file write_3mf writes
                single=len(objects) == 1 and objects[0].find("m:mesh", ns) is not None and len(items) == 1,
                metadata={m.get("name"): m.text for m in root.iterfind("m:metadata", ns)})


PRINT_NOTES = """Footscan first-fit insole: print notes
NOT A MEDICAL DEVICE. Walking-only break-in for 14 days, 1 h on day 1 ramping as on the summary sheet;
no sport until a clinician has signed the summary sheet. Check both feet after every wear; stop on any new
pain, numbness, tingling or burning, a red mark, blister or other skin finding still there the next day, or an
existing pain getting worse, and don't wear it again until reviewed.

Starting points only. None of these settings has been tested on this design yet (that is Phase 5).
- Material: TPU (95A is the usual starting point for insoles).
- Bottom face down on the bed, as the file is placed.
- Walls / top / bottom layers: enough that the top surface is closed and smooth (try 3 walls, 4 top layers).
- Infill: gyroid is a common choice for TPU; one density, unless a firm arch zone is given below.
- Print slowly, as TPU needs; dry the filament first.
After printing: compare it with your shoe's own insole, trim the toe end if needed, and start the break-in.
Take the shoe's own insole out first: this insole replaces it. Never wear it on top of the shoe's insole.
"""


FOOTSCAN_3MF_NS = "https://github.com/BrandonG0123/footscan/3mf/2026"   # the footscan: prefix of a 3MF's own notes


def firm_metadata(insole: "Insole") -> dict:
    """The 3MF's note of the firm zone (report["firm_zone"]) for bambu.py, which makes it a modifier; none without."""
    zone = insole.report.get("firm_zone")
    return {"footscan:firm_zone": json.dumps(zone, separators=(",", ":"))} if zone else {}


def firm_text(r: dict) -> str:
    """The firm zone in words (the sheet's Stiffness row and the print notes), or the uniform print without one."""
    z = r.get("firm_zone")
    if not z:
        return "Uniform: one infill for the whole insole (no firm zone)."
    return (f"Firm arch zone: the inner half from {z['from_mm']} to {z['to_mm']} mm from the heel (the arch support, "
            f"its wall included, and the heel cup's inner rim where it runs into the arch) set to {z['infill_pct']}% "
            f"infill, the rest at the print's own ({FIRM_ABOVE_PCT}% in the Bambu project); the shape unchanged. Only "
            "the Bambu project made by python -m footscan.bambu carries it: printed from the plain .3mf or .stl, the "
            "insole is one infill throughout. Record below which was printed. Where it is used, it is firmer under "
            "the arch than anywhere else: check the inner arch and the inner heel cup rim for pressure marks.")


def firm_notes(r: dict) -> str:
    """The print notes' lines on the firm zone (none without one)."""
    z = r.get("firm_zone")
    if not z:
        return ""
    return ("\nFirm arch zone. The Bambu project made from this file (python -m footscan.bambu) carries a modifier\n"
            f"over the inner half from {z['from_mm']} to {z['to_mm']} mm from the heel: that part prints at "
            f"{z['infill_pct']}% infill,\n"
            "the rest at the project's own. In another slicer, add a modifier there by hand, or it prints uniform.\n")


def cover_notes(p: "InsoleParams", walled: bool = False) -> str:
    """The print notes' lines on the top cover: what to buy, how to cut and fit it (none for a bare shell). ``walled``:
    the insole has an arch wall (report["arch_wall"]), so along the arch the cover is cut to the template's long
    dashes, past the shell's bottom edge, to cover the wall's top too."""
    if not p.cover_mm:
        return ("\nNo top cover: the printed shell is the whole insole (build \"bare\"). Commercial insoles all have a soft "
                "cover; make it again with a cover to compare.\n")
    return (f"\nTop cover ({p.cover_mm:g} mm, build \"{p.build}\"). The printed shell is only part of this insole: it is "
            f"drawn {p.cover_mm:g} mm lower than the finished top, for a soft cover on top, as commercial insoles have.\n"
            f"- Material: a {p.cover_mm:g} mm sheet of EVA foam, poron or a foam-backed insole top fabric.\n"
            + (f"- Cut it to the paper template's solid line, except along the arch: there follow the long dashes (the\n"
               f"  arch wall, which leans out past the shell's bottom edge), so the cover reaches over the wall's top.\n"
               f"  Glue it over the whole top, heel cup and arch wall included, with contact cement or a spray adhesive;\n"
               f"  press it into the heel cup and over the arch wall while it sets.\n" if walled else
               f"- Cut it to the paper template's outline (the same outline as the shell), then glue it over the whole top,\n"
               f"  heel cup and arch included, with contact cement or a spray adhesive; press it into the heel cup and\n"
               f"  along the arch while it sets.\n")
            + f"- Without the cover the foot sits {p.cover_mm:g} mm lower and on bare TPU: don't wear the shell alone.\n")


# ---------------------------------------------------------------------------
# the arch trial: the insole's midfoot on its own, to print before the whole insole
# ---------------------------------------------------------------------------
ARCH_TRIAL_CRUMB_MM3 = 1.0  # where a cut crosses the rounded edge it can free a sliver: loose bits smaller than this
                            # altogether are dropped, anything more and no piece is made
ARCH_TRIAL_MM = 50.0  # how long the piece is, across the arch support's highest point (a judgment: the arch's
                      # top and the slopes either side; on right scan 2349, generic outline at 280 mm, 31% of the
                      # insole's volume)


def arch_trial(insole: Insole):
    """The insole's midfoot on its own: everything between two flat cuts across it, ``ARCH_TRIAL_MM`` apart and
    centred on the arch support as printed (``arch_fill``; the middle of the arch band, from the end of the heel
    zone to the start of the ball's cap, if there is none), kept inside the insole. Nothing else is changed, so
    the arch, the rounded edge and the base are exactly the insole's there, and it lies on the bed as the insole
    does. Printed first with the same filament and settings, it shows the arch's height and firmness in TPU and
    whether the rounded edge prints cleanly, in a fraction of the whole print's time. Its cut ends are closed by
    the slicer with walls the insole doesn't have there. -> (mesh, report), or InsoleError if the cut doesn't
    come out as one closed solid."""
    import manifold3d as m3
    import trimesh

    s, p = insole.surface or {}, insole.params
    sil = s.get("foot_outline")
    if sil is None:
        raise InsoleError("this insole has no foot outline recorded (made by an older footscan): make it again")
    fx0, _, fx1, _ = sil.bounds
    length = fx1 - fx0
    arch = insole.report.get("arch_fill")
    mid = arch["x"] if arch else fx0 + (p.heel_zone + p.forefoot_from) / 2 * length
    ix0, ix1 = float(insole.mesh.bounds[0, 0]), float(insole.mesh.bounds[1, 0])
    a = float(np.clip(mid - ARCH_TRIAL_MM / 2, ix0 + 1.0, ix1 - 1.0 - ARCH_TRIAL_MM))
    b = a + ARCH_TRIAL_MM
    holds_arch = bool(arch) and a <= arch["x"] <= b  # moved to stay inside the insole, it can miss the arch's top
    whole = m3.Manifold(m3.Mesh(vert_properties=np.asarray(insole.mesh.vertices, np.float32),
                                tri_verts=np.asarray(insole.mesh.faces, np.uint32)))
    if whole.status() != m3.Error.NoError:
        raise InsoleError(f"the insole's solid can't be cut ({whole.status()}); please report the scan")
    cut = whole.trim_by_plane((1.0, 0.0, 0.0), float(a)).trim_by_plane((-1.0, 0.0, 0.0), -float(b))
    parts = sorted(cut.decompose(), key=lambda m: -m.volume())
    crumbs = sum(m.volume() for m in parts[1:])
    if not parts or crumbs > ARCH_TRIAL_CRUMB_MM3:
        raise InsoleError(f"the arch trial didn't come out as one closed piece ({len(parts)} parts); please report "
                          "the scan")
    out = parts[0].to_mesh()
    mesh = trimesh.Trimesh(np.asarray(out.vert_properties)[:, :3], np.asarray(out.tri_verts), process=True)
    if not mesh.is_watertight or mesh.volume <= 0:
        raise InsoleError("the arch trial didn't come out as a closed piece; please report the scan")
    lo, hi = mesh.bounds
    report = dict(from_mm=round(float(a), 1), to_mm=round(float(b), 1), length_mm=round(float(hi[0] - lo[0]), 1),
                  width_mm=round(float(hi[1] - lo[1]), 1), height_mm=round(float(hi[2] - lo[2]), 1),
                  volume_cm3=round(float(mesh.volume) / 1000, 1),
                  share_of_insole=round(float(mesh.volume / insole.mesh.volume), 2),
                  arch_fill_mm=arch["max_mm"] if holds_arch else None,
                  # placed as the insole is, so its infill and walls run the same way across the arch
                  angle_deg=float(insole.report.get("bed_fit", {}).get("angle_deg", 0.0)),
                  # (a 50 mm piece fits at any angle the insole itself fits at)
                  fits_bed=bool(bed_fit_shape(np.asarray(mesh.vertices)[:, :2], p.bed_mm, exclude=p.bed_exclude)["fits"]))
    return mesh, report


ARCH_TRIAL_NOTES = """Footscan arch trial: {foot} insole's midfoot, {from_mm:g} to {to_mm:g} mm forward of the back of the heel
NOT A MEDICAL DEVICE, and NOT AN INSOLE: a test piece with cut ends. Never stand or walk on it.

What it is: the insole between two flat cuts, nothing else changed ({length_mm} x {width_mm} x {height_mm} mm,
{volume_cm3} cm3, about {share:.0%} of the insole). {arch}
How to print it: exactly as you will print the insole (same TPU, walls, infill, speed), at 100% scale. Never
rescale it, or it says nothing about the insole.
What to look at:
- the rounded edge along the arch side: smooth, no stringing or sagging;
- firmness: press the arch with a thumb. If it feels as hard as the floor or folds flat, change the infill before
  printing the insole, not the shape;
- seated, where it meets your foot (below): does the high side meet the arch, or sit in front of or behind it?
  Note what you find for the fit log, in your own words.

Where it goes under your foot (seated only, your weight off it):
- Which way round: the high side goes under the inside of your foot, the big-toe side. The {foot} piece is for
  the {foot} foot. Its back end sits {from_mm:g} mm forward of the back of the heel, its front end {to_mm:g} mm.
- With the paper template ({foot}-insole-template.pdf, printed at Actual size): lay it on the floor and set the
  piece on it between the two lines marked "arch trial", where its bottom edges match the template's solid outline
  (only one way round fits; where the insole has an arch wall, the wall leans out over the solid line toward the
  long dashes). Sit, and rest your foot on the template, the back of your heel on the heel end of the dashed
  line (the scanned foot, a few mm inside the solid outline): the piece is now where the insole's arch would be.
- Without the template: measure {from_mm:g} mm forward from the back of your heel along the inside of your foot
  and set the piece's back end there, high side inward.
"""


CAPTURE_KINDS = {
    "sole_up": ("Sole up: lying face down, knee bent, the sole facing the ceiling",
                "None (non-weight-bearing, relaxed). An unloaded arch stands higher than a standing one."),
    "sole_hanging": ("Legs flat: lying face down, legs straight, the feet just past the end of the bed, the sole facing back",
                     "None (non-weight-bearing, relaxed). An unloaded arch stands higher than a standing one."),
    "impression": ("Foam print: the foot pressed into a foam impression box while seated, the print scanned",
                   "Partial (semi-weight-bearing, as pressed into the foam)."),
    "foot": ("Whole foot, resting on the floor, scanned from the sides",
             "Seated, resting on the floor. The sole itself is mostly hidden in this kind of scan."),
}


def capture_html(prep: dict | None) -> str:
    """'How the foot was captured' for the summary sheet, from the preparation's decisions. Empty if unknown."""
    from html import escape

    if not prep or prep.get("kind") not in CAPTURE_KINDS:
        return ""
    what, load = CAPTURE_KINDS[prep["kind"]]
    noise = prep.get("surface_noise_mm")
    rows = [f"<tr><th>Scan</th><td colspan=\"3\">{escape(what)}</td></tr>",
            f"<tr><th>Load on the foot</th><td colspan=\"3\">{escape(load)}</td></tr>"]
    if noise is not None:
        rows.append(f"<tr><th>Scan noise</th><td>{noise} mm ({escape(prep.get('denoised', ''))})</td>"
                    f"<th>Floor</th><td>{escape(prep.get('floor_from') or prep.get('floor', ''))}</td></tr>")
    if prep["kind"] == "impression" and "print_deepest_mm" in prep:
        rows.append(f"<tr><th>Print depth, scan</th><td>{prep['print_deepest_mm']} mm</td>"
                    "<th>Print depth, calipers</th><td></td></tr>")
    return "<h2>How the foot was captured</h2>\n<table>\n" + "\n".join(rows) + "\n</table>"


def shoe_row(fit: dict | None, name: str | None = None, lengthened_to: float | None = None,
             added_mm: float | None = None, outline_from: str | None = None) -> str:
    """The summary sheet's line on the outline: the foot's own (lengthened to a shoe's length or not), the generic
    insole outline, or fitted to a shoe's insole. ``added_mm``: how much the foot's own outline was lengthened at
    the front (None: not recorded, an older insole)."""
    from html import escape

    from .recon import shoe as shoe_mod

    def over(edge: str) -> str:
        o = fit["overhang"]
        return (f"the foot is wider than it at the {o['where']} by up to {o['max_mm']} mm (the insole stops at {edge})"
                if o["max_mm"] > shoe_mod.OVERHANG_WARN_MM else "the foot is inside it all round")

    if fit and outline_from == "generic":
        size = (f"the shoe's length, {lengthened_to:g} mm" if lengthened_to else
                f"sized from the scanned foot ({fit['room_past_toes_mm']} mm past the toes): give the shoe's insole "
                f"length so it's the shoe's size")
        return (f'<tr><th>Outline</th><td colspan="3">the generic insole outline, the same shape for every foot, '
                f'{fit["outline_length_mm"]} mm long ({size}); {over("its edge")}. Check it against the shoe\'s stock insole'
                f'</td></tr>')
    if not fit and lengthened_to and added_mm is not None and added_mm <= 0:
        return (f'<tr><th>Outline</th><td colspan="3">the foot\'s own, already the shoe\'s {lengthened_to:g} mm long '
                f'(nothing added; no shoe\'s outline): check it against the shoe\'s stock insole and trim to '
                f'it</td></tr>')
    if not fit and lengthened_to:
        return (f'<tr><th>Outline</th><td colspan="3">the foot\'s own, its front lengthened to the shoe\'s '
                f'{lengthened_to:g} mm (no shoe\'s outline): check it against the shoe\'s stock insole and trim to '
                f'it</td></tr>')
    if not fit:
        return ('<tr><th>Outline</th><td colspan="3">the foot\'s own (no shoe chosen): check it against the '
                'shoe\'s stock insole and trim to it</td></tr>')
    which = f" of the {escape(name)}" if name else ""
    return (f'<tr><th>Outline</th><td colspan="3">the shoe\'s own insole{which} '
            f'({fit.get("outline_length_mm", fit["shoe_length_mm"])} mm long, '
            f'{fit["room_past_toes_mm"]} mm past the toes{", matched mirrored" if fit["mirrored"] else ""}); {over("the shoe's edge")}</td></tr>')


FILL_PAST_EDGE_MM = 0.5  # the foot's highest fill more than this above the printed one: the sheet gives both


def fill_row(r: dict) -> str:
    """The sheet's highest fill: under the foot, and on the printed insole when the foot's highest point is past the
    outline's edge (a shoe's or the generic outline narrower than the foot), so the sheet doesn't give a height
    that isn't printed."""
    foot = r.get("foot_max_fill_mm")
    # on a flat foot the highest point can be the heel's rounded back, not the arch (right scan 2349: 12.0 mm at
    # the heel, 10.66 mm at the arch, generic outline at 280 mm): say so, so it isn't read as the arch's height
    arch, at = r.get("arch_fill"), r.get("max_fill_at_mm")
    where = (" at the heel, behind the arch support" if arch and at and at["x"] < arch["x"]
             and arch["max_mm"] < r["max_fill_mm"] - FILL_PAST_EDGE_MM else "")
    if foot is None or r.get("foot_max_fill_past_edge") is False or foot <= r["max_fill_mm"] + FILL_PAST_EDGE_MM:
        return f"{r['max_fill_mm']} mm{where}"
    return f"{r['max_fill_mm']} mm on the insole{where} ({foot} mm under the foot, past the outline's edge)"


def arch_row(r: dict, p: InsoleParams) -> str | None:
    """The sheet's arch support as printed: its highest point between the heel zone and the ball, which the sheet's
    highest fill (the whole insole's) isn't when the heel's rounded back stands taller."""
    a = r.get("arch_fill")
    if not a:
        return None
    text = (f"at most {a['max_mm']} mm above the base, {a['side']} side, {a['share']:.0%} of the foot's length from "
            f"the heel (highest printed fill on the inner half from {p.heel_zone:.0%} to {p.forefoot_from:.0%} of the "
            "length)")
    if a.get("off_table_mm") is not None:
        text += f"; {a['off_table_mm']:g} mm off the table at its highest, base included"
    w = r.get("arch_wall")
    if w:
        text += (f". The arch wall leans out over the insole's inner edge from {w['from_mm']:g} to {w['to_mm']:g} mm "
                 f"from the heel, up to {w['reach_mm']:g} mm past it, following the scanned arch"
                 + (f" (its rounded rim up to {w['rim_mm']:g} mm off the table)" if w.get("rim_mm") is not None else "")
                 + ": the bottom that rests on the shoe's footbed is the outline alone. Check the inner arch for "
                   "pressure marks")
    return text


def heel_row(r: dict, p: InsoleParams) -> str:
    """The sheet's heel cup: the depth asked for, and the rim as printed (the outline may leave no room for the
    wall outside the heel on a side; the scanned heel's own rounded underside still forms a cup inside it)."""
    if p.surface == "designed":
        asked = (f"{p.heel_cup_depth_mm} mm (a bowl rising to it at the insole's edge round the heel, up to "
                 f"{HEEL_HUG_MM:g} mm above the scanned heel's side)")
    else:
        asked = f"{p.heel_cup_depth_mm} mm (wall outside the scanned heel, where the outline leaves room)"
    rim = r.get("heel_cup_rim_mm")
    if not rim:
        return asked
    parts = [f"{rim[k]} mm {where}" for k, where in (("inner", "inner side"), ("back", "back"), ("outer", "outer side"))
             if rim.get(k) is not None]
    return f"{asked}; as printed, its rim stands {', '.join(parts)} above the base"


def edge_row(r: dict, p: InsoleParams) -> str:
    """The sheet's line on the insole's edge beyond the heel: its rounding, and how tall it stands at its tallest
    (where the arch fill reaches the outline, the arch border is a place to check the skin for pressure marks).
    For the designed top it says where the rounding and bevel start on each side (build() step 5: on the outer side
    where the designed heel cup ends, DESIGN_CUP_TO) and how far they take to fade in, the bevel's too when the edge
    isn't rounded."""
    e = r.get("edge_beyond_heel")
    rounding = (f"top corner rounded to {p.edge_roll_mm:g} mm beyond the heel" if p.edge_roll_mm > 0 else
                "square (not rounded)")
    taper = r.get("base_taper_x_mm")
    # both start where build() step 5 says, whichever there is: the rounding (edge_roll_mm), and the bevel wherever
    # the edge thins (edge_mm below the base there). A square edge can still be bevelled. build() bevels down from
    # the base as it tapers (base_full: base_mm, then from taper_from on down to toe_base_mm at the toes), which only
    # ever thins forward, so it is thickest where the fade starts on the outer side: no thinner than the base there,
    # the edge has no bevel anywhere past the heel
    start = min(DESIGN_CUP_TO[1], p.heel_zone)
    t = 0.0 if start <= p.taper_from else min((start - p.taper_from) / (1 - p.taper_from), 1.0)
    base_at_start = p.base_mm + (p.toe_base_mm - p.base_mm) * t
    fades = [w for w, on in (("rounding", p.edge_roll_mm > 0), ("edge's bevel", p.edge_mm < base_at_start)) if on]
    if fades and p.surface == "designed" and taper:
        L = taper[1] - taper[0]
        what = "the rounding and the edge's bevel fade" if len(fades) == 2 else f"the {fades[0]} fades"
        starts = (f"{what} in over {0.15 * L:.0f} mm, starting {min(DESIGN_CUP_TO[1], p.heel_zone) * L:.0f} mm from "
                  f"the back of the heel on the outer side, just past the heel cup's outer side, and "
                  f"{p.heel_zone * L:.0f} mm on the inner side")
        rounding += f" ({starts})" if p.edge_roll_mm > 0 else f"; {starts}"
    if not e:
        return rounding
    f = e.get("from_mm") or {}
    where = ("" if not f else f" (measured forward of {f['inner']:.0f} mm from the back of the heel" +
             (f" on the inner side and {f['outer']:.0f} mm on the outer side, where the heel cup ends sooner)"
              if f["outer"] != f["inner"] else ")"))
    return (f"{rounding}; at its tallest {e['max_mm']} mm tall (base included), on the {e['side']} side "
            f"{e.get('at_mm', e['x']):.0f} mm from the back of the heel{where}")


# The break-in protocol (docs/SAFETY.md, requirement 2), as every summary sheet prints it: the insole's and the
# printed shoe's (footwear.py) both use this paragraph. It stops at day 14 because what comes after differs: the
# insole sheet adds SPORT_AFTER_BREAK_IN_HTML (sport only once a clinician has signed); the shoe is never for sport.
BREAK_IN_HTML = """<p>Walking only. Day 1: 1 h &middot; days 2&ndash;3: 2 h &middot; days 4&ndash;5: 3 h &middot; days 6&ndash;7: 4 h &middot;
days 8&ndash;10: 6 h &middot; days 11&ndash;14: all day.</p>
<p><b>Skin check after every session, both feet:</b> redness that has not faded after 20 minutes, blisters, hot spots,
calluses forming, or pressure marks at the arch's edge, the heel cup's rim, the outer border of the midfoot, under
the ball and along its sides. Note what you find.</p>
<p><b>Stop at once</b> and don't resume until reviewed if anything new hurts (foot, ankle, shin, knee, hip or back),
a red mark, blister or other skin finding is still there the next day, a foot feels numb, tingly or burning, or an
existing pain gets worse.</p>"""

# The insole's day 15 on (docs/SAFETY.md, requirement 2's last row): sport needs the signature above, every time.
SPORT_AFTER_BREAK_IN_HTML = """<p>Day 15 on: sport <b>only</b> after a clinician has signed above and ticked training or
match play, starting with a short, low-intensity session. Not signed: walking only, however long it has been.</p>"""


def ball_row(r: dict, p: InsoleParams) -> str:
    """The sheet's line on the top under the ball: capped (forefoot_cap_mm), or, designed with forefoot_sides_mm, its
    middle at the base and its sides followed up as scanned, how high they stand and where, and the skin check there."""
    o = r.get("forefoot_sides")
    if p.surface == "designed" and p.forefoot_sides_mm and o:
        joint = "big toe's" if o["side"] == "inner" else "little toe's"
        return (f"the middle of the ball stays at the base; its sides are followed up as scanned (unloaded), to at most "
                f"{p.forefoot_sides_mm:g} mm above the base from {p.forefoot_full_at:.0%} of the foot's length to "
                f"{FOREFOOT_SIDES_TO[1]:.0%} (from {p.forefoot_from:.0%} to {p.forefoot_full_at:.0%} the arch's support "
                f"fades out and may stand higher): here up to {o['above_base_mm']:g} mm above the base on the "
                f"{o['side']} side, {o['at_mm']:.0f} mm from the heel, by the {joint} joint. Standing, the ball spreads "
                "onto them: check the sides of the ball for pressure marks")
    if p.forefoot_cap_mm is None:
        return ""
    cap = p.forefoot_cap_mm
    if p.surface == "designed" and p.forefoot_sides_mm and p.forefoot_sides_mm > cap:
        # as build() caps it where no side was found to report: raised along the ball's sides, back down by the toes
        return (f"the top no more than {p.forefoot_sides_mm:g} mm above the base from {p.forefoot_full_at:.0%} of the "
                f"foot's length to {FOREFOOT_SIDES_TO[0]:.0%}, back down to {cap:g} mm by {FOREFOOT_SIDES_TO[1]:.0%} "
                f"(drawn down to it from {p.forefoot_from:.0%}): no lip where the ball spreads standing")
    return (f"the top no more than {cap:g} mm above the base from {p.forefoot_full_at:.0%} of the foot's "
            f"length (drawn down to it from {p.forefoot_from:.0%}): no lip where the ball spreads standing")


def surface_text(p: InsoleParams, r: dict) -> str:
    """What the summary sheet says the top is: it must say plainly when the top is a designed shape, not the scan's."""
    if p.surface == "designed":
        d = r.get("design") or {}
        wall = " and an arch wall leaning out over the inner edge" if r.get("arch_wall") else ""
        o = r.get("outer_side")
        height = (f"; along it the top stands up to {o['off_table_mm']:g} mm off the table, {o['at_mm']:g} mm from the "
                  "heel" if o else "")
        contact = (f"under the whole midfoot it follows the scanned sole itself, smoothed{wall}. The outer side is "
                   "followed too, held a little lower where the foot's side rises steeply" + height
                   + ": check the outer border of the midfoot for pressure marks" if p.contact_outer else
                   f"under the inner side of the midfoot it follows the scanned sole itself, smoothed{wall}")
        return (f"the top is a smooth standard footbed shape (a heel cup, and an arch ridge along the inner side), not "
                f"the scanned surface: the arch's height ({d.get('arch_height_mm', '?')} mm) and where it peaks "
                f"({d.get('arch_peak_share', 0):.0%} of the foot's length from the heel) were measured from the scan; "
                f"{contact}. All of it is "
                f"held under the scanned underside of the foot less {p.relief_mm} mm, smoothed: only where the "
                f"sole has a narrow pit or a sharp step can it stand up to {SMOOTH_MAY_RAISE_MM + CEILING_OVER_MM:g} mm "
                f"above that, closer to the foot than {p.relief_mm} mm there. Round the heel's side the cup is a deep "
                f"one: it may stand up to {HEEL_HUG_MM:g} mm above the scanned heel at the insole's edge (fading to "
                f"none {HEEL_HUG_BAND_MM:g} mm in), so it holds the heel; check the heel's sides for pressure marks")
    if p.surface == "smoothed":
        return (f"the top follows the scanned underside of the foot, set {p.relief_mm} mm below it, smoothed over a "
                f"few mm and carried out to the insole's edge")
    return f"the top follows the scanned underside of the foot, set {p.relief_mm} mm below it"


def cover_row(r: dict, p: InsoleParams) -> str:
    """The sheet's top cover line: the cover and the insole's thickness with it at the forefoot."""
    st = r.get("stack") or stack(p)
    if not p.cover_mm:
        return (f"none: the printed shell alone, {st['total_ball_mm']} mm at the ball and {st['total_toes_mm']} mm at "
                f"the toes")
    return (f"{p.cover_mm:g} mm soft cover (EVA foam, poron or foam-backed fabric) glued over the printed shell, cut "
            f"from the paper template; not printed. With it: {st['total_ball_mm']} mm at the ball, "
            f"{st['total_toes_mm']} mm at the toes, {st['heel_total_mm']} mm under the heel (build "
            f"&ldquo;{p.build}&rdquo;)")


def arch_fill_text(p: InsoleParams, r: dict) -> str:
    if p.surface == "designed":
        d = r.get("design") or {}
        return (f"designed ridge {d.get('arch_height_mm', '?')} mm (fitted to the scanned sole &minus; {p.relief_mm} mm, "
                f"no taller than the scan leaves room for), capped at {p.max_arch_fill_mm} mm")
    return f"scanned sole &minus; {p.relief_mm} mm, capped at {p.max_arch_fill_mm} mm"


def summary_html(insole: Insole, scan_label: str, synthetic: bool = False) -> str:
    """The clinician summary sheet (docs/SAFETY.md, requirement 1), for this first-fit device."""
    from html import escape

    r, p = insole.report, insole.params
    scan = r.get("scan", {})
    hm = scan.get("highest_medial_point")
    warn = "".join(f"<li>{escape(w)}</li>" for w in r["warnings"]) or "<li>None.</li>"
    synth = ('<p class="synthetic">SYNTHETIC TEST GEOMETRY. This sheet was made from a computer-generated '
             'shape, not a person\'s foot. It is an example of the sheet, not a device to wear.</p>') if synthetic else ""
    capture = capture_html(r.get("prep"))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Footscan insole summary: {escape(scan_label)}</title>
<style>
 body{{font:14px/1.45 -apple-system,Segoe UI,sans-serif;max-width:760px;margin:24px auto;color:#15201f}}
 h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:16px;margin:22px 0 6px;border-bottom:1px solid #ccc}}
 .safety{{background:#15201f;color:#fff;padding:10px 12px;border-radius:6px}} .safety b{{color:#d6ee3c}}
 .synthetic{{border:2px solid #b0271f;color:#b0271f;padding:8px;font-weight:700}}
 table{{border-collapse:collapse;width:100%}} td,th{{border:1px solid #ccc;padding:4px 8px;text-align:left}}
 .sign td{{height:34px}} .box{{display:inline-block;width:12px;height:12px;border:1px solid #333;margin:0 6px 0 14px}}
 @media print{{body{{margin:0}}}}
</style></head><body>
<div class="safety"><b>NOT A MEDICAL DEVICE.</b> A homemade insole from a phone scan. It does not diagnose or treat
anything and is not equivalent to, or a substitute for, a prescribed orthotic. Not for sport until signed below.</div>
{synth}
<h1>First-fit insole: {escape(insole.foot)} foot{f" (the {escape(r['mirrored_from'])} insole's mirror image)" if r.get('mirrored_from') else ""}</h1>
<p>Scan: {escape(scan_label)}</p>

<h2>What this device is</h2>
<p>A <b>first fit</b>: {surface_text(p, r)}.
<b>No posting, no correction{'' if r.get('firm_zone') else ', one uniform stiffness'}.</b>{' Its stiffness: see the Stiffness row.' if r.get('firm_zone') else ''} Its purpose is to check fit and comfort while walking.</p>

<p><b>Fitting:</b> take the shoe's own insole out first; this insole replaces it, never goes on top of it.</p>

<h2>Device parameters</h2>
<table>
<tr><th>Rearfoot posting</th><td>{p.posting_rearfoot_deg}&deg; (none)</td><th>Forefoot posting</th><td>{p.posting_forefoot_deg}&deg; (none)</td></tr>
<tr><th>Arch fill</th><td>{arch_fill_text(p, r)}</td><th>Highest fill</th><td>{fill_row(r)}</td></tr>
<tr><th>Heel cup depth</th><td>{heel_row(r, p)}</td><th>Base thickness</th><td>{p.base_mm} mm, {p.toe_base_mm} mm at toes{" (the printed shell)" if p.cover_mm else ""}</td></tr>
<tr><th>Top cover</th><td colspan="3">{cover_row(r, p)}</td></tr>
{f'<tr><th>Arch support as printed</th><td colspan="3">{arch_row(r, p)}</td></tr>' if arch_row(r, p) else ''}
<tr><th>Edge</th><td colspan="3">{edge_row(r, p)}</td></tr>
<tr><th>Stiffness</th><td colspan="3">{escape(firm_text(r))} Material and infill as printed: record below.</td></tr>
<tr><th>Size</th><td colspan="3">{r['length_mm']} &times; {r['width_mm']} mm, {r['height_mm']} mm tall</td></tr>
{f'<tr><th>Under the ball</th><td colspan="3">{ball_row(r, p)}</td></tr>' if ball_row(r, p) else ''}
{f'<tr><th>Under the toes</th><td colspan="3">no fill from {p.toes_flat_from:.0%} of the length (the toes lie flat when standing)</td></tr>' if p.toes_flat_from is not None else ''}
{shoe_row(r.get('shoe_fit'), r.get('shoe_name'), p.target_length_mm, r.get('lengthened_mm'), r.get('outline_from'))}
</table>

{capture}
<h2>Measurements from the scan</h2>
<table>
<tr><th>Footprint length</th><td>{scan.get('footprint_length_mm', '&mdash;')} mm</td><th>Footprint width</th><td>{scan.get('footprint_width_mm', '&mdash;')} mm</td></tr>
<tr><th>Highest point under the inner arch</th><td colspan="3">{f"{hm['height_mm']} mm, {hm['x_mm']} mm from the heel" if hm else '&mdash;'}</td></tr>
<tr><th>Sole seen by the scan</th><td>{r['sole']['seen']:.0%} of the footprint</td><th>Under the arch</th><td>{r['sole']['seen_under_arch']:.0%}</td></tr>
</table>
<p><b>Repeatability:</b> not yet measured (Phase 0 study pending). Treat every number above as unverified.
The foot frame is {"provisional (from the scan alone)" if scan.get('provisional', True) else "from landmarks"}.</p>
<h2>Warnings</h2><ul>{warn}</ul>

<h2>As printed (fill in)</h2>
<table class="sign"><tr><th>Material</th><td></td><th>Infill</th><td></td></tr><tr><th>Date printed</th><td></td><th>Shoe</th><td></td></tr></table>

<h2>Clinician review</h2>
<p>Reviewed by a podiatrist, sports-medicine physician, physical therapist or certified athletic trainer.</p>
<table class="sign">
<tr><th>Name</th><td></td><th>Credential</th><td></td></tr>
<tr><th>Signature</th><td></td><th>Date</th><td></td></tr>
</table>
<p>Approved for:<span class="box"></span>walking only<span class="box"></span>training<span class="box"></span>match play<span class="box"></span>not approved</p>
<p>Notes:</p><div style="border:1px solid #ccc;height:90px"></div>

<h2>Break-in (walking only for the first 14 days, signed or not)</h2>
{BREAK_IN_HTML}
{SPORT_AFTER_BREAK_IN_HTML}
</body></html>"""


# The 3-D preview: the insole coloured by how much it fills under the foot (light where it's
# flat, deep teal where it rises to meet the arch), and the scanned sole in the same place.
FILL_RAMP = ((0.0, (237, 230, 214)), (0.5, (95, 194, 182)), (1.0, (14, 79, 74)))
FILL_RAMP_MM = 20.0   # the arch cap: the deep end of the colours
SOLE_COLOUR = (222, 196, 170)


def fill_colour(height_above_base_mm: np.ndarray) -> np.ndarray:
    """Colours (uint8 RGB) for heights of the insole's top above its base, on FILL_RAMP."""
    t = np.clip(np.asarray(height_above_base_mm, float) / FILL_RAMP_MM, 0, 1)
    stops = np.array([s for s, _ in FILL_RAMP])
    cols = np.array([c for _, c in FILL_RAMP], float)
    return np.stack([np.interp(t, stops, cols[:, k]) for k in range(3)], axis=1).round().astype(np.uint8)


def base_under(p: InsoleParams, report: dict, xs: np.ndarray, insole_xs: np.ndarray | None = None) -> np.ndarray:
    """The base's thickness at each of ``xs``, as build() lays it: ``base_mm`` under the heel, tapering to
    ``toe_base_mm`` at the toes, along the foot's own length (report "base_taper_x_mm"), which the outline (a
    shoe's, or lengthened) can overrun; an insole made before that was recorded falls back to its own length
    (``insole_xs``: the insole's x values, else ``xs``)."""
    xs = np.asarray(xs, float)
    ref = xs if insole_xs is None else np.asarray(insole_xs, float)
    x0, x1 = report.get("base_taper_x_mm") or (ref.min(), ref.max())
    t = np.clip((xs - (x0 + p.taper_from * (x1 - x0))) / ((1 - p.taper_from) * (x1 - x0)), 0, 1)
    return p.base_mm + (p.toe_base_mm - p.base_mm) * t


def sole_in_place(sole, p: InsoleParams, report: dict, insole_xs: np.ndarray | None = None):
    """The scanned sole as the 3-D preview draws it beside the insole: its underside and lower sides (below 35 mm,
    as the generator read it), raised by the base under it, so it sits where the insole's top meets it:
    ``relief_mm`` above the printed top wherever the top follows the sole (the soft cover, when there is one, goes
    on top of the print, so the foot really sits that much higher everywhere). A copy; ``sole`` is unchanged."""
    s = sole.copy()
    keep = (s.triangles_center[:, 2] < 35.0) & (s.face_normals[:, 2] < 0.3)
    s.update_faces(keep)
    s.remove_unreferenced_vertices()
    s.vertices[:, 2] += base_under(p, report, s.vertices[:, 0], insole_xs)
    return s


def write_preview(insole: Insole, out_dir: Path, name: str = "insole") -> dict:
    """<name>-preview.bin and <name>-preview-sole.bin (the studio viewer's format), in the insole's frame.

    The insole's colour at each point is the height of its top above the
    base there (the base is ``base_mm`` under the heel, tapering to
    ``toe_base_mm``; the bottom of the insole reads as no fill). The sole is
    the scan's underside and lower sides (below 35 mm), as the generator
    read it, so the two can be compared shape for shape. It is raised by the
    base under it, so it sits where the insole's top meets it: ``relief_mm``
    above the top wherever the insole follows the sole.
    """
    import trimesh

    from .recon import viewer_data

    out = Path(out_dir)
    m = insole.mesh.copy()
    z = m.vertices[:, 2]
    base = base_under(insole.params, insole.report, m.vertices[:, 0])
    # the bottom reads as no fill: the bed, and under the arch wall (if any) its underside, leaning out over the
    # outline's edge (build() step 5d)
    under = np.zeros(len(z))
    s = insole.surface or {}
    if s.get("outline") is not None and s.get("footprint") is not None and not s["footprint"].equals(s["outline"]):
        import shapely

        under = ARCH_WALL_RISE * shapely.distance(s["outline"], shapely.points(m.vertices[:, :2]))
    m.visual = trimesh.visual.ColorVisuals(m, vertex_colors=fill_colour(np.where(z > under + 0.01, z - base, 0.0)))
    files = dict(insole=out / f"{name}-preview.bin", sole=out / f"{name}-preview-sole.bin")
    viewer_data.write(m, files["insole"])
    if insole.sole is not None:
        sole = sole_in_place(insole.sole, insole.params, insole.report, m.vertices[:, 0])
        sole.visual = trimesh.visual.ColorVisuals(sole, vertex_colors=np.tile(SOLE_COLOUR, (len(sole.vertices), 1)))
        viewer_data.write(sole, files["sole"])
    return {k: str(v) for k, v in files.items() if v.exists()}


def write_outputs(insole: Insole, out_dir: Path, name: str, scan_label: str, synthetic: bool = False,
                  paper: str = "letter") -> dict:
    """insole.3mf, insole.stl, summary.html, print-notes.txt, insole.json, the 3-D preview and the paper template
    (``<name>-template.pdf``, full size on ``paper``: footscan/template.py) in out_dir. A template that can't be
    made (an insole wider than the page) leaves the rest as they are, and no template beside them (one an earlier
    make left under this name is removed first: it would be another insole's size); insole.json says why. insole.json
    is written whole and swapped in (atomic.write_utf8), so the studio reading it meanwhile sees the old or the new."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "SYNTHETIC TEST GEOMETRY, not a foot. " if synthetic else ""
    notes = (f"{tag}Footscan first-fit insole ({insole.foot} foot). NOT A MEDICAL DEVICE. No posting. "
             "Walking-only break-in; no sport until a clinician has signed the summary sheet. Check both feet after "
             "every wear; stop on any new pain, numbness, tingling or burning, a red mark, blister or other skin "
             "finding still there the next day, or an existing pain getting worse, and don't wear it again until "
             "reviewed.")
    files = dict(threemf=out / f"{name}.3mf", stl=out / f"{name}.stl", summary=out / f"{name}-summary.html",
                 notes=out / "print-notes.txt", json=out / f"{name}.json")
    write_3mf(insole.mesh, files["threemf"], title=f"{tag}{name}", notes=notes, bed_mm=insole.params.bed_mm,
              exclude=insole.params.bed_exclude, placement=insole.report.get("bed_fit"),
              metadata=firm_metadata(insole))
    insole.mesh.export(files["stl"])
    from . import atomic, template

    (out / f"{name}-template.pdf").unlink(missing_ok=True)
    try:
        pdf, info = template.make(insole, scan_label, paper=paper, synthetic=synthetic)
        files["template"] = out / f"{name}-template.pdf"
        files["template"].write_bytes(pdf)
        insole.report["template"] = dict(paper=paper, **info)
    except Exception as e:  # noqa: BLE001 - a paper check that can't be drawn mustn't cost the insole its files
        insole.report["template"] = dict(paper=paper, error=f"{type(e).__name__}: {e}" if not isinstance(e, ValueError)
                                         else str(e))
    files["summary"].write_text(summary_html(insole, scan_label, synthetic), encoding="utf-8")
    files["notes"].write_text(tag + PRINT_NOTES + firm_notes(insole.report) + cover_notes(insole.params, insole.report.get("arch_wall") is not None), encoding="utf-8")
    atomic.write_utf8(files["json"], json.dumps(dict(synthetic=synthetic, params=asdict(insole.params), **insole.report), indent=2))
    out_files = {k: str(v) for k, v in files.items()}
    out_files.update({f"preview_{k}": v for k, v in write_preview(insole, out, name).items()})
    return out_files


def clear_arch_trial(out_dir: Path, name: str) -> None:
    """Remove the arch trial files an earlier run wrote under this name (only the names ``write_arch_trial``
    writes), so a trial left from another make is never printed as this insole's: the CLI does this before every
    insole it writes, with --trial or without."""
    for end in (".3mf", ".stl", ".txt", ".json"):
        (Path(out_dir) / f"{name}-arch-trial{end}").unlink(missing_ok=True)


def write_arch_trial(insole: Insole, out_dir: Path, name: str, synthetic: bool = False) -> dict:
    """``<name>-arch-trial.3mf``, ``.stl``, ``.json`` (beside the STL: foot, firm zone) and ``.txt`` (what it is, how
    to print it, what to look at) in out_dir:
    the midfoot piece (``arch_trial``), to print before the whole insole. Its numbers go in insole.report as
    ``arch_trial``."""
    mesh, rep = arch_trial(insole)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tag = "SYNTHETIC TEST GEOMETRY, not a foot. " if synthetic else ""
    files = dict(trial_3mf=out / f"{name}-arch-trial.3mf", trial_stl=out / f"{name}-arch-trial.stl",
                 trial_notes=out / f"{name}-arch-trial.txt")
    write_3mf(mesh, files["trial_3mf"], title=f"{tag}{name} arch trial",
              notes=f"{tag}Footscan arch trial ({insole.foot} insole's midfoot). NOT A MEDICAL DEVICE and not an "
                    "insole: a test piece, never stood or walked on.", bed_mm=insole.params.bed_mm,
              angle_deg=rep["angle_deg"], metadata=firm_metadata(insole))
    mesh.export(files["trial_stl"])
    # beside the STL, as beside the insole's: which foot and the firm zone, so a Bambu project made from the STL
    # prints the arch as firm as the insole's (bambu._load_insole)
    files["trial_json"] = out / f"{name}-arch-trial.json"
    files["trial_json"].write_text(json.dumps(dict(synthetic=synthetic, foot=insole.foot, arch_trial=True,
                                                   firm_zone=insole.report.get("firm_zone")), indent=2),
                                   encoding="utf-8")
    arch = (f"Its arch support stands {rep['arch_fill_mm']} mm above the base at its highest, as on the insole."
            if rep["arch_fill_mm"] is not None else
            "It doesn't hold the arch support's highest point (none was read, or the piece was moved to stay inside "
            "the insole).")
    files["trial_notes"].write_text(tag + ARCH_TRIAL_NOTES.format(foot=insole.foot, share=rep["share_of_insole"],
                                                                  arch=arch, **rep), encoding="utf-8")
    insole.report["arch_trial"] = rep
    return {k: str(v) for k, v in files.items()}
