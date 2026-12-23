"""The designed top's arch support: total contact under the inner midfoot (insole._contact_weight) and the arch wall
past the outline's inner edge (insole._arch_wall, InsoleParams.arch_wall), with the bottom on the bed still the
outline. SYNTHETIC feet only (tests/synth.py); no number here is from a person."""

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import pytest
import shapely

import synth
from footscan import bambu, insole


@pytest.fixture(scope="module")
def made():
    """The curved foot (its arch reaches past the generic outline's inner edge at 275 mm), designed, with the arch wall
    (asked for: off by default since 23 Dec 2026) and without (the default), and the left foot's own with it."""
    foot = synth.curved_foot("right", leg=False)
    p = insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0)
    walled = insole.from_scan(foot, "right", p)
    plain = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", target_length_mm=275.0))
    left = insole.from_scan(synth.curved_foot("left", leg=False), "left", p)
    return walled, plain, left


def test_the_arch_wall_reaches_past_the_inner_edge_and_stands_the_arch_higher(made):
    walled, plain, _ = made
    w = walled.report["arch_wall"]
    assert w is not None and w["reach_mm"] > 3.0
    x0, x1 = walled.report["base_taper_x_mm"]
    length = x1 - x0
    # along the midfoot only: past the heel cup, before the ball
    assert w["from_mm"] >= insole.ARCH_WALL_ALONG[0] * length - 1.0
    assert w["to_mm"] <= walled.params.forefoot_full_at * length + 1.0
    assert walled.report["arch_fill"]["off_table_mm"] > plain.report["arch_fill"]["off_table_mm"] + 1.0
    # on the inner side: +y for a right foot
    S = walled.surface
    on_wall = S["on_wall"]
    Y = np.broadcast_to(S["ys"][:, None], on_wall.shape)
    assert on_wall.any() and np.all(Y[on_wall] > S["outline"].bounds[3] - 25.0)
    assert plain.report["arch_wall"] is None and not plain.surface["on_wall"].any()


def test_the_bottom_on_the_bed_is_still_the_outline(made):
    """The insole has to drop into the shoe: what rests on the shoe's footbed is the outline, and only the wall leans
    out over it, off the bed."""
    walled, _, _ = made
    V = np.asarray(walled.mesh.vertices)
    outline = walled.surface["outline"]
    on_bed = V[V[:, 2] < 1e-6]
    assert np.all(shapely.contains_xy(outline.buffer(0.05), on_bed[:, 0], on_bed[:, 1]))
    past = ~shapely.contains_xy(outline.buffer(0.05), V[:, 0], V[:, 1])
    assert past.any() and V[past, 2].min() > 0.04
    o = outline.bounds
    assert walled.report["bottom_width_mm"] == pytest.approx(o[3] - o[1], abs=0.05)


def test_the_arch_wall_stays_whole_to_just_behind_the_ball_and_is_gone_where_the_balls_cap_is_whole():
    """Just behind the ball the foot's inner border still hangs past the outline's edge (until 9 Dec 2026 the wall
    was gone by the ball's start, 62%, and the inner edge band there stood well under the sole), so the wall stays
    whole to 58% and fades out under the start of the ball, gone by forefoot_full_at."""
    p = insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0)
    along = lambda s: float(insole._arch_wall_along(np.array([s]), p)[0])
    assert along(0.20) == 0.0
    assert along(0.40) == pytest.approx(1.0) and along(0.58) == pytest.approx(1.0)
    assert 0.0 < along(p.forefoot_from) < 1.0
    assert along(p.forefoot_full_at) == 0.0 and along(0.80) == 0.0


def test_the_arch_walls_underside_leans_out_no_flatter_than_45_degrees_so_it_prints_without_supports(made):
    """Except the triangles that cross the outline's edge itself (the solid's bottom is triangulated from its whole
    plan, so a triangle can reach a little way past the edge onto the wall): they rise less than two triangles' size
    within two triangles of the edge, a slight chamfer the first layers bridge."""
    walled, _, _ = made
    m = walled.mesh
    centres = m.triangles_center
    down = (m.face_normals[:, 2] < -1e-6) & (centres[:, 2] > 0.05)   # facing down, off the bed
    assert down.any()
    near_edge = np.asarray(shapely.distance(walled.surface["outline"].exterior, shapely.points(centres[:, :2])))
    crossing = (near_edge < 2 * insole.REFINE_MM) & (m.triangles[:, :, 2].max(axis=1) <= 2 * insole.REFINE_MM * insole.ARCH_WALL_RISE)
    # a face's slope from horizontal is 90 degrees less its normal's angle from straight down
    steep = -m.face_normals[:, 2] <= np.cos(np.radians(45.0)) + 0.02
    assert np.all(steep[down] | crossing[down])
    assert steep[down & ~crossing].sum() > 50


def test_the_arch_walls_top_never_stands_above_the_scanned_sole(made):
    """No correction: the wall follows the scanned underside of the arch less the relief, as the rest of the designed
    top does (within the half mm the smooth ceiling may stand above it), and is held to the fill cap."""
    walled, _, _ = made
    S = walled.surface
    on = S["on_wall"] & S["seen_sole"]
    assert on.sum() > 50
    over = S["top"][on] - walled.params.base_mm - S["sole"][on]
    assert float(np.percentile(over, 99)) < 1.0 and float(over.max()) < 1.6
    assert float(np.nanmax(S["top"][S["on_wall"]])) <= walled.params.base_mm + walled.params.max_arch_fill_mm + 1e-6


def test_the_arch_wall_is_at_least_its_least_thickness_everywhere(made):
    walled, _, _ = made
    S = walled.surface
    X, Y = np.meshgrid(S["xs"], S["ys"])
    on = S["on_wall"]
    under = insole.ARCH_WALL_RISE * shapely.distance(S["outline"], shapely.points(X[on], Y[on]))
    assert np.all(S["top"][on] - under >= insole.ARCH_WALL_THINNEST_MM - 1e-6)
    assert walled.mesh.is_watertight and walled.mesh.volume > 0


def test_the_wall_goes_on_from_the_insoles_top_without_a_step(made):
    """Across the outline's inner edge, where the wall goes on from it, the top neither drops (the edge's bevel and
    rounding are not applied there) nor jumps."""
    walled, _, _ = made
    S = walled.surface
    top = S["top"]
    gy, gx = np.gradient(np.nan_to_num(top, nan=0.0), insole.GRID_MM)
    inside = np.isfinite(top)
    from scipy import ndimage

    near = ndimage.binary_dilation(S["on_wall"], iterations=3) & ndimage.binary_erosion(inside, iterations=3)
    assert near.any() and float(np.hypot(gx, gy)[near].max()) < 2.0


