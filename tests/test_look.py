"""How an insole looks with the foot drawn in (footscan/look.py) and the foot_contact check built on it (review.py).

SYNTHETIC feet only (tests/synth.py): the curved foot, its designed insole at 275 mm, and that insole with its
midfoot pressed flat (the "flat slab" Brandon rejected twice, docs/review-rejections.md) or pushed up into the foot.
No number here is from a person.
"""

import json

import numpy as np
import pytest
import trimesh

import synth
from footscan import cli, insole, look, pictures, review

SPEC = review.load_spec()


def _midfoot(v, lo=0.20, hi=0.65):
    x0, x1 = v[:, 0].min(), v[:, 0].max()
    return (v[:, 0] > x0 + lo * (x1 - x0)) & (v[:, 0] < x0 + hi * (x1 - x0)) & (v[:, 2] > 0.5)


def _flattened(mesh, to_mm=3.0):
    """The insole with every point of its midfoot above ``to_mm`` brought down to it: a flat slab there."""
    m = mesh.copy()
    v = m.vertices.copy()
    mid = _midfoot(v)
    v[mid, 2] = np.minimum(v[mid, 2], to_mm)
    m.vertices = v
    return m


def _raised(mesh, by_mm=3.0):
    """The insole with its midfoot's top lifted ``by_mm``: standing into the foot."""
    m = mesh.copy()
    v = m.vertices.copy()
    v[_midfoot(v) & (v[:, 2] > 3.0), 2] += by_mm
    m.vertices = v
    return m


@pytest.fixture(scope="module")
def made():
    """The curved right foot's designed insole and its sole placed as the studio's 3-D preview places it."""
    ins = insole.from_scan(synth.curved_foot("right", leg=False), "right",
                           insole.InsoleParams(surface="designed", target_length_mm=275.0))
    return ins, insole.sole_in_place(ins.sole, ins.params, ins.report)


def _zones(mesh, sole, foot="right"):
    return look.zones(look.grid(mesh, sole), foot)


def test_a_designed_insole_touches_the_scanned_sole_in_the_heel_and_both_halves_of_the_midfoot(made):
    ins, sole = made
    z = _zones(ins.mesh, sole)
    for name in SPEC["contact_zones"]:
        assert z[name]["points"] > 1000
        assert z[name]["off"] <= 0.05 and z[name]["pressing"] == 0.0
    ok, found = review.contact_check(z, SPEC)
    assert ok, found


def test_a_midfoot_pressed_flat_is_flagged_as_not_touching_the_foot(made):
    ins, sole = made
    z = _zones(_flattened(ins.mesh), sole)
    assert z["midfoot_inner"]["off"] > SPEC["contact_max_share"]
    assert z["heel"]["off"] <= 0.05   # only the midfoot was changed
    ok, found = review.contact_check(z, SPEC)
    assert not ok
    assert "NOT TOUCHING" in found and "inner midfoot" in found


def test_a_midfoot_pushed_up_into_the_foot_is_flagged_as_pressing_in(made):
    ins, sole = made
    z = _zones(_raised(ins.mesh), sole)
    assert z["midfoot_inner"]["pressing"] > SPEC["contact_max_press"]
    ok, found = review.contact_check(z, SPEC)
    assert not ok and "PRESSING INTO" in found


def test_inner_and_outer_are_the_feet_own_sides_so_a_mirrored_left_reads_the_same(made):
    ins, sole = made
    flip = np.diag([1.0, -1.0, 1.0, 1.0])
    slab = _flattened(ins.mesh)
    right = _zones(slab, sole, "right")
    left = _zones(slab.copy().apply_transform(flip), sole.copy().apply_transform(flip), "left")
    for name in ("midfoot_inner", "midfoot_outer"):
        assert left[name]["off"] == pytest.approx(right[name]["off"], abs=0.02)
    # and read as the wrong foot, the flat inner half would be called the outer one
    wrong = _zones(slab, sole, "left")
    assert wrong["midfoot_outer"]["off"] == pytest.approx(right["midfoot_inner"]["off"], abs=0.02)


