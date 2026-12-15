"""The studio's TPU project and downloads, using a SYNTHETIC foot and local test presets."""
import json
import os
import re
import shutil

import pytest

from footscan import bambu, server
from test_server import _object_capture_foot, body, call, start


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


@pytest.fixture(scope="module")
def profiles(tmp_path_factory):
    """A small stand-in for Bambu Studio's BBL profile folder, shaped like the real one."""
    root = tmp_path_factory.mktemp("profiles") / "BBL"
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


@pytest.fixture(scope="module")
def made(tmp_path_factory, profiles):
    data = tmp_path_factory.mktemp("studio")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FOOTSCAN_BAMBU_PROFILES", str(profiles))
        httpd, op = start(data, local=True)
    try:
        cid = body(call(f"{op}/api/captures", "POST", {"condition": "swb", "foot": "right", "session": "SYNTH",
                                                        "load_kg": 30, "method": "imported_mesh"}))["id"]
        url = f"{op}/api/captures/{cid}"
        assert call(f"{url}/mesh?ext=obj&up=y", "PUT", _object_capture_foot(),
                    {"Content-Type": "application/octet-stream"})[0] == 200
        response = call(f"{url}/insole", "POST", {})
        assert response[0] == 200 and "error" not in body(response)
        return data / "captures" / cid, body(response)
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def capture(made, tmp_path):
    # Keep the original make intact when a test changes the model, the reports or the insole.
    folder, _ = made
    return shutil.copytree(folder, tmp_path / "captures" / folder.name)


@pytest.fixture
def downloads(capture, tmp_path, profiles, monkeypatch):
    monkeypatch.setenv("FOOTSCAN_BAMBU_PROFILES", str(profiles))
    httpd, op = start(tmp_path, local=True)
    try:
        yield f"{op}/api/captures/{capture.name}/insole"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_studio_writes_the_firm_modifier_and_the_same_project_in_both_reports(made):
    folder, result = made
    out = folder / "insole"
    report = server.read_json(out / "insole.json")
    project = result["tpu_project"]
    assert project == report["tpu_project"] == server.read_json(folder / "capture.json")["insole"]["tpu_project"]
    pct = report["firm_zone"]["infill_pct"]
    assert re.fullmatch("[0-9a-f]{16}", project["id"])
    assert project == dict(file="insole-tpu.3mf", id=project["id"], printer="Bambu Lab X1 Carbon 0.4 nozzle",
                           process="0.20mm Standard @BBL X1C", filament="Bambu TPU 95A HF @BBL X1C",
                           bed_type="Textured PEI Plate", firm_infill_pct=pct, base_infill_pct=20)
    assert project["file"] in result["files"]
    assert all((out / name).is_file() for name in result["files"])
    saved = bambu.read_project(out / project["file"])
    assert len(saved["parts"][0]["modifiers"]) == 1
    assert 'subtype="modifier_part"' in saved["model_settings"]
    assert f'<metadata key="sparse_infill_density" value="{pct}%"/>' in saved["model_settings"]
    assert saved["config"]["sparse_infill_density"] == f'{project["base_infill_pct"]}%'


def test_no_profiles_keeps_the_plain_insole_downloadable_even_after_a_successful_make(capture, downloads):
    # The server has working profiles in the environment. Passing None directly must skip discovery.
    meta = server.read_json(capture / "capture.json")
    result = server.make_insole(capture, meta, bambu_profiles=None)
    meta["insole"] = result
    server.write_json(capture / "capture.json", meta)
    assert result["tpu_project"] == {"error": (
        "Bambu Studio's printer profiles weren't found on this computer, so no TPU project was written. "
        "Install Bambu Studio, or start the studio with --bambu-profiles and its profiles/BBL folder, "
        "then make the insole again.")}
    assert server.read_json(capture / "insole/insole.json")["tpu_project"] == result["tpu_project"]
    assert "insole-tpu.3mf" not in result["files"]
    assert not (capture / "insole/insole-tpu.3mf").exists()
    assert call(f"{downloads}/insole-tpu.3mf")[0] == 404
    assert call(f"{downloads}/insole-tpu.3mf?v=old")[0] == 404
    assert call(f"{downloads}/insole.3mf")[0] == 200

    # An earlier studio saved the same plain files without any project record.
    meta["insole"].pop("tpu_project")
    server.write_json(capture / "capture.json", meta)
    report = server.read_json(capture / "insole/insole.json")
    report.pop("tpu_project")
    server.write_json(capture / "insole/insole.json", report)
    assert not server.listed_capture(capture, meta)["insole"].get("stale")
    assert call(f"{downloads}/insole.3mf")[0] == 200
    assert call(f"{downloads}/insole-tpu.3mf")[0] == 404