def test_a_left_foots_arch_wall_is_on_its_own_inner_side(made):
    walled, _, left = made
    assert left.report["arch_wall"] is not None
    S = left.surface
    Y = np.broadcast_to(S["ys"][:, None], S["on_wall"].shape)
    assert np.all(Y[S["on_wall"]] < S["outline"].bounds[1] + 25.0)
    assert left.report["arch_wall"]["reach_mm"] == pytest.approx(walled.report["arch_wall"]["reach_mm"], abs=1.0)


def test_the_mirror_images_arch_wall_is_the_mirror_of_the_source(made):
    walled, _, _ = made
    m = insole.mirrored(walled)
    assert m.surface["footprint"].equals_exact(
        shapely.affinity.scale(walled.surface["footprint"], 1.0, -1.0, origin=(0.0, 0.0)), 1e-6)
    Y = np.broadcast_to(m.surface["ys"][:, None], m.surface["on_wall"].shape)
    assert np.all(Y[m.surface["on_wall"]] < 0)
    assert m.report["arch_fill"]["off_table_at_mm"]["y"] == -walled.report["arch_fill"]["off_table_at_mm"]["y"]


def test_only_the_designed_top_has_an_arch_wall():
    foot = synth.curved_foot("right", leg=False)
    for surface in ("scan", "smoothed"):
        ins = insole.from_scan(foot, "right", insole.InsoleParams(surface=surface, target_length_mm=275.0))
        assert ins.report["arch_wall"] is None
        assert ins.surface["footprint"].equals(ins.surface["outline"])


def test_the_foots_own_outline_already_reaches_the_arch_so_its_wall_is_short_or_none():
    """With the foot's own outline the arch is on the insole: there is little or nothing of the foot past its edge."""
    foot = synth.curved_foot("right", leg=False)
    own = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", arch_wall=True, foot_outline=True))
    generic = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0))
    assert (own.report["arch_wall"] or {}).get("reach_mm", 0.0) < generic.report["arch_wall"]["reach_mm"]


def test_the_top_follows_the_scanned_sole_under_the_inner_midfoot(made):
    """Total contact: over the inner half of the midfoot the designed top is the scanned sole's smooth lower envelope,
    so it lies close under the sole everywhere there, not only along a fitted ridge."""
    walled, _, _ = made
    S = walled.surface
    x0, x1 = walled.report["base_taper_x_mm"]
    X = np.broadcast_to(S["xs"][None, :], S["fill"].shape)
    Y = np.broadcast_to(S["ys"][:, None], S["fill"].shape)
    v = insole._across(np.isfinite(S["rise"]), Y, "right")
    band = (S["seen_sole"] & np.isfinite(S["rise"]) & (v > 0.0) & (v < 0.8)
            & (X > x0 + 0.30 * (x1 - x0)) & (X < x0 + 0.55 * (x1 - x0)))
    gap = S["sole"][band] - S["fill"][band]
    assert band.sum() > 200 and float(np.mean(gap)) < 1.0


def test_total_contact_leaves_the_outer_side_and_the_heel_and_ball_to_the_designed_shape():
    """The unloaded foot's outer border, curled up off the floor, is not filled (it would tip the foot outward)."""
    p = insole.InsoleParams()
    s = np.array([0.05, 0.40, 0.40, 0.40, 0.80, 0.40, 0.40])
    v = np.array([1.0, -1.0, 0.0, 1.0, 1.0, -0.5, -0.2])
    w = insole._contact_weight(s, v, p)
    assert w[0] == 0.0 and w[1] == 0.0 and w[4] == 0.0
    assert w[2] == pytest.approx(1.0) and w[3] == pytest.approx(1.0)
    assert w[5] == 0.0 and 0.0 < w[6] < 1.0   # none on the outer 30% of the width, fading in toward the middle


def test_the_sheet_gives_the_arch_off_the_table_and_says_the_wall_leans_over_the_edge(made, tmp_path):
    walled, plain, _ = made
    sheet = insole.summary_html(walled, "test", synthetic=True)
    assert "off the table" in sheet and "arch wall" in sheet
    assert "arch wall" not in insole.summary_html(plain, "test", synthetic=True)


def test_the_paper_template_draws_the_arch_wall_long_dashed_beside_the_outline(made, tmp_path):
    """The template's solid line is the bottom (cut the paper along it); the wall, off the bed, is drawn long-dashed so
    the top cover can be cut to reach up over it."""
    pymupdf = pytest.importorskip("pymupdf")
    from footscan import template

    walled, plain, _ = made
    pdf, _ = template.make(walled, "synthetic curved foot", synthetic=True)
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    text = "".join(p.get_text() for p in doc)
    assert "Long dashes: the arch wall" in text and "SYNTHETIC" in text
    dashed = [d for page in doc for d in page.get_drawings()
              if d.get("dashes") and "5" in str(d["dashes"]) and abs((d.get("width") or 0) - 0.3 * template.PT_PER_MM) < 0.01]
    assert dashed
    pdf, _ = template.make(plain, "synthetic curved foot", synthetic=True)
    assert "Long dashes" not in "".join(p.get_text() for p in pymupdf.open(stream=pdf, filetype="pdf"))


def test_the_arch_off_the_table_is_measured_on_the_inner_side_past_the_heel_cup(made):
    """Not the heel cup's rim (its inner side reaches on to DESIGN_CUP_TO_INNER) nor the outer side."""
    walled, _, _ = made
    a = walled.report["arch_fill"]
    x0, x1 = walled.report["base_taper_x_mm"]
    assert a["off_table_at_mm"]["x"] >= x0 + insole.DESIGN_CUP_TO_INNER[1] * (x1 - x0) - 0.5
    o = walled.surface["outline"].bounds
    assert a["off_table_at_mm"]["y"] > (o[1] + o[3]) / 2   # the inner half of a right insole


def test_the_tallest_edge_is_the_outlines_and_the_walls_rim_is_reported_with_the_wall(made):
    walled, plain, _ = made
    e = walled.report["edge_beyond_heel"]
    assert e is not None
    import shapely as sh

    assert sh.distance(walled.surface["footprint"].exterior, sh.Point(e["x"], e["y"])) < 0.1
    assert walled.report["arch_wall"]["rim_mm"] > e["max_mm"] or e["side"] == "outer"
    assert plain.report["edge_beyond_heel"]["side"] == "inner"


