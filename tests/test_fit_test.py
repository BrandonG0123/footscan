"""The fit-test sheet (footscan.fit_test): a flat 1.5 mm sheet in the insole's bottom outline, to print before the
insole and lay in the empty shoe. SYNTHETIC feet only (tests/synth.py); no number here is from a person or a print."""

import errno
import json
import os
import re
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest
import shapely
import shapely.affinity
import shapely.ops
import trimesh

import synth
from footscan import bambu, cli, fit_test, insole


@pytest.fixture(scope="module")
def made():
    """Insoles at 275 mm: a right one as footscan insole makes it by default (the designed top, with an arch wall),
    its mirror image, and one without a wall from a left foot of its own."""
    right = insole.from_scan(synth.curved_foot("right", leg=False), "right",
                             insole.InsoleParams(surface="designed", target_length_mm=275.0))
    left = insole.from_scan(synth.curved_foot("left", leg=False), "left", insole.InsoleParams(target_length_mm=275.0))
    return dict(right=right, mirrored=insole.mirrored(right), left=left)


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    """What `footscan insole --pair --trial` writes for a SYNTHETIC foot, 275 mm. Only ever copied."""
    out = tmp_path_factory.mktemp("written")
    synth.curved_foot("right", leg=False).export(out / "foot.stl")
    assert cli.main(["insole", str(out / "foot.stl"), "--foot", "right", "-o", str(out / "files"), "--length", "275",
                     "--pair", "--trial", "--shoes", str(out / "no-shoes")]) == 0
    return out / "files"


@pytest.fixture
def folder(written, tmp_path):
    return Path(shutil.copytree(written, tmp_path / "my-insole"))


def _bottom(V, F):
    """The outline of the triangles lying at the lowest height, found by another way than fit_test's own: the edges
    only one of those triangles has, joined up."""
    flat = F[(V[F][:, :, 2] <= V[:, 2].min() + 1e-6).all(axis=1)]
    edges, times = np.unique(np.sort(np.vstack([flat[:, [0, 1]], flat[:, [1, 2]], flat[:, [2, 0]]]), axis=1), axis=0,
                             return_counts=True)
    parts = shapely.polygonize(list(shapely.linestrings(V[edges[times == 1]][:, :, :2]))).geoms
    assert len(parts) == 1
    return parts[0]


def _apart(a, b) -> float:
    """The furthest any point of either outline lies from the other outline, both ways, looked at every 0.25 mm."""
    def one_way(p, q):
        return float(shapely.distance(shapely.points(shapely.get_coordinates(shapely.segmentize(p.exterior, 0.25))),
                                      q.exterior).max())
    return max(one_way(a, b), one_way(b, a))


def _contents(folder: Path) -> dict:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}


def _sheets(folder: Path) -> list[Path]:
    return sorted(p for p in folder.glob("*fit-test*"))


def _box(size=(100.0, 40.0, 5.0), at=(0.0, 0.0, 0.0), inside_out=False):
    box = trimesh.creation.box(extents=size)
    box.apply_translation(at)
    if inside_out:
        box.invert()
    return box


def _as_insole(mesh, path: Path, foot="right", notes=None) -> Path:
    """Any shape written as footscan insole writes an insole's 3MF."""
    insole.write_3mf(mesh, path, title=path.stem, notes=notes or f"Footscan first-fit insole ({foot} foot). ")
    return path


def _refused(source: Path, capsys, why: str) -> None:
    """The command stops with one plain line that says why, and leaves every file as it was."""
    before = _contents(source.parent)
    capsys.readouterr()
    assert fit_test.main([str(source)]) == 1
    said = capsys.readouterr()
    assert why in said.err and said.err.startswith("fit test: ") and len(said.err.strip().splitlines()) == 1
    assert not said.out and _contents(source.parent) == before


