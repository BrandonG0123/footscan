"""How an insole looks: its shape drawn and measured the way a person judges it in the slicer, with the foot drawn in.

The review packet's first pictures (review.py: a top view shaded by height and a side outline) could not show what
Brandon saw at a glance when he turned a model round in Bambu Studio: the 2 Dec print was "a flat slab" and the
4 Dec firm set "completely flat other than the hump under the arch", and both had passed the review. A reader who
can't turn the model needs the turning done for them, and the foot beside the insole, because "flat" means "flat
where the foot isn't". So this module draws, for every insole:

- ``views``: shaded pictures from fixed angles round it (from above on the inner and the outer side, from behind
  the heel, low along the inner side, from the toes), lit the same way each time, at 1:1, with a dark height line
  every 2 mm (1, 3, 5 ... mm above the bed), so a slope shows as lines crowding and a flat top as no lines at all.
- ``contact``: the insole from above, each point coloured by how far the scanned sole is above the insole's top
  there (the *gap*): touching (as designed, ``relief_mm`` under the sole) to far off, and where the top would stand
  higher than the sole (pressing in). Measured per zone too (``zones``), so a flat midfoot is a number, not a
  feeling: the share of each zone where the gap is over ``GAP_MM`` (or the limit the review spec gives).
- ``sections``: the insole cut straight across at five places along it, with the sole's line drawn over each cut,
  seen from behind the heel; and ``arch``: cut lengthwise along the inner half of the foot, under the arch, with the
  sole's line along it. A reference insole (another build for the same scan, e.g. the one before) is drawn as a
  dark outline over both, so what changed shows.

Nothing here changes the insole: pictures and numbers only. The sole is the scan as the generator read it, placed as
the studio's 3-D preview places it (insole.sole_in_place): an unloaded sole-up scan, so under the foot's weight the
real sole sits lower and wider; the gap is how far the top is from the *scanned* sole, the shape it was made from.
"""

from __future__ import annotations

import numpy as np

GRID_MM = 1.0               # the contact map's grid
GAP_MM = 3.0                # a gap over this is "not touching": the top is designed relief_mm (1 mm) under the sole,
                            # so 3 mm is 2 mm further off than designed (a judgment; see docs/review-rejections.md)
FAR_MM = 5.0                # a gap over this is "far off" (the contact map's red)
PRESS_MM = 1.0              # the top this much or more above the scanned sole is "pressing in"
EDGE_IN_MM = 5.0            # zones leave out the rim of the footprint this wide: there the foot curves up its sides
                            # and the insole's edge rounds down, so a big gap is the shape of both, not a flat top
LINE_EVERY_MM = 2.0         # the views' height lines
SECTION_SHARES = (0.15, 0.30, 0.40, 0.50, 0.70)   # where the cross-sections cut, as shares of the foot's length
SECTION_PX_PER_MM = 4.0
VIEW_MM_PER_PX = 0.3

# Zones along the foot's own length (shares from the back of the heel, as the generator's own shares are: its
# forefoot cap starts at 62%, insole forefoot_from; the arch wall may reach a little way into the ball zone, fading
# out by forefoot_full_at, 72%) and across (inner/outer half of the foot there). A shoe's or the
# generic outline runs past the toes, so shares of the insole's length would slide the midfoot into the forefoot
MIN_ZONE_POINTS = 200       # a zone with fewer grid points (mm2) under the sole than this isn't measured
MIN_EDGE_POINTS = 100       # a zone's edge band with fewer points (mm2) over the insole's bed outline isn't measured
BED_MM = 0.6                # the insole's underside this low or lower is standing on the bed: its outline in the shoe
EDGE_DESIGNED_MM = 4.0      # the generator thins the base and rounds the top this close to the outline on purpose
                            # (insole.InsoleParams edge_bevel_mm and edge_roll_mm, both 4 mm): the edge isn't judged there
CEILING_TOL_MM = 1.0        # with a ceiling (zones edge_rise_mm), the top within this of it counts as reaching it
                            # (the designed top sits relief_mm, 1 mm, under what it follows)
