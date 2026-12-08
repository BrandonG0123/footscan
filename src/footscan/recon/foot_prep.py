"""A foot scan from the iPhone app (Object Capture), made ready for the insole generator.

Object Capture hands over a model in metres with Y up (the phone's motion
sensors know where gravity is), placed and turned however the capture
happened to start, often with the lower leg and a patch of floor in it.
``footscan insole`` wants the mat frame: millimetres, Z up, the floor at
z = 0, toes toward +y. Four steps, each recorded:

1. **Level** (imported.to_floor_frame): Y up becomes Z up. If the scan kept
   the floor round the foot, that floor is found as the biggest flat surface
   everything stands on, levelled exactly and cut away. If it didn't, the
   foot's lowest scanned points are taken as the floor, trusting gravity
   for level. A coarse phone model is then split to 2 mm triangles (adds
   points, not shape) so the steps below work by area, not vertex luck.
2. **Which way the foot points**: the footprint's length (the line its
   filled outline is spread along most, as plantar.long_axis) gives the line. The end the leg stands over
   is the heel. With no leg in the scan, the taller end is the heel (the
   ankle and the back of the foot stand higher than the toes).
3. **Turn** so the toes point along +y, footprint centred on the mat.
4. **Trim the lower leg**: everything above ``LEG_TRIM_MM`` goes. The insole
   uses only the bottom 30 mm, and without the leg the scan is smaller, and
   no shin can be mistaken for part of the foot.

The bottom of the foot is what the insole is made from, and a foot resting
on the floor hides it. Two kinds of scan show it instead (``PREPARE``):

- **sole up** (``prepare_sole_up``): lying face down, knee bent, the sole
  facing the ceiling. Nothing presses on the foot, so the arch reads as
  high as it is unloaded (the generator's caps still apply).
- **foam print** (``prepare_impression``): the dent a foot leaves in a foam
  impression box, scanned from above. Partly loaded, and the print holds
  still for as long as the scan takes; its depth can be checked with
  calipers.
"""

from __future__ import annotations

import numpy as np

from . import completeness, imported, plantar

LEG_TRIM_MM = 70.0          # keep the foot, drop the leg above about ankle height
FOOTPRINT_BAND_MM = 12.0
LEG_MIN_HEIGHT_MM = 90.0    # a leg reaches well above the foot itself
LEG_MIN_AREA_MM2 = 1500.0   # that much surface above it is a leg (a 20 mm stub of shin is about 3500)
MAT_CENTRE = (100.0, 150.0)
DENSIFY_MM = 2.0


class FootPrepError(ValueError):
    pass


def _yaw(angle: float) -> np.ndarray:
    T = np.eye(4)
    c, s = np.cos(angle), np.sin(angle)
    T[:2, :2] = [[c, -s], [s, c]]
    return T


def _shift(x: float, y: float, z: float) -> np.ndarray:
    T = np.eye(4)
    T[:3, 3] = [x, y, z]
    return T


def _move(mesh, T, track: list) -> None:
    """Apply the 4 x 4 transform ``T`` to ``mesh`` and to the running total in ``track[0]``.

    The total (scan as handed over -> mat frame) goes into the decisions as
    ``to_mat``: the studio's preview lays the scan and the insole together
    with it, and the benchmark checks every point against the true shape."""
    mesh.apply_transform(T)
    track[0] = T @ track[0]


def _up_turn(up: str) -> np.ndarray:
    if up not in imported.UP:
        raise ValueError(f"up must be one of {sorted(imported.UP)}")
    T = np.eye(4)
    T[:3, :3] = imported.UP[up]
    return T


def _densify(placed, info):
    """The phone builds a coarse model (points ~5 mm apart); split its triangles
    to 2 mm so the footprint and the leg are found by area, not by luck.
    Linear: it adds points, not shape."""
    import trimesh

    if len(placed.faces) and np.median(placed.edges_unique_length) > DENSIFY_MM:
        v, f = trimesh.remesh.subdivide_to_size(placed.vertices, placed.faces, max_edge=DENSIFY_MM)
        placed = trimesh.Trimesh(v, f, process=True)
        info["densified_to_mm"] = DENSIFY_MM
    return placed


NOISE_PROBE_MM = 4.0          # the noise is read as what's left over from smooth patches this wide
NOISY_SCAN_MM = 0.15          # noise above this is smoothed out; below it the scan is left exactly as it is
DENOISE_SIGMA_MM = 4.0        # the blur for a noisy scan: far smaller than an arch (40 mm and more across)
ROUGH_SCAN_MM = 0.5           # surface noise above this: see plausibility()


def _blur(mesh, sigma_mm: float):
    """Blur the surface over about ``sigma_mm`` (a Gaussian along the skin), whatever the triangle size.

    Repeated neighbour-averaging: each round moves every point half way to
    the average of its neighbours, which spreads it like a Gaussian whose
    width grows with the number of rounds and the triangle size. Bumps much
    smaller than ``sigma_mm`` go; the shape stays, except that tight curves
    flatten by about sigma^2 / (2 x their radius): 0.15 mm on a heel pad
    curving at 30 mm, for a 3 mm blur. Points on an open edge (a print's
    rim, a cut) are smoothed too (held still, their noise would stick out
    of the outline); averaging only ever pulls them slightly inward.
    """
    import trimesh
    import trimesh.smoothing

    m = mesh.copy()
    if not len(m.faces):
        return m
    edge = float(np.median(m.edges_unique_length))
    rounds = int(np.clip(np.ceil(4.0 * (sigma_mm / max(edge, 1e-3)) ** 2), 1, 2000))
    L = trimesh.smoothing.laplacian_calculation(m, equal_weight=True)
    V = np.array(m.vertices, dtype=float)
    for _ in range(rounds):
        V = 0.5 * V + 0.5 * L.dot(V)
    m.vertices = V
    return m


def _surface_noise(m, radius_mm: float = NOISE_PROBE_MM, samples: int = 3000, seed: int = 0) -> float:
    """Scan noise (mm, a standard deviation), however curved the surface is.

    Round a sample of points, the surface within ``radius_mm`` is fitted
    with a smooth curved patch (a quadratic, in the patch's own frame, its
    normal from the points' least spread). A clean surface, flat or curved,
    fits almost exactly; what's left over is noise. Robust over the samples
    (1.48 x the median leftover, which is the standard deviation for random
    noise; edges and corners, which don't fit, are few). Measured this way,
    a smoothly curved heel isn't mistaken for a noisy one, which a
    smooth-and-compare measure does (smoothing pulls curves inward).
    """
    from scipy.spatial import cKDTree

    V = np.asarray(m.vertices)
    if len(V) < 50:
        return 0.0
    tree = cKDTree(V)
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(V), size=min(samples, len(V)), replace=False)
    res = []
    for i, nb in zip(idx, tree.query_ball_point(V[idx], radius_mm)):
        if len(nb) < 15:
            continue
        P = V[nb] - V[i]
        w, E = np.linalg.eigh(P.T @ P)
        u, v, h = P @ E[:, 2], P @ E[:, 1], P @ E[:, 0]  # in-plane, in-plane, along the normal
        A = np.c_[np.ones(len(nb)), u, v, u * u, u * v, v * v]
        coef, *_ = np.linalg.lstsq(A, h, rcond=None)
        r = h - A @ coef
        res.append(r * np.sqrt(len(nb) / (len(nb) - 6)))  # six numbers fitted: leftovers read a little small
    if not res:
        return 0.0
    return float(1.4826 * np.median(np.abs(np.concatenate(res))))


def _denoise(m, info):
    """Smooth out scan speckle if the scan has any; records how rough it was (``_surface_noise``).

    A scan under ``NOISY_SCAN_MM`` is left exactly as it is. A noisier one
    is blurred over ``DENOISE_SIGMA_MM``: otherwise the insole would copy
    the noise's bumps into its surface.
    """
    noise = _surface_noise(m)
    info["surface_noise_mm"] = round(noise, 2)
    if noise <= NOISY_SCAN_MM:
        info["denoised"] = "no: the scan's surface is clean"
        return m
    info["denoised"] = f"blurred over about {DENOISE_SIGMA_MM} mm to take out scan speckle"
    return _blur(m, DENOISE_SIGMA_MM)


def _pieces(mesh, reaches_z: float | None = None):
    """Connected pieces as face masks, biggest (by area) first, with their areas.

    With ``reaches_z``, only pieces that reach up to that height (with any corner) count."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(mesh.faces)
    adj = mesh.face_adjacency
    g = coo_matrix((np.ones(len(adj)), (adj[:, 0], adj[:, 1])), shape=(n, n))
    count, label = connected_components(g, directed=False)
    areas = np.bincount(label, weights=mesh.area_faces, minlength=count)
    if reaches_z is not None:
        # by each triangle's highest corner, not its centre: a coarse print's wall triangles reach
        # the foam's top with their corners while their centres sit well below it
        top = np.full(count, -np.inf)
        np.maximum.at(top, label, mesh.vertices[mesh.faces][:, :, 2].max(axis=1))
        areas[top < reaches_z] = 0.0
    order = [i for i in np.argsort(areas)[::-1] if areas[i] > 0]
    return [(label == i, float(areas[i])) for i in order]


def _largest_piece(mesh, reaches_z: float | None = None):
    """The biggest connected piece by area (drops stray bits the scan picked up).

    With ``reaches_z``, only pieces that reach up to that height count.
    Returns (piece, second-biggest area / biggest area)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(mesh.faces)
    adj = mesh.face_adjacency
    g = coo_matrix((np.ones(len(adj)), (adj[:, 0], adj[:, 1])), shape=(n, n))
    count, label = connected_components(g, directed=False)
    if count <= 1:
        return mesh, 0.0
    areas = np.bincount(label, weights=mesh.area_faces, minlength=count)
    if reaches_z is not None:
        top = np.full(count, -np.inf)
        np.maximum.at(top, label, mesh.vertices[mesh.faces][:, :, 2].max(axis=1))
        areas[top < reaches_z] = 0.0
        if not areas.any():
            return mesh, 0.0  # nothing qualifies: the caller's own check says so
    order = np.argsort(areas)[::-1]
    out = mesh.copy()
    out.update_faces(label == order[0])
    out.remove_unreferenced_vertices()
    return out, float(areas[order[1]] / areas[order[0]])


REST_CONTACT_MM = 4.0      # rest_on_hull(by="contact"): the sole this close to a candidate floor stands on it
REST_FACING = 0.5          # ...counted where its surface faces that floor at least this squarely (cos)
REST_MAX_TIP_DEG = 55.0    # ...and only floors this close to square to the leg, which stands up in a sole scan: an
                           # ankle hangs the foot at most about SOLE_UP_MAX_TIP_DEG (50) off it. A floor along the leg
                           # would have the long side of the calf on it (the real legs-flat scan 2190: 399 mm "long")
REST_REFINE_DEG = 2.0      # ...then the face under the middle of what stands on it, if within this of the same plane


def _stood_on_area(normals, offsets, faces_c, faces_n, faces_a, candidates) -> np.ndarray:
    """For each hull face in ``candidates``: the area of the surface that faces it (``REST_FACING``) and lies within
    ``REST_CONTACT_MM`` of its plane."""
    out = np.zeros(len(candidates))
    for i in range(0, len(candidates), 64):  # in blocks: candidates x triangles distances at a time
        block = candidates[i:i + 64]
        n, d = normals[block], offsets[block]
        dist = -(faces_c @ n.T + d)  # >= 0: the hull holds every point on its inner side
        facing = (faces_n @ n.T) > REST_FACING
        out[i:i + 64] = ((dist < REST_CONTACT_MM) & facing).T @ faces_a
    return out


def _most_stood_on(normals, offsets, faces_c, faces_n, faces_a, candidates) -> int | None:
    """Of the hull faces ``candidates``, the one with the most of the sole on it (``_stood_on_area``). -> that
    face's index, or None.

    Coplanar hull faces (one flat facet split into triangles) are judged once: their planes are the same. A
    finely split scan has a few hundred thousand triangles and a curved one thousands of hull faces, so every
    face is first judged on 20,000 of the triangles (the same ones every time, picked by area), and the best
    eight again on all of them."""
    planes = np.round(np.c_[normals[candidates], offsets[candidates]], 6)
    _, first = np.unique(planes, axis=0, return_index=True)
    candidates = np.asarray(candidates)[np.sort(first)]
    # a triangle facing up can't face a floor within REST_MAX_TIP_DEG of down squarely enough to count
    keep = faces_n[:, 2] < np.cos(np.radians(180.0 - REST_MAX_TIP_DEG) - np.arccos(REST_FACING)) + 1e-9
    keep &= faces_a > 0  # a phone model can hold triangles of no area: they stand on nothing (and can't be picked)
    faces_c, faces_n, faces_a = faces_c[keep], faces_n[keep], faces_a[keep]
    if not len(faces_a) or not len(candidates):
        return None
    if len(faces_a) > 20000 and len(candidates) > 8:
        pick = np.random.default_rng(0).choice(len(faces_a), 20000, replace=False, p=faces_a / faces_a.sum())
        rough = _stood_on_area(normals, offsets, faces_c[pick], faces_n[pick], np.ones(len(pick)), candidates)
        candidates = candidates[np.argsort(-rough, kind="stable")[:8]]
    area = _stood_on_area(normals, offsets, faces_c, faces_n, faces_a, candidates)
    k = int(np.argmax(area))
    return int(candidates[k]) if area[k] > 0 else None


