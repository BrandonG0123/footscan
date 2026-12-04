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
SETTINGS = """; printable_area = 0x0,256x0,256x256,0x256
; bed_exclude_area = 0x0,18x0,18x28,0x28
; printable_height = 250
; nozzle_temperature = 230
; nozzle_temperature_initial_layer = 230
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
    [z] = gcode_check.check(gcode(layers), zones=zone).zones           # no shells declared: the solid layers count
    assert z["infill"] > 0.4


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


# the Bambu profile stand-in and printer names, as in test_bambu.py
from test_bambu import X1C, profiles  # noqa: F401
