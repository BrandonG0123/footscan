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


def test_a_copy_that_cant_be_made_is_reported_and_the_run_goes_on(tmp_path, monkeypatch, capsys):
    from footscan.insole import InsoleError

    real, calls = ns.make, []

    def make(*a, **k):
        calls.append(1)
        if len(calls) == 3:   # the base and the scan file itself are made; the first turned copy is refused
            raise InsoleError("refused like a real scan")
        return real(*a, **k)

    monkeypatch.setattr(ns, "make", make)
    out = tmp_path / "spread.json"
    assert ns.main(["--synthetic", "--only", "turn", "--turns", "40", "-25", "--json", str(out)]) == 0
    rows = json.loads(out.read_text())["rows"]
    assert rows[1] == dict(change="turned 40 deg", within_target=None, error="InsoleError: refused like a real scan")
    assert rows[2]["within_target"] is True
    # the scan file itself is a baseline, not a copy
    assert "1 of 2 copies within the 1 mm target, 1 not measured" in capsys.readouterr().out


def test_synthetic_takes_no_scan_or_foot(capsys):
    import pytest

    with pytest.raises(SystemExit):
        ns.main(["--synthetic", "--foot", "left"])
    assert "--synthetic makes its own right sole-up foot" in capsys.readouterr().err


def test_a_fault_in_the_code_is_raised_not_reported_as_a_refused_copy(monkeypatch):
    import pytest

    real, calls = ns.make, []

    def make(*a, **k):
        calls.append(1)
        if len(calls) == 3:
            raise ValueError("operands could not be broadcast")
        return real(*a, **k)

    monkeypatch.setattr(ns, "make", make)
    with pytest.raises(ValueError, match="broadcast"):
        ns.main(["--synthetic", "--only", "turn", "--turns", "40"])