def _face_under(V, normals, simplices, c, candidates) -> int | None:
    """Of the hull faces ``candidates``, the steepest-down one straight below the point ``c`` (in V's own frame,
    z up), or None."""
    best, best_cos = None, -1.0
    for fi in candidates:
        n = normals[fi]
        tri = V[simplices[fi]]
        z = tri[0][2] - (n[0] * (c[0] - tri[0][0]) + n[1] * (c[1] - tri[0][1])) / n[2]
        q = np.array([c[0], c[1], z])
        v0, v1, v2 = tri[1] - tri[0], tri[2] - tri[0], q - tri[0]
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01
        if abs(den) < 1e-12:
            continue
        b1 = (d11 * d20 - d01 * d21) / den
        b2 = (d00 * d21 - d01 * d20) / den
        if b1 >= -1e-6 and b2 >= -1e-6 and b1 + b2 <= 1 + 1e-6 and -n[2] > best_cos:
            best, best_cos = int(fi), -n[2]
    return best


def rest_on_hull(mesh, by: str = "centre"):
    """Lay the foot on a flat floor the way it would rest on a table: no weight, no squashing.

    Wrap the scan in its convex hull (a rubber band round it) and pick one of
    the hull's underside faces. That face touches the lowest parts of the
    sole, normally the heel and the ball of the foot, and it becomes the
    floor: turned flat and set to z = 0. The arch stays up, as far above
    that floor as it really is. Run on the denoised scan (``_denoise``): on
    the benchmark (scripts/benchmark_prep.py) that leaves no measurable floor
    bias even with 1 mm of scan noise.

    Which face (``by``):

    - ``"centre"``: the one directly below the scan's centre (area-weighted),
      as a rigid object rests on a table. Fine for a foam print, whose centre
      is over the print.
    - ``"contact"`` (sole scans): the one the most of the sole stands on
      (``_most_stood_on``): where the heel and the ball of the foot both touch.
      A sole scan keeps up to 300 mm of shin, so its centre sits over the heel,
      and right under it are the small, steep facets of the heel's rounded
      underside. Which of those is under the centre turned on how the foot was
      held by a few degrees: the real left sole-up scan
      LIDAR_nwb_relaxed_L_20261027-151404-89df, turned up to 5 degrees before
      preparing, was laid on faces tipped 4 to 29 degrees, and read 228.5 to
      250.2 mm long (2026-11-25). The face the sole stands on is the same
      however the scan was turned.

    Returns (mesh, degrees it was tipped, 4 x 4 transform applied). Raises
    FootPrepError if nothing can be rested on: by "contact", no hull face
    within ``REST_MAX_TIP_DEG`` of square to the leg has any of the sole on it
    (the arrival check refuses the scan for it; it is not laid by the centre
    rule instead, which laid sole scans on their legs).
    """
    from scipy.spatial import ConvexHull

    m = mesh.copy()
    V = np.asarray(m.vertices)
    hull = ConvexHull(V)
    normals = hull.equations[:, :3]  # outward, unit length
    if by == "contact":
        down = np.nonzero(normals[:, 2] < -np.cos(np.radians(REST_MAX_TIP_DEG)))[0]
        C, N, A = m.triangles_center, m.face_normals, m.area_faces
        best = _most_stood_on(normals, hull.equations[:, 3], C, N, A, down) if len(down) else None
        if best is not None:
            # then, seen square to that face, the face straight under the middle of what stands on it: a flat sole
            # stands on its own facet exactly, not on a neighbour a hair off that takes in a little more of the
            # rounded edge (SYNTHETIC: 0.09 degrees on the benchmark's clean sole-up scans). Only a face within
            # REST_REFINE_DEG of it: the middle can lie under the arch, past the facet, where the hull's faces
            # climb toward something else (the toes), and a floor there stands on neither the heel nor the ball
            n, d = normals[best], hull.equations[best, 3]
            on = (-(C @ n + d) < REST_CONTACT_MM) & (N @ n > REST_FACING)
            R = imported._level(-n)
            mid = R @ np.average(C[on], axis=0, weights=A[on])
            turned = normals @ R.T
            near = down[turned[down, 2] < -np.cos(np.radians(REST_REFINE_DEG))]  # within that of the best face
            under = _face_under(V @ R.T, turned, hull.simplices, mid, near)
            face = best if under is None else under
            return _lay_on(m, V, normals[face], float(-normals[face][2]))
        raise FootPrepError(f"couldn't find what the sole stands on: nothing of the scan lies flat on a floor within "
                            f"{REST_MAX_TIP_DEG:.0f} degrees of square to the leg. Is the sole in the scan?")
    if by != "centre":
        raise ValueError(f"by must be 'centre' or 'contact', got {by!r}")
    w = m.area_faces
    c = (m.triangles_center * w[:, None]).sum(0) / w.sum()
    best = _face_under(V, normals, hull.simplices, c, np.nonzero(normals[:, 2] < -0.3)[0])
    if best is None:
        raise FootPrepError("couldn't find what the sole would rest on: is the sole in the scan?")
    return _lay_on(m, V, normals[best], float(-normals[best][2]))


def _lay_on(m, V, normal, cos_down: float):
    """``m`` turned so the hull face with outward ``normal`` is the floor, level at z = 0 (as ``rest_on_hull``
    returns it)."""
    R = imported._level(-normal)  # that face's downward normal -> straight down
    T = np.eye(4)
    T[:3, :3] = R
    T[2, 3] = -(V @ R.T)[:, 2].min()  # the floor: that face, now level, at z = 0
    m.apply_transform(T)
    return m, float(np.degrees(np.arccos(np.clip(cos_down, -1, 1)))), T


def _bowl_low(Q, keep_mm: float) -> np.ndarray | None:
    """The bottom of a contact area: a smooth bowl (z = quadratic in x, y) fitted to points Q
    by least squares, three times, each time keeping only the points where the last fit is
    within ``keep_mm`` of its lowest (a contact area's rising rim, where the sole curves up
    toward the edge, would otherwise tilt it). Returns the middle of what's left and the
    fitted height there: steadier than the fit's own lowest point, which slides to whichever
    edge a slight tilt favours. None if too few points.
    """
    for _ in range(3):
        if len(Q) < 30:
            return None
        c = Q[:, :2].mean(0)
        dx, dy = Q[:, 0] - c[0], Q[:, 1] - c[1]
        A = np.c_[np.ones(len(Q)), dx, dy, dx * dx, dx * dy, dy * dy]
        coef, *_ = np.linalg.lstsq(A, Q[:, 2], rcond=None)
        fit = A @ coef
        kept = Q[fit < fit.min() + keep_mm]
        if len(kept) < 30:
            break
        Q = kept
    c = Q[:, :2].mean(0)
    dx, dy = Q[:, 0] - c[0], Q[:, 1] - c[1]
    A = np.c_[np.ones(len(Q)), dx, dy, dx * dx, dx * dy, dy * dy]
    coef, *_ = np.linalg.lstsq(A, Q[:, 2], rcond=None)
    return np.array([c[0], c[1], coef[0]])  # coef[0]: the fitted height at the middle


UNLOADED_CONTACT_MM = 8.0  # an unloaded foot: look this far up for the heel and the ball of the foot
UNLOADED_MAX_TURN_DEG = 10.0
UNLOADED_UNDERSIDE_MM = 50.0  # an unloaded foot's whole underside, toes hanging up included, is below this
UNLOADED_TOES_UP_MM = (5.0, 15.0)  # ...longer than its contact areas by this (from, to) when the toes hang up
UNLOADED_MIN_TURN_DEG = 1.0  # a clean scan whose tripod is this close to its resting floor already stands level


def _settle_floor(placed, info, unloaded: bool = False) -> np.ndarray:
    """Put the floor where the foot would stand: through the heel and both sides of the ball. -> 4 x 4 transform.

    ``rest_on_hull`` lays the scan on its three lowest points. On a noisy
    scan those are specks of noise, a little below the skin and in random
    places: the floor sits low (every height reads high, by about 1.5 x the
    noise on the benchmark) and can tilt by a degree, a wedge of nearly
    2 mm across the foot, which a first fit must not have.

    So the floor is set from the tripod a foot stands on: the heel, and the
    inner and outer sides of the ball of the foot. The contact areas (the
    underside within a few noise-widths of the floor) are split into those
    three, each is fitted with a smooth bowl by least squares (which
    averages the noise out instead of picking its lowest speck), and the
    floor goes through the three bowls' lowest points. If a part has too
    few points, only the floor's height is corrected, from the parts there
    are. A clean, loaded scan (a foam print) is left exactly as it is.

    ``unloaded`` (a sole-up scan): always, clean or not. A relaxed foot with
    no weight on it rolls onto its outer edge, so its lowest points are the
    outer heel and the outer ball of the foot: resting it there tilts the
    whole sole, the inner side reading several mm high, a wedge (posting)
    built into the insole. Standing, the heel and both sides of the ball
    (the 1st and 5th metatarsal heads) are on the ground; the floor goes
    through those, looked for up to ``UNLOADED_CONTACT_MM`` above the first
    guess.
    """
    noise = info.get("surface_noise_mm", 0.0)
    if noise <= NOISY_SCAN_MM and not unloaded:
        return np.eye(4)
    V, N = placed.vertices, placed.vertex_normals
    band = max(3.0 * noise + 0.5, UNLOADED_CONTACT_MM) if unloaded else 3.0 * noise + 0.5
    contact = (N[:, 2] < -0.7) & (V[:, 2] < band)
    if contact.sum() < 60:
        return np.eye(4)
    P = V[contact]
    axis, _, _ = plantar.long_axis(P[:, :2])
    side = np.array([-axis[1], axis[0]])
    along = (P[:, :2] - P[:, :2].mean(0)) @ axis
    lo, L = along.min(), np.ptp(along)
    # Which end is the heel: the narrower one (a heel is about 2/3 as wide as the ball of the foot).
    # Measured from the heel, the heel pad is the back 35% and the ball of the foot 55-80% of the way
    # along: not the toes, which aren't part of what a foot stands on and, unloaded, hang at any angle.
    width_lo = np.ptp(P[along < lo + 0.3 * L][:, :2] @ side) if (along < lo + 0.3 * L).any() else 0.0
    width_hi = np.ptp(P[along > lo + 0.7 * L][:, :2] @ side) if (along > lo + 0.7 * L).any() else 0.0
    from_heel = (along - lo) if width_lo <= width_hi else (lo + L - along)
    if unloaded:
        # Toes hanging up are out of the contact band, so the contact areas end at the ball, and 55-80% of
        # that is the arch, not the ball (SYNTHETIC, curved_foot with its toes bent up 20 degrees: the left
        # foot's floor tipped 1.6 degrees across). So the length runs on to the toe tips: the whole underside's
        # furthest point past the contact areas' toe end, blended in by how far past it is
        # (``UNLOADED_TOES_UP_MM``), so a few mm either way doesn't jump. Only the toe end: underside past
        # the heel (its rounded back, a shin leaning back) never moves the heel's end.
        U = V[(N[:, 2] < -0.3) & (V[:, 2] < UNLOADED_UNDERSIDE_MM)]
        u_heel = (U[:, :2] - P[:, :2].mean(0)) @ axis
        u_heel = (u_heel - lo) if width_lo <= width_hi else (lo + L - u_heel)
        past = float(u_heel.max()) - L if len(U) else 0.0
        L += past * float(np.clip((past - UNLOADED_TOES_UP_MM[0]) / np.ptp(UNLOADED_TOES_UP_MM), 0, 1))
    heel = P[from_heel < 0.35 * L]
    ball = P[(from_heel > 0.55 * L) & (from_heel < 0.8 * L)]
    keep = max(1.0, 2.0 * noise)
    lows = [_bowl_low(heel, keep)]
    if len(ball):
        across = ball[:, :2] @ side
        mid = np.median(across)
        lows += [_bowl_low(ball[across <= mid], keep), _bowl_low(ball[across > mid], keep)]
    lows = [q for q in lows if q is not None]
    if len(lows) == 3:
        n = np.cross(lows[1] - lows[0], lows[2] - lows[0])
        n = n / np.linalg.norm(n) if np.linalg.norm(n) > 1e-9 else np.array([0.0, 0.0, 1.0])
        n = n if n[2] > 0 else -n
        turn = float(np.degrees(np.arccos(np.clip(n[2], -1, 1))))
        if unloaded and noise <= NOISY_SCAN_MM and turn < UNLOADED_MIN_TURN_DEG:
            return np.eye(4)  # a clean scan already standing level on heel and ball: leave it exactly as it is
        if n[2] > np.cos(np.radians(UNLOADED_MAX_TURN_DEG if unloaded else 3.0)):  # a correction, not a new floor
            R = imported._level(n)
            T = np.eye(4)
            T[:3, :3] = R
            T[2, 3] = -float(np.mean((np.array(lows) @ R.T)[:, 2]))
            info["floor_from"] = ("standing tripod: the heel and both sides of the ball of the foot (an unloaded foot "
                                  "rolls onto its outer edge)" if unloaded else
                                  "tripod: smooth fits under the heel and both sides of the ball of the foot")
            info["floor_corrected_deg"] = round(float(np.degrees(np.arccos(np.clip(n[2], -1, 1)))), 2)
            info["floor_lifted_mm"] = round(-float(T[2, 3]), 2)
            return T
    if not lows:
        return np.eye(4)
    lift = float(np.clip(np.mean([q[2] for q in lows]), 0.0, band))
    info["floor_lifted_mm"] = round(lift, 2)
    return _shift(0.0, 0.0, -lift)


