"""The studio screenshot demo uses only SYNTHETIC feet and local stand-in presets."""
import shlex
import sys
from pathlib import Path

import pytest

from footscan import bambu, server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import insole_states_demo as demo  # noqa: E402


def test_demo_lists_three_downloadable_synthetic_insoles_with_different_tpu_states(tmp_path, capsys):
    out = tmp_path / "studio demo"
    out.mkdir()
    assert demo.main([str(out)]) == 0
    printed = capsys.readouterr().out
    assert f"footscan serve --data {shlex.quote(str(out.resolve()))}" in printed
    assert (out / "bambu-profiles-standin" / "BBL" / "machine").is_dir()
    captures = out / "captures"
    ids = {"demo-tpu-present", "demo-tpu-legacy", "demo-tpu-error"}
    assert {folder.name for folder in captures.iterdir()} == ids
    for cid in ids:
        folder = captures / cid
        meta = server.read_json(folder / "capture.json")
        listed = server.listed_capture(folder, meta)
        assert listed["capture_id"] == cid
        assert listed["notes"].startswith("SYNTHETIC TEST FOOT")
        assert listed["status"] == "complete" and listed["method"] == "imported_mesh"
        assert listed["scan_kind"] == "foot" and listed["mesh"]["up"] == "y"
        assert (folder / "mesh.ply").is_file()
        assert f"/studio/captures.html#{cid}" in printed
        assert f"/studio/insole.html?capture={cid}" in printed

        ins = listed["insole"]
        assert not ins.get("stale")
        assert server.insole_downloadable(folder, meta)
        assert ins["outline"] == "default"
        assert (folder / "insole/insole.3mf").is_file()
        assert (folder / "insole/insole-preview.bin").is_file()
        report = server.read_json(folder / "insole/insole.json")
        assert report["synthetic"] is True
        assert (folder / "insole/print-notes.txt").read_text(encoding="utf-8").startswith("SYNTHETIC TEST FOOT")
        project = folder / "insole/insole-tpu.3mf"
        assert ins == meta["insole"]
        if cid != "demo-tpu-present":
            assert not project.exists() and project.name not in ins["files"]
        if cid == "demo-tpu-present":
            tpu = ins["tpu_project"]
            assert tpu == report["tpu_project"]
            assert tpu["id"] and tpu["file"] == project.name
            assert project.name in ins["files"] and project.is_file()
            assert tpu["firm_infill_pct"] == report["firm_zone"]["infill_pct"]
            assert bambu.read_project(project)["parts"][0]["modifiers"]
        elif cid == "demo-tpu-legacy":
            assert "tpu_project" not in ins and "tpu_project" not in report
        else:
            assert ins["tpu_project"] == report["tpu_project"] == {"error": (
                "Bambu Studio's printer profiles weren't found on this computer, so no TPU project was written. "
                "Install Bambu Studio, or start the studio with --bambu-profiles and its profiles/BBL folder, "
                "then make the insole again.")}


def test_demo_refuses_a_nonempty_folder_without_changing_it(tmp_path, capsys):
    existing = tmp_path / ".keep"
    existing.write_bytes(b"keep")
    with pytest.raises(SystemExit) as stopped:
        demo.main([str(tmp_path)])
    assert stopped.value.code == 2 and "not empty" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [existing] and existing.read_bytes() == b"keep"


def test_demo_refuses_the_repository_data_folder_even_through_a_relative_path(capsys):
    with pytest.raises(SystemExit) as stopped:
        demo.main([str(server.ROOT / "scripts" / ".." / "data")])
    assert stopped.value.code == 2 and "repository's data/" in capsys.readouterr().err