@pytest.mark.parametrize("foot, other", [("right", "left"), ("left", "right")])
def test_the_sheet_beside_each_insole_of_a_pair_is_its_bottom_outline_1_5_mm_thick(made, folder, capsys, foot, other):
    """The whole way, by the two commands."""
    before = _contents(folder)
    assert fit_test.main([str(folder / f"{foot}-insole.3mf")]) == 0
    said = capsys.readouterr().out
    after = _contents(folder)
    (name,) = set(after) - set(before)   # one new file, and the others as they were
    assert {k: after[k] for k in before} == before
    report = json.loads(before[f"{foot}-insole.json"])
    assert re.fullmatch(rf"fit-test-{foot}-{report['length_mm']}x{report['width_mm']}mm-[0-9a-f]{{8}}\.3mf", name)

    sheet, whole = insole.read_3mf(folder / name), insole.read_3mf(folder / f"{foot}-insole.3mf")
    solid = trimesh.Trimesh(sheet["vertices"], sheet["faces"], process=True)
    assert solid.is_watertight and solid.body_count == 1 and solid.volume > 0
    assert set(np.unique(solid.vertices[:, 2])) == {0.0, 1.5}
    got, ins = _bottom(sheet["vertices"], sheet["faces"]), made["right" if foot == "right" else "mirrored"]
    assert _apart(got, ins.surface["outline"]) < 0.5
    assert _apart(got, ins.surface["footprint"]) > 2.0   # which the arch wall, leaning out past the bottom, makes wider
    for origin in ((0.0, 0.0), "center"):
        assert _apart(got, shapely.affinity.scale(ins.surface["outline"], 1.0, -1.0, origin=origin)) > 3.0

    # on the bed where the insole lies, so clear of the edges and the no-print corner as it is
    assert sheet["single"] and sheet["unit"] == "millimeter"
    assert np.allclose(sheet["transform"], whole["transform"], atol=1e-3)
    at = bambu.placed_vertices(sheet["transform"], sheet["vertices"])
    assert at[:, :2].min() > 0 and at[:, :2].max() < 256.0 and at[:, 2].min() == pytest.approx(0.0, abs=1e-4)
    assert shapely.MultiPoint(at[:, :2]).convex_hull.distance(shapely.Polygon(insole.BAMBU_NO_PRINT_CORNER)) > 2.9

    title, notes = sheet["metadata"]["Title"], sheet["metadata"]["Description"]
    assert title.startswith(f"{foot} foot fit test") and f"the {foot} insole" in notes and f"the {foot} insole" in said
    assert other not in title and str(folder / name) in said and "1.5 mm thick" in said
    for must in ("NOT A MEDICAL DEVICE", "not an insole", "never stood or walked on", "100% scale",
                 "take the shoe's own insole out", "flat in the empty shoe", "length and width",
                 "bottom outline only, not the heel cup or an arch wall"):
        assert must in notes and must in said, must
    for claim in ("comfort", "support", "relie", "pain", "correct", "minute", "will fit"):
        assert claim not in notes.lower(), claim


def test_an_insole_without_an_arch_wall_and_a_synthetic_one_are_read_too(made, tmp_path, capsys):
    ins = made["left"]
    insole.write_outputs(ins, tmp_path, "left-insole", "synthetic", synthetic=True)
    assert fit_test.main([str(tmp_path / "left-insole.3mf")]) == 0
    assert capsys.readouterr().out.startswith("SYNTHETIC TEST GEOMETRY, not a foot. flat fit-test sheet for the left ")
    m = insole.read_3mf(_sheets(tmp_path)[0])
    assert _apart(_bottom(m["vertices"], m["faces"]), ins.surface["outline"]) < 0.05
    assert all(m["metadata"][k].startswith("SYNTHETIC TEST GEOMETRY") for k in ("Title", "Description"))


# --- which foot -----------------------------------------------------------------------------------------------------
def test_an_stl_is_refused_and_the_message_names_the_file_to_give(folder, capsys):
    """An STL says no foot itself: with the left insole's .json beside it, a right one would come out as a left."""
    shutil.copyfile(folder / "left-insole.json", folder / "right-insole.json")
    _refused(folder / "right-insole.stl", capsys, "an STL doesn't say which foot it is for: give the insole's .3mf")
    assert fit_test.main([str(folder / "right-insole.stl")]) == 1
    assert "(right-insole.3mf)" in capsys.readouterr().err


