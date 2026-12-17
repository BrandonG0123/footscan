"""Bambu Studio TPU project files: the shape goes in unchanged, the settings name Bambu's own presets."""
import json
import zipfile

import numpy as np
import pytest
import trimesh

from footscan import bambu
from footscan.insole import write_3mf


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


@pytest.fixture
def profiles(tmp_path):
    """A small stand-in for Bambu Studio's BBL profile folder, shaped like the real one."""
    root = tmp_path / "BBL"
    _write(root / "machine" / "fdm_machine_common.json",
           {"name": "fdm_machine_common", "from": "system", "instantiation": "false",
            "printable_area": ["0x0", "100x0", "100x100", "0x100"], "machine_start_gcode": "OLD", "nozzle_diameter": ["0.4"]})
    _write(root / "machine" / "fdm_bbl_template.json",
           {"name": "fdm_bbl_template", "from": "system", "instantiation": "false", "machine_start_gcode": "G28 ; home"})
    _write(root / "machine" / "Bambu Lab X1 Carbon 0.4 nozzle.json",
           {"name": "Bambu Lab X1 Carbon 0.4 nozzle", "inherits": "fdm_machine_common", "include": ["fdm_bbl_template"],
            "from": "system", "instantiation": "true", "printer_model": "Bambu Lab X1 Carbon",
            "printable_area": ["0x0", "256x0", "256x256", "0x256"], "bed_exclude_area": ["0x0", "18x0", "18x28", "0x28"],
            "default_print_profile": "0.20mm Standard @BBL X1C"})
    _write(root / "machine" / "Bambu Lab A1 0.4 nozzle.json",
           {"name": "Bambu Lab A1 0.4 nozzle", "inherits": "fdm_machine_common", "from": "system",
            "instantiation": "true", "printable_area": ["0x0", "256x0", "256x256", "0x256"]})
    _write(root / "process" / "fdm_process_common.json",
           {"name": "fdm_process_common", "from": "system", "instantiation": "false", "wall_loops": "2",
            "sparse_infill_pattern": "grid", "sparse_infill_density": "15%", "layer_height": "0.2"})
    speeds = {k: ["200", "350"] for k in ("outer_wall_speed", "inner_wall_speed", "sparse_infill_speed",
                                         "internal_solid_infill_speed", "top_surface_speed", "gap_infill_speed",
                                         "initial_layer_speed", "initial_layer_infill_speed", "bridge_speed")}
    _write(root / "process" / "0.20mm Standard @BBL X1C.json",
           {"name": "0.20mm Standard @BBL X1C", "inherits": "fdm_process_common", "from": "system",
            "instantiation": "true", "print_extruder_variant": ["Direct Drive Standard", "Direct Drive High Flow"],
            "compatible_printers": ["Bambu Lab X1 Carbon 0.4 nozzle"], **speeds})
    _write(root / "filament" / "Bambu TPU 95A HF @BBL X1C.json",
           {"name": "Bambu TPU 95A HF @BBL X1C", "from": "system", "instantiation": "true", "filament_id": "GFU00",
            "filament_type": ["TPU"], "nozzle_temperature": ["230", "230"], "hot_plate_temp": ["35"],
            "filament_max_volumetric_speed": ["3.6", "3.6"],
            "filament_extruder_variant": ["Direct Drive Standard", "Direct Drive High Flow"],
            "compatible_printers": ["Bambu Lab X1 Carbon 0.4 nozzle"]})
    return root


X1C = dict(printer="Bambu Lab X1 Carbon 0.4 nozzle", process="0.20mm Standard @BBL X1C",
           filament="Bambu TPU 95A HF @BBL X1C")


def _insole_like(length=275.0, width=100.0, height=6.0):
    """A sole-sized flat oval, bottom on z = 0 (placement and size checks need the size, not a foot's shape).

    Rounded ends like a real insole: a 275 mm rectangle wouldn't fit a 256 mm bed even turned, an oval does.
    """
    oval = trimesh.creation.cylinder(radius=0.5, height=1.0, sections=96)
    oval.apply_scale([length, width, height])
    oval.apply_translation([length / 2 - 3, 0, height / 2])
    return oval


def test_project_keeps_the_insole_exactly_its_size_and_lays_it_flat_on_the_bed(tmp_path, profiles):
    box = _insole_like()
    src = tmp_path / "left-insole.3mf"
    write_3mf(box, src, title="left-insole", notes="NOT A MEDICAL DEVICE.")
    out = tmp_path / "left-insole-tpu.3mf"
    info = bambu.tpu_project(src, out, profiles, bed_type="High Temp Plate", **X1C)

    r = bambu.read_project(out)
    assert np.allclose(r["vertices"], box.vertices, atol=1e-3)  # the mesh itself is untouched
    assert len(r["faces"]) == len(box.faces)
    M = np.asarray(r["transform"]).reshape(4, 3)[:3]
    assert np.allclose(M @ M.T, np.eye(3), atol=1e-5) and np.isclose(np.linalg.det(M), 1.0)  # a turn, no scaling
    placed = bambu.placed_vertices(r["transform"], r["vertices"])
    assert np.isclose(np.ptp(placed[:, 2]), 6.0) and np.isclose(placed[:, 2].min(), 0.0, atol=1e-6)
    assert np.isclose(np.ptp(r["vertices"][:, 0]), 275.0) and info["length_mm"] == 275.0
    # 275 mm doesn't lie straight on a 256 mm bed: turned, inside the bed, clear of the front-left no-print corner
    assert info["angle_deg"] != 0.0
    assert placed[:, :2].min() >= 3.0 - 1e-6 and placed[:, :2].max() <= 253.0 + 1e-6
    assert not np.any((placed[:, 0] < 18 + 3) & (placed[:, 1] < 28 + 3))


