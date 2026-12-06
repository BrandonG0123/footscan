"""Claude's look at a sole scan on arrival (second_look.py). No network is used: Claude is a stand-in client that
answers what the test tells it to. The scans are SYNTHETIC (tests/synth.py)."""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from footscan import second_look as sl
from footscan.recon import completeness


class StandIn:
    """Answers each request with ``answer`` (JSON-encoded unless a string), or raises ``error``; keeps the
    requests it was sent."""

    def __init__(self, answer=None, stop_reason="end_turn", error=None):
        self.answer, self.stop_reason, self.error, self.sent = answer, stop_reason, error, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.sent.append(request)
        if self.error:
            raise self.error
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return SimpleNamespace(stop_reason=self.stop_reason, content=[SimpleNamespace(type="thinking", thinking=""),
                                                                      SimpleNamespace(type="text", text=text)])


VIEWS = [("a test picture", np.full((6, 8, 3), 200, np.uint8)), ("another", np.zeros((4, 4, 3), np.uint8))]
MEASURES = dict(length_mm=250.5, width_mm=100.4, toe_end=0.33, heel_end=0.47)
INFO = dict(kind="sole_up", to_mat=[[1, 0, 0, 0]] * 4, heel_back_above_floor_mm=0.0)


def ask(answer, **kw):
    client = StandIn(answer, **kw)
    return sl.ask(VIEWS, MEASURES, INFO, "sole_up", client=client), client


# ---- the question --------------------------------------------------------------------------------------------
def test_each_picture_is_sent_after_a_line_saying_what_it_is_then_the_measures_without_the_matrix():
    _, client = ask(dict(verdict="keep", problems=[], looked_at="A whole foot."))
    req = client.sent[0]
    assert req["model"] == sl.MODEL and req["fallbacks"] == "default" and req["thinking"] == {"type": "adaptive"}
    assert req["output_config"]["format"] == {"type": "json_schema", "schema": sl.schema()}
    content = req["messages"][0]["content"]
    assert [c["type"] for c in content] == ["text", "image", "text", "image", "text"]
    assert content[0]["text"] == "Picture 1: a test picture." and content[1]["source"]["media_type"] == "image/png"
    measured = json.loads(content[-1]["text"].split("\n", 1)[1])
    assert measured["measures"] == MEASURES and "to_mat" not in measured["preparation"]


def test_the_prompt_asks_about_the_scan_never_the_foot():
    p = sl.prompt("sole_up")
    assert "Don't comment on the foot's shape, its arch, its health or any condition" in p
    assert "When you are unsure, keep" in p and "sole to the ceiling" in p
    for code in sl.CODES:
        assert f"- {code}: " in p


def test_the_prompt_describes_each_sole_pose_as_the_capture_app_tells_the_person():
    """A legs-straight sole scan is made lying face down, the feet past the end of the bed (the app's prep
    sheet), not sitting with the heel on the bed: told that, Claude would look for a heel flattened by a bed."""
    hanging = sl.prompt("sole_hanging")
    assert "lying face down with the legs straight and the feet just past the end of the bed" in hanging
    assert "sitting" not in hanging and "heel resting" not in hanging
    assert "knee bent and the sole to the ceiling" in sl.prompt("sole_up")


def test_keep_is_kept_and_any_problems_with_it_are_dropped():
    answer, _ = ask(dict(verdict="keep", problems=[dict(code="torn", seen="A small dent.")], looked_at="Fine"))
    assert answer == dict(verdict="keep", problems=[], looked_at="Fine.", model=sl.MODEL)
    assert sl.refusals(answer) == []


def test_scan_again_keeps_only_problems_from_the_list_once_each():
    answer, _ = ask(dict(verdict="scan_again", looked_at="The heel is a smooth dome.", problems=[
        dict(code="heel_missing", seen="In picture 1 the heel is a smooth dome"),
        dict(code="heel_missing", seen="Again"),
        dict(code="flat_feet", seen="The arch is low.")]))           # not a code it may use: dropped
    assert answer["verdict"] == "scan_again"
    assert answer["problems"] == [dict(code="heel_missing", seen="In picture 1 the heel is a smooth dome.")]


def test_scan_again_naming_nothing_it_may_name_is_no_answer():
    with pytest.raises(sl.Unavailable, match="without naming a problem"):
        ask(dict(verdict="scan_again", looked_at="", problems=[dict(code="flat_feet", seen="Low arch.")]))