def test_a_zone_with_no_foot_over_it_fails_rather_than_passing_empty(made):
    ins, _ = made
    far = trimesh.creation.box((5, 5, 1)).apply_translation((-500, 0, 0))   # a "sole" nowhere over the insole
    ok, found = review.contact_check(_zones(ins.mesh, far), SPEC)
    assert not ok and "don't line up" in found


def test_a_left_foots_arch_side_views_show_its_arch_side_too(made):
    """A left insole is the right one mirrored (y turned over): its inner-side views are the right's, mirrored."""
    ins, _ = made
    left = ins.mesh.copy().apply_transform(np.diag([1.0, -1.0, 1.0, 1.0]))
    right_views = {n: i for n, _, i in look.views(ins.mesh, "right")}
    left_views = {n: i for n, _, i in look.views(left, "left")}
    for name in ("above_inner", "inner_low", "above_outer"):
        r, l = right_views[name].min(-1) < 250, left_views[name].min(-1) < 250   # where the insole is drawn
        # the picture's size is its extent rounded up to whole pixels, so a mirror image can come out a pixel
        # bigger or smaller (the extent's last bits differ); compare them over the size they share
        assert abs(r.shape[0] - l.shape[0]) <= 1 and abs(r.shape[1] - l.shape[1]) <= 1, name
        h, w = min(r.shape[0], l.shape[0]), min(r.shape[1], l.shape[1])
        flipped, unflipped = l[:, ::-1][:h, :w], l[:h, :w]                   # mirrored first, then cropped: lined up
        r = r[:h, :w]
        assert (r == flipped).mean() > 0.98, name                             # the same outline, mirrored
        assert (r != flipped).sum() < (r != unflipped).sum() / 3, name        # and not the other side's


def test_the_not_touching_limit_is_the_one_asked_for(made):
    ins, sole = made
    g = look.grid(_flattened(ins.mesh), sole)
    strict, usual = look.zones(g, "right", gap_mm=1.5), look.zones(g, "right")
    assert strict["midfoot_inner"]["off"] > usual["midfoot_inner"]["off"] + 0.05
    loose = dict(SPEC, contact_gap_mm=1.5)
    ok, found = review.contact_check(strict, loose)
    assert not ok and "more than 1.5 mm under" in found


def test_zones_are_shares_of_the_foots_length_so_a_longer_outline_doesnt_move_them():
    """The same foot on a 300 mm outline: the shape under the foot is the same, so its zones read the same when
    they are cut along the foot (report base_taper_x_mm), not along the longer insole. Both with the arch wall, so
    the inner midfoot's sole is over the insole out to the foot's edge on both: without it the zone ends at the
    outline's inner edge, and the longer outline, a little wider too, takes in more of it (since 23 Dec 2026, when
    the wall went off by default, 3313 points against 3506 on the curved foot, SYNTHETIC)."""
    foot = synth.curved_foot("right", leg=False)
    ins = insole.from_scan(foot, "right", insole.InsoleParams(surface="designed", target_length_mm=275.0,
                                                              arch_wall=True))
    sole = insole.sole_in_place(ins.sole, ins.params, ins.report)
    long = insole.from_scan(foot, "right",
                            insole.InsoleParams(surface="designed", target_length_mm=300.0, arch_wall=True))
    long_sole = insole.sole_in_place(long.sole, long.params, long.report)
    assert long.report["base_taper_x_mm"] == ins.report["base_taper_x_mm"]
    a = look.zones(look.grid(ins.mesh, sole), "right", along=ins.report["base_taper_x_mm"])
    b = look.zones(look.grid(long.mesh, long_sole), "right", along=long.report["base_taper_x_mm"])
    for name in ("heel", "midfoot_inner", "midfoot_outer"):
        assert abs(a[name]["points"] - b[name]["points"]) <= 0.05 * a[name]["points"], name
    c = look.zones(look.grid(long.mesh, long_sole), "right")   # cut along the 300 mm insole instead: they move
    assert abs(c["midfoot_outer"]["points"] - a["midfoot_outer"]["points"]) > 0.05 * a["midfoot_outer"]["points"]