def test_project_settings_name_bambus_presets_and_list_only_the_tpu_process_changes(tmp_path, profiles):
    out = tmp_path / "insole.3mf"
    bambu.tpu_project(_stl(tmp_path), out, profiles,
                      bed_type="High Temp Plate", **X1C)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        model = z.read("3D/3dmodel.model").decode()
    for part in ("3D/3dmodel.model", "3D/Objects/object_1.model", "Metadata/project_settings.config",
                 "Metadata/model_settings.config", "[Content_Types].xml", "_rels/.rels"):
        assert part in names
    # Bambu Studio only loads a project's settings when the file says Bambu Studio made it
    assert ">BambuStudio-02.04.00.70</metadata>" in model

    cfg = bambu.read_project(out)["config"]
    assert cfg["printer_settings_id"] == X1C["printer"] and cfg["print_settings_id"] == X1C["process"]
    assert cfg["filament_settings_id"] == [X1C["filament"]] and cfg["filament_ids"] == ["GFU00"]
    assert cfg["curr_bed_type"] == "High Temp Plate"
    assert cfg["different_settings_to_system"] == [";".join(sorted(bambu.TPU_INSOLE_PROCESS)), "", ""]
    assert cfg["wall_loops"] == "3" and cfg["sparse_infill_pattern"] == "gyroid" and cfg["sparse_infill_density"] == "20%"
    assert cfg["outer_wall_speed"] == ["25", "25"]  # every nozzle kind gets the slow speed
    assert cfg["sparse_infill_speed"] == ["40", "40"]
    # the filament and printer presets go in as Bambu ships them
    assert cfg["nozzle_temperature"] == ["230", "230"] and cfg["hot_plate_temp"] == ["35"]
    assert cfg["filament_self_index"] == ["1", "1"]
    assert cfg["layer_height"] == "0.2"


def _stl(tmp_path):
    p = tmp_path / "insole.stl"
    _insole_like().export(p)
    return p


def test_a_preset_takes_its_parent_first_then_its_templates_then_its_own_values(profiles):
    m = bambu.flatten_preset(profiles, "machine", X1C["printer"])
    assert m["machine_start_gcode"] == "G28 ; home"  # template beats parent
    assert m["printable_area"] == ["0x0", "256x0", "256x256", "0x256"]  # own value beats both
    assert m["nozzle_diameter"] == ["0.4"]  # inherited


def test_a_filament_or_process_made_for_another_printer_is_refused(profiles):
    with pytest.raises(ValueError, match="not made for"):
        bambu.project_config(profiles, "Bambu Lab A1 0.4 nozzle", X1C["process"], X1C["filament"],
                             bed_type="Textured PEI Plate")


def test_a_change_that_is_not_a_process_setting_is_refused(profiles):
    with pytest.raises(KeyError, match="not process settings"):
        bambu.project_config(profiles, **X1C, bed_type="Textured PEI Plate", changes={"nozzle_temperature": "250"})


def test_an_insole_too_long_for_the_bed_is_refused_rather_than_scaled(tmp_path, profiles):
    with pytest.raises(ValueError, match="doesn't fit"):
        bambu.place_on_bed(_insole_like(length=380.0).vertices, ["0x0", "256x0", "256x256", "0x256"])


def test_the_printers_no_print_corner_is_kept_clear(profiles):
    """X1/P1 printers keep a front-left corner for the nozzle wipe and flow check; the insole turns away from it."""
    V = _insole_like().vertices
    corner = ["0x0", "70x0", "70x70", "0x70"]  # larger than a real one, so the plain diagonal would hit it
    placement = bambu.place_on_bed(V, ["0x0", "256x0", "256x256", "0x256"], corner, clearance=3.0)
    placed = bambu.placed_vertices(placement["transform"], V)
    assert not np.any((placed[:, 0] < 73) & (placed[:, 1] < 73))
    assert placement["room_mm"] >= 3.0


def test_a_printer_that_lists_its_no_print_area_as_blank_or_one_point_has_none(profiles):
    """A profile without a no-print area may still carry the key: [""] or a lone "0x0". Neither is an area, and
    neither should stop the project being made."""
    V, bed = _insole_like().vertices, ["0x0", "256x0", "256x256", "0x256"]
    none = bambu.place_on_bed(V, bed, [])
    for listed in ([""], ["0x0"], ["", " "]):
        at = bambu.place_on_bed(V, bed, listed)
        assert at["angle_deg"] == none["angle_deg"] and at["room_mm"] == none["room_mm"]


def test_an_insole_file_that_isnt_there_is_called_missing_not_unreadable(tmp_path, profiles, capsys):
    gone = tmp_path / "right-insole.3mf"
    with pytest.raises(FileNotFoundError, match="no such file"):
        bambu.tpu_project(gone, tmp_path / "p.3mf", profiles, bed_type="High Temp Plate", **X1C)
    with pytest.raises(SystemExit):
        bambu.main([str(gone), "-o", str(tmp_path / "p.3mf"), "--profiles", str(profiles)])
    err = capsys.readouterr().err
    assert "no such file" in err and "not a 3MF file this can read" not in err


