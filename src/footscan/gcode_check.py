"""Checks on sliced G-code before it goes to the printer, and how firm each zone was actually filled.

Nothing here writes G-code. It reads a file a slicer made (Bambu Studio's ``.gcode.3mf``, from "Export plate
sliced file", or a plain ``.gcode`` from any slicer), walks every move the nozzle makes, and answers two
questions:

1. Is it safe to send? Every extruding move of the model stays inside the bed's printable area and height and
   outside the printer's no-print corner; no nozzle or bed temperature is set above what the file's own filament
   settings say; no move pushes plastic faster than the filament's flow limit (soft TPU buckles in the extruder
   when pushed too hard). The printer's own start and end sequences (wipe, purge into the chute at negative x,
   calibration) are left out of the bounds check: they are the printer maker's, not ours. Their temperatures are
   held to the filament's top temperature (``nozzle_temperature_range_high``), since an X1 heats past the printing
   temperature to purge. A limit the file doesn't give is a problem, not a pass: unchecked is not safe.
2. Did the firm arch zone really print firmer? For each zone given (a plan polygon, mm, in bed coordinates),
   the plastic laid as infill inside it is divided by the area that infill covered, layer by layer, which gives
   the fill fraction the slicer actually printed there. That is a check on the modifier in our Bambu project
   (bambu.write_project), which until now was only ever looked at in Bambu Studio's preview.

The fill fraction is measured on a grid of ``cell_mm`` squares (zone_fill): the infill laid over the space between
the shells, less the squares walls run through. A square half filled by a wall's edge still counts as space, so a
narrow zone next to walls reads a little low. It is a comparison between zones of the same file, not a lab number.
"""
from __future__ import annotations

import io
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path

import numpy as np

FILAMENT_DIAMETER_MM = 1.75

# Judgments from the SYNTHETIC PrusaSlicer comparison in docs/gcode-check.md. Walls and the grid can read a
# firm zone low. Require half the requested increase and allow up to halfway to the next firmer plate.
MIN_ARCH_INCREASE_FRACTION = 0.5

# Feature labels: Bambu Studio and OrcaSlicer write "; FEATURE: Sparse infill", PrusaSlicer ";TYPE:Internal infill".
# Moves under these labels are the printer's own sequences, not the model.
MACHINE_FEATURES = {"custom", "purge", ""}
# Towers are sliced on the plate like the model: held to every safety check, but kept out of the zone measures.
TOWER_FEATURES = {"prime tower", "wipe tower"}
# Sparse infill is what a zone's infill setting prints (PrusaSlicer's "Internal infill" is its sparse infill). Solid
# infill is shell: on a sloping top the slicer lays it a few layers under every step, and counted as infill it read
# a sloped zone firmer than its setting. It is measured apart (zone_fill's solid_infill), and as plastic in "solid".
INFILL_FEATURES = {"sparse infill", "internal infill"}
SOLID_INFILL_FEATURES = {"internal solid infill", "solid infill"}
SURFACE_FEATURES = {"top surface", "bottom surface", "top solid infill", "ironing"}

# Bambu: "; FEATURE: x"; Prusa: ";TYPE:x"
_FEATURE = re.compile(r";\s*(?:FEATURE|TYPE)\s*:\s*(.*)$", re.IGNORECASE)
_SETTING = re.compile(r"^;\s*([A-Za-z_][\w]*)\s*=\s*(.*)$")
# A letter and its number; spaces between words are optional ("G1X300Y100E1"), and G-code has no exponent
# notation, so "E1" is always the E word.
_WORD = re.compile(r"([A-Za-z])\s*([-+]?\d*\.?\d+)")
_LAYER = re.compile(r";\s*(?:LAYER_CHANGE|CHANGE_LAYER)\b", re.IGNORECASE)
# Bambu Studio and OrcaSlicer mark where the printer's own end sequence starts; everything after it is the
# printer maker's (wipe, purge into the chute), not the model, whatever feature label came last.
_MACHINE_END = re.compile(r";\s*MACHINE_END_GCODE_START\b", re.IGNORECASE)

# Slicers write X and Y to 3 decimals and E to 5, and run TPU right at its flow limit, so on a tiny move the rounding
# alone can read as too fast. Each move is judged with its plastic as small and its path as long as those digits
# allow: E less half its last digit, the path plus the most two rounded end points can add (sqrt(2) x 0.0005).
ROUND_E_MM = 0.000005
ROUND_XY_MM = 0.00071
BOUNDS_STEP_MM = 1.0      # moves are checked against the bed and the no-print corner at points this far apart
# Bambu Studio's plate types (curr_bed_type) -> the settings key holding that plate's bed temperature
BED_TEMP_KEYS = {"Cool Plate": "cool_plate_temp", "Engineering Plate": "eng_plate_temp",
                 "High Temp Plate": "hot_plate_temp", "Textured PEI Plate": "textured_plate_temp",
                 "Smooth PEI Plate": "hot_plate_temp", "Supertack Plate": "supertack_plate_temp"}


@dataclass
class Move:
    """One extruding move: start and end (mm), filament pushed (mm of filament), path length (mm), speed (mm/s),
    its feature and layer, and for an arc (G2/G3) its centre and direction."""
    x0: float
    y0: float
    x1: float
    y1: float
    z: float
    e: float
    length: float
    speed: float
    feature: str
    layer: int
    arc: tuple[float, float, bool] | None = None      # (centre x, centre y, clockwise)


@dataclass
class Parsed:
    moves: list[Move] = field(default_factory=list)
    # (line number, degrees C, set during the printer's own sequences?)
    nozzle_temps: list[tuple[int, float, bool]] = field(default_factory=list)
    bed_temps: list[tuple[int, float, bool]] = field(default_factory=list)
    settings: dict[str, str] = field(default_factory=dict)
    layer_z: dict[int, float] = field(default_factory=dict)    # layer index -> z of its first extruding move
    # the nozzle target in force whenever the model's own lines were laid: (line it was set on, degrees C), once each
    model_nozzle_targets: list[tuple[int, float]] = field(default_factory=list)
    # commands whose effect this reader doesn't model, so the file can't be passed: (line number, what)
    unsupported: list[tuple[int, str]] = field(default_factory=list)