def test_the_preview_colours_the_walls_underside_as_no_fill(made, tmp_path):
    walled, _, _ = made
    from footscan.recon import viewer_data

    files = insole.write_preview(walled, tmp_path)
    data = viewer_data.read(files["insole"])
    V, C = np.asarray(data["vertices"]), np.asarray(data["colors"])[:, :3]
    under = insole.ARCH_WALL_RISE * shapely.distance(walled.surface["outline"], shapely.points(V[:, :2]))
    lifted = (under > 1.0) & (np.abs(V[:, 2] - under) < 0.01)   # on the wall's underside, off the bed
    assert lifted.any()
    no_fill = insole.fill_colour(np.array([0.0]))[0][:3]
    assert np.all(np.abs(C[lifted] - no_fill) <= 1)


@pytest.mark.parametrize("surface, arch_wall", [("scan", True), ("designed", False), ("designed", True)])
def test_a_thin_edge_asked_for_is_kept_inside_the_outline_whether_or_not_there_is_a_wall(surface, arch_wall):
    """The wall's least thickness holds only past the outline: an edge_mm under it is printed as asked elsewhere."""
    foot = synth.curved_foot("right", leg=False)
    ins = insole.from_scan(foot, "right", insole.InsoleParams(surface=surface, target_length_mm=275.0,
                                                              edge_mm=0.6, arch_wall=arch_wall))
    m = ins.mesh
    # the top's vertices: those of faces facing up (the side faces stand straight up, the bottom faces down)
    v = m.vertices[np.unique(m.faces[m.face_normals[:, 2] > 0.05])]
    on_edge = shapely.distance(ins.surface["outline"].exterior, shapely.points(v[:, 0], v[:, 1])) < 1e-3
    thinnest = float(v[on_edge, 2].min())
    assert thinnest == pytest.approx(0.6, abs=0.05)


def test_the_print_notes_say_to_cut_the_cover_along_the_long_dashes_where_there_is_an_arch_wall(made):
    """Cut to the shell's outline, the cover left the arch wall's top bare; along the arch it follows the long dashes."""
    walled, plain, _ = made
    covered = insole.with_build(walled.params, "standard")
    notes = insole.cover_notes(covered, walled.report["arch_wall"] is not None)
    assert "long dashes" in notes and "arch wall" in notes and "same outline as the shell" not in notes
    notes = insole.cover_notes(covered, plain.report["arch_wall"] is not None)
    assert "long dashes" not in notes and "same outline as the shell" in notes


def test_the_written_print_notes_follow_the_arch_wall(tmp_path):
    ins = insole.from_scan(synth.curved_foot("right", leg=False), "right",
                           insole.with_build(insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0), "standard"))
    files = insole.write_outputs(ins, tmp_path, "right-insole", "test", synthetic=True)
    assert "long dashes" in Path(files["notes"]).read_text()


def test_the_top_stays_close_under_the_arch_where_its_inner_border_rises_steeply(made):
    """Held to the lower envelope, the top ran 1.3-1.7 mm further under the steep inner border of the arch than the
    relief (SYNTHETIC curved foot; 2.2-3.5 mm on the real scan LIDAR_nwb_relaxed_R_20261027-151404-2349,
    2026-12-04): it follows the scan there, as the first print did."""
    walled, _, _ = made
    S = walled.surface
    X, Y = np.meshgrid(S["xs"], S["ys"])
    x0, x1 = walled.report["base_taper_x_mm"]
    s = (X - x0) / (x1 - x0)
    gy, gx = np.gradient(S["sole"], insole.GRID_MM)
    steep = (S["seen_sole"] & np.isfinite(S["rise"]) & (s > 0.3) & (s < 0.5) & (np.hypot(gx, gy) > 0.5)
             & (Y > np.median(Y[S["under_foot"]])))
    assert steep.sum() > 200
    assert float((S["sole"] - S["fill"])[steep].max()) <= 0.6


@pytest.fixture(scope="module")
def wide():
    """The curved foot, designed, its arch wall let reach 16 mm past the outline (the wall's default reach): far enough
    that the foot's edge, not the reach, ends it."""
    return insole.from_scan(synth.curved_foot("right", leg=False), "right",
                            insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0,
                                                arch_wall_reach_mm=16.0))


def test_the_arch_walls_rim_reaches_the_foots_scanned_edge_and_no_further_than_its_margin(wide):
    """The wall stopped 1.5-3 mm inside the foot's edge (SYNTHETIC curved foot), so its rounded rim, and the arch's
    highest part, were left without support: it now reaches the edge, at most ARCH_WALL_PAST_FOOT_MM past it, where
    its reach (arch_wall_reach_mm) lets it get that far."""
    walled = wide
    S = walled.surface
    xs, ys = S["xs"], S["ys"]
    x0, x1 = walled.report["base_taper_x_mm"]
    for share in (0.35, 0.40, 0.45):
        j = int(np.argmin(np.abs(xs - (x0 + share * (x1 - x0)))))
        foot_edge = ys[S["under_foot"][:, j]].max()
        rim = ys[shapely.contains_xy(S["footprint"], np.full(len(ys), xs[j]), ys)].max()
        assert foot_edge - 0.6 <= rim <= foot_edge + insole.ARCH_WALL_PAST_FOOT_MM + 0.5


def test_a_foot_that_does_not_reach_past_the_inner_edge_gets_no_wall():
    """Where the foot's inner border stays inside the outline there is nothing to hold up past it: no wall, even
    though a wall may run on ARCH_WALL_PAST_FOOT_MM past the foot's edge where the foot does reach past."""
    ins = insole.from_scan(synth.shaped_foot("right"), "right",
                           insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=290.0))
    assert ins.report["arch_wall"] is None
    assert ins.surface["footprint"].equals(ins.surface["outline"])


def test_total_contact_keeps_the_whole_relief_under_the_inner_midfoot(made):
    """Total contact follows the scan closely, but past the heel cup it stands no more than SMOOTH_MAY_RAISE_MM above
    the scanned sole less the relief, the allowance every top has (SYNTHETIC curved foot: 0.4 mm at most)."""
    walled, _, _ = made
    S = walled.surface
    X, Y = np.meshgrid(S["xs"], S["ys"])
    x0, x1 = walled.report["base_taper_x_mm"]
    s = (X - x0) / (x1 - x0)
    zone = (S["seen_sole"] & np.isfinite(S["rise"]) & (s > 0.3) & (s < 0.55)
            & (Y > np.median(Y[S["under_foot"]])))
    assert float((S["fill"] - S["sole"])[zone].max()) <= insole.SMOOTH_MAY_RAISE_MM