def test_a_pair_goes_on_two_plates_of_one_project_each_insole_unchanged(tmp_path, profiles):
    """Left on plate 1, right on plate 2: Bambu puts an object on a plate by where it lies, plates a bed + 1/5 apart."""
    left, right = _insole_like(), _insole_like(length=270.0)
    right.apply_scale([1, -1, 1])  # a mirror, like a right insole made from a left
    paths = []
    for name, m in (("left", left), ("right", right)):
        paths.append(tmp_path / f"{name}.stl")
        m.export(paths[-1])
    out = tmp_path / "pair.3mf"
    info = bambu.tpu_project(paths, out, profiles, bed_type="High Temp Plate", **X1C)

    r = bambu.read_project(out)
    assert [p["plate"] for p in info["plates"]] == [1, 2]
    assert [p["length_mm"] for p in info["plates"]] == [275.0, 270.0]
    assert r["model_settings"].count("<plate>") == 2
    stride = 256 * 1.2
    for k, (part, src) in enumerate(zip(r["parts"], (left, right))):
        # the same points (an STL round trip may list them in another order)
        got, want = part["vertices"], np.asarray(src.vertices)
        order = lambda v: v[np.lexsort(np.round(v, 2).T + 0.0)]  # noqa: E731
        assert len(got) == len(want) and np.allclose(order(got), order(want), atol=1e-3)
        placed = bambu.placed_vertices(part["transform"], part["vertices"])
        on_plate = placed[:, :2] - [k * stride, 0]
        assert on_plate.min() >= 3.0 - 1e-6 and on_plate.max() <= 253.0 + 1e-6, k
        assert np.isclose(placed[:, 2].min(), 0.0, atol=1e-6)


def test_a_slower_spool_lowers_the_filament_flow_limit_and_lists_it_as_a_filament_change(tmp_path, profiles):
    (profiles / "filament" / "Bambu TPU 95A HF @BBL X1C.json").write_text(json.dumps({
        "name": "Bambu TPU 95A HF @BBL X1C", "from": "system", "instantiation": "true", "filament_id": "GFU00",
        "filament_max_volumetric_speed": ["12", "12"], "nozzle_temperature": ["230", "230"],
        "filament_extruder_variant": ["Direct Drive Standard", "Direct Drive High Flow"],
        "compatible_printers": ["Bambu Lab X1 Carbon 0.4 nozzle"]}))
    cfg = bambu.project_config(profiles, **X1C, bed_type="High Temp Plate",
                               filament_changes={"filament_max_volumetric_speed": "2.5"})
    assert cfg["filament_max_volumetric_speed"] == ["2.5", "2.5"]
    assert cfg["different_settings_to_system"][1] == "filament_max_volumetric_speed"
    assert cfg["nozzle_temperature"] == ["230", "230"]
    with pytest.raises(KeyError, match="not filament settings"):
        bambu.project_config(profiles, **X1C, bed_type="High Temp Plate", filament_changes={"wall_loops": "4"})


def _plain_3mf(tmp_path, name, mesh=None):
    path = tmp_path / name
    write_3mf(mesh if mesh is not None else _insole_like(), path, name, f"Footscan first-fit insole (test). {bambu.SAFETY_NOTE}")
    return path


def test_leaving_off_the_project_name_never_overwrites_an_insole_file(tmp_path, profiles):
    """The project is always -o: the old 'last file is the output' form replaced right-insole.3mf with a project
    holding only the left. An input, a plain insole 3MF, or a non-.3mf can't be the output either."""
    left, right = _plain_3mf(tmp_path, "left-insole.3mf"), _plain_3mf(tmp_path, "right-insole.3mf")
    before = right.read_bytes()
    with pytest.raises(SystemExit):
        bambu.main([str(left), str(right), "--profiles", str(profiles)])  # no -o
    for out in (right, tmp_path / "pair.stl"):
        with pytest.raises(SystemExit):
            bambu.main([str(left), "-o", str(out), "--profiles", str(profiles)])
    with pytest.raises(ValueError, match="isn't a project this wrote"):
        bambu.tpu_project([left], right, profiles, bed_type="High Temp Plate", **X1C)
    assert right.read_bytes() == before and not (tmp_path / "pair.stl").exists()

    out = tmp_path / "pair.3mf"
    assert bambu.main([str(left), str(right), "-o", str(out), "--profiles", str(profiles)]) == 0
    assert len(bambu.read_project(out)["parts"]) == 2
    assert bambu.main([str(left), "-o", str(out), "--profiles", str(profiles)]) == 0  # an earlier project: replaced


def test_more_than_two_insoles_are_refused_before_any_is_read(tmp_path, profiles, monkeypatch):
    paths = [_plain_3mf(tmp_path, f"{n}.3mf") for n in "abc"]
    read = []
    monkeypatch.setattr(bambu, "_load_insole", lambda p: read.append(p))
    with pytest.raises(ValueError, match="one to 2 insole files"):
        bambu.tpu_project(paths, tmp_path / "out.3mf", profiles, bed_type="High Temp Plate", **X1C)
    with pytest.raises(SystemExit):
        bambu.main([*map(str, paths), "-o", str(tmp_path / "out.3mf"), "--profiles", str(profiles)])
    assert read == []


def test_a_flow_cap_of_zero_or_less_is_refused_not_ignored(tmp_path, profiles, capsys):
    src = _plain_3mf(tmp_path, "right-insole.3mf")
    for bad in ("0", "-1", "250"):
        with pytest.raises(SystemExit):
            bambu.main([str(src), "-o", str(tmp_path / "p.3mf"), "--profiles", str(profiles), "--max-flow", bad])
        assert "--max-flow must be more than 0" in capsys.readouterr().err
    assert not (tmp_path / "p.3mf").exists()


