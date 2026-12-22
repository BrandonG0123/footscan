"""Checks on sliced G-code: bounds, temperatures, flow, and how densely each zone was filled. All G-code here is
written by the tests (SYNTHETIC), shaped like what Bambu Studio and PrusaSlicer write."""
import json
import math
import zipfile

import pytest
import trimesh

from footscan import bambu, gcode_check
from footscan.insole import write_3mf

A_FIL = math.pi * (1.75 / 2) ** 2
SETTINGS = """; filament_diameter = 1.75
; printable_area = 0x0,256x0,256x256,0x256
; bed_exclude_area = 0x0,18x0,18x28,0x28
; printable_height = 250
; nozzle_temperature = 230
; nozzle_temperature_initial_layer = 230
; curr_bed_type = High Temp Plate
; hot_plate_temp = 35
; filament_max_volumetric_speed = 3.6
; layer_height = 0.2
; top_shell_layers = 0
; bottom_shell_layers = 0
"""


def e_for(length, width=0.45, height=0.2):
    """Filament (mm) for a line this long, wide and high."""
    return length * width * height / A_FIL


def lines(x0, y0, size, spacing, z, speed=30.0, feature="Sparse infill"):
    """Back-and-forth lines across a size x size square at ``spacing``, Bambu style (relative E)."""
    out = [f"; FEATURE: {feature}", f"G1 X{x0:.3f} Y{y0:.3f} Z{z:.2f} F9000"]
    n = int(round(size / spacing))
    for i in range(n):
        y = y0 + (i + 0.5) * spacing
        xa, xb = (x0, x0 + size) if i % 2 == 0 else (x0 + size, x0)
        out.append(f"G1 X{xa:.3f} Y{y:.3f} F9000")
        out.append(f"G1 X{xb:.3f} Y{y:.3f} E{e_for(size):.5f} F{speed * 60:.0f}")
    return out


def gcode(body_layers, settings=SETTINGS, start=("; FEATURE: Custom", "G28", "G1 X-48.2 Y10 F6000",
                                                  "G1 X-48.2 Y20 E5 F300")):
    """A file: settings block, the printer's own start (including a purge at negative x, as an X1's does), then
    each layer's lines after a layer change."""
    out = [settings, "M104 S230", "M140 S35", "M83", *start]
    for layer in body_layers:
        out.append("; CHANGE_LAYER")
        out.extend(layer)
    return "\n".join(out) + "\n"


def test_a_clean_file_inside_the_bed_at_its_own_temperatures_and_flow_is_ok_and_the_printers_purge_is_not_flagged():
    g = gcode([lines(100, 100, 20, 2.0, 0.2), lines(100, 100, 20, 2.0, 0.4)])
    r = gcode_check.check(g)
    assert r.ok, r.problems
    assert 0 < r.max_flow_mm3s <= 3.6


def test_the_printers_own_end_sequence_after_its_marker_is_not_held_to_the_bed():
    """After '; MACHINE_END_GCODE_START' the moves are the printer's own (an X1 wipes and purges off the bed), even
    though the last feature label was part of the model."""
    end = ["; MACHINE_END_GCODE_START", "G1 X65 Y265 F12000", "G1 X-48 Y265 E2 F300"]
    assert gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2) + end])).ok
    unmarked = gcode([lines(100, 100, 20, 2.0, 0.2) + end[1:]])
    assert any("off the printable area" in p for p in gcode_check.check(unmarked).problems)


def test_a_model_line_off_the_bed_or_in_the_no_print_corner_is_a_problem():
    off = gcode([lines(245, 100, 20, 2.0, 0.2)])
    assert any("off the printable area" in p for p in gcode_check.check(off).problems)
    corner = gcode([lines(2, 2, 12, 2.0, 0.2)])
    assert any("no-print corner" in p for p in gcode_check.check(corner).problems)


def test_a_nozzle_or_bed_set_hotter_than_the_files_own_filament_settings_is_a_problem():
    g = gcode([lines(100, 100, 20, 2.0, 0.2)]).replace("M104 S230", "M104 S260")
    assert any("nozzle set to 260" in p for p in gcode_check.check(g).problems)
    g = gcode([lines(100, 100, 20, 2.0, 0.2)]).replace("M140 S35", "M140 S90")
    assert any("bed set to 90" in p for p in gcode_check.check(g).problems)


def test_pushing_tpu_faster_than_its_flow_limit_is_a_problem():
    # 0.45 x 0.2 line at 200 mm/s = 18 mm^3/s, five times the 3.6 limit
    g = gcode([lines(100, 100, 20, 2.0, 0.2, speed=200.0)])
    r = gcode_check.check(g)
    assert any("faster than the filament's limit 3.6" in p for p in r.problems)
    assert r.max_flow_mm3s == pytest.approx(18.0, rel=0.02)


def test_extruding_at_or_below_the_bed_or_above_the_printable_height_is_a_problem():
    assert any("at or below the bed" in p for p in gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.0)])).problems)
    high = gcode([lines(100, 100, 20, 2.0, 251.0)])
    assert any("above the printable height" in p for p in gcode_check.check(high).problems)


def test_no_model_lines_at_all_is_a_problem_not_a_pass():
    assert not gcode_check.check(gcode([])).ok


def test_each_zone_reads_the_infill_it_was_printed_at():
    """Two 40 mm squares on the 4 mm grid, one filled at 0.45 mm spacing (solid: 100%), one at 2.25 mm (20%)."""
    layers = [lines(40, 40, 40, 0.45, 0.2 * (k + 1)) + lines(120, 40, 40, 2.25, 0.2 * (k + 1)) for k in range(5)]
    zones = {"firm": [[40, 40], [80, 40], [80, 80], [40, 80]], "soft": [[120, 40], [160, 40], [160, 80], [120, 80]]}
    r = gcode_check.check(gcode(layers), zones=zones)
    got = {z["name"]: z for z in r.zones}
    assert got["firm"]["infill"] == pytest.approx(1.0, abs=0.03)
    assert got["soft"]["infill"] == pytest.approx(0.2, abs=0.02)
    assert got["firm"]["layers"] == got["soft"]["layers"] == 5


def test_the_solid_shells_under_each_squares_own_top_do_not_count_as_infill_but_count_as_plastic():
    """Sparse 20% lines with two solid layers on top: with top_shell_layers = 2 the infill still reads 20%;
    all plastic reads higher, since the shells are solid."""
    layers = [lines(40, 40, 40, 2.25, 0.2 * (k + 1)) for k in range(4)]
    layers += [lines(40, 40, 40, 0.45, 0.2 * (k + 1), feature="Internal solid infill") for k in range(4, 6)]
    zone = {"z": [[40, 40], [80, 40], [80, 80], [40, 80]]}
    shells = SETTINGS.replace("; top_shell_layers = 0", "; top_shell_layers = 2")
    [z] = gcode_check.check(gcode(layers, settings=shells), zones=zone).zones
    assert z["infill"] == pytest.approx(0.2, abs=0.02)
    assert z["solid"] == pytest.approx((4 * 0.2 + 2 * 1.0) / 6, abs=0.03)
    # no shells declared: solid infill is measured apart from the sparse infill (on a sloping top the slicer lays it
    # under each step, whatever the shell settings say), so the infill still reads 20%, and 2 of 6 layers are solid
    [z] = gcode_check.check(gcode(layers), zones=zone).zones
    assert z["infill"] == pytest.approx(0.2, abs=0.02)
    assert z["solid_infill"] == pytest.approx(2 / 6, abs=0.01)


