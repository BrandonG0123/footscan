"""Build three SYNTHETIC studio captures for screenshots of the TPU project states.

    python scripts/insole_states_demo.py <out-folder>

The printer presets are stand-ins for the demo. Do not print these files.
"""
import argparse
import shlex
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import synth  # noqa: E402
from footscan import server  # noqa: E402
from footscan.recon import imported  # noqa: E402


def write_profiles(out: Path) -> Path:
    """The X1 Carbon, process and TPU presets from the small BBL example in tests/test_bambu.py."""
    root = out / "bambu-profiles-standin" / "BBL"
    printer = "Bambu Lab X1 Carbon 0.4 nozzle"
    process = "0.20mm Standard @BBL X1C"
    variants = ["Direct Drive Standard", "Direct Drive High Flow"]

    def preset(kind, name, **settings):
        path = root / kind / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        server.write_json(path, {"name": name, "from": "system", "instantiation": "true", **settings})

    preset("machine", "fdm_machine_common", instantiation="false", nozzle_diameter=["0.4"])
    preset("machine", "fdm_bbl_template", instantiation="false", machine_start_gcode="G28 ; home")
    preset("machine", printer, inherits="fdm_machine_common", include=["fdm_bbl_template"],
           printer_model="Bambu Lab X1 Carbon", default_print_profile=process,
           printable_area=["0x0", "256x0", "256x256", "0x256"], bed_exclude_area=["0x0", "18x0", "18x28", "0x28"])
    preset("process", "fdm_process_common", instantiation="false", wall_loops="2",
           sparse_infill_pattern="grid", sparse_infill_density="15%", layer_height="0.2")
    speeds = {k: ["200", "350"] for k in ("outer_wall_speed", "inner_wall_speed", "sparse_infill_speed",
                                         "internal_solid_infill_speed", "top_surface_speed", "gap_infill_speed",
                                         "initial_layer_speed", "initial_layer_infill_speed", "bridge_speed")}
    preset("process", process, inherits="fdm_process_common", compatible_printers=[printer],
           print_extruder_variant=variants, **speeds)
    preset("filament", "Bambu TPU 95A HF @BBL X1C", compatible_printers=[printer], filament_id="GFU00",
           filament_type=["TPU"], nozzle_temperature=["230", "230"], hot_plate_temp=["35"],
           filament_max_volumetric_speed=["3.6", "3.6"], filament_extruder_variant=variants)
    return root


def synthetic_model() -> bytes:
    """Turn the SYNTHETIC foot on the floor, then export in metres with Y up as the phone does."""
    mesh = synth.block_foot(63, "right", origin=(0, 0))
    turn = np.eye(4)
    turn[:3, :3] = imported.UP["y"].T
    mesh.apply_transform(turn)
    mesh.apply_scale(0.001)
    return mesh.export(file_type="obj").encode("utf-8")


def make_capture(folder: Path, model: bytes, profiles: Path | None, *, legacy: bool = False) -> None:
    folder.mkdir()
    setup = server.validate_setup(dict(
        condition="swb", foot="right", session="SYNTHETIC", load_kg=30, method="imported_mesh",
        notes=f"SYNTHETIC TEST FOOT - {folder.name}. For screenshots only. Do not print.",
    ))
    raw = folder / "original.obj"
    raw.write_bytes(model)
    stats = server.import_mesh(raw, folder / "mesh.ply")
    stats["up"] = "y"
    meta = dict(capture_id=folder.name, created=server.now_iso(), status="complete",
                frames=[], frame_files=[], mesh=stats, **setup)
    capture = folder / "capture.json"
    server.write_json(capture, meta)

    result = server.make_insole(folder, meta, bambu_profiles=profiles)
    if "error" in result:
        raise RuntimeError(f"{folder.name}: {result['error']}")
    project = result["tpu_project"]
    if profiles is not None and "error" in project:
        raise RuntimeError(f"{folder.name}: {project['error']}")
    if profiles is None and "error" not in project:
        raise RuntimeError(f"{folder.name}: expected the missing profiles error")
    # As in POST /insole with no options and no saved shoe, the generic outline was the default.
    if result["outline"] == "generic":
        result["outline"] = "default"

    # The studio assumes imported models are real. The summary already includes the capture notes.
    insole = folder / "insole"
    report = server.read_json(insole / "insole.json")
    report["synthetic"] = True
    notes = insole / "print-notes.txt"
    notes.write_text(meta["notes"] + "\n\n" + notes.read_text(encoding="utf-8"), encoding="utf-8")
    if legacy:
        # Remove just this new SYNTHETIC project, preserving the plain insole and its source stamp.
        (insole / "insole-tpu.3mf").unlink()
        result["files"].remove("insole-tpu.3mf")
        result.pop("tpu_project")
        report.pop("tpu_project")
    server.write_json(insole / "insole.json", report)
    meta = server.read_json(capture)
    meta["insole"] = result
    server.write_json(capture, meta)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", metavar="out-folder", type=Path)
    out = parser.parse_args(argv).out.resolve()
    data = server.DATA_DIR.resolve()
    if out == data or (out.exists() and data.exists() and out.samefile(data)):
        parser.error("refusing to write to the repository's data/ folder")
    if out.exists() and not out.is_dir():
        parser.error(f"{out} is not a folder")
    if out.exists() and any(out.iterdir()):
        parser.error(f"{out} is not empty")

    captures = out / "captures"
    captures.mkdir(parents=True)
    profiles = write_profiles(out)
    model = synthetic_model()
    present = captures / "demo-tpu-present"
    legacy = captures / "demo-tpu-legacy"
    error = captures / "demo-tpu-error"
    make_capture(present, model, profiles)
    make_capture(legacy, model, profiles, legacy=True)
    make_capture(error, model, None)

    print("SYNTHETIC TEST FOOT - screenshots only. Do not print.")
    print(f"footscan serve --data {shlex.quote(str(out))}")
    for folder in (present, legacy, error):
        print(f"http://127.0.0.1:8765/studio/captures.html#{folder.name}")
        print(f"http://127.0.0.1:8765/studio/insole.html?capture={folder.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