def test_a_held_zone_with_too_little_sole_over_it_is_not_a_pass_unless_the_foot_stood_on_the_floor(made):
    ins, sole = made
    z = _zones(ins.mesh, sole)
    z["heel"] = dict(points=look.MIN_ZONE_POINTS - 1)
    ok, found = review.contact_check(z, SPEC)
    assert not ok and "NOT CHECKED" in found and "heel" in found
    ok, found = review.contact_check(z, SPEC, standing=True)
    assert ok and "stood on the floor" in found
    assert review.contact_check(None, SPEC, why_not="no sole saved")[0] is False


def _count(img, rgb, tol=10):
    return int((np.abs(img.astype(int) - np.array(rgb)).max(-1) <= tol).sum())


def test_the_contact_map_is_green_where_it_touches_and_red_or_orange_over_a_flat_midfoot(made):
    ins, sole = made
    good = look.contact_map(look.grid(ins.mesh, sole), "right")
    slab = look.contact_map(look.grid(_flattened(ins.mesh), sole), "right")
    green, orange, red = look.GAP_COLOURS[1][1], look.GAP_COLOURS[3][1], look.GAP_COLOURS[4][1]
    assert _count(good, green) > 20 * (_count(good, orange) + _count(good, red))
    # the good one's few orange and red pixels are its rim, where the foot curves up its sides
    assert _count(slab, orange) + _count(slab, red) > 4 * (_count(good, orange) + _count(good, red) + 1)


def test_every_picture_is_drawn_and_the_cuts_show_the_sole_line_over_the_insole(made):
    ins, sole = made
    seen = look.look(ins.mesh, "right", sole)
    pics = seen["pictures"]
    assert set(pics) == {f"view-{n}" for n, _, _ in look.VIEWS} | {"contact", "sections", "arch"}
    for name, img in pics.items():
        assert img.ndim == 3 and img.shape[2] == 3 and (img < 250).any(), name
    insole_rgb = tuple((look.INSOLE_RGB * 255).astype(int))
    for name in ("sections", "arch"):
        assert _count(pics[name], look.SOLE_RGB) > 100 and _count(pics[name], insole_rgb, 2) > 1000
    assert [c["share"] for c in seen["cuts"]] == list(look.SECTION_SHARES)
    assert set(seen["zones"]) == {name for name, *_ in look.ZONES}


def test_without_a_sole_the_pictures_are_of_the_insole_alone_and_nothing_is_measured(made):
    ins, _ = made
    seen = look.look(ins.mesh, "right", None)
    assert "zones" not in seen and "contact" not in seen["pictures"] and "sections" in seen["pictures"]


def test_the_pink_gap_shows_in_the_cuts_of_a_flat_midfoot_and_the_reference_outline_is_drawn(made):
    ins, sole = made
    pink = (245, 190, 180)
    good, _ = look.sections(ins.mesh, sole)
    slab, _ = look.sections(_flattened(ins.mesh), sole)
    with_ref, _ = look.sections(_flattened(ins.mesh), sole, reference=ins.mesh)
    assert _count(slab, pink, 2) > 5 * (_count(good, pink, 2) + 50)
    assert _count(with_ref, look.REF_RGB, 2) > _count(slab, look.REF_RGB, 2) + 200