def test_a_zone_set_to_100_percent_printed_as_solid_infill_shows_as_solid_infill():
    """Slicers print a zone at 100% as solid infill: it shows as solid infill through all the space, not as nothing."""
    layers = [lines(40, 40, 40, 0.45, 0.2 * (k + 1), feature="Internal solid infill") for k in range(5)]
    [z] = gcode_check.check(gcode(layers), zones={"z": [[40, 40], [80, 40], [80, 80], [40, 80]]}).zones
    assert z["infill"] is None and z["solid_infill"] == pytest.approx(1.0) and z["solid"] == pytest.approx(1.0, abs=0.03)


def test_a_zone_with_a_hole_counts_only_the_ring():
    layers = [lines(40, 40, 40, 0.45, 0.2) + lines(56, 56, 8, 8.0, 0.2)]
    ring = {"ring": [[[40, 40], [80, 40], [80, 80], [40, 80]], [[56, 56], [64, 56], [64, 64], [56, 64]]]}
    [z] = gcode_check.check(gcode(layers), zones=ring).zones
    assert z["infill"] == pytest.approx(1.0, abs=0.05)


def test_relative_and_absolute_extrusion_and_arcs_give_the_same_plastic():
    rel = gcode_check.parse("M83\n; FEATURE: Outer wall\nG1 X10 Y0 F600\nG1 X20 Y0 E0.5\nG1 X30 Y0 E0.5\n")
    absolute = gcode_check.parse("M82\nG92 E0\n; FEATURE: Outer wall\nG1 X10 Y0 F600\nG1 X20 Y0 E0.5\nG1 X30 Y0 E1.0\n")
    assert [m.e for m in rel.moves] == pytest.approx([0.5, 0.5])
    assert [m.e for m in absolute.moves] == pytest.approx([0.5, 0.5])
    # a half circle of radius 5 from (0, 0) to (10, 0) about (5, 0): length 5 pi
    arc = gcode_check.parse("M83\n; FEATURE: Outer wall\nG1 X0 Y0 F600\nG3 X10 Y0 I5 J0 E0.3\n")
    assert arc.moves[0].length == pytest.approx(5 * math.pi)


def test_a_bambu_sliced_file_is_read_from_its_plate_and_a_missing_plate_says_so(tmp_path):
    p = tmp_path / "x.gcode.3mf"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("Metadata/plate_2.gcode", "; FEATURE: Sparse infill\nG1 X1 Y1\n")
    assert "Sparse infill" in gcode_check.read_gcode(p, plate=2)
    with pytest.raises(ValueError, match="plate_1.gcode"):
        gcode_check.read_gcode(p, plate=1)


def test_the_firm_zone_of_our_bambu_project_comes_back_in_the_plates_bed_coordinates(tmp_path, profiles):
    """The project's modifier, placed on plate 2 as Bambu lays it out, read back as a plan zone on that plate's own
    bed (where its sliced G-code puts it), and the rest of the insole kept clear of it."""
    import shapely

    oval = trimesh.creation.cylinder(radius=1.0, height=8.0, sections=64)
    oval.apply_scale([100.0, 40.0, 1.0])
    oval.apply_translation([100.0, 0.0, 4.0])
    files = []
    for side in ("left", "right"):
        zone = dict(infill_pct=70, polygon=[[60.0, 0.0], [140.0, 0.0], [140.0, 30.0], [60.0, 30.0]])
        f = tmp_path / f"{side}.3mf"
        write_3mf(oval, f, title=side, notes="Footscan first-fit insole.", metadata={"footscan:firm_zone": json.dumps(zone)})
        files.append(f)
    out = tmp_path / "p.3mf"
    bambu.tpu_project(files, out, profiles, bed_type="High Temp Plate", **X1C)
    zones = gcode_check.zones_from_project(out, plate=2)
    firm = shapely.Polygon(zones["firm arch zone"][0])
    rest = shapely.Polygon(zones["rest of the insole"][0], zones["rest of the insole"][1:])
    assert firm.area == pytest.approx(80 * 30, rel=0.02)
    assert 0 <= firm.bounds[0] and firm.bounds[2] <= 256 and 0 <= firm.bounds[1] and firm.bounds[3] <= 256
    assert rest.distance(firm) == pytest.approx(6.0, abs=0.1)
    with pytest.raises(ValueError, match="not a plate 3"):
        gcode_check.zones_from_project(out, plate=3)


def _oval_file(tmp_path, firm=True):
    oval = trimesh.creation.cylinder(radius=1.0, height=8.0, sections=64)
    oval.apply_scale([110.0, 50.0, 1.0])
    oval.apply_translation([110.0, 0.0, 4.0])
    zone = dict(infill_pct=70, polygon=[[80, -22], [140, -22], [140, 22], [80, 22]])
    src = tmp_path / "oval.3mf"
    write_3mf(oval, src, title="oval", notes="SYNTHETIC first-fit insole.",
              metadata={"footscan:firm_zone": json.dumps(zone)} if firm else {})
    return src


@pytest.fixture
def pair(tmp_path, profiles):
    project = tmp_path / "pair.3mf"
    bambu.firmness_pair(_oval_file(tmp_path), project, profiles, infills=(0, 100), bed_type="High Temp Plate", **X1C)
    return project


@pytest.fixture
def both_arches(tmp_path, profiles):
    project = tmp_path / "both.3mf"
    bambu.firmness_pair(_oval_file(tmp_path), project, profiles, infills=(60, 100), bed_type="High Temp Plate", **X1C)
    return project


def _patch_lines(rings, pct, z):
    """A grid-aligned square inside the zone on the bed. Its side fits a whole number of lines at each spacing."""
    import shapely

    zone = shapely.Polygon(rings[0], rings[1:])
    centre = zone.representative_point()
    x, y = (4 * round((v - 18) / 4) for v in (centre.x, centre.y))
    assert zone.covers(shapely.box(x, y, x + 36, y + 36))
    feature = "Internal solid infill" if pct == 100 else "Sparse infill"
    return lines(x, y, 36, 0.45 * 100 / pct, z, feature=feature)


def _pair_gcode(project, *arch_layers, base=20, rest=20):
    zones = gcode_check.zones_from_project(project, plate=2)
    layers = []
    for k, pct in enumerate(arch_layers, 1):
        z = 0.2 * k
        arch = _patch_lines(zones["firm arch zone"], pct, z) if pct else []
        layers.append(arch + _patch_lines(zones["rest of the insole"], rest, z))
    return gcode(layers, settings=SETTINGS + f"; sparse_infill_density = {base}%\n")


def _plate_exports(tmp_path, first, second):
    paths = []
    for plate, text in enumerate((first, second), 1):
        path = tmp_path / f"print-{plate}.gcode.3mf"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(f"Metadata/plate_{plate}.gcode", text)
        paths.append(str(path))
    return paths


