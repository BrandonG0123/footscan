"""Do insoles come out the same? Two checks, for the goal's "repeatable" section.

1. **Same scan, same file** (``same_scan``). Make the insole from one scan
   several times, each in a fresh Python process with a different hash seed,
   and compare every file it writes byte for byte (SHA-256): nothing in the
   result may depend on when or where it was made. It found one thing that
   did (fixed): the 3MF is a zip, and zip entries carry the time they were
   written, so two makes a few seconds apart differed although their shape
   was identical (``insole.ZIP_DATE_TIME``).

2. **Two scans, the same insole** (``compare``). Two scans of one foot are
   never the same file, so their insoles can't be either: the question is how
   much the insoles differ where it matters. Both are made the way the studio
   makes them (the designed top, one outline length for both, so the outline
   is the same shape), then lined up flat on the table by their outlines only
   (slid and turned; ``recon/compare.py``'s fit), because where each scan sat
   on the mat is arbitrary. Then:

   - the top surface: the printed shell's top height at every point 3 mm or more in
     from both edges, read off each solid by a ray straight down, and the
     difference (typical = median, p95, the largest);
   - the arch support as printed (``arch_fill``: its height above the base and
     where along the foot it peaks);
   - the heel cup's rim at the back and along each side (``heel_cup_rim_mm``).

   The goal's target is 1 mm (``TARGET_MM``) on the arch support's height and
   on each heel cup rim.

``moved`` re-places a scan on the mat (turned, slid, tilted) without changing
its shape: the same foot scanned standing somewhere else. Insoles from a scan
and its moved copies show how much of any difference the processing adds by
itself, before a second real scan adds the phone's own. Those copies are
SYNTHETIC repeats and are reported as such.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

TARGET_MM = 1.0          # the goal: two scans of one foot give insoles within this on arch height and heel cup
EDGE_MM = 3.0            # the top is compared this far in from both outlines (the rounded edge falls steeply)
GRID_MM = 1.0
# One length for both insoles, so their outlines are the same shape: the owner's shoe's insole length, the same
# number review-spec.json checks every new insole against (ASICS Gel Resolution X, US men's 9.5: 27.5 cm on the
# size chart; a chart number, not a ruler measurement of the stock insole, which would settle it). Prints from
# 18 Nov to 4 Dec 2026 were made at 280 mm, a working length nothing recorded a source for; 275 has one, and an
# insole a little short still drops into the shoe where one a little long rides up at the toe.
DEFAULT_LENGTH_MM = 275.0


class TooFarApart(ValueError):
    """compare: the two insoles hardly overlap once lined up, so there is nothing to compare."""


@dataclass(frozen=True)
class Scan:
    """One scan as Make insole reads it: the mesh file, which foot, what kind of scan, which axis is up."""
    mesh: Path
    foot: str
    kind: str = "sole_up"
    up: str = "y"
    label: str = ""
    person: str = ""   # whose foot (people.person_of): "" the owner's, or a mesh file's (it doesn't say)


def scan_from(path, foot: str | None = None, kind: str | None = None, up: str | None = None) -> Scan:
    """A studio capture folder (its capture.json says the foot, kind and up axis; mesh.ply is the model) or a mesh
    file (``foot`` needed; ``kind`` default sole_up). ``kind`` and ``up`` given here override a capture's own; its
    foot is its own (``foot`` is for a mesh file, which doesn't say)."""
    p = Path(path)
    if p.is_dir():
        meta = json.loads((p / "capture.json").read_text(encoding="utf-8"))
        if meta.get("method") != "imported_mesh" or not (p / "mesh.ply").is_file():
            raise ValueError(f"{p.name}: not an imported phone scan with a mesh.ply")
        from .people import person_of

        return Scan(p / "mesh.ply", meta["foot"], kind or meta.get("scan_kind") or "foot",
                    up or (meta.get("mesh") or {}).get("up", "y"), p.name, person_of(meta))
    if foot not in ("left", "right"):
        raise ValueError("a mesh file needs --foot left or right")
    return Scan(p, foot, kind or "sole_up", up or "y", p.name)


def make(scan: Scan, length_mm: float | None = DEFAULT_LENGTH_MM, surface: str | None = None, build: str | None = None,
         mesh=None):
    """The insole Make insole makes from this scan (foot_prep.insole_from_object_capture, with the studio's top and
    build, server.STUDIO_SURFACE and STUDIO_BUILD, unless ``surface`` / ``build`` say otherwise), at ``length_mm``
    (the generic outline; None: sized from the foot, as with no shoe given). ``mesh``: use this geometry instead of
    reading the file (a moved copy)."""
    from . import insole, server
    from .recon import foot_prep
    from .recon.imported import load_geometry

    params = insole.InsoleParams(target_length_mm=length_mm, surface=surface or server.STUDIO_SURFACE)
    params = insole.with_build(params, build or server.STUDIO_BUILD)
    geometry = load_geometry(scan.mesh) if mesh is None else mesh
    ins, _ = foot_prep.insole_from_object_capture(geometry, scan.foot, up=scan.up, kind=scan.kind, params=params)
    return ins


# ---------------------------------------------------------------------------
# 1. same scan, same file
# ---------------------------------------------------------------------------
def file_hashes(folder: Path) -> dict[str, str]:
    """SHA-256 of every file in ``folder``, by name."""
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(Path(folder).iterdir()) if f.is_file()}