def test_a_project_from_an_stl_still_says_it_is_not_a_medical_device(tmp_path, profiles):
    src = tmp_path / "right-insole.stl"
    _insole_like().export(src)
    out = tmp_path / "right-tpu.3mf"
    bambu.tpu_project(src, out, profiles, bed_type="High Temp Plate", **X1C)
    description = bambu.read_project(out)["metadata"]["Description"]
    assert "NOT A MEDICAL DEVICE" in description and "clinician" in description
    # from footscan's 3MF, its own note is kept, not repeated
    out3 = tmp_path / "from-3mf.3mf"
    bambu.tpu_project(_plain_3mf(tmp_path, "r.3mf"), out3, profiles, bed_type="High Temp Plate", **X1C)
    assert bambu.read_project(out3)["metadata"]["Description"].count(bambu.SAFETY_NOTE) == 1


def test_max_flow_only_ever_lowers_the_filaments_own_limit(tmp_path, profiles):
    """25 typed for 2.5 would let soft TPU be pushed faster than its profile allows (it buckles)."""
    with pytest.raises(ValueError, match="only lowers the filament's own limit"):
        bambu.project_config(profiles, X1C["printer"], X1C["process"], X1C["filament"], bed_type="High Temp Plate",
                             filament_changes={"filament_max_volumetric_speed": "25"})


def test_only_the_whole_safety_note_counts_as_the_projects_safety_note(tmp_path, profiles):
    """A 3MF whose notes only say "NOT A MEDICAL DEVICE" still gets the break-in and clinician lines."""
    src = tmp_path / "r.3mf"
    write_3mf(_insole_like(), src, title="r", notes="NOT A MEDICAL DEVICE. test")
    out = tmp_path / "p.3mf"
    bambu.tpu_project(src, out, profiles, bed_type="High Temp Plate", **X1C)
    description = bambu.read_project(out)["metadata"]["Description"]
    assert "Walking-only break-in" in description and "clinician" in description


def test_an_stl_of_synthetic_geometry_keeps_its_label_and_two_insoles_for_one_foot_are_refused(tmp_path, profiles):
    """An STL carries no notes: the <name>.json footscan insole writes beside it says synthetic and which foot."""
    for name, foot in (("left", "right"), ("right", "right")):
        _insole_like().export(tmp_path / f"{name}.stl")
        (tmp_path / f"{name}.json").write_text(json.dumps({"synthetic": True, "foot": foot}), encoding="utf-8")
    out = tmp_path / "p.3mf"
    bambu.tpu_project(tmp_path / "right.stl", out, profiles, bed_type="High Temp Plate", **X1C)
    meta = bambu.read_project(out)["metadata"]
    assert meta["Title"].startswith("SYNTHETIC TEST GEOMETRY") and "(right foot)" in meta["Description"]
    with pytest.raises(ValueError, match="both insoles are for the right foot"):
        bambu.tpu_project([tmp_path / "left.stl", tmp_path / "right.stl"], tmp_path / "pair.3mf", profiles,
                          bed_type="High Temp Plate", **X1C)


def test_presets_kept_in_bambus_sub_folders_are_found_through_its_index(tmp_path, profiles):
    """Bambu's BBL.json lists each preset's file: many are in sub-folders (filament/P1P/...), and a name with a
    "/" is kept under another file name."""
    _write(profiles / "filament" / "P1P" / "Bambu TPU 95A @BBL P1P.json",
           {"name": "Bambu TPU 95A @BBL P1P", "from": "system", "instantiation": "true", "nozzle_temperature": ["225"]})
    _write(profiles / "filament" / "Bambu Support For PA PET @base.json",
           {"name": "Bambu Support For PA/PET @base", "from": "system", "instantiation": "false"})
    _write(profiles.parent / "BBL.json", {"name": "BBL", "filament_list": [
        {"name": "Bambu TPU 95A @BBL P1P", "sub_path": "filament/P1P/Bambu TPU 95A @BBL P1P.json"},
        {"name": "Bambu Support For PA/PET @base", "sub_path": "filament/Bambu Support For PA PET @base.json"}]})
    assert bambu.flatten_preset(profiles, "filament", "Bambu TPU 95A @BBL P1P")["nozzle_temperature"] == ["225"]
    assert bambu.flatten_preset(profiles, "filament", "Bambu Support For PA/PET @base")["name"].endswith("PA/PET @base")
    assert bambu.flatten_preset(profiles, "machine", X1C["printer"])["printer_model"] == "Bambu Lab X1 Carbon"
    (profiles.parent / "BBL.json").unlink()  # no index: found by the name inside the file
    assert bambu.flatten_preset(profiles, "filament", "Bambu TPU 95A @BBL P1P")["nozzle_temperature"] == ["225"]
    with pytest.raises(FileNotFoundError, match="no filament preset"):
        bambu.flatten_preset(profiles, "filament", "No Such TPU")


def test_the_plain_3mf_keeps_clear_of_the_x1_no_print_corner_too(tmp_path):
    """footscan insole's own 3MF is placed by the same search as the Bambu project: a 275 mm insole that has to
    turn to fit a 256 mm bed turns away from the 18 x 28 mm corner an X1/P1 wipes its nozzle in."""
    from footscan.insole import BAMBU_NO_PRINT_CORNER, read_3mf

    path = _plain_3mf(tmp_path, "long.3mf")
    m = read_3mf(path)
    placed = bambu.placed_vertices(m["transform"], m["vertices"])
    x1, y1 = np.max(BAMBU_NO_PRINT_CORNER, axis=0)
    assert not np.any((placed[:, 0] < x1 + 3) & (placed[:, 1] < y1 + 3))
    assert placed[:, :2].min() >= 3.0 - 1e-6 and placed[:, :2].max() <= 253.0 + 1e-6
    assert np.isclose(np.ptp(m["vertices"][:, 0]), 275.0, atol=0.01)  # turned and moved only