def test_height_lines_crowd_on_a_slope_and_a_flat_top_has_none():
    flat = trimesh.creation.box((200.0, 80.0, 6.0)).apply_translation((100.0, 0.0, 3.0))
    wedge = flat.copy()
    v = wedge.vertices.copy()
    v[v[:, 2] > 1.0, 2] = 6.0 + 14.0 * (v[v[:, 2] > 1.0, 0] / 200.0)   # the top rises from 6 to 20 mm along it
    wedge.vertices = v
    line = tuple((look.LINE_RGB * 255).astype(int))

    def lines_on_top(mesh):
        img = dict((n, i) for n, _, i in look.views(mesh, "right"))["above_inner"]
        return _count(img, line, 40)

    # the flat box's only lines are on its sides (1, 3, 5 mm); the wedge's top crosses 7 of them more
    assert lines_on_top(wedge) > lines_on_top(flat) + 500


def test_shaded_view_with_every_point_its_plain_colour_draws_the_plain_picture():
    m = trimesh.creation.icosphere(subdivisions=3, radius=20.0)
    P, N = pictures.surface_points(m, per_mm2=4.0)
    t, r = np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0])
    plain = pictures.shaded_view(P, N, t, r, 0.5, colour=(0.8, 0.5, 0.3))
    painted = pictures.shaded_view(P, N, t, r, 0.5, colour=(0.8, 0.5, 0.3), colours=np.tile([0.8, 0.5, 0.3], (len(P), 1)))
    assert np.abs(plain.astype(int) - painted.astype(int)).max() <= 1


def test_footscan_look_writes_the_page_and_fails_on_a_flat_slab(made, tmp_path, capsys):
    ins, _ = made
    insole.write_outputs(ins, tmp_path, "right-insole", "SYNTHETIC curved foot", synthetic=True)
    stl = tmp_path / "right-insole.stl"
    assert cli.main(["look", str(stl)]) == 0
    out = tmp_path / "right-insole-look"
    page = (out / "look.html").read_text(encoding="utf-8")
    assert "SYNTHETIC" in page and "contact.png" in page and "NOT A MEDICAL DEVICE" in page
    assert json.loads((out / "look.json").read_text())["checks"][0]["ok"] is True
    for name in ("contact", "sections", "arch", "view-heel"):
        assert (out / f"{name}.png").is_file()
    _flattened(ins.mesh).export(tmp_path / "flat.stl")
    code = cli.main(["look", str(tmp_path / "flat.stl"), "--sole", str(tmp_path / "right-insole-preview-sole.bin"),
                     "--foot", "right", "--reference", str(stl)])
    assert code == 1
    assert "foot_contact: FLAG" in capsys.readouterr().out