EDGE_AT_OUTLINE_SHARE = 0.75  # a zone's rim this much or more at or past the outline is the shoe's limit, not measured
ZONES = (("heel", 0.00, 0.22, None), ("midfoot_inner", 0.22, 0.62, "inner"), ("midfoot_outer", 0.22, 0.62, "outer"),
         ("ball", 0.62, 0.80, None))
ZONE_LABELS = dict(heel="heel", midfoot_inner="inner midfoot (arch)", midfoot_outer="outer midfoot", ball="ball")

# (name, where from, the direction from the insole to the camera for a RIGHT foot, in the insole's frame: x forward,
# y the foot's left, z up; a left foot's inner side is -y, so views() turns y over for it)
VIEWS = (
    ("above_inner", "from above, on the inner (arch) side, from behind", (-0.35, 0.75, 0.60)),
    ("above_outer", "from above, on the outer side, from behind", (-0.35, -0.75, 0.60)),
    ("heel", "from behind the heel, a little above", (-1.0, 0.0, 0.30)),
    ("inner_low", "low along the inner (arch) side, square to it", (0.0, 1.0, 0.10)),
    ("toes", "from in front of the toes, above", (1.0, 0.0, 0.40)),
)

INSOLE_RGB = np.array([0.95, 0.62, 0.35])
LINE_RGB = np.array([0.45, 0.22, 0.08])
SOLE_RGB = (30, 90, 200)
REF_RGB = (40, 40, 40)
PURPLE, GREEN, YELLOW, ORANGE, RED = (150, 60, 190), (60, 170, 80), (200, 210, 70), (240, 170, 40), (210, 50, 40)


def gap_colours(gap_mm: float = GAP_MM) -> tuple:
    """(gap up to this many mm, colour) for the contact map, the "not touching" limit at ``gap_mm``."""
    return ((-PRESS_MM, PURPLE),                  # pressing in
            (min(2.0, gap_mm), GREEN),            # touching (relief_mm 1 mm, give or take)
            (gap_mm, YELLOW),                     # close
            (max(FAR_MM, gap_mm), ORANGE),        # not touching
            (np.inf, RED))                        # far off


GAP_COLOURS = gap_colours()
NO_FOOT_RGB = (205, 205, 205)        # insole with no scanned sole over it (round the edge, past the toes)


def inner_sign(foot: str) -> float:
    """+1 where the inner (big-toe, arch) side is toward +y in the insole's frame (y the foot's left): a right foot."""
    return 1.0 if foot == "right" else -1.0


# ---------------------------------------------------------------------------
# heights on a grid
# ---------------------------------------------------------------------------
def _first_hit(mesh, X, Y, from_z: float, dz: float) -> np.ndarray:
    """The z where a vertical ray from ``from_z`` going ``dz`` (+1 up, -1 down) first meets ``mesh``, per grid point
    (nan where it misses)."""
    o = np.c_[X.ravel(), Y.ravel(), np.full(X.size, from_z)]
    d = np.tile([0.0, 0.0, dz], (X.size, 1))
    loc, ray, _ = mesh.ray.intersects_location(o, d, multiple_hits=False)
    z = np.full(X.size, np.nan)
    z[ray] = loc[:, 2]
    return z.reshape(X.shape)


def grid(mesh, sole=None, step: float = GRID_MM) -> dict:
    """The insole's top (looking down) and the sole's underside (looking up) on one grid over the insole: X, Y,
    top, sole, gap = sole - top (nan where either is missing), and bed: where the insole's underside stands on the
    printer bed (within BED_MM of it), which is its outline in the shoe (the arch wall leans out past it higher up)."""
    lo, hi = mesh.bounds
    xs = np.arange(np.floor(lo[0]), hi[0] + step, step)
    ys = np.arange(np.floor(lo[1]), hi[1] + step, step)
    X, Y = np.meshgrid(xs, ys)
    top = _first_hit(mesh, X, Y, hi[2] + 50.0, -1.0)
    under = _first_hit(sole, X, Y, -50.0, 1.0) if sole is not None else np.full(X.shape, np.nan)
    bottom = _first_hit(mesh, X, Y, lo[2] - 50.0, 1.0)
    with np.errstate(invalid="ignore"):
        bed = np.isfinite(bottom) & (bottom <= lo[2] + BED_MM)
    return dict(X=X, Y=Y, xs=xs, ys=ys, top=top, sole=under, gap=under - top, bed=bed, step=float(step))