def _end_widths(V, mu, axis):
    """Widths (mm) of the footprint's two end thirds: (toward -axis, toward +axis).

    The same share of the length at each end: the back 30% holds the heel,
    the front 30% the ball of the foot."""
    P = V[V[:, 2] < insole_silhouette_mm()][:, :2] - mu
    along, across = P @ axis, P @ np.array([-axis[1], axis[0]])
    lo, L = along.min(), np.ptp(along)
    return float(np.ptp(across[along < lo + 0.3 * L])), float(np.ptp(across[along > lo + 0.7 * L]))


def _heel_side(placed, mu, axis, by: str, info) -> float:
    """+1 if the heel is toward +axis, -1 if toward -axis. Records how it was decided.

    In order: the leg, if the scan has one (it stands over the heel); else
    the narrower end (a heel is about 2/3 as wide as the ball of the foot),
    if the ends clearly differ; else the taller end (the ankle side).
    ``by="width"`` (a foam print: no leg) starts at the width test."""
    V = np.asarray(placed.vertices)
    if by != "width":
        up = placed.triangles_center[:, 2] > LEG_MIN_HEIGHT_MM
        # by surface area, not point count: a coarsely meshed leg has few points
        if placed.area_faces[up].sum() > LEG_MIN_AREA_MM2:
            info["heel_from"] = "the leg stands over it"
            c = np.average(placed.triangles_center[up, :2], axis=0, weights=placed.area_faces[up])
            return float(np.sign((c - mu) @ axis) or 1.0)
    wa, wb = _end_widths(V, mu, axis)
    info["end_widths_mm"] = dict(minus_end=round(wa, 1), plus_end=round(wb, 1))
    if min(wa, wb) / max(wa, wb, 1e-9) <= 0.9:
        info["heel_from"] = ("the narrower end (a heel is narrower than the ball of the foot)" if by == "width"
                             else "no leg in the scan: the narrower end (a heel is narrower than the ball of the foot)")
        return -1.0 if wa < wb else 1.0
    info["heel_warning"] = ("both ends are almost the same width, so which end is the heel is a guess: "
                            "check the toes point the right way in the 3D model")
    along = (V[:, :2] - mu) @ axis
    t = np.ptp(along) / 3
    rear = V[along < along.min() + t, 2]
    front = V[along > along.max() - t, 2]
    info["heel_from"] = "no leg, ends the same width: the taller end (ankle side) taken as the heel"
    return -1.0 if np.percentile(rear, 95) >= np.percentile(front, 95) else 1.0


def insole_silhouette_mm() -> float:
    from .. import insole

    return insole.SILHOUETTE_HEIGHT_MM


LAY_TOES_FLAT = True         # sole scans: lay toes that hang up flat (_lay_toes_flat); False reads them as scanned


def prep_version(kind: str | None = None) -> str:
    """How a sole scan of this ``kind`` is prepared, in a few words: saved with what's measured or made from it
    (the completeness measures, an insole), so what was made another way can be told apart and made again.
    Change it whenever a change to the preparation changes a sole scan's shape or size, for the kinds it
    changes (so the others aren't made again for nothing), and always to a string never used before: an old
    one would make what that earlier preparation made look current again."""
    # 2026-10-30: steeply raised toes judged by their reach along the underside (fc4982c, which kept the 29 Oct
    # string for sole scans of both kinds)
    # 2026-10-30 (later): toes that curl as well as bend laid flat at up to three joints (TOES_JOINTS)
    # 2026-11-25: rested on the hull face the sole stands on most, not the one under the scan's centre
    # (rest_on_hull(by="contact")); and the footprint's length axis is its principal axis, not its narrowest-width
    # edge (plantar.long_axis): both in the one string, made together
    v = ("2026-11-25: rested where the sole stands, toes laid flat at up to three joints" if LAY_TOES_FLAT
         else "2026-11-25: rested where the sole stands, toes as scanned")
    if kind == "sole_hanging":
        # 2026-10-30: the leg's direction read from one piece; the gap between shins found by where triangles
        # reach, not their centres
        v += "; one leg read alone"
    if kind in ("sole_up", "sole_hanging"):
        # 2026-12-08: of more than one large piece (both feet in the scan, say), the one that looks like the chosen
        # foot is kept, not simply the biggest (_finish_unloaded). That came in on 5 Dec (PR #71) under the 25 Nov
        # string, so an insole or shoe made before it from a two-foot scan whose other foot was the bigger piece
        # (the other foot's shape) still read as current; this string makes everything from before it stale
        v += "; of more than one large piece, the one that looks like this foot"
    return v

TOES_PROFILE_STEP_MM = 2.0   # the underside's lowest point is read in steps this long, heel to toe
TOES_BELOW_MM = 60.0         # ...from everything below this (the foot, not the shin)
TOES_BALL_ON_FLOOR_MM = 3.0  # the ball of the foot is this close to the floor, or there's nothing to lay toes against
TOES_ON_FLOOR_MM = 1.5       # past the ball, the sole still rests on the floor while it's this close to the ball's height
TOES_ANGLE_FROM_MM = 4.0     # the toes' angle is read from points at least this far past the pivot
TOES_MIN_LENGTH_MM = 20.0    # less than this past the ball isn't toes: nothing to lay flat (measured along the
                             # underside, not across the floor: toes raised steeply cover little floor)
TOES_MIN_RAISE_DEG = 5.0     # toes raised less than this are as good as flat: left exactly as they are
TOES_MAX_RAISE_DEG = 60.0    # past this it isn't toes hanging up, it's something else: left alone, with a warning
# The underside profile's last step, if it climbs steeper than this from the step before, is the toe tip's front
# (a wall facing forward), not toes hanging up, and is left out. The foot's front ends partway into that step, so
# all it holds is whatever bulges furthest forward, high up the front: SYNTHETIC (benchmark_prep "speckle 0.3",
# right foot, 25 Nov 2026), flat toes whose last 2 mm step read 18.6 mm up (5.8 the step before) were "laid flat"
# by 47 degrees at three joints and read 23 mm long, with nothing said; tests/test_foot_axis.py has three more
# (speckled seeds: two refused as "rising 77-78 degrees", one 258.5 mm of 250). Seen only once the foot was turned
# down the middle of its footprint (plantar.long_axis, the same day); turned a few degrees off, as before, the last
# step held lower points. Only the last step: toes raised this steeply climb on over two steps or more and must
# still be judged too steep (SYNTHETIC: bent up 15 degrees at 200 mm and 65 more at 215, 80 off the floor, climb
# 77 then 80 degrees over the last two steps; cut there, they were neither laid flat nor warned about, 219 mm of 250).
TOES_FRONT_WALL_DEG = 75.0
# The radius the toes bend round: their joints sit inside the ball of the foot, this far above the floor, not at
# the skin under it; how far up isn't measured here. 10 mm is a judgment, to be set from the first ruler
# measurement of a scanned foot. On SYNTHETIC sole-up scans (tests/synth.py curved_foot, 250 mm, right foot,
# toes bent up by synth.bend_toes about a line across the foot at x = 185 mm, prepared by prepare_sole_up, the
# length read by completeness.measure, 2026-10-29) the outline's length came out, against 250 mm:
#                         as scanned: 10 / 20 / 35 / 50 degrees        laid flat (10 mm): 10 / 20 / 35 / 50
#   bent about the skin    -1.2 / -4.8 / -20.6 / -38.2               -0.4 / -1.5 / -4.1 / -6.4
#   bent about 12 mm up    +0.8 / -0.7 / -16.4                        +1.7 / +2.7 / +3.6
#   bent about 18 mm up           +1.2 / -14.6                               +4.5 / +6.6
# (5 mm: +0.7 to -2.7 bent about the skin, +2.9 to +9.7 about a line 12-18 mm up; 15 mm: -1.5 to -11.1 and
# +0.4 to +3.5.) At 35 degrees and more, as the tips rise past the outline's height, as scanned reads 14.6-38.2
# mm short; laid flat, -6.4 to +6.6 mm, depending on where the toes really bend.
# Since 25 Nov 2026 the foot is turned down the middle of its footprint (plantar.long_axis; before, a few degrees
# off along one side), and the bends read nearer their true angles (20 and 30 degrees, at 185 and 220 mm: 21.8
# and 31.6, were 23.5 and 35.3), so less is laid flat. Laid flat (10 mm) then, the same feet (refined to 2 mm,
# completeness.measure, 25 Nov), 10 / 20 / 35 / 50 degrees:
#   bent about the skin    -1.5 / -2.5 / -6.0 / -9.0      (were -0.4 / -1.5 / -4.1 / -6.4 on the same day's run)
#   bent about 12 mm up    +1.5 / +1.5 / +2.0 / +2.0      (+1.7 / +2.7 / +3.6 / +4.5)
#   bent about 18 mm up           +3.5 / +5.5             (+4.5 / +7.5)
# The same width of uncertainty, about 1-2.5 mm shorter throughout: still a question for a ruler.
TOES_JOINT_UP_MM = 10.0
# After laying flat, the toes' tip (the lowest point of the front completeness.END_PROBE_MM of what's under the
# outline's height) higher than this off the floor: the toes weren't laid flat (a joint too steep, or the ball not
# on the floor to lay them against), so the outline may be short. SYNTHETIC (curved_foot, right, refined to 2 mm,
# sole up, 1 Nov): laid flat, at one to three joints, 1.2-4.5 mm; 15 degrees at 200 mm then 65 more at 215, 10.6
# mm up and 224.2 mm of 250 with nothing said before this. Real sole scans laid flat (Mac, 1 Nov): -0.1 to 0.6.
TOES_STILL_UP_MM = 8.0
# Toes bend at up to three joints (the ball's, then the toes' own two), and a relaxed toe can curl at each: the
# step is repeated from where the last one left the toes on the floor, up to this many times.
TOES_JOINTS = 3
# No rule on how close two joints may be. Toes bent once about a line well above the skin read as a first joint
# shallower than the toes and a second a few mm on, and laid flat at both read long; but two bends 10-15 mm apart
# at the skin read the same way, and need both. SYNTHETIC (curved_foot, right, refined to 2 mm, sole up, outline
# vs 250 mm, 1 Nov), as laid now / skipping a joint under 12 mm past the last: 60 degrees about a line 18 mm up
# at 200 mm +11.9 / +4.6 (tip 4.5 / 20.1 mm up); 20 at 185 then 30 at 195, -5.9 / -7.8 (tip 1.3 / 15.7). Which
# real toes do is the same question as TOES_JOINT_UP_MM, for a ruler to settle.


