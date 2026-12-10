"""scripts/benchmark_prep.py's own reporting (not its cases: run the script for those)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import benchmark_prep as bench  # noqa: E402


def test_the_benchmark_ends_with_its_failed_count_even_when_every_case_fails(tmp_path, monkeypatch, capsys):
    def broken(*a, **k):
        raise RuntimeError("no foot")

    monkeypatch.setattr(bench, "measure", broken)
    monkeypatch.setattr(bench, "CASES", bench.CASES[:1])
    out = tmp_path / "b.md"
    assert bench.main(["-o", str(out)]) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1] == "Cases: 2, failed: 2"
    assert "Cases: 2, failed: 2. No case ran to the end." in out.read_text()
