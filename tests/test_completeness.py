"""The whole foot must be in a sole scan: toes and heel there, not much shorter than the person's other scans.

All shapes here are SYNTHETIC (tests/synth.py). The cut ones are closed over, as Object Capture closes a part
of the foot it never saw, so nothing is torn and the older checks don't see them.
"""

import numpy as np
import pytest

import synth
from footscan.recon import completeness, foot_prep


@pytest.fixture(autouse=True)
def _free_meshes():
    """Free each test's meshes when it ends. What a preparation leaves behind is held in reference cycles, freed only
    by the cycle collector, which runs by how many objects were made, not how big they are: without this the file's
    two-piece preparations piled up to 13.6 GB (sampled) on a 15 GB Linux box (6 Dec 2026, killed in the 45th test of
    53); with it the run stayed under 1.8 GB."""
    yield
    import gc

    gc.collect()


def _measured(mesh):
    placed, info = foot_prep.prepare_sole_up(synth.sole_up_capture(mesh))
    return completeness.measure(placed), info


@pytest.mark.parametrize("foot", ["right", "left"])
@pytest.mark.parametrize("shape", ["shaped", "curved"])
def test_a_whole_foot_passes(foot, shape):
    mesh = synth.shaped_foot(foot) if shape == "shaped" else synth.curved_foot(foot)
    m, info = _measured(mesh)
    assert m["length_mm"] == pytest.approx(250.0, abs=3.0)
    assert m["toe_end"] < completeness.TOE_END_SQUARE and m["heel_end"] < completeness.HEEL_END_SQUARE
    assert completeness.problems(m) == [] and completeness.from_prep(info) == []


@pytest.mark.parametrize("foot", ["right", "left"])
@pytest.mark.parametrize("shape", ["shaped", "curved"])
def test_a_scan_without_its_toes_is_caught(foot, shape):
    """The front 50 mm gone (the toes and the end of the forefoot), the cut closed over."""
    mesh = synth.shaped_foot(foot) if shape == "shaped" else synth.curved_foot(foot)
    m, info = _measured(synth.cut_ends(mesh, x_to=200.0))
    found = completeness.problems(m)
    assert len(found) == 1 and found[0].startswith("THE TOES ARE MISSING") and "Scan again" in found[0]


@pytest.mark.parametrize("deg", [20, 35])
@pytest.mark.parametrize("shape", ["shaped", "curved"])
def test_toes_cut_off_are_still_caught_after_the_front_is_laid_flat(shape, deg):
    """The front 25 mm gone and what's left of the toes hanging up: laying them flat must not round the end off.
    (The real legs-flat scan 2190 lost its "toes missing" warning when its toes were laid flat, 29 Oct.)"""
    mesh = synth.shaped_foot("right") if shape == "shaped" else synth.curved_foot("right")
    # split after cutting (the cut's closing face is one big triangle) and before bending: see synth.bend_toes
    m, info = _measured(synth.bend_toes(synth.refined(synth.cut_ends(mesh, x_to=225.0)), deg))
    assert "toes_laid_flat" in info
    assert any(p.startswith("THE TOES ARE MISSING") for p in completeness.problems(m))


@pytest.mark.parametrize("foot", ["right", "left"])
def test_a_scan_with_the_heel_cut_off_is_caught(foot):
    """The back 30 mm of the heel gone, the cut closed over."""
    m, info = _measured(synth.cut_ends(synth.shaped_foot(foot), x_from=30.0))
    found = completeness.problems(m) + completeness.from_prep(info)
    assert any(p.startswith("THE HEEL IS CUT OFF") for p in found)
    assert not any(p.startswith("THE TOES") for p in found)