@pytest.mark.parametrize("answer, kw, why", [
    (dict(verdict="keep", problems=[], looked_at=""), dict(stop_reason="refusal"), "declined"),
    ("not json", {}, "wasn't the form"),
    (dict(verdict="maybe", problems=[], looked_at=""), {}, "wasn't the form"),
    (None, dict(error=TypeError("Could not resolve authentication method")), "no API key"),
])
def test_no_usable_answer_says_why(answer, kw, why):
    with pytest.raises(sl.Unavailable, match=why):
        ask(answer, **kw)


@pytest.mark.parametrize("answer", [
    dict(verdict="scan_again", problems=[dict(code="torn", seen=None)], looked_at="x"),       # "saw this: None."
    dict(verdict="scan_again", problems=[dict(code=[], seen="A hole.")], looked_at="x"),     # not a code at all
    dict(verdict="scan_again", problems=[dict(code="torn", seen="A hole.")]),                 # no looked_at
    dict(verdict="keep", problems=None, looked_at="x"),
])
def test_an_answer_missing_a_field_or_of_the_wrong_type_is_no_answer(answer):
    """The schema asks for every field, each a string; an answer that isn't so keeps the scan (no refusal from it)."""
    with pytest.raises(sl.Unavailable, match="wasn't the form"):
        ask(answer)


def test_trouble_making_the_client_is_no_answer(monkeypatch):
    def broken():
        raise RuntimeError("bad profile")

    monkeypatch.setattr(sl, "_client", broken)
    with pytest.raises(sl.Unavailable, match="RuntimeError"):
        sl.ask(VIEWS, MEASURES, INFO, "sole_up")


def test_what_claude_saw_is_one_line_cut_at_a_word():
    long = "The front of the scan " + "is a smooth rounded lump " * 20
    answer, _ = ask(dict(verdict="scan_again", looked_at="x", problems=[dict(code="toes_missing", seen=long)]))
    seen = answer["problems"][0]["seen"]
    assert len(seen) <= sl.MAX_SEEN + 1 and seen.endswith("…") and "\n" not in seen
    assert long.startswith(seen[:-1])


def test_every_problem_claude_may_name_gets_the_studios_own_steps():
    """Each refusal line starts with a headline in completeness.RETAKE_STEPS, so the phone shows that entry's
    title and steps (the same as for the studio's own refusals), never steps of Claude's own."""
    answer = dict(verdict="scan_again", problems=[dict(code=c, seen="") for c in sl.CODES])
    lines = sl.refusals(answer)
    assert [completeness.retake_advice(line)["code"] for line in lines] == list(sl.CODES)
    for line in lines:
        assert "Claude looked at pictures of the scan and saw this: " in line and line.endswith("following the steps.")
        assert ":  " not in line          # nothing seen: what the problem means is said instead


def test_trouble_on_the_way_keeps_the_scan_and_says_why():
    import synth

    foot = synth.shaped_foot("right")
    out = sl.look(foot, foot, MEASURES, INFO, "sole_up", client=StandIn(error=RuntimeError("down")))
    assert out == dict(error="Claude couldn't look at this scan: RuntimeError. It was kept.")
    assert sl.refusals(out) == []