def test_the_foot_is_the_one_the_3mf_names_whatever_lies_beside_it(folder):
    shutil.copyfile(folder / "left-insole.json", folder / "right-insole.json")
    assert fit_test.main([str(folder / "right-insole.3mf")]) == 0
    assert _sheets(folder)[0].name.startswith("fit-test-right-")


def test_anything_but_a_whole_insole_as_footscan_wrote_it_is_refused(folder, capsys):
    (folder / "junk.3mf").write_text("my own notes", encoding="utf-8")
    _as_insole(_box(), folder / "no-foot.3mf", notes="Footscan first-fit insole.")
    _as_insole(_box(), folder / "other.3mf", notes="A box. Footscan first-fit insole (right foot).")
    model = zipfile.ZipFile(folder / "right-insole.3mf").read("3D/3dmodel.model").decode()
    with zipfile.ZipFile(folder / "saved-by-a-slicer.3mf", "w") as z:
        z.writestr("3D/3dmodel.model", model.replace('"Application">footscan<', '"Application">BambuStudio-02.03<'))
    (folder / "a folder.3mf").mkdir()
    (folder / "a folder.3mf").rename(folder.parent / "a folder.3mf")
    for name, why in (("right-insole-arch-trial.3mf", "isn't a whole insole"), ("no-foot.3mf", "isn't a whole insole"),
                      ("other.3mf", "isn't a whole insole"), ("saved-by-a-slicer.3mf", "isn't a whole insole"),
                      ("junk.3mf", "not a 3MF file this can read"), ("missing.3mf", "no such file"),
                      ("../a folder.3mf", "no such file"), ("right-insole.json", "give the insole's .3mf")):
        before = _contents(folder)
        assert fit_test.main([str(folder / name)]) == 1
        said = capsys.readouterr()
        assert why in said.err and len(said.err.strip().splitlines()) == 1 and not said.out, name
        assert ".stl" not in said.err   # this can't take one: it isn't the file to give instead
        assert _contents(folder) == before
    assert fit_test.main([str(folder / "right-insole.3mf")]) == 0
    _refused(_sheets(folder)[0], capsys, "isn't a whole insole")   # a sheet isn't one either


# --- the mesh -------------------------------------------------------------------------------------------------------
def _with_faces(faces, vertices=None):
    return trimesh.Trimesh(_box().vertices if vertices is None else vertices, faces, process=False)


def _flap():
    """The box with a flat triangle reaching 20 mm out from its bottom edge, there twice, once each way round: every
    edge is still walked as often one way as the other."""
    box = _box()
    V = np.vstack([box.vertices, (70.0, 0.0, -2.5)])
    a, b = (int(np.flatnonzero((V == (50.0, y, -2.5)).all(axis=1))[0]) for y in (-20.0, 20.0))
    return _with_faces(np.vstack([box.faces, (a, b, 8), (b, a, 8)]), V)


def _loose_flap():
    """The box, and beside it a flat triangle there twice, once each way round: closed, with nothing inside."""
    V = np.vstack([_box().vertices, [(60.0, 0.0, -2.5), (70.0, 0.0, -2.5), (60.0, 5.0, -2.5)]])
    return _with_faces(np.vstack([_box().faces, (8, 9, 10), (8, 10, 9)]), V)