def shape_hash(threemf: Path) -> str:
    """SHA-256 of a 3MF's model (its 3D/3dmodel.model: every vertex and triangle, as written): the shape alone,
    whatever zip library packed it, so two computers can be compared even if their zip compression differs."""
    import zipfile

    with zipfile.ZipFile(threemf) as z:
        return hashlib.sha256(z.read("3D/3dmodel.model")).hexdigest()


def _write_one(scan: Scan, out: Path, length_mm, surface: str | None, build: str | None) -> None:
    """Make the insole and write every file the studio writes for it (insole.write_outputs) into ``out``."""
    from . import insole

    insole.write_outputs(make(scan, length_mm, surface, build), out, "insole", scan.label or scan.mesh.name)


def same_scan(scan: Scan, work: Path, runs: int = 3, length_mm: float | None = DEFAULT_LENGTH_MM,
              surface: str | None = None, build: str | None = None) -> dict:
    """Make the insole from ``scan`` ``runs`` times, each in its own fresh process (hash seed 0, 1, 2, ...), into
    ``work``/run-1, run-2, ...; compare every file's SHA-256. -> {"same": bool, "files": {name: hash or [hashes]},
    "differ": [names], "shape": the 3MF's shape_hash (a list if the runs' differ)}."""
    if runs < 2:
        raise ValueError("make it at least twice to compare")
    work = Path(work)
    spec = json.dumps(dict(mesh=str(scan.mesh), foot=scan.foot, kind=scan.kind, up=scan.up, label=scan.label,
                           length_mm=length_mm, surface=surface, build=build))
    runs_hashes, shapes = [], []
    for i in range(runs):
        out = work / f"run-{i + 1}"
        # a kept folder (footscan repeat --keep) may hold an earlier run's files: a file this run doesn't write
        # would be compared as if it had, so each run starts from an empty folder
        shutil.rmtree(out, ignore_errors=True)
        env = dict(os.environ, PYTHONHASHSEED=str(i))
        done = subprocess.run([sys.executable, "-m", "footscan.insole_repeat", spec, str(out)], env=env,
                              capture_output=True, text=True, encoding="utf-8")
        if done.returncode != 0:
            raise RuntimeError(f"run {i + 1} failed: {done.stderr.strip()[-500:]}")
        runs_hashes.append(file_hashes(out))
        shapes.append(shape_hash(out / "insole.3mf"))
    names = sorted(set().union(*runs_hashes))
    files, differ = {}, []
    for n in names:
        hs = [h.get(n) for h in runs_hashes]
        if len(set(hs)) == 1:
            files[n] = hs[0]
        else:
            files[n] = hs
            differ.append(n)
    return dict(same=not differ, runs=runs, files=files, differ=differ,
                shape=shapes[0] if len(set(shapes)) == 1 else shapes)


# ---------------------------------------------------------------------------
# 2. two scans, the same insole?
# ---------------------------------------------------------------------------
def moved(mesh, turn_deg: float = 0.0, slide=(0.0, 0.0), tilt_deg: float = 0.0, up: str = "y"):
    """A copy of a scan (as handed over: ``up`` is its up axis) re-placed on the mat: turned ``turn_deg`` about
    the up axis, slid ``slide`` (two numbers, in the file's own units) along the floor, and tipped ``tilt_deg``
    about a level axis (a phone's sense of "down" a little off). Its shape is untouched."""
    import trimesh

    m = mesh.copy()
    axis = (0, 1, 0) if up == "y" else (0, 0, 1)
    level = (1, 0, 0)
    c = m.vertices.mean(axis=0)
    T = trimesh.transformations.rotation_matrix(np.radians(turn_deg), axis, c)
    T = trimesh.transformations.rotation_matrix(np.radians(tilt_deg), level, c) @ T
    m.apply_transform(T)
    shift = np.zeros(3)
    floor = [0, 2] if up == "y" else [0, 1]
    shift[floor] = slide
    m.apply_translation(shift)
    return m