def _span(g: dict, along=None) -> tuple[float, float]:
    """The length the zones and cuts are shares of: ``along`` (the foot's own, insole report "base_taper_x_mm"), or,
    for an insole that didn't record it, the insole's own."""
    if along is not None:
        return float(along[0]), float(along[1])
    ok = np.isfinite(g["top"])
    return float(g["X"][ok].min()), float(g["X"][ok].max())


def zones(g: dict, foot: str, along=None, gap_mm: float = GAP_MM, edge_rise_mm: dict | None = None) -> dict:
    """Per zone (ZONES, shares of ``along``: _span): how much of it the scanned sole is over (``points``, one per
    mm2), and of that, the share where the gap is over ``gap_mm`` (``off``), over FAR_MM or ``gap_mm`` if more
    (``far``: the contact map's red), the share pressing
    in (top PRESS_MM or more above the sole), the median gap. Only points EDGE_IN_MM or more inside the footprint
    (where the sole is over the insole) count, so the sides' natural curve doesn't. Inner/outer: which side of the
    footprint's middle at that x (each x on the grid has its own). A zone with fewer than MIN_ZONE_POINTS gets
    ``points`` alone: not measured.

    Each zone also gets ``edge``: the rim left out above (the foot's footprint, holes in the scan filled, within
    EDGE_IN_MM of its edge, where the foot curves up its sides), judged only where it is over the insole's outline on
    the bed (``g["bed"]``) and more than EDGE_DESIGNED_MM inside it, past the bevel the generator puts there on
    purpose. ``off`` there is the share more than ``gap_mm`` under the sole. The snug 28 Oct first print comes up the
    forefoot's sides; the shoe-shaped prints are flat there (see docs/review-rejections.md for scan 2349's numbers).
    Under MIN_EDGE_POINTS judged: ``points`` alone, plus ``outside``: True when the rim was seen and at least
    EDGE_AT_OUTLINE_SHARE of it lies past the insole's outline or within its designed bevel (a foot as wide as the
    shoe there, or wider: the shoe's limit, not the insole's). Points of the rim with no sole seen (a filled hole in
    the scan) aren't judged. Distances use the grid's own step (``g["step"]``).

    ``edge_rise_mm`` (zone -> mm, or one number for every zone): in that zone the edge only has to come up this far
    above the top along the foot's middle (the base there, per x column): where the sole stands higher, the edge
    counts as met once the top is within CEILING_TOL_MM of that ceiling. Brandon,
    9 Dec 2026: the ball's sides come up no more than the stock insole's 5.3 mm, because the unloaded scan's ball
    edges (8.6-9.0 mm on scan 2349) spread flat under weight and a ridge there would sit under the big toe's joint."""
    from scipy import ndimage

    X, Y, gap = g["X"], g["Y"], g["gap"]
    step = float(g.get("step", GRID_MM))
    has = np.isfinite(gap)
    core = ndimage.binary_erosion(has, iterations=max(1, int(round(EDGE_IN_MM / step))))
    # the foot's rim: a hole in the scanned sole isn't an edge of the foot (filled); distance to the nearest point
    # off the footprint, so the rim is EDGE_IN_MM wide whichever way the edge runs across the grid; the grid padded
    # with a ring off the footprint, so a foot running past the insole's bounds has its rim there (past the outline)
    pad = lambda a: np.pad(a, 1, constant_values=False)  # noqa: E731
    foot_print = ndimage.binary_fill_holes(np.isfinite(g["sole"]))
    rim_band = foot_print & (ndimage.distance_transform_edt(pad(foot_print))[1:-1, 1:-1] * step <= EDGE_IN_MM)
    judged = rim_band & (ndimage.distance_transform_edt(pad(g["bed"]))[1:-1, 1:-1] * step > EDGE_DESIGNED_MM)
    seen = np.isfinite(gap)   # a filled hole in the scan is part of the rim, but with no sole seen it isn't judged
    x0, x1 = _span(g, along)
    length = x1 - x0
    # the footprint's middle at each x (column), so inner and outer split along the foot, not along y = 0
    mid = np.full(X.shape[1], np.nan)
    for j in range(X.shape[1]):
        ys = Y[has[:, j], j]
        if len(ys):
            mid[j] = 0.5 * (ys.min() + ys.max())
    s = inner_sign(foot)
    out = {}
    with np.errstate(invalid="ignore"):
        inner = (Y - mid[None, :]) * s > 0
        apart = gap > gap_mm
    # how far each zone's edge has to come up: a number applies to every zone, a dict per zone
    rises = ({z[0]: float(edge_rise_mm) for z in ZONES} if isinstance(edge_rise_mm, (int, float))
             else {k: float(v) for k, v in (edge_rise_mm or {}).items()})
    base_col = np.full(X.shape[1], np.nan)
    if rises:
        near_middle = np.isfinite(g["top"]) & (np.abs(Y - mid[None, :]) <= 10.0)
        for j in range(X.shape[1]):
            t = g["top"][near_middle[:, j], j]
            if len(t):
                base_col[j] = np.median(t)
    for name, a, b, side in ZONES:
        sel = (X >= x0 + a * length) & (X < x0 + b * length)
        if side is not None:
            sel &= inner if side == "inner" else ~inner
        v = gap[sel & core]
        out[name] = (dict(points=int(len(v)), off=round(float((v > gap_mm).mean()), 3),
                          far=round(float((v > max(FAR_MM, gap_mm)).mean()), 3), pressing=round(float((v <= -PRESS_MM).mean()), 3),
                          median_gap_mm=round(float(np.median(v)), 1))
                     if len(v) >= MIN_ZONE_POINTS else dict(points=int(len(v))))
        e = apart[sel & judged & seen]
        rise = rises.get(name)
        if rise is not None:
            # the base along the foot's middle, per x column (the base tapers and the arch's fill fades along the
            # ball); the edge is off only where the sole is more than gap_mm above the top AND the top is more than
            # CEILING_TOL_MM under the ceiling, so the gap allowance isn't stacked on the ceiling (a flat ball capped
            # 3 mm up under a 9 mm edge must still be off)
            ceiling = base_col[None, :] + float(rise)
            with np.errstate(invalid="ignore"):
                e = ((gap > gap_mm) & (ceiling - g["top"] > CEILING_TOL_MM))[sel & judged & seen]
        if len(e) >= MIN_EDGE_POINTS:
            out[name]["edge"] = dict(points=int(len(e)), off=round(float(e.mean()), 3))
        else:
            # at the outline only when the rim was seen and nearly all of it (EDGE_AT_OUTLINE_SHARE) lies at or past
            # the outline: a few judged points all off the foot beside a bevel band are not "the shoe's limit"
            at_outline = int((sel & rim_band & ~judged).sum())
            out[name]["edge"] = dict(points=int(len(e)), outside=bool(
                at_outline >= MIN_EDGE_POINTS and len(e) <= (1 - EDGE_AT_OUTLINE_SHARE) * (at_outline + len(e))))
    return out


