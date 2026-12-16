"""A Bambu Studio project (.3mf) for printing an insole in TPU, settings included.

The plain 3MF that ``insole.write_3mf`` makes is geometry only: Bambu Studio
opens it with whatever printer, filament and process happen to be selected.
This module writes the same shape as a Bambu Studio *project*, so opening it
also selects the printer, the TPU filament profile, the build plate type and
the process changes an insole needs. Nothing about the shape changes: the
vertices and triangles are copied as they are, at scale 1, and only turned
and moved to lie on the bed.

How the settings travel
-----------------------
A Bambu project stores one flat settings file (``Metadata/project_settings.config``,
JSON) built from three of Bambu's own *system presets* (printer, process,
filament), plus a list of the keys the project changed from them
(``different_settings_to_system``). When Bambu Studio opens the project it
selects those system presets and keeps only the listed keys from the file;
every other value comes from the copy of the preset installed with the app.
So this module:

1. reads the three presets from the app's own profile folder (``--profiles``,
   e.g. ``BambuStudio.app/Contents/Resources/profiles/BBL``) and flattens each
   one (its ``inherits`` chain and ``include`` templates, parent first);
2. applies ``TPU_INSOLE_PROCESS`` on top of the process preset and lists those
   keys as changed. The filament and printer presets are left as Bambu ships
   them (Bambu's TPU 95A HF profile already sets the nozzle and bed
   temperatures, fan, retraction and flow limit for this filament).

Speeds in recent Bambu presets are lists, one value per nozzle kind
("Direct Drive Standard", "Direct Drive High Flow"...): a change is written
into every entry, so it holds whichever nozzle is fitted.

Where it lies on the bed
------------------------
Flat (the insole's bottom is already at z = 0), centred, straight if it fits,
otherwise turned to the angle that leaves the most room to the bed edges and
to the printer's no-print corner (``bed_exclude_area``, the front-left corner
an X1/P1 uses for its nozzle wipe and flow check). Nothing is scaled.

Two firmnesses of one piece
---------------------------
Use ``--firmness-pair A,B`` to compare how the arch feels at two infills.
The same arch trial or whole insole goes on both plates, softer first.
Only the infill inside the arch zone changes. Nothing about the shape changes.
A zero leaves the whole piece at the project's usual infill.
"""
from __future__ import annotations

import functools
import json
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import numpy as np

# The Bambu Studio version the project says it was made with. Bambu Studio
# loads the settings of projects from its own or older versions, and offers to
# update for newer ones, so this should not be newer than the app that opens it.
DEFAULT_APP_VERSION = "02.04.00.70"

# The process changes for a TPU insole, each one a starting point (none has
# been checked against a printed insole yet; that is Phase 5).
TPU_INSOLE_PROCESS: dict[str, str] = {
    # Three walls: the edge the shoe's side presses on, and the heel cup's
    # rim, are walls only; a third one makes them less likely to tear or peel.
    "wall_loops": "3",
    # Gyroid infill: one wavy line per layer that never crosses itself, so the
    # nozzle doesn't drag across freshly laid soft TPU or start and stop much
    # (fewer retractions, less stringing), and it bends about the same in every
    # direction, unlike grid, which makes stiff ribs along two directions.
    "sparse_infill_pattern": "gyroid",
    # 20% is a middle starting point; higher is firmer underfoot, lower softer.
    # The insole's firm arch zone (insole.InsoleParams.firm_infill_pct), if it
    # has one, is a modifier over the arch at its own, higher infill
    # (write_project); everywhere else prints at this.
    "sparse_infill_density": "20%",
    # Slow: TPU is soft filament, pushed too fast it buckles in the extruder.
    # Bambu's TPU 95A data sheet says under 80 mm/s. At 0.2 mm layers and
    # 0.45 mm lines, 40 mm/s pushes 0.45 x 0.2 x 40 = 3.6 mm^3/s of plastic,
    # the flow limit Bambu's own standard (not "HF") TPU 95A profile sets, so
    # these speeds suit either kind of spool. Walls and the top surface the
    # foot touches go slower again for a clean finish.
    "outer_wall_speed": "25",
    "inner_wall_speed": "35",
    "sparse_infill_speed": "40",
    "internal_solid_infill_speed": "35",
    "top_surface_speed": "25",
    "gap_infill_speed": "25",
    "initial_layer_speed": "15",
    "initial_layer_infill_speed": "20",
    "bridge_speed": "20",
}

# Bambu Studio's own range for filament_max_volumetric_speed (PrintConfig.cpp: min 0, max 200, "can't be zero")
MAX_FLOW_LIMIT = 200.0

BED_TYPES = ("Cool Plate", "Engineering Plate", "High Temp Plate", "Textured PEI Plate")

# keys that name or describe a preset rather than set a value
_PRESET_META = {"type", "name", "inherits", "from", "setting_id", "instantiation", "include", "description",
                "compatible_printers", "compatible_printers_condition", "compatible_prints",
                "compatible_prints_condition", "renamed_from", "filament_id", "version", "is_custom_defined"}