def test_a_firmness_pair_prints_each_plates_report_then_one_verdict(both_arches, tmp_path, capsys):
    paths = _plate_exports(tmp_path, _pair_gcode(both_arches, 60), _pair_gcode(both_arches, 100))
    project = ["--project", str(both_arches)]
    expected = ""
    for plate, path in enumerate(paths, 1):
        assert gcode_check.main([path, "--plate", str(plate), *project]) == 0
        report = capsys.readouterr().out
        assert report.endswith("OK to send\n")
        expected += f"plate {plate}: print-{plate}.gcode.3mf\n" + report.removesuffix("OK to send\n")

    status = gcode_check.main([*paths, *project])
    out = capsys.readouterr().out
    assert status == 0, out
    assert out == (expected + "pair: plate 1 arch 60% against 20% in the rest (asked 60%), "
                   "plate 2 arch 100% against 20% in the rest (asked 100%)\nOK to send both plates\n")


def test_two_exports_of_the_same_arch_pass_alone_but_fail_as_a_pair(both_arches, tmp_path, capsys):
    # The SYNTHETIC exports differ in their plate comments alone. Identical text is a separate input error.
    moves = _pair_gcode(both_arches, 60)
    paths = _plate_exports(tmp_path, "; plate 1\n" + moves, "; plate 2\n" + moves)
    project = ["--project", str(both_arches)]
    for plate, path in enumerate(paths, 1):
        assert gcode_check.main([path, "--plate", str(plate), *project]) == 0
        assert capsys.readouterr().out.endswith("OK to send\n")

    status = gcode_check.main([*paths, *project])
    out = capsys.readouterr().out
    assert status == 1, out
    [problem] = [line for line in out.splitlines() if line.startswith("PROBLEM:")]
    assert problem.startswith("PROBLEM: pair:") and "same plate" in problem
    assert problem.count("60% against 20%") == 2 and "100%" in problem
    assert out.endswith("NOT OK: fix the problems above before printing either plate\n")
    assert "OK to send" not in out


def test_swapped_arches_fail_the_pair_comparison_too(both_arches, tmp_path, capsys):
    paths = _plate_exports(tmp_path, _pair_gcode(both_arches, 100), _pair_gcode(both_arches, 60))
    assert gcode_check.main([*paths, "--project", str(both_arches)]) == 1
    out = capsys.readouterr().out
    assert "PROBLEM: pair:" in out and "swapped" in out
    assert "OK to send" not in out


def _input_error(args, capsys):
    assert gcode_check.main(args) == 2
    [line] = capsys.readouterr().out.splitlines()
    assert line.startswith("error:") and "OK to send" not in line
    return line


def test_identical_gcode_is_refused_even_under_different_names(both_arches, tmp_path, capsys):
    text = _pair_gcode(both_arches, 60)
    plain = tmp_path / "repeat.gcode"
    plain.write_text(text)
    project = ["--project", str(both_arches)]
    assert "identical" in _input_error([str(plain), str(plain), *project], capsys)
    paths = _plate_exports(tmp_path, text, text)
    assert "identical" in _input_error([*paths, *project], capsys)
    assert "has no Metadata/plate_2.gcode" in _input_error([paths[0], paths[0], *project], capsys)


def test_the_same_archive_twice_works_when_it_holds_both_plates(both_arches, tmp_path, capsys):
    path = tmp_path / "both.gcode.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/plate_1.gcode", _pair_gcode(both_arches, 60))
        z.writestr("Metadata/plate_2.gcode", _pair_gcode(both_arches, 100))
    assert gcode_check.main([str(path), str(path), "--project", str(both_arches)]) == 0
    assert capsys.readouterr().out.endswith("OK to send both plates\n")


def test_two_files_need_a_project_and_no_plate_number_and_three_files_are_refused(capsys):
    paths = ["first.gcode", "second.gcode"]
    assert "--project" in _input_error(paths, capsys)
    assert "--plate" in _input_error([*paths, "--project", "pair.3mf", "--plate", "2"], capsys)
    assert "two files" in _input_error([*paths, "third.gcode"], capsys)


def test_a_left_and_right_or_a_single_plate_are_not_a_firmness_pair(tmp_path, profiles, capsys):
    left, right = tmp_path / "left.3mf", tmp_path / "right.3mf"
    oval = _oval_file(tmp_path).read_bytes()
    left.write_bytes(oval)
    right.write_bytes(oval)
    project = tmp_path / "insoles.3mf"
    bambu.tpu_project([left, right], project, profiles, bed_type="High Temp Plate", **X1C)
    paths = _plate_exports(tmp_path, _pair_gcode(project, 60), _pair_gcode(project, 100))
    single = tmp_path / "single.3mf"
    bambu.tpu_project(left, single, profiles, bed_type="High Temp Plate", **X1C)
    for path in (project, single):
        error = _input_error([*paths, "--project", str(path)], capsys)
        assert "not a firmness pair" in error and "each plate on its own" in error


def test_an_extra_plate_in_the_project_settings_rules_out_a_pair(both_arches, tmp_path, capsys):
    project = tmp_path / "extra.3mf"
    with zipfile.ZipFile(both_arches) as original, zipfile.ZipFile(project, "w") as changed:
        for name in original.namelist():
            data = original.read(name)
            if name == "Metadata/model_settings.config":
                data = data.replace(b"</config>", b'<plate><metadata key="plater_id" value="3"/></plate></config>')
            changed.writestr(name, data)
    paths = _plate_exports(tmp_path, _pair_gcode(both_arches, 60), _pair_gcode(both_arches, 100))
    assert "not a firmness pair" in _input_error([*paths, "--project", str(project)], capsys)


def test_a_pair_can_start_with_one_infill_and_use_plain_gcode(pair, tmp_path, capsys):
    first, second = tmp_path / "soft.gcode", tmp_path / "firm.gcode"
    first.write_text(_pair_gcode(pair, 20))
    second.write_text(_pair_gcode(pair, 100))
    assert gcode_check.main([str(first), str(second), "--project", str(pair)]) == 0
    out = capsys.readouterr().out
    assert "pair: plate 1 arch 20% against 20% in the rest (asked 20%)" in out
    assert out.endswith("OK to send both plates\n")


@pytest.mark.parametrize("missing", ["arch", "rest"])
def test_a_pair_needs_both_arch_and_rest_readings(both_arches, tmp_path, capsys, missing):
    if missing == "arch":
        first = _pair_gcode(both_arches, 0)
    else:
        arch = gcode_check.zones_from_project(both_arches, 1)["firm arch zone"]
        first = gcode([_patch_lines(arch, 60, 0.2)])
    paths = _plate_exports(tmp_path, first, _pair_gcode(both_arches, 100))
    assert gcode_check.main([*paths, "--project", str(both_arches)]) == 1
    out = capsys.readouterr().out
    assert "unknown" in out and "PROBLEM: pair: could not compare" in out
    assert "OK to send" not in out


@pytest.mark.parametrize("rest, expected", [(20, 0), (25, 1)])
def test_the_pair_needs_half_the_asked_gap_above_each_plates_own_rest(both_arches, tmp_path, capsys, rest, expected):
    # SYNTHETIC: the same arch gap clears the cutoff exactly, then falls short when the second rest rises.
    paths = _plate_exports(tmp_path, _pair_gcode(both_arches, 60), _pair_gcode(both_arches, 80, rest=rest))
    assert gcode_check.main([*paths, "--project", str(both_arches)]) == expected
    out = capsys.readouterr().out
    assert ("PROBLEM: pair:" in out) == (expected == 1)
    assert ("OK to send" in out) == (expected == 0)