@pytest.mark.parametrize("mesh, why", [
    pytest.param(_flap(), "isn't closed, or has a triangle twice", id="a flap, doubled"),
    pytest.param(_loose_flap(), "more than one solid", id="a loose flap, doubled"),
    pytest.param(_with_faces(_box().faces[1:]), "isn't closed", id="a triangle missing"),
    pytest.param(_with_faces(np.vstack([_box().faces, _box().faces[:1]])), "a triangle twice", id="a triangle twice"),
    pytest.param(_with_faces(np.vstack([_box().faces[:1, ::-1], _box().faces[1:]])), "the wrong way", id="one turned"),
    pytest.param(_box(inside_out=True), "no solid in it", id="all inside out"),
    pytest.param(_with_faces([(0, 1, 2), (0, 2, 1)]), "no solid in it", id="no volume"),
    pytest.param(_box() + _box((0.5, 0.5, 5.0), (80.0, 0.0, 0.0)), "more than one solid", id="a speck beside it"),
    pytest.param(_box() + _box(at=(0.0, 40.001, 0.0)), "more than one solid", id="two a hair apart"),
    pytest.param(_box() + _box(at=(0.0, 0.0, 20.0)), "more than one solid", id="one above it"),
    pytest.param(_box() + _box((10.0, 10.0, 5.0), (55.0, 25.0, 5.0)), "more than one solid", id="meeting at a corner"),
    pytest.param(_box() + _box(at=(0.0, 60.0, 1.0), inside_out=True), "more than one solid", id="one inside out"),
    pytest.param(_box() + _box((9.0, 9.0, 1.0), inside_out=True), "or a hollow", id="a hollow"),
    pytest.param(trimesh.creation.icosphere(radius=20.0), "no flat bottom", id="no flat bottom"),
])
def test_a_mesh_that_is_not_one_whole_solid_with_a_flat_bottom_is_refused(tmp_path, capsys, mesh, why):
    _refused(_as_insole(mesh, tmp_path / "x.3mf"), capsys, why)


def test_a_flat_bottom_in_two_places_under_one_solid_is_refused(tmp_path, capsys):
    bridge = trimesh.creation.extrude_polygon(shapely.box(0, 0, 100, 5) - shapely.box(48, 0, 52, 2), 40.0)
    bridge.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0)))
    _refused(_as_insole(bridge, tmp_path / "x.3mf"), capsys, "its flat bottom isn't one piece")


def _with_hole(width: float, sloping: bool = False):
    """The box with a square hole ``width`` wide in its bottom, 2 mm deep, upright or narrowing to a point."""
    import manifold3d as m3

    tool = (m3.Manifold.cylinder(2.0, width / 2 ** 0.5, 0.0, 4) if sloping else
            m3.Manifold.cube((width, width, 2.0), True).translate((0, 0, 1.0)))
    m = (m3.Manifold.cube((100, 40, 5), True).translate((0, 0, 2.5)) - tool.translate((10, 5, 0))).to_mesh()
    return trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), process=False)


@pytest.mark.parametrize("width", [10.0, 0.7, 0.01])
@pytest.mark.parametrize("sloping", [False, True], ids=["upright", "sloping"])
def test_a_hole_in_the_bottom_is_refused_however_small(tmp_path, capsys, width, sloping):
    _refused(_as_insole(_with_hole(width, sloping), tmp_path / "x.3mf"), capsys, "its flat bottom has a hole in it")


@pytest.mark.parametrize("width", [2.0, 0.05])
def test_a_hole_in_a_real_insoles_bottom_is_refused_up_to_3_mm_from_the_arch_wall(made, tmp_path, capsys, width):
    """Nearer than about 2 mm it can pass for a dent in the edge (docs/insole.md says so)."""
    import manifold3d as m3

    ins = made["right"]
    V, F, outline = ins.mesh.vertices, ins.mesh.faces, ins.surface["outline"]
    wall = ins.surface["footprint"].difference(outline.buffer(0.1))
    beside = min(shapely.points(shapely.get_coordinates(outline.exterior.segmentize(1.0))), key=wall.centroid.distance)
    at = shapely.ops.nearest_points(outline.buffer(-3.0 - width / 2).exterior, beside)[0]
    cut = m3.Manifold.cylinder(1.0, width / 2, width / 2, 16).translate((at.x, at.y, V[:, 2].min()))
    m = (m3.Manifold(m3.Mesh64(np.asarray(V), np.asarray(F).astype(np.uint64))) - cut).to_mesh64()
    holed = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts).astype(int), process=False)
    _refused(_as_insole(holed, tmp_path / "x.3mf"), capsys, "its flat bottom has a hole in it")