def _lay_toes_flat(placed, info):
    """In a sole scan (toes toward +y, floor at z = 0): lay toes that hang up off the floor flat, as standing.

    Relaxed in the air, the toes bend up off the line of the sole (the scan's
    gravity pulls them toward the top of the foot). Seen from above they then
    look shorter, and their tips can rise above the height the insole's
    outline is read at (insole.SILHOUETTE_HEIGHT_MM), so the outline comes out
    short (SYNTHETIC: see ``TOES_JOINT_UP_MM``). Standing, they lie flat on
    the floor. So:

    1. Read the underside's profile: the lowest point of the foot in every
       ``TOES_PROFILE_STEP_MM`` from the heel to the tip.
    2. The pivot: walking forward from the ball of the foot (the lowest point
       55-80% of the way along), the last point still on the floor (within
       ``TOES_ON_FLOOR_MM`` of the ball's height), at the ball's height.
    3. The raise: the smallest angle, seen from the pivot, of any point of the
       profile at least ``TOES_ANGLE_FROM_MM`` further forward: the line from
       the pivot at that angle runs under all of the toes and touches one.
       The profile's last step is left out if it alone climbs steeper than
       ``TOES_FRONT_WALL_DEG`` from toes still near the floor: that's the toe
       tip's front, facing forward.
    4. The toes bend round their joints, not round the skin: a circle
       ``TOES_JOINT_UP_MM`` across that touches both the floor and that line,
       just behind the pivot. Everything ahead of its centre whose direction
       from it is past the line (the toes, and the top of the foot above them)
       is turned down by the raise about the centre, which lays the line on
       the floor. What's between the floor and the line (the skin wrapped
       round the joint) is turned just far enough to reach the floor, so it
       closes up instead of folding under. Nothing behind the centre moves.
    5. Under ``TOES_MIN_RAISE_DEG`` nothing is changed; over
       ``TOES_MAX_RAISE_DEG`` it isn't toes hanging up (a warning says so).
    6. Toes that curl as well as bend (their tips still rise after that):
       the same again, from the frontmost point now back on the floor, up to
       ``TOES_JOINTS`` joints in all. Toes already flat, or laid flat by the
       first joint, stop there: the next one finds nothing raised.
    7. If the toes' tip is still more than ``TOES_STILL_UP_MM`` off the floor
       after that, a warning: the outline may be short.

    Not a rigid move: the toes move relative to the rest of the foot, so the
    recorded ``to_mat`` is exact everywhere but ahead of the joint. Returns the
    mesh (unchanged if the toes already lie flat) and records what was done
    in ``info["toes_laid_flat"]`` (the first joint's angle and place, and each
    joint's in ``joints``).
    """
    W = np.array(placed.vertices, dtype=float)
    low = W[W[:, 2] < TOES_BELOW_MM]
    if len(low) < 100:
        return placed
    y0 = float(low[:, 1].min())
    L = float(np.ptp(low[:, 1]))
    joints, after = [], None
    while len(joints) < TOES_JOINTS:
        step = _lay_one_joint(W, y0, after, len(joints), info)
        if step is None:
            break
        W, joint = step
        joints.append(joint)
        after = (joint["pivot_y"], joint["floor_z"])
    _toes_still_up(W, info)
    if not joints:
        return placed
    out = placed.copy()
    out.vertices = W
    first = joints[0]
    info["toes_laid_flat"] = dict(raised_deg=first["raised_deg"], pivot_from_heel_mm=first["pivot_from_heel_mm"],
                                  joint_from_heel_mm=first["joint_from_heel_mm"],
                                  length_before_mm=round(L, 1),
                                  length_after_mm=round(float(np.ptp(W[W[:, 2] < TOES_BELOW_MM, 1])), 1),
                                  joints=[{k: j[k] for k in ("raised_deg", "pivot_from_heel_mm", "joint_from_heel_mm")}
                                          for j in joints])
    return out


def _toes_still_up(W, info):
    """After ``_lay_toes_flat``'s joints, on its vertices ``W``: if the toes' tip is still over
    ``TOES_STILL_UP_MM`` off the floor, and nothing has said why yet, a warning (the arrival check refuses the
    scan for it, as for a front too steep)."""
    from .. import insole

    under = W[W[:, 2] < insole.SILHOUETTE_HEIGHT_MM]
    if not len(under) or "toes_warning" in info:
        return
    tip = float(under[under[:, 1] > under[:, 1].max() - completeness.END_PROBE_MM, 2].min())
    if tip > TOES_STILL_UP_MM:
        info["toes_warning"] = (f"THE TOES ARE STILL {tip:.0f} MM OFF THE FLOOR after laying them flat, so the "
                                "insole may be short. Check the toes in the 3D model; scan again with them relaxed.")


def _lay_one_joint(W, y0, after, n, info):
    """One joint of ``_lay_toes_flat``, on the vertices ``W``: steps 1-5 of its list, from the ball of the foot
    (``after`` None) or, for a further joint (``n`` joints already laid), walking on from where the last one's
    pivot is back on the floor (``after`` = that pivot's (y, floor height)). Returns (the vertices with the toes
    ahead of this joint laid flat, what was done), or None if nothing ahead needs it."""
    low = W[W[:, 2] < TOES_BELOW_MM]
    y1 = float(low[:, 1].max())
    L = y1 - y0
    steps = np.floor((low[:, 1] - y0) / TOES_PROFILE_STEP_MM).astype(int)
    z = np.full(steps.max() + 1, np.inf)
    np.minimum.at(z, steps, low[:, 2])
    ys = y0 + (np.arange(len(z)) + 0.5) * TOES_PROFILE_STEP_MM
    have = np.isfinite(z)
    if after is None:
        ball_zone = have & (ys > y0 + 0.55 * L) & (ys < y0 + 0.8 * L)
        if not ball_zone.any():
            return None
        i = int(np.nonzero(ball_zone)[0][np.argmin(z[ball_zone])])
        zb = float(z[i])
        if zb > TOES_BALL_ON_FLOOR_MM:
            return None  # the ball of the foot isn't on the floor: nothing to lay the toes against
        where = "the ball of the foot"
    else:
        zb = after[1]
        # the first point past the last pivot that's on the floor: the toes the last joint laid there
        on_floor = np.nonzero(have & (ys > after[0]) & (z <= zb + TOES_ON_FLOOR_MM))[0]
        if not len(on_floor):
            return None
        i = int(on_floor[0])
        where = ("the toes' first bend", "the toes' second bend")[min(n, 2) - 1]
    while i + 1 < len(z) and (not have[i + 1] or z[i + 1] <= zb + TOES_ON_FLOOR_MM):
        i += 1
    yp = float(ys[i])
    have = have & ~_toe_front_wall(ys, z, have, i, zb)
    # how far the underside reaches from the pivot, straight-line: the horizontal reach alone would let toes raised
    # steeply (SYNTHETIC: 50 mm of toes bent up 65 degrees reach 21 mm across the floor) skip both the laying and
    # the too-steep warning
    past = have & (ys > yp)
    if not past.any() or float(np.max(np.hypot(ys[past] - yp, z[past] - zb))) < TOES_MIN_LENGTH_MM:
        return None
    ahead = have & (ys > yp + TOES_ANGLE_FROM_MM)
    if not ahead.any():
        return None
    theta = float(np.min(np.arctan2(z[ahead] - zb, ys[ahead] - yp)))
    raise_deg = float(np.degrees(theta))
    if raise_deg < TOES_MIN_RAISE_DEG:
        return None
    if raise_deg > TOES_MAX_RAISE_DEG:
        left = "it was left as scanned" if after is None else "the toes past it were left as they are"
        info["toes_warning"] = (f"THE FRONT OF THE FOOT RISES {raise_deg:.0f} DEGREES past {where}, too steep "
                                f"for toes hanging up, so {left} and the insole may be short. Check the toes "
                                "in the 3D model; scan again with them relaxed.")
        return None
    # the joint: a circle of radius r touching the floor (z = zb) and the line from the pivot at theta, its
    # centre on the angle between them, r up and r * tan(theta / 2) behind the pivot
    r = TOES_JOINT_UP_MM
    cy, cz = yp - r * np.tan(theta / 2), zb + r
    W = W.copy()
    dy, dz = W[:, 1] - cy, W[:, 2] - cz
    fore = dy > 0
    # each point's direction from the centre, from straight down (0) turning forward and up: the floor's
    # touching point is at 0, the line's at theta; turned back by up to theta, never past straight down
    phi = np.arctan2(dy[fore], -dz[fore])
    turn = np.minimum(phi, theta)
    # above the joint's centre, the turn grows from nothing straight above it to all of it 45 degrees forward,
    # so the top of the foot over the joint stretches instead of tearing open (below the centre, ahead of it,
    # everything turns)
    above = dz[fore] > 0
    k = np.clip(dy[fore][above] / dz[fore][above], 0.0, 1.0)
    turn[above] *= k * k * (3 - 2 * k)
    rad = np.hypot(dy[fore], dz[fore])
    W[fore, 1] = cy + rad * np.sin(phi - turn)
    W[fore, 2] = np.maximum(cz - rad * np.cos(phi - turn), np.minimum(W[fore, 2], zb))
    return W, dict(raised_deg=round(raise_deg, 1), pivot_from_heel_mm=round(yp - y0, 1),
                   joint_from_heel_mm=round(float(cy - y0), 1), pivot_y=yp, floor_z=zb)


def _toe_front_wall(ys, z, have, i, zb):
    """For ``_lay_one_joint``'s profile (lowest point ``z`` at each step ``ys``, ``have`` where there is one), which
    steps past the pivot (step ``i``, the floor there at ``zb``) are the toe tip's front: the last measured step, if
    it alone climbs from the one before it more steeply than ``TOES_FRONT_WALL_DEG`` (the climb into the step before
    is shallower) and the step before is still near the floor (within ``TOES_STILL_UP_MM``: the toes behind the
    front are flat, not raised and curling up at the tip)."""
    wall = np.zeros(len(z), dtype=bool)
    steps = np.nonzero(have)[0]
    steps = steps[steps >= i]
    if len(steps) >= 2:
        climb = np.degrees(np.arctan2(np.diff(z[steps[-3:]]), np.diff(ys[steps[-3:]])))
        if (climb[-1] > TOES_FRONT_WALL_DEG and (len(climb) < 2 or climb[-2] <= TOES_FRONT_WALL_DEG)
                and z[steps[-2]] - zb <= TOES_STILL_UP_MM):
            wall[steps[-1]] = True
    return wall


def _orient_and_trim(placed, info, trim_mm, heel_by: str = "leg", track: list | None = None,
                     lay_toes: bool = False):
    """Floor already at z = 0: turn toes to +y, (a sole scan: lay raised toes flat), centre on the mat, trim the leg."""
    track = track if track is not None else [np.eye(4)]
    V = np.asarray(placed.vertices)
    low = V[V[:, 2] < FOOTPRINT_BAND_MM]
    if len(low) < 100:
        raise FootPrepError("almost nothing of the scan is near the floor: was the foot resting on the floor?")
    mu = low[:, :2].mean(0)
    axis, length, width = plantar.long_axis(low[:, :2])
    heel_side = _heel_side(placed, mu, axis, heel_by, info)
    toes = -heel_side * axis

    # turn the toes onto +y, then centre the footprint on the mat
    _move(placed, _yaw(np.arctan2(toes[0], toes[1])), track)
    if lay_toes:
        placed = _lay_toes_flat(placed, info)
        if "toes_laid_flat" in info:  # the footprint now reaches the toes: measure it again
            low = placed.vertices[placed.vertices[:, 2] < FOOTPRINT_BAND_MM]
            _, length, width = plantar.long_axis(low[:, :2])
    low_after = placed.vertices[placed.vertices[:, 2] < FOOTPRINT_BAND_MM][:, :2]
    centre = (low_after.min(0) + low_after.max(0)) / 2
    _move(placed, _shift(MAT_CENTRE[0] - centre[0], MAT_CENTRE[1] - centre[1], 0.0), track)

    info["footprint_mm"] = dict(length=round(float(length), 1), width=round(float(width), 1))
    info["to_mat"] = np.round(track[0], 9).tolist()
    info["height_before_trim_mm"] = round(float(placed.vertices[:, 2].max()), 1)
    if trim_mm is not None and info["height_before_trim_mm"] > trim_mm:
        keep = placed.triangles_center[:, 2] <= trim_mm
        info["trimmed_above_mm"] = trim_mm
        info["trimmed_share"] = round(float(1 - keep.mean()), 3)
        placed.update_faces(keep)
        placed.remove_unreferenced_vertices()
        placed = _lid(placed, trim_mm)
    info["to_mat"] = np.round(track[0], 9).tolist()
    # a heel rests on the floor: the back of the scan should be down there too (see plausibility)
    V = placed.vertices
    back = V[V[:, 1] < V[:, 1].min() + HEEL_BACK_SHARE * np.ptp(V[:, 1])]
    info["heel_back_above_floor_mm"] = round(float(back[:, 2].min()), 1)
    # Object Capture's models are closed: open edges near the floor are a part of the foot that's missing
    info["open_edges_near_floor_mm"] = round(_open_edges_below(placed, OPEN_EDGE_BELOW_MM), 0)
    sides = _ball_sides(placed)
    if sides is not None:
        info["ball_sides_above_floor_mm"] = dict(minus_x=round(sides[0], 1), plus_x=round(sides[1], 1))
    return placed


def _open_edges_below(mesh, z_mm: float) -> float:
    """How much open edge (edges with a triangle on one side only) the mesh has below the height ``z_mm`` (mm).

    All of an edge whose ends are both below, none of one whose ends are both above, and of an edge that
    crosses that height the share of it below: a long edge running up a torn side counts for its low part."""
    import trimesh

    V = np.asarray(mesh.vertices)
    e = mesh.edges_sorted[trimesh.grouping.group_rows(mesh.edges_sorted, require_count=1)]
    za, zb = V[e[:, 0], 2], V[e[:, 1], 2]
    lo, hi = np.minimum(za, zb), np.maximum(za, zb)
    below = np.clip((z_mm - lo) / np.maximum(hi - lo, 1e-9), 0.0, 1.0)
    return float((np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1) * below).sum())