def test_another_bambu_project_is_never_replaced_by_an_insole_project(tmp_path, profiles):
    """Every Bambu Studio project has Metadata/project_settings.config, so that alone let -o replace someone's
    unrelated project. Only a project this wrote (Designer footscan) may be replaced."""
    left = _plain_3mf(tmp_path, "left-insole.3mf")
    other = tmp_path / "bracket.3mf"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("3D/3dmodel.model", '<?xml version="1.0"?><model xmlns="http://schemas.microsoft.com/'
                   '3dmanufacturing/core/2015/02"><metadata name="Application">BambuStudio-02.04.00.70</metadata>'
                   '<resources/><build/></model>')
        z.writestr("Metadata/project_settings.config", "{}")
    before = other.read_bytes()
    with pytest.raises(ValueError, match="isn't a project this wrote"):
        bambu.tpu_project([left], other, profiles, bed_type="High Temp Plate", **X1C)
    assert other.read_bytes() == before


def test_only_a_plain_insole_3mf_is_read_as_an_insole(tmp_path, profiles):
    """Reading only a 3MF's vertices is right for the file footscan insole writes and wrong for anything else:
    a Bambu project (components, no mesh of its own) or a placement that mirrors or scales."""
    left = _plain_3mf(tmp_path, "left-insole.3mf")
    project = tmp_path / "pair.3mf"
    bambu.tpu_project([left], project, profiles, bed_type="High Temp Plate", **X1C)
    with pytest.raises(ValueError, match="isn't one insole"):
        bambu.tpu_project([project], tmp_path / "again.3mf", profiles, bed_type="High Temp Plate", **X1C)

    mirrored = tmp_path / "mirrored.3mf"
    with zipfile.ZipFile(left) as z, zipfile.ZipFile(mirrored, "w") as w:
        for n in z.namelist():
            data = z.read(n)
            if n == "3D/3dmodel.model":
                text = data.decode()
                start = text.index('transform="') + len('transform="')
                end = text.index('"', start)
                text = text[:start] + "-1 0 0 0 1 0 0 0 1 128 128 0" + text[end:]
                data = text.encode()
            w.writestr(n, data)
    with pytest.raises(ValueError, match="mirrors, scales or tilts"):
        bambu.tpu_project([mirrored], tmp_path / "m.3mf", profiles, bed_type="High Temp Plate", **X1C)


def test_a_3mf_in_another_unit_is_refused_rather_than_read_as_millimetres(tmp_path, profiles):
    """Its vertices would go into the project as millimetres, changing the insole's size."""
    left = _plain_3mf(tmp_path, "left-insole.3mf")
    inches = tmp_path / "inches.3mf"
    with zipfile.ZipFile(left) as z, zipfile.ZipFile(inches, "w") as w:
        for n in z.namelist():
            data = z.read(n)
            if n == "3D/3dmodel.model":
                data = data.replace(b'unit="millimeter"', b'unit="inch"')
                assert b'unit="inch"' in data
            w.writestr(n, data)
    with pytest.raises(ValueError, match="not millimetres"):
        bambu.tpu_project([inches], tmp_path / "i.3mf", profiles, bed_type="High Temp Plate", **X1C)


def test_a_misspelt_preset_is_a_one_line_error_not_a_traceback(tmp_path, profiles, capsys):
    src = _plain_3mf(tmp_path, "right-insole.3mf")
    with pytest.raises(SystemExit):
        bambu.main([str(src), "-o", str(tmp_path / "p.3mf"), "--profiles", str(profiles),
                    "--filament", "Bambu TPU 95A HF @BBL X1"])
    err = capsys.readouterr().err
    assert "no filament preset called 'Bambu TPU 95A HF @BBL X1'" in err and "Traceback" not in err


def test_bambus_preset_index_is_read_once_per_project(tmp_path, profiles, monkeypatch):
    """BBL.json is hundreds of KB in a real install and a project asks it for every preset in each chain."""
    index = profiles.parent / "BBL.json"
    index.write_text(json.dumps({"filament_list": [{"name": "Bambu TPU 95A HF @BBL X1C",
                                                    "sub_path": "filament/Bambu TPU 95A HF @BBL X1C.json"}]}))
    bambu._index.cache_clear()
    reads = []
    real = bambu.Path.read_text

    def counting(self, *a, **kw):
        if self == index:
            reads.append(self)
        return real(self, *a, **kw)

    monkeypatch.setattr(bambu.Path, "read_text", counting)
    bambu.tpu_project([_plain_3mf(tmp_path, "l.3mf")], tmp_path / "p.3mf", profiles, bed_type="High Temp Plate", **X1C)
    assert len(reads) == 1