def test_a_scan_much_shorter_than_the_other_foot_is_caught_and_a_close_one_is_not():
    """The left sole-up scan 89df against the right foot's 2349 (real insole outlines, 227.0 and 246.4 mm)."""
    m = dict(length_mm=227.0)
    right = dict(foot="right", same_foot=False, capture_id="LIDAR_nwb_relaxed_R_x", length_mm=246.4)
    found = completeness.against_others(m, [right])
    assert len(found) == 1 and found[0].startswith("THIS FOOT IS 19 MM SHORTER than your right foot's scan")
    assert completeness.against_others(dict(length_mm=240.0), [right]) == []
    # longer than the other is not this scan's fault
    assert completeness.against_others(dict(length_mm=265.0), [right]) == []
    earlier = dict(right, foot="left", same_foot=True, capture_id="LIDAR_nwb_relaxed_L_y")
    assert "an earlier scan of the same foot" in completeness.against_others(m, [earlier])[0]


def test_make_insole_warns_about_missing_toes_too():
    """Scans kept from before the check (or imported some other way) still say so when an insole is made."""
    ins, _ = foot_prep.insole_from_object_capture(synth.sole_up_capture(synth.cut_ends(synth.shaped_foot("right"),
                                                                                       x_to=200.0)),
                                                  "right", kind="sole_up")
    assert any(w.startswith("THE TOES ARE MISSING") for w in ins.report["warnings"])
    whole, _ = foot_prep.insole_from_object_capture(synth.sole_up_capture(synth.shaped_foot("right")), "right",
                                                    kind="sole_up")
    assert not any("MISSING" in w or "CUT OFF" in w for w in whole.report["warnings"])


def test_a_scan_that_isnt_one_foot_is_caught_when_its_ends_look_whole():
    """The legs-flat scan 2190 caught both feet merged: its outline read 264.9 x 254.3 mm (real check, Oct 28).
    A real kept right sole scan, 2349, read 244.1 x 89.6 mm."""
    both = dict(length_mm=264.9, width_mm=254.3, toe_end=0.24, heel_end=0.28)
    found = completeness.problems(both)
    assert len(found) == 1 and found[0].startswith("THIS ISN'T ONE WHOLE FOOT: seen from above the scan is 265 x 254 mm")
    assert completeness.problems(dict(length_mm=244.1, width_mm=89.6, toe_end=0.23, heel_end=0.48)) == []
    # far too short to be an adult foot
    assert completeness.problems(dict(length_mm=150.0, width_mm=60.0, toe_end=0.3, heel_end=0.4))[0].startswith(
        "THIS ISN'T ONE WHOLE FOOT")


def test_a_forefoot_rolled_onto_one_edge_is_refused_on_arrival():
    """The insole would fill under the raised side of the ball: a wedge, which a first fit must not have.
    Over 5 mm between the two sides is refused; the 1.2 mm of the first real right sole-up scan is not."""
    assert completeness.from_prep(dict(ball_sides_above_floor_mm=dict(minus_x=0.2, plus_x=1.4))) == []
    found = completeness.from_prep(dict(ball_sides_above_floor_mm=dict(minus_x=0.0, plus_x=8.6)))
    assert len(found) == 1 and found[0].startswith("THE FOREFOOT WAS ROLLED") and "9 mm" in found[0]


def test_a_scan_torn_where_two_touching_feet_were_cut_apart_says_to_keep_the_other_foot_out():
    found = completeness.from_prep(dict(open_edges_near_floor_mm=153.0, two_feet=dict(touching=True)))
    assert len(found) == 1 and "other foot out of the box" in found[0]


def test_a_torn_scan_of_two_feet_that_were_apart_gets_the_usual_retake_advice():
    """Apart, the cut between them went through no surface: a tear is something else missing (toes, heel)."""
    found = completeness.from_prep(dict(open_edges_near_floor_mm=153.0, two_feet=dict(touching=False),
                                        two_feet_note="both feet were in the scan: the right one was kept"))
    assert len(found) == 1 and "covering the whole foot" in found[0] and "other foot" not in found[0]