def _top(mesh, P: np.ndarray) -> np.ndarray:
    """The solid's top at points P (n x 2, its own frame): a ray straight down from above, the first hit's height.
    NaN where it misses."""
    zmax = float(mesh.bounds[1, 2]) + 10.0
    origins = np.c_[P, np.full(len(P), zmax)]
    dirs = np.tile([0.0, 0.0, -1.0], (len(P), 1))
    loc, ray, _ = mesh.ray.intersects_location(origins, dirs, multiple_hits=False)
    out = np.full(len(P), np.nan)
    out[ray] = loc[:, 2]
    return out


def compare(a, b) -> dict:
    """Two insoles (insole.Insole) of the same foot -> how they differ (the module docstring), in mm."""
    import shapely

    from .recon.compare import _fit_outlines

    oa, ob = a.surface["outline"], b.surface["outline"]
    R, t, gap = _fit_outlines(oa, ob, keep=1.0)
    x0, y0, x1, y1 = oa.bounds
    xs, ys = np.arange(x0, x1, GRID_MM), np.arange(y0, y1, GRID_MM)
    X, Y = np.meshgrid(xs, ys)
    P = np.c_[X.ravel(), Y.ravel()]
    Pb = (P - t) @ R  # a's point in b's own frame (R orthonormal: see recon/compare.py)
    inner = (shapely.contains_xy(oa.buffer(-EDGE_MM), P[:, 0], P[:, 1])
             & shapely.contains_xy(ob.buffer(-EDGE_MM), Pb[:, 0], Pb[:, 1]))
    za, zb = _top(a.mesh, P[inner]), _top(b.mesh, Pb[inner])
    ok = np.isfinite(za) & np.isfinite(zb)
    d = zb[ok] - za[ok]
    if len(d) < 200:
        raise TooFarApart("the two insoles hardly overlap once lined up")

    def arch(ins):
        f = ins.report.get("arch_fill") or {}
        return f.get("max_mm"), f.get("share")

    def rims(ins):
        return ins.report.get("heel_cup_rim_mm") or {}

    (ha, sa), (hb, sb) = arch(a), arch(b)
    ra, rb = rims(a), rims(b)
    rim_diff = {k: (rb[k] - ra[k] if ra.get(k) is not None and rb.get(k) is not None else None)
                for k in ("back", "inner", "outer")}
    arch_diff = hb - ha if ha is not None and hb is not None else None
    # against the target unrounded (rims are reported to 0.1 mm: 1.04 apart would round to 1.0 and pass)
    within = all(v is not None and abs(v) <= TARGET_MM + 1e-9 for v in [arch_diff, *rim_diff.values()])
    rim_diff = {k: None if v is None else round(v, 2) for k, v in rim_diff.items()}
    arch_diff = None if arch_diff is None else round(arch_diff, 2)
    la, lb = a.surface["outline"].length, b.surface["outline"].length
    return dict(
        within_target=within, target_mm=TARGET_MM,
        arch_support_mm=dict(a=ha, b=hb, difference=arch_diff),
        arch_peak_share=dict(a=sa, b=sb, difference=round(sb - sa, 2) if sa is not None and sb is not None else None),
        heel_cup_rim_mm=dict(a=ra, b=rb, difference=rim_diff),
        top_mm=dict(points=int(len(d)), typical=round(float(np.median(np.abs(d))), 2),
                    p95=round(float(np.percentile(np.abs(d), 95)), 2), largest=round(float(np.max(np.abs(d))), 2),
                    bias=round(float(np.mean(d)), 2), within_1mm=round(float(np.mean(np.abs(d) <= 1.0)), 3)),
        outline=dict(a=dict(length_mm=a.report["length_mm"], width_mm=a.report["width_mm"]),
                     b=dict(length_mm=b.report["length_mm"], width_mm=b.report["width_mm"]),
                     same_shape=bool(abs(la - lb) < 0.5), mean_gap_mm=round(gap, 2)),
        lined_up=dict(turned_deg=round(float(np.degrees(np.arctan2(R[1, 0], R[0, 0]))), 2),
                      slid_mm=[round(float(v), 1) for v in t]),
    )


def verdict(r: dict) -> str:
    """One plain sentence."""
    a, h = r["arch_support_mm"], r["heel_cup_rim_mm"]["difference"]
    rims = ", ".join(f"{k} {abs(v)}" if v is not None else f"{k} not measured" for k, v in h.items())
    t = r["top_mm"]
    head = (f"Within the {r['target_mm']:g} mm target." if r["within_target"]
            else f"Not within the {r['target_mm']:g} mm target.")
    arch = f"{abs(a['difference'])} mm" if a["difference"] is not None else "not measured"
    return (f"{head} Arch support differs by {arch}; heel cup rim by {rims} mm; the top by {t['typical']} mm at a "
            f"typical point and {t['p95']} mm over 95% of it (largest {t['largest']} mm).")