def test_the_firm_zone_is_the_inner_half_of_the_midfoot_with_the_arch_wall_and_the_mirror_flips_it(made):
    """The firm arch zone (InsoleParams.firm_infill_pct): from FIRM_ZONE_FROM of the foot's length to the ball, from
    the outline's middle line out over the inner edge and the whole arch wall; the left's is the right's mirrored."""
    walled, _, left = made
    z = walled.report["firm_zone"]
    assert z["infill_pct"] == insole.InsoleParams().firm_infill_pct == 100
    zone = shapely.Polygon(z["polygon"])
    S = walled.surface
    wall = S["footprint"].difference(S["outline"])
    assert zone.buffer(0.6).contains(wall.intersection(shapely.box(*zone.bounds)))   # the wall, along the zone
    assert zone.bounds[1] > -5.0                     # the inner (left, +y) half of a right insole only
    assert z["from_mm"] < walled.report["arch_wall"]["from_mm"] and z["to_mm"] > walled.report["arch_wall"]["to_mm"]
    lz = shapely.Polygon(left.report["firm_zone"]["polygon"])
    assert lz.bounds[3] < 5.0                        # a left insole's inner side is -y
    m = shapely.Polygon(insole.mirrored(walled).report["firm_zone"]["polygon"])
    assert m.equals_exact(shapely.affinity.scale(zone, 1.0, -1.0, origin=(0, 0)), 1e-6)


def test_the_firm_zone_takes_in_the_arch_wall_past_the_balls_start_but_not_the_ball_beside_it():
    """The arch wall may go on a little way under the start of the ball (to forefoot_full_at at most). The firm
    zone, which the sheet says takes in the wall, takes in that part of the wall too, as one piece with the rest, but
    not the insole inside the outline beside it: the ball itself isn't printed firmer."""
    p = insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0)
    X, Y = np.meshgrid(np.arange(0.0, 250.01, insole.GRID_MM), np.arange(-40.0, 40.01, insole.GRID_MM))
    outline = shapely.box(0.0, -40.0, 250.0, 40.0)
    wall = shapely.box(70.0, 39.5, 0.66 * 250.0, 50.0)         # past the inner (+y) edge, on to 66%
    footprint = shapely.union(outline, wall)
    in_out = np.ones(X.shape, bool)
    plain = insole._firm_zone(outline, in_out, X, Y, 0.0, 250.0, "right", p)
    on = insole._firm_zone(footprint, in_out, X, Y, 0.0, 250.0, "right", p, wall=wall)
    ff = p.forefoot_from * 250.0
    assert plain.bounds[2] == pytest.approx(ff, abs=1.0)
    assert on.geom_type == "Polygon" and on.bounds[2] == pytest.approx(0.66 * 250.0, abs=1.0)
    assert on.contains(shapely.Point(0.64 * 250.0, 45.0))          # the wall past the ball's start
    assert not on.contains(shapely.Point(0.64 * 250.0, 20.0))      # not the ball beside it, inside the outline
    assert on.contains(shapely.Point(0.50 * 250.0, 20.0))          # the inner midfoot, as before


def test_no_firm_zone_when_asked_for_one_infill_and_the_sheet_says_which(made, tmp_path):
    walled, _, _ = made
    plain = insole.from_scan(synth.curved_foot("right", leg=False), "right",
                             insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0, firm_infill_pct=0))
    assert plain.report["firm_zone"] is None
    assert "Uniform: one infill" in insole.summary_html(plain, "test", synthetic=True)
    sheet = insole.summary_html(walled, "test", synthetic=True)
    assert "Firm arch zone" in sheet and "100% infill" in sheet
    files = insole.write_outputs(walled, tmp_path, "right-insole", "test", synthetic=True)
    assert "Firm arch zone" in Path(files["notes"]).read_text()
    assert "footscan:firm_zone" in insole.read_3mf(files["threemf"])["metadata"]


def test_a_firm_zone_no_firmer_than_the_print_round_it_is_refused():
    """The zone is above the Bambu project's own infill or not at all: at or below it, it would be a soft zone the
    sheet calls firm."""
    assert insole.FIRM_ABOVE_PCT == int(bambu.TPU_INSOLE_PROCESS["sparse_infill_density"].rstrip("%"))
    for pct in (insole.FIRM_ABOVE_PCT, 10, 101):
        with pytest.raises(insole.InsoleError, match="firm_infill_pct"):
            insole.from_scan(synth.curved_foot("right", leg=False), "right",
                             insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0, firm_infill_pct=pct))


def test_the_insole_3mf_declares_the_prefix_of_its_firm_zone_note_and_the_sheet_says_where_it_applies(made, tmp_path):
    """A 3MF metadata name with a prefix needs that prefix declared on the model (3MF core spec); a file without the
    note is as before. The sheet says the zone is only in the Bambu project, so a plain-file print isn't signed off
    as firm."""
    walled, _, _ = made
    files = insole.write_outputs(walled, tmp_path, "right-insole", "test", synthetic=True)
    with zipfile.ZipFile(files["threemf"]) as z:
        model = z.read("3D/3dmodel.model").decode()
    assert f'xmlns:footscan="{insole.FOOTSCAN_3MF_NS}"' in model and 'name="footscan:firm_zone"' in model
    ET.fromstring(model)
    plain = tmp_path / "plain.3mf"
    insole.write_3mf(walled.mesh, plain, title="t", notes="n")
    with zipfile.ZipFile(plain) as z:
        assert "xmlns:footscan" not in z.read("3D/3dmodel.model").decode()
    sheet = insole.summary_html(walled, "test", synthetic=True)
    assert "Only the Bambu project made by python -m footscan.bambu carries it" in sheet
    assert "inner heel cup rim" in sheet
    assert "one uniform stiffness" not in sheet           # the sheet doesn't say both
    plain = insole.from_scan(synth.curved_foot("right", leg=False), "right",
                             insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0, firm_infill_pct=0))
    assert "one uniform stiffness" in insole.summary_html(plain, "test", synthetic=True)


