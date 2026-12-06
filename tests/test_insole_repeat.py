"""Repeatable insoles (footscan/insole_repeat.py): the same scan makes the same files; two scans of one foot are
compared insole against insole. All shapes here are SYNTHETIC (tests/synth.py)."""

import json
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import synth
from footscan import insole, insole_repeat as rep
from footscan.cli import main


@pytest.fixture(scope="module")
def sole_up_file(tmp_path_factory):
    """A SYNTHETIC right sole-up scan as the iPhone app hands it over (OBJ, metres, Y up)."""
    path = tmp_path_factory.mktemp("scan") / "right-sole.obj"
    synth.sole_up_capture(synth.shaped_foot("right")).export(path)
    return path


@pytest.fixture(scope="module")
def made(sole_up_file):
    scan = rep.scan_from(sole_up_file, foot="right")
    return scan, rep.make(scan, 270.0)


def test_the_3mf_is_the_same_file_whatever_the_clock_says(tmp_path, monkeypatch):
    """A zip stamps each entry with the time it was written: the same insole made a day apart was two files."""
    box = __import__("trimesh").creation.box((120, 60, 5))
    box.apply_translation((60, 0, 2.5))
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    insole.write_3mf(box, tmp_path / "a.3mf", "t", "NOT A MEDICAL DEVICE. test")
    monkeypatch.setattr(time, "time", lambda: now + 86_400 + 3)
    insole.write_3mf(box, tmp_path / "b.3mf", "t", "NOT A MEDICAL DEVICE. test")
    assert (tmp_path / "a.3mf").read_bytes() == (tmp_path / "b.3mf").read_bytes()
    with zipfile.ZipFile(tmp_path / "a.3mf") as z:
        assert {i.date_time for i in z.infolist()} == {insole.ZIP_DATE_TIME}


def test_the_same_scan_makes_the_same_files_in_fresh_processes(sole_up_file, tmp_path):
    scan = rep.scan_from(sole_up_file, foot="right")
    r = rep.same_scan(scan, tmp_path, runs=2, length_mm=270.0)
    assert r["same"] and r["differ"] == [] and r["runs"] == 2
    # every file the studio writes for an insole, not just the shape
    assert {"insole.3mf", "insole.stl", "insole.json", "insole-summary.html", "insole-template.pdf",
            "print-notes.txt", "insole-preview.bin"} <= set(r["files"])
    assert r["shape"] == rep.shape_hash(tmp_path / "run-2" / "insole.3mf")


def test_same_scan_names_a_file_that_differs(sole_up_file, tmp_path, monkeypatch):
    """The check itself: a file that changes from run to run is named, not hidden in a yes/no."""
    calls = iter(range(10))
    real = rep.file_hashes

    def one_differs(folder):
        h = real(folder)
        h["insole.json"] = f"run {next(calls)}"
        return h

    monkeypatch.setattr(rep, "file_hashes", one_differs)
    r = rep.same_scan(rep.scan_from(sole_up_file, foot="right"), tmp_path, runs=2, length_mm=270.0)
    assert not r["same"] and r["differ"] == ["insole.json"] and r["files"]["insole.json"] == ["run 0", "run 1"]


def test_a_kept_folder_from_an_earlier_run_is_emptied_so_old_files_are_not_compared(sole_up_file, tmp_path, monkeypatch):
    """footscan repeat --keep into the same folder twice: run-1 still holds a file the last run wrote and this one
    doesn't (a template that could not be made this time). It must not be hashed as this run's."""
    (tmp_path / "run-1").mkdir()
    (tmp_path / "run-1" / "insole-template.pdf").write_bytes(b"from the last time")

    def make_in_place(cmd, **kw):          # a stand-in for the fresh process: writes one file
        out = Path(cmd[-1])
        out.mkdir(parents=True, exist_ok=True)
        (out / "insole.3mf").write_bytes(b"")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(rep.subprocess, "run", make_in_place)
    monkeypatch.setattr(rep, "shape_hash", lambda path: "shape")
    r = rep.same_scan(rep.scan_from(sole_up_file, foot="right"), tmp_path, runs=2, length_mm=270.0)
    assert r["same"] and list(r["files"]) == ["insole.3mf"]
    assert not (tmp_path / "run-1" / "insole-template.pdf").exists()