# ---------------------------------------------------------------------------
# presets
# ---------------------------------------------------------------------------
def preset_path(profiles: Path, kind: str, name: str) -> Path:
    """Where Bambu keeps the ``kind`` preset called ``name``.

    Bambu's own index, ``BBL.json`` beside the ``BBL`` folder, lists every preset's file (``sub_path``):
    many live in sub-folders (``filament/P1P/Bambu TPU 95A @BBL P1P.json``), and a name with a "/" in it is
    kept under another file name ("Bambu Support For PA/PET" is "...PA PET..."). So the index is asked
    first; without one, ``<kind>/<name>.json``, then any file in that kind's folder whose "name" is it.
    """
    profiles = Path(profiles)
    index = profiles.parent / f"{profiles.name}.json"
    if index.is_file():
        sub_path = _index(str(index), index.stat().st_mtime_ns).get((kind, name))
        if sub_path and (profiles / sub_path).is_file():
            return profiles / sub_path
    path = profiles / kind / f"{name}.json"
    if path.is_file():
        return path
    found = _names_in(str(profiles / kind)).get(name)
    if found:
        return Path(found)
    raise FileNotFoundError(f"no {kind} preset called {name!r} in {profiles / kind}")


@functools.lru_cache(maxsize=4)
def _index(index: str, mtime_ns: int) -> dict:
    """BBL.json read once (it's large, and one project asks it for a dozen presets): (kind, name) -> sub_path.
    ``mtime_ns`` is only there so an index Bambu Studio updated is read again."""
    out = {}
    for key, listed in json.loads(Path(index).read_text(encoding="utf-8")).items():
        if key.endswith("_list") and isinstance(listed, list):
            for entry in listed:
                if isinstance(entry, dict) and entry.get("name") and entry.get("sub_path"):
                    out.setdefault((key[: -len("_list")], entry["name"]), entry["sub_path"])
    return out


@functools.lru_cache(maxsize=8)
def _names_in(folder: str) -> dict:
    """Every preset file under ``folder`` by its "name" (with no index: each file read once, not per preset)."""
    out = {}
    for path in sorted(Path(folder).rglob("*.json")) if Path(folder).is_dir() else []:
        try:
            name = json.loads(path.read_text(encoding="utf-8")).get("name")
        except (OSError, ValueError):
            continue
        if isinstance(name, str):
            out.setdefault(name, str(path))
    return out


def flatten_preset(profiles: Path, kind: str, name: str) -> dict:
    """One Bambu system preset with everything it inherits filled in.

    ``kind`` is the profile sub-folder (``machine``, ``process``, ``filament``).
    Bambu's loader applies the parent (``inherits``) first, then any
    ``include`` templates, then the preset's own keys; this does the same.
    """
    own = json.loads(preset_path(profiles, kind, name).read_text(encoding="utf-8"))
    out = flatten_preset(profiles, kind, own["inherits"]) if own.get("inherits") else {}
    for template in own.get("include", []):
        out.update(flatten_preset(profiles, kind, template))
    out.update(own)
    return out


def _set_everywhere(base, value: str):
    """A changed value, shaped like the preset's: a list keeps its length (one per nozzle kind)."""
    if isinstance(base, list):
        return [value] * max(len(base), 1)
    return value


def project_config(profiles: Path, printer: str, process: str, filament: str, *, bed_type: str,
                   changes: dict[str, str] | None = None, filament_changes: dict[str, str] | None = None,
                   colour: str = "#FFFFFF", app_version: str = DEFAULT_APP_VERSION) -> dict:
    """The project settings: printer + process + filament presets, the changes on top.
    (Presets are looked up afresh for each project: the profile folder may have been updated since the last.)

    ``changes`` are process settings (default ``TPU_INSOLE_PROCESS``); ``filament_changes``
    are filament settings, e.g. a lower ``filament_max_volumetric_speed`` for a
    slower spool. Each is listed as changed in its own preset's slot.
    """
    _names_in.cache_clear()  # (BBL.json's own cache follows the file's modification time)
    if bed_type not in BED_TYPES:
        raise ValueError(f"bed_type must be one of {BED_TYPES}, not {bed_type!r}")
    changes = TPU_INSOLE_PROCESS if changes is None else changes
    m = flatten_preset(profiles, "machine", printer)
    p = flatten_preset(profiles, "process", process)
    f = flatten_preset(profiles, "filament", filament)
    for preset, kind, wanted in ((m, "machine", printer), (p, "process", process), (f, "filament", filament)):
        compatible = preset.get("compatible_printers")
        if kind != "machine" and compatible and printer not in compatible:
            raise ValueError(f"{kind} preset {wanted!r} is not made for {printer!r} (it lists {compatible})")
    filament_changes = filament_changes or {}
    unknown = sorted(set(changes) - set(p))
    if unknown:
        raise KeyError(f"not process settings in {process!r}: {unknown}")
    unknown = sorted(set(filament_changes) - set(f))
    if unknown:
        raise KeyError(f"not filament settings in {filament!r}: {unknown}")

    cfg: dict = {}
    for preset in (m, p, f):
        cfg.update({k: v for k, v in preset.items() if k not in _PRESET_META})
    for key, value in changes.items():
        cfg[key] = _set_everywhere(p[key], value)
    for key, value in filament_changes.items():
        if key == "filament_max_volumetric_speed":
            # only ever lowered: above the spool's own profile, soft TPU is pushed faster than it melts and
            # buckles in the extruder (a typo, 25 for 2.5, would do it)
            own = [float(v) for v in (f[key] if isinstance(f[key], list) else [f[key]]) if str(v).strip()]
            if own and float(value) > min(own):
                raise ValueError(f"--max-flow only lowers the filament's own limit ({min(own):g} mm^3/s in "
                                 f"{filament!r}), not {float(value):g}")
        cfg[key] = _set_everywhere(f[key], value)

    variants = f.get("filament_extruder_variant") or []
    cfg.update({
        "name": "project_settings", "from": "project", "version": app_version,
        "printer_technology": "FFF",
        "printer_settings_id": printer, "print_settings_id": process,
        "filament_settings_id": [filament], "filament_ids": [f.get("filament_id", "")],
        "filament_colour": [colour],
        "curr_bed_type": bed_type,
        "default_print_profile": m.get("default_print_profile", process),
        # one slot per filament, then the printer: [process, filament 1, printer]
        "different_settings_to_system": [";".join(sorted(changes)), ";".join(sorted(filament_changes)), ""],
    })
    if variants:
        # one filament, with one set of values per nozzle kind the printer offers
        cfg["filament_self_index"] = ["1"] * len(variants)
    return cfg