def test_a_project_saved_again_in_bambu_studio_is_never_replaced(tmp_path, profiles):
    """Bambu Studio keeps the Designer when it saves a project, but writes that day's ModificationDate, which
    this leaves empty: a project saved again there (perhaps with supports or seams painted) is refused."""
    left = _plain_3mf(tmp_path, "left-insole.3mf")
    out = tmp_path / "pair.3mf"
    bambu.tpu_project([left], out, profiles, bed_type="High Temp Plate", **X1C)
    bambu.tpu_project([left], out, profiles, bed_type="High Temp Plate", **X1C)  # still as written: replaced
    resaved = tmp_path / "resaved.3mf"
    with zipfile.ZipFile(out) as z, zipfile.ZipFile(resaved, "w") as w:
        for n in z.namelist():
            data = z.read(n)
            if n == "3D/3dmodel.model":
                data = data.replace(b'<metadata name="ModificationDate"></metadata>',
                                    b'<metadata name="ModificationDate">2026-11-05</metadata>')
                assert b"2026-11-05" in data
            w.writestr(n, data)
    before = resaved.read_bytes()
    with pytest.raises(ValueError, match="isn't a project this wrote"):
        bambu.tpu_project([left], resaved, profiles, bed_type="High Temp Plate", **X1C)
    assert resaved.read_bytes() == before


def test_the_same_insole_twice_is_refused(tmp_path, profiles):
    left = _plain_3mf(tmp_path, "left-insole.3mf")
    with pytest.raises(ValueError, match="given twice"):
        bambu.tpu_project([left, left], tmp_path / "pair.3mf", profiles, bed_type="High Temp Plate", **X1C)


def test_an_l_shaped_no_print_area_from_a_profile_isnt_turned_into_a_box(profiles):
    """fdm_bbl_3dp_001_common's area is a corner plus a strip up the left edge; a box round it would refuse
    insoles that fit."""
    V = _insole_like(length=200.0, width=80.0).vertices
    l_shape = ["0x0", "28x0", "28x28", "8x28", "8x256", "0x256"]
    at = bambu.place_on_bed(V, ["0x0", "256x0", "256x256", "0x256"], l_shape)
    placed = bambu.placed_vertices(at["transform"], V)
    assert at["angle_deg"] == 0.0 and placed[:, 0].min() >= 8.0 + 3.0 - 1e-6


def test_the_same_insole_makes_the_same_project_file_whatever_the_clock_says(tmp_path, profiles, monkeypatch):
    """Zip stamps each entry with the time it was written: two projects of one insole were two different files."""
    import time

    src = _stl(tmp_path)
    now = time.time()
    for name, at in (("a.3mf", now), ("b.3mf", now + 86_400 + 3)):
        monkeypatch.setattr(time, "time", lambda at=at: at)
        bambu.tpu_project(src, tmp_path / name, profiles, bed_type="High Temp Plate", **X1C)
    assert (tmp_path / "a.3mf").read_bytes() == (tmp_path / "b.3mf").read_bytes()


def test_an_insoles_firm_arch_zone_becomes_a_modifier_at_its_own_infill_and_the_insole_is_unchanged(tmp_path, profiles):
    """The insole 3MF carries its firm zone (insole.firm_metadata); the project gets the insole unchanged plus a
    modifier volume (Bambu's own layout: a second component, a <part subtype="modifier_part"> with the setting it
    overrides) through the whole insole over that zone. The rest prints at the project's own 20%."""
    import shapely

    oval = _insole_like()
    zone = dict(infill_pct=70, polygon=[[60.0, 0.0], [160.0, 0.0], [160.0, 50.0], [60.0, 50.0]])
    src = tmp_path / "right.3mf"
    write_3mf(oval, src, title="right", notes="Footscan first-fit insole (right foot).",
              metadata={"footscan:firm_zone": json.dumps(zone)})
    out = tmp_path / "p.3mf"
    info = bambu.tpu_project([src], out, profiles, bed_type="High Temp Plate", **X1C)
    r = bambu.read_project(out)
    assert info["plates"][0]["firm_infill_pct"] == 70
    part = r["parts"][0]
    assert len(part["vertices"]) == len(oval.vertices)          # the insole alone, as given
    [mod] = part["modifiers"]
    mv = mod["vertices"]
    assert trimesh.Trimesh(mv, mod["faces"]).is_watertight
    assert shapely.MultiPoint(mv[:, :2]).convex_hull.equals_exact(shapely.Polygon(zone["polygon"]), 1e-3) or \
        np.allclose([mv[:, 0].min(), mv[:, 1].min(), mv[:, 0].max(), mv[:, 1].max()], [60, 0, 160, 50], atol=1e-3)
    assert mv[:, 2].min() < 0 and mv[:, 2].max() > oval.vertices[:, 2].max()   # straight up through it all
    settings = r["model_settings"]
    assert 'subtype="modifier_part"' in settings and '<metadata key="sparse_infill_density" value="70%"/>' in settings
    assert r["config"]["sparse_infill_density"] == "20%"


def test_an_insole_without_a_firm_zone_prints_at_one_infill(tmp_path, profiles):
    src = tmp_path / "right.3mf"
    write_3mf(_insole_like(), src, title="right", notes="Footscan first-fit insole (right foot).")
    out = tmp_path / "p.3mf"
    info = bambu.tpu_project([src], out, profiles, bed_type="High Temp Plate", **X1C)
    r = bambu.read_project(out)
    assert info["plates"][0]["firm_infill_pct"] is None
    assert r["parts"][0]["modifiers"] == [] and "modifier_part" not in r["model_settings"]


def test_a_firm_zone_that_cant_be_read_is_left_off_rather_than_guessed():
    assert bambu._firm('{"polygon": [[0, 0], [1, 0]], "infill_pct": 70}') is None      # not a shape
    assert bambu._firm('{"polygon": [[0, 0], [1, 0], [1, 1]], "infill_pct": 0}') is None
    assert bambu._firm("not json") is None
    assert bambu._firm({"polygon": [[0, 0], [1, 0], [1, 1]], "infill_pct": 100})["infill_pct"] == 100