@pytest.fixture(scope="module")
def curled():
    """The curved foot with its outer midfoot border curled up 6 mm at the edge, as a foot scanned sole up, unloaded,
    holds it; designed, following the outer side (the default) and not."""
    foot = synth.curved_foot("right", leg=False, outer_curl=6.0)
    follows = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0))
    cut = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0,
                                                              contact_outer=False))
    return follows, cut


def _curl_gap(ins):
    """Gap (mm) between the scanned sole and the top over the curled outer border of the midfoot, inside the outline
    and away from its rounded edge."""
    S = ins.surface
    x0, x1 = ins.report["base_taper_x_mm"]
    X = np.broadcast_to(S["xs"][None, :], S["fill"].shape)
    Y = np.broadcast_to(S["ys"][:, None], S["fill"].shape)
    s = (X - x0) / (x1 - x0)
    in_out = shapely.contains_xy(S["outline"], X, Y)
    d = shapely.distance(S["outline"].exterior, shapely.points(X, Y))
    zone = (S["seen_sole"] & in_out & (d > 3.0) & (Y < np.median(Y[S["under_foot"]])) & (s > 0.3) & (s < 0.55)
            & (S["sole"] > 1.5))
    assert zone.sum() > 200
    return (S["sole"] - np.nan_to_num(S["rise"]))[zone]


def test_the_designed_top_follows_the_outer_border_of_the_midfoot_as_the_first_print_did(curled):
    """The owner's first print (foot outline, scan top) followed the foot across its whole width; the designed top
    cut the outer midfoot down (3.5 mm under the foot on average there: right sole-up scan
    LIDAR_nwb_relaxed_R_20261027-151404-2349, 280 mm, standard, 4 Dec 2026) and he found it flat. It now
    follows the outer side too, never above the sole."""
    follows, cut = curled
    g, g_cut = _curl_gap(follows), _curl_gap(cut)
    assert g_cut.mean() > 2.0                       # cut down: the curl left hanging
    assert g.mean() < 1.0 and g.max() < 2.0         # followed, to within the relief and the smoothing
    assert g.min() >= 0.0                            # under the foot, never pushing into it
    assert follows.report["length_mm"] == cut.report["length_mm"]
    assert follows.report["bottom_width_mm"] == cut.report["bottom_width_mm"]   # the outline is the same


def test_the_arch_support_reported_is_on_the_inner_half_even_where_the_outer_edge_stands_higher():
    import shapely as sh

    outline = sh.box(0, -40, 200, 40)
    xs, ys = np.arange(0, 200, 1.0), np.arange(-40, 40, 1.0)
    X, Y = np.meshgrid(xs, ys)
    printed = np.where(Y < -30, 14.0, np.where(Y > 10, 9.0, 1.0))   # the outer border (-y, right foot) higher
    on = np.ones(X.shape, bool)
    a = insole.arch_support(printed, on, X, Y, 60.0, 150.0, 0.0, 200.0, outline, "right")
    assert a["side"] == "inner" and a["max_mm"] == 9.0
    a = insole.arch_support(printed, on, X, Y, 60.0, 150.0, 0.0, 200.0, outline, "left")   # inner is -y
    assert a["side"] == "inner" and a["max_mm"] == 14.0


def test_no_trough_where_the_outer_contact_meets_the_inner_across_the_middle():
    """Across the middle (a quarter of the way out from the middle line, both totals weighed about half) the two are
    added, not the larger taken: on a SYNTHETIC foot whose sole stands raised right across its outer half, the larger
    of the two left the top 0.86 mm under the sole on average there (up to 1.66), the sum 0.35 (up to 0.43)."""
    ins = insole.from_scan(synth.curved_foot("right", leg=False, outer_curl=10.0, curl_width=90.0), "right",
                           insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0))
    S = ins.surface
    x0, x1 = ins.report["base_taper_x_mm"]
    X = np.broadcast_to(S["xs"][None, :], S["fill"].shape)
    Y = np.broadcast_to(S["ys"][:, None], S["fill"].shape)
    s = (X - x0) / (x1 - x0)
    in_out = shapely.contains_xy(S["outline"], X, Y)
    v = insole._across(in_out, Y, "right")
    zone = S["seen_sole"] & in_out & (s > 0.3) & (s < 0.5) & (v > -0.35) & (v < -0.05)
    assert zone.sum() > 500 and S["sole"][zone].mean() > 2.0      # raised there
    gap = (S["sole"] - np.nan_to_num(S["rise"]))[zone]
    assert gap.mean() < 0.5 and gap.max() < 0.8 and gap.min() >= 0.0


def test_the_sheet_says_the_outer_side_is_followed_and_how_high_it_stands(curled):
    """A sheet a clinician signs describes the shape printed: with the outer side followed it says so, with its
    highest point past the heel cup, and asks for the outer border to be checked; without, it reads as before."""
    follows, cut = curled
    o = follows.report["outer_side"]
    assert o is not None and o["off_table_mm"] > follows.params.base_mm
    x0, x1 = follows.report["base_taper_x_mm"]
    L = x1 - x0
    assert insole.DESIGN_CUP_TO[1] * L <= o["at_mm"] <= follows.params.forefoot_full_at * L   # past the cup, by the ball
    S = follows.surface
    mid = np.median(S["ys"][np.any(S["under_foot"], axis=1)])
    assert o["y_mm"] < mid - 10.0                    # on the outer side (-y for a right foot), not by the middle
    assert cut.report["outer_side"] is None
    sheet = insole.summary_html(follows, "test", synthetic=True)
    assert "The outer side is followed too" in sheet and f"{o['off_table_mm']:g} mm off the table" in sheet
    assert "check the outer border of the midfoot for pressure marks" in sheet
    plain = insole.summary_html(cut, "test", synthetic=True)
    assert "under the inner side of the midfoot it follows the scanned sole itself" in plain