# ---------------------------------------------------------------------------
# placing it on the bed
# ---------------------------------------------------------------------------
def _poly(points) -> np.ndarray:
    """A profile's list of "XxY" points -> (n, 2) array, mm. Blank entries are skipped: a printer with no
    no-print area lists its bed_exclude_area as [""] (or a lone "0x0", which _no_print_area counts as none)."""
    pts = [str(pt).strip() for pt in points]
    return np.array([[float(c) for c in pt.split("x")] for pt in pts if pt], dtype=float).reshape(-1, 2)


def place_on_bed(vertices, printable_area, bed_exclude_area=(), clearance: float = 3.0) -> dict:
    """Turn about z and move so the footprint lies centred on the bed, clear of the no-print corner.

    The same search the plain 3MF uses (``insole.place_on_bed``), on the printer profile's own bed
    (``printable_area``) and no-print corner (``bed_exclude_area``). Refuses rather than scales when nothing
    leaves ``clearance``. Returns the 3MF build transform (3 x 4, row vectors), the angle and the room left.
    """
    from .insole import place_on_bed as search

    V = np.asarray(vertices, float)
    bed = _poly(printable_area)
    # the area itself, not a box round it: some profiles' areas are L-shaped (a corner and a strip beside it)
    exclude = _poly(bed_exclude_area)
    exclude = exclude if len(exclude) >= 3 else None   # fewer than three points cover no area
    at = search(V[:, :2], bed.min(0), bed.max(0), exclude, clearance)
    if at["room_mm"] < clearance:
        raise ValueError(f"doesn't fit this bed: best turn {at['angle_deg']:g} degrees leaves {at['room_mm']:.1f} mm "
                         f"(needs {clearance:g} mm)")
    c, s = at["cos"], at["sin"]
    tz = -float(V[:, 2].min())
    transform = [c, s, 0.0, -s, c, 0.0, 0.0, 0.0, 1.0, at["shift"][0], at["shift"][1], tz]
    return dict(transform=transform, angle_deg=at["angle_deg"], room_mm=round(at["room_mm"], 1))


# ---------------------------------------------------------------------------
# the file
# ---------------------------------------------------------------------------
from .insole import FIRM_ABOVE_PCT, THREEMF_CORE as _CORE  # noqa: E402
_PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
_BBS = "http://schemas.bambulab.com/package/2021"
_REL_MODEL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"


def _fmt(x: float) -> str:
    return f"{x:.6f}".rstrip("0").rstrip(".") if x != 0 else "0"


MAX_PARTS = 2  # a left and a right: plates side by side in one row


def plate_offset(printable_area, plate: int) -> tuple[float, float]:
    """Where plate ``plate`` (0 = first) sits in Bambu Studio's project space.

    Bambu lays plates out a bed width plus a fifth apart (``PartPlateList::compute_shape_position``,
    ``LOGICAL_PART_PLATE_GAP = 1/5``). For one or two plates that's one row, so plate 2 is one step to the
    right; objects are put on a plate by where they lie, so an object for plate 2 is moved by this much.
    (Three or more would start a grid of rows, which this doesn't write: ``MAX_PARTS``.)
    """
    w = float(np.ptp(_poly(printable_area)[:, 0]))
    return plate * w * 1.2, 0.0


FIRM_MODIFIER_NAME = "firm arch zone ({pct}% infill)"


def modifier_mesh(polygon, z0: float, z1: float):
    """A closed prism: ``polygon`` (a list of [x, y]) from z0 up to z1 -> (vertices, faces)."""
    import manifold3d as m3
    import shapely

    ring = shapely.Polygon(polygon)
    ring = shapely.geometry.polygon.orient(ring, 1.0)
    cs = m3.CrossSection([np.asarray(ring.exterior.coords)[:-1]], m3.FillRule.Positive)
    m = m3.Manifold.extrude(cs, z1 - z0).translate([0.0, 0.0, z0]).to_mesh()
    return np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts)