def read_gcode(path: Path, plate: int = 1) -> str:
    """The G-code text of a ``.gcode`` file, or of plate ``plate`` in a Bambu ``.gcode.3mf``
    (``Metadata/plate_<n>.gcode``)."""
    path = Path(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            name = f"Metadata/plate_{plate}.gcode"
            if name not in z.namelist():
                have = sorted(n for n in z.namelist() if n.endswith(".gcode"))
                raise ValueError(f"{path.name} has no {name} (it has: {', '.join(have) or 'no G-code; slice it first'})")
            return z.read(name).decode("utf-8", errors="replace")
    return path.read_text(encoding="utf-8", errors="replace")


def _sweep(x0, y0, x1, y1, cx, cy, clockwise: bool) -> tuple[float, float]:
    """An arc's start angle and signed sweep (radians) about (cx, cy); same start and end is a full circle."""
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    sweep = ((a0 - a1) if clockwise else (a1 - a0)) % (2 * math.pi)
    if sweep == 0.0:
        sweep = 2 * math.pi
    return a0, (-sweep if clockwise else sweep)


def _arc_length(x0, y0, x1, y1, i, j, clockwise: bool) -> float:
    """Length of a G2 (clockwise) or G3 arc from (x0, y0) to (x1, y1) about (x0 + i, y0 + j)."""
    _, sweep = _sweep(x0, y0, x1, y1, x0 + i, y0 + j, clockwise)
    return math.hypot(i, j) * abs(sweep)


def parse(text: str) -> Parsed:
    """Walk the G-code: positions (absolute or relative), extrusion (M82 absolute or M83 relative, G92 resets),
    feed rate, arcs (G2/G3 with I, J), temperatures (M104/M109 nozzle, M140/M190 bed), feature labels, layers,
    and the ``; key = value`` settings slicers write into the file."""
    out = Parsed()
    x = y = z = e = 0.0
    f = 0.0                                   # mm/min
    abs_xyz, abs_e = True, True
    feature = ""
    layer = -1
    target: tuple[int, float] | None = None      # the nozzle target last set: (line, degrees C)
    speed_factor = flow_factor = 1.0             # M220 (feed rate override) and M221 (flow override), as fractions
    off = {"X": 0.0, "Y": 0.0, "Z": 0.0}         # G92 X/Y/Z: where the nozzle really is = written coordinate + offset
    for n, raw in enumerate(io.StringIO(text), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith(";"):
            m = _FEATURE.match(line)
            if m:
                feature = m.group(1).strip().lower()
            elif _LAYER.match(line):
                layer += 1
            elif _MACHINE_END.match(line):
                feature = "custom"
            else:
                s = _SETTING.match(line)
                if s:
                    out.settings.setdefault(s.group(1), s.group(2).strip())
            continue
        code, _, _comment = line.partition(";")
        words = {k.upper(): float(v) for k, v in _WORD.findall(code)}
        first = _WORD.match(code.strip())
        cmd = f"{first.group(1).upper()}{float(first.group(2)):g}" if first else ""
        if cmd:
            words.pop(cmd[0], None)                  # the command's own letter is not a parameter
        machine = feature in MACHINE_FEATURES
        if cmd in ("G0", "G1", "G2", "G3"):
            nx = (words["X"] + off["X"] if abs_xyz else x + words["X"]) if "X" in words else x
            ny = (words["Y"] + off["Y"] if abs_xyz else y + words["Y"]) if "Y" in words else y
            nz = (words["Z"] + off["Z"] if abs_xyz else z + words["Z"]) if "Z" in words else z
            if "F" in words:
                f = words["F"]
            de = 0.0
            if "E" in words:
                de = words["E"] - e if abs_e else words["E"]
                e = words["E"] if abs_e else e + words["E"]
            arc = None
            if cmd in ("G2", "G3") and "I" not in words and "J" not in words:
                # the radius form (R) or no centre at all: not modelled, so its path can't be checked
                if not machine:
                    out.unsupported.append((n, f"{cmd} arc without I/J (radius form)"))
                length = 0.0
                arc = None
            elif cmd in ("G2", "G3"):
                i, j = words.get("I", 0.0), words.get("J", 0.0)
                length = _arc_length(x, y, nx, ny, i, j, cmd == "G2")
                arc = (x + i, y + j, cmd == "G2")
            else:
                length = math.hypot(nx - x, ny - y)
            if de > 0 and length > 0:
                if layer >= 0 and layer not in out.layer_z and not machine:
                    out.layer_z[layer] = nz
                out.moves.append(Move(x, y, nx, ny, nz, de * flow_factor, length, f / 60.0 * speed_factor, feature,
                                      layer, arc))
                if not machine and target is not None and target not in out.model_nozzle_targets:
                    out.model_nozzle_targets.append(target)
            x, y, z = nx, ny, nz
        elif cmd == "G90":
            abs_xyz = True
        elif cmd == "G91":
            abs_xyz = False
        elif cmd == "M82":
            abs_e = True
        elif cmd == "M83":
            abs_e = False
        elif cmd == "G92":
            if "E" in words:
                e = words["E"]
            for k, here in (("X", x), ("Y", y), ("Z", z)):
                if k in words:                       # the nozzle stays put; only its coordinate is renamed
                    off[k] = here - words[k]
        elif cmd in ("M104", "M109") and ("S" in words or "R" in words):
            t = words.get("S", words.get("R"))      # M109 R: wait for this temperature, heating or cooling
            out.nozzle_temps.append((n, t, machine))
            target = (n, t)
        elif cmd in ("M140", "M190") and ("S" in words or "R" in words):
            out.bed_temps.append((n, words.get("S", words.get("R")), machine))
        elif cmd == "M220" and "S" in words:
            speed_factor = words["S"] / 100.0
        elif cmd == "M221" and "S" in words:
            flow_factor = words["S"] / 100.0
    return out


def _numbers(value: str | None) -> list[float]:
    if not value:
        return []
    return [float(v) for v in re.findall(r"-?\d+\.?\d*", value)]


def _area_points(value: str | None) -> list[tuple[float, float]]:
    """A slicer's ``printable_area`` / ``bed_shape`` ("0x0,256x0,256x256,0x256") -> points."""
    if not value:
        return []
    return [(float(a), float(b)) for a, b in re.findall(r"(-?\d+\.?\d*)x(-?\d+\.?\d*)", value)]


def _rings(zone) -> list[list[tuple[float, float]]]:
    """A zone as given: one ring of points ``[[x, y], ...]``, or several rings ``[[[x, y], ...], ...]`` (outlines
    and holes alike: a point is in the zone when it is inside an odd number of them)."""
    zone = [r for r in zone if len(r)]
    if zone and isinstance(zone[0][0], (list, tuple)):
        return [[(float(x), float(y)) for x, y, *_ in ring] for ring in zone if len(ring) >= 3]
    return [[(float(x), float(y)) for x, y, *_ in zone]] if len(zone) >= 3 else []


def _inside(zone, px, py) -> np.ndarray:
    """Point-in-zone (even-odd rule over all its rings) for arrays of points."""
    px, py = np.asarray(px, float), np.asarray(py, float)
    inside = np.zeros(px.shape, bool)
    for pts in _rings(zone):
        for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
            cross = (ay > py) != (by > py)
            with np.errstate(divide="ignore", invalid="ignore"):
                xint = ax + (py - ay) * (bx - ax) / (by - ay)
            inside ^= cross & (px < xint)
    return inside


def _pieces(moves: list[Move], step: float):
    """Every move cut into pieces no longer than ``step`` (along the arc, for an arc): each piece's middle (x, y)
    and the index of its move. -> (x, y, index)."""
    if not moves:
        return np.zeros(0), np.zeros(0), np.zeros(0, int)
    xs, ys, idx = [], [], []
    lines = [k for k, m in enumerate(moves) if m.arc is None]
    if lines:
        a = np.array([(moves[k].x0, moves[k].y0, moves[k].x1, moves[k].y1, moves[k].length) for k in lines])
        n = np.maximum(1, np.ceil(a[:, 4] / step)).astype(int)
        which = np.repeat(np.arange(len(a)), n)
        t = (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n) + 0.5) / n[which]
        xs.append(a[which, 0] + (a[which, 2] - a[which, 0]) * t)
        ys.append(a[which, 1] + (a[which, 3] - a[which, 1]) * t)
        idx.append(np.asarray(lines)[which])
    for k, m in enumerate(moves):
        if m.arc is None:
            continue
        cx, cy, cw = m.arc
        a0, sweep = _sweep(m.x0, m.y0, m.x1, m.y1, cx, cy, cw)
        r = math.hypot(m.x0 - cx, m.y0 - cy)
        n = max(1, math.ceil(m.length / step))
        ang = a0 + sweep * (np.arange(n) + 0.5) / n
        xs.append(cx + r * np.cos(ang))
        ys.append(cy + r * np.sin(ang))
        idx.append(np.full(n, k))
    return np.concatenate(xs), np.concatenate(ys), np.concatenate(idx)


@dataclass
class Limits:
    """What the moves are held to. Unset values are read from the file's own settings; a flow limit given here
    can only lower the file's, never raise it."""
    printable_area: list[tuple[float, float]] | None = None
    exclude_area: list[tuple[float, float]] | None = None
    printable_height: float | None = None
    max_nozzle_c: float | None = None
    max_machine_nozzle_c: float | None = None   # during the printer's own sequences (purge, wipe)
    max_bed_c: float | None = None
    max_flow_mm3s: float | None = None
    flow_tolerance: float = 1.05      # slicers round speeds; a move up to 5% over the limit is not flagged
    bounds_margin_mm: float = 0.5     # a line's half-width may sit on the edge of the printable area


def limits_from(settings: dict[str, str], given: Limits | None = None) -> Limits:
    """The checks' limits: those given, else the slicer's own settings written in the file (Bambu/Orca names
    first, then PrusaSlicer's)."""
    g = given or Limits()
    if g.max_flow_mm3s is not None and not 0 < g.max_flow_mm3s < math.inf:
        # inf too: as the only limit it would pass every move unchecked
        raise ValueError(f"a flow limit of {g.max_flow_mm3s:g} mm^3/s: it must be a number above 0")
    area = g.printable_area or _area_points(settings.get("printable_area") or settings.get("bed_shape"))
    excl = g.exclude_area or _area_points(settings.get("bed_exclude_area"))
    height = g.printable_height or (_numbers(settings.get("printable_height") or settings.get("max_print_height"))
                                    or [None])[0]
    # Per-filament settings are lists, one value per filament. Which filament prints which line isn't tracked, so
    # a file with several is held to the strictest of them (the lowest cap), never to another filament's looser one.
    temps = _numbers(settings.get("nozzle_temperature") or settings.get("temperature"))
    first = _numbers(settings.get("nozzle_temperature_initial_layer") or settings.get("first_layer_temperature"))
    per_filament = [max(t, first[i] if i < len(first) else t) for i, t in enumerate(temps)]
    nozzle = g.max_nozzle_c or min(per_filament, default=None)
    machine = g.max_machine_nozzle_c or max(min(_numbers(settings.get("nozzle_temperature_range_high")),
                                                default=0.0), nozzle or 0.0) or None
    # Bambu/Orca keep a temperature per plate type and name the plate in use (curr_bed_type): only that plate's
    # count, or an unused plate's hotter setting would pass. Without a plate named, there is no bed limit.
    plate = BED_TEMP_KEYS.get((settings.get("curr_bed_type") or "").strip())
    if plate:
        bed_keys = (plate, plate + "_initial_layer")
    elif any(k in settings for k in BED_TEMP_KEYS.values()):
        bed_keys = ()
    else:
        bed_keys = ("bed_temperature", "first_layer_bed_temperature")      # PrusaSlicer
    # per filament: the higher of its first-layer and later bed temperatures; then the strictest filament's
    # (zip_longest: a key with fewer values than filaments mustn't drop the others' caps)
    per_filament = [max(v for v in vals if v is not None) for vals in
                    zip_longest(*(v for v in (_numbers(settings.get(k)) for k in bed_keys) if v))] \
        if bed_keys else []
    bed = g.max_bed_c or min(per_filament, default=None)
    # the filament's limit and PrusaSlicer's print-wide one, whichever are set: 0 means no limit there, and a
    # filament's "0" mustn't hide the print's own limit
    own = min([v for k in ("filament_max_volumetric_speed", "max_volumetric_speed")
               for v in _numbers(settings.get(k)) if v > 0], default=None)
    flow = min(v for v in (own, g.max_flow_mm3s) if v) if (own or g.max_flow_mm3s) else None
    return Limits(area or None, excl or None, height, nozzle, machine, bed, flow, g.flow_tolerance,
                  g.bounds_margin_mm)


@dataclass
class Report:
    problems: list[str]
    notes: list[str]
    max_flow_mm3s: float
    zones: list[dict]

    @property
    def ok(self) -> bool:
        return not self.problems


def _layer_heights(layer_z: dict[int, float]) -> dict[int, float]:
    """Each layer's own height: its z less the layer below's (the first layer: its z), so a thicker first layer
    or variable layer heights are measured as printed."""
    out, below = {}, 0.0
    for k in sorted(layer_z):
        out[k] = layer_z[k] - below
        below = layer_z[k]
    return out


def _samples(moves: list[Move], cell_mm: float) -> dict:
    """Every model move cut into pieces no longer than half a cell: each piece's middle (x, y), its layer and z, the
    filament it carries (mm), and whether it is (sparse) infill, a wall, solid infill (``shell``) or support. So a
    long line counts in every square it crosses."""
    sel = [m for m in moves if m.length > 0]
    x, y, idx = _pieces(sel, cell_mm / 2)
    if not sel:
        none = np.zeros(0, bool)
        return dict(x=x, y=y, layer=np.zeros(0, int), z=np.zeros(0), e=np.zeros(0), infill=none, wall=none,
                    shell=none, support=none)
    a = np.array([(m.e, m.layer, m.z) for m in sel])
    fill = np.array([m.feature in INFILL_FEATURES for m in sel])
    wall = np.array([("wall" in m.feature) or ("perimeter" in m.feature) for m in sel])
    shell = np.array([m.feature in SOLID_INFILL_FEATURES for m in sel])
    support = np.array(["support" in m.feature for m in sel])
    share = np.bincount(idx, minlength=len(sel))
    return dict(x=x, y=y, layer=a[idx, 1].astype(int), z=a[idx, 2], e=a[idx, 0] / share[idx], infill=fill[idx],
                wall=wall[idx], shell=shell[idx], support=support[idx])


def zone_fill(samples: dict, zone, layer_heights: dict[int, float], top_layers: int, bottom_layers: int,
              cell_mm: float = 4.0, *, top_mm: float = 0.0, bottom_mm: float = 0.0,
              layer_z: dict[int, float] | None = None, filament_mm: float = FILAMENT_DIAMETER_MM) -> dict:
    """How much plastic was laid inside ``zone`` (plan rings, bed mm; see _rings), two ways, on a grid of
    ``cell_mm`` squares. A square belongs to the zone when its middle does, and to the insole when anything was
    printed in it on any layer (the solid bottom and top shells cover every square of a sliced part, so a square
    sparse lines skip is still counted); its top is the highest layer printed there (an insole is a height field:
    no overhangs).

    ``infill``: the sparse infill's own fill fraction, the number to set beside the slicer's infill setting. The
    space it is measured over is every square of the zone, on every layer between the bottom shell
    (``bottom_layers`` up from the lowest layer printed in that square: the bed, or where an overhang such as the
    arch wall starts, since the air under an overhang is no part of the insole) and the top shell (``top_layers``
    under that square's own top, since an insole's top is curved), whether a line crossed it or not, less the
    squares a wall or solid infill runs through on that layer (solid infill is shell, laid under each step of a
    sloping top); each layer at its own height (``layer_heights``). A shell is at least its count of layers AND at
    least its minimum thickness (``top_mm``, ``bottom_mm``: slicers add solid layers until both hold, so thin layers
    mean more of them). The plastic is the sparse infill laid in that space. Support isn't the insole: it doesn't
    set where a square starts.

    ``solid``: all the plastic in the zone's squares, shells and walls included, over their volume (area times
    the square's top). This is closer to what the foot feels: where the insole is thin, the shells are most of it
    and the infill setting changes little.

    ``solid_infill``: the share of that space (by volume) the slicer laid as solid infill instead: under each step
    of a sloping top, and everywhere in a zone set to 100%, which slicers print as solid infill. It is left out of
    ``infill``'s space, so a slope doesn't read firmer than its setting; a firm zone at 100% shows here.

    -> dict(infill, solid_infill, solid, layers) (fractions 0-1, or None when nothing was laid there)."""
    x, y = samples["x"], samples["y"]
    if not x.size:
        return dict(infill=None, solid_infill=None, solid=None, layers=0)
    cx = np.floor(x / cell_mm).astype(np.int64)
    cy = np.floor(y / cell_mm).astype(np.int64)
    cells, inv = np.unique(np.column_stack([cx, cy]), axis=0, return_inverse=True)
    inv = inv.ravel()
    in_zone = _inside(zone, (cells[:, 0] + 0.5) * cell_mm, (cells[:, 1] + 0.5) * cell_mm)
    keep = in_zone[inv]
    if not keep.any():
        return dict(infill=None, solid_infill=None, solid=None, layers=0)
    # renumber the zone's squares 0..k-1
    zone_ids = np.flatnonzero(in_zone)
    remap = np.full(len(cells), -1)
    remap[zone_ids] = np.arange(len(zone_ids))
    c = remap[inv[keep]]
    layer, z, e = samples["layer"][keep], samples["z"][keep], samples["e"][keep]
    fill, wall = samples["infill"][keep], samples["wall"][keep]
    shell, support = samples["shell"][keep], samples["support"][keep]
    k = len(zone_ids)
    top_layer = np.full(k, -1)
    np.maximum.at(top_layer, c, layer)
    top_z = np.zeros(k)
    np.maximum.at(top_z, c, z)
    a_fil = math.pi * (filament_mm / 2) ** 2
    area = cell_mm * cell_mm
    total = float((top_z * area).sum())
    solid = round(float(e.sum()) * a_fil / total, 3) if total else None
    # the space: (layer, square) pairs between the shells, less those a wall runs through; of those, the ones solid
    # infill runs through are measured apart (solid_infill), and the sparse infill over the rest
    walled = set(zip(layer[wall].tolist(), c[wall].tolist()))
    solid_at = set(zip(layer[shell].tolist(), c[shell].tolist()))
    lz = layer_z or {}
    eps = 1e-6
    top_z_of = np.array([lz.get(int(T), top_z[j]) for j, T in enumerate(top_layer)])
    # each square's lowest printed layer (not support) and the height its underside starts at: the bed (0) for a
    # square printed from the first layer up, higher under an overhang
    first_layer = np.full(k, np.iinfo(np.int64).max)
    np.minimum.at(first_layer, c[~support], layer[~support])
    first_layer = np.maximum(first_layer, 0)   # a line before the first layer marker is on the first layer
    base_z = np.array([lz.get(int(F), 0.0) - layer_heights.get(int(F), lz.get(int(F), 0.0)) for F in first_layer])
    space = []
    for L in sorted(layer_heights):
        if layer_heights[L] <= 0:
            continue
        z_L = lz.get(L, 0.0)
        above_bottom = (L - first_layer >= bottom_layers) & (z_L - layer_heights[L] - base_z >= bottom_mm - eps)
        under_top = above_bottom & (top_layer - L >= top_layers) & (top_z_of - z_L >= top_mm - eps)
        space += [(L, j) for j in np.flatnonzero(under_top).tolist() if (L, j) not in walled]
    infill, solid_infill, layers = None, None, 0
    if space:
        def volume(pairs):
            return float(sum(layer_heights[L] for L, _ in pairs)) * area

        sparse = [pair for pair in space if pair not in solid_at]
        solid_infill = round(volume([pair for pair in space if pair in solid_at]) / volume(space), 3)
        layers = len({L for L, _ in space})
        if sparse:
            sp = np.array(sparse)
            key = layer.astype(np.int64) * (k + 1) + c
            ok = np.isin(key, sp[:, 0].astype(np.int64) * (k + 1) + sp[:, 1]) & fill
            infill = round(float(e[ok].sum()) * a_fil / volume(sparse), 3)
    return dict(infill=infill, solid_infill=solid_infill, solid=solid, layers=layers)


class ProjectZone(list):
    """The same list of bed rings as a hand-drawn zone, with the plate's infill settings in percent."""

    def __init__(self, rings, base_pct: float, asked_pct: float, other_pct: float | None = None):
        super().__init__(rings)
        self.base_pct = base_pct
        self.asked_pct = asked_pct
        self.other_pct = other_pct  # the borrowed arch's infill, or the next higher request for this same zone


def _density(value) -> float:
    """A project density, sometimes repeated for each nozzle kind."""
    values = value if isinstance(value, list) else [value]
    try:
        pct, = {float(str(v).strip().removesuffix("%")) for v in values}
        if 0 <= pct <= 100:
            return pct
    except ValueError:
        pass
    raise ValueError(f"expected one sparse_infill_density percentage, got {value!r}")


def _modifier_densities(settings: ET.Element, plate: int, count: int) -> list[float]:
    """Follow the plate's model instance to its object. A plate without a modifier has no density override."""
    instance = settings.find(f"plate/metadata[@key='plater_id'][@value='{plate}']/../model_instance/"
                             "metadata[@key='object_id']")
    obj = settings.find(f"object[@id='{instance.get('value')}']") if instance is not None else None
    if obj is None:
        raise ValueError(f"could not find the object for plate {plate} in model_settings.config")
    modifiers = obj.findall("part[@subtype='modifier_part']")
    if len(modifiers) != count:
        raise ValueError(f"plate {plate} has {count} modifier volumes but settings for {len(modifiers)}")
    densities = []
    for mod in modifiers:
        setting = mod.find("metadata[@key='sparse_infill_density']")
        if setting is None:
            raise ValueError(f"no sparse_infill_density for the modifier on plate {plate}")
        densities.append(_density(setting.get("value")))
    return densities


def zones_from_project(project: Path | dict, plate: int = 1, rest_clear_mm: float = 6.0) -> dict[str, ProjectZone]:
    """The zones to measure in G-code sliced from one of our Bambu projects (bambu.write_project), in that plate's
    bed coordinates: ``firm arch zone`` (the modifier's plan: the union of its triangles seen from above) and
    ``rest of the insole`` (the insole's plan away from the firm zone by ``rest_clear_mm``, so the walls and the
    zone's edge don't blur the two). With one infill, measure the same arch as the other plate of a firmness
    pair, otherwise just ``insole``. Each list of rings carries its ``asked_pct``. For a borrowed arch, ``other_pct``
    is the other plate's request. For a modifier it is the next higher infill requested for the same zone
    on an identical piece in the same place, or None if no plate asks for more. Plates count from 1.
    Pass the result of bambu.read_project to use the same meshes and settings for both plates."""
    import shapely
    from shapely.ops import unary_union

    from footscan import bambu

    r = project if isinstance(project, dict) else bambu.read_project(Path(project))
    if not 1 <= plate <= len(r["parts"]):
        name = "project" if isinstance(project, dict) else Path(project).name
        raise ValueError(f"{name} has {len(r['parts'])} plate(s), not a plate {plate}")
    base = _density(r["config"].get("sparse_infill_density"))
    settings = ET.fromstring(r["model_settings"])

    def bed_transform(index):
        # Undo only the shift between plates in project space, keeping the piece's turn and position on its bed.
        transform = np.array(r["parts"][index]["transform"])
        transform[9:11] -= bambu.plate_offset(r["config"]["printable_area"], index)
        return transform

    def same_mesh(a, b):
        return np.array_equal(a["vertices"], b["vertices"]) and np.array_equal(a["faces"], b["faces"])

    part = r["parts"][plate - 1]
    transform = bed_transform(plate - 1)
    modifiers = part["modifiers"]
    densities = _modifier_densities(settings, plate, len(modifiers))
    other_densities: list[float | None] = [None] * len(modifiers)
    # Only compare arches on the same piece in the same place on the bed.
    for i, other in enumerate(r["parts"]):
        if i + 1 == plate or not other["modifiers"] or not same_mesh(part, other):
            continue
        if not np.allclose(transform, bed_transform(i), rtol=0, atol=1e-9):
            continue
        if not modifiers:
            # With one infill, borrow the other plate's outline and measure it against our base.
            modifiers = other["modifiers"]
            densities = [base] * len(modifiers)
            other_densities = _modifier_densities(settings, i + 1, len(modifiers))
            break
        if len(modifiers) != len(other["modifiers"]):
            continue
        if not all(same_mesh(a, b) for a, b in zip(modifiers, other["modifiers"], strict=True)):
            continue
        for j, pct in enumerate(_modifier_densities(settings, i + 1, len(modifiers))):
            if pct > densities[j] and (other_densities[j] is None or pct < other_densities[j]):
                other_densities[j] = pct

    def plan(vertices, faces):
        P = bambu.placed_vertices(transform, vertices)[:, :2]
        tris = [shapely.Polygon(P[f]) for f in np.asarray(faces)]
        return unary_union([t for t in tris if t.area > 1e-9]).buffer(0)

    def rings(g):
        polys = [p_ for p_ in shapely.get_parts(g) if p_.geom_type == "Polygon" and not p_.is_empty]
        return [[list(map(float, pt)) for pt in ring.coords] for p_ in polys for ring in (p_.exterior, *p_.interiors)]

    whole = plan(part["vertices"], part["faces"])
    if not modifiers:
        return {"insole": ProjectZone(rings(whole), base, base)}

    plans = [plan(m["vertices"], m["faces"]) for m in modifiers]
    zones = {}
    for i, (shape, pct, other_pct) in enumerate(zip(plans, densities, other_densities, strict=True), 1):
        name = "firm arch zone" if part["modifiers"] else "arch zone (one infill on this plate)"
        if len(plans) > 1:
            name += f" {i}"
        arch = rings(shape.intersection(whole))
        zones[name] = ProjectZone(arch, base, pct, other_pct)
    rest = rings(whole.difference(unary_union(plans).buffer(rest_clear_mm)))
    if rest:
        zones["rest of the insole"] = ProjectZone(rest, base, base)
    return zones


def _pair_zones(path: Path) -> tuple[dict, dict]:
    """Only matching arches on the same piece and placement can share an infill request."""
    from footscan import bambu

    project = bambu.read_project(path)
    error = f"{path.name} is not a firmness pair. Use --plate to check each plate on its own."
    if len(project["parts"]) != 2 or len(ET.fromstring(project["model_settings"]).findall("plate")) != 2:
        raise ValueError(error)
    first = zones_from_project(project, 1)
    second = zones_from_project(project, 2)
    soft = first.get("firm arch zone", first.get("arch zone (one infill on this plate)"))
    firm = second.get("firm arch zone")
    if soft is None or firm is None or soft.other_pct != firm.asked_pct or soft.asked_pct >= firm.asked_pct:
        raise ValueError(error)
    return first, second


def _flows(moves: list[Move], a_fil: float) -> list[tuple[float, Move]]:
    """Each extruding move's flow (mm^3/s), giving it the benefit of the file's rounding: its plastic as small and
    its path as long as the written digits allow (ROUND_E_MM, ROUND_XY_MM). A tiny move whose
    figure is only rounding is not flagged, and no move, however short, is left out. -> [(flow, move)]."""
    out = []
    for m in moves:
        if m.speed <= 0 or m.length <= 0:
            continue
        e = max(m.e - ROUND_E_MM, 0.0)
        out.append((e * a_fil * m.speed / (m.length + ROUND_XY_MM), m))
    return out


def _arch_increase(firmness: float, rest: float) -> float:
    # Both inputs to firmness have three decimal places. Drop only floating-point noise at the cutoff.
    return round((firmness - rest) * 100, 4)


def _infill_problems(settings: dict, zones: dict, reports: list[dict]) -> list[str]:
    """Compare only project zones. Hand-drawn outlines have no requested infill, even with the same names."""
    measured = {r["name"]: r["firmness"] for r in reports if "asked_pct" in r}
    if not measured:
        return []
    problems = []
    base = next(zone.base_pct for zone in zones.values() if isinstance(zone, ProjectZone))
    if "sparse_infill_density" in settings:
        try:
            sliced = _density(settings["sparse_infill_density"])
        except ValueError as e:
            problems.append(f"could not read the G-code's infill setting: {e}")
        else:
            if sliced != base:
                problems.append(f"sliced with {sliced:g}% infill, the project asks {base:g}%")

    rest = measured.get("rest of the insole")
    report_missing_rest = "rest of the insole" not in measured
    for name, firmness in measured.items():
        zone = zones[name]
        pct, other = zone.asked_pct, zone.other_pct
        if firmness is None:
            problems.append(f"could not tell whether {name} got its infill")
            continue
        if rest is None:
            if report_missing_rest and (pct > base or (other is not None and other > pct)):
                # a one-infill plate asks for no increase, but it still can't be told from the other plate
                unknown = ("whether it printed firmer than the rest" if pct > base else
                           f"this plate's G-code (asked {pct:g}%) from the other plate's (asked {other:g}%)")
                problems.append(f"no rest of the insole to compare {name} against (the arch zone covers the whole "
                                f"insole): can't tell {unknown}")
                report_missing_rest = False  # one problem even if several modifiers cover the insole together
            continue
        increase = _arch_increase(firmness, rest)
        if pct > base and increase < MIN_ARCH_INCREASE_FRACTION * (pct - base):
            problems.append(f"{name} was printed no firmer than the rest (read {firmness:.0%} against "
                            f"{rest:.0%}, asked {pct:g}% against {base:g}%): the modifier was lost, "
                            "or this G-code is from another plate")
        if other is not None and other > pct:
            ceiling = (pct - base) + MIN_ARCH_INCREASE_FRACTION * (other - pct)
            if increase > ceiling:
                problems.append(f"{name} reads firmer than this plate asks (read {firmness:.0%} against "
                                f"{rest:.0%}, asked {pct:g}%; the other plate asks {other:g}%): "
                                "this G-code looks like the other plate's")
    return problems


def check(text: str, limits: Limits | None = None, zones: dict[str, list] | None = None,
          cell_mm: float = 4.0) -> Report:
    """Check G-code text against ``limits`` (defaults: the file's own settings) and measure each named zone's
    infill. With zones_from_project, check the base setting and the arch's increase over the rest.
    ``firmness`` is the fraction of space between shells filled with plastic, ``asked_pct`` is in percent."""
    import shapely

    p = parse(text)
    lim = limits_from(p.settings, limits)
    problems, notes = [], []
    for n, what in p.unsupported:
        problems.append(f"line {n}: {what}, which this check doesn't model: the file can't be passed")
    diameters = sorted(set(_numbers(p.settings.get("filament_diameter"))))
    if len(diameters) > 1:
        problems.append(f"filaments of different diameters ({', '.join(f'{d:g}' for d in diameters)} mm): "
                        "plastic volumes can't be told, so flow can't be checked")
    if not diameters:
        notes.append(f"no filament_diameter in the file's settings: taken as {FILAMENT_DIAMETER_MM:g} mm")
    diameter = diameters[0] if diameters else FILAMENT_DIAMETER_MM
    a_fil = math.pi * (diameter / 2) ** 2
    if any(len(set(_numbers(p.settings.get(k)))) > 1 for k in ("filament_max_volumetric_speed", "nozzle_temperature",
                                                                 "nozzle_temperature_initial_layer")):
        # only when their limits differ: the settings list every filament slot, used or not, often all alike
        notes.append("several filaments with different limits: each line is held to the strictest filament's limits")
    model = [m for m in p.moves if m.feature not in MACHINE_FEATURES]
    if not model:
        problems.append("no extruding moves labelled as part of the model (no '; FEATURE:' or ';TYPE:' labels): "
                        "is this sliced G-code?")
    px, py, _ = _pieces(model, BOUNDS_STEP_MM)
    xs = np.concatenate([px] + [np.array([c for m in model for c in (m.x0, m.x1)])]) if model else px
    ys = np.concatenate([py] + [np.array([c for m in model for c in (m.y0, m.y1)])]) if model else py
    if lim.printable_area:
        bed = shapely.Polygon(lim.printable_area).buffer(lim.bounds_margin_mm)
        out = ~shapely.contains_xy(bed, xs, ys)
        if out.any():
            area = np.array(lim.printable_area)
            problems.append(f"{int(out.sum())} points along the model's lines lie off the printable area "
                            f"(x {xs.min():.1f}..{xs.max():.1f}, y {ys.min():.1f}..{ys.max():.1f} mm; "
                            f"bed {area[:, 0].min():g}..{area[:, 0].max():g} x {area[:, 1].min():g}..{area[:, 1].max():g})")
    else:
        problems.append("no printable area in the file's settings: could not check the moves stay on the bed")
    if lim.exclude_area and xs.size:
        # the no-print corner itself (some are L-shaped), shrunk by the margin so a line touching its edge passes
        corner = shapely.Polygon(lim.exclude_area).buffer(-lim.bounds_margin_mm)
        if not corner.is_empty:
            hit = shapely.contains_xy(corner, xs, ys)
            if hit.any():
                ex = np.array(lim.exclude_area)
                problems.append(f"{int(hit.sum())} points along the model's lines lie in the printer's no-print "
                                f"corner ({ex[:, 0].min():g}..{ex[:, 0].max():g} x "
                                f"{ex[:, 1].min():g}..{ex[:, 1].max():g} mm)")
    if model:
        zmin = min(m.z for m in model)
        zmax = max(m.z for m in model)
        if zmin <= 0:
            problems.append(f"a model move extrudes at z {zmin:.3f} mm: at or below the bed")
        if not lim.printable_height:
            problems.append("no printable height in the file's settings: could not check the model's height")
        elif zmax > lim.printable_height:
            problems.append(f"the model reaches z {zmax:.2f} mm, above the printable height {lim.printable_height:g}")
    if lim.max_nozzle_c is not None:
        for machine, cap, what in ((False, lim.max_nozzle_c, "the filament setting's"),
                                   (True, lim.max_machine_nozzle_c, "the filament's top temperature,")):
            hot = [(n, t) for n, t, mach in p.nozzle_temps if mach == machine and t > cap]
            if hot:
                where = "in the printer's own sequence" if machine else "while printing the model"
                problems.append(f"nozzle set to {max(t for _, t in hot):g} C {where} (line {hot[0][0]}), above "
                                f"{what} {cap:g} C")
        hot = [(n, t) for n, t in p.model_nozzle_targets if t > lim.max_nozzle_c]
        if hot:
            problems.append(f"the model is printed with the nozzle at {max(t for _, t in hot):g} C (set on line "
                            f"{hot[0][0]} and not lowered), above the filament setting's {lim.max_nozzle_c:g} C")
    else:
        problems.append("no nozzle temperature in the file's settings: could not check nozzle temperatures")
    if lim.max_bed_c is not None:
        hot = [(n, t) for n, t, _ in p.bed_temps if t > lim.max_bed_c]
        if hot:
            problems.append(f"bed set to {max(t for _, t in hot):g} C (line {hot[0][0]}), above the settings' "
                            f"{lim.max_bed_c:g} C")
    else:
        problems.append("no bed temperature in the file's settings: could not check bed temperatures")
    flows = _flows(model, a_fil)
    max_flow = max((q for q, _ in flows), default=0.0)
    unset = [m for m in model if m.speed <= 0 and m.length > 0]
    if unset:
        problems.append(f"{len(unset)} model moves extrude with no feed rate set (no F before them, first on layer "
                        f"{unset[0].layer + 1}): how fast they push plastic can't be checked")
    if lim.max_flow_mm3s:
        over = [(q, m) for q, m in flows if q > lim.max_flow_mm3s * lim.flow_tolerance]
        if over:
            q, m = max(over, key=lambda t: t[0])
            problems.append(f"{len(over)} moves push plastic faster than the filament's limit "
                            f"{lim.max_flow_mm3s:g} mm^3/s (fastest {q:.2f}, a {m.feature or 'unlabelled'} move "
                            f"on layer {m.layer + 1})")
    else:
        problems.append("no flow limit in the file's settings: could not check the flow (soft TPU buckles when "
                        "pushed too fast)")
    zone_reports = []
    if zones:
        if not p.layer_z:
            notes.append("no layer markers ('; CHANGE_LAYER' or ';LAYER_CHANGE'): infill between the shells "
                         "can't be told apart, so it isn't measured")
        top = int((_numbers(p.settings.get("top_shell_layers") or p.settings.get("top_solid_layers")) or [0])[0])
        bottom = int((_numbers(p.settings.get("bottom_shell_layers") or p.settings.get("bottom_solid_layers"))
                      or [0])[0])
        top_mm = (_numbers(p.settings.get("top_shell_thickness") or p.settings.get("top_solid_min_thickness"))
                  or [0.0])[0]
        bottom_mm = (_numbers(p.settings.get("bottom_shell_thickness")
                              or p.settings.get("bottom_solid_min_thickness")) or [0.0])[0]
        samples = _samples([m for m in model if m.feature not in TOWER_FEATURES], cell_mm)
        heights = _layer_heights(p.layer_z)
        for name, poly in zones.items():
            r = zone_fill(samples, poly, heights, top, bottom, cell_mm, top_mm=top_mm, bottom_mm=bottom_mm,
                          layer_z=p.layer_z, filament_mm=diameter)
            # Solid infill fills its whole share of the space. Sparse infill fills a fraction of what remains.
            solid = r["solid_infill"]
            r["firmness"] = None
            if r["layers"] and (solid is not None or r["infill"] is not None):
                solid = solid or 0.0
                r["firmness"] = solid + (1 - solid) * (r["infill"] or 0.0)
            if isinstance(poly, ProjectZone):
                r["asked_pct"] = poly.asked_pct
            zone_reports.append(dict(name=name, **r))
        problems.extend(_infill_problems(p.settings, zones, zone_reports))
    return Report(problems, notes, round(max_flow, 2), zone_reports)


def _firmness_text(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.0%}"


def _compare_pair(first: Report, second: Report) -> tuple[str, list[str]]:
    """Compare each arch's increase over its own measured rest, in percentage points."""
    def reading(report):
        zones = {z["name"]: z for z in report.zones if "asked_pct" in z}
        arch = zones.get("firm arch zone") or zones["arch zone (one infill on this plate)"]
        rest = zones.get("rest of the insole", {}).get("firmness")
        return arch["firmness"], rest, arch["asked_pct"]

    arch1, rest1, asked1 = reading(first)
    arch2, rest2, asked2 = reading(second)
    summary = (f"plate 1 arch {_firmness_text(arch1)} against {_firmness_text(rest1)} in the rest (asked {asked1:g}%), "
               f"plate 2 arch {_firmness_text(arch2)} against {_firmness_text(rest2)} in the rest (asked {asked2:g}%)")
    if None in (arch1, rest1, arch2, rest2):
        return summary, ["could not compare the arches without a reading for each arch and the rest of each insole"]
    difference = round(_arch_increase(arch2, rest2) - _arch_increase(arch1, rest1), 4)
    if difference < MIN_ARCH_INCREASE_FRACTION * (asked2 - asked1):
        return summary, [f"{summary}: the two files look like the same plate's G-code, or swapped"]
    return summary, []


def _print_report(r: Report) -> None:
    for line in r.problems:
        print("PROBLEM:", line)
    for line in r.notes:
        print("note:", line)
    print(f"fastest flow (allowing for the file's rounding): {r.max_flow_mm3s} mm^3/s")
    for z in r.zones:
        fill = "no sparse infill between the shells" if z["infill"] is None else f"infill {z['infill'] * 100:.0f}%"
        if "asked_pct" in z:
            fill = f"asked {z['asked_pct']:g}%, firmness {_firmness_text(z['firmness'])}, {fill}"
        if z.get("solid_infill"):
            fill += f", solid infill in {z['solid_infill'] * 100:.0f}% of the space between the shells"
        solid = "" if z["solid"] is None else f", all plastic {z['solid'] * 100:.0f}% of its volume"
        print(f"zone {z['name']}: {fill} over {z['layers']} layers{solid}")


def main(argv=None) -> int:
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="python -m footscan.gcode_check",
                                 description="Check sliced G-code (.gcode or Bambu .gcode.3mf) before printing: "
                                             "bounds, temperatures, flow; and each zone's measured infill.")
    ap.add_argument("gcode", nargs="+", help="one sliced file, or plate 1 then plate 2 of a firmness pair "
                                              "with --project")
    ap.add_argument("--plate", type=int, help="plate number in a .gcode.3mf, and of the --project's zones "
                                              "(one file only, default 1 for a .gcode.3mf, required with --project "
                                              "for a single .gcode)")
    ap.add_argument("--zones", help='JSON file: {"name": [[x, y], ...], ...} (or a list of rings per name, holes '
                                     'included), plan outlines in bed mm')
    ap.add_argument("--project", help="the Bambu project (ours, from footscan.bambu) the G-code was sliced from: "
                                      "check the infill each zone on this plate asked for")
    ap.add_argument("--max-flow", type=float, help="a lower flow limit, mm^3/s, than the file's filament setting")
    args = ap.parse_intermixed_args(argv)
    try:
        paths = [Path(p) for p in args.gcode]
        if len(paths) > 2:
            raise ValueError("give one G-code file or two files for a firmness pair")
        pair = len(paths) == 2
        if pair:
            if args.plate is not None:
                raise ValueError("omit --plate with two files. Give plate 1 first and plate 2 second.")
            if not args.project:
                raise ValueError("with two files, give the firmness pair project with --project")
            plates = (1, 2)
        else:
            path = paths[0]
            if args.project and not zipfile.is_zipfile(path) and args.plate is None:
                raise ValueError(f"{path.name} is plain G-code: say which plate of the project it was sliced from "
                                 "(--plate)")
            plate = 1 if args.plate is None else args.plate
            if plate < 1:
                raise ValueError(f"--plate {plate}: plates count from 1, as Bambu Studio numbers them")
            plates = (plate,)
        texts = [read_gcode(path, plate) for path, plate in zip(paths, plates, strict=True)]
        if pair and texts[0] == texts[1]:
            raise ValueError("the two plates have identical G-code. Export plate 1 and plate 2 separately.")
        zones = json.loads(Path(args.zones).read_text(encoding="utf-8")) if args.zones else {}
        if not isinstance(zones, dict):
            raise ValueError(f"--zones {args.zones}: a JSON object of zones by name, "
                             '{"name": [[x, y], ...], ...}, not a list or a number')
        for name, zone in zones.items():
            try:
                _rings(zone)
            except (TypeError, ValueError, IndexError, KeyError) as e:
                raise ValueError(f"--zones {args.zones}: zone {name!r} isn't a ring of [x, y] points "
                                 f"({type(e).__name__}: {e})") from None
        project_zones = ({},)
        if args.project:
            try:
                project = Path(args.project)
                project_zones = _pair_zones(project) if pair else (zones_from_project(project, plates[0]),)
            except ValueError:
                raise
            except Exception as e:  # noqa: BLE001 - any other failure to read it: not one of our projects
                raise ValueError(f"--project {Path(args.project).name}: can't be read as a Bambu project footscan "
                                 f"wrote ({type(e).__name__}: {e})") from None
        limits = Limits(max_flow_mm3s=args.max_flow)
        reports = [check(text, limits, zones | own) for text, own in zip(texts, project_zones, strict=True)]
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as e:
        print(f"error: {e}")
        return 2
    if not pair:
        r = reports[0]
        _print_report(r)
        print("OK to send" if r.ok else "NOT OK: fix the problems above before printing")
        return 0 if r.ok else 1

    for plate, path, report in zip(plates, paths, reports, strict=True):
        print(f"plate {plate}: {path.name}")
        _print_report(report)
    summary, problems = _compare_pair(*reports)
    print("pair:", summary)
    for problem in problems:
        print("PROBLEM: pair:", problem)
    ok = all(r.ok for r in reports) and not problems
    print("OK to send both plates" if ok else "NOT OK: fix the problems above before printing either plate")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
