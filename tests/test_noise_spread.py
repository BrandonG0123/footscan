"""scripts/noise_spread.py: copies of one scan with known changes, made into insoles and compared. SYNTHETIC shapes."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import noise_spread as ns  # noqa: E402
import synth  # noqa: E402


def test_a_left_foot_handed_over_again_is_still_a_left_foot_with_its_arch():
    """The prepared foot (y toward the inner side) went back in as a right foot's shape, and the left foot's arch
    support was looked for on its outer side: 0.14 mm instead of 12.07 on the SYNTHETIC curved left foot (cloud,
    10 Dec 2026, the script's first version on main 9c9c057)."""
    scan = synth.sole_up_capture(synth.curved_foot("left"))
    own = ns.make(scan, "left", "y", "sole_up", 275.0)
    again = ns.make(ns.to_capture(ns.foot_frame(scan, "left", "y", "sole_up"), "left", 63.0), "left", "y", "sole_up",
                    275.0)
    assert own.report["arch_fill"]["max_mm"] > 8.0
    assert abs(again.report["arch_fill"]["max_mm"] - own.report["arch_fill"]["max_mm"]) < 0.5


def test_a_scan_turned_on_the_mat_is_within_the_target_and_the_result_says_it_is_synthetic(tmp_path, capsys):
    out = tmp_path / "spread.json"
    assert ns.main(["--synthetic", "--only", "turn", "--turns", "40", "--json", str(out)]) == 0
    r = json.loads(out.read_text())
    assert [row["change"] for row in r["rows"]] == ["the scan file itself (not a copy)", "turned 40 deg"]
    text = capsys.readouterr().out
    assert "Every change below is SYNTHETIC" in text
    assert "1 of 1 copies within the 1 mm target (all SYNTHETIC changes to SYNTHETIC curved foot)" in text
    assert all(row["within_target"] for row in r["rows"])
    assert r["roughness_mm"]["scan"] < 0.5


def _turned_copy_raises(monkeypatch, err):
    """make() raises ``err`` for the turned copy only (picked by its mesh, not by the order of the calls)."""
    from footscan import insole_repeat

    real_make, real_moved, turned = ns.make, insole_repeat.moved, []

    def moved(*a, **k):
        m = real_moved(*a, **k)
        turned.append(m)
        return m

    def make(geometry, *a, **k):
        if any(geometry is m for m in turned):
            raise err
        return real_make(geometry, *a, **k)

    monkeypatch.setattr(insole_repeat, "moved", moved)
    monkeypatch.setattr(ns, "make", make)


def test_a_copy_the_studio_would_refuse_is_reported_and_the_run_goes_on(tmp_path, monkeypatch, capsys):
    from footscan.recon.plantar import PlantarError

    _turned_copy_raises(monkeypatch, PlantarError("almost no surface near the floor"))
    out = tmp_path / "spread.json"
    assert ns.main(["--synthetic", "--only", "turn", "--turns", "40", "-25", "--json", str(out)]) == 0
    rows = json.loads(out.read_text())["rows"]
    assert rows[1] == dict(change="turned 40 deg", within_target=None,
                           error="PlantarError: almost no surface near the floor")
    assert rows[2]["change"] == "turned -25 deg" and rows[2]["within_target"] is None   # the next copy is still made
    # the scan file itself is a baseline, not a copy
    assert "0 of 2 copies within the 1 mm target, 2 not measured" in capsys.readouterr().out


def test_synthetic_takes_no_scan_or_foot(capsys):
    import pytest

    with pytest.raises(SystemExit):
        ns.main(["--synthetic", "--foot", "left"])
    assert "--synthetic makes its own right sole-up foot" in capsys.readouterr().err


def test_a_fault_in_the_code_is_raised_not_reported_as_a_refused_copy(monkeypatch):
    import pytest

    _turned_copy_raises(monkeypatch, ValueError("operands could not be broadcast"))
    with pytest.raises(ValueError, match="broadcast"):
        ns.main(["--synthetic", "--only", "turn", "--turns", "40"])


def test_insoles_too_far_apart_to_line_up_are_a_row_not_a_crash(monkeypatch, capsys):
    from footscan import insole_repeat

    def apart(a, b):
        raise insole_repeat.TooFarApart("the two insoles hardly overlap once lined up")

    monkeypatch.setattr(insole_repeat, "compare", apart)
    assert ns.main(["--synthetic", "--only", "turn", "--turns", "40"]) == 0
    text = capsys.readouterr().out
    assert "turned 40 deg: not measured (TooFarApart: the two insoles hardly overlap once lined up)" in text
    assert "BASELINE NOT MEASURED: the scan file itself" in text


def test_a_front_cut_of_a_third_of_the_foot_or_none_is_not_made(tmp_path):
    out = tmp_path / "spread.json"
    assert ns.main(["--synthetic", "--only", "front", "--cut", "0", "90", "--json", str(out)]) == 0
    rows = {r["change"]: r for r in json.loads(out.read_text())["rows"]}
    assert rows["front cut 0 mm (against handed over again)"]["error"] == "a cut must be more than 0 mm"
    assert rows["front cut 90 mm (against handed over again)"]["error"].startswith("a third of the foot's")