def test_missing_printer_preset_costs_only_the_project(capture, tmp_path):
    profiles = tmp_path / "BBL"
    profiles.mkdir()
    result = server.make_insole(capture, server.read_json(capture / "capture.json"), bambu_profiles=profiles)
    error = result["tpu_project"]["error"]
    assert error.startswith("No TPU project was written: no machine preset")
    assert error.endswith(".") and not error.endswith("..")
    assert (capture / "insole/insole.3mf").is_file()
    assert not (capture / "insole/insole-tpu.3mf").exists()
    assert "insole-tpu.3mf" not in result["files"]


def test_a_project_whose_modifier_disagrees_with_the_report_is_discarded(made, tmp_path, profiles):
    folder, _ = made
    shutil.copyfile(folder / "insole/insole.3mf", tmp_path / "insole.3mf")
    zone = server.read_json(folder / "insole/insole.json")["firm_zone"]
    zone["infill_pct"] -= 1
    result = server._write_tpu_project(tmp_path, profiles, zone)
    assert result == {"error": "No TPU project was written: the firm arch zone didn't reach the project."}
    assert not (tmp_path / "insole-tpu.3mf").exists()


RELOAD = ("This insole was made again after this page was opened, so this project belongs to a newer insole. "
          "Reload the page to get the project and files that go together.")


def test_project_download_checks_the_id_swapped_with_the_file_and_refuses_stale_insoles(capture, downloads):
    out = capture / "insole"
    url = f"{downloads}/insole-tpu.3mf"
    report = server.read_json(out / "insole.json")
    version = report["tpu_project"]["id"]
    status, data, headers = call(f"{url}?v={version}")
    assert status == 200 and data == (out / "insole-tpu.3mf").read_bytes()
    name = f"{capture.name}-insole-tpu-right-{round(report['length_mm'])}mm.3mf"
    assert headers["Content-Disposition"] == f'attachment; filename="{name}"'
    assert headers["Content-Type"] == "model/3mf"
    assert call(url)[0] == 200
    for wrong in ("wrong", ""):
        response = call(f"{url}?v={wrong}")
        assert response[0] == 409 and body(response) == {"error": RELOAD}

    # Between replacing the folder and saving capture.json, only insole.json knows the new id.
    report["tpu_project"]["id"] = "new"
    server.write_json(out / "insole.json", report)
    assert call(f"{url}?v={version}")[0] == 409
    assert call(f"{url}?v=new")[0] == 200
    report.pop("tpu_project")
    server.write_json(out / "insole.json", report)
    response = call(f"{url}?v={version}")
    assert response[0] == 409 and body(response) == {"error": RELOAD}

    mesh = capture / "mesh.ply"
    later = mesh.stat().st_mtime + 5
    os.utime(mesh, (later, later))
    response = call(url)
    assert response[0] == 409 and body(response) == body(call(f"{downloads}/insole.3mf"))


def test_remaking_the_same_insole_invalidates_the_old_project_link(made, downloads):
    _, first = made
    previous = first["tpu_project"]["id"]
    current = body(call(downloads, "POST", {}))["tpu_project"]["id"]
    assert current != previous
    assert call(f"{downloads}/insole-tpu.3mf?v={previous}")[0] == 409
    assert call(f"{downloads}/insole-tpu.3mf?v={current}")[0] == 200


def test_profiles_use_the_first_directory_from_the_option_environment_or_app(tmp_path, monkeypatch):
    explicit, env, app = (tmp_path / name for name in ("option", "env", "app"))
    monkeypatch.setattr(server, "BAMBU_PROFILES", app)
    monkeypatch.setenv("FOOTSCAN_BAMBU_PROFILES", str(env))
    assert server.bambu_profiles_dir(explicit) is None
    app.mkdir()
    assert server.bambu_profiles_dir(explicit) == app
    env.mkdir()
    assert server.bambu_profiles_dir() == server.bambu_profiles_dir(explicit) == env
    explicit.mkdir()
    assert server.bambu_profiles_dir(explicit) == explicit


def test_serve_offers_the_bambu_profile_folder_option(capsys):
    from footscan import cli

    with pytest.raises(SystemExit) as stopped:
        cli.main(["serve", "--help"])
    assert stopped.value.code == 0
    assert "--bambu-profiles folder" in capsys.readouterr().out