@pytest.mark.parametrize("pattern, by, why", [
    (r'v1="\d+"', 'v1="8"', "names a point that isn't there"),   # the box's points are 0 to 7
    (r'v1="\d+"', 'v1="-1"', "names a point that isn't there"),
    (r'v1="\d+"', 'v1="99999999999999999999"', "names a point that isn't there"),   # too big for a 64-bit number
    (r'<vertex x="[^"]+"', '<vertex x="nan"', "isn't at a real place"),
    (r'<vertex x="[^"]+"', "<vertex", "not a file this can read"),
    (r"<triangle .*/>(?=</triangles>)", "", "no solid in it"),
    (r'transform="[^"]+"', 'transform="1 0 0"', "not a file this can read"),
    (r' transform="[^"]+"', "", "isn't a whole insole"),
])
def test_a_damaged_3mf_is_refused_in_one_plain_line(tmp_path, capsys, pattern, by, why):
    whole, damaged = _as_insole(_box(), tmp_path / "whole.3mf"), tmp_path / "damaged.3mf"
    model, changed = re.subn(pattern, by, zipfile.ZipFile(whole).read("3D/3dmodel.model").decode(), count=1)
    assert changed == 1
    with zipfile.ZipFile(damaged, "w") as z:
        z.writestr("3D/3dmodel.model", model)
    _refused(damaged, capsys, why)


# --- the files ------------------------------------------------------------------------------------------------------
def test_a_sheet_made_again_is_left_as_it_is_and_one_changed_since_is_never_written_over(folder, capsys):
    source = folder / "right-insole.3mf"
    assert fit_test.main([str(source)]) == 0
    (sheet,) = _sheets(folder)
    before, stamp = _contents(folder), sheet.stat().st_mtime_ns
    capsys.readouterr()
    assert fit_test.main([str(source)]) == 0
    assert f"there already, the same: {sheet}" in capsys.readouterr().out
    assert _contents(folder) == before and sheet.stat().st_mtime_ns == stamp
    with zipfile.ZipFile(sheet, "a") as z:   # someone's own notes in it, the model as it was
        z.writestr("my-notes.txt", "tried in the left shoe")
    _refused(source, capsys, f"{sheet.name} is there already with something else in it")


def test_a_link_at_the_sheets_name_is_left_alone_and_nothing_is_written_through_it(folder, capsys):
    source = folder / "right-insole.3mf"
    assert fit_test.main([str(source)]) == 0
    (sheet,) = _sheets(folder)
    elsewhere = folder.parent / "elsewhere.3mf"
    sheet.unlink()
    sheet.symlink_to(elsewhere)   # it leads nowhere
    capsys.readouterr()
    assert fit_test.main([str(source)]) == 1
    assert "is there already with something else in it" in capsys.readouterr().err
    assert sheet.is_symlink() and not elsewhere.exists()


def test_an_insole_made_again_longer_gets_a_sheet_of_its_own_and_the_others_are_only_listed(folder, capsys):
    source = folder / "right-insole.3mf"
    assert fit_test.main([str(source)]) == 0
    (old,) = _sheets(folder)
    was, said = old.read_bytes(), capsys.readouterr().out
    assert "other fit-test files" not in said
    longer = insole.from_scan(synth.curved_foot("right", leg=False), "right",
                              insole.InsoleParams(surface="designed", target_length_mm=290.0))
    insole.write_outputs(longer, folder, "right-insole", "synthetic")
    assert fit_test.main([str(source)]) == 0
    (new,) = set(_sheets(folder)) - {old}
    assert "-275.2x" in old.name and "-290.1x" in new.name and old.read_bytes() == was
    assert f"written: {new}\n  other fit-test files in this folder: {old.name}\n" in capsys.readouterr().out
    shutil.copyfile(new, folder / "fit-test-copy.3mf")   # as good as the one it was copied from
    assert fit_test.main([str(source)]) == 0
    said = capsys.readouterr().out
    assert f"  other fit-test files in this folder: fit-test-copy.3mf, {old.name}\n" in said and " not: " not in said


