"""Command line entry point.

    footscan measure scans/*.json -o data/raw/scan_trials.csv
    footscan repeatability data/raw/*.csv -o reports/phase0.md \
        [--target ahi=0.02 --device-condition swb] [--scans-per-device 3]
    footscan serve [--host 0.0.0.0 --https] [--review]
    footscan review [--list | --watch]                    (checks + pictures for each new insole)
    footscan look reports/<set>/build/right-insole.stl [--reference other.stl]   (how it looks with the foot)
    footscan service [--system macos|linux|windows]       (start-at-boot file for an always-on computer)
    footscan calib-object -o calibration-object.stl
    footscan reconstruct data/captures/<id> [--calibration-object] [--calipers calipers.json]
    footscan export-measures -o data/raw/scan_trials.csv     (landmark picks -> repeatability input)
    footscan repeat data/captures/<id> [data/captures/<id2>]  (same scan -> same files? two scans -> same insole?)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from .measures import MEASURES, measure_scan
from .report import SAFETY_BANNER, build_report
from .shoes import DEFAULT_DIR as SHOES_DIR
from .repeatability import read_rows
from .insole_repeat import DEFAULT_LENGTH_MM as REPEAT_LENGTH_MM

FIELDS = ["foot", "condition", "source", "session", "capture_id", "pick", "load_kg", "measure", "value", "scan_id"]


def load_mesh(path: Path):
    import trimesh

    m = trimesh.load(path, force="mesh")
    return m.vertices, m.faces


def cmd_measure(args) -> int:
    rows, n_warn = [], 0
    for p in map(Path, args.scans):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("landmarks_used"):  # a studio pick: includes landmarks found from the surface (heel)
            rec = dict(rec, landmarks=rec["landmarks_used"])
        mesh = load_mesh(p.parent / rec["mesh"]) if rec.get("mesh") else None
        if mesh is not None and rec.get("support_plane"):
            from .landmarks import foot_surface

            mesh = foot_surface(mesh[0], mesh[1], rec["support_plane"], rec["landmarks"])
        values, warnings = measure_scan(rec, mesh)
        for w in warnings:
            print(f"[{p.name}] warning: {w}", file=sys.stderr)
            n_warn += 1
        for m in MEASURES:
            rows.append(dict(
                foot=rec["foot"], condition=rec["condition"], source=rec.get("source", "scan"),
                session=rec["session"], capture_id=rec["capture_id"], pick=rec.get("pick", 1),
                load_kg="" if rec.get("load_kg") is None else rec["load_kg"],
                measure=m, value="" if values[m] is None else values[m], scan_id=rec.get("scan_id", p.stem),
            ))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows from {len(args.scans)} scans to {out} ({n_warn} warnings)")
    return 0


def cmd_repeatability(args) -> int:
    rows = read_rows(args.inputs)
    if not rows:
        print("no measurement rows with values found", file=sys.stderr)
        return 1
    targets = {}
    for t in args.target or []:
        k, _, v = t.partition("=")
        targets[k] = float(v)
    text = build_report(rows, targets, args.device_condition, args.scans_per_device, args.inputs)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(SAFETY_BANNER)
    print(f"\nreport written to {out}")
    return 0


def cmd_mat(args) -> int:
    from .mat import write_static

    for path in write_static():
        print(f"wrote {path}")
    return 0


def cmd_calib_object(args) -> int:
    from .recon import calib

    info = calib.write_stl(args.output)
    print(f"wrote {info['path']}: {info['extents_mm']} mm, {info['faces']} triangles, {info['volume_cm3']} cm3")
    print("Print base-down at 100% scale, no supports. Then measure with calipers:")
    for c in calib.CALIPER_CHECKS:
        print(f"  {c.key:13s} {c.label} (model {c.nominal_mm:g} mm): {c.how}")
    return 0


def cmd_reconstruct(args) -> int:
    from .recon import pipeline

    calipers = json.loads(Path(args.calipers).read_text(encoding="utf-8-sig")) if args.calipers else None
    report = pipeline.reconstruct(args.capture, calibration_object=args.calibration_object or bool(calipers),
                                  calipers=calipers)
    print(SAFETY_BANNER)
    s = report["scale"]
    print(f"\nscale from the mat: residual {s['residual_rms_mm']} mm RMS over {s['corners_located']} corners; "
          f"sheets agree within {s.get('sheet_scale_disagreement_pct')}%")
    print(f"mesh: {report['mesh']['final_faces']:,} triangles -> {Path(args.capture) / 'recon' / 'mesh.ply'}")
    if "accuracy" in report:
        a = report["accuracy"]["surface_deviation"]
        print(f"accuracy vs calibration object: median {a['median_mm']} mm, 95th percentile {a['p95_mm']} mm, "
              f"signed mean {a['signed_mean_mm']} mm")
        if report.get("synthetic"):
            print("  (SYNTHETIC capture: this tests the code, not a real phone)")
    for w in report["warnings"]:
        print(f"warning: {w}")
    return 0


def cmd_accuracy(args) -> int:
    from .recon import pipeline

    calipers = json.loads(Path(args.calipers).read_text(encoding="utf-8-sig")) if args.calipers else None
    report = pipeline.recompute_accuracy(args.capture, calipers)
    a = report["accuracy"]["surface_deviation"]
    # every figure names what it was run on, and a synthetic capture says so
    print(f"{args.capture}: accuracy vs calibration object: median {a['median_mm']} mm, "
          f"95th percentile {a['p95_mm']} mm")
    if report.get("synthetic"):
        print("  (SYNTHETIC capture: this tests the code, not a real phone)")
    return 0


def cmd_accuracy_mesh(args) -> int:
    from .recon import imported

    calipers = json.loads(Path(args.calipers).read_text(encoding="utf-8-sig")) if args.calipers else None
    try:
        mesh = imported.load_geometry(args.mesh)
    except ValueError as err:
        print(f"{args.mesh}: {err}", file=sys.stderr)
        return 1
    try:
        a = imported.evaluate_imported(mesh, up=args.up, calipers=calipers)
    except imported.NotTheObject as err:
        print(f"{args.mesh}: {err}", file=sys.stderr)
        return 1
    imp, reg, dev, comp = a["imported"], a["registration"], a["surface_deviation"], a["completeness"]
    print(f"{args.mesh}: {imp['units_detected']} -> mm, {'x'.join(str(v) for v in imp['extents_mm'])} mm, {args.up} up")
    print(f"  table: {imp['floor']}")
    print(f"  lined up: {100 * reg['scan_within_2mm']:.0f}% of the scan within 2 mm of the object")
    print(f"  surface: median {dev['median_mm']} mm, 95th percentile {dev['p95_mm']} mm, "
          f"signed mean {dev['signed_mean_mm']:+} mm")
    print(f"  coverage: {100 * comp['within_1mm']:.1f}% of the object within 1 mm, {100 * comp['within_2mm']:.1f}% within 2 mm")
    for r in a["dimensions"]:
        diff = "not measured" if r["scan_minus_reference_mm"] is None else f"{r['scan_minus_reference_mm']:+.2f} mm"
        print(f"  {r['label']}: {diff} (vs {r['reference']})")
    for w in a["warnings"]:
        print(f"  warning: {w}", file=sys.stderr)
    if args.output:
        Path(args.output).write_text(json.dumps(a, indent=2), encoding="utf-8")
        print(f"report: {args.output}")
    return 0


def cmd_compare(args) -> int:
    import json

    from .recon import compare
    from .recon.imported import load_geometry

    r = compare.compare_scans(load_geometry(args.a), load_geometry(args.b), args.foot, args.kind, args.kind_b)
    print(compare.verdict(r))
    print(json.dumps(r, indent=2))
    return 0


def cmd_repeat(args) -> int:
    """Same scan -> same files? Or two scans of one foot -> how far apart are their insoles? (insole_repeat)"""
    import json
    import tempfile

    from . import insole_repeat as rep
    from .insole import InsoleError

    length = None if args.from_foot else args.length
    try:
        a = rep.scan_from(args.a, args.foot, args.kind, args.up)
        if args.b is None:
            with tempfile.TemporaryDirectory() as tmp:
                r = rep.same_scan(a, Path(args.keep or tmp), runs=args.runs, length_mm=length)
            print(f"{a.label}: made {r['runs']} times, each in a fresh process: "
                  + ("every file the same, byte for byte." if r["same"] else f"these differ: {', '.join(r['differ'])}."))
            print(f"  shape (the 3MF's model): {r['shape'] if isinstance(r['shape'], str) else 'DIFFERS between runs'}")
            for name, h in r["files"].items():
                print(f"  {name}: {h if isinstance(h, str) else 'DIFFERS'}")
            if args.print_check:  # the sheet for two prints of this file
                c = rep.print_check(rep.make(a, length))
                Path(args.print_check).write_text(rep.print_check_text(c, a.label), encoding="utf-8")
                r["print_check"] = c
                print(f"  two-prints sheet: {args.print_check}")
        else:
            b = rep.scan_from(args.b, args.foot, args.kind_b or args.kind, args.up)
            if a.foot != b.foot:
                raise ValueError(f"{a.label} is a {a.foot} foot and {b.label} a {b.foot} one: compare one foot's scans")
            if a.person != b.person:  # (people.py: scans are compared only with the same person's)
                raise ValueError(f"{a.label} and {b.label} are two people's feet: compare one person's scans")
            r = rep.compare(rep.make(a, length), rep.make(b, length))
            r["scans"] = [a.label, b.label]
            print(rep.verdict(r))
            print(json.dumps(r, indent=2))
    except (InsoleError, ValueError, FileNotFoundError, RuntimeError) as err:
        print(f"footscan repeat: {err}", file=sys.stderr)
        return 1
    if args.output:
        Path(args.output).write_text(json.dumps(r, indent=2), encoding="utf-8")
    return 0 if (r.get("same") if args.b is None else r["within_target"]) else 2


def shoes_folder(parser) -> None:
    parser.add_argument("--shoes", default=str(SHOES_DIR),
                        help=f"saved shoes folder (default {SHOES_DIR}; the studio's is <its --data>/shoes)")


def insole_outline(args):
    """What the insole's outline is, from the command line -> (InsoleParams or None, one line saying which).

    ``--shoe``: a saved shoe's id (``footscan shoe list``) or a scan of a shoe's own insole lying flat.
    ``--length``: the generic insole outline at that length (insole.generic_outline). Neither: the default saved
    shoe, if there is one (``footscan shoe default``); else the generic insole outline sized from the foot.
    ``--foot-outline``: the foot's own outline instead (with ``--length``, its front lengthened)."""
    from . import shoes
    from .insole import InsoleParams
    from .recon import shoe
    from .recon.imported import load_geometry

    folder = Path(args.shoes)
    sid = None
    if args.length is not None and not args.length > 0:  # 0 is a length given, and no length an insole can have
        raise ValueError(f"--length {args.length:g}: the shoe's insole length must be more than 0 mm")
    # One way to set the outline, as the studio's Make insole takes one: a shoe's outline sets the length itself
    if args.shoe and args.length is not None:
        raise ValueError("give --shoe or --length, not both (a shoe's outline is its own length)")
    if args.shoe and args.foot_outline:
        raise ValueError("give --shoe or --foot-outline, not both")
    if args.shoe and not Path(args.shoe).exists():
        if looks_like_a_path(args.shoe):  # e.g. a mistyped scan's name: say the file isn't there
            raise ValueError(f"--shoe {args.shoe}: no such file (a saved shoe's id has no dots or slashes: "
                             f"footscan shoe list)")
        sid = args.shoe  # not a file: a saved shoe's id
    elif args.shoe:
        outline, info = shoe.outline_from_scan(load_geometry(args.shoe), up=args.shoe_up)
        return (InsoleParams(shoe_outline=shoe.as_param(outline)),
                f"outline: the shoe's insole scanned in {args.shoe}, {info['length_mm']} x {info['width_mm']} mm"
                f"{' (on a table)' if info['table_found'] else ''}")
    elif args.foot_outline:
        return (InsoleParams(foot_outline=True, target_length_mm=args.length),
                "outline: the foot's own" + (f", lengthened to {args.length:g} mm" if args.length is not None else ""))
    elif args.length is not None:
        return (InsoleParams(target_length_mm=args.length),
                f"outline: the generic insole outline, {args.length:g} mm long (no shoe's outline)")
    else:
        sid = shoes.default_id(folder, strict=True)  # chosen but broken: stop and say so, not another outline
    if sid is None:
        return None, ("outline: the generic insole outline, sized from the foot (no default saved shoe: footscan "
                      "shoe add; or give the shoe's insole length with --length)")
    s = shoes.load(folder, sid)
    # shoe_saved: one outline for both feet (mirrored for the other one), so its sheet doesn't warn about mirroring
    return (InsoleParams(shoe_outline=shoes.outline_param(s), shoe_name=shoes.label(s), shoe_saved=True),
            f"outline: saved shoe {shoes.label(s)}, {s['length_mm']} x {s['width_mm']} mm"
            f"{'' if args.shoe else ' (the default)'}")