def test_a_sole_seen_too_little_everywhere_is_reported_as_not_measured_not_as_misplaced(made):
    ins, sole = made
    z = {name: dict(points=look.MIN_ZONE_POINTS // 2) for name, *_ in look.ZONES}
    ok, found = review.contact_check(z, SPEC)
    assert not ok and found.startswith("not measured") and "don't line up" not in found


def test_footscan_look_on_a_damaged_sole_file_draws_the_insole_alone_and_fails_as_not_measured(made, tmp_path, capsys):
    ins, _ = made
    insole.write_outputs(ins, tmp_path, "right-insole", "SYNTHETIC curved foot", synthetic=True)
    (tmp_path / "right-insole-preview-sole.bin").write_bytes(b"damaged")
    assert cli.main(["look", str(tmp_path / "right-insole.stl")]) == 1
    out = capsys.readouterr().out
    assert "couldn't be read" in out and "foot_contact: FLAG" in out
    assert (tmp_path / "right-insole-look" / "sections.png").is_file()


def _sides_curving_up(sole, by_mm=4.0):
    """The sole with its forefoot's sides (60-85% of its length, the outer 12 mm each side) curving up ``by_mm`` more
    toward the edge, as scan 2349's do (its 6 Dec insole sits a median 6.8 mm under the ball's edge)."""
    s = sole.copy()
    v = s.vertices.copy()
    x0, x1 = v[:, 0].min(), v[:, 0].max()
    fore = (v[:, 0] > x0 + 0.60 * (x1 - x0)) & (v[:, 0] < x0 + 0.85 * (x1 - x0))
    for k in np.unique(np.round(v[fore, 0])):
        row = fore & (np.round(v[:, 0]) == k)
        lo, hi = v[row, 1].min(), v[row, 1].max()
        in_from = np.minimum(v[row, 1] - lo, hi - v[row, 1])
        v[np.flatnonzero(row), 2] += by_mm * np.clip(1.0 - in_from / 12.0, 0.0, 1.0)
    s.vertices = v
    return s


def test_a_forefoot_flat_under_a_foot_that_curves_up_its_sides_is_flagged_at_the_balls_edge(made):
    ins, sole = made
    assert _zones(ins.mesh, sole)["ball"]["edge"]["off"] <= SPEC["contact_edge_max_share"]
    z = _zones(ins.mesh, _sides_curving_up(sole))
    assert z["ball"]["edge"]["off"] > SPEC["contact_edge_max_share"]
    ok, found = review.contact_check(z, SPEC)
    assert not ok
    assert "FLAT UNDER THE FOOT'S SIDES at the ball" in found and "NOT TOUCHING" not in found


def test_a_top_that_follows_the_forefoots_sides_meets_more_of_the_balls_edge_than_one_capped_flat(made):
    ins, sole = made                       # the designed default: the ball's sides followed up to forefoot_sides_mm
    flat = insole.from_scan(synth.curved_foot("right", leg=False), "right",
                            insole.InsoleParams(surface="designed", target_length_mm=275.0, forefoot_sides_mm=None))
    curving = _sides_curving_up(sole, by_mm=4.0)
    assert (_zones(ins.mesh, curving)["ball"]["edge"]["off"]
            < _zones(flat.mesh, curving)["ball"]["edge"]["off"])


def test_the_edge_counts_only_where_the_foot_is_over_the_insoles_outline_on_the_bed(made):
    ins, sole = made
    g = look.grid(ins.mesh, sole)
    assert g["bed"].any() and not g["bed"][~np.isfinite(g["top"])].any()
    g["bed"] = np.zeros_like(g["bed"])       # as if the whole foot stood outside the shoe's outline
    z = look.zones(g, "right")
    for v in z.values():
        assert v["edge"]["points"] == 0 and "off" not in v["edge"]
    assert z["ball"]["edge"]["outside"]       # the rim is there: the shoe's limit, reported, not failed
    ok, found = review.contact_check(z, SPEC)
    assert "at or past the insole's outline" in found and "FLAT UNDER" not in found


def test_a_hole_in_the_scanned_sole_inside_the_ball_is_not_an_edge_of_the_foot(made):
    ins, sole = made
    g = look.grid(ins.mesh, sole)
    before = look.zones(g, "right")["ball"]["edge"]
    x0, x1 = np.nanmin(np.where(np.isfinite(g["sole"]), g["X"], np.nan)), np.nanmax(np.where(np.isfinite(g["sole"]), g["X"], np.nan))
    hole = (np.abs(g["X"] - (x0 + 0.72 * (x1 - x0))) <= 2) & (np.abs(g["Y"] - np.nanmedian(g["Y"][np.isfinite(g["sole"])])) <= 2)
    assert np.isfinite(g["sole"][hole]).all()
    g["sole"] = np.where(hole, np.nan, g["sole"])
    g["gap"] = g["sole"] - g["top"]
    assert look.zones(g, "right")["ball"]["edge"] == before


def test_the_edge_inside_the_outlines_designed_bevel_is_not_judged(made):
    ins, sole = made
    g = look.grid(ins.mesh, sole)
    from scipy import ndimage
    near = g["bed"] & (ndimage.distance_transform_edt(g["bed"]) <= look.EDGE_DESIGNED_MM)
    a = look.zones(g, "right")["ball"]["edge"]
    g["gap"] = np.where(near, 50.0, g["gap"])     # the bevel's band far off the foot changes nothing
    assert look.zones(g, "right")["ball"]["edge"] == a


def test_a_ball_edge_not_measured_fails_unless_the_foot_stood_on_the_floor(made):
    ins, sole = made
    z = _zones(ins.mesh, sole)
    z["ball"]["edge"] = dict(points=10)
    ok, found = review.contact_check(z, SPEC)
    assert not ok and "ball edge not measured" in found and "NOT CHECKED" in found
    ok, found = review.contact_check(z, SPEC, standing=True)
    assert ok and "stood on the floor" in found


def test_a_hole_in_the_scan_at_the_balls_edge_is_not_judged_as_touching(made):
    ins, sole = made
    g = look.grid(ins.mesh, sole)
    before = look.zones(g, "right")["ball"]["edge"]
    from scipy import ndimage
    fp = np.isfinite(g["sole"])
    x0, x1 = np.nanmin(np.where(fp, g["X"], np.nan)), np.nanmax(np.where(fp, g["X"], np.nan))
    ball = (g["X"] > x0 + 0.64 * (x1 - x0)) & (g["X"] < x0 + 0.78 * (x1 - x0))
    d = ndimage.distance_transform_edt(fp)
    hole = ball & (d >= 2) & (d <= 4)              # sole missing 2-4 mm in from the ball's edge, still inside the foot
    g["sole"] = np.where(hole, np.nan, g["sole"])
    g["gap"] = g["sole"] - g["top"]
    after = look.zones(g, "right")["ball"]["edge"]
    assert after["points"] < before["points"]       # no sole seen there: not counted, neither as off nor as touching


def test_a_foot_wider_than_the_grid_has_its_rim_there_counted_as_at_the_outline(made):
    ins, sole = made
    g = look.grid(ins.mesh, sole)
    g["sole"][[0, -1], :] = np.where(np.isfinite(g["sole"][[0, -1], :]), g["sole"][[0, -1], :], 20.0)
    g["sole"] = np.where(np.isfinite(g["sole"]), g["sole"], 20.0)   # the foot covers the whole grid and runs past it
    g["gap"] = g["sole"] - g["top"]
    z = look.zones(g, "right")
    assert z["ball"]["edge"].get("outside") is True
    ok, found = review.contact_check(z, SPEC)
    assert "at or past the insole's outline" in found and "ball edge not measured (" not in found


def test_a_few_judged_points_beside_the_bevel_are_not_called_the_shoes_limit(made, monkeypatch):
    """A ball rim mostly in the outline's bevel band but with over a quarter of it judged (and too few judged points
    to measure) is not measured, so it fails; it must not pass as the shoe's limit."""
    from scipy import ndimage
    ins, sole = made
    g = look.grid(ins.mesh, sole)
    x0, x1 = look._span(g)
    ball = (g["X"] >= x0 + 0.62 * (x1 - x0)) & (g["X"] < x0 + 0.80 * (x1 - x0))
    fp = ndimage.binary_fill_holes(np.isfinite(g["sole"]))
    rim = ball & fp & (ndimage.distance_transform_edt(np.pad(fp, 1))[1:-1, 1:-1] <= look.EDGE_IN_MM)
    to_bed = ndimage.distance_transform_edt(np.pad(g["bed"], 1))[1:-1, 1:-1]
    for d in np.arange(4.0, 12.0, 0.25):       # widen the band left out until 25-50% of the rim is still judged
        judged, at_outline = int((rim & (to_bed > d)).sum()), int((rim & (to_bed <= d)).sum())
        if 0.25 < judged / (judged + at_outline) < 0.5:
            break
    else:
        pytest.fail("no band width leaves 25-50% of the ball's rim judged")
    monkeypatch.setattr(look, "EDGE_DESIGNED_MM", float(d))
    monkeypatch.setattr(look, "MIN_EDGE_POINTS", judged + 1)
    z = look.zones(g, "right")
    assert z["ball"]["edge"]["outside"] is False
    ok, found = review.contact_check(z, SPEC)
    assert not ok and "NOT CHECKED" in found


def test_the_packet_table_tells_an_edge_at_the_outline_from_one_not_measured():
    assert review._edge_cell(dict(edge=dict(points=0, outside=True))) == "at the outline (shoe's limit)"
    assert review._edge_cell(dict(edge=dict(points=0, outside=False))) == "not measured"
    assert review._edge_cell(dict(edge=dict(points=300, off=0.25))) == "25%"


def _ball_sides_raised_to(mesh, above_middle_mm):
    """The insole with its ball's sides (more than 12 mm from the ball's middle line) brought up to
    ``above_middle_mm`` over the ball's middle: as if the generator built the sides to that height."""
    m = mesh.copy()
    v = m.vertices.copy()
    x0, x1 = v[:, 0].min(), v[:, 0].max()
    ball = (v[:, 0] > x0 + 0.58 * (x1 - x0)) & (v[:, 0] < x0 + 0.84 * (x1 - x0)) & (v[:, 2] > 0.5)
    off_middle = np.abs(v[:, 1] - np.median(v[ball, 1]))
    middle = float(np.median(v[ball & (off_middle < 10), 2]))
    sides = ball & (off_middle > 12)
    v[sides, 2] = np.maximum(v[sides, 2], middle + above_middle_mm)
    m.vertices = v
    return m


def test_the_balls_edge_only_has_to_come_up_to_the_ceiling_asked_for(made):
    """Sides brought up to the ball's middle + 5.3 mm under edges standing 9 mm up: off without a ceiling, met with
    Brandon's 5.3 mm one."""
    ins, sole = made
    g = look.grid(_ball_sides_raised_to(ins.mesh, 5.3), _sides_curving_up(sole, by_mm=9.0))
    assert look.zones(g, "right")["ball"]["edge"]["off"] > SPEC["contact_edge_max_share"]
    held = look.zones(g, "right", edge_rise_mm=SPEC["contact_edge_rise_mm"])["ball"]["edge"]
    assert held["off"] <= SPEC["contact_edge_max_share"]
    assert SPEC["contact_edge_rise_mm"] == {"ball": 5.3}                 # Brandon's choice: the stock insole's thickness


def test_sides_held_at_the_old_3_mm_cap_still_fail_at_the_5_3_mm_ceiling(made):
    """The ceiling isn't stacked on the 3 mm gap allowance: sides capped 3 mm up (forefoot_cap_mm, the flat ball)
    under edges standing 9 mm up are 2.3 mm under the 5.3 mm ceiling, which is off."""
    ins, sole = made
    g = look.grid(_ball_sides_raised_to(ins.mesh, 3.0), _sides_curving_up(sole, by_mm=9.0))
    z = look.zones(g, "right", edge_rise_mm=SPEC["contact_edge_rise_mm"])
    assert z["ball"]["edge"]["off"] > SPEC["contact_edge_max_share"]


def test_look_passes_the_ceiling_on_to_the_zones(made, monkeypatch):
    seen = {}
    real = look.zones

    def spy(*a, **k):
        seen.update(k if "edge_rise_mm" in k else dict(edge_rise_mm=a[4] if len(a) > 4 else None))
        return real(*a, **k)

    monkeypatch.setattr(look, "zones", spy)
    ins, sole = made
    look.look(ins.mesh, "right", sole, edge_rise_mm=SPEC["contact_edge_rise_mm"])
    assert seen["edge_rise_mm"] == {"ball": 5.3}


def test_a_single_number_for_the_ceiling_applies_to_every_zone(made):
    ins, sole = made
    g = look.grid(ins.mesh, _sides_curving_up(sole, by_mm=8.0))
    one = look.zones(g, "right", edge_rise_mm=2.0)
    assert one["ball"]["edge"] == look.zones(g, "right", edge_rise_mm={"ball": 2.0})["ball"]["edge"]
    assert one["heel"]["edge"] == look.zones(g, "right", edge_rise_mm={"heel": 2.0})["heel"]["edge"]