def _every_refusal():
    """One line of each kind of refusal a sole scan can get on arrival, from the checks themselves (fed the
    measures and decisions that set each one off), with the code its steps should come under."""
    import inspect

    from footscan import server

    whole = dict(length_mm=250.0, width_mm=100.0, toe_end=0.3, heel_end=0.4)
    out = [
        (completeness.problems({**whole, "toe_end": 0.8})[0], "toes_missing"),
        (completeness.problems({**whole, "heel_end": 0.8})[0], "heel_cut_off"),
        (completeness.problems({**whole, "width_mm": 250.0})[0], "not_one_foot"),
        (completeness.against_others(whole, [dict(foot="right", same_foot=False, capture_id="R1",
                                                  length_mm=270.0)])[0], "shorter_than_other"),
        (completeness.from_prep(dict(heel_back_above_floor_mm=40.0))[0], "heel_missing"),
        (completeness.from_prep(dict(open_edges_near_floor_mm=153.0, two_feet=dict(touching=True)))[0],
         "feet_touching"),
        (completeness.from_prep(dict(open_edges_near_floor_mm=153.0))[0], "torn"),
        (completeness.from_prep(dict(ball_sides_above_floor_mm=dict(minus_x=0.0, plus_x=8.6)))[0],
         "forefoot_rolled"),
    ]
    # two come from elsewhere as text: the preparation's too-steep toes, and a preparation that failed outright
    assert 'info["toes_warning"] = (f"THE FRONT OF THE FOOT RISES' in inspect.getsource(foot_prep)
    out.append((completeness.from_prep(dict(toes_warning="THE FRONT OF THE FOOT RISES 70 DEGREES past the ball"))[0],
                "toes_curled"))
    assert "THE STUDIO COULDN'T FIND THE WHOLE FOOT: {e}" in inspect.getsource(server.check_completeness)
    out.append(("THE STUDIO COULDN'T FIND THE WHOLE FOOT: no floor. Scan again.", "foot_not_found"))
    return out


def test_every_refusal_comes_with_its_own_steps_for_the_next_scan():
    """The phone shows these before the retake: each kind of refusal gets its own title and steps, not the
    fallback."""
    for line, code in _every_refusal():
        advice = completeness.retake_advice(line)
        assert advice["code"] == code, line
        assert advice["title"] and advice["steps"] and all(s.endswith(".") for s in advice["steps"])
    codes = [c for _, c, _, _ in completeness.RETAKE_STEPS]
    assert len(set(codes)) == len(codes)


def test_a_rolled_forefoot_is_fixed_by_checking_the_ball_is_level_not_by_turning_one_way():
    """Which side of the ball looks higher depends on whether you look at the scan (sole down) or the foot
    (sole up), so the steps don't name a side: a book across the ball touches both sides or it doesn't."""
    line = completeness.from_prep(dict(ball_sides_above_floor_mm=dict(minus_x=0.0, plus_x=8.6)))[0]
    assert "book" in line
    steps = " ".join(completeness.retake_advice(line)["steps"])
    assert "book" in steps and "big-toe side and the little-toe side" in steps


def test_a_refusal_without_steps_of_its_own_keeps_its_own_words():
    advice = completeness.retake_advice("THE SOLE IS GREEN: it shouldn't be. Scan again in daylight.")
    assert advice == dict(code="other", title="The sole is green", steps=["Scan again in daylight."])
    assert completeness.retake_advice("odd")["steps"] == ["Scan again."]


@pytest.mark.parametrize("kind", ["sole_up", "sole_hanging"])
def test_the_preparation_version_is_one_not_used_before(kind):
    """Earlier preparations stamped these; reusing one would make what they made look current. (The 29 Oct
    string was kept through fc4982c's change to steep toes, and the 25 Nov one through 5 Dec's choice of the piece
    that looks like this foot on a scan with more than one, so each names two different preparations.)"""
    used = {"2026-10-29: toes laid flat", "2026-10-29: toes as scanned",
            "2026-10-30: toes laid flat", "2026-10-30: toes as scanned",
            "2026-10-30: toes laid flat, steep ones judged", "2026-10-30: toes laid flat, steep ones judged; one leg read alone",
            "2026-11-01: toes laid flat at up to three joints, 12 mm apart",
            "2026-11-01: toes laid flat at up to three joints, 12 mm apart; one leg read alone",
            "2026-11-01: toes as scanned", "2026-11-01: toes as scanned; one leg read alone",
            "2026-10-30: toes laid flat at up to three joints",
            "2026-10-30: toes laid flat at up to three joints; one leg read alone",
            "2026-10-30: toes as scanned; one leg read alone",
            # 25 Nov 2026, kept through 5 Dec's choice of the piece that looks like this foot (PR #71)
            "2026-11-25: rested where the sole stands, toes laid flat at up to three joints",
            "2026-11-25: rested where the sole stands, toes laid flat at up to three joints; one leg read alone",
            "2026-11-25: rested where the sole stands, toes as scanned",
            "2026-11-25: rested where the sole stands, toes as scanned; one leg read alone"}
    assert foot_prep.prep_version(kind) not in used
    assert foot_prep.prep_version("sole_up") != foot_prep.prep_version("sole_hanging")