def write_project(parts: list[dict], path: Path, config: dict, *, title: str, description: str) -> Path:
    """Write the Bambu Studio project: each part's mesh unchanged, on its own plate, with ``config``.

    A part is ``dict(vertices, faces, name, placement)``; part k goes on plate k + 1. With ``firm`` (the insole's
    report["firm_zone"]: its plan in the mesh's own coordinates and its infill), the object gets a second volume:
    a modifier, that plan straight up through the whole insole, whose own sparse_infill_density is the zone's.
    Bambu Studio writes a modifier the same way (bbs_3mf.cpp, _add_model_config_file_to_archive): each volume its
    own object in the object's model file, one component each, and a <part subtype="modifier_part"> in
    model_settings.config carrying the settings it overrides.
    """
    if not 1 <= len(parts) <= MAX_PARTS:
        raise ValueError(f"one to {MAX_PARTS} insoles (plates in one row), not {len(parts)}")
    app = f"BambuStudio-{config['version']}"
    ident = " ".join(["1", "0", "0", "0", "0", "1", "0", "0", "0", "0", "1", "0", "0", "0", "0", "1"])
    head = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="{_CORE}" '
            f'xmlns:BambuStudio="{_BBS}" xmlns:p="{_PROD}" requiredextensions="p">\n')
    files: dict[str, str] = {}
    objects, items, rels, settings_objects, plates = [], [], [], [], []
    for k, part in enumerate(parts):
        V = np.asarray(part["vertices"], float)
        F = np.asarray(part["faces"], int)
        mesh_id, obj_id = 2 * k + 1, 2 * k + 2
        dx, dy = plate_offset(config["printable_area"], k)
        T = list(part["placement"]["transform"])
        T[9] += dx
        T[10] += dy
        t = " ".join(_fmt(x) for x in T)
        mesh_file = f"3D/Objects/object_{mesh_id}.model"
        volumes = [(mesh_id, V, F, "000{k}0000-81cb-4c03-9d28-80fed5dfa1dc", "000{k}0000-b206-40ff-9872-83e8017abed1")]
        firm = part.get("firm")
        if firm:
            mod_id = 2 * MAX_PARTS + k + 1   # past every insole's own ids
            MV, MF = modifier_mesh(firm["polygon"], float(V[:, 2].min()) - 1.0, float(V[:, 2].max()) + 1.0)
            volumes.append((mod_id, MV, MF, "000{k}0001-81cb-4c03-9d28-80fed5dfa1dc",
                            "000{k}0001-b206-40ff-9872-83e8017abed1"))
        body = []
        for vid, VV, FF, uuid, _ in volumes:
            verts = "\n".join(f'     <vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in VV)
            tris = "\n".join(f'     <triangle v1="{a}" v2="{b}" v3="{d}"/>' for a, b, d in FF)
            body.append(f'  <object id="{vid}" p:UUID="{uuid.format(k=k + 1)}" type="model">\n   <mesh>\n'
                        f"    <vertices>\n{verts}\n    </vertices>\n    <triangles>\n{tris}\n    </triangles>\n"
                        "   </mesh>\n  </object>\n")
        files[mesh_file] = (head + ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n <resources>\n'
                            + "".join(body) + " </resources>\n <build/>\n</model>\n")
        objects.append(
            f'  <object id="{obj_id}" p:UUID="0000000{k + 1}-61cb-4c03-9d28-80fed5dfa1dc" type="model">\n   <components>\n'
            + "".join(f'    <component p:path="/{mesh_file}" objectid="{vid}" p:UUID="{cuuid.format(k=k + 1)}" '
                      'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n' for vid, _, _, _, cuuid in volumes)
            + "   </components>\n  </object>\n")
        items.append(f'  <item objectid="{obj_id}" p:UUID="0000000{k + 1}-b1ec-4553-aec9-835e5b724bb4" '
                     f'transform="{t}" printable="1"/>\n')
        rels.append(f' <Relationship Target="/{mesh_file}" Id="rel-{k + 1}" Type="{_REL_MODEL}"/>\n')
        name = quoteattr(part["name"])
        settings_objects.append(
            f'  <object id="{obj_id}">\n'
            f'    <metadata key="name" value={name}/>\n    <metadata key="extruder" value="1"/>\n'
            f'    <metadata face_count="{len(F)}"/>\n    <part id="{mesh_id}" subtype="normal_part">\n'
            f'      <metadata key="name" value={name}/>\n      <metadata key="matrix" value="{ident}"/>\n'
            f'      <mesh_stat face_count="{len(F)}" edges_fixed="0" degenerate_facets="0" facets_removed="0" '
            'facets_reversed="0" backwards_edges="0"/>\n    </part>\n'
            + "".join(
                f'    <part id="{vid}" subtype="modifier_part">\n'
                f'      <metadata key="name" value={quoteattr(FIRM_MODIFIER_NAME.format(pct=firm["infill_pct"]))}/>\n'
                f'      <metadata key="matrix" value="{ident}"/>\n'
                f'      <metadata key="sparse_infill_density" value="{int(firm["infill_pct"])}%"/>\n'
                f'      <mesh_stat face_count="{len(FF)}" edges_fixed="0" degenerate_facets="0" facets_removed="0" '
                'facets_reversed="0" backwards_edges="0"/>\n    </part>\n'
                for vid, _, FF, _, _ in volumes[1:])
            + '  </object>\n')
        plates.append(
            f'  <plate>\n    <metadata key="plater_id" value="{k + 1}"/>\n'
            f'    <metadata key="plater_name" value={name}/>\n'
            '    <metadata key="locked" value="false"/>\n    <model_instance>\n'
            f'      <metadata key="object_id" value="{obj_id}"/>\n      <metadata key="instance_id" value="0"/>\n'
            f'      <metadata key="identify_id" value="{100 * (k + 1)}"/>\n    </model_instance>\n  </plate>\n')

    meta = {"Application": app, "BambuStudio:3mfVersion": "1", "Title": title, "Description": description,
            "Designer": "footscan", "CreationDate": "", "ModificationDate": ""}
    meta_xml = "".join(f' <metadata name={quoteattr(k)}>{escape(v)}</metadata>\n' for k, v in meta.items())
    main_model = (head + meta_xml + " <resources>\n" + "".join(objects) + " </resources>\n"
                  ' <build p:UUID="2c7c17d8-22b5-4d84-8835-1976022ea369">\n' + "".join(items) + " </build>\n</model>\n")
    model_settings = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n' + "".join(settings_objects)
                      + "".join(plates) + "</config>\n")
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        ' <Default Extension="png" ContentType="image/png"/>\n'
        ' <Default Extension="gcode" ContentType="text/x.gcode"/>\n</Types>\n')
    root_rels = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                 f' <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="{_REL_MODEL}"/>\n</Relationships>\n')
    model_rels = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                  '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                  + "".join(rels) + "</Relationships>\n")
    slice_info = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <header>\n'
                  '    <header_item key="X-BBL-Client-Type" value="slicer"/>\n'
                  f'    <header_item key="X-BBL-Client-Version" value="{config["version"]}"/>\n'
                  "  </header>\n</config>\n")

    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".part")
    from .insole import zip_entry  # the same file whenever it is written (insole.ZIP_DATE_TIME)

    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zip_entry("[Content_Types].xml"), content_types)
        z.writestr(zip_entry("_rels/.rels"), root_rels)
        z.writestr(zip_entry("3D/3dmodel.model"), main_model)
        z.writestr(zip_entry("3D/_rels/3dmodel.model.rels"), model_rels)
        for name, text in files.items():
            z.writestr(zip_entry(name), text)
        z.writestr(zip_entry("Metadata/project_settings.config"), json.dumps(config, indent=4, ensure_ascii=False))
        z.writestr(zip_entry("Metadata/model_settings.config"), model_settings)
        z.writestr(zip_entry("Metadata/slice_info.config"), slice_info)
    tmp.replace(path)
    return path