# ---------------------------------------------------------------------------
# pictures
# ---------------------------------------------------------------------------
def _camera(toward):
    t = np.asarray(toward, float)
    t /= np.linalg.norm(t)
    r = np.cross([0.0, 0.0, 1.0], t)   # the picture's right: z stays up in every view
    return t, r / np.linalg.norm(r)


def views(mesh, foot: str) -> list[tuple[str, str, np.ndarray]]:
    """(name, where from, RGB) for each of VIEWS: the insole lit from one lamp, 1:1, a dark line every
    LINE_EVERY_MM of height (1, 3, 5 ... mm above the bed). The cameras' sides are the foot's own: for a left foot
    the inner side is -y, so each camera's y is turned over."""
    from .pictures import shaded_view, surface_points

    P, N = surface_points(mesh, per_mm2=30.0)
    z = P[:, 2] - P[:, 2].min()
    # lines at 1, 3, 5 ... mm (LINE_EVERY_MM apart, half a step up), not on a nearly level patch: a level top
    # standing right at a line's height (the toes' 2 mm base) would be painted dark all over, which says nothing
    off = z - LINE_EVERY_MM / 2
    on_line = (np.abs(off - LINE_EVERY_MM * np.round(off / LINE_EVERY_MM)) < 0.12) & (np.abs(N[:, 2]) < 0.995)
    colours = np.where(on_line[:, None], LINE_RGB, INSOLE_RGB)
    out = []
    for name, where, toward in VIEWS:
        t, r = _camera(np.asarray(toward, float) * [1.0, inner_sign(foot), 1.0])
        out.append((name, where, shaded_view(P, N, t, r, VIEW_MM_PER_PX, tuple(INSOLE_RGB), colours=colours)))
    return out