@pytest.mark.parametrize("foot", ["right", "left"])
@pytest.mark.parametrize("shape", ["shaped", "curved"])
def test_toes_whose_tips_were_seen_are_nearly_as_thick_near_the_front_as_further_back(foot, shape):
    mesh = synth.shaped_foot(foot) if shape == "shaped" else synth.curved_foot(foot)
    m, _ = _measured(mesh)
    assert m["toe_tips"] > 0.9
    assert completeness.notes(m) == []


@pytest.mark.parametrize("shape", ["shaped", "curved"])
def test_toe_tips_the_phone_never_saw_are_noted_but_not_refused(shape):
    """The front a thin edge where the guessed top meets the sole, as in the real sole-up scans 2349 (0.25) and
    89df (0.30): noted, so Make insole says the scan reads short, but the scan isn't refused for it."""
    mesh = synth.shaped_foot("right") if shape == "shaped" else synth.curved_foot("right")
    m, info = _measured(synth.unseen_toe_tips(mesh))
    assert m["toe_tips"] < completeness.TOE_TIPS_THIN
    assert m["length_mm"] == pytest.approx(250.0, abs=3.0)  # the outline alone can't see it: the sole is all there
    found = completeness.notes(m)
    assert len(found) == 1 and found[0].startswith("the tips of the toes weren't scanned") and "ruler" in found[0]
    assert completeness.refusals(m, info) == []


def test_toes_laid_flat_keep_their_thickness_reading():
    """Toes raised 20 degrees, as a relaxed foot holds them sole up, are laid flat; the thickness near the front
    is read across the whole slice, so it doesn't change with how high the toes are."""
    m, info = _measured(synth.bend_toes(synth.refined(synth.unseen_toe_tips(synth.curved_foot("right"))), 20))
    assert "toes_laid_flat" in info
    assert m["toe_tips"] < completeness.TOE_TIPS_THIN
    whole, info = _measured(synth.bend_toes(synth.refined(synth.curved_foot("right")), 20))
    assert "toes_laid_flat" in info and whole["toe_tips"] > completeness.TOE_TIPS_THIN


def test_make_insole_says_when_the_tips_of_the_toes_werent_scanned():
    ins, _ = foot_prep.insole_from_object_capture(synth.sole_up_capture(synth.unseen_toe_tips(synth.shaped_foot("right"))),
                                                  "right", kind="sole_up")
    assert any(w.startswith("the tips of the toes weren't scanned") for w in ins.report["warnings"])


def test_measures_saved_before_the_toe_tips_reading_say_nothing_about_it():
    assert completeness.notes({"toe_end": 0.3, "heel_end": 0.4, "length_mm": 250.0, "width_mm": 100.0}) == []


def test_toe_tips_reads_long_triangles_where_they_are_not_where_their_corners_are():
    """A block 250 mm long and 20 mm thick made of a dozen triangles: no corner near either cut, but the surface
    is there. Read from corners alone it was "no thickness" (Codex, 30 Nov); cut through, it is as thick at the
    front as further back."""
    import trimesh

    block = trimesh.creation.box(extents=(90.0, 250.0, 20.0))
    block.apply_translation((0.0, 125.0, 10.0))
    assert completeness._toe_tips(block) == pytest.approx(1.0, abs=0.01)