def read_project(path: Path) -> dict:
    """Read back what ``write_project`` wrote (each part's mesh in its own coordinates, its build
    transform, plate offset included, and the settings). For checking."""
    import xml.etree.ElementTree as ET

    ns = {"m": _CORE}
    parts = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        main = ET.fromstring(z.read("3D/3dmodel.model"))
        config = json.loads(z.read("Metadata/project_settings.config"))
        settings = z.read("Metadata/model_settings.config").decode()
        comps = {o.get("id"): o.findall(".//m:component", ns) for o in main.iterfind(".//m:resources/m:object", ns)}

        def volume(comp):
            model = ET.fromstring(z.read(comp.get(f"{{{_PROD}}}path").lstrip("/")))
            obj = next(o for o in model.iterfind(".//m:resources/m:object", ns) if o.get("id") == comp.get("objectid"))
            V = np.array([[float(v.get(k)) for k in "xyz"] for v in obj.iterfind(".//m:vertex", ns)])
            F = np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")] for t in obj.iterfind(".//m:triangle", ns)])
            return V, F

        for item in main.iterfind(".//m:build/m:item", ns):
            first, *more = comps[item.get("objectid")]   # the insole itself, then any modifier (write_project)
            V, F = volume(first)
            parts.append(dict(vertices=V, faces=F, transform=[float(x) for x in item.get("transform").split()],
                              modifiers=[dict(zip(("vertices", "faces"), volume(c))) for c in more]))
    return dict(names=names, parts=parts, config=config, model_settings=settings,
                metadata={m.get("name"): m.text for m in main.iterfind("m:metadata", ns)}, **parts[0])


def placed_vertices(transform, vertices) -> np.ndarray:
    """Vertices where the build transform puts them (3MF row-vector convention)."""
    M = np.asarray(transform, float).reshape(4, 3)
    return np.asarray(vertices, float) @ M[:3] + M[3]


