"""How far does an insole move when its scan is a little different? Made from one scan, then from copies of it with
SYNTHETIC scan noise added, its front cut short, or turned on the mat, each compared with the first.

Two real scans of one foot are never the same: the phone's noise differs, the toe tips are caught or not, the foot
sits elsewhere on the mat. The goal's repeat target (insole_repeat.TARGET_MM, 1 mm on the arch support's height and
on each heel cup rim) is about two real scans. Until there are several real scans of one foot in a row, this asks
the same question of one scan and copies of it changed in known ways:

- ``noise``: ``synth.speckle`` added to the scan as it was handed over (random offsets along the surface, blurred
  to ``--grain`` mm across, scaled to ``--sigma`` mm), ``--seeds`` times;
- ``turn``: the same model turned on the mat (insole_repeat.moved), no change to its shape: what the processing
  adds by itself;
- ``front`` (sole-up scans only): the prepared foot's front end cut off ``--cut`` mm by a plane across the foot
  (trimesh's slice_plane, its cut capped flat where the mesh around it is closed), as when the phone misses the
  toe tips, then handed over again as a sole-up scan: the insole is sized by the shoe, so only the zones measured
  along the foot can move. Handing a prepared foot over again can change it by itself (a flawed scan more than a
  good one), so these are compared with the uncut foot handed over again, and that row is shown. Another kind of
  scan would come back through the sole-up preparation instead of its own, so its front isn't cut.

It also says how rough the scan's own sole is (``roughness``): the scanned sole's height less the same smoothed over
ROUGH_SIGMA_MM, over the sole the scan saw 5 mm or more in from the foot's edge (standard deviation, mm), and the
same of a SYNTHETIC copy at each ``--sigma``, so the noise added can be set beside what the phone left.

Every copy is SYNTHETIC (made here from the scan), and the results are reported as that: a real scan with synthetic
changes, never two real scans. The scan itself is read only.

  .venv/bin/python scripts/noise_spread.py data/captures/<id> [--sigma 0.5 1.0] [--seeds 3] [--cut 5 10 16]
  .venv/bin/python scripts/noise_spread.py --synthetic        # the SYNTHETIC curved foot (tests/synth.py)
      [--length 275] [--json reports/noise-spread.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import synth  # noqa: E402
from footscan import insole, insole_repeat as rep  # noqa: E402
from footscan.recon import foot_prep, plantar  # noqa: E402

ROUGH_SIGMA_MM = 3.0   # the sole's own shape is what's left after smoothing over this; the rest is the scan's roughness
ROUGH_IN_MM = 5.0      # read only this far or more in from the foot's edge (the sides curve up steeply)


def foot_frame(geometry, foot: str, up: str, kind: str):
    """The scan as Make insole has it after preparation: the foot on a flat floor, x heel to toes, mm."""
    m, _ = foot_prep.PREPARE[kind](geometry, up, foot=foot)
    return plantar.run(m, foot)["foot_mesh"]


def roughness(foot_mesh, foot: str) -> float | None:
    """How rough the scanned sole is (mm): see the module docstring."""
    from scipy import ndimage
    import shapely

    m = insole.output_frame(foot_mesh, foot)
    sil = insole.silhouette(m)
    x0, y0, x1, y1 = sil.bounds
    g = insole.GRID_MM
    xs, ys = np.arange(x0, x1, g), np.arange(y0, y1, g)
    X, Y = np.meshgrid(xs, ys)
    inside = shapely.contains_xy(sil, X, Y)
    H, S, _ = insole.sole_heights(m, xs, ys, inside, with_hit_z=True)
    seen = inside & (S == 1) & np.isfinite(H)
    deep = seen & (ndimage.distance_transform_edt(inside) * g >= ROUGH_IN_MM)
    if deep.sum() < 100:
        return None   # too little sole seen deep inside to say (None, not NaN: the JSON stays strict)
    Hs = np.where(seen, H, 0.0)
    w = ndimage.gaussian_filter(seen.astype(float), ROUGH_SIGMA_MM / g)
    smooth = ndimage.gaussian_filter(Hs, ROUGH_SIGMA_MM / g) / np.maximum(w, 1e-6)
    return round(float(np.std((H - smooth)[deep])), 3)


def mm(v) -> str:
    """A roughness for the console: the number, or why there is none."""
    return "too little sole seen to say" if v is None else f"{v} mm"


def to_capture(foot_mesh, foot: str, yaw_deg: float):
    """A foot-frame mesh (plantar.run's: y toward the inner side) back as the iPhone app hands a sole-up scan over
    (synth.sole_up_capture, whose shapes have y toward the foot's own left: a left foot is mirrored first, or it
    came back as a right foot's shape and its arch support was looked for on its outer side)."""
    return synth.sole_up_capture(insole.output_frame(foot_mesh, foot), yaw_deg=yaw_deg)


def make(geometry, foot: str, up: str, kind: str, length: float):
    params = insole.InsoleParams(target_length_mm=length, surface="designed")
    from footscan import server

    params = insole.with_build(params, server.STUDIO_BUILD)
    ins, _ = foot_prep.insole_from_object_capture(geometry, foot, up=up, kind=kind, params=params)
    return ins


BASELINES = ("the scan file itself (not a copy)", "handed over again (the front cuts' base)")   # not counted as copies


def refused(err: Exception) -> bool:
    """A copy the studio would refuse (the insole's, the preparation's, the foot frame's and the sole's own refusals,
    the scale's), or two insoles too far apart to line up (insole_repeat.TooFarApart): what a changed copy may meet.
    Anything else is a fault in the code and is raised, not reported as a copy that couldn't be made."""
    from footscan.frame import FrameError
    from footscan.insole import InsoleError
    from footscan.recon.scale import ScaleError

    return isinstance(err, (InsoleError, foot_prep.FootPrepError, plantar.PlantarError, FrameError, ScaleError,
                            rep.TooFarApart))


def attempt(label: str, base, build) -> dict:
    """``row`` for the insole ``build()`` makes, or, where that copy is refused or can't be lined up (``refused``),
    a row that says so, and the run goes on."""
    try:
        return row(label, base, build())
    except Exception as err:   # noqa: BLE001 - only the refusals in refused(); the rest is raised again
        if not refused(err):
            raise
        print(f"  {label}: not measured ({type(err).__name__}: {err})", flush=True)
        return dict(change=label, within_target=None, error=f"{type(err).__name__}: {err}")


def row(label: str, base, other) -> dict:
    c = rep.compare(base, other)
    out = dict(change=label, within_target=c["within_target"], arch_support_mm=c["arch_support_mm"]["difference"],
               arch_peak_share=c["arch_peak_share"]["difference"],
               heel_cup_rim_mm=c["heel_cup_rim_mm"]["difference"], top_typical_mm=c["top_mm"]["typical"],
               top_p95_mm=c["top_mm"]["p95"], top_largest_mm=c["top_mm"]["largest"],
               arch_b_mm=c["arch_support_mm"]["b"], rims_b_mm=c["heel_cup_rim_mm"]["b"])
    print(f"  {label}: {rep.verdict(c)}", flush=True)
    if DETAIL:
        out["detail"] = detail(other)
        print(f"    {out['detail']}", flush=True)
    return out


DETAIL = False


def detail(ins) -> dict:
    """Where the arch support's highest point is and what the designed top measured (--detail)."""
    f = ins.report.get("arch_fill") or {}
    return dict(arch=dict(max_mm=f.get("max_mm"), x=f.get("x"), y=f.get("y"), share=f.get("share"),
                          off_table_mm=f.get("off_table_mm")),
                design=ins.report.get("design"), rims=ins.report.get("heel_cup_rim_mm"),
                foot_length_mm=(ins.report.get("scan") or {}).get("footprint_length_mm"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("scan", nargs="?", help="a studio capture folder or a scan file (OBJ/PLY as the app sends it)")
    ap.add_argument("--synthetic", action="store_true", help="the SYNTHETIC curved foot instead of a scan")
    ap.add_argument("--foot", choices=["left", "right"])
    ap.add_argument("--kind", choices=["foot", "sole_up", "sole_hanging", "impression"])
    ap.add_argument("--up", choices=["y", "z"])
    ap.add_argument("--length", type=float, default=rep.DEFAULT_LENGTH_MM)
    ap.add_argument("--sigma", type=float, nargs="*", default=[0.5, 1.0])
    ap.add_argument("--grain", type=float, default=2.0)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--cut", type=float, nargs="*", default=[5.0, 10.0, 16.0])
    ap.add_argument("--turns", type=float, nargs="*", default=[-25.0, 40.0])
    ap.add_argument("--detail", action="store_true", help="also print where each arch support peaks and what the "
                                                          "designed top measured (its height, fitted and room)")
    ap.add_argument("--only", choices=["turn", "front", "noise"], nargs="*", help="run only these changes")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    global DETAIL
    DETAIL = a.detail
    only = set(a.only or ["turn", "front", "noise"])

    if a.synthetic:
        if a.scan or a.foot or a.kind or a.up:
            ap.error("--synthetic makes its own right sole-up foot: give no scan, --foot, --kind or --up with it")
        foot, up, kind, label = "right", "y", "sole_up", "SYNTHETIC curved foot"
        geometry = synth.sole_up_capture(synth.curved_foot("right"), yaw_deg=63.0)
    elif a.scan:
        s = rep.scan_from(a.scan, a.foot, a.kind, a.up)
        foot, up, kind, label = s.foot, s.up, s.kind, s.label
        from footscan.recon.imported import load_geometry

        geometry = load_geometry(s.mesh)
    else:
        ap.error("give a scan, or --synthetic")
    print(f"{label} ({foot}, {kind}), insoles at {a.length:g} mm. Every change below is SYNTHETIC.", flush=True)
    # the copies are made from the scan as it was handed over (in millimetres, split into triangles no longer than
    # 2 mm so the noise has points to move): prepared again each time, exactly as Make insole prepares a new scan
    from footscan.recon.imported import to_millimetres

    fine = synth.refined(to_millimetres(geometry)[0])
    base = make(fine, foot, up, kind, a.length)
    fm = foot_frame(fine, foot, up, kind)
    result = dict(scan=label, foot=foot, length_mm=a.length, roughness_mm=dict(scan=roughness(fm, foot)),
                  base=dict(arch_mm=(base.report.get("arch_fill") or {}).get("max_mm"),
                            rims_mm=base.report.get("heel_cup_rim_mm")), rows=[])
    print(f"  the scan's own roughness: {mm(result['roughness_mm']['scan'])}; base insole arch "
          f"{result['base']['arch_mm']} mm, rims {result['base']['rims_mm']}", flush=True)
    if DETAIL:
        result["base"]["detail"] = detail(base)
        print(f"    {result['base']['detail']}", flush=True)
    # the base against the insole made from the scan file as it is (Make insole's): splitting the triangles should
    # change nothing
    result["rows"].append(attempt(BASELINES[0], base, lambda: make(geometry, foot, up, kind, a.length)))
    for t in (a.turns if "turn" in only else []):
        result["rows"].append(attempt(f"turned {t:g} deg", base,
                                      lambda: make(rep.moved(fine, turn_deg=t, up=up), foot, up, kind, a.length)))
    for sg in (a.sigma if "noise" in only else []):
        for seed in range(a.seeds):
            noisy = synth.speckle(fine, sg, grain_mm=a.grain, seed=seed)
            if seed == 0:
                try:
                    result["roughness_mm"][f"sigma {sg:g}"] = roughness(foot_frame(noisy, foot, up, kind), foot)
                except Exception as err:   # noqa: BLE001 - only refusals (refused()); its row below says so too
                    if not refused(err):
                        raise
                    result["roughness_mm"][f"sigma {sg:g}"] = None
                print(f"  roughness with SYNTHETIC noise sigma {sg:g} mm: "
                      f"{mm(result['roughness_mm'][f'sigma {sg:g}'])}", flush=True)
            result["rows"].append(attempt(f"noise {sg:g} mm seed {seed}", base,
                                          lambda: make(noisy, foot, up, kind, a.length)))
    if "front" in only and a.cut and kind != "sole_up":
        print(f"  front cuts: left out (a {kind} scan would come back through the sole-up preparation)", flush=True)
    elif "front" in only and a.cut:
        # the front is cut in the foot's own frame (x from heel to toes), so the prepared foot is handed over again as
        # a sole-up scan; the cut copies are compared with that, not with the base (handing over again can change a
        # scan by itself: its own row says how much)
        made = {}

        def handed_over():
            made["again"] = make(to_capture(fm, foot, 63.0), foot, "y", "sole_up", a.length)
            return made["again"]

        result["rows"].append(attempt(BASELINES[1], base, handed_over))
        again = made.get("again")
        L = float(fm.vertices[:, 0].max())
        for c in a.cut:
            label_c = f"front cut {c:g} mm (against handed over again)"
            why = ("the foot handed over again made no insole" if again is None
                   else "a cut must be more than 0 mm" if c <= 0
                   else f"a third of the foot's {L:.0f} mm or more" if c >= L / 3 else None)
            if why:
                print(f"  {label_c}: not measured ({why})", flush=True)
                result["rows"].append(dict(change=label_c, within_target=None, error=why))
                continue

            def cut_copy(c=c):
                cut = synth.refined(fm.slice_plane([L - c, 0.0, 0.0], [-1.0, 0.0, 0.0], cap=True))
                return make(to_capture(cut, foot, 63.0), foot, "y", "sole_up", a.length)
            result["rows"].append(attempt(label_c, again, cut_copy))
    copies = [r for r in result["rows"] if r["change"] not in BASELINES]
    k = sum(r["within_target"] is True for r in copies)
    lost = sum(r["within_target"] is None for r in copies)
    if copies:
        print(f"{k} of {len(copies)} copies within the {rep.TARGET_MM:g} mm target"
              + (f", {lost} not measured" if lost else "") + f" (all SYNTHETIC changes to {label}).")
    else:
        print(f"No copies were made of {label}.")
    for r in result["rows"]:
        if r["change"] in BASELINES and r["within_target"] is not True:
            state = "NOT MEASURED" if r["within_target"] is None else "NOT WITHIN THE TARGET"
            then = (": so no front cut was measured" if r["change"] == BASELINES[1] and r["within_target"] is None
                    else ": the front cuts are measured against it and say less" if r["change"] == BASELINES[1]
                    else ": the scan's triangles, split for the noise, changed its insole by themselves")
            print(f"BASELINE {state}: {r['change']}{then}.")
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
