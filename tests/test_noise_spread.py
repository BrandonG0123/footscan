"""scripts/noise_spread.py: copies of one scan with known changes, made into insoles and compared. SYNTHETIC shapes."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import noise_spread as ns  # noqa: E402
import synth  # noqa: E402


def test_a_left_foot_handed_over_again_is_still_a_left_foot_with_its_arch():
    """The prepared foot (y toward the inner side) went back in as a right foot's shape, and the left foot's arch
    support was looked for on its outer side: 0.14 mm instead of 12.07 (10 Dec 2026)."""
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
    assert all(row["within_target"] for row in r["rows"])
    assert r["roughness_mm"]["scan"] < 0.5
    text = capsys.readouterr().out
    assert "Every change below is SYNTHETIC" in text and "(all SYNTHETIC changes to SYNTHETIC curved foot)" in text