def _two_feet_side_by_side(second: str):
    """SYNTHETIC sole-up scan of two shaped feet apart, in two pieces: a right foot and, 130 mm to its left, a
    ``second`` foot made 4% bigger, so that the biggest piece is not the right foot."""
    import trimesh

    right, other = synth.shaped_foot("right"), synth.shaped_foot(second)
    other.apply_scale(1.04)
    other.apply_translation([0, 130, 0])
    return synth.sole_up_capture(trimesh.util.concatenate([right, other]))


def test_of_two_feet_in_a_sole_up_scan_the_one_asked_for_is_kept_not_the_biggest():
    placed, info = foot_prep.prepare_sole_up(_two_feet_side_by_side("left"), foot="right")
    assert foot_prep._looks_like(placed) == "right"
    assert completeness.measure(placed)["length_mm"] == pytest.approx(250.0, abs=3.0)  # the left one is 260
    assert "pieces_note" in info and "pieces_warning" not in info and completeness.from_prep(info) == []


@pytest.mark.parametrize("second,foot", [("right", "right"), ("right", "left"), ("left", None)])
def test_two_large_pieces_with_none_clearly_this_foot_are_refused_on_arrival(second, foot):
    """Two right feet: both look like the right foot asked for (which one?), or neither looks like the left foot
    asked for and the biggest plainly is a right foot. A right and a left foot with no foot named: both are
    foot-sized, so either could be the one wanted. Each way the scan is refused, with the steps for more than one
    foot in the scan."""
    _, info = foot_prep.prepare_sole_up(_two_feet_side_by_side(second), foot=foot)
    assert info["pieces_unclear"] and "pieces_warning" in info
    refused = completeness.from_prep(info)
    assert len(refused) == 1 and completeness.retake_advice(refused[0])["code"] == "not_one_foot"


def _flat_foot():
    """SYNTHETIC very flat foot: a 25 mm slab in a foot's plan (heel, ball, toes) with no arch hollow, and a leg.
    Its arch reads level, so _looks_like can't tell which foot it is."""
    import manifold3d as m3
    import shapely
    import trimesh
    from shapely.geometry import Point

    plan = shapely.convex_hull(shapely.union_all([Point(32, 45).buffer(32, 64), Point(165, 45).buffer(50, 64),
                                                  Point(222, 45).buffer(28, 64)]))
    ring = np.asarray(shapely.geometry.polygon.orient(plan, 1.0).exterior.coords)[:-1]
    solid = m3.Manifold.extrude(m3.CrossSection([ring], m3.FillRule.Positive), 25.0)
    solid = solid + m3.Manifold.cylinder(120.0, 28.0, 28.0, 96).translate((45.0, 45.0, 20.0))
    mm = solid.to_mesh()
    return trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts), process=True)


@pytest.mark.parametrize("second", ["slab", None])
def test_a_flat_foot_beside_part_of_the_bed_is_kept_with_a_warning_not_refused(second):
    """A very flat foot reads level, so the arch can't say which piece is the foot. With part of the bed in the
    scan too, the biggest piece (the foot) is kept with a warning, as before two-feet scans were looked at: a flat
    foot is no reason to refuse."""
    import trimesh

    parts = [_flat_foot()]
    if second:
        slab = trimesh.creation.box(extents=(200, 150, 10))
        slab.apply_translation((125, 220, 5))
        parts.append(synth.refined(slab, 4.0))
    placed, info = foot_prep.prepare_sole_up(synth.sole_up_capture(trimesh.util.concatenate(parts)), foot="right")
    assert foot_prep._looks_like(placed) is None
    assert not info.get("pieces_unclear") and completeness.from_prep(info) == []
    assert ("pieces_warning" in info) == bool(second)
    assert "Don't print" not in info.get("pieces_warning", "")