def test_a_scan_moved_on_the_mat_makes_the_same_insole(sole_up_file, made):
    """Where the foot sat on the mat, which way it pointed and a phone's slightly-off level change nothing."""
    import trimesh

    scan, a = made
    moved = rep.moved(trimesh.load(sole_up_file, process=False), turn_deg=70.0, slide=(0.05, -0.03), tilt_deg=2.0)
    b = rep.make(scan, 270.0, mesh=moved)
    r = rep.compare(a, b)
    assert r["within_target"]
    assert r["top_mm"]["largest"] <= 0.05 and abs(r["arch_support_mm"]["difference"]) <= 0.05
    assert all(abs(v) <= 0.1 for v in r["heel_cup_rim_mm"]["difference"].values())
    assert r["outline"]["same_shape"]


def test_two_different_feet_are_not_called_the_same(made, tmp_path):
    """A foot with a different arch: the top is told apart beyond the 1 mm target, and the arch peaks elsewhere. Their
    highest arch support alone can land close: on these SYNTHETIC feet the arch wall lifts the curved foot's to
    11.48 mm against the other's 10.9 (2026-12-04 run), so that alone does not tell them apart."""
    scan, a = made
    other = tmp_path / "curved.obj"
    synth.sole_up_capture(synth.curved_foot("right")).export(other)
    b = rep.make(rep.scan_from(other, foot="right"), 270.0)
    r = rep.compare(a, b)
    assert not r["within_target"]
    assert abs(r["arch_peak_share"]["difference"]) >= 0.05
    assert r["top_mm"]["p95"] > rep.TARGET_MM
    assert "Not within the 1 mm target" in rep.verdict(r)


def test_a_capture_folder_says_its_foot_kind_and_up_axis(tmp_path, sole_up_file):
    cap = tmp_path / "LIDAR_x"
    cap.mkdir()
    (cap / "mesh.ply").write_bytes(b"")
    (cap / "capture.json").write_text(json.dumps(dict(method="imported_mesh", foot="left", scan_kind="sole_hanging",
                                                      mesh=dict(up="z"))))
    s = rep.scan_from(cap)
    assert (s.foot, s.kind, s.up, s.label, s.mesh.name) == ("left", "sole_hanging", "z", "LIDAR_x", "mesh.ply")
    assert rep.scan_from(cap, kind="sole_up").kind == "sole_up"
    with pytest.raises(ValueError, match="--foot"):
        rep.scan_from(sole_up_file)
    (cap / "capture.json").write_text(json.dumps(dict(method="photos", foot="left")))
    with pytest.raises(ValueError, match="not an imported phone scan"):
        rep.scan_from(cap)


def test_footscan_repeat_compares_two_scans_and_exits_zero_within_the_target(sole_up_file, tmp_path, capsys):
    import trimesh

    moved = tmp_path / "moved.obj"
    rep.moved(trimesh.load(sole_up_file, process=False), turn_deg=-25.0).export(moved)
    out = tmp_path / "r.json"
    assert main(["repeat", str(sole_up_file), str(moved), "--foot", "right", "--length", "270", "-o", str(out)]) == 0
    assert capsys.readouterr().out.startswith("Within the 1 mm target.")
    r = json.loads(out.read_text())
    assert r["scans"] == ["right-sole.obj", "moved.obj"] and r["within_target"]


def test_footscan_repeat_refuses_to_compare_a_left_foot_with_a_right(sole_up_file, tmp_path, capsys):
    cap = tmp_path / "L"
    cap.mkdir()
    (cap / "mesh.ply").write_bytes(b"")
    (cap / "capture.json").write_text(json.dumps(dict(method="imported_mesh", foot="left", scan_kind="sole_up")))
    assert main(["repeat", str(cap), str(sole_up_file), "--foot", "right"]) == 1
    assert "compare one foot's scans" in capsys.readouterr().err