def contact_map(g: dict, foot: str, px_per_mm: float = 2.0, along=None, gap_mm: float = GAP_MM) -> np.ndarray:
    """The insole from above (heel at the left, the foot's left at the top, as top.png), each grid point coloured by
    its gap (gap_colours); grey where no sole is over the insole. Thin black lines across mark the zones' ends
    (ZONES, shares of ``along``), and a dotted one the footprint's middle line between inner and outer."""
    X, top, gap = g["X"], g["top"], g["gap"]
    k = int(round(px_per_mm * GRID_MM))
    rgb = np.full(top.shape + (3,), 255, np.uint8)
    rgb[np.isfinite(top)] = NO_FOOT_RGB
    lo = -np.inf
    for hi, col in gap_colours(gap_mm):
        rgb[np.isfinite(gap) & (gap > lo) & (gap <= hi)] = col
        lo = hi
    x0, x1 = _span(g, along)
    for share in sorted({a for _, a, _, _ in ZONES} | {b for _, _, b, _ in ZONES}):
        j = int(np.argmin(np.abs(g["xs"] - (x0 + share * (x1 - x0)))))
        rgb[np.isfinite(top[:, j]), j] = 0
    has = np.isfinite(gap)
    for j in range(X.shape[1]):
        rows = np.flatnonzero(has[:, j])
        if len(rows) and j % 3 == 0:
            rgb[(rows.min() + rows.max()) // 2, j] = 0
    rgb = rgb[::-1]                                   # y up: the foot's left at the top
    return np.repeat(np.repeat(rgb, k, 0), k, 1)


def _segments(mesh, origin, normal):
    from trimesh import intersections

    return intersections.mesh_plane(mesh, plane_normal=normal, plane_origin=origin)


def _cut(mesh, at: float, axis: int):
    """The insole cut by the plane square to ``axis`` (0: across, at x = at; 1: lengthwise, at y = at), as one
    shapely shape in (along the cut, z): the cut's closed loops, holes kept (trimesh's own section)."""
    import shapely

    normal = np.eye(3)[axis]
    path = mesh.section(plane_origin=normal * at, plane_normal=normal)
    if path is None:
        return None
    other = 1 - axis
    to_2d = np.zeros((4, 4))
    to_2d[0, other] = to_2d[1, 2] = to_2d[2, axis] = to_2d[3, 3] = 1.0
    to_2d[2, 3] = -at
    flat, _ = path.to_2D(to_2D=to_2d, check=False)
    polys = list(flat.polygons_full)
    return shapely.union_all(polys) if polys else None


def _sole_line(sole, at: float, axis: int, u: np.ndarray) -> np.ndarray:
    """The sole's underside along the cut: at each of ``u`` (along the cut), the lowest z of the sole there."""
    if sole is None:
        return np.full(len(u), np.nan)
    normal = np.eye(3)[axis]
    seg = _segments(sole, normal * at, normal)
    other = 1 - axis
    z = np.full(len(u), np.inf)
    step = float(u[1] - u[0]) if len(u) > 1 else 1.0
    for a, b in seg:
        n = max(2, int(abs(b[other] - a[other]) / step * 2) + 2)
        t = np.linspace(0, 1, n)
        pu, pz = a[other] + t * (b[other] - a[other]), a[2] + t * (b[2] - a[2])
        idx = np.clip(np.round((pu - u[0]) / step).astype(int), 0, len(u) - 1)
        ok = (pu >= u[0] - step) & (pu <= u[-1] + step)
        np.minimum.at(z, idx[ok], pz[ok])
    return np.where(np.isfinite(z), z, np.nan)


def _draw_cut(mesh, sole, at, axis, u_lo, u_hi, z_hi, flip: bool, reference=None, px: float = SECTION_PX_PER_MM,
              gap_mm: float = GAP_MM):
    """One cut as a picture: the insole filled, the gap over ``gap_mm`` between its top and the sole shaded red, the
    sole's line in blue, the reference's outline (if any) in dark grey, a light grid every 10 mm. ``flip`` mirrors
    it left to right (cross-sections are seen from behind the heel: the foot's left on the left)."""
    import shapely

    u = np.arange(u_lo, u_hi, 1.0 / px)
    zz = np.arange(-1.0, z_hi, 1.0 / px)[::-1]
    U, Z = np.meshgrid(u, zz)
    rgb = np.full(U.shape + (3,), 255, np.uint8)
    for k in range(int(np.ceil(u_lo / 10)), int(u_hi / 10) + 1):    # grid every 10 mm
        rgb[:, np.argmin(np.abs(u - 10 * k))] = 232
    for k in range(0, int(z_hi / 10) + 1):
        rgb[np.argmin(np.abs(zz - 10 * k)), :] = 232
    rgb[np.argmin(np.abs(zz)), :] = 120                              # the bed
    poly = _cut(mesh, at, axis)
    inside = shapely.contains_xy(poly, U, Z) if poly is not None else np.zeros(U.shape, bool)
    rgb[inside] = (INSOLE_RGB * 255).astype(np.uint8)
    top = np.where(inside.any(0), zz[np.argmax(inside, 0)], np.nan)  # the insole's top in each column
    line = _sole_line(sole, at, axis, u)
    gapcol = np.isfinite(line) & np.isfinite(top) & (line - top > gap_mm)
    shade = (Z < line[None, :]) & (Z > top[None, :]) & gapcol[None, :]
    rgb[shade] = (245, 190, 180)
    if reference is not None:
        rp = _cut(reference, at, axis)
        if rp is not None:
            edge = shapely.contains_xy(rp.boundary.buffer(0.45 / px * 2), U, Z)
            rgb[edge] = REF_RGB
    cols = np.flatnonzero(np.isfinite(line))
    rows = np.clip(np.round((zz[0] - line[cols]) * px).astype(int), 0, len(zz) - 1)
    for d in (-1, 0, 1):
        rgb[np.clip(rows + d, 0, len(zz) - 1), cols] = SOLE_RGB
    return rgb[:, ::-1] if flip else rgb


def sections(mesh, sole=None, reference=None, along=None, gap_mm: float = GAP_MM) -> tuple[np.ndarray, list[dict]]:
    """The insole cut straight across at SECTION_SHARES of the foot's length (``along``; the insole's, if not
    given), stacked heel cut at the top, each seen from behind the heel (the foot's left on the left), 1:1, all at
    one scale and over one width. With where each cut is (mm from the insole's heel end) and the insole's top
    there at its highest."""
    lo, hi = mesh.bounds
    x0, x1 = (float(along[0]), float(along[1])) if along is not None else (lo[0], hi[0])
    zmax = max(hi[2], (sole.bounds[1][2] if sole is not None else 0)) + 4.0
    zmax = min(zmax, hi[2] + 25.0)
    rows, info = [], []
    for share in SECTION_SHARES:
        at = x0 + share * (x1 - x0)
        img = _draw_cut(mesh, sole, at, 0, lo[1] - 4, hi[1] + 4, zmax, flip=True, reference=reference, gap_mm=gap_mm)
        rows += [img, np.full((6, img.shape[1], 3), 255, np.uint8), np.zeros((2, img.shape[1], 3), np.uint8),
                 np.full((6, img.shape[1], 3), 255, np.uint8)]
        poly = _cut(mesh, at, 0)
        info.append(dict(share=share, at_mm=round(float(at - lo[0]), 1),
                         top_mm=round(float(poly.bounds[3]), 1) if poly is not None else None))
    return np.vstack(rows[:-3]), info


def arch_line_y(g: dict, foot: str, along=None) -> float:
    """Where to cut lengthwise: a straight line along the inner half of the foot, halfway between the footprint's
    middle and its inner edge over the midfoot (the median of that halfway point over 22-62% of the length), so it
    runs under the arch where the foot is, not along the rim of the arch wall outside it. The footprint is where
    the sole is over the insole; with no sole, the insole's own top."""
    X, Y = g["X"], g["Y"]
    ok = np.isfinite(g["top"])
    foot_there = np.isfinite(g["gap"]) if np.isfinite(g["gap"]).any() else ok
    x0, x1 = _span(g, along)
    s = inner_sign(foot)
    half = []
    for j in range(X.shape[1]):
        x = g["xs"][j]
        ys = Y[foot_there[:, j], j]
        if len(ys) and x0 + 0.22 * (x1 - x0) <= x <= x0 + 0.62 * (x1 - x0):
            mid, edge = 0.5 * (ys.min() + ys.max()), (ys.max() if s > 0 else ys.min())
            half.append(0.5 * (mid + edge))
    return float(np.median(half)) if half else float(np.median(Y[ok]))


def arch(mesh, g: dict, foot: str, sole=None, reference=None, along=None,
         gap_mm: float = GAP_MM) -> tuple[np.ndarray, float]:
    """The insole cut lengthwise along the inner half of the foot (arch_line_y), heel at the left, 1:1, with the
    sole's line: the arch support's rise and fall along the foot."""
    lo, hi = mesh.bounds
    y = arch_line_y(g, foot, along)
    zmax = min(max(hi[2], (sole.bounds[1][2] if sole is not None else 0)) + 4.0, hi[2] + 25.0)
    return _draw_cut(mesh, sole, y, 1, lo[0] - 4, hi[0] + 4, zmax, flip=False, reference=reference, gap_mm=gap_mm), y


# ---------------------------------------------------------------------------
# all of it
# ---------------------------------------------------------------------------
def look(mesh, foot: str, sole=None, reference=None, along=None, gap_mm: float = GAP_MM,
         edge_rise_mm: dict | None = None) -> dict:
    """Every picture and measure above for one insole (``mesh``, in its own frame), the ``sole`` placed beside it
    (insole.sole_in_place; None: pictures without the foot, no zones), an optional ``reference`` insole in the same
    frame, ``along``: the foot's own length (x from, x to; insole report "base_taper_x_mm") that zones and cuts are
    shares of, the "not touching" limit, and how far each zone's edge has to come up (zones). Returns pictures (name -> RGB), the views' captions, the zones, the
    cuts, where the arch cut is, and the limit and length used."""
    g = grid(mesh, sole)
    pics = {f"view-{name}": img for name, _, img in views(mesh, foot)}
    sec, cuts = sections(mesh, sole, reference, along, gap_mm)
    pics["sections"] = sec
    pics["arch"], arch_y = arch(mesh, g, foot, sole, reference, along, gap_mm)
    out = dict(pictures=pics, captions={f"view-{n}": w for n, w, _ in VIEWS}, cuts=cuts, arch_cut_y_mm=round(arch_y, 1),
               gap_mm=gap_mm, along_mm=[round(float(v), 1) for v in along] if along is not None else None,
               edge_rise_mm=edge_rise_mm)
    if sole is not None:
        pics["contact"] = contact_map(g, foot, along=along, gap_mm=gap_mm)
        out["zones"] = zones(g, foot, along, gap_mm, edge_rise_mm)
    return out


def zone_text(z: dict) -> str:
    """One line: each zone's share not touching."""
    return "; ".join(f"{ZONE_LABELS[k]} {v['off']:.0%}" for k, v in z.items() if "off" in v)