# Every project carries this, whatever it was made from: an STL has no notes of its own to pass on.
SAFETY_NOTE = ("NOT A MEDICAL DEVICE. No posting. Walking-only break-in for 14 days, 1 h on day 1 ramping as on the "
               "summary sheet; no sport until a clinician has signed the summary sheet. Check both feet after every "
               "wear; stop on any new pain, numbness, tingling or burning, a red mark, blister or other skin finding "
               "still there the next day, or an existing pain getting worse, and don't wear it again until reviewed.")


def _firm(zone):
    """The insole's firm zone as given (a dict, or its JSON in a 3MF's note) -> dict(polygon, infill_pct), or None
    for none or one this can't use (then the whole insole prints at one infill, as before)."""
    if isinstance(zone, str):
        try:
            zone = json.loads(zone)
        except ValueError:
            return None
    if not isinstance(zone, dict):
        return None
    import shapely

    poly, pct = zone.get("polygon"), zone.get("infill_pct")
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 < pct <= 100 or pct != int(pct):
        return None                                  # a whole percentage, not rounded from something else
    pct = int(pct)
    try:
        pts = np.asarray(poly, float)
    except (TypeError, ValueError, OverflowError):
        return None
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3 or not np.isfinite(pts).all():
        return None
    shape = shapely.Polygon(pts)
    if not shape.is_valid or shape.area <= 0:        # crossing itself, or flat: no block to fill
        return None
    return dict(polygon=pts.tolist(), infill_pct=pct)


def _insole_report(mesh_path: Path) -> dict:
    """The JSON beside the mesh, if there is one."""
    try:
        report = json.loads(mesh_path.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return report if isinstance(report, dict) else {}


def _load_insole(mesh_path: Path, *, stl_report: dict | None = None):
    """An insole file -> (vertices, faces, name, notes, firm zone or None). A 3MF must be the plain one ``footscan insole``
    writes: one object with its own mesh, placed by a turn about z (no mirror, no scale). Any other 3MF
    (a Bambu project, several objects) is refused, since reading only its vertices would be wrong."""
    import xml.etree.ElementTree as ET

    mesh_path = Path(mesh_path)
    if not mesh_path.is_file():   # said as it is, not as "a 3MF this can't read"
        raise FileNotFoundError(f"{mesh_path}: no such file")
    if mesh_path.suffix.lower() == ".3mf":
        from .insole import read_3mf

        def refuse(why):
            return ValueError(f"{mesh_path.name}: {why}; give the insole .3mf or .stl that footscan insole wrote")

        try:
            r = read_3mf(mesh_path)
        except (OSError, KeyError, ValueError, zipfile.BadZipFile, ET.ParseError):
            raise refuse("not a 3MF file this can read") from None
        if not r["single"]:
            raise refuse("it isn't one insole (a Bambu project, or several objects)")
        if (r["unit"] or "millimeter") != "millimeter":  # 3MF's own default is millimetres
            # its numbers would be read as millimetres: an insole in inches would come out 25.4 times too small
            raise refuse(f"its sizes are in {r['unit']} units, not millimetres")
        M = np.asarray(r["transform"] or [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0], float).reshape(4, 3)[:3]
        if not (np.allclose(M @ M.T, np.eye(3), atol=1e-4) and np.linalg.det(M) > 0 and abs(M[2, 2] - 1) < 1e-4):
            raise refuse("its placement mirrors, scales or tilts it")
        return (r["vertices"], r["faces"], r["metadata"].get("Title") or mesh_path.stem,
                r["metadata"].get("Description") or "", _firm(r["metadata"].get("footscan:firm_zone")))
    import trimesh

    m = trimesh.load(mesh_path, force="mesh")
    # an STL has no notes; footscan insole writes <name>.json beside it, which says which foot and whether
    # the shape is synthetic test geometry (labelled so in the project, as the 3MF is)
    report = _insole_report(mesh_path) if stl_report is None else stl_report
    tag = "SYNTHETIC TEST GEOMETRY, not a foot. " if report.get("synthetic") else ""
    foot = report.get("foot") if report.get("foot") in ("left", "right") else None
    notes = tag + (f"Footscan first-fit insole ({foot} foot)." if foot else "")
    zone = _firm(report.get("firm_zone"))
    return np.asarray(m.vertices), np.asarray(m.faces), tag + mesh_path.stem, notes.strip(), zone


def check_output(out: Path, inputs) -> None:
    """Refuse an output that would destroy something: one of the inputs, a file that isn't a .3mf, or a .3mf
    that isn't a project this wrote (an insole 3MF, or any other Bambu Studio project). Replacing an earlier
    insole project is fine until it's saved again in Bambu Studio (it may hold changes made there): refused."""
    out = Path(out)
    if out.suffix.lower() != ".3mf":
        raise ValueError(f"the project to write must be a .3mf file, not {out.name!r}")
    if any(Path(i).resolve() == out.resolve() for i in inputs):
        raise ValueError(f"{out.name} is one of the insole files: name a new file for the project")
    if len({Path(i).resolve() for i in inputs}) < len(inputs):
        raise ValueError("the same insole file is given twice: give the left and the right")
    if out.exists():
        import xml.etree.ElementTree as ET

        try:
            with zipfile.ZipFile(out) as z:
                root = ET.fromstring(z.read("3D/3dmodel.model"))
                meta = {m.get("name"): (m.text or "") for m in root.iterfind(f"{{{_CORE}}}metadata")}
                # Bambu Studio keeps the Designer when it saves a project but writes that day's date as its
                # ModificationDate (Format_bbs_3mf.cpp, _add_model_file_to_archive), which this leaves empty:
                # a project saved again in the app, maybe with someone's changes, isn't replaced
                ours = ("Metadata/project_settings.config" in z.namelist() and meta.get("Designer") == "footscan"
                        and not meta.get("ModificationDate"))
        except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError):
            ours = False
        if not ours:  # an insole file, or a project of something else saved in Bambu Studio
            raise ValueError(f"{out.name} already exists and isn't a project this wrote: name a new file for the "
                             f"project")