BALL_FROM, BALL_TO = 0.60, 0.75  # share of the length from the heel: the ball of the foot (the metatarsal heads)


def _ball_sides(placed) -> tuple[float, float] | None:
    """How high the two sides of the ball of the foot sit above the floor (mm): (-x side, +x side).

    A standing foot rests on both sides of the ball: the big toe's joint on
    the inner side, the little toe's on the outer. Across the ball
    (``BALL_FROM``-``BALL_TO`` of the length from the heel, toes toward +y),
    the underside is split into thirds and the lowest of each outer third
    is read (its 2nd percentile, so one speck of noise doesn't count). On a
    foot standing level both are near 0. One well above the floor means the
    forefoot was rolled onto its other edge when it was scanned, which a
    flat floor can't undo: see plausibility(). None if the scan has too
    little underside there.
    """
    C, N = placed.triangles_center, placed.face_normals
    y0, L = float(placed.vertices[:, 1].min()), float(np.ptp(placed.vertices[:, 1]))
    under = ((N[:, 2] < -0.3) & (C[:, 1] > y0 + BALL_FROM * L) & (C[:, 1] < y0 + BALL_TO * L)
             & (C[:, 2] < OPEN_EDGE_BELOW_MM))
    if under.sum() < 30:
        return None
    x, z = C[under, 0], C[under, 2]
    lo, hi = np.percentile(x, [2, 98])
    third = (hi - lo) / 3
    a, b = z[x < lo + third], z[x > hi - third]
    if len(a) < 10 or len(b) < 10:
        return None
    return float(np.percentile(a, 2)), float(np.percentile(b, 2))


def prepare(mesh, up: str = "y", trim_mm: float | None = LEG_TRIM_MM, foot: str | None = None):
    """Any-units, Object-Capture-frame foot -> (mat-frame mesh, decisions). Doesn't modify the input.

    ``foot`` is taken by every ``PREPARE`` step alike; this one doesn't need it."""
    mm, units, factor = imported.to_millimetres(mesh)
    placed, _, floor_info = imported.to_floor_frame(mm, up)
    track = [np.array(floor_info["transform"]) @ np.diag([factor, factor, factor, 1.0])]
    info = dict(kind="foot", units_detected=units, up_axis=up, floor=floor_info["floor"])
    if "floor_tilt_corrected_deg" in floor_info:
        info["floor_tilt_corrected_deg"] = floor_info["floor_tilt_corrected_deg"]
    placed = _densify(placed, info)
    placed = _denoise(placed, info)
    return _orient_and_trim(placed, info, trim_mm, track=track), info


# A sole-up scan: lying face down, knee bent, the sole facing the ceiling.
SOLE_UP_KEEP_MM = 300.0     # keep this much above the lowest point: the foot tipped as far as 50 degrees (toes
                            # lowest, heel ~190 mm up) plus enough shin to find the heel by; the bed is ~400 away
SOLE_UP_MAX_TIP_DEG = 50.0
SOLE_UP_TOES_FLAT_FROM = 0.78  # share of the length from the heel: past the ball of the foot, the toes
BED_MIN_AREA_MM2 = 20000.0  # a flat, level surface this big, well above the sole, is what the person lies on
BED_ABOVE_SOLE_MM = 100.0   # ...at least this far above the sole (the foot itself is never that flat and level)
BED_CLEARANCE_MM = 15.0     # cut this far short of it


def _bed_height(m) -> float | None:
    """In a turned-over sole-up scan: the height of the nearest big flat level surface above the
    sole (the bed, sofa or table the person lies on), or None.

    Turned over, the bed is above the foot and level (the phone knows which
    way is up). Its triangles face straight up or down; summed by height
    (5 mm steps), the lowest step more than ``BED_ABOVE_SOLE_MM`` above the
    sole with ``BED_MIN_AREA_MM2`` of them is the bed. Without this, a bed
    within ``SOLE_UP_KEEP_MM`` of the sole (a short leg, a knee bent past a
    right angle, a pillow under the shin) would be kept, and being bigger
    than the foot, taken for the scan.
    """
    level = np.abs(m.face_normals[:, 2]) > 0.95
    if not level.any():
        return None
    z = m.triangles_center[level, 2]
    a = m.area_faces[level]
    lo = float(m.vertices[:, 2].min())
    edges = np.arange(lo, z.max() + 5.0, 5.0)
    if len(edges) < 2:
        return None
    hist, edges = np.histogram(z, bins=edges, weights=a)
    hist = hist + np.r_[hist[1:], 0]  # each step with the next: a surface on a step boundary isn't split
    for i in np.nonzero(hist >= BED_MIN_AREA_MM2)[0]:
        if edges[i] > lo + BED_ABOVE_SOLE_MM:
            return float(edges[i])
    return None


def prepare_sole_up(mesh, up: str = "y", trim_mm: float | None = LEG_TRIM_MM, foot: str | None = None):
    """Sole-up scan (the sole faced the ceiling, nothing pressing on it) -> (mat-frame mesh, decisions).

    1. Turn it over: the phone knows which way was up, so the sole now faces
       down and the shin stands up from it, as if standing (but unloaded).
    2. Keep the bottom ``SOLE_UP_KEEP_MM`` (the foot and some shin; the rest
       of the leg goes), or less if a bed is found nearer (``_bed_height``),
       and the biggest connected piece (of several large ones, the one that looks like ``foot``:
       ``_finish_unloaded``).
    3. Rest it on a flat floor (``rest_on_hull``): the heel and the ball of
       the foot touch, the arch stays as high as it was scanned; then stand
       it on the tripod (the heel and both sides of the ball, ``_settle_floor``).
    4. Toes to +y (the shin is over the heel), lay toes that hang up flat
       (``_lay_toes_flat``: not a rigid move, so ``to_mat`` is exact only
       behind the toes' joint), centre, trim the shin, lid it.
    """
    mm, units, factor = imported.to_millimetres(mesh)
    track = [np.diag([factor, factor, factor, 1.0])]
    m = mm.copy()
    _move(m, _up_turn(up), track)
    _move(m, np.diag([1.0, -1.0, -1.0, 1.0]), track)  # half a turn about x: sole down, shin up (not a mirror)
    _move(m, _shift(0, 0, -m.vertices[:, 2].min()), track)
    info = dict(kind="sole_up", units_detected=units, up_axis=up,
                floor="sole-up scan: turned over, then rested on the heel and the ball of the foot")
    keep = SOLE_UP_KEEP_MM
    bed = _bed_height(m)
    if bed is not None and bed - BED_CLEARANCE_MM < keep:
        keep = bed - BED_CLEARANCE_MM
        info["bed_found_mm"] = round(bed, 1)
    m.update_faces(m.triangles_center[:, 2] < keep)
    m.remove_unreferenced_vertices()
    return _finish_unloaded(m, info, track, trim_mm, foot)


UNLOADED_OTHER_PIECE = 0.2  # a second piece at least this share of the biggest's area: more than stray bits


def _finish_unloaded(m, info, track, trim_mm, foot: str | None = None):
    """An unloaded foot already turned sole-down, leg up: the rest of a sole scan's preparation.

    Split into 2 mm triangles (after any cuts: what's cut needn't be), keep
    the biggest piece, take out scan speckle, rest it where the sole stands
    (``rest_on_hull(by="contact")``), then stand it on the tripod (heel and both sides of the ball), turn the
    toes to +y, lay toes that hang up flat (``_lay_toes_flat``), centre it and
    trim the leg.

    With more than one large piece (each at least ``UNLOADED_OTHER_PIECE`` of the biggest: both feet, or a foot
    and part of the bed), the biggest isn't simply taken (until 5 Dec 2026 it was, with a warning, and never
    refused): each is prepared as above and the one whose arch is on ``foot``'s inner side (``_looks_like``) is
    kept, as with two foam prints. When no single piece looks like ``foot``, ``pieces_unclear`` is set, so that the
    studio refuses the scan on arrival (completeness.from_prep), if the biggest piece could be the wrong foot: more
    than one piece looks like ``foot`` (which is this foot?), the biggest looks like the other foot, or two or more
    pieces are foot-sized (``completeness.foot_sized``: the arrival check's length and width limits). Both feet of
    someone with very flat feet read level, so neither says which foot it is: two foot-sized pieces are refused
    whatever their arches say, unless there are exactly two pieces, the biggest reads level and the other reads as
    the other foot (then the biggest is this foot, kept with a warning). Only one foot-sized piece (a flat foot beside part of the bed)
    is no reason to refuse: the biggest is kept with a warning to check it is this foot. (Make insole doesn't refuse: it keeps the
    biggest and warns, and the warning says not to print it when the arrival check would refuse.)
    """
    m = _densify(m, info)
    largest, other = _largest_piece(m)
    if other <= UNLOADED_OTHER_PIECE:
        return _place_unloaded(largest, info, track, trim_mm)
    pieces = _pieces(m)
    results, failed = [], None
    for mask, area in pieces:
        if area < UNLOADED_OTHER_PIECE * pieces[0][1]:
            break
        piece = m.copy()
        piece.update_faces(mask)
        piece.remove_unreferenced_vertices()
        try:
            placed, pinfo = _place_unloaded(piece, dict(info), [track[0].copy()], trim_mm)
        except FootPrepError as e:  # a piece that can't stand as a foot (part of the bed) isn't this foot
            failed = failed or e
            continue
        results.append((placed, pinfo, _looks_like(placed)))
    if not results:
        raise failed
    match = [r for r in results if foot in ("left", "right") and r[2] == foot]
    if len(match) == 1:
        placed, pinfo, _ = match[0]
        pinfo["pieces_note"] = f"the scan had more than one large piece: used the one that looks like a {foot} foot"
        return placed, pinfo
    placed, pinfo, looks = results[0]
    other_foot = {"left": "right", "right": "left"}.get(foot)
    # The biggest reads level (a flat foot) and the one other piece reads as the other foot: then the biggest is this
    # one, even with two foot-sized pieces.
    # Exactly two pieces: with a third, two read as the other foot, so something besides the two feet is in the scan.
    told_apart = (other_foot is not None and looks is None and len(results) == 2
                  and results[1][2] == other_foot)
    feet = sum(_foot_sized(r[0]) for r in results)
    if len(match) > 1 or (other_foot is not None and looks == other_foot) or (feet > 1 and not told_apart):
        pinfo["pieces_unclear"] = True
        pinfo["pieces_warning"] = ("the scan had more than one large piece that could be a foot and it isn't clear "
                                   f"which is the {foot or 'chosen'} foot: the biggest was used, and it may be the "
                                   "wrong foot. Don't print this insole. Scan again with only this foot in view")
    elif told_apart:
        pinfo["pieces_warning"] = (f"the scan had more than one large piece: the others look like a {other_foot} foot "
                                   "and the biggest's arch reads level, so the biggest was used. Check the outline "
                                   "is this foot; next time scan with only this foot in view")
    else:
        pinfo["pieces_warning"] = ("the scan had more than one large piece, no more than one of them the size of a "
                                   "foot (the rest may be part of the bed): the biggest was used. Check the outline "
                                   "is this foot; next time scan with only this foot in view")
    return placed, pinfo


def _foot_sized(placed) -> bool:
    """Is a prepared piece's outline the size of one adult foot (``completeness.foot_sized``)? A piece whose outline
    can't be measured (almost nothing of it near the floor, too small to have a length, an outline shapely can't
    work with) isn't."""
    try:
        return completeness.foot_sized(*completeness.outline_size(placed))
    except Exception:  # any failure to measure the outline counts as not foot-sized, not a failed preparation
        return False


def _place_unloaded(m, info, track, trim_mm):
    """One piece of an unloaded sole scan (split, sole down): speckle out, rested, stood on the tripod, toes to +y,
    toes laid flat, centred, the leg trimmed (``_finish_unloaded``'s steps after the piece is chosen)."""
    m = _denoise(m, info)
    placed, tip, T = rest_on_hull(m, by="contact")
    T = _settle_floor(placed, info, unloaded=True) @ T
    placed = m.copy()
    placed.apply_transform(T)
    track[0] = T @ track[0]
    info["tipped_to_rest_deg"] = round(tip, 1)
    return _orient_and_trim(placed, info, trim_mm, track=track, lay_toes=LAY_TOES_FLAT), info