def test_the_edge_row_measures_the_outer_side_from_where_the_heel_cup_ends(curled):
    """With the outer side followed, the outer edge stands tall just past the heel cup's outer side (DESIGN_CUP_TO),
    before the heel zone's end the inner side is measured from: the sheet's tallest edge takes that in, and says
    where each side was measured from; without the outer side it's measured as before, from one place."""
    follows, cut = curled
    x0, x1 = follows.report["base_taper_x_mm"]
    L = x1 - x0
    e = follows.report["edge_beyond_heel"]
    # from the back of the heel, as the sheet's other rows (the arch wall's, the firm zone's), not the bed's x
    assert e["from_mm"]["outer"] == pytest.approx(insole.DESIGN_CUP_TO[1] * L, abs=0.1)
    assert e["from_mm"]["inner"] == pytest.approx((follows.params.heel_zone + 0.15) * L, abs=0.1)
    assert e["at_mm"] == pytest.approx(e["x"] - x0, abs=0.1)
    # the outer edge's tallest point between the two starts, read off the solid itself
    S = follows.surface
    V = np.asarray(follows.mesh.vertices)
    on = shapely.distance(S["outline"].exterior, shapely.points(V[:, :2])) < 0.05
    outer = V[:, 1] < np.median(S["ys"][np.any(S["under_foot"], axis=1)])   # -y: the outer side of a right foot
    between = V[on & outer & (V[:, 0] >= x0 + e["from_mm"]["outer"]) & (V[:, 0] < x0 + e["from_mm"]["inner"])]
    assert len(between) and e["max_mm"] >= round(float(between[:, 2].max()), 1)
    assert e["side"] == "outer" and e["at_mm"] < e["from_mm"]["inner"]
    row = insole.edge_row(follows.report, follows.params)
    assert "on the outer side, where the heel cup ends sooner" in row
    assert f"{e['at_mm']:.0f} mm from the back of the heel" in row
    c = cut.report["edge_beyond_heel"]
    assert c["from_mm"]["outer"] == c["from_mm"]["inner"]
    assert "on the outer side, where" not in insole.edge_row(cut.report, cut.params)


def test_the_outer_edge_is_rounded_and_bevelled_from_where_the_heel_cup_ends_and_the_inner_edge_is_as_before(curled):
    """The designed heel cup's outer side is gone by DESIGN_CUP_TO (24% of the length), and the outer edge's rounding
    and bevel start there: between 24% and the heel zone's end (30%) the outer edge stood square and full-based, as
    tall as the followed top beside it. Against the same insole with a square, unbevelled edge it now stands lower
    there; the inner edge (its cup reaches on to DESIGN_CUP_TO_INNER) and the heel behind 24% are unchanged."""
    follows, _ = curled
    square = insole.from_scan(synth.curved_foot("right", leg=False, outer_curl=6.0), "right",
                              insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0, edge_roll_mm=0.0,
                                                  edge_mm=3.0))   # edge_mm = base_mm: no bevel
    x0, x1 = follows.report["base_taper_x_mm"]
    L = x1 - x0
    S = follows.surface
    V = np.asarray(follows.mesh.vertices)
    E = V[shapely.distance(S["outline"].exterior, shapely.points(V[:, :2])) < 0.05]
    mid = np.median(S["ys"][np.any(S["under_foot"], axis=1)])
    E = E[E[:, 2] > 0.5]                      # the edge's top, not its bottom on the bed
    P = E[:, :2] + np.c_[np.zeros(len(E)), np.sign(mid - E[:, 1]) * 0.3]   # just inside the edge

    def tops(ins, P):
        hit, idx, _ = ins.mesh.ray.intersects_location(np.c_[P, np.full(len(P), 100.0)],
                                                       np.tile([0, 0, -1.0], (len(P), 1)), multiple_hits=False)
        z = np.full(len(P), np.nan)
        z[idx] = hit[:, 2]
        return z

    lower = tops(square, P) - tops(follows, P)   # how much the rounding and bevel took off, at the edge
    s = (E[:, 0] - x0) / L
    outer = E[:, 1] < mid
    between = (s > insole.DESIGN_CUP_TO[1] + 0.02) & (s < follows.params.heel_zone)
    assert (outer & between).sum() >= 5 and (~outer & between).sum() >= 5
    # SYNTHETIC curved foot, outer border curled 6 mm, 275 mm: square and unbevelled there before
    assert np.nanmin(lower[outer & between]) > 0.3 and np.nanmax(lower[outer & between]) > 1.0
    assert np.nanmax(np.abs(lower[~outer & between])) < 0.05             # the inner edge is as before
    behind = s < insole.DESIGN_CUP_TO[1] - 0.01
    assert behind.sum() > 10 and np.nanmax(np.abs(lower[behind])) < 0.05  # and the heel cup's rim
    assert follows.report["heel_cup_rim_mm"] == square.report["heel_cup_rim_mm"]
    # the sheet says where the rounding starts on each side, rather than "rounded beyond the heel" alone
    row = insole.edge_row(follows.report, follows.params)
    assert (f"fade in over {0.15 * L:.0f} mm, starting {insole.DESIGN_CUP_TO[1] * L:.0f} mm from the back of the heel "
            f"on the outer side, just past the heel cup's outer side, and {follows.params.heel_zone * L:.0f} mm on the "
            "inner side"
            in row)


def test_the_edge_row_says_where_the_bevel_starts_on_a_designed_top_with_a_square_edge():
    """build() moves the outer bevel's start to where the heel cup ends whenever the top is designed, rounded or not:
    with no rounding (edge_roll_mm 0) the sheet still says where the bevel starts on each side. An edge that is
    neither rounded nor thinned (edge_mm = base_mm) has nothing starting there, and the sheet says nothing of it."""
    L = 250.0
    r = dict(base_taper_x_mm=[10.0, 10.0 + L])
    row = insole.edge_row(r, insole.InsoleParams(surface="designed", arch_wall=True, edge_roll_mm=0.0))
    assert row.startswith("square (not rounded); the edge's bevel fades in over")
    assert (f"over {0.15 * L:.0f} mm, starting {insole.DESIGN_CUP_TO[1] * L:.0f} mm from the back of the heel on the "
            f"outer side" in row and f"and {0.30 * L:.0f} mm on the inner side" in row)
    rounded = insole.edge_row(r, insole.InsoleParams(surface="designed"))
    assert "(the rounding and the edge's bevel fade in over" in rounded
    plain = insole.edge_row(r, insole.InsoleParams(surface="designed", arch_wall=True, edge_roll_mm=0.0, edge_mm=3.0))
    assert plain == "square (not rounded)"