def _project_report(parts, out, cfg, filament_changes):
    plates = []
    for number, part in enumerate(parts, 1):
        V, placement, firm = part["vertices"], part["placement"], part["firm"]
        size = V.max(0) - V.min(0)
        plates.append(dict(name=part["name"], plate=number, length_mm=round(float(size.max()), 1),
                           size_mm=[round(float(x), 1) for x in size], angle_deg=placement["angle_deg"],
                           room_mm=placement["room_mm"], firm_infill_pct=firm["infill_pct"] if firm else None))
    return dict(path=str(out), plates=plates, printer=cfg["printer_settings_id"], process=cfg["print_settings_id"],
                filament=cfg["filament_settings_id"][0], bed_type=cfg["curr_bed_type"],
                changed=sorted(TPU_INSOLE_PROCESS), filament_changed=filament_changes or {},
                **{k: plates[0][k] for k in ("length_mm", "size_mm", "angle_deg", "room_mm")})


def tpu_project(mesh_paths, out: Path, profiles: Path, *, printer: str, process: str, filament: str,
                bed_type: str, filament_changes: dict[str, str] | None = None,
                app_version: str = DEFAULT_APP_VERSION) -> dict:
    """Insole files (the plain 3MF or STL the insole command wrote) -> one Bambu Studio TPU project.

    One insole per plate, in the order given (left then right makes plate 1 the left).
    """
    if isinstance(mesh_paths, (str, Path)):
        mesh_paths = [mesh_paths]
    if not 1 <= len(mesh_paths) <= MAX_PARTS:  # before any file is read
        raise ValueError(f"one to {MAX_PARTS} insole files (one per plate: a left and a right), not {len(mesh_paths)}")
    check_output(out, mesh_paths)
    cfg = project_config(profiles, printer, process, filament, bed_type=bed_type,
                         filament_changes=filament_changes, app_version=app_version)
    parts, descriptions, feet = [], [], []
    for mp in mesh_paths:
        V, F, name, description, firm = _load_insole(mp)
        placement = place_on_bed(V, cfg["printable_area"], cfg.get("bed_exclude_area") or [])
        parts.append(dict(vertices=V, faces=F, name=name, placement=placement, firm=firm))
        if description and description not in descriptions:
            descriptions.append(description)
        feet.append(m.group(1) if (m := re.search(r"\((left|right) foot\)", description)) else None)
    if len(feet) == 2 and feet[0] is not None and feet[0] == feet[1]:
        raise ValueError(f"both insoles are for the {feet[0]} foot: give the left and the right")
    title = parts[0]["name"] if len(parts) == 1 else " + ".join(p["name"] for p in parts)
    # the whole note, not just its first words: a 3MF whose notes only say "NOT A MEDICAL DEVICE" would
    # otherwise lose the break-in and clinician lines (docs/SAFETY.md)
    if not any(SAFETY_NOTE in d for d in descriptions):  # e.g. from an STL, which has no notes
        descriptions.append(SAFETY_NOTE)
    report = _project_report(parts, out, cfg, filament_changes)
    write_project(parts, out, cfg, title=title, description=" ".join(descriptions))
    return report


_PAIR_RULE = (f"--firmness-pair needs two different whole numbers, each 0 or above {FIRM_ABOVE_PCT} "
              "and at most 100 (for example 60,100)")


def _pair_infills(infills) -> list[int]:
    try:
        a, b = infills
    except (TypeError, ValueError):
        raise ValueError(_PAIR_RULE) from None
    for pct in (a, b):
        if (isinstance(pct, bool) or not isinstance(pct, (int, float))
                or not (pct == 0 or FIRM_ABOVE_PCT < pct <= 100) or pct != int(pct)):
            raise ValueError(_PAIR_RULE)
    if a == b:
        raise ValueError(_PAIR_RULE)
    return sorted((int(a), int(b)))