# ---------------------------------------------------------------------------
# 3. two prints of one file
# ---------------------------------------------------------------------------
# Where two prints of one file are measured, as shares of the outline's length from its back end, on the outline's
# middle line except the arch (on the arch support's own peak, ``arch_fill``): the heel's middle, the ball, the toes.
PRINT_POINTS = (("heel", 0.12), ("ball", 0.70), ("toes", 0.88))
PRINT_THICKNESS_MM = 0.3   # two prints agree if each point's thickness is within this (a JUDGMENT: 1.5 layers at 0.2)
PRINT_MASS_SHARE = 0.03    # and their weights within this share of each other (a JUDGMENT, nothing printed yet)


def print_check(ins) -> dict:
    """What to measure on two prints of one insole file to see they came out the same: the printed shell's height
    above the table at four points (the heel's middle, the arch support's peak, the ball, the toes), each located by
    how far it is from the back of the insole and from its inner edge, with the file's own height there; and its
    solid volume (the slicer's weight depends on its infill, so the two prints are weighed against each other)."""
    import shapely

    from .insole import _middle_at

    outline = ins.surface["outline"]
    x0, _, x1, _ = outline.bounds
    length = x1 - x0
    inner_left = ins.foot == "right"  # the output frame's y is toward the foot's left: a right foot's inner side

    def at(x, y):
        z = float(_top(ins.mesh, np.array([[x, y]]))[0])
        cut = outline.intersection(shapely.LineString([(x, -1e3), (x, 1e3)]))
        _, cy0, _, cy1 = cut.bounds
        return dict(from_back_mm=round(x - x0, 0), from_inner_edge_mm=round((cy1 - y) if inner_left else (y - cy0), 0),
                    height_mm=round(z, 2))

    points = {}
    for name, share in PRINT_POINTS:
        x = x0 + share * length
        points[name] = at(x, _middle_at(outline, x, 0.0))
    arch = ins.report.get("arch_fill")
    if arch:
        points["arch"] = at(arch["x"], arch["y"])
    order = ("heel", "arch", "ball", "toes")
    return dict(foot=ins.foot, length_mm=ins.report["length_mm"], volume_cm3=ins.report["volume_cm3"],
                points={k: points[k] for k in order if k in points},
                thickness_tolerance_mm=PRINT_THICKNESS_MM, mass_tolerance=PRINT_MASS_SHARE)


def print_check_text(c: dict, label: str) -> str:
    """The sheet to fill in for two prints of one file (print_check)."""
    rows = "\n".join(f"  {k:<6} {p['from_back_mm']:>5.0f} mm from the back, {p['from_inner_edge_mm']:>3.0f} mm from the inner "
                     f"edge: file {p['height_mm']:5.2f} mm   print 1 ______   print 2 ______" for k, p in c["points"].items())
    return (f"""Two prints of one insole file: do they come out the same?  ({label}, {c['foot']} foot)
NOT A MEDICAL DEVICE. A check of the printer, not of the fit; neither print is worn for sport until a clinician has
signed the summary sheet.

Print the same file twice (same printer, filament, settings), the printed shell only, before the top cover goes on.
The file is {c['length_mm']} mm long and {c['volume_cm3']} cm3 if printed solid (less with infill).

1. Weigh each print (kitchen scale, 0.1 g if you have one).    print 1 ______ g   print 2 ______ g
   They agree if they are within {100 * c['mass_tolerance']:.0f}% of each other.
2. Height above the table at each point (the shell lying flat; calipers, or a ruler held upright), mark each point
   from the back of the insole along its length, then in from its inner (arch) edge:
{rows}
   They agree if each point is within {c['thickness_tolerance_mm']} mm on the two prints. Against the file, a print
   is usually a little off everywhere at once (the slicer's first layer, the filament): note it, it's not a failure.

Tolerances are judgments, not measured yet: the first two prints set what this printer really does.
""")


if __name__ == "__main__":  # one run of same_scan, in its own process: python -m footscan.insole_repeat SPEC OUT
    spec = json.loads(sys.argv[1])
    scan = Scan(Path(spec["mesh"]), spec["foot"], spec["kind"], spec["up"], spec["label"])
    _write_one(scan, Path(sys.argv[2]), spec["length_mm"], spec["surface"], spec["build"])