@pytest.mark.parametrize("foot", ["right", None])
def test_two_flat_feet_side_by_side_are_refused_on_arrival_not_the_biggest_kept(foot):
    """Both feet of someone with very flat feet read level, so neither arch says which foot it is. Two foot-sized
    pieces (a flat foot and, 130 mm beside it, its mirror image made 4% bigger) could each be the foot wanted:
    the scan is refused, not the biggest (possibly the other foot) kept with only a warning."""
    import trimesh

    one = _flat_foot()
    other = _flat_foot()
    other.apply_transform(np.diag([1.0, -1.0, 1.0, 1.0]))  # mirrored across its length: the other foot
    other.apply_scale(1.04)
    other.apply_translation([0.0, 130.0 - other.bounds[0, 1], 0.0])
    placed, info = foot_prep.prepare_sole_up(synth.sole_up_capture(trimesh.util.concatenate([one, other])), foot=foot)
    assert foot_prep._looks_like(placed) is None
    assert info["pieces_unclear"] and "Don't print this insole" in info["pieces_warning"]
    refused = completeness.from_prep(info)
    assert len(refused) == 1 and completeness.retake_advice(refused[0])["code"] == "not_one_foot"


def test_a_flat_foot_beside_a_piece_that_reads_as_the_other_foot_is_kept_with_a_warning_not_refused():
    """SYNTHETIC: a flat slab foot made 4% bigger (its arch reads level) and, beside it, a shaped left foot (its arch
    reads left), with the right foot asked for. Both are foot-sized, but the other piece says it is the other foot,
    so the biggest is this one: kept with a warning, not refused."""
    import trimesh

    one, other = _flat_foot(), synth.shaped_foot("left")
    one.apply_scale(1.04)
    other.apply_translation([0.0, 130.0 - other.bounds[0, 1], 0.0])
    placed, info = foot_prep.prepare_sole_up(synth.sole_up_capture(trimesh.util.concatenate([one, other])),
                                             foot="right")
    assert foot_prep._looks_like(placed) is None
    assert completeness.outline_size(placed) == pytest.approx((260.0, 104.0), abs=3.0)  # the flat foot, not the 250
    assert not info.get("pieces_unclear") and completeness.from_prep(info) == []
    assert "look like a left foot" in info["pieces_warning"] and "Don't print" not in info["pieces_warning"]


def test_a_flat_foot_beside_two_pieces_that_read_as_the_other_foot_is_refused_on_arrival():
    """SYNTHETIC: the flat slab foot made 4% bigger (its arch reads level) and, beside it, two shaped left feet, with
    the right foot asked for. One person has one other foot: a second piece reading as it means something else is in
    the scan, so the biggest is not taken to be this foot; three foot-sized pieces are refused."""
    import trimesh

    one, lefts = _flat_foot(), [synth.shaped_foot("left"), synth.shaped_foot("left")]
    one.apply_scale(1.04)
    for i, other in enumerate(lefts, 1):
        other.apply_translation([0.0, 130.0 * i - other.bounds[0, 1], 0.0])
    placed, info = foot_prep.prepare_sole_up(synth.sole_up_capture(trimesh.util.concatenate([one, *lefts])),
                                             foot="right")
    assert foot_prep._looks_like(placed) is None
    assert info["pieces_unclear"] and "Don't print this insole" in info["pieces_warning"]
    refused = completeness.from_prep(info)
    assert len(refused) == 1 and completeness.retake_advice(refused[0])["code"] == "not_one_foot"


def test_a_piece_whose_outline_shapely_cant_work_with_counts_as_not_foot_sized_not_a_crash(monkeypatch):
    """SYNTHETIC right and 4% bigger left shaped feet, no foot named, with shapely failing (GEOSException, which is
    not a ValueError) on every piece's outline after the first. The preparation doesn't fail: that piece isn't
    counted as a foot, so the biggest is kept with a warning."""
    import shapely.errors

    measure, calls = completeness.outline_size, []

    def first_only(placed):
        calls.append(1)
        if len(calls) > 1:
            raise shapely.errors.GEOSException("TopologyException: side location conflict")
        return measure(placed)

    monkeypatch.setattr(completeness, "outline_size", first_only)
    _, info = foot_prep.prepare_sole_up(_two_feet_side_by_side("left"))
    assert len(calls) == 2
    assert not info.get("pieces_unclear") and "pieces_warning" in info