# Legs flat: lying face down, legs straight, the feet just past the end of the bed, soles facing back.
def _bed_under(m):
    """The bed the legs lie on, in a Z-up scan: (height of its top, outline of its top) or None.

    The biggest flat, level, upward-facing surface (at least ``BED_MIN_AREA_MM2``)."""
    import shapely
    from shapely.geometry import MultiPoint

    level = m.face_normals[:, 2] > 0.95
    if not level.any():
        return None
    z, a = m.triangles_center[level, 2], m.area_faces[level]
    edges = np.arange(z.min() - 2.5, z.max() + 7.5, 5.0)
    hist, edges = np.histogram(z, bins=edges, weights=a)
    hist = hist + np.r_[hist[1:], 0]
    i = int(np.argmax(hist))
    if hist[i] < BED_MIN_AREA_MM2:
        return None
    on = level & (np.abs(m.triangles_center[:, 2] - (edges[i] + 5.0)) < 6.0)
    zb = float(np.average(m.triangles_center[on, 2], weights=m.area_faces[on]))
    on = level & (np.abs(m.triangles_center[:, 2] - zb) < 2.5)
    # The bed top is one connected flat surface: take only the biggest connected patch, or flat
    # specks of the foot at the same height (a rough scan has some) would stretch its outline over
    # the foot, and the foot hanging below that height would be cut away as "under the bed".
    top = m.copy()
    top.update_faces(on)
    top.remove_unreferenced_vertices()
    pieces = _pieces(top)
    if not pieces or pieces[0][1] < BED_MIN_AREA_MM2:
        return None
    mask = pieces[0][0]
    # from the triangles' corners: a coarse model's bed top may be two big triangles
    outline = shapely.convex_hull(MultiPoint(top.vertices[np.unique(top.faces[mask])][:, :2]))
    return zb, outline


def prepare_sole_hanging(mesh, up: str = "y", trim_mm: float | None = LEG_TRIM_MM, foot: str | None = None):
    """Legs-flat sole scan (face down, legs straight, the feet just past the end of the bed) -> (mat frame, decisions).

    Here the sole faces back, not up, so which way is "up" for the foot comes
    from the lower leg lying along the bed, not from gravity alone:
    1. The bed: the biggest level surface. It and anything under it is
       removed, but only within its outline (toes hanging past the edge can
       dip below the mattress top, and are kept).
    2. The leg's direction: along the biggest piece's length, level. The knee
       is toward the bed; without a bed in the scan, away from the foot,
       which hangs lower than the shin.
    3. Turned so that direction points up and the front of the shin (facing
       the bed, so down) faces forward: the foot as if standing, unloaded.
       If both legs are in the scan, only ``foot``'s is kept (``_one_foot``).
    4. As a sole-up scan from there: rested, stood on the tripod, toes to
       +y, the leg trimmed.
    """
    import shapely

    mm, units, factor = imported.to_millimetres(mesh)
    track = [np.diag([factor, factor, factor, 1.0])]
    m = mm.copy()
    _move(m, _up_turn(up), track)
    info = dict(kind="sole_hanging", units_detected=units, up_axis=up,
                floor="legs-flat scan: turned so the leg stands up, then stood on the heel and the ball of the foot")
    bed = _bed_under(m)
    bed_centre = None
    if bed is not None:
        zb, outline = bed
        C = m.triangles_center
        under = (C[:, 2] < zb + 2.0) & shapely.contains_xy(outline.buffer(3.0), C[:, 0], C[:, 1])
        m.update_faces(~under)
        m.remove_unreferenced_vertices()
        bed_centre = np.array(outline.centroid.coords[0])
        info["bed_found"] = True
    # the biggest piece, or the two biggest if they're much the same size: both legs, each in a piece of its
    # own (the right one is chosen once the scan is stood up, by _one_foot)
    pieces = _pieces(m)
    if not pieces:
        raise FootPrepError("almost nothing left once the bed is taken away: is the foot in the scan?")
    keep = pieces[0][0]
    if len(pieces) > 1 and pieces[1][1] >= TWO_LEGS_SHARE * pieces[0][1]:
        keep = keep | pieces[1][0]
    biggest = pieces[0][0][keep]  # the biggest piece's faces, among those kept
    m.update_faces(keep)
    m.remove_unreferenced_vertices()
    if len(m.faces) < 100:
        raise FootPrepError("almost nothing left once the bed is taken away: is the foot in the scan?")

    # 2. the leg's direction (level): the long axis seen from above, of the surface by area (not of the
    # points: a finely meshed foot would outweigh a coarsely meshed leg). Read from the biggest piece only:
    # with both legs kept as two pieces and not much leg in the box, the two side by side are wider than
    # they are long, and their joint long axis would run across the legs instead of along them.
    V = np.asarray(m.vertices)
    w = np.where(biggest, m.area_faces, 0.0)
    mid = np.average(m.triangles_center[:, :2], axis=0, weights=w)
    axis = np.linalg.eigh(np.cov((m.triangles_center[:, :2] - mid).T, aweights=w))[1][:, 1]
    xy = V[:, :2] - mid
    along = xy @ axis
    if bed_centre is not None:
        knee_way = float((bed_centre - mid) @ axis)
        info["leg_from"] = "toward the bed"
    else:
        lo, hi = along < np.percentile(along, 15), along > np.percentile(along, 85)
        knee_way = 1.0 if V[lo, 2].min() < V[hi, 2].min() else -1.0  # the foot hangs lower: knee the other way
        info["leg_from"] = "no bed in the scan: away from the foot, which hangs lower than the shin"
    leg = axis * (1.0 if knee_way >= 0 else -1.0)

    # 3. standing frame: leg -> +z, the front of the shin (down, onto the bed) -> +x
    c3 = np.array([leg[0], leg[1], 0.0])
    c1 = np.array([0.0, 0.0, -1.0])
    c2 = np.cross(c3, c1)
    W = np.c_[c1, c2, c3]  # standing -> world
    T = np.eye(4)
    T[:3, :3] = W.T
    _move(m, T, track)
    _move(m, _shift(0, 0, -m.vertices[:, 2].min()), track)
    m.update_faces(m.triangles_center[:, 2] < SOLE_UP_KEEP_MM)
    m.remove_unreferenced_vertices()
    m = _one_foot(m, foot, info)
    return _finish_unloaded(m, info, track, trim_mm, foot)


# Legs flat, both legs lie on the bed, so a box drawn loosely takes in both feet; side by side they often
# touch, and Object Capture joins them into one piece.
SHINS_FROM_MM = 75.0       # look for two shins from this high up (the feet and ankles, lower down, may touch)
SHINS_BAND_MM = 25.0
SHINS_GAP_MM = 10.0        # an empty strip at least this wide between them
SHIN_MIN_SHARE = 0.25      # each side holds at least this share of the band's surface: two legs, not a leg and a crumb
TWO_LEGS_SHARE = 0.5       # a second piece at least this big next to the biggest: the other leg, kept until _one_foot


def _one_foot(m, foot: str | None, info):
    """In a legs-flat scan stood up (leg along +z, the front of the shin toward +x): keep only ``foot``.

    Seen from the front, a person's left is on their left, which in this
    frame is +y (x forward, z up). Going up the scan in 25 mm bands from
    ``SHINS_FROM_MM``, the first band whose surface, summed across (y, in
    5 mm steps), has an empty strip at least ``SHINS_GAP_MM`` wide (no
    triangle crosses it) with a good share of surface on each side holds
    two shins. The scan is cut in
    two down the middle of that strip, top to bottom, and the side of
    ``foot`` is kept. Lower down, the feet may touch and be joined; the cut
    separates them there too, along the same line. The cut leaves an open
    edge where they touched, which the torn-scan check reports if it's
    long: the inner side of the foot was hidden against the other one.

    One leg (no such strip), or no ``foot`` given: the scan as it was.
    """
    C, A = m.triangles_center, m.area_faces
    T = m.vertices[m.faces]  # each triangle's corners
    z_lo, z_hi = T[:, :, 2].min(axis=1), T[:, :, 2].max(axis=1)
    y_lo, y_hi = T[:, :, 1].min(axis=1), T[:, :, 1].max(axis=1)
    for z0 in np.arange(SHINS_FROM_MM, z_hi.max(), SHINS_BAND_MM):
        band = (z_hi >= z0) & (z_lo < z0 + SHINS_BAND_MM)  # every triangle reaching into the band
        if A[band].sum() <= 0:
            continue
        edges = np.arange(y_lo[band].min(), y_hi[band].max() + 5.0, 5.0)
        if len(edges) < 3:
            continue
        hist, edges = np.histogram(C[band, 1], bins=edges, weights=A[band])
        cum = np.cumsum(hist) / hist.sum()
        # A strip is empty only if no triangle crosses it, not just if no triangle's centre lies in it: a
        # coarse model's shin is a few wide triangles whose centres leave gaps across the one leg.
        n = len(hist)
        first = np.clip(np.searchsorted(edges, y_lo[band], side="right") - 1, 0, n - 1)
        last = np.clip(np.searchsorted(edges, y_hi[band], side="left") - 1, 0, n - 1)
        last = np.maximum(last, first)  # a triangle flat across y, on a bin's edge, still covers that bin
        crossed = np.zeros(n + 1)
        np.add.at(crossed, first, 1.0)
        np.add.at(crossed, last + 1, -1.0)
        empty = np.cumsum(crossed)[:n] <= 0
        i = 0
        while i < len(hist):
            if not empty[i]:
                i += 1
                continue
            j = i
            while j < len(hist) and empty[j]:
                j += 1
            # bins i..j-1 are empty: a strip from edges[i] to edges[j]
            if (edges[j] - edges[i] >= SHINS_GAP_MM and cum[i - 1] >= SHIN_MIN_SHARE
                    and 1.0 - cum[i - 1] >= SHIN_MIN_SHARE):
                split = float((edges[i] + edges[j]) / 2)
                # touching: some triangle crosses the line they're cut along (lower down, where the feet are),
                # so the cut goes through surface and that side of each foot was never scanned
                touching = bool(((y_lo < split) & (y_hi > split)).any())
                info["two_feet"] = dict(found_mm_up=round(float(z0), 0), split_at_y_mm=round(split, 1),
                                        touching=touching)
                if foot not in ("left", "right"):
                    info["two_feet_warning"] = ("BOTH FEET ARE IN THE SCAN and it isn't said which one this is: "
                                                "scan one foot at a time")
                    return m
                keep = C[:, 1] > split if foot == "left" else C[:, 1] < split
                out = m.copy()
                out.update_faces(keep)
                out.remove_unreferenced_vertices()
                info["two_feet"]["kept"] = foot
                info["two_feet_note"] = (f"both feet were in the scan: the {foot} one was kept (cut between the shins, "
                                         f"{z0:.0f} mm up). Next time, keep the other foot out of the box")
                return out
            i = j
    return m





# A foam print: the dent a foot leaves in a foam impression box, scanned from above.
PRINT_BELOW_TOP_MM = 1.0    # the print starts this far below the foam's top surface
PRINT_MAX_DEPTH_MM = 90.0   # deeper than this is the box's sides or the table, not the print
PRINT_EDGE_MM = 4.0         # ignore this close to the foam's outer edge (the box's walls)
PRINT_MIN_AREA_MM2 = 8000.0
PRINT_SHALLOW_MM = 15.0     # shallower than this, an arch may never have touched the foam
FOAM_TOP_MIN_AREA_MM2 = 5000.0  # the foam's top round the print: a few times this, even for one narrow block
FOAM_TOP_MAX_TILT_DEG = 25.0    # the box may sit this far off level


def _foam_top(m, tries: int = 200, seed: int = 0):
    """The foam's flat top: the highest big flat surface. -> (a point on it, its normal, its points).

    Planes are found whole, at whatever modest tilt the box sits (a table
    needn't be level, and the phone's sense of level is close, not exact):
    pick a patch of upward-facing surface (bigger triangles more often), fit
    its plane from the patch's average normal, and collect everything within
    2.5 mm of that plane. Membership goes by distance only, not by which way
    each triangle faces: on a rough scan the little triangles tilt every
    which way while still lying on the surface. Planes of at least
    ``FOAM_TOP_MIN_AREA_MM2`` are candidates; the highest is the foam's top
    (a table round the box, or a flat-bottomed print, is lower).
    """
    from scipy.spatial import cKDTree

    up = m.face_normals[:, 2] > np.cos(np.radians(FOAM_TOP_MAX_TILT_DEG))
    if not up.any():
        raise FootPrepError("no flat foam surface found: is this a scan of a foam box from above?")
    Ca, Aa = m.triangles_center, m.area_faces
    C, N, A = Ca[up], m.face_normals[up], Aa[up]
    tree = cKDTree(C)
    rng = np.random.default_rng(seed)
    best = None
    for i in rng.choice(len(C), size=min(tries, len(C)), replace=False, p=A / A.sum()):
        nb = tree.query_ball_point(C[i], 15.0)
        c = np.average(C[nb], axis=0, weights=A[nb])
        n = np.average(N[nb], axis=0, weights=A[nb])
        n /= np.linalg.norm(n)
        on = np.abs((Ca - c) @ n) < 2.5
        area = float(Aa[on].sum())
        if area < FOAM_TOP_MIN_AREA_MM2:
            continue
        height = float(np.average(Ca[on, 2], weights=Aa[on]))
        if best is None or height > best[0] + 5.0 or (abs(height - best[0]) <= 5.0 and area > best[3]):
            best = (height, c, n, area)
    if best is None:
        raise FootPrepError("no flat foam surface found: is this a scan of a foam box from above?")
    _, c, n, _ = best
    # Refit exactly from the triangles on it, three times (each fit gathers the whole top better):
    # their centres, weighted by area, and only roughly flat ones (within 45 degrees), so a steep
    # wall triangle whose centre happens to be near the top can't drag the plane.
    Na = m.face_normals
    for _ in range(3):
        on = (np.abs((Ca - c) @ n) < 2.5) & (Na @ n > np.cos(np.radians(45.0)))
        w = Aa[on]
        c = np.average(Ca[on], axis=0, weights=w)
        D = Ca[on] - c
        n = np.linalg.eigh((D * w[:, None]).T @ D)[1][:, 0]  # least-spread direction (3 x 3: any number of points)
        n = n if n[2] > 0 else -n
    P = m.vertices[np.unique(m.faces[on])]
    return c, n, P