def looks_like_a_path(value: str) -> bool:
    """A file name (has an extension or a folder in it) rather than a saved shoe's id, which never does."""
    return bool(Path(value).suffix) or "/" in value or "\\" in value


def cmd_insole(args) -> int:
    from dataclasses import replace

    from .insole import InsoleError, InsoleParams, from_scan, with_build, write_outputs
    from .recon.imported import load_geometry, to_millimetres

    try:  # the outline first: a problem with the shoe is the shoe's, not the foot scan's
        params, which = insole_outline(args)
    except (FileNotFoundError, ValueError) as err:
        print(f"footscan insole: {err}", file=sys.stderr)
        return 1
    if params is None:
        params = InsoleParams()
    from .insole import FIRM_ABOVE_PCT

    if not (args.firm_infill == 0 or FIRM_ABOVE_PCT < args.firm_infill <= 100):
        print(f"footscan insole: --firm-infill is 0 (one infill everywhere) or a percentage above the print's own "
              f"{FIRM_ABOVE_PCT}% and at most 100, not {args.firm_infill}", file=sys.stderr)
        return 1
    if args.arch_wall_reach is not None and not args.arch_wall:
        print("footscan insole: --arch-wall-reach changes only the arch wall; add --arch-wall", file=sys.stderr)
        return 1
    if args.arch_wall_reach is not None and not args.arch_wall_reach > 0:
        print(f"footscan insole: --arch-wall-reach is how far the arch wall may reach past the outline (mm, above 0; "
              f"leave out --arch-wall for none), not {args.arch_wall_reach:g}", file=sys.stderr)
        return 1
    if not args.forefoot_sides and args.surface != "designed":
        print(f"footscan insole: --flat-ball changes only the designed top; the {args.surface} top's ball is capped "
              "flat already", file=sys.stderr)
    params = with_build(replace(params, surface=args.surface,
                                arch_wall=params.arch_wall if args.arch_wall is None else args.arch_wall,
                                contact_outer=args.contact_outer,
                                arch_wall_reach_mm=(params.arch_wall_reach_mm if args.arch_wall_reach is None
                                                    else args.arch_wall_reach),
                                forefoot_sides_mm=params.forefoot_sides_mm if args.forefoot_sides else None,
                                firm_infill_pct=args.firm_infill), args.build)
    try:
        mesh, units, _ = to_millimetres(load_geometry(args.mesh))
        print(which)
        ins = from_scan(mesh, args.foot, params)
    except (InsoleError, ValueError) as err:
        print(f"{args.mesh}: {err}", file=sys.stderr)
        return 1
    from .insole import clear_arch_trial, mirrored, write_arch_trial

    for one in [ins] + ([mirrored(ins)] if args.pair else []):
        trial = {}
        clear_arch_trial(Path(args.output), f"{one.foot}-insole")  # never one left from another make
        if args.trial:  # first, so insole.json has its numbers
            try:
                trial = write_arch_trial(one, Path(args.output), f"{one.foot}-insole")
            except Exception as err:  # noqa: BLE001 - a test piece that can't be cut mustn't cost the insole its files
                clear_arch_trial(Path(args.output), f"{one.foot}-insole")
                print(f"  arch trial: not made ({err if isinstance(err, InsoleError) else f'{type(err).__name__}: {err}'})",
                      file=sys.stderr)
        files = write_outputs(one, Path(args.output), f"{one.foot}-insole", str(args.mesh), paper=args.paper)
        files.update(trial)
        r = one.report
        print(f"first-fit {one.foot} insole{' (mirror image)' if r.get('mirrored_from') else ''}: {r['length_mm']} x "
              f"{r['width_mm']} mm, {r['volume_cm3']} cm3, highest fill {r['max_fill_mm']} mm (from {units})")
        print(f"  sole seen by the scan: {r['sole']['seen']:.0%} of the footprint, {r['sole']['seen_under_arch']:.0%} under the arch")
        if r.get("arch_fill"):
            a = r["arch_fill"]
            print(f"  arch support as printed: {a['max_mm']} mm above the base, {a['side']} side, {a['share']:.0%} of "
                  "the foot's length from the heel" + (f"; {a['off_table_mm']} mm off the table at its highest"
                                                       if a.get("off_table_mm") is not None else ""))
        if r.get("arch_wall"):
            w = r["arch_wall"]
            print(f"  arch wall: {w['from_mm']:g} to {w['to_mm']:g} mm from the heel, up to {w['reach_mm']:g} mm past the "
                  f"outline's inner edge; bottom on the bed {r['bottom_width_mm']} mm wide (the outline)")
        if r.get("firm_zone"):
            z = r["firm_zone"]
            print(f"  firm arch zone: {z['from_mm']:g} to {z['to_mm']:g} mm from the heel, inner half, "
                  f"{z['infill_pct']}% infill (a modifier in the Bambu project)")
        print(f"  bed: {r['bed_fit']['how']}")
        if r.get("arch_trial"):
            a = r["arch_trial"]
            print(f"  arch trial: {a['from_mm']:g} to {a['to_mm']:g} mm forward of the heel, {a['length_mm']} x "
                  f"{a['width_mm']} mm, about {a['share_of_insole']:.0%} of the insole: print it first, the same way, "
                  "at 100% (seated checks only)")
        t = r.get("template") or {}
        if t.get("error"):
            print(f"  paper template: not made ({t['error']})", file=sys.stderr)
        elif t:
            print(f"  paper template: {t['pages']} {t['paper']} page(s): print at Actual size and check the 50 mm "
                  f"square (page {t.get('square_page', 1)}) before trusting it")
        for w in r["warnings"]:
            print(f"  warning: {w}", file=sys.stderr)
        for k, v in files.items():
            print(f"  {k}: {v}")
    print("NOT A MEDICAL DEVICE. No posting. Break-in: walking only for 14 days, 1 h on day 1 ramping as on the summary "
          "sheet; sport only from day 15 and only after a clinician has signed the sheet, starting with a short, "
          "low-intensity session. Check both feet after every wear (redness not faded after 20 minutes, blisters, "
          "hot spots); stop on any new pain, numbness, tingling or burning, a red mark, blister or other skin finding "
          "still there the next day, or an existing pain getting worse, and don't wear it again until reviewed.")
    return 0