def test_an_insole_replaced_while_its_sheet_is_made_stops_it_and_nothing_new_is_written(folder, capsys, monkeypatch):
    source, load = folder / "right-insole.3mf", bambu._load_insole

    def replaced_after(path, **k):
        got = load(path, **k)
        shutil.copyfile(folder / "left-insole.3mf", source)
        return got
    monkeypatch.setattr(bambu, "_load_insole", replaced_after)
    assert fit_test.main([str(source)]) == 1
    said = capsys.readouterr()
    assert "right-insole.3mf: it changed while its sheet was being made" in said.err and not said.out
    assert not _sheets(folder)


def test_a_sheet_that_cannot_be_written_whole_leaves_no_half_file(folder, capsys, monkeypatch):
    before, real = _contents(folder), Path.write_bytes

    def no_room(path, data):
        if path.parent.parent == folder:
            real(path, data[:100])
            raise OSError("no room")
        return real(path, data)
    monkeypatch.setattr(Path, "write_bytes", no_room)
    assert fit_test.main([str(folder / "right-insole.3mf")]) == 1
    assert capsys.readouterr().err == "fit test: no room\n" and _contents(folder) == before


@pytest.mark.parametrize("fails", ["writing", "naming"])
def test_a_file_another_program_puts_at_the_sheets_name_meanwhile_is_never_touched(folder, capsys, monkeypatch, fails):
    source = folder / "right-insole.3mf"
    assert fit_test.main([str(source)]) == 0
    (sheet,) = _sheets(folder)
    sheet.unlink()
    capsys.readouterr()
    write, link = Path.write_bytes, os.link

    def writing(path, data):
        write(path, data[:100] if path.parent.parent == folder else data)
        if path.parent.parent == folder:
            write(sheet, b"somebody else's")
            raise OSError("no room")

    def naming(a, b):
        write(sheet, b"somebody else's")
        return link(a, b)
    if fails == "writing":
        monkeypatch.setattr(Path, "write_bytes", writing)
    else:
        monkeypatch.setattr(os, "link", naming)
    assert fit_test.main([str(source)]) == 1
    said = "no room" if fails == "writing" else "is there already with something else in it"
    assert said in capsys.readouterr().err and sheet.read_bytes() == b"somebody else's"
    assert not list(folder.glob(".fit-test-*"))


def test_on_a_drive_without_hard_links_the_sheet_is_written_and_a_file_that_is_there_is_left_alone(folder, capsys, monkeypatch):
    def none(a, b):
        raise OSError(errno.ENOTSUP, "Operation not supported")
    source = folder / "right-insole.3mf"
    assert fit_test.main([str(source)]) == 0
    (sheet,) = _sheets(folder)
    whole = sheet.read_bytes()
    sheet.unlink()
    monkeypatch.setattr(os, "link", none)
    assert fit_test.main([str(source)]) == 0
    assert sheet.read_bytes() == whole and "written: " in capsys.readouterr().out
    assert fit_test.main([str(source)]) == 0
    assert "there already, the same" in capsys.readouterr().out
    sheet.write_bytes(b"somebody else's")
    _refused(source, capsys, f"{sheet.name} is there already with something else in it")
    assert sheet.read_bytes() == b"somebody else's" and not list(folder.glob(".fit-test-*"))


def test_two_outlines_of_the_same_length_and_width_get_different_names(tmp_path):
    cut = shapely.box(0, 0, 100, 40) - shapely.box(0, 0, 5, 5)
    for k, plan in enumerate((shapely.box(0, 0, 100, 40), cut)):
        source = _as_insole(trimesh.creation.extrude_polygon(plan, 5.0), tmp_path / f"{k}.3mf")
        assert fit_test.main([str(source)]) == 0
    names = [p.name for p in _sheets(tmp_path)]
    assert len(names) == 2 and all(n.startswith("fit-test-right-100.0x40.0mm-") for n in names)


def test_asking_the_command_for_help_is_not_an_error(capsys):
    with pytest.raises(SystemExit) as left:
        fit_test.main(["--help"])
    said = capsys.readouterr()
    assert left.value.code == 0 and not said.err
    text = " ".join(said.out.split())
    assert "NOT A MEDICAL DEVICE and not an insole" in text and "at 100% scale" in text