def test_footscan_repeat_makes_no_insole_from_a_sole_scan_with_a_rolled_forefoot(sole_up_file, tmp_path, capsys):
    """A SYNTHETIC sole-up scan whose forefoot is rolled 15 degrees onto its outer edge (test_insole's): the insole
    would carry a wedge under it, so the command makes none and says why and how to scan again."""
    from test_insole import _rolled_forefoot_scan

    rolled = tmp_path / "rolled.obj"
    _rolled_forefoot_scan(15.0).export(rolled)
    assert main(["repeat", str(rolled), str(sole_up_file), "--foot", "right"]) == 1
    said = capsys.readouterr()
    assert said.err.startswith("footscan repeat: No insole from this scan: the forefoot was rolled onto one edge. "
                               "Scan this foot again.")
    assert "a first fit never adds posting or correction" in said.err and "lay a book" in said.err
    assert "Traceback" not in said.err and not said.out


def test_moved_keeps_the_shape():
    import trimesh

    m = trimesh.creation.box((3, 1, 2))
    n = rep.moved(m, turn_deg=33.0, slide=(5.0, -2.0), tilt_deg=4.0)
    assert np.isclose(n.volume, m.volume) and np.allclose(sorted(n.edges_unique_length), sorted(m.edges_unique_length))
    assert not np.allclose(n.vertices, m.vertices)


def test_the_two_prints_sheet_locates_each_point_on_the_insole_and_gives_the_files_height(made):
    scan, ins = made
    c = rep.print_check(ins)
    assert list(c["points"]) == ["heel", "arch", "ball", "toes"]
    L = ins.report["length_mm"]
    for p in c["points"].values():
        assert 0 < p["from_back_mm"] < L and 0 <= p["from_inner_edge_mm"] < ins.report["width_mm"]
        assert 0.5 < p["height_mm"] < ins.report["height_mm"] + 0.01
    # the arch point is the arch support's peak: higher than the flat ball and toes, on the inner half
    assert c["points"]["arch"]["height_mm"] > c["points"]["ball"]["height_mm"]
    assert c["points"]["arch"]["from_inner_edge_mm"] < ins.report["width_mm"] / 2
    text = rep.print_check_text(c, "synthetic")
    assert "NOT A MEDICAL DEVICE" in text and "print 1 ______ g" in text and text.count("print 2 ______") == 5


def test_a_rim_just_over_the_target_is_outside_it_though_it_rounds_to_it(made):
    from dataclasses import replace

    _, a = made
    rims = dict(a.report["heel_cup_rim_mm"])
    b = replace(a, report=dict(a.report, heel_cup_rim_mm=dict(rims, back=rims["back"] + 1.04)))
    r = rep.compare(a, b)
    assert not r["within_target"] and r["heel_cup_rim_mm"]["difference"]["back"] == 1.04


def test_same_scan_needs_at_least_two_runs(sole_up_file, tmp_path):
    with pytest.raises(ValueError, match="at least twice"):
        rep.same_scan(rep.scan_from(sole_up_file, foot="right"), tmp_path, runs=1)


def test_footscan_repeat_refuses_to_compare_two_peoples_feet(tmp_path, capsys):
    for name, person in (("A", None), ("B", "Sam")):
        cap = tmp_path / name
        cap.mkdir()
        (cap / "mesh.ply").write_bytes(b"")
        (cap / "capture.json").write_text(json.dumps(dict(method="imported_mesh", foot="left", scan_kind="sole_up",
                                                          **({"person": person} if person else {}))))
    assert main(["repeat", str(tmp_path / "A"), str(tmp_path / "B")]) == 1
    assert "two people's feet" in capsys.readouterr().err


def test_the_repeat_length_is_the_review_specs_shoe_length():
    # `footscan repeat` makes insoles at one length; the review packet checks every insole against the spec's shoe
    # length. If the two disagree, every repeat insole fails its own review on length.
    from footscan import review
    spec = json.loads((review.SPEC_PATH).read_text())
    assert rep.DEFAULT_LENGTH_MM == spec["target_length_mm"] == review.DEFAULT_SPEC["target_length_mm"]


def test_footscan_repeat_defaults_to_the_review_specs_length(monkeypatch):
    seen = {}
    monkeypatch.setattr("footscan.cli.cmd_repeat", lambda args: seen.setdefault("length", args.length) and 0)
    try:
        main(["repeat", "nowhere"])
    except SystemExit:
        pass
    from footscan import review
    assert seen.get("length") == json.loads(review.SPEC_PATH.read_text())["target_length_mm"]