def test_matching_infills_cannot_pass_a_pair_over_the_given_flow_limit(both_arches, tmp_path, capsys):
    paths = _plate_exports(tmp_path, _pair_gcode(both_arches, 60), _pair_gcode(both_arches, 100))
    assert gcode_check.main([*paths, "--project", str(both_arches), "--max-flow", "2"]) == 1
    out = capsys.readouterr().out
    assert out.count("faster than the filament's limit 2 mm^3/s") == 2
    assert "PROBLEM: pair:" not in out and "OK to send" not in out
    assert out.endswith("NOT OK: fix the problems above before printing either plate\n")


@pytest.mark.parametrize("hot_plate", [1, 2])
def test_a_problem_on_either_plate_stops_both_even_when_the_arches_pass(both_arches, tmp_path, capsys, hot_plate):
    texts = [_pair_gcode(both_arches, pct) for pct in (60, 100)]
    texts[hot_plate - 1] = texts[hot_plate - 1].replace("M140 S35", "M140 S90")
    paths = _plate_exports(tmp_path, *texts)
    assert gcode_check.main([*paths, "--project", str(both_arches)]) == 1
    out = capsys.readouterr().out
    assert f"plate {hot_plate}: print-{hot_plate}.gcode.3mf\nPROBLEM: bed set to 90" in out
    assert out.count("PROBLEM:") == 1 and "OK to send" not in out
    assert out.endswith("NOT OK: fix the problems above before printing either plate\n")


def test_a_solid_arch_counts_as_the_firm_infill_the_plate_asked_for(pair):
    r = gcode_check.check(_pair_gcode(pair, 100), zones=gcode_check.zones_from_project(pair, 2))
    assert r.ok, r.problems
    arch, rest = r.zones
    assert arch["asked_pct"] == 100 and arch["infill"] is None and arch["firmness"] == 1
    assert rest["asked_pct"] == 20 and rest["firmness"] == pytest.approx(0.2)


@pytest.mark.parametrize("pct", [20, 50])
def test_a_lost_modifier_or_too_small_an_increase_over_the_rest_fails(pair, pct):
    r = gcode_check.check(_pair_gcode(pair, pct), zones=gcode_check.zones_from_project(pair, 2))
    assert r.problems == [f"firm arch zone was printed no firmer than the rest (read {pct}% against 20%, "
                          "asked 100% against 20%): the modifier was lost, or this G-code is from another plate"]


def test_the_plate_with_one_infill_checks_the_same_arch_and_catches_the_other_plates_gcode(pair):
    zones = gcode_check.zones_from_project(pair, 1)
    wrong = gcode_check.check(_pair_gcode(pair, 100), zones=zones)
    assert wrong.problems == ["arch zone (one infill on this plate) reads firmer than this plate asks "
                              "(read 100% against 20%, asked 20%; the other plate asks 100%): "
                              "this G-code looks like the other plate's"]
    right = gcode_check.check(_pair_gcode(pair, 20), zones=zones)
    assert right.ok, right.problems
    arch, rest = right.zones
    assert arch["name"] == "arch zone (one infill on this plate)"
    assert arch["asked_pct"] == rest["asked_pct"] == 20


def test_exactly_half_the_asked_difference_passes_both_checks_even_with_mixed_infill(pair):
    for text in (_pair_gcode(pair, 60), _pair_gcode(pair, 20, 100)):
        for plate in (1, 2):
            r = gcode_check.check(text, zones=gcode_check.zones_from_project(pair, plate))
            assert r.ok, r.problems
            assert r.zones[0]["firmness"] == pytest.approx(0.6)


def test_each_plate_uses_its_own_objects_modifier_density(tmp_path, profiles):
    project = tmp_path / "both.3mf"
    bambu.firmness_pair(_oval_file(tmp_path), project, profiles, infills=(60, 100), bed_type="High Temp Plate", **X1C)
    text = _pair_gcode(project, 50)
    soft, firm = (gcode_check.check(text, zones=gcode_check.zones_from_project(project, p)) for p in (1, 2))
    assert soft.ok and not firm.ok
    assert [r.zones[0]["asked_pct"] for r in (soft, firm)] == [60, 100]


def test_a_firm_arch_can_read_low_and_still_clear_its_plates_minimum(tmp_path, profiles, capsys):
    """Reproduce the SYNTHETIC readings in docs/gcode-check.md with whole lines on the bed grid."""
    project = tmp_path / "both.3mf"
    bambu.firmness_pair(_oval_file(tmp_path), project, profiles, infills=(50, 70), bed_type="High Temp Plate", **X1C)
    zones = gcode_check.zones_from_project(project, 2)
    layers = []
    for k, (arch, rest) in enumerate([(55, 20)] * 3 + [(60, 20), (60, 25)], 1):
        z = 0.2 * k
        layers.append(_patch_lines(zones["firm arch zone"], arch, z)
                      + _patch_lines(zones["rest of the insole"], rest, z))
    path = tmp_path / "arch.gcode"
    path.write_text(gcode(layers, settings=SETTINGS + "; sparse_infill_density = 20%\n"))
    status = gcode_check.main([str(path), "--project", str(project), "--plate", "2"])
    out = capsys.readouterr().out
    assert "zone firm arch zone: asked 70%, firmness 57%" in out
    assert "zone rest of the insole: asked 20%, firmness 21%" in out
    assert status == 0, out


def test_only_the_softer_arch_gets_the_other_plates_infill_as_a_limit(pair, both_arches):
    borrowed = gcode_check.zones_from_project(pair, 1)["arch zone (one infill on this plate)"]
    firm = gcode_check.zones_from_project(pair, 2)["firm arch zone"]
    soft, firmer = (gcode_check.zones_from_project(both_arches, p)["firm arch zone"] for p in (1, 2))
    assert (borrowed.other_pct, firm.other_pct, soft.other_pct, firmer.other_pct) == (100, None, 100, None)


@pytest.mark.parametrize("infills", [(60, 100), (70, 100)])
def test_the_other_modifier_caps_the_softer_arch_without_raising_either_minimum(tmp_path, profiles, infills):
    project = tmp_path / "both.3mf"
    bambu.firmness_pair(_oval_file(tmp_path), project, profiles, infills=infills, bed_type="High Temp Plate", **X1C)
    soft, firm = (gcode_check.zones_from_project(project, p) for p in (1, 2))
    for zones in (soft, firm):
        assert gcode_check.check(_pair_gcode(project, zones["firm arch zone"].asked_pct), zones=zones).ok
        assert not gcode_check.check(_pair_gcode(project, 20), zones=zones).ok
    assert not gcode_check.check(_pair_gcode(project, 55), zones=firm).ok
    assert gcode_check.check(_pair_gcode(project, 60), zones=firm).ok
    wrong = gcode_check.check(_pair_gcode(project, 100), zones=soft)
    assert not wrong.ok
    assert wrong.problems == ["firm arch zone reads firmer than this plate asks "
                              f"(read 100% against 20%, asked {infills[0]}%; the other plate asks 100%): "
                              "this G-code looks like the other plate's"]