def test_a_firm_zone_with_bad_numbers_or_a_crossed_outline_is_left_off():
    tri = [[0, 0], [10, 0], [10, 10]]
    assert bambu._firm({"polygon": [[0, 0], [float("nan"), 0], [10, 10]], "infill_pct": 70}) is None
    assert bambu._firm({"polygon": [[0, 0], [10, 10], [10, 0], [0, 10]], "infill_pct": 70}) is None   # a bow tie
    assert bambu._firm({"polygon": [[0, 0], [5, 0], [10, 0]], "infill_pct": 70}) is None              # flat
    assert bambu._firm({"polygon": tri, "infill_pct": 70.9}) is None                                   # not whole
    assert bambu._firm({"polygon": tri, "infill_pct": True}) is None
    assert bambu._firm({"polygon": tri, "infill_pct": 70.0})["infill_pct"] == 70


def test_a_firm_zone_whose_infill_is_not_a_finite_number_is_left_off_not_an_error():
    tri = [[0, 0], [10, 0], [10, 10]]
    assert bambu._firm('{"polygon": [[0, 0], [10, 0], [10, 10]], "infill_pct": 1e309}') is None    # JSON infinity
    assert bambu._firm({"polygon": tri, "infill_pct": float("nan")}) is None
    assert bambu._firm({"polygon": tri, "infill_pct": float("-inf")}) is None


def test_the_projects_safety_note_names_the_skin_check_and_the_stop_rule():
    """docs/SAFETY.md requirement 2: the note every project carries says to check both feet after each wear and
    to stop on new pain, not only that the break-in is walking only."""
    note = bambu.SAFETY_NOTE
    assert "Check both feet after every wear" in note and "stop on any new pain" in note
    assert "no sport until a clinician has signed" in note
    # every stop sign of docs/SAFETY.md, a skin check finding still there the next day among them
    for words in ("numbness, tingling or burning", "a red mark, blister or other skin finding still there the next day",
                  "an existing pain getting worse", "don't wear it again until reviewed"):
        assert words in note, words


_ZONE = dict(infill_pct=70, polygon=[[60, 0], [160, 0], [145, 40], [80, 35]])


def _firm_3mf(tmp_path, title="right", notes="Footscan first-fit insole (right foot)."):
    path = tmp_path / "right.3mf"
    write_3mf(_insole_like(), path, title=title, notes=notes, metadata={"footscan:firm_zone": json.dumps(_ZONE)})
    return path


def test_a_firmness_pair_keeps_the_shape_placement_and_zone_and_puts_the_softer_arch_first(tmp_path, profiles):
    import xml.etree.ElementTree as ET

    from footscan.insole import read_3mf

    src, out = _firm_3mf(tmp_path), tmp_path / "pair.3mf"
    original = read_3mf(src)
    info = bambu.firmness_pair(src, out, profiles, infills=(100, 60), bed_type="High Temp Plate", **X1C)
    assert info["infills"] == [60, 100] and info["arch_trial"] is False
    assert [p["plate"] for p in info["plates"]] == [1, 2]
    assert [p["firm_infill_pct"] for p in info["plates"]] == [60, 100]
    assert info["plates"][0]["name"] != info["plates"][1]["name"]
    assert info["path"] == str(out) and info["bed_type"] == "High Temp Plate"
    assert all(info[key] == value for key, value in X1C.items())

    r = bambu.read_project(out)
    settings = ET.fromstring(r["model_settings"])
    assert len(settings.findall("plate")) == len(settings.findall("object")) == len(r["parts"]) == 2
    bed = r["config"]["printable_area"]
    at = bambu.place_on_bed(original["vertices"], bed, r["config"]["bed_exclude_area"])
    for k, pct in enumerate((60, 100)):
        part = r["parts"][k]
        for key in ("length_mm", "size_mm", "angle_deg", "room_mm"):
            assert info["plates"][k][key] == info[key]
        assert len(part["vertices"]) == len(original["vertices"])
        assert np.allclose(part["vertices"], original["vertices"])
        assert np.array_equal(part["faces"], original["faces"])
        transform = np.array(at["transform"])
        transform[9:11] += bambu.plate_offset(bed, k)
        assert np.allclose(part["transform"], transform, atol=1e-6)
        [mod] = part["modifiers"]
        assert {tuple(v) for v in mod["vertices"][:, :2]} == set(map(tuple, _ZONE["polygon"]))
        obj, plate = settings.findall("object")[k], settings.findall("plate")[k]
        name = info["plates"][k]["name"]
        assert f"{pct}%" in name and plate.find("metadata[@key='plater_name']").get("value") == name
        assert obj.find("part[@subtype='normal_part']/metadata[@key='name']").get("value") == name
        density = obj.find("part[@subtype='modifier_part']/metadata[@key='sparse_infill_density']")
        assert density.get("value") == f"{pct}%"
    notes = r["metadata"]["Description"]
    assert notes.startswith(original["metadata"]["Description"])
    assert notes.index(bambu.SAFETY_NOTE) < notes.lower().index("same piece")
    assert "same foot" in notes.lower() and "look identical" in notes.lower()
    assert "mark each" in notes.lower() and "underside" in notes
    assert "plate 1 at 60%" in notes and "plate 2 at 100%" in notes