def test_a_piece_whose_outline_cant_be_measured_counts_as_not_foot_sized_not_a_crash(monkeypatch):
    """SYNTHETIC right and 4% bigger left shaped feet, no foot named, with every piece's outline after the first
    unmeasurable (as one with almost nothing near the floor is: insole.silhouette refuses it). The preparation
    doesn't fail: that piece isn't counted as a foot, so only one piece is foot-sized and the biggest is kept with
    a warning."""
    from footscan import insole

    measure, calls = completeness.outline_size, []

    def first_only(placed):
        calls.append(1)
        if len(calls) > 1:
            raise insole.InsoleError("almost nothing of the foot near the floor")
        return measure(placed)

    monkeypatch.setattr(completeness, "outline_size", first_only)
    _, info = foot_prep.prepare_sole_up(_two_feet_side_by_side("left"))
    assert len(calls) == 2
    assert not info.get("pieces_unclear") and "pieces_warning" in info


def test_outline_size_is_rounded_as_measure_rounds_length_and_width():
    placed, _ = foot_prep.prepare_sole_up(synth.sole_up_capture(synth.shaped_foot("right")))
    m = completeness.measure(placed)
    assert completeness.outline_size(placed) == (m["length_mm"], m["width_mm"])


def test_open_edges_crossing_the_torn_scan_height_count_for_their_part_below_it():
    """One open triangle, its corners at the floor and 80 mm up: its bottom edge (10 mm) is all below 40 mm, its two
    rising edges (80 and 80.6 mm) half below. Counting only edges wholly below would give 10 mm."""
    import trimesh

    tri = trimesh.Trimesh([[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 0.0, 80.0]], [[0, 1, 2]], process=False)
    expected = 10.0 + 40.0 + float(np.hypot(10.0, 80.0)) / 2
    assert foot_prep._open_edges_below(tri, foot_prep.OPEN_EDGE_BELOW_MM) == pytest.approx(expected)


def test_toe_tips_of_a_scan_open_across_the_toes_is_read_not_a_crash():
    """SYNTHETIC: a box open at the top, so a cut across it crosses open surface only and gives no closed loops.
    The reading falls back to the cut's points (as before loops were read) instead of failing the whole measure."""
    import trimesh

    box = synth.refined(trimesh.creation.box(extents=(90.0, 250.0, 20.0)), 4.0)
    box.apply_translation((0.0, 125.0, 10.0))
    box.update_faces(box.face_normals[:, 2] < 0.9)
    box.remove_unreferenced_vertices()
    assert completeness._toe_tips(box) == pytest.approx(1.0, abs=0.05)


def test_toe_tips_of_a_toe_whose_cut_is_open_on_both_sides_reads_its_top_with_its_sole():
    """SYNTHETIC open-sided toe: a flat sole (z = 0) whose front comes to a point at x = 0, and 20 mm above it a
    strip of guessed top from x = 5 to 15, with no sides between them. Each cut across it is two open runs, the
    sole's spanning x = 0 and the top's not: both are the toe's, so it reads as thick at the front as further back,
    not as a sole with nothing on it."""
    import trimesh

    sole = trimesh.Trimesh([[-20, 0, 0], [20, 0, 0], [20, 240, 0], [0, 255, 0], [-20, 240, 0]],
                           [[0, 1, 2], [0, 2, 4], [4, 2, 3]], process=False)
    top = trimesh.Trimesh([[5, 0, 20], [15, 0, 20], [15, 252, 20], [5, 252, 20]], [[0, 1, 2], [0, 2, 3]],
                          process=False)
    toe = trimesh.util.concatenate([synth.refined(sole, 4.0), synth.refined(top, 4.0)])
    assert completeness._toe_tips(toe) == pytest.approx(1.0, abs=0.01)