BLOCK_GAP_MM = 20.0  # patches of foam top closer than this are one block (a gap in the scan, not between blocks)


def _foam_blocks(m):
    """Outline of each foam block's top (the scan levelled, top at z = 0), shrunk by
    ``PRINT_EDGE_MM``, as one (multi)polygon.

    The top is gathered by height alone (on a rough scan its little
    triangles tilt every which way) and split into connected patches.
    Patches closer than ``BLOCK_GAP_MM`` belong to one block: missing scan
    data can split one block's top, and an outline per fragment would cut
    the print under it. Blocks further apart get an outline each, so the
    walls between them aren't inside one.
    """
    import shapely
    from shapely.geometry import MultiPoint

    on = np.abs(m.triangles_center[:, 2]) < 2.5
    top = m.copy()
    top.update_faces(on)
    top.remove_unreferenced_vertices()
    patches = []
    for mask, area in _pieces(top):
        if area < 0.1 * FOAM_TOP_MIN_AREA_MM2:  # crumbs and specks
            continue
        P = top.vertices[np.unique(top.faces[mask])][:, :2]
        patches.append((shapely.convex_hull(MultiPoint(P)), P, area))
    # group patches within BLOCK_GAP_MM of each other
    groups = shapely.union_all([h.buffer(BLOCK_GAP_MM / 2) for h, _, _ in patches]) if patches else None
    blocks = []
    for g in getattr(groups, "geoms", [groups] if groups is not None else []):
        members = [(P, a) for h, P, a in patches if g.intersects(h)]
        if sum(a for _, a in members) < FOAM_TOP_MIN_AREA_MM2:
            continue
        blocks.append(shapely.convex_hull(MultiPoint(np.vstack([P for P, _ in members]))).buffer(-PRINT_EDGE_MM))
    if not blocks:
        raise FootPrepError("no flat foam surface found: is this a scan of a foam box from above?")
    return shapely.union_all(blocks)


def _table_depth(m, blocks) -> float | None:
    """How far below the foam's top (the scan levelled, top at z = 0) the table round the box is:
    the biggest level, upward-facing surface more than 20 mm down *outside the blocks' outlines*
    (inside them, a deep print's flat bottom looks just like a table), or None if the scan has
    no table. Nothing a print holds is that deep or deeper."""
    import shapely

    C = m.triangles_center
    outside = ~shapely.contains_xy(blocks.buffer(PRINT_EDGE_MM), C[:, 0], C[:, 1])
    up = (m.face_normals[:, 2] > 0.95) & (C[:, 2] < -20.0) & outside
    if not up.any():
        return None
    z, a = m.triangles_center[up, 2], m.area_faces[up]
    hist, edges = np.histogram(z, bins=np.arange(z.min() - 1, z.max() + 6, 5.0), weights=a)
    i = int(np.argmax(hist))
    return float(-edges[i]) if hist[i] >= FOAM_TOP_MIN_AREA_MM2 else None


def _looks_like(placed) -> str | None:
    """Which foot a sole (mat frame, toes toward +y) looks like, from where its arch is.

    The arch is on the inner side: across the middle of the foot, the sole
    stands higher there. Facing the toes, a right foot's inner side is on the
    left (-x), a left foot's on the right (+x). Compared by surface area
    (the area-weighted average height of each side's underside), not by
    point count, which depends on how finely each part happens to be meshed.
    None if the two sides are within a millimetre of each other.
    """
    C, A, N = placed.triangles_center, placed.area_faces, placed.face_normals
    y0, y1 = placed.vertices[:, 1].min(), placed.vertices[:, 1].max()
    L = y1 - y0
    sole = (N[:, 2] < -0.5) & (C[:, 1] > y0 + 0.35 * L) & (C[:, 1] < y0 + 0.6 * L) & (C[:, 2] < 30)
    if A[sole].sum() < 500.0:
        return None
    cx = np.average(C[sole, 0], weights=A[sole])
    sides = [sole & (C[:, 0] < cx), sole & (C[:, 0] >= cx)]
    if any(A[k].sum() < 100.0 for k in sides):
        return None
    hl, hr = (float(np.average(C[k, 2], weights=A[k])) for k in sides)
    if abs(hl - hr) < 1.0:
        return None
    return "right" if hl > hr else "left"


def prepare_impression(mesh, up: str = "y", trim_mm: float | None = LEG_TRIM_MM, foot: str | None = None):
    """Foam-print scan -> (mat-frame mesh of the sole, decisions).

    A foot pressed into foam leaves its sole's exact shape, facing down, just
    as it was: the print *is* the bottom of the foot, held still.
    1. Find the foam's flat top (the highest big level surface) and level it.
    2. The print is everything below that top, inside the foam's outline,
       in one connected piece that opens at the top (the box's walls, its
       closed-off bottom and the table are left out).
    3. Its surface is the sole seen from the foot's side, so its triangles
       are turned to face down, the way the sole faces.
    4. Rest it on a flat floor (``rest_on_hull``): the deepest points (heel
       and ball of the foot) become z = 0, the arch is as high above it as
       the print is shallower there.
    5. Toes to +y: the narrower end is the heel. Centre on the mat.
    With two prints in the scan (a box with a block for each foot), each is
    prepared and the one whose arch is on ``foot``'s inner side is used.
    """
    import shapely
    from shapely.geometry import MultiPoint

    mm, units, factor = imported.to_millimetres(mesh)
    track = [np.diag([factor, factor, factor, 1.0])]
    m = mm.copy()
    _move(m, _up_turn(up), track)
    info = dict(kind="impression", units_detected=units, up_axis=up)
    c, n, top_pts = _foam_top(m)
    R = imported._level(n)
    T = np.eye(4)
    T[:3, :3] = R
    T[:3, 3] = -R @ c
    _move(m, T, track)  # foam top at z = 0, level
    info["foam_top_tilt_deg"] = round(float(np.degrees(np.arccos(np.clip(n[2], -1, 1)))), 2)
    outline = _foam_blocks(m)
    ctr = m.triangles_center
    inside = shapely.contains_xy(outline, m.vertices[:, 0], m.vertices[:, 1])[m.faces].all(axis=1)
    # Below the top, inside a block's outline, and not facing straight down (a box's closed-off
    # bottom does; a rough scan's print triangles tilt every which way, but not that far). Each
    # block has its own outline, so the walls between two blocks are outside both. Anything left
    # that doesn't reach up to the foam's top (a table under the box) is dropped below.
    deepest = PRINT_MAX_DEPTH_MM
    table = _table_depth(m, outline)
    if table is not None:
        deepest = min(deepest, table - 5.0)  # the table showing between blocks or round the box isn't a print
    keep = ((ctr[:, 2] < -PRINT_BELOW_TOP_MM) & (ctr[:, 2] > -deepest) & inside
            & (m.face_normals[:, 2] > -0.9))
    if not keep.any():
        raise FootPrepError("no print found below the foam's top surface")
    m.update_faces(keep)
    m.remove_unreferenced_vertices()
    # a print opens at the foam's top: pieces that don't reach up to it (a table showing under the box) aren't prints
    pieces = _pieces(m, reaches_z=-PRINT_BELOW_TOP_MM - 5)
    if not pieces:
        raise FootPrepError("what's below the foam's top doesn't reach up to it, so it isn't a print in the foam")
    # ranked by upward-facing area: a print's bottom faces up out of the foam; the walls between two
    # blocks (and any box side the scan caught) stand upright, however big they are
    up_area = [(mask, float(m.area_faces[mask & (m.face_normals[:, 2] > 0.5)].sum())) for mask, _ in pieces]
    up_area.sort(key=lambda t: -t[1])
    if up_area[0][1] < PRINT_MIN_AREA_MM2 / 2:
        raise FootPrepError("nothing below the foam's top faces up like the bottom of a print")
    candidates = [up_area[0]] + [p for p in up_area[1:2] if p[1] > 0.4 * up_area[0][1]]

    results, biggest_print = [], 0.0
    for mask, _area in candidates:
        piece = m.copy()
        piece.update_faces(mask)
        piece.remove_unreferenced_vertices()
        pinfo = dict(info)
        piece = _densify(piece, pinfo)  # only the print: the box and the table aren't needed in detail
        biggest_print = max(biggest_print, float(piece.area))
        if piece.area < PRINT_MIN_AREA_MM2:
            continue
        piece.invert()  # the print's surface faces up out of the foam; the sole it holds faces down
        piece = _denoise(piece, pinfo)
        placed, tip, Tr = rest_on_hull(piece)
        Tr = _settle_floor(placed, pinfo) @ Tr
        placed = piece.copy()
        placed.apply_transform(Tr)
        # depth: how far the floor the sole rests on lies below the foam's top (the fitted floor, so
        # a single noisy speck isn't taken for the bottom of the print)
        foam_top_z = (Tr @ np.array([0.0, 0.0, 0.0, 1.0]))[2]
        pinfo["print_deepest_mm"] = round(float(foam_top_z), 1)
        ptrack = [Tr @ track[0]]
        pinfo["tipped_to_rest_deg"] = round(tip, 1)
        placed = _orient_and_trim(placed, pinfo, trim_mm, heel_by="width", track=ptrack)
        results.append((placed, pinfo, _looks_like(placed)))
    if not results:
        raise FootPrepError(f"the print is only {biggest_print / 100:.0f} cm2 of surface: too small for a foot print. "
                            "If there is a print in the scan, scan again closer and in brighter light")

    placed, info, looks = results[0]
    if len(results) > 1:
        match = [r for r in results if foot and r[2] == foot]
        if len(match) == 1:
            placed, info, looks = match[0]
            info["pieces_note"] = f"two prints found (two foam blocks?): used the one that looks like a {foot} foot"
        else:
            info["pieces_warning"] = ("two prints found (two foam blocks?) and it isn't clear which is the "
                                      f"{foot or 'chosen'} foot: the bigger one was used. Scan one print at a time")
    if info["print_deepest_mm"] < PRINT_SHALLOW_MM:
        info["shallow_warning"] = (f"the print is only {info['print_deepest_mm']:.0f} mm deep: the arch may not have reached "
                                   "the foam, and then the insole is flat under it. Press the foot in deeper and scan again")
    info["floor"] = "foam print: the foam's top levelled, then rested on the print's deepest points (heel and ball)"
    return placed, info


PREPARE = {"foot": prepare, "sole_up": prepare_sole_up, "sole_hanging": prepare_sole_hanging,
           "impression": prepare_impression}


def _lid(mesh, trim_mm: float):
    """Close the cut where the leg was trimmed with flat lids facing up.

    Without them, the insole generator's upward rays pass up the open leg
    and hit nothing, which it would report as holes in the scan. With them,
    the rays meet a top surface, which reads (correctly) as "the sole wasn't
    seen here: resting on the floor".
    """
    import manifold3d as m3
    import shapely
    import trimesh

    from shapely.geometry import LineString
    from shapely.ops import polygonize, unary_union

    if not len(mesh.faces):
        return mesh
    # the open edges along the cut (edges used by one face only, both ends near the cut height)
    E = mesh.edges_sorted
    border = trimesh.grouping.group_rows(E, require_count=1)
    E = E[border]
    V = np.asarray(mesh.vertices)
    at_cut = (V[E[:, 0], 2] > trim_mm - 5) & (V[E[:, 1], 2] > trim_mm - 5)
    E = E[at_cut]
    if not len(E):
        return mesh
    lid_z = float(V[np.unique(E), 2].max())
    lines = [LineString([V[a, :2], V[b, :2]]) for a, b in E]
    lids = []
    for poly in polygonize(unary_union(lines)):
        if poly.area < 1.0:
            continue
        for g in getattr(poly.buffer(0), "geoms", [poly.buffer(0)]):
            ring = np.asarray(shapely.geometry.polygon.orient(g, 1.0).exterior.coords)[:-1]
            tri = m3.Manifold.extrude(m3.CrossSection([ring], m3.FillRule.Positive), 1.0).to_mesh()
            Vt = np.asarray(tri.vert_properties)[:, :3]
            F = np.asarray(tri.tri_verts)
            top = F[np.all(Vt[F][:, :, 2] > 0.5, axis=1)]
            Vl = Vt.copy()
            Vl[:, 2] = lid_z
            lid = trimesh.Trimesh(Vl, top, process=True)
            lids.append(lid)
    return trimesh.util.concatenate([mesh, *lids]) if lids else mesh