@pytest.mark.parametrize("rest", [20, 25])
def test_the_softer_arch_passes_at_the_halfway_ceiling_and_fails_above_it(both_arches, rest):
    """The ceiling is 60 points above the measured rest, even when the rest reads high."""
    soft = gcode_check.zones_from_project(both_arches, 1)
    at = gcode_check.check(_pair_gcode(both_arches, rest + 60, rest=rest), zones=soft)
    above = gcode_check.check(_pair_gcode(both_arches, rest + 65, rest=rest), zones=soft)
    assert at.ok and not above.ok


def test_the_command_line_refuses_the_firm_plates_gcode_on_the_softer_plate(both_arches, tmp_path, capsys):
    path = tmp_path / "wrong.gcode.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/plate_1.gcode", _pair_gcode(both_arches, 100))
    status = gcode_check.main([str(path), "--project", str(both_arches), "--plate", "1"])
    out = capsys.readouterr().out
    assert status == 1, out
    assert "NOT OK" in out
    assert any(line.startswith("PROBLEM: firm arch zone") and "this G-code looks like the other plate's" in line
               for line in out.splitlines())
    assert "OK to send" not in out


def test_a_different_sliced_base_infill_is_a_problem_only_with_the_project(pair):
    text = _pair_gcode(pair, 100, base=35)
    zones = gcode_check.zones_from_project(pair, 2)
    assert gcode_check.check(text, zones={name: list(rings) for name, rings in zones.items()}).ok
    assert gcode_check.check(text, zones=zones).problems == ["sliced with 35% infill, the project asks 20%"]


def test_a_plain_insole_still_has_just_one_zone_and_needs_no_gcode_infill_setting(tmp_path, profiles):
    project = tmp_path / "plain.3mf"
    bambu.tpu_project(_oval_file(tmp_path, firm=False), project, profiles, bed_type="High Temp Plate", **X1C)
    zones = gcode_check.zones_from_project(project)
    assert list(zones) == ["insole"]
    r = gcode_check.check(gcode([_patch_lines(zones["insole"], 20, 0.2)]), zones=zones)
    assert r.ok, r.problems
    assert r.zones[0]["asked_pct"] == 20


@pytest.mark.parametrize("difference", ["mesh", "placement"])
def test_a_different_piece_or_placement_does_not_lend_its_arch_to_a_plain_plate(pair, tmp_path, difference):
    original = bambu.read_project(pair)
    plain, firm = original["parts"]
    for part in (plain, firm):
        part["placement"] = dict(transform=plain["transform"].copy())
        part["name"] = "oval"
    if difference == "mesh":
        firm["vertices"][:, 2] *= 0.5
    else:
        firm["placement"]["transform"][9] += 1
    firm["firm"] = dict(infill_pct=70, polygon=[[80, -22], [140, -22], [140, 22], [80, 22]])
    project = tmp_path / "different.3mf"
    config = dict(original["config"], sparse_infill_density="25%")
    bambu.write_project([plain, firm], project, config, title="SYNTHETIC", description="Different placements or meshes")
    zones = gcode_check.zones_from_project(project, 1)
    assert list(zones) == ["insole"]
    text = gcode([_patch_lines(zones["insole"], 25, 0.2)], settings=SETTINGS + "; sparse_infill_density = 20%\n")
    assert gcode_check.check(text, zones=zones).problems == ["sliced with 20% infill, the project asks 25%"]


def test_the_command_line_shows_the_asked_and_measured_infill_for_each_zone(pair, tmp_path, capsys):
    path = tmp_path / "firm.gcode.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/plate_2.gcode", _pair_gcode(pair, 100))
    assert gcode_check.main([str(path), "--project", str(pair), "--plate", "2"]) == 0
    out = capsys.readouterr().out
    assert "zone firm arch zone: asked 100%, firmness 100%" in out
    assert "zone rest of the insole: asked 20%, firmness 20%" in out


def test_the_command_line_fails_when_it_cannot_measure_a_requested_zone(pair, tmp_path, capsys):
    path = tmp_path / "empty-arch.gcode"
    firm = _pair_gcode(pair, 100)
    for text in (_pair_gcode(pair, None), firm.replace("; CHANGE_LAYER\n", ""), firm.replace("Z0.20", "Z0.00")):
        path.write_text(text)
        assert gcode_check.main([str(path), "--project", str(pair), "--plate", "2"]) == 1
        out = capsys.readouterr().out
        assert "could not tell whether firm arch zone got its infill" in out
        assert "asked 100%, firmness unknown" in out


def test_the_printer_may_heat_to_the_filaments_top_temperature_to_purge_but_not_while_printing_the_model():
    """An X1's start sequence heats past the printing temperature to purge; that is held to the filament's top
    temperature (nozzle_temperature_range_high), the model's own lines to the printing temperature."""
    settings = SETTINGS + "; nozzle_temperature_range_high = 250\n"
    purge = ("; FEATURE: Custom", "M109 S250", "G1 X-48.2 Y20 E5 F300", "M109 S230")
    assert gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=settings, start=purge)).ok
    too_hot = ("; FEATURE: Custom", "M109 S270", "G1 X-48.2 Y20 E5 F300")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=settings, start=too_hot))
    assert any("270 C in the printer's own sequence" in p for p in r.problems)
    body = lines(100, 100, 20, 2.0, 0.2)
    model_hot = [body[:1] + ["M104 S250"] + body[1:]]
    r = gcode_check.check(gcode(model_hot, settings=settings, start=purge))
    assert any("250 C while printing the model" in p for p in r.problems)


@pytest.mark.parametrize("key", ["printable_area", "nozzle_temperature", "hot_plate_temp",
                                 "filament_max_volumetric_speed"])
def test_a_limit_the_file_does_not_give_is_a_problem_not_a_pass(key):
    settings = "\n".join(line for line in SETTINGS.splitlines() if not line.startswith(f"; {key}"))
    if key == "nozzle_temperature":
        settings = "\n".join(line for line in settings.splitlines() if "nozzle_temperature" not in line)
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=settings + "\n"))
    assert not r.ok and any("could not check" in p for p in r.problems)


def test_a_flow_limit_given_can_only_lower_the_files_own():
    fast = gcode([lines(100, 100, 20, 2.0, 0.2, speed=200.0)])
    assert not gcode_check.check(fast, gcode_check.Limits(max_flow_mm3s=50.0)).ok      # still the file's 3.6
    slow = gcode([lines(100, 100, 20, 2.0, 0.2, speed=30.0)])                          # 2.7 mm^3/s
    assert not gcode_check.check(slow, gcode_check.Limits(max_flow_mm3s=2.0)).ok
    for bad in (0.0, -1.0):
        with pytest.raises(ValueError, match="above 0"):
            gcode_check.check(slow, gcode_check.Limits(max_flow_mm3s=bad))


def test_tiny_moves_rounded_in_the_file_are_not_flagged_as_too_fast():
    """A curve cut into 0.02 mm pieces at the limit: the file's rounding alone puts some of them over it."""
    out = ["; FEATURE: Outer wall", "G1 X100 Y100 Z0.2 F9000"]
    x = 100.0
    for _ in range(200):
        x += 0.0203
        out.append(f"G1 X{x:.3f} Y100 E{e_for(0.0203):.5f} F{3.6 / (0.45 * 0.2) * 60:.0f}")
    assert gcode_check.check(gcode([out])).ok