def cmd_footwear(args) -> int:
    from . import footwear as fw
    from .insole import InsoleError
    from .recon.imported import load_geometry, to_millimetres

    params = fw.ShoeParams(foot_length_mm=args.length, foot_width_mm=args.width, fit=args.fit, sock_mm=args.sock,
                           toe=args.toe, style=args.style, openness=args.openness, sole_mm=args.sole, cushion=args.cushion)
    try:
        if args.scan:
            mesh = load_geometry(args.scan)
            if args.kind == "mat":
                mesh, _, _ = to_millimetres(mesh)
            shoe = fw.from_scan(mesh, args.foot, params, kind=args.kind, up=args.up)
            label = f"{args.scan} ({args.kind} scan)"
        else:
            shoe = fw.build(args.foot, params)
            label = "ruler measurements only (no sole scan)"
    except (InsoleError, ValueError) as err:  # (a FootwearError or a FootPrepError is a ValueError)
        print(f"{args.scan or 'footwear'}: {err}", file=sys.stderr)
        return 1
    made = [shoe] + ([fw.mirrored(shoe)] if args.pair else [])
    for s in made:
        r = s.report
        files = fw.write_outputs(s, Path(args.output), f"{s.foot}-clog", label)
        print(f"{s.foot} clog ({r['style']}): {r['length_mm']} x {r['width_mm']} x {r['height_mm']} mm, {r['volume_cm3']} cm3; "
              f"inside {r['inside']['length_mm']} x {r['inside']['width_mm']} mm for a foot {r['made_for']['foot_length_mm']} x "
              f"{r['made_for']['foot_width_mm']} mm")
        if r["footbed"]:
            print(f"  footbed: highest fill {r['footbed']['max_fill_mm']} mm, from the sole scan")
        print(f"  bed: {r['bed_fit']['how'] if r['bed_fit']['fits'] else 'does not fit'}")
        for w in r["warnings"] + ((r["footbed"] or {}).get("insole_warnings") or []):
            print(f"  warning: {w}", file=sys.stderr)
        for k, v in files.items():
            print(f"  {k}: {v}")
        # trial pieces written here earlier were cut from the shoe these files replace
        fw.clear_trials(Path(args.output), f"{s.foot}-clog")
    status = 0
    if args.trials:   # of the shoe made from this foot, not of its mirror image
        try:
            files, left_out = fw.write_trials(shoe, Path(args.output), f"{shoe.foot}-clog", label)
        except fw.FootwearError as err:   # the shoe's own files are written and stand; only its pieces are missing
            print(f"{shoe.foot} clog's trial pieces: {err} (The shoe's own files above are written.)", file=sys.stderr)
            status = 1
        else:
            print(f"{shoe.foot} clog's trial pieces, to print before the whole shoe ({fw.TRIAL_WARNING})")
            for line in left_out:
                print(f"  warning: {line}", file=sys.stderr)
            for k, v in files.items():
                print(f"  {k}: {v}")
    print("NOT A MEDICAL DEVICE. Untested design. Walking and casual wear only, never sport. Break-in: 1 h on day 1, "
          "ramping over two weeks as on the summary sheet. Check both feet after every wear; stop on any new pain, "
          "numbness, tingling or burning, a red mark, blister or other skin finding still there the next day, or an "
          "existing pain getting worse, and don't wear it again until reviewed.")
    return status


