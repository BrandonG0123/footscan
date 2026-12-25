"""A flat 1.5 mm sheet in an insole's bottom outline, to print before the insole and lay in the empty shoe.

What it is for: the length and width of the insole's bottom can be looked at in the shoe before a long TPU print. The
sheet is the insole's bottom outline (the part that lies on the bed, and in the shoe) pushed straight up 1.5 mm, and
nothing else. The heel cup and the arch wall stand above that outline, so the sheet does not show them; an arch wall
makes the insole wider above it. It is NOT A MEDICAL DEVICE and not an insole: nobody stands or walks on it.

    python -m footscan.fit_test reports/my-insole/right-insole.3mf

It reads the .3mf ``footscan insole`` writes, which says itself which foot it is for (an STL can't), and writes a new
file beside it. It checks footscan's own label and notes in the file, and that the shape is one closed solid with a flat
bottom in one piece; a file changed since that still passes those checks is taken as it is. The sheet's name holds the
foot, the insole's length and width, and a mark made from the outline, so the sheet of an insole made again in another
shape gets another name. No file that was there is ever replaced or deleted.

How close the outline is: the insole's file holds triangles, not the outline, so the outline is worked out from them
(outline_of_mesh). The tests hold it to within 0.5 mm of the outline the insole was made with, all the way round.
Frame, as the insole's: mm, x forward from the back of the heel, y toward the foot's left, z up, bottom at z = 0. The
shape is never mirrored or scaled, and lies on the bed where the insole does.
Checked on SYNTHETIC feet only (tests/test_fit_test.py); no sheet has been printed yet.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

from .insole import ARCH_WALL_RISE, BAMBU_NO_PRINT_CORNER, read_3mf, write_3mf

SHEET_MM = 1.5       # how thick the sheet is
FLAT_MM = 0.001      # a point this close to the lowest one lies on the bed (a 3MF's points have 4 decimals)
WAVE_MM = 3.0        # along the arch wall, bumps a circle of this radius can't get into are taken off the edge
SIMPLER_MM = 0.01    # points this close to the straight line between their neighbours are left out
LEAST_MM3 = 1.0      # less volume than this is no solid
FAR_MM = 1e6         # a point further out than this (1 km), or not a number at all, is a damaged file

SYNTHETIC = "SYNTHETIC TEST GEOMETRY, not a foot. "   # as insole.write_outputs says it
# how the notes in a whole insole's 3MF start (insole.write_outputs): an arch trial's, or a sheet's, start otherwise
INSOLE_NOTES = re.compile(rf"({re.escape(SYNTHETIC)})?Footscan first-fit insole \((left|right) foot\)\.")

USE = ("NOT A MEDICAL DEVICE and not an insole: a flat test piece, never stood or walked on. How to use it: print it "
       "at 100% scale, take the shoe's own insole out, lay the sheet flat in the empty shoe, and look at its length "
       "and width. The side that was on the print bed faces down: turned over, it is the other foot's shape. It shows "
       "the bottom outline only, not the heel cup or an arch wall, which stand above it.")


def _one_solid(V, F):
    """The mesh's points (n x 3, mm) and triangles as arrays, if they are one whole solid; else ValueError, in plain
    words. One whole solid: every edge belongs to exactly two triangles, which run along it opposite ways (so none is
    missing, doubled or turned round), every triangle is joined to every other across edges, and something is inside.
    Points at the same place count as one."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    V, F = np.asarray(V), np.asarray(F)
    if not V.size or not F.size:
        raise ValueError("there is no solid in it")
    V = V.astype(float).reshape(-1, 3)
    if not (np.abs(V) < FAR_MM).all():   # false for "not a number" too
        raise ValueError("it is damaged: a point in it isn't at a real place")
    if F.min() < 0 or F.max() >= len(V):   # one below 0 would quietly count back from the last point
        raise ValueError("it is damaged: a triangle in it names a point that isn't there")
    V, corners = np.unique(V[F.astype(int).ravel()] + 0.0, axis=0, return_inverse=True)   # + 0.0: -0 is 0
    F = corners.reshape(-1, 3)
    edges = F[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)   # three rows a triangle
    each_way = np.unique(edges, axis=0, return_counts=True)[1]
    _, edge, both_ways = np.unique(np.sort(edges, axis=1), axis=0, return_inverse=True, return_counts=True)
    if (each_way != 1).any() or (both_ways != 2).any():
        raise ValueError("it is damaged: its surface isn't closed, or has a triangle twice or turned the wrong way "
                         "round")
    a, b = (np.argsort(edge.reshape(-1), kind="stable") // 3).reshape(-1, 2).T   # the two triangles at each edge
    joined = coo_matrix((np.ones(len(a)), (a, b)), shape=(len(F), len(F)))
    if connected_components(joined, directed=False)[0] > 1:
        raise ValueError("it holds more than one solid, or a hollow")
    T = V[F] - V[0]
    if np.einsum("ij,ij->", T[:, 0], np.cross(T[:, 1], T[:, 2])) / 6 < LEAST_MM3:   # below 0: inside out
        raise ValueError("there is no solid in it")
    return V, F


def outline_of_mesh(V, F):
    """The bottom outline of an insole, read from its points and triangles -> a shapely polygon (mm, the same frame).

    The triangles lying flat at the lowest height, joined, are the bottom: that is the whole answer all round an insole
    without an arch wall. Along an arch wall they stop short of the outline: the wall leans out from the outline's edge
    and the solid's triangles aren't cut along that edge, so some have one corner on the bed and another a little way up
    the wall, with the outline running somewhere across them (each is about insole.REFINE_MM long). The wall itself
    says where: its underside rises ARCH_WALL_RISE mm per mm out from the outline, so a point of it h mm up is
    h / ARCH_WALL_RISE mm from the outline, and nothing nearer to that point than that is bottom. So the triangles that
    cross the edge are added to the flat ones, a circle of that size round every point of the wall's underside is cut
    out, and the small bumps left between neighbouring circles are smoothed off.

    ValueError if the mesh isn't one whole solid (_one_solid), if it has no flat bottom, or if that isn't one piece or
    has a hole in it, whatever the hole's size. The exception is a hole within about 2 mm of an arch wall, among the
    triangles that cross the edge: it can't be told from the edge, and can come out as a dent in it."""
    import shapely

    V, F = _one_solid(V, F)
    T = V[F]
    height = T[:, :, 2] - T[:, :, 2].min()
    on_bed = height <= FLAT_MM                     # each triangle's corners
    a, b = T[:, 1, :2] - T[:, 0, :2], T[:, 2, :2] - T[:, 0, :2]
    down = (a[:, 1] * b[:, 0] - a[:, 0] * b[:, 1]) / 2   # its area seen from below; 0 or less: it doesn't face down
    flat = on_bed.all(axis=1) & (down > 0)
    if down[flat].sum() < 0.5 * down[down > 0].sum():
        raise ValueError("it has no flat bottom to read an outline from")
    outline = shapely.union_all(shapely.polygons(T[flat][:, :, :2]))
    _one_piece(outline)   # before the wall's triangles are added, which could cover a hole

    leaning = (down > 1e-3) & ~on_bed.all(axis=1)
    crossing = leaning & on_bed.any(axis=1)
    if crossing.any():
        up = height[leaning].ravel()
        points = np.unique(np.c_[T[leaning][:, :, :2].reshape(-1, 2), up][up > FLAT_MM], axis=0)
        past = shapely.union_all(shapely.buffer(shapely.points(points[:, :2]), points[:, 2] / ARCH_WALL_RISE,
                                                quad_segs=16))
        reaches = shapely.union_all(shapely.polygons(T[flat | crossing][:, :, :2])).difference(past)
        outline = outline.union(reaches.buffer(-WAVE_MM, quad_segs=16).buffer(WAVE_MM, quad_segs=16))
        _one_piece(outline)
    return outline.simplify(SIMPLER_MM)


def _one_piece(outline) -> None:
    if outline.geom_type != "Polygon":
        raise ValueError("its flat bottom isn't one piece")
    if len(outline.interiors):
        raise ValueError("its flat bottom has a hole in it")


def sheet(outline):
    """The outline (a shapely polygon, mm) pushed straight up to SHEET_MM: a flat sheet with upright sides, its bottom
    on z = 0, as a closed trimesh."""
    import trimesh

    from .footwear import _prism   # a polygon pushed straight up, with manifold3d

    solid = _prism(outline, 0.0, SHEET_MM).to_mesh()
    mesh = trimesh.Trimesh(np.asarray(solid.vert_properties)[:, :3], np.asarray(solid.tri_verts), process=True)
    _one_solid(mesh.vertices, mesh.faces)
    return mesh


def read_insole(path: Path):
    """The .3mf ``footscan insole`` wrote -> (points, triangles, foot, synthetic, placement on the bed). Which foot it
    is comes from the file's own notes. ValueError, in plain words, if it can't be read, isn't one plain object in mm,
    or lacks footscan's label or the start of a whole insole's notes. ``path`` is read twice: give it a copy nobody
    else writes (make)."""
    from . import bambu

    try:
        V, F, _, notes, _ = bambu._load_insole(path)   # refuses another unit, a mirrored or scaled one, a project
        file = read_3mf(path)
    except Exception as e:  # noqa: BLE001 - a damaged file fails in many ways: one plain line for all of them
        why = str(e).split("; give the insole ")[0]   # bambu's own words, without its advice: it takes an STL too
        why = why if why.startswith(f"{path.name}: ") else f"{path.name}: not a file this can read"
        raise ValueError(f"{why}; give the insole's .3mf, as footscan insole wrote it") from None
    said, turn = INSOLE_NOTES.match(notes), file["transform"]
    if not said or not turn or file["metadata"].get("Application") != "footscan":
        raise ValueError(f"{path.name}: it isn't a whole insole as footscan insole wrote it, with its foot named in "
                         "it: give that .3mf, or make the insole again")
    placement = dict(angle_deg=float(np.degrees(np.arctan2(turn[1], turn[0]))), shift_mm=turn[9:11])
    return V, F, said.group(2), bool(said.group(1)), placement


# What a drive that has no second names for a file answers (exFAT, FAT32).
NO_LINKS = {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS, errno.EINVAL}


def make(source: Path):
    """The sheet for the insole in ``source``, written beside it -> (its path, whether it is new, a line about it).
    Everything comes from one reading of ``source``. ValueError or OSError if it can't be made, if ``source`` was
    changed meanwhile, or if another file has the sheet's name; nothing new is left then."""
    if source.suffix.lower() == ".stl":
        raise ValueError(f"{source.name}: an STL doesn't say which foot it is for: give the insole's .3mf, which "
                         f"footscan insole writes beside it ({source.stem}.3mf)")
    if source.suffix.lower() != ".3mf":
        raise ValueError(f"{source}: give the insole's .3mf, as footscan insole wrote it")
    if not source.is_file():
        raise ValueError(f"{source}: no such file")
    read = source.read_bytes()
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / source.name
        copy.write_bytes(read)
        V, F, foot, synthetic, placement = read_insole(copy)
    try:
        outline = outline_of_mesh(V, F)
    except ValueError as e:
        raise ValueError(f"{source.name}: {e}") from None
    mesh, tag = sheet(outline), SYNTHETIC if synthetic else ""
    mark = hashlib.sha256((np.round(mesh.vertices, 4) + 0.0).tobytes()).hexdigest()[:8]
    long, wide = np.ptp(V[:, :2], axis=0)
    size = f"{long:.1f}x{wide:.1f}mm"
    out = source.with_name(f"fit-test-{foot}-{size}-{mark}.3mf")
    with tempfile.TemporaryDirectory() as folder:
        write_3mf(mesh, Path(folder) / out.name, title=f"{tag}{foot} foot fit test, insole {size}, {mark}",
                  notes=f"{tag}Footscan fit test: a flat {SHEET_MM:g} mm sheet in the bottom outline of the {foot} "
                        f"insole. {USE}",
                  placement=dict(placement, bed_mm=256.0, exclude=[list(map(float, p)) for p in BAMBU_NO_PRINT_CORNER]))
        data = (Path(folder) / out.name).read_bytes()
    if not (source.is_file() and source.read_bytes() == read):
        raise ValueError(f"{source.name}: it changed while its sheet was being made: run this again")
    new = True
    try:
        # Written whole in a folder of its own, then given its name, which fails if anything has that name. So whatever
        # goes wrong, and whatever another program does meanwhile, only what this made itself is ever cleared away.
        with tempfile.TemporaryDirectory(prefix=".fit-test-", dir=out.parent) as folder:
            whole = Path(folder) / out.name
            whole.write_bytes(data)
            try:
                os.link(whole, out)
            except OSError as e:
                if e.errno not in NO_LINKS:
                    raise
                with out.open("xb") as f:   # a USB stick or SD card: only ever a new file, and never cleared away
                    f.write(data)
    except FileExistsError:
        if not (out.is_file() and out.read_bytes() == data):
            raise ValueError(f"{out.name} is there already with something else in it: move it away first") from None
        new = False
    x, y, z = np.ptp(mesh.vertices, axis=0)
    return out, new, f"{tag}flat fit-test sheet for the {foot} insole: {x:.1f} mm long, {y:.1f} mm wide, {z:g} mm thick"


def main(argv=None) -> int:
    """The command. 0 when the sheet is there; 1, with one plain line on stderr, for anything that stops it."""
    import argparse

    ap = argparse.ArgumentParser(prog="python -m footscan.fit_test",
                                 description=f"a flat {SHEET_MM:g} mm sheet in a written insole's bottom outline, to "
                                             "print first and lay in the empty shoe. " + USE)
    ap.add_argument("insole", type=Path, help="the insole's .3mf, as footscan insole wrote it")
    source = ap.parse_args(argv).insole
    try:
        out, new, line = make(source)
    except (ValueError, OSError, RuntimeError) as e:   # a link to itself is a RuntimeError
        print("fit test: " + " ".join(str(e).split()), file=sys.stderr)
        return 1
    print(line)
    print(f"  {'written' if new else 'there already, the same'}: {out}")
    others = sorted(p.name for p in out.parent.glob("fit-test-*.3mf") if p != out)
    if others:
        print(f"  other fit-test files in this folder: {', '.join(others)}")
    print("  on the bed it lies where the insole does")
    print(USE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