def test_a_line_crossing_the_no_print_corner_with_both_ends_outside_it_is_a_problem():
    crossing = ["; FEATURE: Brim", "G1 X10 Y35 Z0.2 F9000", f"G1 X25 Y5 E{e_for(33.5):.5f} F1800"]
    r = gcode_check.check(gcode([crossing + lines(100, 100, 20, 2.0, 0.2)]))
    assert any("no-print corner" in p for p in r.problems)


def test_an_arc_bulging_off_the_bed_is_a_problem_though_its_ends_are_on_it():
    # a half circle from (250, 100) to (250, 120) about (250, 110), counter-clockwise: through x = 260
    arc = ["; FEATURE: Outer wall", "G1 X250 Y100 Z0.2 F9000", f"G3 X250 Y120 I0 J10 E{e_for(31.4):.5f} F1500"]
    r = gcode_check.check(gcode([arc]))
    assert any("off the printable area" in p for p in r.problems)


def test_a_thicker_first_layer_is_measured_at_its_own_height():
    """First layer 0.3 mm, then 0.2: 20% lines on each (the first layer's 1.5x as thick) read 20%, not the 23%
    that dividing the first layer's plastic by 0.2 mm would give."""
    layers = [lines(40, 40, 40, 2.25, 0.3)] + [lines(40, 40, 40, 2.25, 0.3 + 0.2 * k) for k in (1, 2)]
    layers[0] = [ln.replace(f"E{e_for(40):.5f}", f"E{e_for(40, height=0.3):.5f}") for ln in layers[0]]
    [z] = gcode_check.check(gcode(layers), zones={"z": [[40, 40], [80, 40], [80, 80], [40, 80]]}).zones
    assert z["infill"] == pytest.approx(0.2, abs=0.02)


def test_without_layer_markers_the_infill_is_not_measured_and_the_report_says_why():
    text = gcode([lines(40, 40, 40, 2.25, 0.2)]).replace("; CHANGE_LAYER\n", "")
    r = gcode_check.check(text, zones={"z": [[40, 40], [80, 40], [80, 80], [40, 80]]})
    assert r.zones[0]["infill"] is None and any("no layer markers" in n for n in r.notes)


def test_the_command_line_gives_a_one_line_error_for_a_missing_plate_or_an_unsaid_plate(tmp_path, capsys):
    packed = tmp_path / "x.gcode.3mf"
    with zipfile.ZipFile(packed, "w") as z:
        z.writestr("Metadata/plate_1.gcode", gcode([lines(100, 100, 20, 2.0, 0.2)]))
    assert gcode_check.main([str(packed)]) == 0
    assert gcode_check.main([str(packed), "--plate", "3"]) == 2
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("error: x.gcode.3mf has no Metadata/plate_3")
    plain = tmp_path / "x.gcode"
    plain.write_text(gcode([lines(100, 100, 20, 2.0, 0.2)]))
    assert gcode_check.main([str(plain), "--project", str(tmp_path / "p.3mf")]) == 2
    assert "say which plate" in capsys.readouterr().out


def _covered_oval_file(tmp_path):
    """SYNTHETIC: an oval whose arch zone covers all of it, so no rest of the insole is left to compare with."""
    oval = trimesh.creation.cylinder(radius=1.0, height=8.0, sections=64)
    oval.apply_scale([60.0, 30.0, 1.0])
    oval.apply_translation([100.0, 0.0, 4.0])
    zone = dict(infill_pct=70, polygon=[[30.0, -40.0], [170.0, -40.0], [170.0, 40.0], [30.0, 40.0]])
    f = tmp_path / "right.3mf"
    write_3mf(oval, f, title="right", notes="Footscan first-fit insole.", metadata={"footscan:firm_zone": json.dumps(zone)})
    return f


@pytest.fixture
def whole_insole_project(tmp_path, profiles):
    out = tmp_path / "p.3mf"
    bambu.tpu_project([_covered_oval_file(tmp_path)], out, profiles, bed_type="High Temp Plate", **X1C)
    return out


def test_a_firm_zone_covering_the_whole_insole_leaves_no_rest_zone_rather_than_failing(whole_insole_project):
    zones = gcode_check.zones_from_project(whole_insole_project, plate=1)
    assert list(zones) == ["firm arch zone"]


def test_a_firm_arch_with_no_rest_of_the_insole_to_compare_against_fails(whole_insole_project):
    zones = gcode_check.zones_from_project(whole_insole_project, plate=1)
    text = gcode([_patch_lines(zones["firm arch zone"], 70, 0.2)])
    r = gcode_check.check(text, zones=zones)
    assert not r.ok
    assert r.problems == ["no rest of the insole to compare firm arch zone against "
                          "(the arch zone covers the whole insole): can't tell whether it printed firmer than the rest"]


@pytest.mark.parametrize("printed", [20, 100])
def test_a_one_infill_plate_with_no_rest_of_the_insole_says_what_it_could_not_compare(tmp_path, profiles, capsys, printed):
    """With no rest to measure against, this plate's own G-code (20%) and the other plate's (100%) can't be told
    apart, so neither passes."""
    project = tmp_path / "pair.3mf"
    bambu.firmness_pair(_covered_oval_file(tmp_path), project, profiles, infills=(0, 100),
                        bed_type="High Temp Plate", **X1C)
    zones = gcode_check.zones_from_project(project, plate=1)
    assert list(zones) == ["arch zone (one infill on this plate)"]
    path = tmp_path / "plate-1.gcode"
    path.write_text(gcode([_patch_lines(*zones.values(), printed, 0.2)],
                          settings=SETTINGS + "; sparse_infill_density = 20%\n"))
    assert gcode_check.main([str(path), "--project", str(project), "--plate", "1"]) == 1
    out = capsys.readouterr().out
    assert [line for line in out.splitlines() if line.startswith("PROBLEM:")] == [
        "PROBLEM: no rest of the insole to compare arch zone (one infill on this plate) against (the arch zone covers "
        "the whole insole): can't tell this plate's G-code (asked 20%) from the other plate's (asked 100%)"]
    assert "OK to send" not in out


def test_a_purge_temperature_never_lowered_before_the_model_is_a_problem():
    """The start sequence may heat to 250 to purge, but the model's lines must not be laid at it."""
    settings = SETTINGS + "; nozzle_temperature_range_high = 250\n"
    purge = ("; FEATURE: Custom", "M109 S250", "G1 X-48.2 Y20 E5 F300")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=settings, start=purge))
    assert any("printed with the nozzle at 250 C" in p for p in r.problems)


def test_many_short_moves_pushed_too_fast_are_still_caught():
    """0.4 mm pieces of a 0.45 x 0.2 bead at 200 mm/s: 18 mm^3/s against 3.6, though each piece is short."""
    out = ["; FEATURE: Outer wall", "G1 X100 Y100 Z0.2 F9000"]
    for k in range(1, 51):
        out.append(f"G1 X{100 + 0.4 * k:.3f} Y100 E{e_for(0.4):.5f} F12000")
    r = gcode_check.check(gcode([out]))
    assert any("faster than the filament's limit" in p for p in r.problems)
    assert r.max_flow_mm3s == pytest.approx(18.0, rel=0.02)


def test_a_missing_printable_height_is_a_problem():
    settings = SETTINGS.replace("; printable_height = 250\n", "")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=settings))
    assert any("no printable height" in p for p in r.problems)