def cmd_shoe(args) -> int:
    from . import shoes
    from .recon import shoe
    from .recon.imported import load_geometry

    folder = Path(args.shoes)
    try:
        if args.action == "add":
            outline, info = shoe.outline_from_scan(load_geometry(args.scan), up=args.up)
            s = shoes.save(folder, outline, args.name, args.size, Path(args.scan).name, info, default=args.default)
            print(f"saved {s['id']}: {shoes.label(s)}, {s['length_mm']} x {s['width_mm']} mm"
                  f" ({s['shoe'] or 'which'} shoe{'' if s['shoe'] else ' unknown'})"
                  f"{', the default' if args.default else ''}")
        elif args.action == "default":
            shoes.set_default(folder, None if args.id == "none" else args.id)
            print(f"default saved shoe: {shoes.default_id(folder) or 'none (insoles take the generic insole outline)'}")
        else:
            try:
                default = shoes.default_id(folder, strict=True)
            except shoes.ShoeLibraryError as e:  # still list the shoes, and say what's wrong with the default
                default = None
                print(f"footscan shoe: {e}", file=sys.stderr)
            listed = shoes.listed(folder)
            for s in listed:
                print(f"{'*' if s['id'] == default else ' '} {s['id']}: {shoes.label(s)}, {s['length_mm']} x {s['width_mm']} mm")
            if not listed:
                print(f"no saved shoes in {folder}")
    except (ValueError, OSError) as err:  # a ShoeError or ShoeLibraryError; a missing scan, a folder it can't write
        print(f"footscan shoe: {err}", file=sys.stderr)
        return 1
    return 0