def firmness_pair(mesh_path: Path, out: Path, profiles: Path, *, infills, printer: str, process: str, filament: str,
                  bed_type: str, filament_changes: dict[str, str] | None = None,
                  app_version: str = DEFAULT_APP_VERSION) -> dict:
    """Print the same piece twice. Keep its arch outline and change only the infill inside it.

    A zero leaves off the modifier, so the arch prints like the rest of the piece.
    """
    infills = _pair_infills(infills)
    mesh_path = Path(mesh_path)
    check_output(out, [mesh_path])
    report = _insole_report(mesh_path)
    V, F, name, notes, firm = _load_insole(mesh_path, stl_report=report)
    if firm is None:
        raise ValueError("No readable firm zone. Make the piece again without --firm-infill 0 "
                         "so the file includes the arch zone's outline.")
    # A whole insole's report can include its trial's measurements under the same key.
    is_3mf = mesh_path.suffix.lower() == ".3mf"
    trial = report.get("arch_trial") is True or (is_3mf and "arch trial" in name.lower())
    if trial and not is_3mf:
        notes = notes.replace("first-fit insole", "arch trial")

    cfg = project_config(profiles, printer, process, filament, bed_type=bed_type,
                         filament_changes=filament_changes, app_version=app_version)
    placement = place_on_bed(V, cfg["printable_area"], cfg.get("bed_exclude_area") or [])
    base = TPU_INSOLE_PROCESS["sparse_infill_density"]
    parts = []
    for pct in infills:
        label = f"arch zone {pct}% infill" if pct else f"one infill ({base} everywhere)"
        zone = dict(firm, infill_pct=pct) if pct else None
        parts.append(dict(vertices=V, faces=F, name=f"{name}, {label}", placement=placement, firm=zone))

    lines = [notes] if notes else []
    if SAFETY_NOTE not in notes:
        lines.append(SAFETY_NOTE)
    first = f"{infills[0]}%" if infills[0] else f"{base} everywhere"
    lines.append(f"Two prints of the same piece for the same foot. Only the arch zone's infill changes "
                 f"(plate 1 at {first}, plate 2 at {infills[1]}%). They look identical, so mark each one's "
                 "underside with its infill as it comes off the plate.")
    if trial:
        lines.append("Test piece only. Press the arch with a thumb. Never stand or walk on it.")
    else:
        lines.append("Stand on each in turn, in the shoe, for a few minutes only. "
                     "Don't wear one on each foot as a pair.")
    info = _project_report(parts, out, cfg, filament_changes)
    write_project(parts, out, cfg, title=f"{name}, two arch firmnesses", description="\n".join(lines))
    return dict(info, infills=infills, arch_trial=trial)


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m footscan.bambu",
                                 description="insole 3MF/STL -> Bambu Studio project with TPU settings")
    ap.add_argument("files", type=Path, nargs="+",
                    help=f"the insole .3mf (from `footscan insole`) or .stl files, one per plate (at most "
                         f"{MAX_PARTS}: a left and a right)")
    ap.add_argument("-o", "--output", type=Path, required=True,
                    help="the Bambu Studio project to write (.3mf; a new file, or an earlier project)")
    ap.add_argument("--profiles", type=Path, required=True,
                    help="Bambu Studio's BBL profile folder, e.g. BambuStudio.app/Contents/Resources/profiles/BBL")
    ap.add_argument("--printer", default="Bambu Lab X1 Carbon 0.4 nozzle")
    ap.add_argument("--process", default="0.20mm Standard @BBL X1C")
    ap.add_argument("--filament", default="Bambu TPU 95A HF @BBL X1C")
    ap.add_argument("--bed-type", default="Textured PEI Plate", choices=BED_TYPES)
    ap.add_argument("--firmness-pair", metavar="A,B",
                    help="print one arch trial or insole twice, softer first (e.g. 60,100 or 0,100 for one "
                         "infill everywhere on the first plate)")
    ap.add_argument("--max-flow", type=float, default=None,
                    help=f"filament max volumetric speed (mm^3/s), lower for a slower spool "
                         f"(more than 0, at most {MAX_FLOW_LIMIT:g})")
    ap.add_argument("--app-version", default=DEFAULT_APP_VERSION,
                    help="Bambu Studio version to write (not newer than the app that will open it)")
    a = ap.parse_args(argv)
    if a.max_flow is not None and not 0 < a.max_flow <= MAX_FLOW_LIMIT:
        ap.error(f"--max-flow must be more than 0 and at most {MAX_FLOW_LIMIT:g} mm^3/s, not {a.max_flow:g}")
    fil = {"filament_max_volumetric_speed": f"{a.max_flow:g}"} if a.max_flow is not None else None
    settings = dict(printer=a.printer, process=a.process, filament=a.filament, bed_type=a.bed_type,
                    filament_changes=fil, app_version=a.app_version)
    try:  # refusals (file count, output, presets, the bed) are one-line errors, not tracebacks
        if a.firmness_pair is None:
            info = tpu_project(a.files, a.output, a.profiles, **settings)
        else:
            if len(a.files) != 1:
                ap.error("--firmness-pair needs exactly one file, an arch trial or a whole insole")
            values = a.firmness_pair.split(",")
            if len(values) != 2 or not all(v.strip().isdecimal() for v in values):
                ap.error(_PAIR_RULE)
            info = firmness_pair(a.files[0], a.output, a.profiles, infills=list(map(int, values)), **settings)
    except (ValueError, FileNotFoundError) as e:
        ap.error(str(e))
    except KeyError as e:
        ap.error(f"not in this preset: {e}")
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
