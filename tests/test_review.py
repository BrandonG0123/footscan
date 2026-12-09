"""Review packets for new insoles, and the always-on start-up files.

All insoles here are built from SYNTHETIC block feet (tests/synth.py), through the studio's own
make_insole, so the packets read exactly what the studio writes.
"""

import json
import plistlib
import re
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

import synth
from footscan import cli, review, server, service
from footscan.recon import imported

SPEC = dict(review.DEFAULT_SPEC, target_length_mm=275.0, length_tolerance_mm=1.0, pair_tolerance_mm=1.0)


def _capture(data, cid, foot, length):
    """A foot capture as the iPhone app imports it (metres, Y up), with an insole made by the studio."""
    d = data / "captures" / cid
    d.mkdir(parents=True)
    m = synth.block_foot(0.0, foot, origin=(0, 0))
    m.apply_transform(np.block([[imported.UP["y"].T, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    m.apply_scale(0.001)
    m.export(d / "mesh.ply")
    meta = dict(capture_id=cid, foot=foot, method="imported_mesh", condition="swb", scan_kind="foot",
                mesh=dict(up="y"))
    meta["insole"] = server.make_insole(d, meta, length_mm=length)
    assert "error" not in meta["insole"], meta["insole"]
    server.write_json(d / "capture.json", meta)
    return d


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    data = tmp_path_factory.mktemp("built")
    _capture(data, "R275", "right", 275.0)   # right foot, built to the shoe's length
    _capture(data, "Lfoot", "left", None)    # left foot, built to the foot's own length
    return data


@pytest.fixture
def data(built, tmp_path):
    """A fresh copy per test (copy2 keeps the model's modification time, so the insoles stay current)."""
    shutil.copytree(built, tmp_path / "data")
    return tmp_path / "data"


def _only(data, cid):
    """Just one capture (drop the others), so no other foot is in play."""
    for d in (data / "captures").iterdir():
        if d.name != cid:
            shutil.rmtree(d)
    return data


def _check(packet_dir, name):
    return next(c for c in json.loads((packet_dir / "review.json").read_text())["checks"] if c["name"] == name)


def test_an_insole_built_to_the_shoe_length_passes_the_size_checks(data):
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    assert _check(p, "length")["ok"] and _check(p, "3mf_size")["ok"] and _check(p, "summary_sheet")["ok"]
    assert _check(p, "foot")["ok"] and _check(p, "no_posting")["ok"] and _check(p, "bed")["ok"]
    # the block foot's heel is its whole 90 mm width, wider than the generic outline's heel: no room for the cup's
    # wall beside it (test_the_heel_cup_rim_is_flagged_when_the_outline_leaves_no_room_for_the_wall)
    assert json.loads((p / "review.json").read_text())["flags"] == ["heel_cup_rim"]
    md = (p / "packet.md").read_text()
    assert "NOT A MEDICAL DEVICE" in md and "100% scale" in md and "ASICS Gel Resolution X" in md


def test_an_insole_not_built_to_the_shoe_length_is_flagged(data):
    _only(data, "Lfoot")
    [p] = review.run_once(data, SPEC)
    c = _check(p, "length")
    assert not c["ok"] and "275.0 mm" in c["found"]
    assert "length" in json.loads((p / "review.json").read_text())["flags"]


def test_a_left_and_right_of_different_lengths_are_flagged_and_drawn_together(data):
    made = review.run_once(data, SPEC)
    assert len(made) == 2
    for p in made:
        assert not _check(p, "pair_length")["ok"]  # 275 mm against the foot's own length
        assert (p / "pair.png").read_bytes().startswith(b"\x89PNG")


def test_an_insole_cut_to_a_saved_shoe_is_checked_against_that_shoe_not_the_chart_length(tmp_path):
    """The insole takes the saved shoe's outline (the design rule: the shoe sets the outline), so its length
    check is against that outline. The spec's 275 mm chart length would FLAG it, and the skill's fix for that
    used to rebuild from the foot's own outline. A saved shoe that isn't the spec's shoe is flagged by name."""
    from footscan import shoes
    from footscan.recon import shoe as shoe_mod

    data = tmp_path / "data"
    outline, read = shoe_mod.outline_from_scan(synth.shoe_insole(ball=114.0))
    s = shoes.save(data / "shoes", outline, "ASICS Gel Resolution X", "US men's 9.5", "synthetic", read)
    d = data / "captures" / "Rsaved"
    d.mkdir(parents=True)
    m = synth.block_foot(0.0, "right", origin=(0, 0))
    m.apply_transform(np.block([[imported.UP["y"].T, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    m.apply_scale(0.001)
    m.export(d / "mesh.ply")
    meta = dict(capture_id="Rsaved", foot="right", method="imported_mesh", condition="swb", scan_kind="foot",
                mesh=dict(up="y"))
    meta["insole"] = server.make_insole(d, meta, saved=server.saved_shoe(data / "shoes", s["id"]))
    assert "error" not in meta["insole"], meta["insole"]
    server.write_json(d / "capture.json", meta)
    assert abs(meta["insole"]["length_mm"] - 275.0) > 1.0  # the saved shoe isn't the chart's 275 mm

    [p] = review.run_once(data, SPEC)
    c = _check(p, "length")
    assert c["ok"] and "the saved shoe ASICS Gel Resolution X, US men's 9.5" in c["found"]
    assert _check(p, "shoe")["ok"]
    md = (p / "packet.md").read_text()
    assert "Outline: the saved shoe ASICS Gel Resolution X, US men's 9.5" in md

    other = dict(SPEC, shoe="Some Other Shoe", size="US men's 10")
    shutil.rmtree(data / "reviews")
    [p] = review.run_once(data, other)
    c = _check(p, "shoe")
    assert not c["ok"] and "review-spec.json names Some Other Shoe" in c["found"]
    assert _check(p, "length")["ok"]


def test_an_insole_with_the_generic_outline_sized_from_the_foot_is_flagged_for_its_length(data):
    """No shoe and no length: the generic insole outline, sized from the scan, misses the spec's length and says
    which outline it is."""
    _only(data, "Lfoot")
    [p] = review.run_once(data, SPEC)
    c = _check(p, "length")
    assert not c["ok"] and "the generic insole outline is" in c["found"]
    assert "Outline: the generic insole outline (the same shape for every foot)" in (p / "packet.md").read_text()


def test_an_insole_with_the_generic_outline_at_the_specs_length_passes_its_length_check(data):
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    c = _check(p, "length")
    assert c["ok"] and "the generic insole outline is 275.0 mm long" in c["found"]


def test_the_packet_gives_the_foots_own_highest_fill_only_when_it_is_past_the_outlines_edge(data):
    """The packet's highest fill is the printed one; a foot peak higher by more than FILL_PAST_EDGE_MM (hanging
    over the outline, not printed) is named beside it, so the reviewer has what the sheet has."""
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    packet = json.loads((p / "review.json").read_text())
    assert "past the outline's edge, so not printed" not in review.packet_markdown(packet)
    i = packet["insole"]
    i["foot_max_fill_mm"], i["foot_max_fill_at_mm"] = i["max_fill_mm"] + 2.0, dict(x=110.0, y=107.0)
    i["foot_max_fill_past_edge"] = True
    assert (f"The foot's own highest fill is {i['foot_max_fill_mm']} mm, at x 110.0, y 107.0 mm: past the outline's "
            "edge, so not printed") in review.packet_markdown(packet)
    # the generator says where the foot's peak is: on the insole, a printed top lowered by the rounded edge or the
    # ball's cap is no overhang, however much lower
    i["foot_max_fill_past_edge"] = False
    assert "past the outline's edge, so not printed" not in review.packet_markdown(packet)


def test_the_packets_tallest_edge_is_placed_from_the_heel_like_the_distances_beside_it(data):
    """The tallest edge's place and the "measured forward of" distances beside it are both from the back of the
    heel (at_mm), as on the summary sheet: not the bed's own x, which sits wherever the insole was laid."""
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    packet = json.loads((p / "review.json").read_text())
    packet["insole"]["edge_beyond_heel"] = dict(max_mm=6.5, side="outer", x=120.0, at_mm=80.0,
                                                from_mm=dict(inner=75.0, outer=67.0))
    text = review.packet_markdown(packet)
    assert "outer side, 80.0 mm from the heel (measured forward of 75.0 mm" in text and "x 120.0" not in text


def test_the_packet_gives_the_arch_support_as_printed(data):
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    packet = json.loads((p / "review.json").read_text())
    a = packet["insole"]["arch_fill"]
    assert a and 0.30 <= a["share"] <= 0.62
    assert a["off_table_mm"] > a["max_mm"]
    assert (f"Arch support as printed: {a['max_mm']} mm above the base at most, {a['side']} side, "
            f"{a['share']:.0%} of the foot's length from the heel; {a['off_table_mm']} mm off the table at its highest "
            "on the inner side (published commercial figures, not our runs: most 14-36 mm, docs/insole.md).") \
        in (p / "packet.md").read_text()


def test_pictures_are_real_pngs_at_half_a_millimetre_per_pixel(data):
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    for name in ("top.png", "side.png"):
        raw = (p / name).read_bytes()
        assert raw.startswith(b"\x89PNG\r\n\x1a\n")
        width = int.from_bytes(raw[16:20], "big")
        # 275 mm long at 0.5 mm per pixel (give or take the last pixel), plus 20 pixels of margin each side
        assert abs(width - (275.0 / review.MM_PER_PX + 40)) <= 1


def test_the_top_view_has_no_false_pits():
    """A flat-topped slab drawn from above: every pixel inside it shows the top (no bottom face showing through)."""
    import trimesh

    slab = trimesh.creation.box(extents=(200, 80, 5))
    slab.apply_translation(-slab.bounds[0])
    rgb = review.top_view(slab)
    inside = rgb[25:-25, 25:-25].reshape(-1, 3)  # away from the edges and the scale bar
    assert len(np.unique(inside, axis=0)) == 1


def test_a_packet_is_written_once_per_build_and_waits_until_answered(data):
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    assert review.run_once(data, SPEC) == []  # nothing new
    assert review.unreviewed(data) == [p]
    (p / "claude-review.md").write_text("Verdict: READY TO SLICE\n")
    assert review.unreviewed(data) == []


def test_no_packet_for_an_insole_whose_model_has_since_changed(data):
    _only(data, "R275")
    mesh = data / "captures" / "R275" / "mesh.ply"
    mesh.write_bytes(mesh.read_bytes() + b"\n")  # replaced: the insole no longer matches the scan
    assert review.pending(data) == [] and review.run_once(data, SPEC) == []


def test_a_3mf_that_would_print_at_the_wrong_size_is_flagged(data):
    _only(data, "R275")
    f = data / "captures" / "R275" / "insole" / "insole.3mf"
    with zipfile.ZipFile(f) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["3D/3dmodel.model"] = parts["3D/3dmodel.model"].replace(b'unit="millimeter"', b'unit="inch"')
    with zipfile.ZipFile(f, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    [p] = review.run_once(data, SPEC)
    assert not _check(p, "3mf_size")["ok"]


def test_posting_in_an_insole_is_flagged(data):
    _only(data, "R275")
    j = data / "captures" / "R275" / "insole" / "insole.json"
    rep = json.loads(j.read_text())
    rep["params"]["posting_rearfoot_deg"] = 4.0
    j.write_text(json.dumps(rep))
    [p] = review.run_once(data, SPEC)
    assert not _check(p, "no_posting")["ok"]


def test_a_broken_insole_is_logged_and_the_others_still_get_packets(data):
    (data / "captures" / "Lfoot" / "insole" / "insole.stl").write_bytes(b"not an stl")
    logs = []
    made = review.run_once(data, SPEC, log=logs.append)
    assert [p.parent.name for p in made] == ["R275"]
    assert any("Lfoot" in m and "failed" in m for m in logs)


def test_a_packet_never_mixes_two_builds(data):
    """The studio swaps in a rebuilt insole a moment before it records the build in capture.json:
    a packet started for the old build is dropped, and nothing half-written is left behind."""
    _only(data, "R275")
    [(folder, meta)] = review.pending(data)
    j = folder / "insole" / "insole.json"
    rep = json.loads(j.read_text())
    j.write_text(json.dumps(dict(rep, length_mm=rep["length_mm"] + 5)))  # new files, capture.json not yet updated
    with pytest.raises(review.Superseded):
        review.build_packet(data, folder, meta, SPEC)
    assert not review.packet_dir(data, "R275", meta["insole"]["made"]).exists()
    j.write_text(json.dumps(rep))
    server.write_json(folder / "capture.json", dict(meta, insole=dict(meta["insole"], made="2099-01-01T00:00:00")))
    with pytest.raises(review.Superseded):  # capture.json already names a newer build
        review.build_packet(data, folder, meta, SPEC)


def test_a_rebuild_swapped_in_while_copying_drops_the_packet(data, monkeypatch):
    """The studio renames a whole new insole/ folder into place: if that happens between copying
    insole.json and the STL, the packet would mix two builds, so it is dropped instead."""
    _only(data, "R275")
    [(folder, meta)] = review.pending(data)
    ins, real_copy, done = folder / "insole", shutil.copy2, []

    def copy_then_swap(src, dst, **kw):
        out = real_copy(src, dst, **kw)
        if not done:  # after the first file: a rebuild lands (same numbers, new files)
            done.append(1)
            shutil.copytree(ins, folder / "insole.new")
            ins.rename(folder / "insole.old")
            (folder / "insole.new").rename(ins)
        return out

    monkeypatch.setattr(shutil, "copy2", copy_then_swap)
    with pytest.raises(review.Superseded):
        review.build_packet(data, folder, meta, SPEC)
    assert not list((data / "reviews" / "R275").iterdir())  # no packet, no half-written folder


def test_a_second_writer_never_deletes_a_finished_packet_or_its_review(data):
    """The server's watcher and a footscan review run at once: the packet that finished first stays."""
    _only(data, "R275")
    [(folder, meta)] = review.pending(data)
    p = review.build_packet(data, folder, meta, SPEC)
    (p / "claude-review.md").write_text("Verdict: READY TO SLICE\n")
    assert review.build_packet(data, folder, meta, SPEC) == p
    assert (p / "claude-review.md").read_text() == "Verdict: READY TO SLICE\n"
    assert [q.name for q in p.parent.iterdir()] == [p.name]  # no temporary folders left


def test_a_packet_that_cannot_be_moved_into_place_says_why_and_leaves_no_temporary_folder(data, monkeypatch):
    """A rename that fails with nothing in the way (a full disk, no permission) is that error, not a "no such
    folder" from clearing a packet that was never there."""
    _only(data, "R275")
    [(folder, meta)] = review.pending(data)
    real = Path.rename

    def refuse(self, target):
        if self.name.startswith(".") and ".part-" in self.name:
            raise PermissionError(13, "Permission denied", str(target))
        return real(self, target)

    monkeypatch.setattr(Path, "rename", refuse)
    with pytest.raises(PermissionError, match="Permission denied"):
        review.build_packet(data, folder, meta, SPEC)
    out = review.packet_dir(data, folder.name, review.review_key(meta))
    assert not out.exists() and list(out.parent.iterdir()) == []


def test_the_reviewer_is_handed_packets_someone_else_wrote(data):
    """The service writes the packet; a watcher started later with --exec still hands it to Claude, once."""
    import threading

    _only(data, "R275")
    [p] = review.run_once(data, SPEC)  # as the server would
    stop, handed = threading.Event(), []

    def on_new(packet):
        handed.append(packet)
        if len(handed) == 1:
            threading.Timer(0.3, stop.set).start()  # a few more rounds, to see it isn't handed twice

    t = threading.Thread(target=review.watch, args=(data, 0.05, None),
                         kwargs=dict(on_new=on_new, stop=stop, log=lambda m: None))
    t.start()
    t.join(60)
    stop.set()
    assert handed == [p]


def test_a_packet_reads_its_own_copies_of_the_files(data):
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    files = json.loads((p / "review.json").read_text())["files"]
    for name in ("insole.json", "insole.stl", "insole.3mf", "summary.html"):
        assert files[name] == str(p / "files" / name) and (p / "files" / name).is_file()


def test_a_packet_for_a_build_that_has_since_changed_is_no_longer_listed(data):
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    assert review.unreviewed(data) == [p]
    mesh = data / "captures" / "R275" / "mesh.ply"
    mesh.write_bytes(mesh.read_bytes() + b"\n")  # the scan's model replaced: that insole is stale
    assert review.unreviewed(data) == []


def test_the_watcher_keeps_going_after_a_bad_round(data, tmp_path):
    """A mistyped review-spec.json is logged, and once it's fixed the next round writes the packet."""
    import threading

    _only(data, "R275")
    spec = tmp_path / "spec.json"
    spec.write_text("{ not json")
    stop, logs = threading.Event(), []

    def log(m):
        logs.append(m)
        if "this round failed" in m:
            spec.write_text(json.dumps(SPEC))
        if m.startswith("review packet: ") and "trying" not in m:
            stop.set()

    t = threading.Thread(target=review.watch, args=(data, 0.05, spec), kwargs=dict(stop=stop, log=log))
    t.start()
    t.join(120)
    assert not t.is_alive() and any("this round failed" in m for m in logs) and review.unreviewed(data)


def test_the_bed_is_checked_against_the_printer_in_the_spec(data):
    _only(data, "R275")
    [p] = review.run_once(data, dict(SPEC, bed_mm=150.0))
    assert not _check(p, "bed")["ok"] and "150 mm bed" in _check(p, "bed")["found"]


def test_the_beds_no_print_area_comes_from_the_spec_with_its_bed(data):
    """The spec names one printer: its bed and its no-print area are checked together, not the spec's bed with
    the corner the insole happened to be built for. A no-print area over most of the bed leaves no room."""
    _only(data, "R275")
    [p] = review.run_once(data, dict(SPEC, bed_mm=256.0, bed_exclude=[[0, 0], [256, 0], [256, 200], [0, 200]]))
    assert not _check(p, "bed")["ok"]
    shutil.rmtree(data / "reviews")   # one packet per build: clear it to check the same build again
    [p] = review.run_once(data, dict(SPEC, bed_mm=256.0, bed_exclude=[]))
    assert _check(p, "bed")["ok"]


def test_a_3mf_with_no_placement_on_its_build_item_is_checked_as_placed_where_it_is(data):
    """3MF allows a build item without a transform (the identity). The size check must read it, not fail."""
    _only(data, "R275")
    f = data / "captures" / "R275" / "insole" / "insole.3mf"
    with zipfile.ZipFile(f) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["3D/3dmodel.model"] = re.sub(rb' transform="[^"]*"', b"", parts["3D/3dmodel.model"])
    with zipfile.ZipFile(f, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    [p] = review.run_once(data, SPEC)
    c = _check(p, "3mf_size")
    assert c["ok"] and "turns and moves only" in c["found"]


def test_a_3mf_placed_with_a_stretch_is_flagged(data):
    """A 10% stretch across the insole (the transform's second row) would print 10% too wide at 100%."""
    _only(data, "R275")
    f = data / "captures" / "R275" / "insole" / "insole.3mf"
    with zipfile.ZipFile(f) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    model = parts["3D/3dmodel.model"].decode()
    i = model.index('transform="') + len('transform="')
    t = model[i:model.index('"', i)].split()
    t[3:6] = [str(float(v) * 1.1) for v in t[3:6]]
    parts["3D/3dmodel.model"] = (model[:i] + " ".join(t) + model[model.index('"', i):]).encode()
    with zipfile.ZipFile(f, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    [p] = review.run_once(data, SPEC)
    assert not _check(p, "3mf_size")["ok"]


def test_a_summary_sheet_without_its_signature_line_is_flagged(data):
    _only(data, "R275")
    f = data / "captures" / "R275" / "insole" / "summary.html"
    f.write_text(f.read_text().replace("<th>Signature</th>", "<th></th>"))
    [p] = review.run_once(data, SPEC)
    c = _check(p, "summary_sheet")
    assert not c["ok"] and "signature" in c["found"]


def test_packet_folders_have_no_colons_so_they_work_on_windows(tmp_path):
    p = review.packet_dir(tmp_path, "cap", "2026-10-29T17:49:04")
    assert p.name == "2026-10-29T17-49-04"


def test_the_spec_file_in_the_repo_is_the_shoe_being_fitted():
    spec = review.load_spec()
    assert spec["shoe"] == "ASICS Gel Resolution X" and spec["target_length_mm"] == 275.0
    assert spec["slicer_scale_percent"] == 100


def test_review_list_names_each_waiting_packet(data, capsys):
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    capsys.readouterr()
    assert cli.main(["review", "--list", "--data", str(data)]) == 0
    assert str(p / "packet.md") in capsys.readouterr().out


# ---- the always-on start-up files ---------------------------------------------------------------

@pytest.mark.parametrize("system", service.SYSTEMS)
def test_every_service_serves_on_the_wifi_with_https_and_review_and_never_public(system, tmp_path):
    r = service.render(system, tmp_path / "footscan", tmp_path / "data")
    for arg in ("--host 0.0.0.0", "--https", "--review", "--port 8765"):
        assert arg in r["content"].replace("</string>\n    <string>", " ")
    assert "--public" not in r["content"]  # the internet is a separate step, with the owner's go-ahead


def test_every_service_runs_the_studio_in_utf8_mode(tmp_path):
    """Windows' default text encoding can't write characters like the √ in a report; UTF-8 mode fixes the whole
    process, including libraries that open text files with the default."""
    plist = plistlib.loads(service.render("macos", tmp_path / "f", tmp_path / "d")["content"].encode())
    assert plist["EnvironmentVariables"] == {"PYTHONUTF8": "1"}
    assert "Environment=PYTHONUTF8=1" in service.render("linux", tmp_path / "f", tmp_path / "d")["content"]
    assert "nssm set Footscan AppEnvironmentExtra PYTHONUTF8=1" in service.render(
        "windows", tmp_path / "f", tmp_path / "d")["content"]


def test_the_macos_service_is_a_valid_launch_agent_that_restarts(tmp_path):
    r = service.render("macos", tmp_path / "foot scan", tmp_path / "data")
    plist = plistlib.loads(r["content"].encode())
    assert plist["KeepAlive"] is True and plist["RunAtLoad"] is True
    assert plist["ProgramArguments"][0] == str(tmp_path / "foot scan" / ".venv" / "bin" / "footscan")
    assert plist["WorkingDirectory"] == str(tmp_path / "foot scan")


def test_the_linux_service_restarts_and_quotes_paths_with_spaces(tmp_path):
    r = service.render("linux", tmp_path / "foot scan", tmp_path / "data")
    assert "Restart=always" in r["content"]
    assert f'ExecStart="{tmp_path / "foot scan" / ".venv" / "bin" / "footscan"}" serve' in r["content"]


def test_the_linux_service_keeps_percent_signs_dollars_and_quotes_in_paths_as_written(tmp_path):
    """systemd reads %x as its own specifiers and $NAME as a variable, and a quote or backslash inside a quoted
    word as an escape: each is written so systemd reads back the path as it is."""
    root = tmp_path / 'my "100%" $HOME\\foot'
    content = service.render("linux", root, tmp_path / "data%h")["content"]
    exe = str(root / ".venv" / "bin" / "footscan").replace("%", "%%").replace("$", "$$")
    assert 'ExecStart="' + exe.replace("\\", "\\\\").replace('"', '\\"') + '" serve' in content
    assert f"WorkingDirectory={str(root).replace('%', '%%')}\n" in content
    assert f"StandardOutput=append:{tmp_path}/data%%h/server.log" in content
    assert "--data " + str(tmp_path / "data%%h") in content


def test_the_linux_user_service_doesnt_wait_on_a_system_target_it_cant_see(tmp_path):
    """network-online.target belongs to the system manager; in a user unit After= on it does nothing."""
    assert "network-online" not in service.render("linux", tmp_path / "f", tmp_path / "d")["content"]


def test_pasting_the_windows_service_commands_again_leaves_one_firewall_rule(tmp_path):
    lines = service.render("windows", tmp_path / "footscan", tmp_path / "data")["content"].splitlines()
    remove = lines.index('Remove-NetFirewallRule -DisplayName "footscan (home Wi-Fi)" -ErrorAction SilentlyContinue')
    add = next(i for i, ln in enumerate(lines) if ln.startswith('New-NetFirewallRule -DisplayName "footscan (home Wi-Fi)"'))
    assert remove == add - 1


def test_the_windows_service_opens_the_port_on_private_networks_only(tmp_path):
    r = service.render("windows", tmp_path / "footscan", tmp_path / "data")
    assert "nssm install Footscan" in r["content"] and "Scripts/footscan.exe" in r["content"].replace("\\", "/")
    assert "-Profile Private" in r["content"]


def test_the_windows_service_runs_nssm_from_where_only_an_administrator_can_change_it(tmp_path):
    """nssm.exe is the service's program and runs as administrator whenever nssm is typed; winget leaves it in the
    user's own folder, so the commands copy it
    to Program Files and put that copy first before `nssm install` records which nssm the service runs."""
    lines = service.render("windows", tmp_path / "footscan", tmp_path / "data")["content"].splitlines()
    copy = next(i for i, ln in enumerate(lines) if "Copy-Item" in ln and "Program Files\\nssm" in ln)
    first = next(i for i, ln in enumerate(lines) if ln.startswith('$env:Path = "C:\\Program Files\\nssm;"'))
    install = next(i for i, ln in enumerate(lines) if ln.startswith("nssm install Footscan"))
    assert copy < first < install


def test_windows_service_commands_made_on_another_computer_ask_the_checkouts_own_python(tmp_path, monkeypatch):
    """Made on the Mac for the tank: the Mac's Python folder is no use there, so the commands ask the
    checkout's .venv for its Python, as DEPLOY-TANK.md does, and grant that."""
    monkeypatch.setattr(service, "made_on_windows", lambda: False)
    lines = service.render("windows", tmp_path / "footscan", tmp_path / "data")["content"].splitlines()
    ask = next(i for i, ln in enumerate(lines) if ln.startswith("$py = & "))
    assert "python.exe" in lines[ask] and "sys.base_prefix" in lines[ask]
    assert lines[ask + 1].startswith("icacls $py /grant") and not any(sys.base_prefix in ln for ln in lines)


def test_windows_service_commands_made_on_the_windows_computer_grant_this_python(tmp_path, monkeypatch):
    """Made on the tank itself: this Python is the one the checkout's .venv runs on, so its folder is granted
    directly. Faked without touching os.name, which pathlib reads too (a PosixPath can't be made on Windows)."""
    monkeypatch.setattr(service, "made_on_windows", lambda: True)
    lines = service.render("windows", tmp_path / "footscan", tmp_path / "data")["content"].splitlines()
    assert any(ln.startswith(f'icacls "{sys.base_prefix}" /grant') for ln in lines)
    assert not any(ln.startswith("$py = & ") for ln in lines)


def test_pasting_the_windows_service_commands_again_leaves_the_running_nssm_alone(tmp_path):
    """The second time, (Get-Command nssm) is already the Program Files copy, which Copy-Item can't copy onto
    itself or overwrite while a service runs from it; PowerShell would print the error and carry on."""
    lines = service.render("windows", tmp_path / "footscan", tmp_path / "data")["content"].splitlines()
    copy = next(ln for ln in lines if "Copy-Item" in ln)
    assert copy.startswith('if (-not (Test-Path "C:\\Program Files\\nssm\\nssm.exe")) {')
    assert "-ErrorAction Stop" in copy


def test_the_windows_service_runs_the_studio_as_local_service_not_localsystem(tmp_path):
    """The checkout and its .venv are the owner's to change, so the code the service starts must not run with
    full control of the computer: it runs as Local Service, which may read the checkout and the Python the .venv
    runs on and write only the data folder. And a later Administrator PowerShell's `nssm` must be the Program
    Files copy, so that folder goes first on the computer's own PATH."""
    r = service.render("windows", tmp_path / "footscan", tmp_path / "data", python_home=tmp_path / "py311")
    lines = r["content"].splitlines()
    install = next(i for i, ln in enumerate(lines) if ln.startswith("nssm install Footscan"))
    account = lines.index('nssm set Footscan ObjectName "NT AUTHORITY\\LocalService"')
    start = lines.index("nssm start Footscan")
    assert install < account < start
    grants = {ln.split('"')[1]: ln.split('"')[3] for ln in lines if ln.startswith("icacls ")}
    assert grants == {str(tmp_path / "footscan"): "*S-1-5-19:(OI)(CI)RX", str(tmp_path / "py311"): "*S-1-5-19:(OI)(CI)RX",
                      str(tmp_path / "data"): "*S-1-5-19:(OI)(CI)M"}
    assert max(i for i, ln in enumerate(lines) if ln.startswith("icacls ")) < start
    machine_path = next(ln for ln in lines if "SetEnvironmentVariable" in ln)
    assert '"C:\\Program Files\\nssm;" + $machine, "Machine"' in machine_path and "-notcontains" in machine_path
    assert any("LocalService" in step and "sc.exe qc" in step for step in r["steps"])


def test_the_windows_service_refuses_a_data_folder_with_spaces(tmp_path):
    with pytest.raises(ValueError, match="without spaces"):
        service.render("windows", tmp_path / "footscan", tmp_path / "my data")


def test_the_macos_steps_make_the_folders_launchd_needs(tmp_path):
    r = service.render("macos", tmp_path / "footscan", tmp_path / "feet")
    assert r["steps"][0] == f'mkdir -p ~/Library/LaunchAgents "{tmp_path / "feet"}"'


def test_the_save_step_repeats_the_choices_made(tmp_path):
    r = service.render("linux", tmp_path / "footscan", tmp_path / "feet", port=9000, review=False)
    assert "--port 9000" in r["steps"][1] and "--no-review" in r["steps"][1] and str(tmp_path / "feet") in r["steps"][1]


def test_footscan_service_prints_only_the_file_on_stdout(capsys, tmp_path):
    assert cli.main(["service", "--system", "linux", "--data", str(tmp_path)]) == 0
    out = capsys.readouterr()
    assert out.out.startswith("[Unit]") and "systemctl --user" in out.err


def test_a_saved_shoe_far_from_the_charts_length_is_flagged_though_the_insole_matches_it(tmp_path):
    """An insole cut to a saved shoe always matches that shoe's outline, so the length check alone can't catch
    a stock insole scanned at the wrong scale (the same few percent the foot scans read short). The outline is
    checked against the spec's chart length too, within shoe_length_tolerance_mm."""
    from footscan import shoes
    from footscan.recon import shoe as shoe_mod

    data = tmp_path / "data"
    scan = synth.shoe_insole(ball=114.0)
    scan.apply_scale(0.92)  # SYNTHETIC: a stock insole read 8% short
    outline, read = shoe_mod.outline_from_scan(scan)
    s = shoes.save(data / "shoes", outline, "ASICS Gel Resolution X", "US men's 9.5", "synthetic", read)
    assert s["length_mm"] < 275.0 - 15
    d = data / "captures" / "Rshort"
    d.mkdir(parents=True)
    m = synth.block_foot(0.0, "right", origin=(0, 0))
    m.apply_transform(np.block([[imported.UP["y"].T, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    m.apply_scale(0.001)
    m.export(d / "mesh.ply")
    meta = dict(capture_id="Rshort", foot="right", method="imported_mesh", condition="swb", scan_kind="foot",
                mesh=dict(up="y"))
    meta["insole"] = server.make_insole(d, meta, saved=server.saved_shoe(data / "shoes", s["id"]))
    assert "error" not in meta["insole"], meta["insole"]
    server.write_json(d / "capture.json", meta)

    [p] = review.run_once(data, SPEC)
    assert _check(p, "length")["ok"] and _check(p, "shoe")["ok"]  # it is the spec's shoe, and matches its outline
    c = _check(p, "shoe_length")
    assert not c["ok"] and "chart length" in c["found"]
    assert "shoe_length" in json.loads((p / "review.json").read_text())["flags"]


def _saved_shoe_capture(data, cid, foot, sid, turn_deg=0.0, scale=1.0):
    """A SYNTHETIC block foot, turned ``turn_deg`` about the vertical and scaled, cut to saved shoe ``sid``."""
    import trimesh

    d = data / "captures" / cid
    d.mkdir(parents=True)
    m = synth.block_foot(0.0, foot, origin=(0, 0))
    m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(turn_deg), [0, 0, 1]))
    m.apply_scale(scale)
    m.apply_transform(np.block([[imported.UP["y"].T, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    m.apply_scale(0.001)
    m.export(d / "mesh.ply")
    meta = dict(capture_id=cid, foot=foot, method="imported_mesh", condition="swb", scan_kind="foot",
                mesh=dict(up="y"))
    meta["insole"] = server.make_insole(d, meta, saved=server.saved_shoe(data / "shoes", sid))
    assert "error" not in meta["insole"], meta["insole"]
    server.write_json(d / "capture.json", meta)
    return meta


def test_a_pair_cut_to_one_saved_shoe_is_compared_by_the_outline_not_its_length_along_each_foot(tmp_path):
    """Each foot turns the one saved outline to itself (up to 10 degrees), which shortens it along that foot by a
    mm or two: the pair check compares the outline's own length, so a right pair isn't flagged. The shoe_length
    check and the packet's Outline line use the outline's own length too."""
    from footscan import shoes
    from footscan.recon import shoe as shoe_mod

    data = tmp_path / "data"
    outline, read = shoe_mod.outline_from_scan(synth.shoe_insole(ball=114.0))
    s = shoes.save(data / "shoes", outline, "ASICS Gel Resolution X", "US men's 9.5", "synthetic", read)
    left = _saved_shoe_capture(data, "Lsaved", "left", s["id"])
    right = _saved_shoe_capture(data, "Rsaved", "right", s["id"], turn_deg=8.0)
    for meta in (left, right):
        fit = meta["insole"]["shoe"]["fit"]
        assert fit["outline_length_mm"] == pytest.approx(s["length_mm"], abs=0.2)
    shutil.rmtree(data / "reviews", ignore_errors=True)
    packets = review.run_once(data, SPEC)
    for p in packets:
        c = _check(p, "pair_length")
        assert c["ok"] and "cut to an outline" in c["found"], c
        assert f"is {s['length_mm']:.1f} mm long" in _check(p, "shoe_length")["found"]


def test_a_saved_shoe_that_only_shares_an_id_with_the_specs_shoe_is_flagged(tmp_path):
    """"Nike Pegasus", "40 US 9" and the spec's "Nike Pegasus 40", "US 9" have one id but are different shoes."""
    from footscan import shoes
    from footscan.recon import shoe as shoe_mod

    data = tmp_path / "data"
    outline, read = shoe_mod.outline_from_scan(synth.shoe_insole(ball=114.0))
    s = shoes.save(data / "shoes", outline, "Nike Pegasus", "40 US 9", "synthetic", read)
    _saved_shoe_capture(data, "Rpeg", "right", s["id"])
    [p] = review.run_once(data, dict(SPEC, shoe="Nike Pegasus 40", size="US 9"))
    assert not _check(p, "shoe")["ok"]


def test_a_review_spec_saved_with_a_byte_order_mark_still_loads(tmp_path):
    """Windows PowerShell 5.1's Set-Content -Encoding UTF8 (and "UTF-8 with BOM" in editors) starts the file with a
    byte-order mark; strict UTF-8 refused it, and every review round then wrote no packet."""
    spec = tmp_path / "review-spec.json"
    spec.write_bytes(b"\xef\xbb\xbf" + json.dumps({"shoe": "Test Shoe", "target_length_mm": 271.0}).encode())
    got = review.load_spec(spec)
    assert got["shoe"] == "Test Shoe" and got["target_length_mm"] == 271.0


def test_the_heel_cup_rim_is_flagged_when_the_outline_leaves_no_room_for_the_wall(data):
    """SYNTHETIC block foot: its heel as wide as its ball (90 mm), wider than the generic outline's heel, so the
    cup's wall has no room at the sides. The packet gives the rim as printed and flags it for a look."""
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    c = _check(p, "heel_cup_rim")
    assert not c["ok"] and "inner side" in c["found"] and "asked for 12 mm" in c["found"]
    rim = json.loads((p / "review.json").read_text())["insole"]["heel_cup_rim_mm"]
    assert rim["back"] >= 11.5 and min(rim["inner"], rim["outer"]) < 6.0
    assert "Heel cup rim as printed:" in (p / "packet.md").read_text()


def test_the_top_cover_is_checked_and_a_bare_shell_is_flagged(data):
    """Every commercial custom insole has a soft top cover; the studio's build has one (2.5 mm, 4.5-5 mm at the
    forefoot in all), and the packet says so. A bare shell is flagged for a look."""
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    c = _check(p, "top_cover")
    assert c["ok"] and "2.5 mm top cover" in c["found"] and "4.5-5 mm" in c["found"] and "own insole is 5.3 mm" in c["found"]
    thin_shoe = dict(SPEC, stock_insole_mm=4.0)   # a shoe whose own insole is thinner than the standard build
    shutil.rmtree(p)
    [p] = review.run_once(data, thin_shoe)
    assert not _check(p, "top_cover")["ok"] and "thicker than it" in _check(p, "top_cover")["found"]
    d = data / "captures" / "R275"
    meta = json.loads((d / "capture.json").read_text())
    meta["insole"] = server.make_insole(d, meta, length_mm=275.0, build="bare")
    assert meta["insole"]["build"] == "bare"
    server.write_json(d / "capture.json", meta)
    shutil.rmtree(p)
    [p] = review.run_once(data, SPEC)
    c = _check(p, "top_cover")
    assert not c["ok"] and "bare shell" in c["found"]


# ---- another person's foot (people.py) ------------------------------------------------------------------

def _persons(data, cid, foot, length, person):
    d = _capture(data, cid, foot, length)
    meta = server.read_json(d / "capture.json")
    meta["person"] = person
    server.write_json(d / "capture.json", meta)
    return d


def test_another_persons_insole_is_held_to_the_length_asked_for_not_the_owners_shoe(data):
    _only(data, "Lfoot")
    _persons(data, "Lsam", "left", 265.0, "Sam")
    p = next(p for p in review.run_once(data, SPEC) if json.loads((p / "review.json").read_text())["capture"] == "Lsam")
    c = _check(p, "length")
    assert c["ok"] and "Sam's shoe: 265.0 mm" in c["found"], c
    assert "Sam's foot (not the owner's)" in (p / "packet.md").read_text()
    # and not paired with the owner's left... nor any foot of the owner's: Sam has no right foot yet
    assert json.loads((p / "review.json").read_text())["other_foot"] is None


def test_another_persons_insole_sized_from_their_foot_is_flagged_for_a_shoe_length(data):
    _only(data, "Lfoot")
    _persons(data, "Lsam", "left", None, "Sam")
    p = next(p for p in review.run_once(data, SPEC) if json.loads((p / "review.json").read_text())["capture"] == "Lsam")
    c = _check(p, "length")
    assert not c["ok"] and "no shoe's insole length was given" in c["found"]


def test_a_person_named_in_the_spec_is_held_to_their_own_shoe(data):
    _only(data, "Lfoot")
    _persons(data, "Lsam", "left", 265.0, "Sam")
    spec = dict(SPEC, people={"SAM": dict(shoe="Nike Pegasus 40", size="US men's 9", target_length_mm=270.0,
                                          target_length_source="size chart")})
    p = next(p for p in review.run_once(data, spec) if json.loads((p / "review.json").read_text())["capture"] == "Lsam")
    c = _check(p, "length")
    assert not c["ok"] and "Nike Pegasus 40, US men's 9: 270.0 mm" in c["found"]


def test_the_owners_insole_is_paired_with_the_owners_other_foot_not_a_newer_one_of_someone_else(data):
    _persons(data, "Lsam", "left", 275.0, "Sam")   # made after the owner's left foot
    p = next(p for p in review.run_once(data, SPEC) if json.loads((p / "review.json").read_text())["capture"] == "R275")
    assert json.loads((p / "review.json").read_text())["other_foot"]["capture"] == "Lfoot"


def test_a_persons_entry_naming_a_shoe_but_no_length_reviews_without_a_chart_length(tmp_path):
    from footscan import shoes
    from footscan.recon import shoe as shoe_mod

    data = tmp_path / "data"
    outline, read = shoe_mod.outline_from_scan(synth.shoe_insole(ball=114.0))
    s = shoes.save(data / "shoes", outline, "Nike X", "US 9", "synthetic", read)
    _saved_shoe_capture(data, "Lsam", "left", s["id"])
    meta = server.read_json(data / "captures" / "Lsam" / "capture.json")
    server.write_json(data / "captures" / "Lsam" / "capture.json", dict(meta, person="Sam"))
    [p] = review.run_once(data, dict(SPEC, people={"Sam": dict(shoe="Nike X")}))
    assert _check(p, "length")["ok"] and _check(p, "shoe")["found"].endswith("review-spec.json names Nike X")
    assert not any(c["name"] == "shoe_length" for c in json.loads((p / "review.json").read_text())["checks"])


def test_putting_whose_foot_right_afterwards_asks_for_a_new_packet_and_keeps_the_old(data):
    _only(data, "R275")
    [first] = review.run_once(data, SPEC)
    d = data / "captures" / "R275"
    meta = server.read_json(d / "capture.json")
    server.write_json(d / "capture.json", dict(meta, person="Sam"))
    assert [f.name for f, _ in review.pending(data)] == ["R275"]   # the insole wasn't made again
    [second] = review.run_once(data, SPEC)
    assert second != first and first.is_dir()
    assert "Sam's foot (not the owner's)" in (second / "packet.md").read_text()
    assert review.unreviewed(data) == [second]


def test_a_persons_shoe_named_without_a_size_matches_a_saved_shoe_of_that_model(tmp_path):
    from footscan import shoes
    from footscan.recon import shoe as shoe_mod

    data = tmp_path / "data"
    outline, read = shoe_mod.outline_from_scan(synth.shoe_insole(ball=114.0))
    s = shoes.save(data / "shoes", outline, "Nike X", "US 9", "synthetic", read)
    _saved_shoe_capture(data, "Lsam", "left", s["id"])
    meta = server.read_json(data / "captures" / "Lsam" / "capture.json")
    server.write_json(data / "captures" / "Lsam" / "capture.json", dict(meta, person="Sam"))
    [p] = review.run_once(data, dict(SPEC, people={"Sam": dict(shoe="Nike X")}))
    assert _check(p, "shoe")["ok"]
    shutil.rmtree(data / "reviews")
    [q] = review.run_once(data, dict(SPEC, people={"Sam": dict(shoe="Nike Y")}))
    assert not _check(q, "shoe")["ok"]


def test_a_packet_shows_how_the_insole_meets_the_foot_and_checks_it_touches(data):
    """look.py's pictures and the foot_contact check, from the sole the studio saved beside the insole."""
    _only(data, "R275")
    [p] = review.run_once(data, SPEC)
    c = _check(p, "foot_contact")
    # the block foot stands on the floor: only its raised middle is seen, so the heel isn't measured
    assert c["ok"] and "inner midfoot (arch) 0%" in c["found"] and "Not measured in the heel" in c["found"], c["found"]
    for name in review.LOOK_PICTURES:
        assert (p / f"{name}.png").read_bytes().startswith(b"\x89PNG"), name
    packet = json.loads((p / "review.json").read_text())
    assert {c["name"] for c in packet["look_checks"]} >= {"views", "contact", "sections"}
    assert packet["look"]["zones"]["midfoot_inner"]["points"] > 0
    assert "no earlier build" in packet["look"]["note"]
    assert "How it meets the foot" in (p / "packet.md").read_text()
    page = (p / "look.html").read_text(encoding="utf-8")
    assert "NOT A MEDICAL DEVICE" in page and "contact.png" in page and "noindex" in page


def test_an_insole_with_no_sole_saved_beside_it_gets_its_pictures_and_fails_foot_contact_as_not_measured(data):
    _only(data, "R275")
    (data / "captures" / "R275" / "insole" / "insole-preview-sole.bin").unlink()
    [p] = review.run_once(data, SPEC)
    packet = json.loads((p / "review.json").read_text())
    c = _check(p, "foot_contact")
    assert not c["ok"] and "couldn't be measured" in c["found"] and "foot_contact" in packet["flags"]
    assert "contact" not in [c["name"] for c in packet["look_checks"]]
    assert not (p / "contact.png").exists() and (p / "sections.png").is_file()


def test_a_damaged_sole_file_costs_the_pictures_of_the_foot_not_the_packet(data):
    _only(data, "R275")
    (data / "captures" / "R275" / "insole" / "insole-preview-sole.bin").write_bytes(b"not a viewer file")
    [p] = review.run_once(data, SPEC)
    c = _check(p, "foot_contact")
    assert not c["ok"] and "couldn't be read" in c["found"]
    assert (p / "top.png").is_file() and (p / "sections.png").is_file() and not (p / "contact.png").exists()


def test_the_packet_measures_against_the_specs_contact_limit(data):
    _only(data, "R275")
    [p] = review.run_once(data, dict(SPEC, contact_gap_mm=0.25))
    packet = json.loads((p / "review.json").read_text())
    assert packet["look"]["gap_mm"] == 0.25
    assert "more than 0.25 mm under" in _check(p, "foot_contact")["found"]
    assert "over 0.25 mm off" in (p / "packet.md").read_text()
    # the block foot's raised middle is 1 mm (relief_mm) under the top, so at 0.25 mm hardly any of it touches
    assert packet["look"]["zones"]["midfoot_inner"]["off"] > 0.5


def test_the_build_before_is_drawn_over_the_new_builds_cuts(data):
    _only(data, "R275")
    [first] = review.run_once(data, SPEC)
    folder = data / "captures" / "R275"
    meta = json.loads((folder / "capture.json").read_text())
    earlier = meta["insole"]["made"]
    server.write_json(folder / "capture.json", dict(meta, insole=dict(meta["insole"], made="2099-01-01T00:00:00")))
    [second] = review.run_once(data, SPEC)
    ref = json.loads((second / "review.json").read_text())["look"]["reference"]
    assert ref["made"] == earlier and ref["stl"] == str(first / "files" / "insole.stl")
    assert "dark outline" in (second / "look.html").read_text(encoding="utf-8")


def test_a_capture_with_no_scan_kind_is_held_as_the_standing_foot_it_was_prepared_as(data):
    _only(data, "R275")
    folder = data / "captures" / "R275"
    meta = json.loads((folder / "capture.json").read_text())
    meta.pop("scan_kind")
    server.write_json(folder / "capture.json", meta)
    [p] = review.run_once(data, SPEC)
    c = _check(p, "foot_contact")
    assert c["ok"] and "stood on the floor" in c["found"], c["found"]