def test_the_bed_is_held_to_the_plate_in_use_not_a_hotter_unused_plates_setting():
    settings = SETTINGS + "; textured_plate_temp = 60\n"
    g = gcode([lines(100, 100, 20, 2.0, 0.2)], settings=settings).replace("M140 S35", "M140 S60")
    assert any("bed set to 60" in p for p in gcode_check.check(g).problems)
    unnamed = settings.replace("; curr_bed_type = High Temp Plate\n", "")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=unnamed))
    assert any("could not check bed temperatures" in p for p in r.problems)


@pytest.mark.parametrize("spacing, expected", [(8.0, 0.45 / 8.0), (4.0, 0.45 / 4.0), (10.0, 0.45 / 10.0)])
def test_sparse_lines_wider_apart_than_the_grid_read_their_own_fill(spacing, expected):
    """Lines further apart than a grid square: the empty squares between them still count as space. A solid
    bottom and top layer, as every sliced part has, mark every square as part of the insole."""
    solid = lambda z: lines(40, 40, 40, 0.45, z, feature="Bottom surface" if z < 0.3 else "Top surface")  # noqa: E731
    layers = [solid(0.2)] + [lines(40, 40, 40, spacing, 0.2 * (k + 2)) for k in range(3)] + [solid(1.0)]
    shells = SETTINGS.replace("; top_shell_layers = 0", "; top_shell_layers = 1").replace(
        "; bottom_shell_layers = 0", "; bottom_shell_layers = 1")
    [z] = gcode_check.check(gcode(layers, settings=shells),
                            zones={"z": [[40, 40], [80, 40], [80, 80], [40, 80]]}).zones
    assert z["layers"] == 3
    assert z["infill"] == pytest.approx(expected, rel=0.1)


def test_squares_a_wall_runs_through_are_not_counted_as_infill_space():
    """A 20% square with a wall round its edge: still reads 20%, not less for the wall's squares."""
    wall = ["; FEATURE: Outer wall", "G1 X40 Y40 Z0.2 F9000"] + [
        f"G1 X{x} Y{y} E{e_for(40):.5f} F1500" for x, y in ((80, 40), (80, 80), (40, 80), (40, 40))]
    layers = [lines(44, 44, 32, 2.25, 0.2) + wall]
    [z] = gcode_check.check(gcode(layers), zones={"z": [[40, 40], [80, 40], [80, 80], [40, 80]]}).zones
    assert z["infill"] == pytest.approx(0.2, abs=0.02)


def test_a_short_fast_move_is_not_hidden_by_a_long_slow_one_after_it():
    """0.4 mm at 18 mm^3/s, then 100 mm at 0.9: the fast piece's window is judged on its own plastic and time."""
    out = ["; FEATURE: Outer wall", "G1 X100 Y100 Z0.2 F9000",
           f"G1 X100.4 Y100 E{e_for(0.4):.5f} F12000",               # 0.45 x 0.2 at 200 mm/s = 18 mm^3/s
           f"G1 X200.4 Y100 E{e_for(100):.5f} F600"]                 # at 10 mm/s = 0.9 mm^3/s
    r = gcode_check.check(gcode([out]))
    assert any("faster than the filament's limit" in p for p in r.problems)


def test_a_rounded_tiny_tail_joins_the_stretch_before_it_rather_than_being_judged_alone():
    """A 0.001 mm tail whose E is rounded up reads 3.85 mm^3/s alone; joined to the 2 mm before it, it doesn't."""
    out = ["; FEATURE: Outer wall", "G1 X100 Y100 Z0.2 F9000",
           f"G1 X102 Y100 E{e_for(2):.5f} F2400",                    # 0.45 x 0.2 at 40 mm/s = 3.6 mm^3/s
           "G1 X102.001 Y100 E0.00004 F2400"]
    assert gcode_check.check(gcode([out])).ok


def test_a_shell_is_as_thick_as_its_minimum_thickness_not_only_its_layer_count():
    """0.08 mm layers, top_shell_layers 2 but top_shell_thickness 0.4: five solid layers on top, all left out, so
    the 20% lines below still read 20%."""
    z = [0.08 * (k + 1) for k in range(10)]
    layers = [lines(40, 40, 40, 2.25, zk) for zk in z[:5]]
    layers += [lines(40, 40, 40, 0.45, zk, feature="Internal solid infill") for zk in z[5:]]
    for k, layer in enumerate(layers):                       # these lines are 0.08 mm thick
        layers[k] = [ln.replace(f"E{e_for(40):.5f}", f"E{e_for(40, height=0.08):.5f}") for ln in layer]
    settings = SETTINGS.replace("; top_shell_layers = 0", "; top_shell_layers = 2\n; top_shell_thickness = 0.4")
    [zr] = gcode_check.check(gcode(layers, settings=settings),
                             zones={"z": [[40, 40], [80, 40], [80, 80], [40, 80]]}).zones
    assert zr["infill"] == pytest.approx(0.2, abs=0.02)
    assert zr["layers"] == 5


def test_a_prime_tower_is_held_to_the_bed_and_flow_like_the_model_but_kept_out_of_zones():
    tower_off = ["; FEATURE: Prime tower", "G1 X250 Y100 Z0.2 F9000", f"G1 X262 Y100 E{e_for(12):.5f} F1500"]
    assert any("off the printable area" in p
               for p in gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2) + tower_off])).problems)
    tower_in = ["; FEATURE: Prime tower", "G1 X50 Y50 Z0.2 F9000", f"G1 X70 Y50 E{e_for(20):.5f} F1500"]
    [z] = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2) + tower_in]),
                            zones={"z": [[40, 40], [80, 40], [80, 80], [40, 80]]}).zones
    assert z["solid"] is None


@pytest.mark.parametrize("override", ["M220 S200", "M221 S200"])
def test_a_speed_or_flow_override_counts_in_the_flow(override):
    """2.7 mm^3/s as written; doubled by the override it is 5.4, over the 3.6 limit."""
    body = lines(100, 100, 20, 2.0, 0.2, speed=30.0)
    r = gcode_check.check(gcode([body[:1] + [override] + body[1:]]))
    assert any("faster than the filament's limit" in p for p in r.problems)


def test_r_form_temperature_waits_are_held_to_the_limits_too():
    body = lines(100, 100, 20, 2.0, 0.2)
    r = gcode_check.check(gcode([body[:1] + ["M109 R270"] + body[1:]]))
    assert any("270" in p for p in r.problems)
    r = gcode_check.check(gcode([body]).replace("M140 S35", "M190 R90"))
    assert any("bed set to 90" in p for p in r.problems)


def test_a_file_with_several_filaments_is_held_to_the_strictest_flow_limit():
    """Limits 12 and 3.6 mm^3/s: which filament prints a line isn't tracked, so 5.4 fails against 3.6."""
    settings = SETTINGS.replace("filament_max_volumetric_speed = 3.6", "filament_max_volumetric_speed = 12;3.6")
    body = lines(100, 100, 20, 2.0, 0.2, speed=60.0)                     # 5.4 mm^3/s
    r = gcode_check.check(gcode([["T1"] + body], settings=settings))
    assert any("filament's limit 3.6" in p for p in r.problems)