def cmd_export_measures(args) -> int:
    from .landmarks import export_rows, list_picks

    from .server import DATA_DIR

    data = Path(args.data) if args.data else DATA_DIR  # the checkout's data/, wherever this is run from
    folders = sorted(p.parent for p in (data / "captures").glob("*/capture.json"))
    rows = export_rows(folders)
    stale = sum(1 for f in folders for r in list_picks(f) if r.get("stale"))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    picks = len({(r["capture_id"], r["pick"]) for r in rows})
    print(f"wrote {len(rows)} rows ({picks} picks) to {out}")
    if stale:
        print(f"skipped {stale} pick(s) made on a model that has since been rebuilt; re-pick them", file=sys.stderr)
    return 0


def cmd_serve(args) -> int:
    from .server import DATA_DIR, PUBLIC_INDEXING_REFUSED, serve

    if args.public and args.allow_indexing:  # the public site stays noindex: stop before anything starts
        print(f"footscan serve: {PUBLIC_INDEXING_REFUSED}", file=sys.stderr)
        return 2
    if args.review:
        import threading

        from . import review

        # Review packets for new insoles, alongside the studio (a daemon thread: it ends with the server)
        data = (Path(args.data) if args.data else DATA_DIR).resolve()
        threading.Thread(target=review.watch, args=(data,), kwargs=dict(log=lambda m: print(m, flush=True)),
                         daemon=True, name="review-packets").start()
    serve(args.host, args.port, args.https, args.public, data_dir=Path(args.data) if args.data else None,
          allow_indexing=True if args.allow_indexing else None, describe_with_claude=args.describe_with_claude,
          check_scans_with_claude=args.check_scans_with_claude)
    return 0


def cmd_review(args) -> int:
    import shlex
    import subprocess

    from . import review
    from .server import DATA_DIR

    data = (Path(args.data) if args.data else DATA_DIR).resolve()
    if args.list:
        todo = review.unreviewed(data)
        waiting = review.pending(data)
        if waiting:
            print(f"{len(waiting)} insole(s) have no review packet yet: run footscan review")
        for p in todo:
            print(f"insole waiting for review: {p / 'packet.md'}")
        if todo:
            print("To review them, ask Claude Code: /review-insole")
        return 0
    on_new = None
    if args.exec:
        # e.g. --exec 'claude -p "/review-insole {packet}"': {packet} is a waiting packet's folder, put in
        # after splitting, so a path with spaces or backslashes stays one argument. Split the shell's way
        # on every system (Windows' non-POSIX split would keep the quotes inside the prompt).
        def on_new(packet):
            cmd = [a.replace("{packet}", str(packet)) for a in shlex.split(args.exec)]
            subprocess.run(cmd, cwd=Path(__file__).resolve().parents[2], check=False)
    if args.watch:
        try:
            review.watch(data, args.interval, Path(args.spec) if args.spec else None, on_new=on_new)
        except KeyboardInterrupt:
            pass
        return 0
    made = review.run_once(data, review.load_spec(Path(args.spec) if args.spec else None))
    if not made:
        print("every current insole already has a review packet")
    if on_new:
        for p in review.unreviewed(data):  # every packet still waiting, not only the ones just written
            on_new(p)
    return 0


def cmd_look(args) -> int:
    """How an insole file looks with the foot (look.py), outside the studio: an STL the generator wrote, with its
    <name>.json and <name>-preview-sole.bin beside it (footscan insole writes both). Pictures, look.html and
    look.json go to --out (default: <name>-look/ beside the file)."""
    import trimesh

    from . import look, review
    from .recon import viewer_data

    stl = Path(args.insole)
    stem = stl.with_suffix("")
    meta_path, sole_path = Path(f"{stem}.json"), Path(args.sole) if args.sole else Path(f"{stem}-preview-sole.bin")
    report = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    foot = args.foot or report.get("foot")
    if foot not in ("left", "right"):
        print(f"which foot? none in {meta_path}: give --foot left or --foot right", file=sys.stderr)
        return 2
    mesh = trimesh.load(stl, force="mesh")
    sole, unread = None, ""
    if sole_path.is_file():
        try:
            d = viewer_data.read(sole_path)
            sole = trimesh.Trimesh(d["vertices"].astype(float), d["faces"].astype(int), process=False)
        except Exception as e:  # noqa: BLE001 - a damaged sole file: the insole alone, foot_contact not measured
            unread = f"the scanned sole ({sole_path.name}) couldn't be read ({type(e).__name__}): the insole alone; "
            print(unread.rstrip("; "))
    else:
        print(f"no scanned sole beside it ({sole_path}): pictures of the insole alone; foot_contact fails as not measured")
    reference = trimesh.load(args.reference, force="mesh") if args.reference else None
    spec = review.load_spec(Path(args.spec) if args.spec else None)
    along = report.get("base_taper_x_mm")
    seen = look.look(mesh, foot, sole, reference, along=along, gap_mm=float(spec["contact_gap_mm"]),
                     edge_rise_mm=spec.get("contact_edge_rise_mm"))
    out = Path(args.out) if args.out else Path(f"{stem}-look")
    out.mkdir(parents=True, exist_ok=True)
    for name, img in seen.pop("pictures").items():
        review.write_png(out / f"{name}.png", img)
    if args.reference:
        seen["reference"] = dict(made=Path(args.reference).name, stl=str(args.reference))
    note = ((unread or ("" if sole is not None else f"no scanned sole beside this file ({sole_path.name}): the insole "
                        "alone; "))
            + ("" if along else f"the foot's length isn't in {meta_path.name}: zones are shares of the insole's; ")
            + (f"{Path(args.reference).name} is drawn as a dark outline over the cuts" if args.reference
               else "no reference drawn") + ".")
    # standing: a foot scanned standing on the floor (no scan kind recorded is one too, as in the studio); a file
    # with no insole.json beside it is held strictly
    standing = bool(report) and ((report.get("prep") or {}).get("kind") or "foot") == "foot"
    ok, found = review.contact_check(seen.get("zones"), spec, standing=standing, why_not=note)
    checks = [dict(name="foot_contact", ok=ok, found=found)]
    packet = dict(capture=stl.name, foot=foot, made=report.get("made") or "(not recorded)",
                  synthetic=bool(report.get("synthetic")), checks=checks,
                  insole=dict(length_mm=round(float(mesh.extents[0]), 1), width_mm=round(float(mesh.extents[1]), 1),
                              height_mm=round(float(mesh.extents[2]), 1)),
                  look=dict(zones=seen.get("zones"), cuts=seen["cuts"], arch_cut_y_mm=seen["arch_cut_y_mm"],
                            captions=seen["captions"], reference=seen.get("reference"), note=note,
                            gap_mm=seen["gap_mm"], along_mm=seen["along_mm"]))
    (out / "look.html").write_text(review.look_page(packet), encoding="utf-8")
    (out / "look.json").write_text(json.dumps(packet, indent=2), encoding="utf-8")
    for c in checks:
        print(f"{c['name']}: {'PASS' if c['ok'] else 'FLAG'}: {c['found']}")
    print(f"pictures and look.html: {out}")
    return 0 if ok else 1