def test_zero_in_a_firmness_pair_leaves_one_infill_everywhere_and_the_trial_title_rules_out_standing(tmp_path, profiles):
    src = _firm_3mf(tmp_path, title="Right Arch Trial", notes=f"Test piece. {bambu.SAFETY_NOTE}")
    out = tmp_path / "pair.3mf"
    info = bambu.firmness_pair(src, out, profiles, infills=(0, 100), bed_type="High Temp Plate", **X1C)
    r = bambu.read_project(out)
    assert info["arch_trial"] is True
    assert [p["firm_infill_pct"] for p in info["plates"]] == [None, 100]
    assert "one infill (20% everywhere)" in info["plates"][0]["name"]
    assert r["config"]["sparse_infill_density"] == "20%"
    assert r["parts"][0]["modifiers"] == [] and len(r["parts"][1]["modifiers"]) == 1
    notes = r["metadata"]["Description"]
    assert notes.count(bambu.SAFETY_NOTE) == 1 and "20% everywhere" in notes and "100%" in notes
    assert "never stand or walk" in notes.lower() and "stand on each" not in notes.lower()


@pytest.mark.parametrize("trial", [True, None, {"length_mm": 50}])
def test_a_firmness_pair_from_stl_says_to_press_a_trial_or_stand_on_each_whole_insole_in_turn(tmp_path, profiles, trial):
    src, out = _stl(tmp_path), tmp_path / "pair.3mf"
    report = dict(foot="right", firm_zone=_ZONE, synthetic=True)
    if trial is not None:
        report["arch_trial"] = trial  # a whole insole can carry its trial's measurements
    _write(src.with_suffix(".json"), report)
    info = bambu.firmness_pair(src, out, profiles, infills=(60, 100), bed_type="High Temp Plate", **X1C)
    notes = bambu.read_project(out)["metadata"]["Description"]
    assert "SYNTHETIC TEST GEOMETRY" in notes and "right foot" in notes
    assert bambu.SAFETY_NOTE in notes and "mark each" in notes.lower()
    assert info["arch_trial"] is (trial is True)
    if trial is True:
        assert "thumb" in notes and "never stand or walk" in notes.lower() and "stand on each" not in notes.lower()
    else:
        assert "stand on each in turn" in notes.lower() and "in the shoe" in notes and "few minutes only" in notes
        assert "one on each foot" in notes and "never stand or walk" not in notes.lower()


@pytest.mark.parametrize("infills", [(), (60,), (0, 60, 100), (60, 60), (60.5, 100), (False, 60), ("60", 100),
                                     (float("nan"), 100), (60, float("inf")), (-1, 100), (20, 100), (60, 101), None])
def test_a_firmness_pair_needs_two_different_whole_infills_in_range(tmp_path, profiles, infills):
    src, out = _firm_3mf(tmp_path), tmp_path / "pair.3mf"
    with pytest.raises(ValueError, match="two different whole numbers.*20.*100") as err:
        bambu.firmness_pair(src, out, profiles, infills=infills, bed_type="High Temp Plate", **X1C)
    assert "\n" not in str(err.value) and not out.exists()


@pytest.mark.parametrize("zone", [None, "not json", {"polygon": [[0, 0], [1, 0]], "infill_pct": 60},
                                  dict(_ZONE, infill_pct=10**400), dict(_ZONE, polygon=[[0, 0], [1, 0], [0, 10**400]])])
def test_a_firmness_pair_needs_a_readable_zone_even_for_a_uniform_first_plate(tmp_path, profiles, zone):
    src, out = _stl(tmp_path), tmp_path / "pair.3mf"
    if zone is not None:
        _write(src.with_suffix(".json"), {"firm_zone": zone})
    with pytest.raises(ValueError, match="without --firm-infill 0") as err:
        bambu.firmness_pair(src, out, profiles, infills=(0, 100), bed_type="High Temp Plate", **X1C)
    assert "\n" not in str(err.value) and not out.exists()


def test_a_firmness_pair_protects_its_input_and_other_files(tmp_path, profiles):
    src, other = _firm_3mf(tmp_path), _plain_3mf(tmp_path, "other.3mf")
    for out, message in ((src, "one of the insole files"), (other, "already exists"), (tmp_path / "p.stl", "must be")):
        before = out.read_bytes() if out.exists() else None
        with pytest.raises(ValueError, match=message):
            bambu.firmness_pair(src, out, profiles, infills=(60, 100), bed_type="High Temp Plate", **X1C)
        assert (out.read_bytes() if out.exists() else None) == before


def test_the_command_line_writes_a_firmness_pair_from_one_file(tmp_path, profiles, capsys):
    src, out = _firm_3mf(tmp_path), tmp_path / "pair.3mf"
    assert bambu.main([str(src), "-o", str(out), "--profiles", str(profiles), "--firmness-pair", "60,100"]) == 0
    assert json.loads(capsys.readouterr().out)["infills"] == [60, 100]
    assert len(bambu.read_project(out)["parts"]) == 2


@pytest.mark.parametrize("files,value,message", [(2, "60,100", "exactly one file"), (1, "60", "two different"),
                                                  (1, "60.5,100", "whole numbers"), (1, "20,100", "above 20")])
def test_the_command_line_explains_a_bad_firmness_pair(tmp_path, profiles, capsys, files, value, message):
    src, out = _firm_3mf(tmp_path), tmp_path / "pair.3mf"
    with pytest.raises(SystemExit) as err:
        bambu.main([str(src)] * files + ["-o", str(out), "--profiles", str(profiles), "--firmness-pair", value])
    error = capsys.readouterr().err
    assert err.value.code == 2 and message in error.splitlines()[-1] and "Traceback" not in error
    assert not out.exists()