def test_a_radius_form_arc_in_the_model_is_not_passed_unchecked():
    arc = ["; FEATURE: Outer wall", "G1 X250 Y100 Z0.2 F600", "G1 X250 Y101 E0.01",
           "G3 X250 Y121 R10 E1 F600"]                                   # would bulge to x 260, off the bed
    r = gcode_check.check(gcode([arc]))
    assert any("radius form" in p for p in r.problems)


def test_a_coordinate_reset_moves_the_check_with_the_nozzle():
    """G92 X0 at x 250 renames the spot; 'X20' after it is really x 270, off the bed."""
    moves = ["; FEATURE: Outer wall", "G1 X250 Y100 Z0.2 F600", "G92 X0", f"G1 X20 E{e_for(20):.5f}"]
    r = gcode_check.check(gcode([moves]))
    assert any("off the printable area" in p for p in r.problems)


def test_the_files_own_filament_diameter_sets_the_plastic():
    """2.85 mm filament: the same E pushes 2.65x the plastic, 7.2 mm^3/s against 3.6."""
    settings = SETTINGS.replace("filament_diameter = 1.75", "filament_diameter = 2.85")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2, speed=30.0)], settings=settings))
    assert any("faster than the filament's limit" in p for p in r.problems)
    mixed = SETTINGS.replace("filament_diameter = 1.75", "filament_diameter = 1.75;2.85")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=mixed))
    assert any("different diameters" in p for p in r.problems)


def test_the_bed_is_held_to_the_strictest_filaments_temperature_too():
    settings = SETTINGS.replace("hot_plate_temp = 35", "hot_plate_temp = 35;80")
    g = gcode([lines(100, 100, 20, 2.0, 0.2)], settings=settings).replace("M140 S35", "M140 S80")
    assert any("bed set to 80" in p for p in gcode_check.check(g).problems)


def test_commands_written_without_spaces_are_read_like_any_other():
    """'G1X300Y100E1F600' is a move to x 300, off the bed; 'E1' is the E word, not an exponent."""
    moves = ["; FEATURE: Outer wall", "G1 X100 Y100 Z0.2 F600", f"G1X110Y100E{e_for(10):.5f}",
             f"G1X300Y100E{e_for(190):.5f}F600"]
    r = gcode_check.check(gcode([moves]))
    assert any("off the printable area" in p for p in r.problems)
    p = gcode_check.parse("M83\n; FEATURE: Outer wall\nG1X1E2F600\n")
    assert p.moves[0].x1 == 1 and p.moves[0].e == 2


# the Bambu profile stand-in and printer names, as in test_bambu.py
from test_bambu import X1C, profiles  # noqa: F401


def test_the_air_under_an_overhang_is_not_counted_as_infill_space():
    """SYNTHETIC: a column printed from the bed up beside one that starts 3 layers up (an overhang, as the arch wall
    leans out over the insole's edge): each a solid bottom layer, 20% infill, a solid top layer. Both read 20%; the
    air under the overhang used to count as empty infill space, and it read 10%."""
    def column(x, first):
        out = []
        for k in range(8):
            z = 0.2 * (k + 1)
            if k < first:
                out.append([])
            elif k == first:
                out.append(lines(x, 40, 40, 0.45, z, feature="Bottom surface"))
            elif k == 7:
                out.append(lines(x, 40, 40, 0.45, z, feature="Top surface"))
            else:
                out.append(lines(x, 40, 40, 2.25, z))
        return out
    layers = [a + b for a, b in zip(column(40, 0), column(120, 3))]
    shells = SETTINGS.replace("; top_shell_layers = 0", "; top_shell_layers = 1").replace(
        "; bottom_shell_layers = 0", "; bottom_shell_layers = 1")
    zones = {"bed": [[40, 40], [80, 40], [80, 80], [40, 80]], "overhang": [[120, 40], [160, 40], [160, 80], [120, 80]]}
    got = {z["name"]: z for z in gcode_check.check(gcode(layers, settings=shells), zones=zones).zones}
    assert got["bed"]["infill"] == pytest.approx(0.2, abs=0.02)
    assert got["overhang"]["infill"] == pytest.approx(0.2, abs=0.02) and got["overhang"]["layers"] == 3


def test_an_infinite_flow_limit_is_refused_not_taken_as_no_check():
    with pytest.raises(ValueError, match="must be a number above 0"):
        gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)]), gcode_check.Limits(max_flow_mm3s=math.inf))
    assert gcode_check.main([__file__, "--max-flow", "inf"]) == 2


def test_a_bed_temperature_listed_for_fewer_filaments_doesnt_drop_the_others_caps():
    """Two filaments' plate temperatures (35 and 30) but one first-layer value: the second filament's 30 still holds."""
    two = SETTINGS.replace("; hot_plate_temp = 35", "; hot_plate_temp = 35,30\n; hot_plate_temp_initial_layer = 35")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=two))
    assert any(p.startswith("bed set to 35 C") and "above the settings' 30 C" in p for p in r.problems)


def test_a_model_move_with_no_feed_rate_is_a_problem_not_skipped():
    text = SETTINGS + "M104 S230\nM140 S35\nM83\n; CHANGE_LAYER\n; FEATURE: Sparse infill\nG1 X40 Y40 Z0.2\n" \
        f"G1 X80 Y40 E{e_for(40):.5f}\n"
    r = gcode_check.check(text)
    assert any("1 model moves extrude with no feed rate set" in p for p in r.problems)


def test_a_prusa_filament_limit_of_0_leaves_the_prints_own_volumetric_limit():
    s = {"filament_max_volumetric_speed": "0", "max_volumetric_speed": "3"}
    assert gcode_check.limits_from(s).max_flow_mm3s == 3.0


def test_several_filament_slots_alike_say_nothing_about_several_filaments():
    alike = SETTINGS.replace("; filament_max_volumetric_speed = 3.6", "; filament_max_volumetric_speed = 3.6,3.6")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=alike))
    assert not any("several filaments" in n for n in r.notes)
    differ = SETTINGS.replace("; filament_max_volumetric_speed = 3.6", "; filament_max_volumetric_speed = 3.6,5")
    r = gcode_check.check(gcode([lines(100, 100, 20, 2.0, 0.2)], settings=differ))
    assert any("several filaments with different limits" in n for n in r.notes)


def test_the_command_line_gives_a_one_line_error_for_plate_0_bad_zones_or_a_file_thats_no_project(tmp_path, capsys):
    plain = tmp_path / "x.gcode"
    plain.write_text(gcode([lines(100, 100, 20, 2.0, 0.2)]))
    assert gcode_check.main([str(plain), "--plate", "0"]) == 2
    assert "plates count from 1" in capsys.readouterr().out
    for bad in ([[0, 0], [1, 0], [1, 1]], {"z": 5}, {"z": [[0, "a"], [1, 0], [1, 1]]}):
        zf = tmp_path / "zones.json"
        zf.write_text(json.dumps(bad))
        assert gcode_check.main([str(plain), "--zones", str(zf)]) == 2, bad
        assert capsys.readouterr().out.startswith("error: --zones")
    notes = tmp_path / "notes.3mf"
    notes.write_text("not a project")
    assert gcode_check.main([str(plain), "--plate", "1", "--project", str(notes)]) == 2
    assert capsys.readouterr().out.startswith("error: --project notes.3mf: can't be read as a Bambu project")