def cmd_service(args) -> int:
    from . import service
    from .server import DATA_DIR

    system = args.system or service.this_system()
    root = Path(__file__).resolve().parents[2]
    try:
        r = service.render(system, root, Path(args.data).resolve() if args.data else DATA_DIR, args.port,
                           review=not args.no_review)
    except ValueError as err:
        print(f"footscan service: {err}", file=sys.stderr)
        return 1
    sys.stdout.write(r["content"])  # stdout is the file itself, so it can be redirected into place
    exe = service.footscan_exe(system, root)
    if system == service.this_system() and not exe.is_file():
        print(f"\n# warning: {exe} doesn't exist yet: make the .venv in this checkout first (docs/ALWAYS-ON.md step 1)",
              file=sys.stderr)
    print(f"\n# footscan service for {system}" + (f": save the text above as {r['path']}" if r["path"] else ""),
          file=sys.stderr)
    for i, step in enumerate(r["steps"], 1):
        print(f"#  {i}. {step}", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="footscan", description="Phase 0 foot measurement tools (not a medical device)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("measure", help="landmark JSON (+ mesh) -> long-format measurement CSV")
    m.add_argument("scans", nargs="+")
    m.add_argument("-o", "--output", required=True)
    m.set_defaults(func=cmd_measure)

    r = sub.add_parser("repeatability", help="measurement CSVs -> repeatability report")
    r.add_argument("inputs", nargs="+")
    r.add_argument("-o", "--output", required=True)
    r.add_argument("--target", action="append", metavar="MEASURE=VALUE",
                   help="intended correction, e.g. ahi=0.02 (repeatable)")
    r.add_argument("--device-condition", help="condition the device would be built from (for --target)")
    r.add_argument("--scans-per-device", type=int, default=1)
    r.set_defaults(func=cmd_repeatability)

    mt = sub.add_parser("mat", help="regenerate the printable scan mat PDFs and board definitions in web/mat/")
    mt.set_defaults(func=cmd_mat)

    co = sub.add_parser("calib-object", help="write the printable calibration object (STL) for the accuracy study")
    co.add_argument("-o", "--output", default="calibration-object.stl")
    co.set_defaults(func=cmd_calib_object)

    rc = sub.add_parser("reconstruct", help="photos on the mat -> mesh in millimetres (Phase 2)")
    rc.add_argument("capture", help="a capture folder (photos + capture.json)")
    rc.add_argument("--calibration-object", action="store_true",
                    help="the photos are of the printed calibration object: also run the accuracy study")
    rc.add_argument("--calipers", help="JSON of caliper measurements of the print, e.g. {\"length\": 149.9}")
    rc.set_defaults(func=cmd_reconstruct)

    ac = sub.add_parser("accuracy", help="redo only the accuracy study of a built calibration-object model")
    ac.add_argument("capture")
    ac.add_argument("--calipers", help="JSON of caliper measurements of the print")
    ac.set_defaults(func=cmd_accuracy)

    am = sub.add_parser("accuracy-mesh",
                        help="accuracy study for a calibration-object model made by another app "
                             "(e.g. the footscan capture iPhone app's Object Capture model)")
    am.add_argument("mesh", help="OBJ, PLY, STL or GLB; metres, centimetres or millimetres (detected from its size)")
    am.add_argument("--up", choices=["y", "z"], default="y",
                    help="which axis points up in the file (Object Capture and most phone apps: y)")
    am.add_argument("--calipers", help="JSON of caliper measurements of the print")
    am.add_argument("-o", "--output", help="write the full report as JSON")
    am.set_defaults(func=cmd_accuracy_mesh)

    ins = sub.add_parser("insole", help="first-fit insole (3MF + STL + clinician summary sheet) from a foot scan on the mat")
    ins.add_argument("mesh", help="foot scan in the mat frame (z up, floor at z = 0): mm, cm or m")
    ins.add_argument("--foot", choices=["left", "right"], required=True)
    ins.add_argument("-o", "--output", required=True, help="folder for the files")
    ins.add_argument("--length", type=float, help="the shoe's insole length, mm: the generic insole outline is made "
                                                   "that long (scaled as a whole; with --foot-outline, the foot's "
                                                   "outline lengthened at the front)")
    ins.add_argument("--shoe", help="a saved shoe's id (footscan shoe list), or a scan of the shoe's own insole lying "
                                    "flat (as the iPhone app hands it over): the insole takes its outline, fitted "
                                    "round the foot. Without it (or --length), the default saved shoe's")
    ins.add_argument("--shoe-up", default="y", choices=["y", "z"], help="the shoe scan's up axis (default y)")
    ins.add_argument("--foot-outline", action="store_true",
                     help="the foot's own outline instead of a shoe's or the generic insole outline")
    ins.add_argument("--pair", action="store_true", help="also write the other foot's insole as this one's mirror "
                                                         "image (a matched pair when the other foot has no usable "
                                                         "scan; its sheet says it isn't that foot's own shape)")
    ins.add_argument("--trial", action="store_true",
                     help="also write <foot>-insole-arch-trial.3mf: the insole's midfoot on its own, to print first "
                          "(arch height, firmness, the rounded edge) before the whole insole")
    ins.add_argument("--surface", default="designed", choices=["scan", "smoothed", "designed"],
                     help="how the top is shaped: designed (a smooth standard footbed with the arch's height and "
                          "position measured from the scan, the default), scan (follows the scanned sole closely) or "
                          "smoothed (the scan smoothed and carried out to the outline's edge)")
    ins.add_argument("--arch-wall", dest="arch_wall", action="store_true", default=None,
                     help="designed top: carry the top on past the outline's inner edge along the midfoot, up the "
                          "inside of the shoe, following the scanned arch (more of the arch supported, but seen from "
                          "the top the insole bulges past its outline there; off by default since 23 Dec 2026)")
    ins.add_argument("--no-arch-wall", dest="arch_wall", action="store_false", default=None,
                     help="designed top: no arch wall (the default)")
    ins.add_argument("--arch-wall-reach", type=float, default=None, metavar="MM",
                     help="designed top with --arch-wall: how far past the outline's inner edge the wall may reach, "
                          "seen from above (default 16 mm)")
    ins.add_argument("--no-outer-contact", dest="contact_outer", action="store_false",
                     help="designed top: leave the outer side of the midfoot low (the inner side and the middle only "
                          "follow the scan), as before 4 Dec 2026")
    ins.add_argument("--flat-ball", dest="forefoot_sides", action="store_false",
                     help="designed top: keep the ball flat from 72%% of the foot's length on, without following the "
                          "ball's sides up as scanned, as before 9 Dec 2026")
    from .insole import FIRM_ABOVE_PCT
    from .insole import InsoleParams as _IP

    ins.add_argument("--firm-infill", type=int, default=_IP.firm_infill_pct, metavar="PERCENT",
                     help="infill of the firm arch zone (the inner half of the midfoot, the arch support and its "
                          f"wall), set in the Bambu project as a modifier; above the print's own {FIRM_ABOVE_PCT}%%, "
                          f"or 0 for one infill everywhere (default {_IP.firm_infill_pct})")
    ins.add_argument("--build", default="standard", choices=["standard", "thin", "bare"],
                     help="how it is built: standard (a printed shell under a 2.5 mm soft top cover, 4.5-5 mm at the "
                          "forefoot, the default), thin (a 1 mm cover, 3-3.5 mm, for tight shoes) or bare (the printed "
                          "shell alone). The cover is not printed: cut it from the paper template (print notes)")
    ins.add_argument("--paper", default="letter", choices=["letter", "a4"],
                     help="paper for the full-size paper template (<foot>-insole-template.pdf; default letter)")
    shoes_folder(ins)
    ins.set_defaults(func=cmd_insole)

    fw = sub.add_parser("footwear", help="a printable clog for one foot, its first-fit footbed built in (3MF + STL + "
                                         "summary sheet + pictures), sized by ruler or by the sole scan")
    fw.add_argument("--foot", choices=["left", "right"], required=True)
    fw.add_argument("-o", "--output", required=True, help="folder for the files")
    fw.add_argument("--scan", help="the foot's sole scan: its first-fit insole surface becomes the footbed. Without "
                                   "one the footbed is flat, and --length and --width are needed")
    fw.add_argument("--kind", default="mat", choices=["mat", "sole_up", "sole_hanging", "impression", "foot"],
                    help="what the scan is: 'mat' (default) is a scan in the mat frame, as `footscan insole` takes; "
                         "the others are iPhone Object Capture models, as the studio imports them")
    fw.add_argument("--up", default="y", choices=["y", "z"], help="an Object Capture model's up axis (default y)")
    fw.add_argument("--length", type=float, help="foot length by ruler, mm, standing (default: the scan's)")
    fw.add_argument("--width", type=float, help="foot width across the ball by ruler, mm, standing (default: the scan's)")
    fw.add_argument("--style", default="vent", choices=["vent", "stream", "stone"])
    fw.add_argument("--fit", default="regular", choices=["snug", "regular", "roomy"])
    fw.add_argument("--toe", default="round", choices=["round", "square", "tapered"])
    fw.add_argument("--cushion", default="medium", choices=["soft", "medium", "firm"], help="the sole's suggested infill")
    fw.add_argument("--sole", type=float, help="sole thickness under the ball of the foot, mm (default: the style's)")
    fw.add_argument("--openness", type=float, help="share of the patterned area cut away, 0 to 0.5 (default: the style's)")
    fw.add_argument("--sock", type=float, default=0.0, help="extra room for a sock thicker than the one measured in, mm")
    fw.add_argument("--pair", action="store_true", help="also write the other foot's shoe as this one's mirror image "
                                                        "(not made from that foot's scan; its sheet says so)")
    fw.add_argument("--trials", action="store_true", help="also write the print-trial pieces cut from this shoe (a block "
                                                          "of its sole, a swatch of its pattern, its toe cap, its back "
                                                          "half), to print before the whole of it")
    fw.set_defaults(func=cmd_footwear)

    sh = sub.add_parser("shoe", help="saved shoes: one fixed insole outline per shoe model and size")
    shs = sh.add_subparsers(dest="action", required=True)
    sa = shs.add_parser("add", help="save a shoe from a scan of its own stock insole lying flat")
    sa.add_argument("scan", help="the insole's scan (as the iPhone app hands it over: OBJ/PLY, metres, Y up)")
    sa.add_argument("--name", required=True, help='e.g. "ASICS Gel Resolution X"')
    sa.add_argument("--size", required=True, help='e.g. "US men\'s 9.5"')
    sa.add_argument("--up", default="y", choices=["y", "z"], help="the scan's up axis (default y)")
    sa.add_argument("--default", action="store_true", help="make it the default: insoles take its outline")
    sd = shs.add_parser("default", help="choose the default saved shoe (none: insoles take the generic outline)")
    sd.add_argument("id", help="a saved shoe's id, or none")
    sl = shs.add_parser("list", help="the saved shoes (* the default)")
    for p in (sa, sd, sl):
        shoes_folder(p)
    sh.set_defaults(func=cmd_shoe)

    cp = sub.add_parser("compare", help="how much two scans of the same foot agree (repeatability)")
    cp.add_argument("a", help="first scan (as the iPhone app hands it over: OBJ/PLY, metres, Y up)")
    cp.add_argument("b", help="second scan")
    cp.add_argument("--foot", choices=["left", "right"], required=True)
    cp.add_argument("--kind", default="sole_up", choices=["foot", "sole_up", "sole_hanging", "impression"],
                    help="what kind of scan a is (and b, unless --kind-b)")
    cp.add_argument("--kind-b", choices=["foot", "sole_up", "sole_hanging", "impression"])
    cp.set_defaults(func=cmd_compare)

    rp = sub.add_parser("repeat", help="is the insole repeatable? one scan: made 3 times, are the files the same "
                                       "byte for byte; two scans of one foot: how far apart are their insoles")
    rp.add_argument("a", help="a studio capture folder (data/captures/<id>) or a scan file (OBJ/PLY, as the iPhone "
                              "app hands it over; give --foot)")
    rp.add_argument("b", nargs="?", help="a second scan of the same foot: compare the two insoles")
    rp.add_argument("--length", type=float, default=REPEAT_LENGTH_MM,
                    help=f"the insole's length, mm, the generic outline (default {REPEAT_LENGTH_MM:g}, the review "
                         "spec's shoe): one length for both scans, "
                         "so the outlines are the same shape")
    rp.add_argument("--from-foot", action="store_true", help="size the outline from each foot instead (as Make "
                                                             "insole does with no shoe or length given)")
    rp.add_argument("--foot", choices=["left", "right"], help="which foot (a capture folder says it)")
    rp.add_argument("--kind", choices=["foot", "sole_up", "sole_hanging", "impression"],
                    help="what kind of scan a is (a capture folder says it; a file: sole_up), and b unless --kind-b")
    rp.add_argument("--kind-b", choices=["foot", "sole_up", "sole_hanging", "impression"])
    rp.add_argument("--up", choices=["y", "z"], help="the scan file's up axis (default y)")
    rp.add_argument("--runs", type=int, default=3, help="one scan: how many times to make it (default 3)")
    rp.add_argument("--keep", help="one scan: keep each run's files in this folder (run-1, run-2, ...)")
    rp.add_argument("--print-check", help="one scan: also write the sheet for checking two prints of its file agree "
                                          "(weight, and height at the heel, arch, ball and toes) to this file")
    rp.add_argument("-o", "--output", help="write the result as JSON")
    rp.set_defaults(func=cmd_repeat)

    ex = sub.add_parser("export-measures", help="landmark picks of research captures -> repeatability CSV")
    ex.add_argument("--data", help="data folder (default: the checkout's data/, as footscan serve)")
    ex.add_argument("-o", "--output", required=True)
    ex.set_defaults(func=cmd_export_measures)

    sv = sub.add_parser("serve", help="run the local website (capture, library, break-in tracker)")
    sv.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to reach it from your phone")
    sv.add_argument("--port", type=int, default=8765)
    sv.add_argument("--https", action="store_true", help="self-signed HTTPS (phones require it for camera access)")
    sv.add_argument("--public", action="store_true",
                    help="behind a tunnel or proxy on the internet: trust nothing as local; studio needs the key")
    sv.add_argument("--data", help="data folder (default: data/). A separate folder keeps demos and tests "
                                   "out of your real library")
    sv.add_argument("--allow-indexing", action="store_true",
                    help="let search engines index the site; refused with --public, which always keeps it "
                         "hidden from them (noindex). Without --public it isn't hidden anyway")
    sv.add_argument("--review", action="store_true",
                    help="also write a review packet (checks + pictures) for each new insole: footscan review")
    sv.add_argument("--describe-with-claude", action="store_true",
                    help="Make shoe: send a typed description of a shoe to Anthropic's API to be read into settings "
                         "(the typed words only; needs `pip install anthropic` and ANTHROPIC_API_KEY). Without "
                         "this it is read on this computer, by looking for known words")
    sv.add_argument("--check-scans-with-claude", action="store_true",
                    help="each sole scan that passes the studio's own checks on arrival: draw the 3-D model from all "
                         "sides and send the pictures and its measures to Anthropic's API, for Claude to say keep it "
                         "or scan again (a scan again is refused like the studio's own checks). Needs `pip install "
                         "anthropic` and ANTHROPIC_API_KEY; without either, every scan is kept")
    sv.set_defaults(func=cmd_serve)

    rv = sub.add_parser("review", help="review packets for new insoles: plain checks + pictures, for a person or "
                                       "Claude Code to look over before slicing (docs/ALWAYS-ON.md)")
    rv.add_argument("--data", help="data folder (default: data/)")
    rv.add_argument("--spec", help="the shoe to check against (default: review-spec.json)")
    rv.add_argument("--list", action="store_true", help="only list packets nobody has answered yet")
    rv.add_argument("--watch", action="store_true", help="keep looking for new insoles")
    rv.add_argument("--interval", type=float, default=20.0, help="seconds between looks (--watch)")
    rv.add_argument("--exec", help="command to run once for each packet waiting for a review; {packet} is its folder")
    rv.set_defaults(func=cmd_review)

    lk = sub.add_parser("look", help="how an insole file looks with the foot drawn in: views turned round it, a "
                                     "contact map and cuts with the scanned sole (look.py), and the foot_contact check")
    lk.add_argument("insole", help="the insole's STL, with <name>.json and <name>-preview-sole.bin beside it")
    lk.add_argument("--sole", help="the scanned sole in place (a -preview-sole.bin), if not beside the STL")
    lk.add_argument("--reference", help="another STL of the same scan's insole, drawn over the cuts")
    lk.add_argument("--foot", choices=["left", "right"], help="default: from <name>.json")
    lk.add_argument("--spec", help="the limits to check against (default: review-spec.json)")
    lk.add_argument("--out", help="folder for the pictures (default: <name>-look/ beside the STL)")
    lk.set_defaults(func=cmd_look)

    sc = sub.add_parser("service", help="print the start-at-boot file for an always-on computer (installs nothing)")
    sc.add_argument("--system", choices=["macos", "linux", "windows"], help="default: this computer's")
    sc.add_argument("--data", help="data folder (default: data/)")
    sc.add_argument("--port", type=int, default=8765)
    sc.add_argument("--no-review", action="store_true", help="leave out --review")
    sc.set_defaults(func=cmd_service)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