# ---- the pictures --------------------------------------------------------------------------------------------
def test_the_pictures_show_the_prepared_foot_from_six_sides_and_the_model_as_it_arrived():
    import synth
    from footscan.recon import foot_prep

    scan = synth.sole_up_capture(synth.shaped_foot("right"))
    scan.vertices *= 1000.0                                   # as the studio keeps it: mm, Y up
    placed, _ = foot_prep.prepare_sole_up(scan, "y", foot="right")
    views = sl.pictures(placed, scan)
    assert [n for n, _ in views][:6] == [n for n, _, _ in sl.PREPARED_VIEWS] and len(views) == 8
    assert all(img.dtype == np.uint8 and max(img.shape[:2]) <= sl.PICTURE_PX + 60 for _, img in views)
    # from below, toes at the top: the foot spans the picture's height at 0.5 mm a pixel, and its front
    # (the top rows) is narrower than its ball
    sole = views[0][1]
    drawn = (sole < 250).any(axis=2)
    rows = np.flatnonzero(drawn.any(axis=1))
    assert (rows[-1] - rows[0] + 1) * sl.MM_PER_PX_MOST == pytest.approx(np.ptp(placed.vertices[:, 1]), abs=3.0)
    widths = drawn.sum(axis=1)[rows]
    assert widths[: len(widths) // 10].mean() < widths.max() * 0.8


def test_the_toe_tips_reading_isnt_sent_to_claude():
    """Noted, not refused (completeness.notes): sent beside "a part the scanner never saw" it would read as one."""
    client = StandIn(dict(verdict="keep", problems=[], looked_at="A whole foot."))
    sl.ask(VIEWS, dict(MEASURES, toe_tips=0.27), INFO, "sole_up", client=client)
    measured = json.loads(client.sent[0]["messages"][0]["content"][-1]["text"].split("\n", 1)[1])
    assert measured["measures"] == MEASURES


# ---- scripts/second_look_eval.py: how the evaluation asks, without a scan or the network ----------------------
def _eval_script():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "second_look_eval.py"
    spec = importlib.util.spec_from_file_location("second_look_eval", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _stand_in_steps(ev, monkeypatch, refused):
    """The evaluation's steps replaced by stand-ins that keep which foot they were given."""
    feet = []
    monkeypatch.setattr(ev, "footscan_checks", lambda mesh, foot: feet.append(foot) or [])
    monkeypatch.setattr(ev, "foot_prep", SimpleNamespace(prepare_sole_up=lambda m, up, foot: feet.append(foot) or ("placed", {})))
    monkeypatch.setattr(ev, "completeness", SimpleNamespace(measure=lambda p, kind: dict(MEASURES),
                                                            refusals=lambda measures, info: list(refused)))
    monkeypatch.setattr(ev, "second_look", SimpleNamespace(pictures=lambda placed, scanned: []))
    monkeypatch.setattr(ev, "to_millimetres", lambda mesh: (mesh, 1000.0))
    return feet


def test_the_evaluation_asks_claude_only_about_a_scan_the_studio_itself_would_not_refuse(monkeypatch, tmp_path):
    ev = _eval_script()
    asked = []
    ask = lambda views, measures, info: asked.append(measures) or dict(verdict="keep", problems=[])  # noqa: E731
    _stand_in_steps(ev, monkeypatch, refused=["THE TOES ARE MISSING: scan again."])
    row = ev.one_case("cut toes", object(), True, "left", tmp_path, ask)
    assert asked == [] and row["claude"]["verdict"] == "not asked" and "claude_flagged" not in row
    assert row["studio_refused"] == ["THE TOES ARE MISSING: scan again."] and row["footscan_flagged"] is True
    feet = _stand_in_steps(ev, monkeypatch, refused=[])
    row = ev.one_case("as it is", object(), False, "left", tmp_path, ask)
    assert len(asked) == 1 and row["claude_flagged"] is False and row["footscan_flagged"] is False
    assert feet == ["left", "left"]                       # the foot given, not always the right one


def test_the_evaluation_records_a_rolled_forefoot_as_the_studio_refusing_it_not_as_an_error(tmp_path):
    """A SYNTHETIC sole-up scan whose forefoot is rolled 15 degrees (test_insole._rolled_forefoot_scan): Make insole
    makes no insole from it, but the evaluation reads footscan's warnings without that refusal, so the case reaches
    the arrival check and is recorded as flagged by footscan, refused on arrival, not an error row."""
    from test_insole import _rolled_forefoot_scan

    ev = _eval_script()
    row = ev.one_case("rolled", _rolled_forefoot_scan(15.0), True, "right", tmp_path)
    assert "error" not in row and row["footscan_flagged"] is True
    assert any(r.startswith("THE FOREFOOT WAS ROLLED ONTO ONE EDGE") for r in row["studio_refused"])
    assert any(w.startswith("THE FOREFOOT WAS ROLLED ONTO ONE EDGE") for w in row["footscan_warnings"])


def test_the_evaluation_needs_the_foot_named(monkeypatch, capsys):
    ev = _eval_script()
    monkeypatch.setattr("sys.argv", ["second_look_eval.py", "scan.obj", "--dry-run"])
    with pytest.raises(SystemExit):
        ev.main()
    assert "--foot" in capsys.readouterr().err


def test_one_failed_case_loses_nothing_and_the_results_are_written_after_each(tmp_path):
    ev = _eval_script()
    seen_on_disk = []

    def case(name, mesh, faulty, foot, out, ask):
        if (out / "results.json").exists():
            seen_on_disk.append(len(json.loads((out / "results.json").read_text())))
        if name == "b":
            raise RuntimeError("the API went away")
        return dict(case=name, faulty=faulty, footscan_flagged=faulty, claude=dict(verdict="keep"))

    rows = ev.run([("a", None, False), ("b", None, True), ("c", None, True)], "right", tmp_path, ask=print, case=case)
    assert [r["case"] for r in rows] == ["a", "b", "c"] and rows[1]["error"] == "RuntimeError: the API went away"
    assert seen_on_disk == [1, 2] and len(json.loads((tmp_path / "results.json").read_text())) == 3


def test_a_damaged_case_that_cant_be_made_is_recorded_and_the_others_still_run(tmp_path):
    """The damaged copies of the scan are made inside each case's own try, so one that can't be made (its
    preparation refused) is an error row, not the end of the whole evaluation."""
    ev = _eval_script()

    def broken():
        raise RuntimeError("couldn't prepare this cut")

    def case(name, mesh, faulty, foot, out, ask):
        return dict(case=name, faulty=faulty, footscan_flagged=faulty)

    rows = ev.run([("a", broken, True), ("b", lambda: "mesh", False)], "right", tmp_path, case=case)
    assert rows[0]["error"] == "RuntimeError: couldn't prepare this cut" and rows[1]["case"] == "b"


def test_a_mac_rebuild_that_cant_be_read_is_recorded_and_the_others_still_run(monkeypatch, tmp_path):
    """--mac-rebuild files are read inside each case's own try, as the damaged copies are made: one that can't be
    read is an error row, not a crash before any case has run."""
    ev = _eval_script()
    rows = []

    def load(path):
        if path == "bad.obj":
            raise ValueError("not a mesh")
        return "mesh"

    def case(name, mesh, faulty, foot, out, ask):
        return dict(case=name, faulty=faulty, footscan_flagged=faulty)

    run = ev.run
    monkeypatch.setattr(ev, "load_geometry", load)
    monkeypatch.setattr(ev, "DAMAGE", {})
    monkeypatch.setattr(ev, "run", lambda cases, foot, out, ask: rows.extend(run(cases, foot, out, ask, case=case)) or rows)
    monkeypatch.setattr("sys.argv", ["second_look_eval.py", "scan.obj", "--foot", "right", "--dry-run",
                                     "--mac-rebuild", "bad=bad.obj", "--mac-rebuild", "good=good.obj",
                                     "-o", str(tmp_path)])
    ev.main()
    assert [r["case"] for r in rows if "error" not in r] == ["real scan, as it is", "good (heel underside lost)"]
    assert [r["error"] for r in rows if "error" in r] == ["ValueError: not a mesh"]


def test_each_pixel_keeps_the_point_nearest_the_camera_whatever_order_the_points_come_in():
    """pictures.py: several points land in one pixel; the nearest (largest depth) is the one drawn, decided by a
    sort, not by which of numpy's repeated writes happens to land last."""
    from footscan import pictures

    pixel = np.array([3, 0, 3, 3, 1])
    depth = np.array([2.0, 5.0, 9.0, 4.0, -1.0])
    assert pictures.nearest_per_pixel(pixel, depth, 5).tolist() == [1, 4, -1, 2, -1]
    rng = np.random.default_rng(0)
    for _ in range(5):
        p = rng.permutation(5)
        got = pictures.nearest_per_pixel(pixel[p], depth[p], 5)
        assert [p[i] if i >= 0 else -1 for i in got] == [1, 4, -1, 2, -1]
    # two points equally near: the later one
    assert pictures.nearest_per_pixel(np.array([0, 0]), np.array([1.0, 1.0]), 1).tolist() == [1]
    assert pictures.nearest_per_pixel(np.array([], int), np.array([]), 2).tolist() == [-1, -1]
    # and a picture of the same points in another order is the same picture
    P = rng.normal(size=(400, 3)) * 10
    N = P / np.linalg.norm(P, axis=1, keepdims=True)
    one = pictures.shaded_view(P, N, np.array([0, 0, 1.0]), np.array([1.0, 0, 0]), 1.0)
    p = rng.permutation(400)
    assert np.array_equal(one, pictures.shaded_view(P[p], N[p], np.array([0, 0, 1.0]), np.array([1.0, 0, 0]), 1.0))