def test_the_edge_row_says_nothing_of_a_bevel_when_the_base_has_tapered_to_the_edge_by_where_the_fade_starts():
    """build() bevels the edge down from the base as it tapers toward the toes (base_full), not from base_mm: a base
    that has already thinned to edge_mm by where the fade starts (24% on the outer side) has no bevel past the heel,
    and the sheet says nothing of one. Still thicker than the edge there, it is bevelled, and the sheet says so."""
    L = 250.0
    r = dict(base_taper_x_mm=[10.0, 10.0 + L])
    tapered = dict(surface="designed", edge_roll_mm=0.0, base_mm=3.0, toe_base_mm=2.0, edge_mm=2.8)
    # tapering from the heel: 2.76 mm at 24%, below the 2.8 mm edge
    assert insole.edge_row(r, insole.InsoleParams(**tapered, taper_from=0.0)) == "square (not rounded)"
    # tapering from 20%: 2.95 mm at 24%, so the edge thins a little past there
    assert "; the edge's bevel fades in over" in insole.edge_row(r, insole.InsoleParams(**tapered, taper_from=0.2))


def test_a_mirrored_insole_puts_its_raised_outer_side_on_its_own_outer_side(curled):
    """A left insole mirrored from a right one (insole.mirrored): the outer side's highest point is reported on the
    left insole's outer side (+y), the mirror of the right's, at the same height and distance from the heel."""
    follows, _ = curled
    o = follows.report["outer_side"]
    m = insole.mirrored(follows).report["outer_side"]
    assert m["y_mm"] == -o["y_mm"] and m["y_mm"] > 0
    assert m["off_table_mm"] == o["off_table_mm"] and m["at_mm"] == o["at_mm"]


@pytest.fixture(scope="module")
def ball_curled():
    """The curved foot with the ball's sides rounded up 6 mm at the edge, its middle on the floor, as an unloaded
    forefoot is scanned; designed, following the ball's sides (the default) and flat from the ball on (before)."""
    foot = synth.curved_foot("right", leg=False, ball_curl=6.0)
    follows = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0))
    flat = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0,
                                                               forefoot_sides_mm=None))
    return follows, flat


def _ball(ins):
    """The ball's sides (inside the outline, 2-12 mm in from its edge, where the scanned sole is 2 mm or more off the
    floor) and its middle (the scanned sole within 0.3 mm of the floor), 68-76% of the foot's length; and the gap,
    sole less top, on the grid."""
    S = ins.surface
    x0, x1 = ins.report["base_taper_x_mm"]
    X = np.broadcast_to(S["xs"][None, :], S["fill"].shape)
    Y = np.broadcast_to(S["ys"][:, None], S["fill"].shape)
    s = (X - x0) / (x1 - x0)
    in_out = shapely.contains_xy(S["outline"], X, Y)
    d = shapely.distance(S["outline"].exterior, shapely.points(X, Y))
    zone = S["seen_sole"] & in_out & (s > 0.68) & (s < 0.76)
    sides = zone & (d > 2.0) & (d < 12.0) & (S["sole"] > 2.0)
    middle = zone & (S["sole"] < 0.3)
    assert sides.sum() > 50 and middle.sum() > 200
    return sides, middle, S["sole"] - np.nan_to_num(S["rise"])


def test_the_designed_top_follows_the_balls_sides_up_and_leaves_its_middle_at_the_base(ball_curled):
    """Under the ball the designed top comes up the ball's sides where the unloaded sole rounds up off the floor
    (within the relief and a little more of it), not flat under them as before; the middle of the ball, on the
    floor, stays at the base, and the top is never above the scanned sole there."""
    follows, flat = ball_curled
    sides, middle, gap = _ball(follows)
    _, _, gap_flat = _ball(flat)
    assert np.median(gap_flat[sides]) > 3.0                      # flat: well under the ball's sides
    # followed under the scan's own ceiling, as total contact under the arch is (under the lower envelope, as until
    # code review on 9 Dec 2026, they stood a median 1.5 mm under the sole here)
    assert np.median(gap[sides]) < 1.0
    assert np.abs(np.nan_to_num(follows.surface["rise"])[middle]).max() < 0.3   # the middle at the base
    assert gap[sides | middle].min() > -0.5                      # never above the scanned sole
    # nothing behind the ball changes, but for the arch wall's rim at the inner edge: the raised sides past 62% leave
    # the wall thick enough to go on a little further there (it is measured against the top as capped), and its
    # reach is smoothed along the foot, so its rounded rim moves a little just behind 62% too
    S = follows.surface
    x0, x1 = follows.report["base_taper_x_mm"]
    X = np.broadcast_to(S["xs"][None, :], S["rise"].shape)
    Y = np.broadcast_to(S["ys"][:, None], S["rise"].shape)
    behind = (X < x0 + follows.params.forefoot_from * (x1 - x0)) & shapely.contains_xy(S["outline"], X, Y) & (
        shapely.distance(S["outline"].exterior, shapely.points(X, Y)) > 4.0)
    assert np.array_equal(np.nan_to_num(S["rise"])[behind], np.nan_to_num(flat.surface["rise"])[behind])
    assert follows.report["arch_wall"]["from_mm"] == flat.report["arch_wall"]["from_mm"]


def test_the_balls_sides_stand_no_higher_than_their_cap():
    """forefoot_sides_mm caps how high the ball's sides stand above the base, however far up the scan rounds, from
    where the cap is whole (forefoot_full_at; before it, it is blended in as the midfoot's contact goes out)."""
    foot = synth.curved_foot("right", leg=False, ball_curl=12.0)
    ins = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0,
                                                              forefoot_sides_mm=4.0))
    S = ins.surface
    x0, x1 = ins.report["base_taper_x_mm"]
    X = np.broadcast_to(S["xs"][None, :], S["fill"].shape)
    s = (X - x0) / (x1 - x0)
    ball = shapely.contains_xy(S["outline"], X, np.broadcast_to(S["ys"][:, None], X.shape)) & (s >= 0.72) & (s <= 0.9)
    rise = np.nan_to_num(S["rise"])[ball]
    assert 3.5 < rise.max() <= 4.0 + 1e-6      # up to the cap, and no higher
    assert ins.report["forefoot_sides"]["cap_mm"] == 4.0


