"""Running Phase 2 from the studio: one reconstruction at a time, in its own process.

The web server stays standard-library only and never imports COLMAP or
MeshLab itself. A reconstruction is started as a separate
``footscan reconstruct <folder>`` process, writing progress to
``<folder>/recon/status.json`` and its output to ``<folder>/recon/log.txt``.
A crash there (or OpenMP's dislike of two copies of itself) can't take the
website down, and the studio just reads the files.

One at a time on purpose: dense reconstruction uses the whole CPU for
several minutes, and two at once would make both slower and the website
sluggish for the person scanning.
"""

from __future__ import annotations

import functools
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import atomic

# Files the studio may download from a recon folder (nothing else is served).
RECON_FILES = {
    "mesh.ply": "model/ply",
    "mesh_raw.ply": "model/ply",
    "mesh_foot.ply": "model/ply",
    "plantar.ply": "model/ply",
    "points.ply": "model/ply",
    "report.json": "application/json",
    "accuracy.json": "application/json",
    "plantar.json": "application/json",
}
CALIPER_KEYS = ("length", "width", "base", "dome_apex", "terrace_high", "terrace_low")


class Busy(Exception):
    pass


ERROR_ACCESS_DENIED = 5
# A build writes its status at every stage; none goes this long without one (dense reconstruction, the
# longest, takes minutes). A judgment, not measured on the tank.
SILENT_BUILD_S = 6 * 3600.0
# How far the clock may have been set forward since the computer started (NTP fixing a slow clock) before a
# status written just after the start would look older than the start.
CLOCK_SLACK_S = 600.0


@functools.cache
def _kernel32():
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetTickCount64.restype = ctypes.c_ulonglong
    return k32


def _windows_pid_alive(pid: int, k32=None, last_error=None, unheard_for_s: float | None = None) -> bool:
    """Windows: ask for the process's exit code. Opening it is refused (access denied) when another account
    started it (``footscan reconstruct`` in the owner's PowerShell, seen by the Local Service studio): it
    exists, so it's running, unless its build hasn't written its status for longer than any build takes
    (``unheard_for_s`` > SILENT_BUILD_S): then the number belongs to another account's process now (Windows
    hands numbers out again soon). Any other refusal (no such process) is not running."""
    import ctypes

    if k32 is None:
        k32, last_error = _kernel32(), ctypes.get_last_error
    PROCESS_QUERY_LIMITED_INFORMATION, STILL_ACTIVE = 0x1000, 259
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return last_error() == ERROR_ACCESS_DENIED and not (unheard_for_s is not None and unheard_for_s > SILENT_BUILD_S)
    try:
        code = ctypes.c_ulong()
        return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def booted_at() -> float | None:
    """When this computer last started (seconds since 1970), or None if it can't tell (macOS)."""
    if os.name == "nt":
        return time.time() - _kernel32().GetTickCount64() / 1000  # milliseconds since it started
    try:
        with open("/proc/stat", encoding="ascii") as f:
            for line in f:
                if line.startswith("btime "):
                    return float(line.split()[1])
    except (OSError, ValueError):
        pass
    return None


def pid_alive(pid, since=None) -> bool:
    """Is a process with this id still running? ``since``: when that process last wrote its status (``at``).
    A process from before the computer last started (allowing CLOCK_SLACK_S for the clock being set forward
    since) has stopped, whatever has its number now: Windows hands numbers out again soon, and one now held
    by another account (a system service) can't be asked, so it would look alive for good. (Windows' Fast
    Startup shutdown keeps the start time; a restart or a power cut resets it.)"""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if isinstance(since, (int, float)):
        boot = booted_at()
        if boot is not None and since < boot - CLOCK_SLACK_S:
            return False
    if os.name == "nt":
        # On Windows os.kill(pid, 0) is not a harmless check: signal 0 is
        # CTRL_C_EVENT, which would interrupt the build. Ask Windows instead.
        return _windows_pid_alive(pid, unheard_for_s=time.time() - since if isinstance(since, (int, float)) else None)
    try:
        os.kill(pid, 0)  # signal 0: "does it exist?", sends nothing
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_json_or_none(path: Path, encoding: str = "utf-8"):
    """A recon file's JSON, or None when it isn't there, can't be read, isn't UTF-8 or is cut short (being
    rewritten, or removed by a rebuild between the check and the read)."""
    try:
        return json.loads(path.read_text(encoding=encoding))
    except (ValueError, OSError):  # garbled or not UTF-8 (both ValueErrors), or gone meanwhile
        return None


def read_calipers(folder: Path) -> dict | None:
    """calipers.json, also when saved with a byte-order mark (Notepad, PowerShell 5.1's -Encoding UTF8)."""
    return read_json_or_none(folder / "calipers.json", encoding="utf-8-sig")