# What Make insole says about a sole scan whose forefoot was rolled onto one edge. It leads with what to do; then
# what was found and why it stops the insole; then the arrival check's retake steps (completeness.RETAKE_STEPS).
# The studio shows the three parts apart; joined (``rolled_forefoot_said``), they are the refusal's text.
ROLLED_HEADLINE = "No insole from this scan: the forefoot was rolled onto one edge. Scan this foot again."


def rolled_forefoot_words(roll_mm: float | None = None) -> dict:
    """{"headline", "detail", "steps"} for a sole scan with its forefoot rolled onto one edge, ``roll_mm`` how much
    higher one side of the ball sat (completeness.ball_roll_mm; None: not known). The detail keeps the safety
    reason in full: a first fit never adds posting or correction (docs/SAFETY.md)."""
    side = ("One side of the ball of the foot was higher than the other" if roll_mm is None
            else f"One side of the ball of the foot is {roll_mm:.0f} mm higher than the other")
    return dict(headline=ROLLED_HEADLINE,
                detail=side + ". Standing, both sides rest on the floor, so the insole would put a wedge under the "
                "raised side: that is posting, and a first fit never adds posting or correction.",
                steps=completeness.retake_advice("THE FOREFOOT WAS ROLLED ONTO ONE EDGE")["steps"])


def rolled_forefoot_said(words: dict) -> str:
    """``rolled_forefoot_words`` (or the studio's own headline over them) as one paragraph."""
    return f"{words['headline']} {words['detail']} Before scanning again: {' '.join(words['steps'])}"


class RolledForefootError(FootPrepError):
    """A sole scan whose forefoot was rolled onto one edge makes no insole: ``roll_mm`` is by how much."""

    def __init__(self, message: str, roll_mm: float):
        super().__init__(message)
        self.roll_mm = roll_mm


def rolled_forefoot_refusal(info: dict, kind: str) -> str | None:
    """Why no insole is made from this prepared sole scan, or None: its forefoot was rolled onto one edge, by the
    rule the studio's arrival check refuses such a scan by (completeness.ball_roll_mm), with its retake steps
    (completeness.retake_advice). Only for the kinds the arrival check reads (completeness.CHECKED_KINDS).
    Standing, both sides of the ball rest on the floor, so the insole would fill under the raised side: a wedge
    across the forefoot, which is posting, and a first fit never adds posting or correction (docs/SAFETY.md). A
    warning wasn't enough: the files would still be there to print."""
    if kind not in completeness.CHECKED_KINDS:
        return None
    roll = completeness.ball_roll_mm(info)
    return None if roll is None else rolled_forefoot_said(rolled_forefoot_words(roll))


def insole_from_object_capture(mesh, foot: str, up: str = "y", params=None, kind: str = "foot",
                               refuse_rolled: bool = True):
    """Object Capture scan (a foot, a sole-up foot or a foam print) -> first-fit insole, with the prep decisions in its report.

    A sole scan whose forefoot was rolled onto one edge makes no insole: RolledForefootError, saying why and what to do
    next time (``rolled_forefoot_refusal``). ``refuse_rolled=False`` makes it anyway, only for callers that read the
    scan rather than print the insole (scripts/accuracy_eval.py, scripts/second_look_eval.py) or that refuse it themselves in their own words
    (footwear.from_scan, through footwear.unfit_for_a_footbed). The arrival check's other refusals (an end missing,
    torn) stay warnings here (plausibility)."""
    from .. import insole

    if kind not in PREPARE:
        raise FootPrepError(f"kind must be one of {sorted(PREPARE)}")
    placed, info = PREPARE[kind](mesh, up, foot=foot)
    refused = rolled_forefoot_refusal(info, kind) if refuse_rolled else None
    if refused:
        raise RolledForefootError(refused, completeness.ball_roll_mm(info))
    if kind in ("sole_up", "sole_hanging"):
        # relaxed in the air the toes hang up off the floor; standing they lie flat: no fill under them
        from dataclasses import replace

        params = replace(params or insole.InsoleParams(), toes_flat_from=SOLE_UP_TOES_FLAT_FROM)
    ins = insole.from_scan(placed, foot, params)
    if kind in completeness.CHECKED_KINDS:
        # are the toes and the heel there? (see plausibility). The arrival check keeps a scan this measure
        # breaks on (its own failure never blocks a scan), so here too it must not stop the insole.
        try:
            info["completeness"] = completeness.measure(placed, kind)
        except Exception as e:  # noqa: BLE001 - reported as a warning instead
            info["completeness_error"] = f"{type(e).__name__}: {e}"
    ins.report["prep"] = info
    ins.report["warnings"] = plausibility(info, ins.report, foot) + ins.report["warnings"]
    return ins, placed


# An adult foot's footprint: length and width/length ratio well outside these
# means the scan isn't a foot resting on the floor (or wasn't levelled right).
FOOT_LENGTH_MM = (180.0, 330.0)
# The lowest point of the back HEEL_BACK_SHARE of a prepared foot: a heel rests on the floor, so this is
# a few mm at most (the first real sole scan: 1.2 mm). Far above it, the scan's furthest-back part isn't
# the heel's underside: it's missing, and what's left (the ankle, the leg) reaches further back. Two Mac
# rebuilds of that same scan, which lost the heel's underside: 46.3 and 48.4 mm.
HEEL_BACK_SHARE = 0.05
HEEL_OFF_FLOOR_MM = 15.0
# Open (torn) edges within OPEN_EDGE_BELOW_MM of the floor, in total: the first real sole scan has none
# (its only opening is where the leg was cut, higher up); with its toes, heel underside, one side or a
# patch under the arch cut out, 190-593 mm. Object Capture usually closes a gap with guessed surface
# instead, which this can't see (the heel check catches one such case).
SOLE_OPEN_WARN = 0.05  # share of a sole scan's footprint that's a hole up into the foot, before warning
OPEN_EDGE_BELOW_MM = 40.0
OPEN_EDGE_WARN_MM = 50.0
FOOT_RATIO = (0.28, 0.50)
# The two sides of the ball of the foot (_ball_sides) after the floor is set: on the first real left sole-up
# scan (LIDAR_nwb_relaxed_L_20261027-151404-89df), whose forefoot was rolled onto its outer edge, 8.6 mm apart;
# on the right one from the same session (..._R_20261027-151404-2349), 1.2 mm. The tripod floor
# (_settle_floor) doesn't level a roll that big: it looks for the ball's sides only up to UNLOADED_CONTACT_MM.
# 5 mm is a judgment between the two: past it, the fill under the raised side is a wedge that changes how
# the foot stands. Since 2026-11-25 (rest_on_hull(by="contact")) 89df reads 1.0 mm and 2349 0.0 mm: the 8.6 mm
# came from the floor the old rule chose, not from the foot. So no real scan has shown a roll this check needs yet;
# it stays for a foot that is held rolled.
BALL_ROLL_WARN_MM = 5.0
INVENTED_SOLE_SHARE = 0.9


def plausibility(info: dict, report: dict, foot: str | None = None) -> list[str]:
    """Warnings that the result shouldn't be trusted, in plain words. Empty when it looks like a foot."""
    out = []
    kind = info.get("kind", "foot")
    fp = info["footprint_mm"]
    L, W = fp["length"], fp["width"]
    ratio = W / max(L, 1e-9)
    if not (FOOT_LENGTH_MM[0] <= L <= FOOT_LENGTH_MM[1]) or not (FOOT_RATIO[0] <= ratio <= FOOT_RATIO[1]):
        out.append(f"DOESN'T LOOK LIKE A FOOT ON THE FLOOR: the part touching the floor is {L:.0f} x {W:.0f} mm "
                   f"(an adult foot is about {FOOT_LENGTH_MM[0]:.0f}-{FOOT_LENGTH_MM[1]:.0f} mm long and "
                   f"{FOOT_RATIO[0]:.2f}-{FOOT_RATIO[1]:.2f} times as wide as long). Don't print this insole.")
    if kind == "foot" and report["sole"]["seen"] > INVENTED_SOLE_SHARE:
        out.append(f"THE SOLE MAY BE INVENTED: the model has a surface under {report['sole']['seen']:.0%} of the "
                   "footprint, but a foot resting on the floor hides most of its sole. Object Capture closes the "
                   "bottom of a model by itself, so this underside is probably guessed, not scanned. "
                   "Don't trust the arch shape from this scan.")
    if kind != "foot" and report["sole"].get("open_above", 0.0) > SOLE_OPEN_WARN:
        out.append(f"{report['sole']['open_above']:.0%} OF THE SOLE IS A HOLE: looking up there, the scan sees the "
                   "inside of the foot, so the sole's surface is missing. The insole is flat there, whatever the "
                   "foot's shape. Scan again, covering the whole sole.")
    if kind != "foot" and report["sole"]["seen"] < 0.6:
        out.append(f"ONLY {report['sole']['seen']:.0%} OF THE SOLE WAS SCANNED: this kind of scan should show "
                   "nearly all of it. Scan again, covering the whole sole.")
    if kind in ("sole_up", "sole_hanging") and info.get("tipped_to_rest_deg", 0) > SOLE_UP_MAX_TIP_DEG:
        out.append(f"the scan had to be tipped {info['tipped_to_rest_deg']:.0f} degrees to rest the sole flat: "
                   "was the sole really facing the ceiling? Check the insole's shape before printing.")
    # the foot's own highest fill, printed or not: where the outline ends doesn't move the arch
    peak = report.get("foot_max_fill_mm", report["max_fill_mm"])
    if kind != "foot" and foot and peak >= 3:
        y = report.get("foot_max_fill_at_mm", report["max_fill_at_mm"])["y"]
        inner = y > 0 if foot == "right" else y < 0
        if not inner:
            out.append(f"THE ARCH IS ON THE OUTSIDE: the highest fill is on the outer side of the {foot} foot. "
                       f"Is this really the {foot} foot? Check before printing.")
    if info.get("surface_noise_mm", 0) > ROUGH_SCAN_MM:
        out.append(f"the scan's surface is rough ({info['surface_noise_mm']} mm of noise). It was smoothed and the "
                   "floor set from the heel and the ball of the foot, but on test shapes this much noise still left "
                   "the sole off by up to about a millimetre and the floor tipped by up to about a degree. "
                   "Scan again more slowly, in brighter, even light.")
    if info.get("heel_back_above_floor_mm", 0.0) > HEEL_OFF_FLOOR_MM:
        out.append(f"THE HEEL MAY BE MISSING: the back of the scan is {info['heel_back_above_floor_mm']:.0f} mm above the "
                   "floor, but a heel rests on it. The underside of the heel probably wasn't scanned, so the "
                   "insole's length, heel and floor can't be trusted. Scan again, covering the whole heel.")
    # only for the sole scans: a foam print is cut out of the foam, and a foot standing on the floor can have
    # no bottom at all, both open by design
    if kind in ("sole_up", "sole_hanging") and info.get("open_edges_near_floor_mm", 0.0) > OPEN_EDGE_WARN_MM:
        out.append(f"THE SCAN IS TORN NEAR THE FLOOR: {info['open_edges_near_floor_mm']:.0f} mm of open edges within "
                   f"{OPEN_EDGE_BELOW_MM:.0f} mm of the floor, where part of the foot (toes, heel, a side or the "
                   "sole) is missing. Scan again, covering the whole foot.")
    sides = info.get("ball_sides_above_floor_mm")
    if kind in ("sole_up", "sole_hanging") and sides:
        lift = abs(sides["plus_x"] - sides["minus_x"])
        if lift > BALL_ROLL_WARN_MM:
            out.append(f"THE FOREFOOT WAS ROLLED ONTO ONE EDGE: one side of the ball of the foot is {lift:.0f} mm higher "
                       "than the other. Standing, both sides rest on the floor, so the insole would fill under the "
                       "raised side: a wedge (posting), which a first fit must not have. Don't print this insole. "
                       "Scan again with the ankle held at a right angle and the sole facing straight up.")
    if "completeness" in info:
        out += completeness.problems(info["completeness"]) + completeness.notes(info["completeness"])
    if "completeness_error" in info:
        out.append(f"the check for missing toes or heel couldn't run ({info['completeness_error']}): look at both "
                   "ends of the outline before printing.")
    for k in ("two_feet_warning", "two_feet_note", "toes_warning", "heel_warning", "pieces_warning", "shallow_warning"):
        if k in info:
            out.append(info[k])
    return out