def test_toe_tips_doesnt_read_an_open_run_over_another_toe_with_the_front_most_toes_sole():
    """SYNTHETIC open-sided forefoot: a flat sole 120 mm wide (z = 0) whose front comes to a point at x = 0 (the toe
    that reaches furthest), a strip of guessed top over that toe (x -5 to 5, 20 mm up), and a separate open fragment
    over a lateral toe (x 30 to 45, 60 mm up: 40 mm above the toe's top) that the cut 30 mm back crosses and the cut
    5 mm back doesn't. 30 mm back the sole is one open run across every toe; the fragment over it is another toe's,
    not this one's, so the front reads as thick as further back, not a third of it."""
    import trimesh

    sole = trimesh.Trimesh([[-60, 0, 0], [60, 0, 0], [60, 225, 0], [0, 255, 0], [-60, 225, 0]],
                           [[0, 1, 2], [0, 2, 4], [4, 2, 3]], process=False)
    top = trimesh.Trimesh([[-5, 0, 20], [5, 0, 20], [5, 252, 20], [-5, 252, 20]], [[0, 1, 2], [0, 2, 3]],
                          process=False)
    lateral = trimesh.Trimesh([[30, 200, 60], [45, 200, 60], [45, 235, 60], [30, 235, 60]], [[0, 1, 2], [0, 2, 3]],
                              process=False)
    toe = trimesh.util.concatenate([synth.refined(m, 4.0) for m in (sole, top, lateral)])
    assert completeness._toe_tips(toe) == pytest.approx(1.0, abs=0.01)


class _Cut:
    """Stands in for a prepared foot whose cuts (``section``) are always ``path``: its points are ``vertices``."""

    def __init__(self, vertices, path):
        self.vertices, self._path = np.asarray(vertices, dtype=float), path

    def section(self, **_):
        return self._path


def test_toe_tips_reads_no_point_that_no_line_of_the_cut_uses():
    """A cut whose one loop (x 10 to 30, 20 mm thick) is beside a stray point at the front-most toe's x that no line
    uses: the stray point isn't a piece of no thickness, so the loop is read."""
    from trimesh.path import Path3D
    from trimesh.path.entities import Line

    pts = [[10, 0, 0], [30, 0, 0], [30, 0, 20], [10, 0, 20], [0, 0, 0]]
    path = Path3D(entities=[Line([0, 1, 2, 3, 0])], vertices=pts, process=False)
    assert completeness._toe_tips(_Cut([[0, 100, 0], [10, 0, 0]], path)) == pytest.approx(1.0)


def test_toe_tips_of_a_cut_with_points_and_no_lines_is_none_not_a_crash():
    from trimesh.path import Path3D

    path = Path3D(entities=[], vertices=[[0, 0, 0], [10, 0, 5]], process=False)
    assert completeness._toe_tips(_Cut([[0, 100, 0], [10, 0, 0]], path)) is None


def test_toe_tips_reads_only_the_piece_in_line_with_the_front_most_toe():
    """SYNTHETIC: a 20 mm thick block (the foot) and beside it a separate 60 mm tall block that stops 20 mm short of
    it (another foot, or toes apart). 30 mm back from the front the cut crosses both; read across both it was
    20 / 60 = 0.33, a front that looks thin. Only the foot's own piece: as thick at the front as further back."""
    import trimesh

    foot = trimesh.creation.box(extents=(90.0, 250.0, 20.0))
    foot.apply_translation((0.0, 125.0, 10.0))
    other = trimesh.creation.box(extents=(60.0, 230.0, 60.0))
    other.apply_translation((150.0, 115.0, 30.0))
    assert completeness._toe_tips(trimesh.util.concatenate([foot, other])) == pytest.approx(1.0, abs=0.01)


def test_toe_tips_reads_the_toes_own_open_cut_not_a_closed_piece_beside_it():
    """SYNTHETIC: the foot is a 20 mm thick box open at the top (its cuts are open runs, no closed loops), and beside
    it a closed 60 mm tall block stops 20 mm short of its front. 30 mm back the cut crosses both; the block's is the
    only closed loop there, and read alone it gave 20 / 60 = 0.33. The foot's own open run: 1.0."""
    import trimesh

    foot = synth.refined(trimesh.creation.box(extents=(90.0, 250.0, 20.0)), 4.0)
    foot.apply_translation((0.0, 125.0, 10.0))
    foot.update_faces(foot.face_normals[:, 2] < 0.9)
    foot.remove_unreferenced_vertices()
    other = trimesh.creation.box(extents=(60.0, 230.0, 60.0))
    other.apply_translation((150.0, 115.0, 30.0))
    assert completeness._toe_tips(trimesh.util.concatenate([foot, other])) == pytest.approx(1.0, abs=0.05)