def validate_calipers(body: dict) -> dict:
    """Caliper readings of the printed calibration object, mm. Blank = not measured."""
    out = {}
    for k in CALIPER_KEYS:
        v = body.get(k)
        if v in (None, ""):
            continue
        if isinstance(v, bool):  # JSON true is no reading (float(True) would make it 1 mm)
            raise ValueError(f"{k}: expected millimetres between 1 and 300")
        v = float(v)
        if not math.isfinite(v) or not 1 <= v <= 300:
            raise ValueError(f"{k}: expected millimetres between 1 and 300")
        out[k] = round(v, 3)
    return out


class ReconRunner:
    def __init__(self, python: str = sys.executable):
        self.python = python
        self.proc: subprocess.Popen | None = None
        self.folder: Path | None = None
        self.accuracy_only = False  # what the running job is: a whole build, or the accuracy figures only
        self.lock = threading.Lock()

    def busy(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, folder: Path, calibration_object: bool, accuracy_only: bool = False) -> None:
        with self.lock:
            if self.busy():
                raise Busy(f"another 3D model is being built ({self.folder.name}); try again when it finishes")
            st = folder / "recon" / "status.json"
            if st.exists():
                cur = read_json_or_none(st) or {}
                if cur.get("state") == "running" and pid_alive(cur.get("pid"), cur.get("at")):
                    raise Busy("this model is already being built")
            out = folder / "recon"
            out.mkdir(exist_ok=True)
            atomic.write_utf8(out / "status.json", json.dumps(dict(stage="queued", state="running", at=time.time())))
            if accuracy_only:
                cmd = [self.python, "-m", "footscan.cli", "accuracy", str(folder)]
                if (folder / "calipers.json").exists():
                    cmd += ["--calipers", str(folder / "calipers.json")]
            else:
                cmd = [self.python, "-m", "footscan.cli", "reconstruct", str(folder)]
            if calibration_object and not accuracy_only:
                cmd.append("--calibration-object")
                if (folder / "calipers.json").exists():
                    cmd += ["--calipers", str(folder / "calipers.json")]
            log = open(out / "log.txt", "wb")  # noqa: SIM115 - handed to the child process, which writes it
            # UTF-8 mode in the child, so what it prints and writes is UTF-8 on Windows too (its default there is
            # the ANSI code page, which can't write characters like the √ in a report and crashes)
            env = {**os.environ, "PYTHONUTF8": "1"}
            self.proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env)
            self.folder, self.accuracy_only = folder, accuracy_only
            log.close()


def summary(folder: Path, runner: ReconRunner | None = None) -> dict:
    """What the studio shows about a folder's reconstruction."""
    out = folder / "recon"
    if not (out / "status.json").exists():
        return dict(state="none")
    status = read_json_or_none(out / "status.json")
    if status is None:
        return dict(state="running", stage="starting")  # being written this instant
    # A process that died without writing "done"/"failed" (killed, crashed).
    # The process id survives a restart of the web server; the runner doesn't.
    running_here = runner is not None and runner.busy() and runner.folder == folder
    if status.get("state") == "running" and not running_here and not pid_alive(status.get("pid"), status.get("at")):
        status.update(state="failed", error="the reconstruction process stopped unexpectedly")
    elapsed = status.get("elapsed_s") or 0
    if status.get("state") == "running" and status.get("at"):
        elapsed += time.time() - status["at"]  # status is written per stage; count the time since
    res = dict(state=status.get("state"), stage=status.get("stage"), elapsed_s=round(elapsed),
               error=status.get("error"))
    if (out / "report.json").exists() and res["state"] != "running":
        r = read_json_or_none(out / "report.json") or {}
        res.update(
            synthetic=r.get("synthetic"),
            seconds=r.get("seconds"),
            warnings=r.get("warnings", []),
            photos=r.get("inputs", {}).get("photos"),
            sfm={k: r["sfm"].get(k) for k in ("registered", "mean_reprojection_error_px", "colmap_version")} if "sfm" in r else None,
            scale={k: r["scale"].get(k) for k in ("residual_rms_mm", "mat_flatness_rms_mm", "corners_located",
                                                   "sheet_scale_disagreement_pct", "sheet_scale_disagreement_mm_per_250mm",
                                                   "seam_offset", "note")} if "scale" in r else None,
            mesh={k: r["mesh"].get(k) for k in ("final_faces", "surface_area_cm2", "points_meshed",
                                                 "decimation_max_deviation_mm")} if "mesh" in r else None,
            accuracy=r.get("accuracy"),
            plantar=r.get("plantar"),
        )
    if (out / "plantar.json").exists() and res["state"] == "done":
        p = read_json_or_none(out / "plantar.json") or {}
        res["medial_profile"] = p.get("medial_profile")
    if res["state"] == "failed" and (out / "log.txt").exists():
        res["log_tail"] = (out / "log.txt").read_text(encoding="utf-8", errors="replace")[-2000:]
    res["files"] = [f for f in RECON_FILES if (out / f).exists()] if res["state"] == "done" else []
    calipers = read_calipers(folder)
    if calipers is not None:
        res["calipers"] = calipers
    return res