def test_the_sheet_says_how_high_the_balls_sides_stand_and_where_to_check(ball_curled):
    """The sheet's "Under the ball" line gives the sides' height, where, and the skin check along them; flat, it
    reads as before; the break-in's skin check looks along the ball's sides."""
    follows, flat = ball_curled
    o = follows.report["forefoot_sides"]
    assert o is not None and o["above_base_mm"] > 2.0 and o["cap_mm"] == follows.params.forefoot_sides_mm
    assert flat.report["forefoot_sides"] is None
    sheet = insole.summary_html(follows, "test", synthetic=True)
    assert "the middle of the ball stays at the base; its sides are followed up as scanned" in sheet
    assert f"here up to {o['above_base_mm']:g} mm above the base" in sheet
    assert "check the sides of the ball for pressure marks" in sheet
    assert "the arch's support fades out and may stand higher" in " ".join(sheet.split())
    # the place the sheet names is a side of the ball, near the outline's edge, not its middle
    S = follows.surface
    assert shapely.distance(S["outline"].exterior, shapely.Point(o["at_mm"] + follows.report["base_taper_x_mm"][0],
                                                                  o["y_mm"])) <= insole.FOREFOOT_SIDES_EDGE_MM + 1.0
    assert "under the ball and along its sides" in " ".join(sheet.split())
    plain = insole.summary_html(flat, "test", synthetic=True)
    assert "no lip where the ball spreads standing" in plain
    m = insole.mirrored(follows).report["forefoot_sides"]
    assert m["y_mm"] == -o["y_mm"] and m["side"] == o["side"]


def test_footscan_insole_flat_ball_keeps_the_ball_flat_and_says_so_off_the_designed_top(tmp_path, capsys):
    """--flat-ball turns off following the ball's sides (forefoot_sides_mm None: no forefoot_sides in the report);
    without it the designed top follows them to the default cap. On another top it changes nothing, and says so."""
    import json

    from footscan import cli

    foot = tmp_path / "foot.stl"
    synth.curved_foot("right", leg=False, ball_curl=6.0).export(foot)
    runs = {}
    for name, extra in (("follows", []), ("flat", ["--flat-ball"])):
        out = tmp_path / name
        assert cli.main(["insole", str(foot), "--foot", "right", "-o", str(out), "--length", "275",
                         "--surface", "designed", *extra]) == 0
        runs[name] = json.loads((out / "right-insole.json").read_text())
    assert runs["follows"]["forefoot_sides"]["cap_mm"] == insole.InsoleParams().forefoot_sides_mm == 5.3
    assert runs["flat"]["forefoot_sides"] is None
    capsys.readouterr()
    assert cli.main(["insole", str(foot), "--foot", "right", "-o", str(tmp_path / "scan"), "--length", "275",
                     "--surface", "scan", "--flat-ball"]) == 0
    assert "--flat-ball changes only the designed top" in capsys.readouterr().err


def test_the_sheets_ball_line_without_a_side_to_report_gives_the_raised_cap_and_where_it_comes_back_down():
    """When no side of the ball is found to report, the sheet still says what build() capped: forefoot_sides_mm along
    the ball's sides, back down to forefoot_cap_mm by the toes (FOREFOOT_SIDES_TO), not 5.3 mm on to the toe."""
    p = insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0)
    line = insole.ball_row({}, p)
    assert f"no more than {p.forefoot_sides_mm:g} mm above the base from 72%" in line
    assert f"back down to {p.forefoot_cap_mm:g} mm by 88%" in line
    flat = insole.ball_row({}, insole.InsoleParams(surface="designed", arch_wall=True, forefoot_sides_mm=None))
    assert "no more than 3 mm above the base from 72%" in flat and "back down" not in flat


def _furthest_past_the_outline(ins):
    """How far the insole reaches past its outline, seen from above (mm): the arch wall's bump."""
    V = np.asarray(ins.mesh.vertices)
    return float(shapely.distance(ins.surface["outline"], shapely.points(V[:, 0], V[:, 1])).max())


def test_by_default_seen_from_above_the_insole_is_its_outline_with_nothing_past_its_edge(made):
    """The owner's choice of 23 Dec 2026: from the top the insole looks like the large brands' insoles, a plain outline.
    So by default there is no arch wall, and nothing of the insole stands past the outline, even over the curved foot
    whose arch reaches past its inner edge (SYNTHETIC); with the wall asked for it does."""
    walled, plain, _ = made
    assert insole.InsoleParams().arch_wall is False
    assert plain.report["arch_wall"] is None and plain.surface["footprint"].equals(plain.surface["outline"])
    assert _furthest_past_the_outline(plain) <= 0.05
    assert _furthest_past_the_outline(walled) > 3.0


def test_the_arch_walls_reach_limits_how_far_it_stands_past_the_outline(wide):
    """With the wall, arch_wall_reach_mm caps its bump seen from above: 16 by default (the curved foot's arch ends it
    first, at about 11 mm, SYNTHETIC), 8 asked for."""
    assert insole.InsoleParams().arch_wall_reach_mm == 16.0
    short = insole.from_scan(synth.curved_foot("right", leg=False), "right",
                             insole.InsoleParams(surface="designed", arch_wall=True, target_length_mm=275.0,
                                                 arch_wall_reach_mm=8.0))
    assert short.report["arch_wall"]["reach_mm"] <= 8.0
    assert _furthest_past_the_outline(short) <= 8.0 + 0.05
    assert _furthest_past_the_outline(wide) > 8.0 + 2.0
    assert wide.report["arch_fill"]["off_table_mm"] > short.report["arch_fill"]["off_table_mm"]


def test_footscan_insole_makes_no_arch_wall_unless_asked_and_arch_wall_reach_caps_it(tmp_path, capsys):
    import json

    from footscan import cli

    foot = tmp_path / "foot.stl"
    synth.curved_foot("right", leg=False).export(foot)
    walls = {}
    for name, extra in (("default", []), ("wall", ["--arch-wall"]), ("short", ["--arch-wall", "--arch-wall-reach", "8"]),
                        ("off", ["--no-arch-wall"])):
        out = tmp_path / name
        assert cli.main(["insole", str(foot), "--foot", "right", "-o", str(out), "--length", "275",
                         "--surface", "designed", *extra]) == 0
        walls[name] = json.loads((out / "right-insole.json").read_text())["arch_wall"]
    assert walls["default"] is None and walls["off"] is None
    assert walls["short"]["reach_mm"] <= 8.0 < walls["wall"]["reach_mm"] - 2.0
    capsys.readouterr()
    for extra, said in ((["--arch-wall", "--arch-wall-reach", "0"], "leave out --arch-wall for none"),
                        (["--arch-wall-reach", "8"], "add --arch-wall")):
        assert cli.main(["insole", str(foot), "--foot", "right", "-o", str(tmp_path / "refused"), "--length", "275",
                         "--surface", "designed", *extra]) == 1
        assert said in capsys.readouterr().err
