"""Local web server: the scan site, the operator studio, and on-disk storage.

Standard library only. It runs on your own machine (and your own Wi-Fi, so a
phone can reach it). It is not hardened for the open internet.

Two audiences
-------------
**The person being fitted** uses ``/`` on their phone: acknowledge the safety
terms, scan each foot, send. They can create a submission and upload to it
with the one-time upload token they were given, and nothing else. They cannot
list or view anyone's scans, including their own after sending.

**The operator** uses ``/studio/``. Studio pages and every API that reads
scans answer only requests from this machine (loopback) or from a browser
holding the studio key, so someone on the same Wi-Fi cannot browse other
people's foot photos. To use the studio from your own phone, open the
``/studio/?key=...`` address printed at startup once; it sets a cookie.

Customer API
------------
GET  /api/survey                                        question schema
POST /api/survey/evaluate                               {feet, survey} -> {blocked, flags, plan}; stores nothing
POST /api/submissions                                   {name, feet, acknowledgments, survey}
                                                        -> {id, upload_token, plan, flags}; 422 if screened out
POST /api/submissions/<id>/scans/<key>/start            clear a scan before (re)scanning; key e.g. right-swb
PUT  /api/submissions/<id>/scans/<key>/frames/<n>       one JPEG (n 1-200), header X-Upload-Token; only while the
                                                        scan is started and not complete
POST /api/submissions/<id>/scans/<key>/complete         per-frame quality data
POST /api/submissions/<id>/submit                       closes uploads
(While a rescan link is open, start/frames/complete take only the scans it asked for again.)

Operator API (this machine, or a browser holding the studio key)
--------------------------------
GET  /api/submissions                                   list
GET  /api/submissions/<id>                              detail
GET  /api/submissions/<id>/scans/<foot>/frames/<n>.jpg
POST /api/submissions/<id>/status                       {status, note}
GET/POST/PUT /api/captures...                           research captures (Phase 0)
GET  /api/captures/<id>                                 one capture, as the list shows it (insole marked stale or not)
POST /api/captures/<id>/recon                           build the 3D model (Phase 2), in the background
GET  /api/captures/<id>/recon                           its progress and results
GET  /api/captures/<id>/recon/<file>                    mesh.ply, report.json, ... (download)
PUT  /api/captures/<id>/calipers                        caliper readings of the calibration object
POST/GET /api/submissions/<id>/scans/<key>/recon[/<file>]   the same for a customer's scan
GET  /api/captures/<id>/viewer.bin                      the 3-D model for the landmark viewer
GET  /api/captures/<id>/mesh.ply                        an imported model as kept (PLY, mm), to download
PUT  /api/captures/<id>/notes                           {notes}: change a capture's notes
PUT  /api/captures/<id>/person                          {person}: whose foot it is (blank: the owner's)
GET  /api/captures/<id>/thumb.png                       a picture of the 3-D model from above, for the library
GET  /api/captures/<id>/picks                           landmark spec + saved picks (Phase 3)
PUT  /api/captures/<id>/picks/<n>                       save pick n {landmarks: {name: [x, y, z]}} -> measurements
DELETE /api/captures/<id>/picks/<n>
(the same three under /api/submissions/<id>/scans/<key>/)
GET  /api/measurements.csv                              every research capture's picks, for the repeatability study
GET  /api/shoes                                         saved shoes (one insole outline per shoe and size), the default
POST /api/shoes                                         {capture, name, size, default}: save a shoe's-insole scan's outline
POST /api/shoes/default                                 {id} (null: none): insoles take its outline unless told otherwise

The server itself needs only the standard library; saving a pick loads
numpy and trimesh to compute the measurements.
GET  /api/studio                                        scan address to share
GET  /api/studio/status                                 the Status page: code version, uptime, disk, counts, options

Phones only allow camera and motion-sensor access on secure origins, so
``--https`` generates a self-signed certificate.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import http.cookies
import ipaddress
import json
import math
import mimetypes
import ntpath
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import atomic, people, recon_jobs
from . import mat as mat_mod
from . import shoes as shoes_mod
from . import survey as survey_mod
from .filestamp import file_stamp

ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT / "web"
PACKAGE_DIR = Path(__file__).resolve().parent  # the studio's own code, for "where in the code" on the Status page
DATA_DIR = ROOT / "data"

# "object" is a scanner test: any object, no mat, no foot. It can't be scaled
# to millimetres, so it never counts as foot measurement data.
# "calibration" is the printed calibration object on the mat (Phase 2
# accuracy study): scaled, but not a foot either.
# "shoe_insole" is a shoe's own insole lying flat: Make insole can take its outline (recon/shoe.py).
CONDITIONS = {"nwb", "nwb_relaxed", "swb", "fwb", "object", "calibration", "shoe_insole"}
UNSCALED_CONDITIONS = {"object"}
NON_FOOT_CONDITIONS = {"object", "calibration", "shoe_insole"}
METHODS = {"bare_skin", "speckle_sock", "marker_dots", "foam_impression", "imported_mesh"}
# What a foot capture shows: the foot resting on the floor (sole hidden), the sole facing the camera
# (lying face down, knee bent), or the print a foot left in a foam box. Decides how Make insole reads it.
SCAN_KINDS = ("foot", "sole_up", "sole_hanging", "impression")
KIND_LABELS = {"foot": "foot resting on the floor", "sole_up": "sole-up scan (unloaded)",
               "sole_hanging": "legs-flat sole scan, feet past the end of the bed (unloaded)",
               "impression": "foam print (semi-weight-bearing)"}
FEET = ("left", "right")
REQUIRED_ACKS = ("not_medical_device", "clinician_review", "break_in", "photo_consent")
OPERATOR_STATUSES = {"received", "needs_rescan", "archived"}
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
# A 1920x1080 JPEG from the scanner is ~0.3-1 MB and a scan keeps ~60 frames.
# These caps leave generous headroom while stopping one visitor filling the disk.
MAX_FRAME_BYTES = 8 * 1024 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_FRAMES = 200
MAX_MESH_BYTES = 150 * 1024 * 1024
MAX_NOTES_CHARS = 2000  # a capture's notes
RECENT_ERRORS_KEPT = 20  # unexpected errors the Status page lists (in memory, since the studio started)
MESH_TYPES = {"obj", "ply", "stl", "glb", "gltf", "off"}
# New submissions per client per hour. Stops a script flooding the disk; a
# real person makes one or two.
SUBMISSIONS_PER_HOUR = 20
LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
# Headers a reverse proxy or tunnel adds. If any is present the request came
# from somewhere else, whatever the socket address says.
PROXY_HEADERS = ("X-Forwarded-For", "Forwarded", "CF-Connecting-IP", "X-Real-IP", "True-Client-IP")
# A connection is kept open between requests (HTTP/1.1 keep-alive), so a page and its scripts and styles (the
# capture page is 15 files) share a few connections instead of setting up one each. One left idle this long
# between requests is closed, which frees its thread.
KEEPALIVE_TIMEOUT_S = 30
# Within a request, how long one read or write may wait (an upload or download stalled on weak Wi-Fi).
TRANSFER_TIMEOUT_S = 120
# How long a new HTTPS connection may take to finish its TLS handshake before it is dropped.
TLS_HANDSHAKE_TIMEOUT_S = 10
# When a request is refused before its body is read (too large, wrong place, bad input), the answer goes out and
# the connection closes. Closing while the body is still arriving makes the computer reset the connection, and a
# reset can throw away the answer before the phone reads it (seen on Windows). So the server first reads and drops
# what is still coming, for up to this long and this much, as web servers do ("lingering close"). Past either
# limit it closes anyway: a 150 MB model over slow Wi-Fi isn't worth holding the connection for.
LINGER_S = 3.0
LINGER_BYTES = 32 * 1024 * 1024
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",  # studio keys and rescan tokens travel in URLs
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(self), accelerometer=(self), gyroscope=(self), magnetometer=(self)",
    # Scripts only from this server's own files: no script written into a page runs, so text that slipped into
    # a page unescaped (a customer's scan summary was one, PR #20) can't run as code. Styles may be inline (the
    # pages use style attributes); a style can't run code. And text slipped into a page can't redirect what the
    # page loads or sends: no <base> pointing its scripts elsewhere, no form sending what's typed (a studio key)
    # to another site, no plug-in objects.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'; object-src 'none'"
    ),
}


class BadRequest(Exception):
    pass


class Forbidden(Exception):
    pass


STUDIO_LOCKED_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Studio locked</title>
<link rel="stylesheet" href="/assets/style.css"></head><body>
<main class="wrap" style="max-width:520px">
<h1 style="margin-top:12vh">Studio locked</h1>
<p class="muted">This is the private side of footscan. To open it on this device, paste the studio key.
It is printed in the terminal when footscan starts, and stored in the file <span class="mono">.studio_key</span>.</p>
{wrong}<form class="card" method="get" style="display:grid;gap:14px">{keep}
  <div class="field"><label for="key">Studio key</label>
    <input id="key" name="key" type="text" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"></div>
  <button class="btn" type="submit">Open the studio</button>
</form>
<p class="hint">Tip: open the full link with <span class="mono">?key=...</span> once and this device remembers it.
If you are looking for the scan page, it is <a href="/">here</a>.</p>
</main></body></html>"""


class ScreenedOut(Exception):
    def __init__(self, blocked: dict):
        super().__init__(blocked["message"])
        self.blocked = blocked


class IncompleteScan(Exception):
    """A foot scan with part of the foot missing (recon/completeness.py): refused, with what to do instead."""

    def __init__(self, problems: list[str], by_claude: bool = False):
        lead = ("The studio didn't keep this scan: Claude looked at pictures of it and found a problem. " if by_claude
                else "The studio didn't keep this scan, because part of the foot is missing. ")
        super().__init__(lead + " ".join(problems))
        self.problems = problems
        from .recon import completeness

        # one entry per kind of problem: shorter than both feet's scans is two lines, but one set of steps
        self.advice = []
        for p in problems:
            a = completeness.retake_advice(p)
            if a["code"] == "other" or a["code"] not in {b["code"] for b in self.advice}:
                self.advice.append(a)


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def read_json(path: Path) -> dict:
    return json.loads(atomic.read_utf8(path))  # also while a write swaps it (Windows refuses the open then)


def write_json(path: Path, obj: dict) -> None:
    """Written whole to this call's own temporary file, then swapped in (a reader sees the old file or the new),
    tried again for a moment while a reader has the old one open (Windows refuses the swap meanwhile)."""
    atomic.write_utf8(path, json.dumps(obj, indent=2))


# ---- validation ------------------------------------------------------------

def validate_setup(body: dict) -> dict:
    """Research capture setup (Phase 0 studio)."""
    foot = body.get("foot")
    cond = body.get("condition")
    session = str(body.get("session", "")).strip()
    method = body.get("method", "bare_skin")
    if cond not in CONDITIONS:
        raise BadRequest(f"condition must be one of {sorted(CONDITIONS)}")
    is_object = cond in NON_FOOT_CONDITIONS
    if is_object:
        foot = foot if foot in FEET else None
    elif foot not in FEET:
        raise BadRequest("foot must be left or right")
    if not SESSION_RE.match(session):
        raise BadRequest("session: 1-20 letters, digits, - or _")
    if method not in METHODS:
        raise BadRequest(f"method must be one of {sorted(METHODS)}")
    kind = body.get("scan_kind") or "foot"
    if kind not in SCAN_KINDS:
        raise BadRequest(f"scan_kind must be one of {list(SCAN_KINDS)}")
    if kind != "foot" and is_object:
        raise BadRequest("scan_kind is for foot captures")
    load = parse_load(body.get("load_kg"))
    person = parse_person(body.get("person"))
    # a foam print records the shape the foam took, not a scale reading
    if cond in ("swb", "fwb") and load is None and kind != "impression":
        raise BadRequest("weight-bearing captures need the scale reading (load_kg)")
    out = dict(
        foot=foot, condition=cond, session=session, method=method, load_kg=load,
        measurable=not is_object,
        notes=str(body.get("notes", ""))[:MAX_NOTES_CHARS], device=str(body.get("device", ""))[:300],
    )
    if not is_object:
        out["scan_kind"] = kind
    if person:
        out["person"] = person
    return out


def parse_person(value) -> str:
    """Whose foot (people.py), as typed; "" for the owner."""
    try:
        return people.clean(value)
    except ValueError as e:
        raise BadRequest(str(e)) from None


def parse_load(value) -> float | None:
    if value in ("", None):
        return None
    load = float(value)
    if not 0 < load < 400:
        raise BadRequest("load_kg out of range")
    return load


def validate_feet(feet) -> list[str]:
    if not isinstance(feet, list) or not feet or len(set(feet)) != len(feet) or not set(feet) <= set(FEET):
        raise BadRequest("feet: choose left, right, or both")
    return [f for f in FEET if f in feet]


def evaluate_survey(body: dict) -> tuple[list[str], dict, dict]:
    """-> (feet, cleaned survey, evaluation). Raises BadRequest on invalid answers."""
    feet = validate_feet(body.get("feet"))
    answers = survey_mod.validate(body.get("survey"))
    return feet, answers, survey_mod.evaluate(answers, feet)


def validate_submission(body: dict) -> dict:
    name = str(body.get("name", "")).strip()
    if not 1 <= len(name) <= 80:
        raise BadRequest("name: 1-80 characters")
    acks = body.get("acknowledgments") or {}
    missing = [k for k in REQUIRED_ACKS if acks.get(k) is not True]
    if missing:
        raise BadRequest(f"all acknowledgments are required (missing {missing})")
    mat_check = validate_mat_check(body)
    feet, answers, evaluation = evaluate_survey(body)
    if evaluation["blocked"]:
        # Screened out: refuse, and store nothing about this person.
        raise ScreenedOut(evaluation["blocked"])
    return dict(
        name=name, feet=feet, survey=answers, flags=evaluation["flags"], plan=evaluation["plan"],
        mat_check=mat_check, mat_check_mm=mat_check["mm"],
        acknowledgments={k: True for k in REQUIRED_ACKS}, device=str(body.get("device", ""))[:300],
    )


def validate_mat_check(body: dict) -> dict:
    """The measured check bar, in whichever unit the person's ruler uses."""
    unit = body.get("mat_check_unit", "cm")
    bar = next((b for b in mat_mod.CHECK_BARS if b["unit"] == unit), None)
    if bar is None:
        raise BadRequest(f"mat_check_unit must be one of {[b['unit'] for b in mat_mod.CHECK_BARS]}")
    try:
        value = float(body.get("mat_check_value"))
    except (TypeError, ValueError):
        value = math.nan
    # "NaN" and "Infinity" parse as floats but are no reading, and NaN would pass the size check below (every
    # comparison with it is false) and then be stored, making submission.json invalid JSON.
    if not math.isfinite(value):
        raise BadRequest(f"mat_check_value: measure the {bar['label']} bar on the printed scan mat")
    measured_mm = value * (bar["length_mm"] / bar["value"])
    # "Fit to page" shrinks the page to the printer's paper: a Letter page on A4 by 2.7 % (215.9 -> 210 mm
    # wide), an A4 page on Letter by 5.9 % (297 -> 279.4 mm tall), more with the printer's margins. That is
    # 2.7-5.9 mm on the 100 mm bar, where a ruler reads to about half a millimetre.
    if abs(measured_mm - bar["length_mm"]) > mat_mod.CHECK_TOLERANCE_MM:
        raise BadRequest("mat_check_value: the scan mat was printed at the wrong size; print at 100% / actual size")
    return dict(value=value, unit=unit, mm=round(measured_mm, 2), expected_mm=bar["length_mm"])


def new_id(prefix: str, data_dir: Path) -> str:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    while True:
        cid = f"{prefix}{stamp}-{secrets.token_hex(2)}"
        if not (data_dir / cid).exists():
            return cid


# ---- handler ---------------------------------------------------------------

def same_secret(given: str, expected: str) -> bool:
    """Compare a key or token someone sent with ours in constant time.

    Compared as UTF-8 bytes: hmac.compare_digest refuses two str values unless both are plain ASCII, and a
    header, cookie or ?key= can carry any character, so a stray accented letter would raise instead of being a
    wrong key (a JSON error where the locked page should be)."""
    return hmac.compare_digest(given.encode("utf-8", "surrogateescape"), expected.encode("utf-8", "surrogateescape"))


def is_loopback(handler) -> bool:
    """True only for a request made directly on this computer.

    A tunnel or reverse proxy running on this machine connects from loopback
    too, so any proxy header means the real client is elsewhere.
    """
    if any(handler.headers.get(h) for h in PROXY_HEADERS):
        return False
    return handler.client_address[0] in LOOPBACK


def never_local(handler) -> bool:
    return False


class RateLimiter:
    """New submissions per client per hour. Request threads share it, so it takes a lock."""

    def __init__(self, per_hour: int):
        self.per_hour = per_hour
        self.hits: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def allow(self, client: str) -> bool:
        import time

        client = rate_key(client)
        with self.lock:
            now = time.monotonic()
            if len(self.hits) > RATE_LIMIT_CLIENTS_KEPT:  # forget clients with nothing in the last hour
                self.hits = {c: ts for c, ts in self.hits.items() if ts and now - ts[-1] < 3600}
            recent = [t for t in self.hits.get(client, []) if now - t < 3600]
            if len(recent) >= self.per_hour:
                self.hits[client] = recent
                return False
            recent.append(now)
            self.hits[client] = recent
            return True


def network_of(address: str) -> str:
    """Which way a request came, by its address: "this computer", "Tailscale" (100.64.0.0/10), "home network"
    (a private address: Wi-Fi or cable at home), else "internet"."""
    try:
        ip = ipaddress.ip_address(address.strip("[]"))
    except ValueError:
        return "unknown"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return "this computer"
    if ip in ipaddress.ip_network("100.64.0.0/10" if ip.version == 4 else "fd7a:115c:a1e0::/48"):
        return "Tailscale"  # the addresses Tailscale gives its devices, IPv4 and IPv6
    if ip.is_private or ip.is_link_local:
        return "home network"
    return "internet"


def app_asked(method: str, path: str) -> str:
    """What the iPhone app's request was for, in words (no capture id)."""
    parts = path.strip("/").split("/")
    if method == "GET" and parts == ["api", "studio"]:
        return "connection test"
    if method == "POST" and parts == ["api", "captures"]:
        return "started sending a scan"
    if method == "PUT" and parts[:2] == ["api", "captures"] and parts[3:] == ["mesh"]:
        return "sent a scan's model"
    return f"{method} /{'/'.join(parts[:2])}"


class AppSeen:
    """The iPhone app's latest request that the studio let in, and its latest one turned away for a wrong key:
    when, from which address and network, and what for. Kept in memory only, from the studio's start, so the
    Status page can say whether the phone gets here at all (the question when "Test the connection" fails)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._seen: dict[str, dict] = {}
        self._latest: str | None = None

    def note(self, key_ok: bool, address: str, method: str, path: str):
        entry = dict(at=now_iso(), address=address, network=network_of(address), asked=app_asked(method, path))
        with self._lock:
            self._seen["reached" if key_ok else "wrong_key"] = entry
            self._latest = "reached" if key_ok else "wrong_key"  # by arrival, not by the clock (same second, DST)

    def view(self) -> dict:
        with self._lock:
            return dict(reached=self._seen.get("reached"), wrong_key=self._seen.get("wrong_key"),
                        latest=self._latest)


def rate_key(client: str) -> str:
    """Whom the rate limit counts: an IPv4 address as it is, an IPv6 address by its /64 (one home or phone
    network is given a whole /64, and can take a new address from it for every request)."""
    try:
        ip = ipaddress.ip_address(client.strip("[]"))
    except ValueError:
        return client
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


# A customer's submission holds at most this much (photos): a real one is about 60 photos of under 1 MB per
# scan, and up to 4 scans. And every photo, customer's or studio's, leaves at least this much of the disk free.
MAX_SUBMISSION_BYTES = 1024 * 1024 * 1024
MIN_FREE_BYTES = 5 * 1024 * 1024 * 1024
# ?key=... (the studio key) and ?t=... (a rescan's upload token) in a logged request line
SECRET_IN_URL = re.compile(r"\b(key|t)=[^&\s]*")


def folder_bytes(folder: Path) -> int:
    """The size of the files in this folder and the ones in it."""
    return sum(f.stat().st_size for f in Path(folder).rglob("*") if f.is_file())


def submission_bytes(folder: Path, replacing: Path | None = None) -> int:
    """What counts towards a submission's quota: its files, leaving out _previous/ (the photos a rescan set
    aside, which the person didn't choose to send again) and ``replacing``, the photo about to be replaced by
    the one arriving (it is gone once the new one is in, so counting both would refuse a resend near the
    limit)."""
    folder = Path(folder)
    total = 0
    for f in folder.rglob("*"):
        if not f.is_file() or f == replacing:
            continue
        if f.relative_to(folder).parts[0] == "_previous":
            continue
        total += f.stat().st_size
    return total


def set_aside_name(folder: Path, name: str) -> Path:
    """A name in ``folder`` that isn't taken yet: ``name``, else ``name-2``, ``name-3``... (two rescans asked for
    in the same second would otherwise both pick one name, and the second rename fail)."""
    candidate, i = folder / name, 1
    while candidate.exists():
        i += 1
        candidate = folder / f"{name}-{i}"
    return candidate


def changes_submission(method: str, rest: list[str]) -> bool:
    """Does this request to one submission rewrite its submission.json (so it takes that submission's lock)?"""
    if method == "DELETE":
        return rest == []
    if method != "POST":
        return False
    return rest in (["rescan"], ["status"], ["submit"]) or (
        len(rest) == 3 and rest[0] == "scans" and rest[2] in ("start", "complete"))


# The rate limiter's memory: past this many clients, the ones with nothing in the last hour are forgotten.
RATE_LIMIT_CLIENTS_KEPT = 10_000


def client_of(peer: str, headers) -> str:
    """Who a request is from, for the rate limit on new submissions.

    A tunnel or proxy on this computer (cloudflared for the public site) connects from loopback and names the real
    client in its header, so the header is believed only then. A request straight from the network (Wi-Fi,
    Tailscale) is counted by its own address: otherwise it could name a new "client" in every request and never
    reach the limit.
    """
    if peer in LOOPBACK:
        for h in ("CF-Connecting-IP", "X-Real-IP"):
            if v := headers.get(h):
                return v.strip()
        if v := headers.get("X-Forwarded-For"):
            return v.split(",")[0].strip()
    return peer


SUMMARY_TEXT_MAX = 40
SUMMARY_MARKUP = re.compile(r"[<>\"'&]")


def clean_summary(summary) -> dict:
    """A scan's summary as the phone sent it (scanner.js summary()), kept only as numbers and short words.

    The customer's scan page sends it without the studio key, and the studio shows it, so nothing else in it is
    kept: a number, true/false, empty, a short word (mat_paper "a4"), a list of short words (two mat papers), or a
    table of words to numbers (view_sources). Anything else is dropped, key and all.
    """
    if not isinstance(summary, dict):
        return {}

    def word(v):  # and never markup: the page escapes it too, but a word needs none of < > " ' &
        return isinstance(v, str) and len(v) <= SUMMARY_TEXT_MAX and not SUMMARY_MARKUP.search(v)

    def number(v):
        return v is None or isinstance(v, bool) or (isinstance(v, (int, float)) and v == v and abs(v) < 1e12)

    out = {}
    for k, v in list(summary.items())[:50]:
        if not word(k):
            continue
        if number(v) or word(v):
            out[k] = v
        elif isinstance(v, list) and len(v) <= 10 and all(word(x) for x in v):
            out[k] = v
        elif isinstance(v, dict) and len(v) <= 20 and all(word(a) and number(b) for a, b in v.items()):
            out[k] = v
    return out


def load_studio_key(path: Path) -> str:
    """A persistent random key, so a phone stays signed in across restarts."""
    if path.exists() and (key := path.read_text(encoding="utf-8").strip()):
        return key
    key = secrets.token_urlsafe(18)
    path.write_text(key, encoding="utf-8")
    path.chmod(0o600)
    return key


# One lock per capture, by its id: a model upload and an insole build on the same capture take turns, and
# so does other_scans saving measures into another capture's capture.json.
_capture_locks: dict[str, threading.Lock] = {}
_capture_locks_guard = threading.Lock()


def capture_lock(capture_id: str) -> threading.Lock:
    with _capture_locks_guard:
        return _capture_locks.setdefault(capture_id, threading.Lock())


# A public studio's code has no certificate fingerprint, and the App Store build of the app pairs only with a
# studio on the person's own computer whose certificate the code pins (docs/PRIVACY.md).
PUBLIC_PAIRING_NOTE = ("This code pairs only with a development build of the Footscan app. The App Store version "
                       "connects only to a studio on your own computer, over your Wi-Fi or Tailscale.")


OWN_NETWORK_NOTE = ("This address isn't on a home network or Tailscale, so the App Store version of the Footscan "
                    "app won't take this code (development builds will). Connect this computer to your Wi-Fi, or "
                    "turn on Tailscale, and show the code again.")


def own_network(host: str) -> bool:
    """The app's own-network rule (StudioStore.isOwnNetwork in ios/.../Studio.swift): a private or link-local
    IP, Tailscale's 100.64/10, or a .local name. The App Store build pairs only with a studio at one."""
    host = host.strip("[]").rstrip(".").lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith(".local")
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.version == 4:
        return any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                                            "169.254.0.0/16", "100.64.0.0/10"))  # last: Tailscale
    return ip in ipaddress.ip_network("fc00::/7") or ip in ipaddress.ip_network("fe80::/10")


def make_handler(web_dir: Path = WEB_DIR, data_dir: Path = DATA_DIR, local_check=is_loopback,
                 studio_key: str | None = None, secure_cookie: bool = False,
                 submissions_per_hour: int = SUBMISSIONS_PER_HOUR, allow_indexing: bool | None = None,
                 public: bool = False, cert_fingerprint: str | None = None, describe_with_claude: bool = False,
                 second_look=None, tls: bool | None = None):
    """``second_look``: None, or what looks at each sole scan that passes the studio's own checks
    (second_look.look where the studio was started with --check-scans-with-claude): see check_completeness.
    ``tls``: this server itself speaks HTTPS (default: as ``secure_cookie``). They differ under --public without
    --https: the tunnel's public address is HTTPS, so cookies are Secure, but this computer's own port is plain
    HTTP, and an address on the Wi-Fi must say so.
    ``allow_indexing``: default, search engines are kept out of a ``public`` site and let into any other; True with
    ``public`` is refused (ValueError, as serve refuses it): the public site always stays noindex."""
    if public and allow_indexing:
        raise ValueError(PUBLIC_INDEXING_REFUSED)
    if allow_indexing is None:
        allow_indexing = not public
    if tls is None:
        tls = secure_cookie
    runner = recon_jobs.ReconRunner()
    # This computer's Tailscale address, asked of the tailscale command at most once a minute: a stuck
    # tailscaled costs 3 s a try (on Windows up to 5 s more reading Tailscale's adapter), and each "Show the
    # connect code" asks for it. No address is asked again
    # sooner (TAILNET_RETRY_S): a service started at boot can ask before Tailscale is up. One asks at a time,
    # and the rest wait for that answer instead of each running the command.
    tailnet = dict(at=None, ip=None)
    tailnet_lock = threading.Lock()

    def tailnet_cached() -> str | None:
        import time

        with tailnet_lock:
            keep = TAILNET_CACHE_S if tailnet["ip"] else TAILNET_RETRY_S
            if tailnet["at"] is None or time.monotonic() - tailnet["at"] > keep:
                tailnet.update(at=time.monotonic(), ip=tailnet_ip())
            return tailnet["ip"]
    captures_dir = data_dir / "captures"
    shoes_dir = shoes_dir_of(captures_dir)
    started_at, started_clock = now_iso(), __import__("time").monotonic()  # for the Status page
    app_seen = AppSeen()  # the iPhone app's last requests, for the Status page
    recent_errors = __import__("collections").deque(maxlen=RECENT_ERRORS_KEPT)  # unexpected ones, for the Status page
    errors_lock = threading.Lock()  # added to by any request's thread while the Status page reads it

    def model_being_built() -> str | None:
        """The folder whose 3-D model is being built right now, from the data folder, or None. Also one this
        studio didn't start: a build goes on when the studio is restarted, and its status file says so."""
        with runner.lock:  # start() sets the process and the folder together under it
            folder = runner.folder if runner.busy() else None
            only = runner.accuracy_only
        if folder is None:
            only = False
            for st in [*captures_dir.glob("*/recon/status.json"), *submissions_dir.glob("*/*/recon/status.json")]:
                cur = recon_jobs.read_json_or_none(st) or {}
                if cur.get("state") == "running" and recon_jobs.pid_alive(cur.get("pid"), cur.get("at")):
                    folder = st.parent.parent
                    break
        if folder is None:
            return None
        try:
            name = folder.relative_to(data_dir).as_posix()
        except ValueError:
            name = folder.name
        return f"{name} (its accuracy figures only)" if only else name

    def errors_newest_first() -> list[dict]:
        with errors_lock:
            return list(recent_errors)[::-1]
    submissions_dir = data_dir / "submissions"
    limiter = RateLimiter(submissions_per_hour)

    class Handler(BaseHTTPRequestHandler):
        server_version = "footscan"
        # Keep-alive: see KEEPALIVE_TIMEOUT_S. Every response states its length (send_json, send_file,
        # send_error), which is what lets the browser send the next request on the same connection.
        # One Handler serves every request on its connection, so per-request state is reset in parse_request.
        protocol_version = "HTTP/1.1"
        timeout = KEEPALIVE_TIMEOUT_S

        def send_response(self, code, message=None):
            self._answer_started = True
            super().send_response(code, message)

        def log_message(self, fmt, *args):  # skip static asset noise
            if args and "/api/" in str(args[0]):
                # the request line: a studio key or upload token in it (?key=, &t=) never goes into the log
                super().log_message(fmt, SECRET_IN_URL.sub(r"\1=…", str(args[0])), *args[1:])

        def end_headers(self):
            if not self.close_connection and self.body_left_unread():
                # A request refused before its body was read (too large, wrong place, bad input): the unread
                # bytes would be taken for the next request, so this connection ends with this answer.
                # (send_error already says so itself.)
                self.send_header("Connection", "close")
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            if not allow_indexing:
                # Keep search engines out (every page, every file) until the
                # operator decides otherwise: see serve --allow-indexing.
                self.send_header("X-Robots-Tag", "noindex, nofollow")
            super().end_headers()

        def client_id(self) -> str:
            return client_of(self.client_address[0], self.headers)

        # -- helpers --------------------------------------------------------
        def send_json(self, obj, status=HTTPStatus.OK):
            data = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def send_file(self, path: Path, ctype: str, cache: str = "no-cache", headers: dict | None = None):
            """A file, with an ETag so a browser that already has it gets "304 Not Modified" and no body, and
            gzip-compressed when it is a kind that shrinks (scripts, pages, 3-D previews) and the browser takes it.
            "no-cache" means the browser asks each time; with the ETag, asking costs a few hundred bytes."""
            headers = {**self._extra_headers, **(headers or {})}
            with open(path, "rb") as f:  # stat and read the same file, even if it is replaced meanwhile
                st = os.fstat(f.fileno())
                squeeze = compressible(ctype, st.st_size)
                gz = squeeze and accepts_gzip(self.headers.get("Accept-Encoding", ""))
                tag = f'"{st.st_size:x}-{st.st_mtime_ns:x}{"-gz" if gz else ""}"'
                fresh = etag_matches(self.headers.get("If-None-Match", ""), tag)
                # The file is read whole and closed before anything is sent, as before: a model held open for a
                # slow download would stop Windows replacing it (the phone sending the scan again). A browser
                # that has this version already (304) needs none of it read.
                data = b"" if fresh else f.read()
            if squeeze:
                headers["Vary"] = "Accept-Encoding"
            if fresh:
                self.send_response(HTTPStatus.NOT_MODIFIED)
                self.send_header("ETag", tag)
                self.send_header("Cache-Control", cache)
                for k, v in headers.items():
                    if k != "Content-Disposition":
                        self.send_header(k, v)
                self.end_headers()  # no body, by definition: the connection stays open for the next request
                return
            if gz:
                data = gzipped(path, st, data)
                headers["Content-Encoding"] = "gzip"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self.send_header("ETag", tag)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)  # nothing goes out for a HEAD (see do_HEAD)

        def read_body(self, limit: int) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                raise BadRequest("empty body")
            if length > limit:
                mb = lambda n: f"{n / 1048576:.1f} MB" if n < 10 * 1048576 else f"{n / 1048576:.0f} MB"  # noqa: E731
                raise BadRequest(f"body too large: {mb(length)}, and this takes at most {mb(limit)}")
            body = self.rfile.read(length)
            self._body_read = len(body) == length
            if not self._body_read:
                # the connection ended (or stalled past TRANSFER_TIMEOUT_S) part-way: never keep part of a file
                self.close_connection = True
                raise BadRequest(f"the upload ended early ({len(body)} of {length} bytes)")
            return body

        def handle_expect_100(self):
            # "Expect: 100-continue" (curl sends it before a large upload): the go-ahead is an interim answer,
            # so it goes out bare, without end_headers' additions (above all its Connection: close, as the
            # body that is about to arrive hasn't been read yet).
            self.send_response_only(HTTPStatus.CONTINUE)
            BaseHTTPRequestHandler.end_headers(self)
            return True

        def finish(self):
            """After the last request on this connection: if its body was left unread, take it in before the
            connection closes (see linger), so the answer isn't lost to a reset. Plain and HTTPS alike."""
            super().finish()
            if self.body_left_unread():
                linger(self.connection)

        def handle_one_request(self):
            self.connection.settimeout(KEEPALIVE_TIMEOUT_S)  # waiting for the next request: idle limit
            super().handle_one_request()

        def parse_request(self):
            # A new request on this connection: nothing from the one before carries over (above all the
            # studio-key cookie in _extra_headers, which is only for the response that set it).
            self._body_read = False
            self._extra_headers = {}
            self._json = None
            self._answer_started = False
            self.__dict__.pop("headers", None)  # the request before's: a request line refused before its headers
            if not super().parse_request():
                return False
            self.connection.settimeout(TRANSFER_TIMEOUT_S)
            # Where this request's body ends must be beyond doubt, or the rest of it would be read as the next
            # request on this connection (and a proxy in front, reading it another way, could slip one past).
            # Every copy of each header counts: .get() only sees the first.
            if self.headers.get_all("Transfer-Encoding") is not None:
                # No chunked uploads here, whatever the value (even empty) and however many times it's sent.
                # send_error ends the connection.
                self.send_error(HTTPStatus.NOT_IMPLEMENTED, "Transfer-Encoding is not supported")
                return False
            lengths = self.headers.get_all("Content-Length") or []
            if len(lengths) > 1 or any(not re.fullmatch(r"[0-9]+", v.strip()) for v in lengths):
                self.send_error(HTTPStatus.BAD_REQUEST, "One Content-Length, a whole number, please")
                return False
            return True

        def body_left_unread(self) -> bool:
            """Did this request send a body that hasn't been read? Then the connection can't be reused.
            A chunked upload (Transfer-Encoding, refused in parse_request) is never read: its body is still coming
            however long it is, so it's lingered on like any other."""
            if getattr(self, "_body_read", False) or not hasattr(self, "headers"):
                return False
            if self.headers.get_all("Transfer-Encoding") is not None:
                return True
            # every copy: a request refused for sending two (0 and then 5 MB) still has the 5 MB coming
            try:
                return any(int(v) > 0 for v in self.headers.get_all("Content-Length") or [])
            except ValueError:
                return True

        def json_body(self) -> dict:
            if self._json is not None:  # already read (api_submissions reads it before taking a lock)
                return self._json
            body = json.loads(self.read_body(MAX_JSON_BYTES))
            if not isinstance(body, dict):
                raise BadRequest("expected a JSON object")
            self._json = body
            return body

        def has_studio_cookie(self) -> bool:
            if not studio_key:
                return False
            jar = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
            got = jar.get("footscan_studio")
            return bool(got) and same_secret(got.value, studio_key)

        def has_studio_key(self) -> bool:
            """Key in a header or in ?key=. Cookies can be blocked or cleared
            (a self-signed certificate, private browsing, a link opened without
            the key), so the key alone must always be enough."""
            if not studio_key:
                return False
            header = self.headers.get("X-Studio-Key", "")
            if header and same_secret(header, studio_key):
                return True
            given = query_param(self.path, "key")
            return bool(given) and same_secret(given, studio_key)

        def host_is_loopback_name(self) -> bool:
            """The address the browser typed is this computer's own name.

            Without this, any web page could "rebind" its own domain name to
            127.0.0.1 and read the studio as if it were on this computer (DNS
            rebinding). The browser still sends that page's domain as the Host,
            so only localhost / 127.0.0.1 / [::1] count.
            """
            from urllib.parse import urlsplit

            host = urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
            return host in ("localhost", "127.0.0.1", "::1")

        def note_app_request(self, method: str, path: str):
            """Remember the iPhone app's latest request, and its latest one turned away for a key that doesn't
            match (an app paired before the key changed, which needs the connect code scanned again). The app
            is told from a studio page by how it asks: it sends the key in X-Studio-Key through Apple's
            networking (a User-Agent naming CFNetwork, with no "Mozilla"), where a page's script runs in a
            browser."""
            sent = self.headers.get("X-Studio-Key")
            agent = self.headers.get("User-Agent", "")
            if not sent or not studio_key or "CFNetwork" not in agent or "Mozilla" in agent:
                return
            ok = same_secret(sent, studio_key)
            app_seen.note(ok, self.client_id(), method, path)

        def is_operator(self) -> bool:
            return (local_check(self) and self.host_is_loopback_name()) or self.has_studio_cookie() or self.has_studio_key()

        def cross_site(self) -> bool:
            """A change requested by some other web site (its Origin isn't this server).

            Browsers attach an Origin header to every cross-site POST/PUT/DELETE,
            so a page elsewhere can't use the operator's browser to delete
            submissions or start builds here (cross-site request forgery).
            """
            from urllib.parse import urlsplit

            origin = self.headers.get("Origin")
            return bool(origin) and urlsplit(origin).netloc.lower() != (self.headers.get("Host") or "").lower()

        def require_local(self):
            if not self.is_operator():
                raise Forbidden("studio is only available to the operator")

        def remember_studio_key(self):
            """Set the cookie for next time. The page is served either way, so a
            browser that refuses the cookie still works via the key."""
            flags = "; Secure" if secure_cookie else ""
            self._extra_headers = {
                "Set-Cookie": f"footscan_studio={studio_key}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000{flags}",
            }

        def studio_locked(self, path: str):
            """The page asking for the studio key. A key that was given and didn't match is said so (a link
            copied with part of the key cut off), and the page's other settings (?capture=...) ride along with
            the key typed, so the page asked for opens."""
            import html

            query = urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query, keep_blank_values=True)
            wrong = ('<p class="callout warn" role="alert">That studio key doesn\'t match this studio\'s. Check it was '
                     'copied whole, with nothing cut off the end.</p>' if any(k == "key" and v for k, v in query) else "")
            keep = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">'
                           for k, v in query[:20] if k != "key")
            body = STUDIO_LOCKED_HTML.replace("{wrong}", wrong).replace("{keep}", keep).encode()
            self.send_response(HTTPStatus.FORBIDDEN)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def save_jpeg(self, path: Path, n: int, quota: Path | None = None, recheck=None):
            """One photo; False when refused for the disk (answered here). ``quota``: a customer's submission folder, which may hold at most MAX_SUBMISSION_BYTES.
            Every photo needs MIN_FREE_BYTES left on the disk after it, so uploads can't fill it.

            The photo is read first (a slow upload holds no one up), then checked and written under the
            submission's lock: two photos arriving at once can't both fit in the room left for one, and
            ``recheck`` (is the upload still open?) is asked again once the photo is in, so a photo that was
            still arriving when the scan was sent or the link closed isn't kept."""
            if not 1 <= n <= MAX_FRAMES:
                raise BadRequest("frame number out of range")
            coming = int(self.headers.get("Content-Length") or 0)
            if quota is not None and submission_bytes(quota, replacing=path) + coming > MAX_SUBMISSION_BYTES:
                raise BadRequest("this submission already holds as many photos as it may")
            if shutil.disk_usage(path.parent).free - coming < MIN_FREE_BYTES:
                self.send_json({"error": "the studio's disk is nearly full; try again later"},
                               HTTPStatus.INSUFFICIENT_STORAGE)
                return False
            body = self.read_body(MAX_FRAME_BYTES)
            if body[:3] != b"\xff\xd8\xff":
                raise BadRequest("frame must be a JPEG")
            lock = capture_lock(f"submission:{quota.name}") if quota is not None else threading.Lock()
            with lock:
                if recheck is not None:
                    recheck()
                if quota is not None and submission_bytes(quota, replacing=path) + len(body) > MAX_SUBMISSION_BYTES:
                    raise BadRequest("this submission already holds as many photos as it may")
                if shutil.disk_usage(path.parent).free - len(body) < MIN_FREE_BYTES:
                    self.send_json({"error": "the studio's disk is nearly full; try again later"},
                                   HTTPStatus.INSUFFICIENT_STORAGE)
                    return False
                tmp = path.with_name(f".{path.name}.part-{secrets.token_hex(4)}")  # not frame_*.jpg until whole
                try:
                    tmp.write_bytes(body)
                    atomic.replace(tmp, path)  # a photo sent again replaces the old one only once it's all here
                finally:
                    tmp.unlink(missing_ok=True)
            return True

        def route(self, method: str):
            path, _, query = self.path.partition("?")
            try:
                self.note_app_request(method, path)
                if method != "GET" and self.cross_site():
                    raise Forbidden("request from another web site refused")
                if path.startswith("/api/"):
                    return self.api(method, path.strip("/").split("/")[1:])
                if method != "GET":
                    return self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)
                if path == "/robots.txt":
                    body = b"User-agent: *\nDisallow: /\n" if not allow_indexing else b"User-agent: *\nDisallow: /studio/\nDisallow: /api/\n"
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    return self.wfile.write(body)
                if self.is_studio_path(path):
                    if not self.is_operator():
                        return self.studio_locked(path)
                    if self.has_studio_key() and not self.has_studio_cookie():
                        self.remember_studio_key()  # so later pages work without the key in the URL
                return self.static(path, query)
            except BadRequest as e:
                self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            except Forbidden as e:
                self.send_json({"error": str(e)}, HTTPStatus.FORBIDDEN)
            except survey_mod.SurveyError as e:
                self.send_json({"error": "survey incomplete or invalid", "fields": e.errors}, HTTPStatus.BAD_REQUEST)
            except ScreenedOut as e:
                self.send_json({"error": str(e), "blocked": e.blocked}, HTTPStatus.UNPROCESSABLE_ENTITY)
            except IncompleteScan as e:
                # "incomplete": what was found, the studio's own words; "retake": what to change next time, in
                # steps (completeness.retake_advice), for the phone to show before the next scan
                self.send_json({"error": str(e), "incomplete": e.problems, "retake": e.advice},
                               HTTPStatus.UNPROCESSABLE_ENTITY)
            except (ValueError, json.JSONDecodeError) as e:
                self.send_json({"error": f"invalid input: {e}"}, HTTPStatus.BAD_REQUEST)
            except FileNotFoundError:
                self.send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            except PermissionError:
                # a file kept open past the retries (Windows: antivirus, a backup, another program): answer,
                # so the phone shows a message and tries again, instead of a dropped connection
                self.send_json({"error": "a file the studio needs is in use by another program; try again in a "
                                         "moment"}, HTTPStatus.SERVICE_UNAVAILABLE)
            except (TypeError, OverflowError, AttributeError) as e:
                # Input of the wrong shape (a list where a number was expected, ...):
                # answer, rather than dropping the connection.
                self.send_json({"error": f"invalid input: {e}"}, HTTPStatus.BAD_REQUEST)
            except (ConnectionError, TimeoutError, ssl.SSLError):
                raise  # the connection broke or stalled (weak Wi-Fi): it ends, as before; nobody to answer
            except Exception as e:  # noqa: BLE001 - anything else: said, and logged, not a dropped connection
                # Without this the connection just closed, which a page reads as "the studio can't be reached"
                # (and the 3-D model page then kept asking). The details go to the studio's log, not the answer.
                import sys
                import traceback

                where = SECRET_IN_URL.sub(r"\1=…", self.path)
                sys.stderr.write(f"[{now_iso()}] unexpected error on {method} {where}:\n{traceback.format_exc()}")
                # where in the studio's own code (the innermost frame is often inside numpy or the standard library)
                frames = traceback.extract_tb(e.__traceback__)
                ours = [f for f in frames if Path(f.filename).resolve().is_relative_to(PACKAGE_DIR)]
                last = (ours or frames)[-1]
                with errors_lock:
                    recent_errors.append(dict(at=now_iso(), request=f"{method} {where.partition('?')[0]}",
                                              error=f"{type(e).__name__}: {str(e)[:300]}",
                                              code=f"{Path(last.filename).name}:{last.lineno} ({last.name})"))
                if self._answer_started:
                    self.close_connection = True  # part of an answer already went out: it can't be replaced
                    return
                self.send_json({"error": f"the studio hit a problem it didn't expect ({type(e).__name__}); its log "
                                         "has the details"}, HTTPStatus.INTERNAL_SERVER_ERROR)

        def is_studio_path(self, path: str) -> bool:
            """Anything that ends up inside web/studio, however it was spelt.

            The Mac's disk ignores letter case (/STUDIO/ is /studio/) and a raw
            client can send /assets/../studio/; resolve the path first, then ask.
            """
            target = Path(str((web_dir / path.lstrip("/")).resolve()).casefold())
            studio = Path(str((web_dir / "studio").resolve()).casefold())
            # Path.is_relative_to compares whole path parts, with the right
            # separator for the operating system (\ on Windows, / elsewhere).
            return target == studio or target.is_relative_to(studio)

        def static(self, path: str, query: str = ""):
            rel = path.lstrip("/") or "index.html"
            target = (web_dir / rel).resolve()
            if target.is_dir():
                target = target / "index.html"
            if not target.is_relative_to(web_dir.resolve()) or not target.is_file():
                return self.send_error(HTTPStatus.NOT_FOUND)
            ctype = "text/javascript" if target.suffix == ".js" else (
                mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            # ?download=1 asks the browser to save the file instead of showing it.
            extra = {"Content-Disposition": f'attachment; filename="{target.name}"'} if "download=1" in query else {}
            self.send_file(target, ctype, headers=extra)

        def api(self, method: str, parts: list[str]):
            if parts[:1] == ["submissions"]:
                return self.api_submissions(method, parts[1:])
            if parts == ["mat"] and method == "GET":
                return self.send_json({"check_bars": mat_mod.CHECK_BARS, "tolerance_mm": mat_mod.CHECK_TOLERANCE_MM})
            if parts == ["survey"] and method == "GET":
                return self.send_json({"sections": survey_mod.SECTIONS})
            if parts == ["survey", "evaluate"] and method == "POST":
                _, _, evaluation = evaluate_survey(self.json_body())
                return self.send_json(evaluation)
            if parts[:1] == ["captures"]:
                self.require_local()
                return self.api_captures(method, parts[1:])
            if parts[:1] == ["shoes"]:
                self.require_local()
                return self.api_shoes(method, parts[1:])
            if parts[:1] == ["footwear"]:
                self.require_local()
                return self.footwear_api(method, parts[1:])
            if parts == ["compare"] and method == "POST":
                self.require_local()
                if self.cross_site():
                    raise Forbidden("cross-site request")
                body = self.json_body()
                return self.send_json(compare_captures(captures_dir, str(body.get("a", "")), str(body.get("b", ""))))
            if parts == ["measurements.csv"] and method == "GET":
                self.require_local()
                return self.measurements_csv()
            if parts == ["studio"] and method == "GET":
                self.require_local()
                return self.send_json(self.studio_info())
            if parts == ["studio", "pairing"] and method == "GET":
                self.require_local()
                return self.send_json(self.pairing())
            if parts == ["studio", "status"] and method == "GET":
                self.require_local()
                return self.send_json(self.status())
            raise FileNotFoundError

        def api_shoes(self, method: str, rest: list[str]):
            """Saved shoes (footscan/shoes.py): GET the list and the default; POST {capture, name, size, default}
            saves a shoe's-insole capture's outline; POST default {id} (null: none) chooses the default."""
            if method == "GET" and not rest:
                try:
                    default, problem = shoes_mod.default_id(shoes_dir, strict=True), None
                except shoes_mod.ShoeLibraryError as e:  # chosen but broken: say so (Make insole refuses it too)
                    default, problem = None, str(e)
                return self.send_json(dict(shoes=shoes_mod.listed(shoes_dir), default=default, default_problem=problem))
            if method == "POST" and not rest:
                body = self.json_body()
                folder = shoe_capture(captures_dir, body.get("capture"))
                try:
                    with capture_lock(folder.name):  # not while it's re-imported or rebuilt (a half-written model)
                        outline, read = shoe_outline(folder)
                except ValueError as e:  # a ShoeError: not an insole's scan
                    raise BadRequest(str(e)) from None
                except Exception as e:  # noqa: BLE001 - a broken model is reported, never a dropped connection
                    raise BadRequest(f"couldn't read the shoe's insole from this model ({type(e).__name__}: {e})") from None
                try:
                    saved = shoes_mod.save(shoes_dir, outline, body.get("name"), body.get("size"), folder.name, read,
                                           default=bool(body.get("default")))
                except shoes_mod.ShoeLibraryError as e:  # the name or size
                    raise BadRequest(str(e)) from None
                except OSError as e:  # the studio's own folder (not writable, disk full): not the scan's fault
                    return self.send_json({"error": f"couldn't save the shoe in {shoes_dir} ({e})"},
                                          HTTPStatus.INTERNAL_SERVER_ERROR)
                return self.send_json({k: v for k, v in saved.items() if k != "outline"}, HTTPStatus.CREATED)
            if method == "POST" and rest == ["default"]:
                sid = self.json_body().get("id")
                try:
                    shoes_mod.set_default(shoes_dir, sid or None)
                except shoes_mod.ShoeLibraryError as e:
                    raise BadRequest(str(e)) from None
                except OSError as e:  # the studio's own folder (not writable, disk full), as for a save
                    return self.send_json({"error": f"couldn't choose the default in {shoes_dir} ({e})"},
                                          HTTPStatus.INTERNAL_SERVER_ERROR)
                return self.send_json(dict(default=shoes_mod.default_id(shoes_dir)))
            raise FileNotFoundError

        def pairing(self) -> dict:
            """What the iPhone app needs to send scans straight to this studio.

            Shown as a QR code in the studio (so only someone already in the
            studio can see it): the address the phone should use, the studio
            key, and, for this computer's own self-signed HTTPS, the SHA-256
            fingerprint of its certificate, so the app trusts exactly this
            computer and nothing pretending to be it.
            """
            if public:
                host = self.headers.get("Host", "")
                if not host:
                    return dict(available=False, reason="Open the studio through its public address to pair.")
                # said here, where the code is shown, not only on the phone after scanning it
                return dict(available=True, url=f"https://{host}", key=studio_key, fingerprint=None,
                            note=PUBLIC_PAIRING_NOTE)
            info = self.studio_info()
            if not info["phones_can_connect"] or not cert_fingerprint:
                return dict(available=False,
                            reason="Phones can't reach this studio yet. Restart footscan with "
                                   "--host 0.0.0.0 --https, then open this page again.")
            if info["scan_url"] is None:  # no Wi-Fi address right now: the Tailscale one, if there is one
                alt = self.other_addresses(None)
                if not alt:
                    return dict(available=False,
                                reason="This computer has no network address a phone can reach right now (is its "
                                       "Wi-Fi or network cable connected?). Open this page again once it has.")
                url, alt_urls = alt[0], []
            else:
                url = info["scan_url"].rstrip("/")
                alt_urls = self.other_addresses(url)
            out = dict(available=True, url=url, key=studio_key, fingerprint=cert_fingerprint, alt_urls=alt_urls)
            if not own_network(urllib.parse.urlsplit(url).hostname or ""):
                out["note"] = OWN_NETWORK_NOTE  # the App Store build will refuse it: say so where it's shown
            return out

        def other_addresses(self, url: str | None) -> list[str]:
            """This studio's other addresses for the phone, tried alongside the home-network one.

            The home-network address (192.168.x.x) only answers on the same Wi-Fi. With Tailscale on this
            computer and the phone, its tailnet address (100.x.x.x) answers from anywhere. It is given as the
            bare IP, never the .ts.net name: the phone accepts this computer's self-made certificate only at
            IP and local addresses (Apple's App Transport Security refuses it at a full domain name). The
            phone pins the same certificate fingerprint at every address.
            """
            host, port = self.server.server_address[:2]
            if host not in ("0.0.0.0", "::"):
                return []  # bound to one address: no other address answers
            ts = tailnet_cached()
            alt = f"https://{ts}:{port}" if ts else None
            return [alt] if alt and alt != url else []

        def insole_api(self, method: str, d: Path, rest: list[str]):
            """First-fit insole from a foot capture: POST makes it, GET <file> downloads it."""
            out = d / "insole"
            if method == "GET" and len(rest) == 1:
                name = rest[0]
                if name not in INSOLE_FILES:
                    raise FileNotFoundError
                dmeta = read_json(d / "capture.json")
                if not insole_downloadable(d, dmeta):
                    if not dmeta.get("insole"):
                        raise FileNotFoundError  # none made yet
                    # a rolled forefoot's words in their parts too, so the 3-D page shows them as the card does
                    rescan = listed_capture(d, dmeta)["insole"].get("rescan")
                    return self.send_json({"error": insole_unavailable(d, dmeta), **({"rescan": rescan} if rescan else {})},
                                          HTTPStatus.CONFLICT)
                f = out / name
                if not f.is_file():
                    raise FileNotFoundError
                return self.send_file(f, INSOLE_FILES[name], headers={
                    "Content-Disposition": f'attachment; filename="{insole_download_name(d, out, name)}"'}
                    if not name.endswith(".html") else None)
            if method == "POST" and not rest:
                # One build per capture at a time (two studio tabs): the second waits for the first.
                raw = self.read_body(MAX_JSON_BYTES) if int(self.headers.get("Content-Length") or 0) else b""
                try:
                    opts = json.loads(raw) if raw.strip() else {}
                except json.JSONDecodeError:
                    raise BadRequest("expected a JSON object") from None
                opts = opts if isinstance(opts, dict) else {}
                length = parse_shoe_length(opts.get("length_mm"))
                shoe_id = opts.get("shoe") or None
                saved_id = opts.get("saved_shoe") or None
                if sum(x is not None for x in (shoe_id, saved_id, length)) > 1:
                    raise BadRequest("give one of: a shoe's insole, a saved shoe, a length")
                if opts.get("foot_outline") and (shoe_id is not None or saved_id is not None):
                    raise BadRequest("the foot's own outline or a shoe's, not both")
                if opts.get("generic") and (shoe_id is not None or saved_id is not None or opts.get("foot_outline")):
                    raise BadRequest("the generic insole outline, or a shoe's, or the foot's own: one of them")
                if (shoe_id is None and saved_id is None and length is None and not opts.get("foot_outline")
                        and not opts.get("generic")):
                    # (a length alone asks for the generic outline at that length, whatever the default)
                    # per shoe by default: the default saved shoe's outline. A default that's chosen but broken
                    # stops here with why, rather than quietly cutting the insole to another outline. The default
                    # is the owner's shoe: another person's foot (person_of) gets the generic outline sized from
                    # their foot unless a shoe or length is given
                    if not people.person_of(read_json(d / "capture.json")):
                        try:
                            saved_id = shoes_mod.default_id(shoes_dir, strict=True)
                        except shoes_mod.ShoeLibraryError as e:
                            raise BadRequest(str(e)) from None
                with capture_lock(d.name):
                    meta = read_json(d / "capture.json")
                    foot = meta.get("foot")
                    if foot not in FEET:
                        raise BadRequest("an insole needs a foot capture (left or right)")
                    shoe = shoe_capture(captures_dir, shoe_id) if shoe_id is not None else None
                    saved = saved_shoe(shoes_dir, saved_id) if saved_id is not None else None
                    build = opts.get("build") or STUDIO_BUILD
                    if build not in insole_mod_builds():
                        raise BadRequest(f"build is one of: {', '.join(insole_mod_builds())}")
                    result = make_insole(d, meta, length_mm=length, shoe=shoe, saved=saved,
                                         foot_outline=bool(opts.get("foot_outline")), build=build)
                    if (result.get("outline") == "generic" and not opts.get("generic") and not people.person_of(meta)
                            and (length is None or not (shoes_dir / shoes_mod.DEFAULT_FILE).is_file())):
                        # no outline was asked for (at most a length) and there was no default saved shoe: not a
                        # choice of the generic outline, so once a default is saved the menu (and Remake) follow it.
                        # A length alone with a default saved shoe chosen did pass it over: that stays "generic",
                        # so Remake makes the same insole
                        result["outline"] = "default"
                    if "error" in result:  # a failed attempt leaves nothing printable behind
                        shutil.rmtree(d / "insole", ignore_errors=True)
                    meta = read_json(d / "capture.json")  # re-read: don't undo other changes made meanwhile
                    meta["insole"] = result
                    write_json(d / "capture.json", meta)
                # as the library lists it: a refused rolled forefoot's says to scan again (rolled_rescan)
                return self.send_json(listed_capture(d, meta)["insole"])
            raise FileNotFoundError

        def clog_api(self, method: str, d: Path, rest: list[str]):
            """A clog for a foot capture, its footbed from that capture's sole scan (footwear.py): POST makes it
            to the choices sent (footwear_choices.py), GET <file> downloads it. .../clog/fit is what its
            print-trial pieces showed (footwear_fit.py): GET the questions and the records kept, POST a record."""
            out = d / "clog"
            if rest == ["fit"]:
                return self.clog_fit_api(method, d)
            if method == "GET" and len(rest) == 1:
                name = rest[0]
                if name not in CLOG_FILES:
                    raise FileNotFoundError
                dmeta = read_json(d / "capture.json")
                if not clog_downloadable(d, dmeta):
                    why = clog_stale_reason(d, dmeta)
                    again = "" if why == "standing" else " Make the shoe again."  # made again, it makes no shoe
                    return self.send_json({"error": CLOG_STALE_MESSAGES[why] + again if why else
                                           "this shoe doesn't match the scan's current 3D model (it changed, or the "
                                           "last attempt failed): make the shoe again"}, HTTPStatus.CONFLICT)
                f = out / name
                if not f.is_file():
                    raise FileNotFoundError
                shown = name.endswith((".html", ".png"))  # the sheet and the pictures open in the browser
                return self.send_file(f, CLOG_FILES[name], headers=None if shown else {
                    "Content-Disposition": f'attachment; filename="{d.name}-{name}"'})
            if method == "POST" and not rest:
                from . import footwear_choices, footwear_fit

                raw = self.read_body(MAX_JSON_BYTES) if int(self.headers.get("Content-Length") or 0) else b""
                try:
                    opts = json.loads(raw) if raw.strip() else {}
                except json.JSONDecodeError:
                    raise BadRequest("expected a JSON object") from None
                if not isinstance(opts, dict):
                    raise BadRequest("expected a JSON object")
                trials = opts.pop("trials", False)
                if not isinstance(trials, bool):
                    raise BadRequest("trials must be true or false")
                try:
                    choices = footwear_choices.checked(opts)
                except ValueError as e:
                    raise BadRequest(str(e)) from None
                # One build per capture at a time, and never while its model is being replaced.
                with capture_lock(d.name):
                    meta = read_json(d / "capture.json")
                    if meta.get("foot") not in FEET:
                        raise BadRequest("a shoe needs a foot capture (left or right)")
                    result = make_clog(d, meta, choices, trials=trials)
                    # refused True: these choices, not the scan (refused "standing", "rolled" or "unfit", the
                    # scan's, is kept)
                    if result.get("refused") is True and result.pop("refused") and clog_downloadable(d, meta):
                        # The generator won't make a shoe to these choices (a ruler length too far from the
                        # scan's, a pattern that left the upper in pieces). Nothing was written and the model
                        # hasn't changed, so the shoe already made from it still stands, with its own choices.
                        raise BadRequest(result["error"])
                    if "error" in result:  # a failed attempt leaves nothing printable behind
                        shutil.rmtree(d / "clog", ignore_errors=True)
                    meta = read_json(d / "capture.json")  # re-read: don't undo other changes made meanwhile
                    meta["clog"] = result
                    tried = footwear_fit.shoe_of(result)
                    if tried:
                        # its trial pieces may be printed and tried after it has been made again: what they
                        # showed is recorded about this shoe, not whichever one stands then (clog_fit_api)
                        meta["clog_trial_shoes"] = [*(meta.get("clog_trial_shoes") or []), tried][-footwear_fit.SHOES_KEPT:]
                    write_json(d / "capture.json", meta)
                return self.send_json(result)
            raise FileNotFoundError

        def clog_fit_api(self, method: str, d: Path):
            """What the print-trial pieces of this capture's shoes showed (footwear_fit.py). GET: the shoes whose
            trial pieces were cut here, each with its questions, the records about it and what they say together
            for its choices; and the stop rule, once any record said something hurt.
            POST {"made": ..., "answers": {...}, "note": "..."}: keep one more record, about the shoe made then.

            A record is about the shoe its pieces were cut from, which the person names ("made"): pieces take
            hours to print, and the shoe on the page may have been made again since. Records stay with the
            capture when a shoe is made again or its model is replaced: they are the fit log of what was
            printed. Nothing here changes a choice or makes a shoe; a suggestion is for the page to offer.
            """
            from . import footwear_fit

            def shown(meta):
                return dict(footwear_fit.shown(meta.get("clog_fit") or [], meta.get("clog_trial_shoes") or [],
                                               meta.get("clog_fit_stop")), max_note=footwear_fit.MAX_NOTE)

            if method == "GET":
                return self.send_json(shown(read_json(d / "capture.json")))
            if method == "POST":
                findings = self.json_body()
                with capture_lock(d.name):
                    meta = read_json(d / "capture.json")
                    made = findings.pop("made", None) if isinstance(findings, dict) else None
                    shoe = next((s for s in meta.get("clog_trial_shoes") or [] if s["made"] == made), None)
                    if shoe is None:
                        raise BadRequest("say which shoe these trial pieces were cut from (made: when it was made). It "
                                         "must be one made for this capture with its print-trial pieces: make the shoe "
                                         "with them, print those, and record here what they showed")
                    try:
                        found = footwear_fit.checked(findings, shoe["pieces"])
                    except ValueError as e:
                        raise BadRequest(str(e)) from None
                    kept = footwear_fit.record(found["answers"], found["note"], shoe, now_iso())
                    meta["clog_fit"] = [*(meta.get("clog_fit") or []), kept][-footwear_fit.KEPT:]
                    if "clog_fit_stop" not in meta and footwear_fit.hurt_in([kept]):
                        # kept apart from the records (only the newest are kept), and never taken away here
                        meta["clog_fit_stop"] = footwear_fit.hurt_in([kept])
                    write_json(d / "capture.json", meta)
                return self.send_json(shown(meta))
            raise FileNotFoundError

        def footwear_api(self, method: str, rest: list[str]):
            """What a clog can be set to, and a description of a shoe read into those settings
            (footwear_choices.py). Read by Claude only where this studio was started with --describe-with-claude;
            ``described_by`` tells the page which, so it can say where the words go before they are sent."""
            from . import footwear_choices

            if rest == ["options"] and method == "GET":
                return self.send_json(dict(footwear_choices.options(),
                                           described_by="claude" if describe_with_claude else "keywords"))
            if rest == ["describe"] and method == "POST":
                try:
                    return self.send_json(footwear_choices.read(self.json_body().get("text"),
                                                                with_claude=describe_with_claude))
                except ValueError as e:  # nothing written, or too long
                    raise BadRequest(str(e)) from None
            raise FileNotFoundError

        def status(self) -> dict:
            """How this studio is doing, for its Status page: which code it runs, since when, its disk, what it
            holds, and which of its options are on. Never a key or a password: only whether one is set."""
            import platform
            import sys
            import time

            from .recon import foot_prep

            host, port = self.server.server_address[:2]
            try:
                disk = shutil.disk_usage(data_dir if data_dir.exists() else data_dir.parent)
                disk = dict(free_bytes=disk.free, total_bytes=disk.total, low=disk.free < MIN_FREE_BYTES * 2)
            except OSError as e:
                disk = dict(error=str(e))
            captures = list_captures(captures_dir)
            insoles = [c for c in captures if c.get("insole") is not None and "error" not in c["insole"]]  # made
            tried = [c for c in captures if "error" in (c.get("insole") or {})]  # no insole: refused or failed
            return dict(
                checkout=checkout_version(ROOT), python=sys.version.split()[0],
                system=f"{platform.system()} {platform.release()}".strip(),
                started=started_at, up_s=round(time.monotonic() - started_clock),
                address=dict(host=host, port=port, https=tls, public=public,
                             phones_can_connect=self.studio_info()["phones_can_connect"],
                             tailscale=self.other_addresses(None) if host in ("0.0.0.0", "::") else []),
                data=dict(folder=str(data_dir), disk=disk,
                          captures=len(captures), sole_scans=sum(1 for c in captures if _checked(c)),
                          # the latest to arrive (the list is newest first): did the scan just sent land?
                          newest_capture=dict(id=captures[0].get("capture_id"), created=captures[0].get("created"))
                          if captures else None,
                          # a capture to scan again (scan_again) is neither out of date nor failed: made again,
                          # its scan makes no insole
                          insoles=len(insoles),
                          insoles_out_of_date=sum(1 for c in insoles if c["insole"].get("stale") and not scan_again(c)),
                          insoles_failed=sum(1 for c in tried if not c["insole"].get("stale") and not scan_again(c)),
                          insoles_to_scan_again=sum(1 for c in insoles if scan_again(c)),
                          # sole scans to scan again with no insole made from them (refused, failed, or none
                          # tried), counted apart from the insoles; and refused scans prepared another way since,
                          # to make the insole again (REFUSED_PREPARED_SINCE)
                          scans_to_take_again=sum(1 for c in captures if scan_again(c)
                                                  and (c.get("insole") is None or "error" in c["insole"])),
                          scans_to_make_again=sum(1 for c in tried if c["insole"].get("stale") and not scan_again(c)),
                          shoes_saved=len(shoes_mod.listed(shoes_dir)),
                          submissions=len(list_submissions(submissions_dir))),
                claude=dict(check_scans=second_look is not None, describe_shoes=describe_with_claude,
                            api_key_set=bool(os.environ.get("ANTHROPIC_API_KEY"))),
                # the one 3-D model built at a time (a second waits for it): which, so a slow page is explained
                working=dict(model_being_built=model_being_built()),
                app=app_seen.view(),
                recent_errors=errors_newest_first(),
                search_engines="allowed" if allow_indexing else "kept out (noindex)",
                sole_scan_preparation=foot_prep.prep_version("sole_up"),
            )

        def studio_info(self) -> dict:
            host, port = self.server.server_address[:2]
            scheme = "https" if tls else "http"
            reachable = host not in ("127.0.0.1", "localhost", "::1")
            ip = lan_ip() if host in ("0.0.0.0", "::") else host
            return dict(
                scan_url=f"{scheme}://{ip}:{port}/" if reachable and ip else None,
                https=tls,
                phones_can_connect=reachable and tls,
            )

        # -- customer submissions ------------------------------------------
        def submission(self, sid: str) -> tuple[Path, dict]:
            if not ID_RE.match(sid):
                raise BadRequest("bad submission id")
            d = submissions_dir / sid
            if not (d / "submission.json").exists():
                raise FileNotFoundError
            return d, read_json(d / "submission.json")

        def require_token(self, meta: dict):
            token = self.headers.get("X-Upload-Token", "")
            expected = meta.get("upload_token")
            if not expected or not same_secret(token, expected):
                raise Forbidden("upload closed or invalid upload token")

        def require_rescan_scan(self, meta: dict, key: str):
            """While a rescan is open its link may only redo the scans asked for again: the others were checked
            and are kept as they are."""
            rescan = meta.get("rescan")
            if rescan and key not in rescan.get("scans", []):
                raise Forbidden("this link is for the scans asked for again only")

        def api_submissions(self, method: str, p: list[str]):
            if not p:
                if method == "POST":
                    info = validate_submission(self.json_body())
                    if not limiter.allow(self.client_id()):
                        return self.send_json({"error": "too many new scans from here; try again later"},
                                              HTTPStatus.TOO_MANY_REQUESTS)
                    submissions_dir.mkdir(parents=True, exist_ok=True)
                    sid = new_id("sub-", submissions_dir)
                    (submissions_dir / sid).mkdir()
                    token = secrets.token_urlsafe(24)
                    meta = dict(
                        id=sid, created=now_iso(), status="uploading",
                        history=[dict(at=now_iso(), status="uploading", note="submission started")],
                        acknowledged_at=now_iso(), upload_token=token,
                        scans={p["key"]: dict(foot=p["foot"], condition=p["condition"], label=p["label"], status="pending")
                               for p in info["plan"]},
                        **info,
                    )
                    write_json(submissions_dir / sid / "submission.json", meta)
                    return self.send_json({"id": sid, "upload_token": token, "plan": info["plan"], "flags": info["flags"]},
                                          HTTPStatus.CREATED)
                if method == "GET":
                    self.require_local()
                    return self.send_json(list_submissions(submissions_dir))
                raise FileNotFoundError

            self.submission(p[0])  # a bad id, or no such submission: answered before anything is read
            rest = p[1:]
            if changes_submission(method, rest):
                # submission.json is read, changed and written again: one such request per submission at a time,
                # or a slow one would write back what it read before another (a send closing uploads, the
                # other scan finished) and undo it. Its body is read first, so a slow upload holds no one up.
                if method != "DELETE" and int(self.headers.get("Content-Length") or 0):
                    self.json_body()
                with capture_lock(f"submission:{p[0]}"):
                    d, meta = self.submission(p[0])  # read again inside the lock
                    return self.submission_request(method, d, meta, rest)
            d, meta = self.submission(p[0])
            return self.submission_request(method, d, meta, rest)

        def submission_request(self, method: str, d: Path, meta: dict, rest: list[str]):
            """One submission's routes (api_submissions has checked its id and taken its lock where needed)."""

            if rest == [] and method == "GET":
                self.require_local()
                return self.send_json(public_meta(meta))

            if rest == [] and method == "DELETE":
                # Privacy: the person can ask for their photos to be removed.
                self.require_local()
                shutil.rmtree(d)
                return self.send_json({"ok": True, "deleted": meta["id"]})

            if rest == ["rescan"] and method == "POST":
                self.require_local()
                body = self.json_body()
                keys = body.get("scans")
                if not isinstance(keys, list) or not keys or not set(keys) <= set(meta["scans"]):
                    raise BadRequest("scans: choose which of this submission's scans to redo")
                token = secrets.token_urlsafe(24)
                stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                for key in keys:
                    # Keep the old photos for comparison rather than deleting them.
                    if (d / key).exists():
                        (d / "_previous").mkdir(exist_ok=True)
                        (d / key).rename(set_aside_name(d / "_previous", f"{key}-{stamp}"))
                    ident = {k: meta["scans"][key][k] for k in ("foot", "condition", "label")}
                    meta["scans"][key] = dict(**ident, status="pending", rescan_requested=now_iso())
                note = str(body.get("note", "")).strip()[:500]
                meta.update(status="needs_rescan", upload_token=token,
                            rescan=dict(scans=keys, note=note, requested_at=now_iso()))
                meta["history"].append(dict(at=now_iso(), status="needs_rescan",
                                            note=f"rescan requested: {', '.join(keys)}" + (f" · {note}" if note else "")))
                write_json(d / "submission.json", meta)
                return self.send_json({"ok": True, "path": f"/?rescan={meta['id']}&t={token}", "scans": keys})

            if rest == ["rescan"] and method == "GET":
                # The person following a rescan link: only what they need to redo it.
                self.require_token(meta)
                if not meta.get("rescan"):
                    raise FileNotFoundError
                plan = [dict(key=k, **{f: meta["scans"][k][f] for f in ("foot", "condition", "label")},
                             why="We need new photos for this one.") for k in meta["rescan"]["scans"]]
                return self.send_json(dict(name=meta["name"], note=meta["rescan"]["note"], plan=plan))

            if rest == ["status"] and method == "POST":
                self.require_local()
                body = self.json_body()
                status = body.get("status")
                if status not in OPERATOR_STATUSES:
                    raise BadRequest(f"status must be one of {sorted(OPERATOR_STATUSES)}")
                meta["status"] = status
                meta["history"].append(dict(at=now_iso(), status=status, note=str(body.get("note", ""))[:1000]))
                write_json(d / "submission.json", meta)
                return self.send_json(public_meta(meta))

            if rest == ["submit"] and method == "POST":
                self.require_token(meta)
                incomplete = [f for f, s in meta["scans"].items() if s.get("status") != "complete"]
                if incomplete:
                    raise BadRequest(f"scan not finished for: {', '.join(incomplete)}")
                note = "sent by customer"
                if meta.get("rescan"):
                    # The mat may have been reprinted since: check it again.
                    body = self.json_body() if int(self.headers.get("Content-Length") or 0) else {}
                    done = dict(meta.pop("rescan"), mat_check=validate_mat_check(body), sent=now_iso())
                    meta.setdefault("rescans", []).append(done)
                    note = f"rescan sent: {', '.join(done['scans'])}"
                meta.update(status="received", submitted=now_iso(), upload_token=None)
                meta["history"].append(dict(at=now_iso(), status="received", note=note))
                write_json(d / "submission.json", meta)
                return self.send_json({"ok": True})

            if len(rest) >= 3 and rest[0] == "scans":
                key = rest[1]
                if key not in meta["scans"]:
                    raise FileNotFoundError
                scan_dir = d / key
                ident = {k: meta["scans"][key][k] for k in ("foot", "condition", "label")}
                if rest[2] == "start" and len(rest) == 3 and method == "POST":
                    self.require_token(meta)
                    self.require_rescan_scan(meta, key)
                    shutil.rmtree(scan_dir, ignore_errors=True)
                    scan_dir.mkdir()
                    meta["scans"][key] = dict(**ident, status="scanning", started=now_iso())
                    write_json(d / "submission.json", meta)
                    return self.send_json({"ok": True})
                if rest[2] == "frames" and len(rest) == 4:
                    if method == "PUT":
                        def still_open(meta=meta):
                            self.require_token(meta)
                            self.require_rescan_scan(meta, key)
                            if meta["scans"][key].get("status") != "scanning":
                                raise BadRequest("this scan is finished: start it again to send new photos")

                        def still_open_now():
                            # read again: the scan may have been finished or sent, or the link closed, while
                            # this photo was arriving
                            still_open(self.submission(d.name)[1])

                        still_open()
                        if not scan_dir.is_dir():
                            raise BadRequest("call start before uploading frames")
                        n = int(rest[3])
                        if self.save_jpeg(scan_dir / f"frame_{n:04d}.jpg", n, quota=d, recheck=still_open_now):
                            self.send_json({"ok": True})
                        return None
                    if method == "GET" and rest[3].endswith(".jpg"):
                        self.require_local()
                        f = scan_dir / f"frame_{int(rest[3][:-4]):04d}.jpg"
                        if not f.is_file():
                            raise FileNotFoundError
                        return self.send_file(f, "image/jpeg")
                if rest[2] in ("picks", "viewer.bin"):
                    self.require_local()
                    scan = meta["scans"][key]
                    return self.picks_api(method, scan_dir, rest[2:], dict(
                        foot=scan["foot"], condition=scan["condition"], session=meta["id"],
                        capture_id=f"{meta['id']}-{key}", load_kg=scan.get("load_kg")))
                if rest[2] == "recon":
                    self.require_local()
                    scan = meta["scans"][key]
                    if rest[3:] == [] and method == "POST":
                        if scan.get("status") != "complete":
                            raise BadRequest("this scan isn't finished")
                        # What the reconstruction needs to know, next to the photos.
                        write_json(scan_dir / "capture.json", dict(
                            capture_id=f"{meta['id']}/{key}", foot=scan["foot"], condition=scan["condition"],
                            mat_paper=(scan.get("summary") or {}).get("mat_paper"),
                            frames=[{"file": f} for f in scan.get("frame_files", [])]))
                    return self.recon_api(method, scan_dir, rest[3:], calibration_object=False)
                if rest[2] == "complete" and len(rest) == 3 and method == "POST":
                    self.require_token(meta)
                    self.require_rescan_scan(meta, key)
                    body = self.json_body()
                    frames = body.get("frames", [])
                    if not isinstance(frames, list) or len(frames) > MAX_FRAMES:
                        raise BadRequest("frames must be a list")
                    files = sorted(x.name for x in scan_dir.glob("frame_*.jpg"))
                    if not files:
                        raise BadRequest("no frames uploaded")
                    meta["scans"][key] = dict(
                        **ident, status="complete", completed=now_iso(), frame_files=files, frames=frames,
                        summary=clean_summary(body.get("summary")), load_kg=parse_load(body.get("load_kg")),
                    )
                    write_json(d / "submission.json", meta)
                    return self.send_json({"ok": True, "frames_on_disk": len(files)})
            raise FileNotFoundError

        # -- 3D models (Phase 2, operator only) ----------------------------
        def recon_api(self, method: str, folder: Path, rest: list[str], calibration_object: bool):
            """rest is what follows .../recon: [] or [file name]."""
            if rest == [] and method == "GET":
                return self.send_json(recon_jobs.summary(folder, runner))
            if rest == [] and method == "POST":
                if not any(folder.glob("frame_*.jpg")):
                    raise BadRequest("this capture has no photos to build a model from")
                try:
                    runner.start(folder, calibration_object)
                except recon_jobs.Busy as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.CONFLICT)
                return self.send_json(recon_jobs.summary(folder, runner), HTTPStatus.ACCEPTED)
            if len(rest) == 1 and method == "GET" and rest[0] in recon_jobs.RECON_FILES:
                f = folder / "recon" / rest[0]
                if not f.is_file():
                    raise FileNotFoundError
                download = f"{folder.name}-{rest[0]}"
                return self.send_file(f, recon_jobs.RECON_FILES[rest[0]],
                                      headers={"Content-Disposition": f'attachment; filename="{download}"'})
            raise FileNotFoundError

        # -- landmarks (Phase 3, operator only) -----------------------------
        def picks_api(self, method: str, folder: Path, rest: list[str], ident: dict):
            from . import landmarks as lm_mod

            if ident.get("foot") not in FEET:
                raise BadRequest("landmarks are for foot scans")
            if rest == ["viewer.bin"] and method == "GET":
                f = lm_mod.viewer_path(folder)
                if f is None:
                    raise FileNotFoundError
                return self.send_file(f, "application/octet-stream")
            if rest == ["picks"] and method == "GET":
                mat = lm_mod.in_mat_frame(folder)
                frame = None
                if (folder / "recon" / "plantar.json").exists():  # the reconstruction's provisional foot frame
                    frame = read_json(folder / "recon" / "plantar.json").get("frame")
                return self.send_json(dict(
                    foot=ident["foot"], condition=ident["condition"], in_mat_frame=mat, provisional_frame=frame,
                    has_model=lm_mod.viewer_path(folder) is not None,
                    # the model's fingerprint: saves send it back, so clicks on a model
                    # that was rebuilt meanwhile are refused instead of mislabelled
                    mesh_sha256=lm_mod.sha256(lm_mod.mesh_path(folder)) if lm_mod.mesh_path(folder) else None,
                    spec=lm_mod.spec(ident["condition"], mat), picks=lm_mod.list_picks(folder)))
            if len(rest) == 2 and rest[0] == "picks" and rest[1].isdigit():
                n = int(rest[1])
                if method == "PUT":
                    try:
                        return self.send_json(lm_mod.save_pick(folder, n, self.json_body(), ident))
                    except lm_mod.LandmarkError as e:
                        raise BadRequest(str(e)) from None
                if method == "DELETE":
                    (folder / "landmarks" / f"pick-{n}.json").unlink(missing_ok=True)
                    return self.send_json({"ok": True})
            raise FileNotFoundError

        def measurements_csv(self):
            import csv
            import io

            from . import landmarks as lm_mod
            from .cli import FIELDS

            folders = sorted(f.parent for f in captures_dir.glob("*/capture.json")) if captures_dir.exists() else []
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(lm_mod.export_rows(folders))
            data = buf.getvalue().encode()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="scan_measurements.csv"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        # -- research captures (operator only) -----------------------------
        def api_captures(self, method: str, p: list[str]):
            if not p and method == "GET":
                return self.send_json(list_captures(captures_dir))
            if not p and method == "POST":
                setup = validate_setup(self.json_body())
                captures_dir.mkdir(parents=True, exist_ok=True)
                tag = setup["foot"][0].upper() if setup["foot"] else "X"
                cid = new_id(f"{setup['session']}_{setup['condition']}_{tag}_", captures_dir)
                (captures_dir / cid).mkdir()
                write_json(captures_dir / cid / "capture.json",
                           dict(capture_id=cid, created=now_iso(), status="uploading", frames=[], **setup))
                return self.send_json({"id": cid}, HTTPStatus.CREATED)
            if not p or not ID_RE.match(p[0]):
                raise BadRequest("bad capture id")
            d = captures_dir / p[0]
            if not (d / "capture.json").exists():
                raise FileNotFoundError
            if p[1:] == [] and method == "GET":  # one capture, as the library lists it
                return self.send_json(listed_capture(d, read_json(d / "capture.json")))
            if len(p) == 3 and p[1] == "frames":
                if method == "PUT":
                    n = int(p[2])
                    if self.save_jpeg(d / f"frame_{n:04d}.jpg", n):
                        self.send_json({"ok": True})
                    return None
                if method == "GET" and p[2].endswith(".jpg"):
                    f = d / f"frame_{int(p[2][:-4]):04d}.jpg"
                    if not f.is_file():
                        raise FileNotFoundError
                    return self.send_file(f, "image/jpeg")
            if p[1:2] in (["picks"], ["viewer.bin"]):
                meta = read_json(d / "capture.json")
                return self.picks_api(method, d, p[1:], dict(
                    foot=meta.get("foot"), condition=meta.get("condition"), session=meta.get("session"),
                    capture_id=meta.get("capture_id", p[0]), load_kg=meta.get("load_kg")))
            if p[1:2] == ["recon"]:
                meta = read_json(d / "capture.json")
                return self.recon_api(method, d, p[2:], meta.get("condition") == "calibration")
            if p[1:] == ["calipers"] and method == "PUT":
                calipers = recon_jobs.validate_calipers(self.json_body())
                write_json(d / "calipers.json", calipers)
                # A built model only needs its comparison redone, not a rebuild.
                updating = False
                meta = read_json(d / "capture.json")
                if meta.get("condition") == "calibration" and meta.get("method") == "imported_mesh" and meta.get("mesh"):
                    # An imported model: re-scoring takes seconds, so do it now. Under the capture's lock: the
                    # model can't be replaced meanwhile, and nothing else written to capture.json is lost.
                    with capture_lock(d.name):
                        meta = read_json(d / "capture.json")
                        meta["accuracy"] = score_imported(d, (meta.get("mesh") or {}).get("up", "y"))
                        write_json(d / "capture.json", meta)
                    return self.send_json({"ok": True, "calipers": calipers, "updating": False,
                                           "accuracy": meta["accuracy"]})
                built = recon_jobs.summary(d, runner).get("state") == "done"
                if meta.get("condition") == "calibration" and built and (d / "recon" / "mesh.ply").exists():
                    try:
                        runner.start(d, calibration_object=True, accuracy_only=True)
                        updating = True
                    except recon_jobs.Busy:
                        pass
                return self.send_json({"ok": True, "calipers": calipers, "updating": updating})
            if p[1:] == ["mesh"] and method == "PUT":
                ext = (query_param(self.path, "ext") or "").lower()
                if ext not in MESH_TYPES:
                    raise BadRequest(f"3D file must be one of {sorted(MESH_TYPES)} (export from your scanning app)")
                up = (query_param(self.path, "up") or "y").lower()
                if up not in UP_AXES:
                    raise BadRequest(f"up must be one of {sorted(UP_AXES)}")
                body = self.read_body(MAX_MESH_BYTES)
                # one model change (or insole build) per capture at a time
                with capture_lock(d.name):
                    # The new model is read and checked in a folder of its own, and moved in only once it's
                    # kept: a bad or refused replacement never touches the model that was there, or what was
                    # made from it, whatever goes wrong on the way.
                    for old in d.glob(".upload-*"):  # left by a request that died midway (none runs now)
                        shutil.rmtree(old, ignore_errors=True)
                    shutil.rmtree(d / ".before-upload", ignore_errors=True)  # the same, from an earlier version
                    staged = d / f".upload-{secrets.token_hex(4)}"
                    staged.mkdir()
                    try:
                        raw = staged / f"original.{ext}"
                        raw.write_bytes(body)
                        try:
                            stats = import_mesh(raw, staged / "mesh.ply")
                        except Exception as e:  # noqa: BLE001 - any parse failure is the file's fault
                            raise BadRequest(f"couldn't read that 3D file: {e}") from None
                        stats["up"] = up
                        meta = read_json(d / "capture.json")
                        meta.update(status="complete", mesh=stats, frame_files=[])
                        # A sole scan missing its toes or heel is refused here, whoever sends it (the phone,
                        # Import 3D): the answer says what to scan again. A capture made just for this
                        # upload (nothing in it but its capture.json) is removed; any other keeps what it had.
                        check = check_completeness(captures_dir, staged, meta, second_look=second_look)
                        if check and check.get("problems"):
                            if not [f for f in d.iterdir()
                                    if f.name != "capture.json" and f != staged
                                    and not atomic.is_temporary(f, left_behind=True)]:
                                shutil.rmtree(d, ignore_errors=True)
                            raise IncompleteScan(check["problems"], by_claude="second_look" in check)
                        new = {f.name for f in staged.iterdir()}
                        for f in staged.iterdir():  # kept: the new model takes the old one's place
                            atomic.replace(f, d / f.name)  # while a download reads the old one, on Windows
                        for f in d.iterdir():
                            if f.is_file() and is_model_file(f.name) and f.name not in new:
                                f.unlink()  # e.g. original.obj, replaced by an original.usdz
                    finally:
                        shutil.rmtree(staged, ignore_errors=True)
                    # re-read: calipers or frames may have been saved meanwhile (they don't take the lock)
                    meta = read_json(d / "capture.json")
                    meta.update(status="complete", mesh=stats, frame_files=[])
                    if check:
                        meta["completeness"] = check
                    # an insole made from the old model no longer matches: remove it
                    meta.pop("insole", None)
                    shutil.rmtree(d / "insole", ignore_errors=True)
                    meta.pop("clog", None)  # and the shoe whose footbed was that model's
                    shutil.rmtree(d / "clog", ignore_errors=True)
                    # The calibration object made by another app (e.g. the iPhone
                    # test app): score it now, against the object's true shape.
                    if meta.get("condition") == "calibration":
                        meta["accuracy"] = score_imported(d, up)
                    write_json(d / "capture.json", meta)
                    return self.send_json({"ok": True, "mesh": stats, "accuracy": meta.get("accuracy"),
                                           "second_look": (check or {}).get("second_look")})
            if p[1:] == ["notes"] and method == "PUT":
                # a capture's notes changed afterwards (the iPhone app's say only how it scanned): words only,
                # nothing about the scan or its insole changes. Under the capture's lock, so a model or insole being
                # written at the same time can't put the old notes back.
                notes = self.json_body().get("notes")
                if not isinstance(notes, str):
                    raise BadRequest("notes must be text")
                if len(notes) > MAX_NOTES_CHARS:
                    raise BadRequest(f"notes can be at most {MAX_NOTES_CHARS} characters")
                with capture_lock(d.name):
                    meta = read_json(d / "capture.json")
                    meta["notes"] = notes.strip()
                    write_json(d / "capture.json", meta)
                return self.send_json({"ok": True, "notes": meta["notes"]})
            if p[1:] == ["person"] and method == "PUT":
                # whose foot it is, put right afterwards (blank: the owner's). Only which scans it's compared with
                # changes; a scan kept already isn't checked again, and its insole stays as made
                person = parse_person(self.json_body().get("person"))
                with capture_lock(d.name):
                    meta = read_json(d / "capture.json")
                    if person:
                        meta["person"] = person
                    else:
                        meta.pop("person", None)
                    write_json(d / "capture.json", meta)
                return self.send_json({"ok": True, "person": person})
            if p[1:] == ["mesh.ply"] and method == "GET":
                # an imported model (the iPhone app's, or a file imported) as the studio keeps it: scaled to mm,
                # otherwise as it arrived (its own axes: Y up for the iPhone app's), to open in MeshLab or keep
                meta = read_json(d / "capture.json")
                if meta.get("method") != "imported_mesh" or not (d / "mesh.ply").is_file():
                    raise FileNotFoundError
                # its own type, so it goes as it is: gzipping a model of up to 150 MB would hold up the download
                # and push the pages' files out of the compressed-file memory
                return self.send_file(d / "mesh.ply", "application/x-ply", headers={
                    "Content-Disposition": f'attachment; filename="{p[0]}.ply"'})
            if p[1:] == ["thumb.png"] and method == "GET":
                # a picture of the model from above, for the library (thumbnails.py): drawn once per model version
                from . import thumbnails

                meta = read_json(d / "capture.json")
                model = insole_source(d, meta)
                if model is None:
                    raise FileNotFoundError
                # an imported model is as the app sent it (meta's up axis); footscan's own is on the mat, Z up
                up = (meta.get("mesh") or {}).get("up", "y") if model == d / "mesh.ply" else "z"
                try:
                    pic = thumbnails.thumbnail(d, model, up)
                except (FileNotFoundError, PermissionError):
                    raise
                except thumbnails.CantDraw as e:  # tried within the last hour, or just now: the page shows its box
                    return self.send_json({"error": f"couldn't draw this model ({e})"}, HTTPStatus.UNPROCESSABLE_ENTITY)
                except Exception as e:  # noqa: BLE001 - a model that can't be drawn: the page shows its box
                    return self.send_json({"error": f"couldn't draw this model ({type(e).__name__})"},
                                          HTTPStatus.UNPROCESSABLE_ENTITY)
                return self.send_file(pic, "image/png")
            if p[1:] == ["accuracy"] and method == "GET":
                f = d / "accuracy.json"
                if not f.is_file():
                    raise FileNotFoundError
                return self.send_file(f, "application/json")
            if p[1:2] == ["insole"]:
                return self.insole_api(method, d, p[2:])
            if p[1:2] == ["clog"]:
                return self.clog_api(method, d, p[2:])
            if p[1:] == ["complete"] and method == "POST":
                body = self.json_body()
                frames = body.get("frames", [])
                if not isinstance(frames, list) or len(frames) > MAX_FRAMES:
                    raise BadRequest("frames must be a list")
                with capture_lock(d.name):  # read, change, write: nothing written meanwhile is lost
                    meta = read_json(d / "capture.json")
                    files = sorted(x.name for x in d.glob("frame_*.jpg"))
                    meta.update(status="complete", frames=frames, frame_files=files,
                                summary=clean_summary(body.get("summary")))
                    write_json(d / "capture.json", meta)
                return self.send_json({"ok": True, "frames_on_disk": len(files)})
            raise FileNotFoundError

        def do_GET(self):
            self.route("GET")

        def do_HEAD(self):
            """A HEAD is a GET answered with its headers only (an uptime checker asks this way, and ``curl -I``):
            the same status, type and length the GET would send, and no body. The answer is made as for the GET,
            with the body's writes dropped (``_HeadersOnly``); the headers still go out (flush_headers)."""
            self._real_wfile, self.wfile = self.wfile, _HeadersOnly(self.wfile)
            try:
                self.route("GET")
            finally:
                self.wfile, self._real_wfile = self._real_wfile, None

        def flush_headers(self):
            real = getattr(self, "_real_wfile", None)
            if real is None:
                return super().flush_headers()
            body_sink, self.wfile = self.wfile, real  # a HEAD: the headers go to the connection itself
            try:
                super().flush_headers()
            finally:
                self.wfile = body_sink

        def do_POST(self):
            self.route("POST")

        def do_PUT(self):
            self.route("PUT")

        def do_DELETE(self):
            self.route("DELETE")

    Handler.tailnet_cached = staticmethod(tailnet_cached)  # serve() prints it at start, and fills the cache
    return Handler


# ---- files: revalidation and compression -----------------------------------------

# Kinds of file worth compressing: text, and the 3-D previews (arrays of floats: a SYNTHETIC curved foot's
# viewer.bin went from 4.65 to 2.34 MB, its insole-preview.bin from 0.86 to 0.31 MB, gzip level 6, 2026-11-25).
# Not JPEG, PNG or 3MF (already compressed), and not a file too small to gain from it.
COMPRESSIBLE_TYPES = ("text/", "application/json", "application/javascript", "image/svg+xml", "model/stl",
                      "application/octet-stream")
GZIP_MIN_BYTES = 1024
GZIP_MAX_BYTES = 64 * 1024 * 1024  # a bigger file (a 150 MB model download) goes as it is: not worth the wait
# Compressed files kept in memory, so a 3-D preview opened again isn't compressed again: up to this much in all.
GZIP_CACHE_BYTES = 96 * 1024 * 1024
_gzip_cache: dict[tuple, bytes] = {}
_gzip_cache_lock = threading.Lock()


class _HeadersOnly:
    """Where a HEAD answer's body goes: nowhere. Flushing still flushes the connection (the headers)."""

    def __init__(self, real):
        self._real = real

    def write(self, data) -> int:
        return len(data)

    def flush(self):
        self._real.flush()


def compressible(ctype: str, size: int) -> bool:
    return GZIP_MIN_BYTES <= size <= GZIP_MAX_BYTES and ctype.startswith(COMPRESSIBLE_TYPES)


def accepts_gzip(accept_encoding: str) -> bool:
    """Does the browser take gzip? (Accept-Encoding: "gzip, deflate, br" does; "gzip;q=0" refuses it; "*" takes
    anything not refused by name.) Each coding's q is read from every entry, the named one before "*"."""
    q = {}
    for part in accept_encoding.split(","):
        name, *params = [x.strip() for x in part.split(";")]
        weight = 1.0
        for prm in params:
            k, _, v = prm.partition("=")
            if k.strip().lower() == "q":
                try:
                    weight = float(v)
                except ValueError:
                    weight = 0.0
        if name:
            q[name.lower()] = max(q.get(name.lower(), 0.0), weight) if name.lower() in q else weight
    for name in ("gzip", "x-gzip"):
        if name in q:
            return q[name] > 0
    return q.get("*", 0.0) > 0


def etag_matches(if_none_match: str, tag: str) -> bool:
    """If-None-Match names this version of the file (or "*"). Weak tags (W/"...") count: the comparison is weak."""
    want = tag.removeprefix("W/")
    return any(t.strip() == "*" or t.strip().removeprefix("W/") == want for t in if_none_match.split(",") if t.strip())


def gzipped(path: Path, st: os.stat_result, data: bytes) -> bytes:
    """``data`` (the file at ``path`` as ``st`` describes it) gzip-compressed, from memory if done before."""
    import gzip

    key = (str(path), st.st_size, st.st_mtime_ns)
    with _gzip_cache_lock:
        if (hit := _gzip_cache.get(key)) is not None:
            return hit
    out = gzip.compress(data, compresslevel=6, mtime=0)
    with _gzip_cache_lock:
        for old in [k for k in _gzip_cache if k[0] == key[0]]:  # an older version of the same file
            del _gzip_cache[old]
        while _gzip_cache and sum(map(len, _gzip_cache.values())) + len(out) > GZIP_CACHE_BYTES:
            del _gzip_cache[next(iter(_gzip_cache))]  # the oldest first
        if len(out) <= GZIP_CACHE_BYTES:
            _gzip_cache[key] = out
    return out


def checkout_version(root: Path) -> dict | None:
    """Which commit of footscan this checkout is on, read from its .git folder (no git program needed, so it
    works for the Windows service too): {"commit": short hash, "branch": name or None}, or None when this isn't
    a git checkout or it can't be read."""
    git = Path(root) / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        branch, commit = None, head
        if head.startswith("ref: "):
            ref = head[5:].strip()
            branch = ref.removeprefix("refs/heads/")
            if (git / ref).is_file():
                commit = (git / ref).read_text(encoding="utf-8").strip()
            else:  # packed by git gc: "<sha> <ref>" lines in packed-refs
                packed = (git / "packed-refs").read_text(encoding="utf-8") if (git / "packed-refs").is_file() else ""
                commit = next((line.split()[0] for line in packed.splitlines()
                               if line.endswith(" " + ref) and not line.startswith("#")), "")
    except (OSError, UnicodeDecodeError):
        return None
    if not re.fullmatch(r"[0-9a-f]{40}([0-9a-f]{24})?", commit):
        return None
    return dict(commit=commit[:7], branch=branch)


def query_param(path: str, name: str) -> str | None:
    from urllib.parse import parse_qs, urlsplit

    return (parse_qs(urlsplit(path).query).get(name) or [None])[0]


def is_model_file(name: str) -> bool:
    """A file an imported model's upload writes (import_mesh): the file as sent, its PLY, the viewer's copy."""
    return name in ("mesh.ply", "viewer.bin") or name.startswith("original.")


def import_mesh(src: Path, dst: Path) -> dict:
    """Load a 3D scan exported from a phone app and save it as PLY in millimetres.

    LiDAR apps (Polycam, Scaniverse, 3d Scanner App) export in metres; other
    tools use millimetres. A foot is roughly 0.2-0.35 m long, so the largest
    dimension tells the units apart unambiguously.
    """
    from .recon import viewer_data
    from .recon.imported import load_geometry, to_millimetres

    mesh, units, factor = to_millimetres(load_geometry(src))
    mesh.export(dst)
    viewer_data.write(mesh, dst.parent / "viewer.bin")
    ext = [round(float(v), 1) for v in sorted(mesh.extents, reverse=True)]
    return dict(
        source_file=src.name, vertices=int(len(mesh.vertices)), faces=int(len(mesh.faces)),
        units_detected=units, scale_to_mm=factor, extents_mm=ext, watertight=bool(mesh.is_watertight),
        file="mesh.ply",
    )


UP_AXES = ("y", "z")
INSOLE_FILES = {"insole.3mf": "model/3mf", "insole.stl": "model/stl",
                "summary.html": "text/html; charset=utf-8", "print-notes.txt": "text/plain; charset=utf-8",
                "insole.json": "application/json",
                "insole-preview.bin": "application/octet-stream", "insole-preview-sole.bin": "application/octet-stream"}


def insole_download_name(capture: Path, out: Path, name: str) -> str:
    """The name a downloaded insole file is saved under: the capture's, and for the printable files (3MF, STL)
    the foot and the insole's length too, as its report gives them ("<capture>-insole-right-261mm.3mf"), so a
    left and right pair can't be mixed up in the Downloads folder. The length is the insole's own, along its long
    axis (a slicer's box differs when the insole is turned on the bed to fit). Without a readable report it is
    "<capture>-<file>", as before."""
    stem, _, ext = name.rpartition(".")
    if stem == "insole" and ext in ("3mf", "stl"):
        try:
            report = read_json(out / "insole.json")
            foot = {"left": "left", "right": "right"}[report["foot"]]
            return f"{capture.name}-insole-{foot}-{round(float(report['length_mm']))}mm.{ext}"
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            pass
    return f"{capture.name}-{name}"


def insole_source(folder: Path, meta: dict) -> Path | None:
    """The model an insole is made from: the imported model, else footscan's reconstruction."""
    if meta.get("method") == "imported_mesh" and (folder / "mesh.ply").is_file():
        return folder / "mesh.ply"
    if (folder / "recon" / "mesh.ply").is_file():
        return folder / "recon" / "mesh.ply"
    return None


def source_stamp(path: Path | None) -> str | None:
    """Cheap fingerprint of a model file (size and modification time): changes when it's replaced or rebuilt.
    The same fingerprint saved shoes use (filestamp.py), so both go stale by one rule."""
    return file_stamp(path)


def shoes_dir_of(captures_dir: Path) -> Path:
    """The saved shoes' folder of a studio whose captures are in ``captures_dir``: both are in its data folder."""
    return Path(captures_dir).parent / "shoes"


def _shoe_changed(folder: Path, ins: dict) -> bool:
    """Was the shoe's-insole capture (or saved shoe) an insole was fitted to replaced, rebuilt or deleted since?"""
    shoe = ins.get("shoe")
    if not shoe:
        return False
    if shoe.get("saved"):  # a saved shoe: <data>/shoes/<id>.json, beside <data>/captures (make_handler's layout)
        try:
            return shoes_mod.stamp(shoes_dir_of(folder.parent), shoe["saved"]) != shoe.get("source")
        except shoes_mod.ShoeLibraryError:  # not a saved shoe's id (a hand-edited capture.json): it can't match
            return True
    sf = folder.parent / shoe["capture"]
    if not (sf / "capture.json").is_file():
        return True
    return source_stamp(insole_source(sf, read_json(sf / "capture.json"))) != shoe.get("source")


def _old_default_outline(ins: dict) -> bool:
    """Was this insole cut to the foot's own outline by default (or lengthened at the front for a shoe's length),
    before the generic insole outline (insole.generic_outline) became the default? Those can come out long and
    thin, the scan's size and shape; one made since says which shape it got (outline_shape). An insole cut to a
    shoe, or to the foot's own outline because that was chosen (no length), still matches."""
    if ins.get("outline_shape") or ins.get("shoe"):
        return False
    return not (ins.get("outline") == "foot" and ins.get("shoe_length_mm") is None)


def _old_arch_wall(ins: dict) -> bool:
    """Was this designed insole made with the arch wall (seen from the top, a bump past its outline on the arch
    side), or before whether it had one was recorded? The wall was on by default from 4 Dec to 23 Dec 2026; since
    then the studio's insoles keep the plain outline (InsoleParams.arch_wall, the owner's choice), so one made with
    it is out of date. An insole with another top is stale for that instead ("surface")."""
    return ins.get("surface") == STUDIO_SURFACE and ins.get("arch_wall", True) is not False


STUDIO_SURFACE = "designed"   # how the studio's insoles shape their top (insole.SURFACES)
STUDIO_BUILD = "standard"     # and how they're built (insole.BUILDS): a printed shell under a soft top cover


def insole_mod_builds() -> tuple:
    from . import insole

    return tuple(insole.BUILDS)


def _prepared_another_way(meta: dict, ins: dict) -> bool:
    """Was this sole scan's insole made by a preparation that has changed since (foot_prep.prep_version(kind))?
    Made before 29 Oct 2026, its toes, if they hung up, weren't laid flat, and its outline can be short."""
    from .recon import completeness, foot_prep

    return (meta.get("method") == "imported_mesh" and meta.get("scan_kind") in completeness.CHECKED_KINDS
            and ins.get("prep") != foot_prep.prep_version(meta.get("scan_kind")))


# Why an insole no longer matches what it was made from, in the words the studio shows (and a download answers)
# (the studio's card shows them as list_captures' stale_message, so they're written only here)
STALE_MESSAGES = {
    "model": "The 3D model has changed since this insole was made (it was replaced or rebuilt), so it no longer matches.",
    "shoe": "The shoe this insole was cut to has been saved again (or its scan replaced or removed) since, so it no "
            "longer matches.",
    "prep": "The way this kind of scan is prepared has changed since this insole was made.",
    "outline": "This insole was cut to the foot's own outline, from before insoles took a shoe insole's shape by "
               "default; made again, it gets the generic insole outline (or choose the foot's own).",
    "surface": "This insole's top follows the scan's every bump, from before insoles had a smooth designed footbed "
               "(its arch measured from the scan); made again, it gets the designed top.",
    # the headline: rolled_rescan adds what was found and the retake steps, as Make insole's refusal has them
    "arch_wall": "This insole was made before 23 Dec 2026, when its arch support could bulge past the outline on the "
                 "arch side (the arch wall); made again, it keeps the plain outline seen from the top, like a shop "
                 "insole.",
    "rolled": "This insole can't be downloaded: the forefoot was rolled onto one edge in the scan it was made from. "
              "Scan this foot again.",
    # the headline: STANDING_RESCAN adds why and how to scan again (sole_scan_read_as_standing)
    "standing": "This insole can't be downloaded: its capture is marked as a sole scan, but its 3D model is a photo "
                "reconstruction, which was never checked for a forefoot rolled onto one edge. Scan this foot again.",
    None: "This insole can't be downloaded: the last attempt failed, or it no longer matches.",
}
# after a rolled-forefoot insole's "what was found": it was made before Make insole refused such a scan
ROLLED_MADE_BEFORE = "It was made before Make insole refused such a scan; made again, this scan makes no insole."
# The rest of what a card says for "standing" (sole_scan_read_as_standing), in rolled_forefoot_words' parts.
STANDING_RESCAN = dict(
    headline=STALE_MESSAGES["standing"],
    detail="A photo reconstruction is read as a foot standing on the mat, never prepared as a sole scan, so the "
           "studio never looked for a forefoot rolled onto one edge: if it was, the insole has a wedge under the "
           "raised side (posting), which a first fit never has. It was made before Make insole refused such a "
           "capture; made again, it makes no insole.",
    steps=["Scan it standing on the mat with the studio's scan page, or as a sole scan with the iPhone app (which "
           "the studio imports and checks as one)."])
# What a card says when Make insole refused such a capture (make_insole saves refused "standing"): no insole was
# made from it, so it is a scan to take again, never a failed attempt to make again (made again, it is refused again).
STANDING_REFUSED = dict(
    headline="No insole from this capture: it is marked as a sole scan, but its 3D model is a photo reconstruction, "
             "which is never checked for a forefoot rolled onto one edge. Scan this foot again.",
    detail="A photo reconstruction is read as a foot standing on the mat, never prepared as a sole scan, so the "
           "studio can't look for a forefoot rolled onto one edge: if it was, the insole would have a wedge under the "
           "raised side (posting), which a first fit never has.",
    steps=STANDING_RESCAN["steps"])
# a refused scan (rolled) whose kind of scan is prepared another way now: the new preparation may read it level
REFUSED_PREPARED_SINCE = ("Make insole refused this scan: its forefoot read as rolled onto one edge. The way this kind "
                          "of scan is prepared has changed since, so make the insole again to see whether it still is.")


def _roll_in_warning(ins: dict) -> float | None:
    """How much higher one side of the ball sat, from an insole's saved rolled-forefoot warning ("... is 9 mm
    higher ..."), or None."""
    for w in ins.get("warnings") or []:
        m = re.search(r"is (\d+(?:\.\d+)?) mm higher", str(w))
        if str(w).startswith("THE FOREFOOT WAS ROLLED ONTO ONE EDGE") and m:
            return float(m.group(1))
    return None


def rolled_rescan(meta: dict, why: str | None) -> dict | None:
    """What a capture's card says when its sole scan's forefoot was rolled onto one edge, so no insole comes from
    it and that foot is scanned again: {"headline", "detail", "steps"}, or None. Two ways there: Make insole
    refused the scan (its saved record has refused "rolled", make_insole), or an insole was made from it before
    that refusal (``why`` "rolled", insole_stale_reason). Both lead with scanning again and give the same retake
    steps (foot_prep.rolled_forefoot_words). A refusal whose kind of scan is prepared another way since is not
    one: the new preparation may read the ball level (listed_capture offers Make insole again). An insole from a
    photo reconstruction marked as a sole scan (``why`` "standing") is scanned again too, in its own words
    (STANDING_RESCAN): it was never checked for a rolled forefoot, and made again it makes no insole. So is such a
    capture Make insole refused (refused "standing", STANDING_REFUSED); listed_capture drops that marker if the
    capture has stopped being one."""
    from .recon import foot_prep

    ins = meta.get("insole") or {}
    if ins.get("refused") == "rolled" and not _prepared_another_way(meta, ins):
        return foot_prep.rolled_forefoot_words(ins.get("roll_mm"))
    if ins.get("refused") == "standing":
        return dict(STANDING_REFUSED)
    if why == "standing":
        return dict(STANDING_RESCAN)
    if why == "rolled":
        words = foot_prep.rolled_forefoot_words(_roll_in_warning(ins))
        return dict(words, headline=STALE_MESSAGES["rolled"], detail=f"{words['detail']} {ROLLED_MADE_BEFORE}")
    return None


def _made_from_a_rolled_forefoot(ins: dict) -> bool:
    """Was this insole made from a sole scan whose forefoot was rolled onto one edge, before Make insole refused one
    (foot_prep.rolled_forefoot_refusal)? Its saved warnings say so: the preparation's plausibility check warned
    about the roll in these words from 28 Oct 2026, before any insole that is current for the preparation now
    (foot_prep.prep_version for the scan's kind) was made. Its fill under the raised side of the ball is a wedge:
    posting."""
    return any(str(w).startswith("THE FOREFOOT WAS ROLLED ONTO ONE EDGE") for w in ins.get("warnings") or [])


def insole_stale_reason(folder: Path, meta: dict) -> str | None:
    """Why this capture's insole is stale: "standing" (a sole scan's capture whose model is a photo reconstruction,
    which Make insole refuses now: sole_scan_read_as_standing), "model" (the foot's model was replaced or rebuilt
    since, or can't be read), "prep" (the way a sole scan is prepared changed), "rolled" (made from a sole scan with a rolled forefoot,
    which Make insole refuses now), "shoe" (the shoe it was cut to, a saved shoe or a shoe's scan, changed or is
    gone), "outline" (cut to the foot's outline by the old default), "surface" (its top isn't the shape the studio
    makes now, STUDIO_SURFACE), "arch_wall" (made with the arch wall, or before that was recorded), or None (it isn't, or there's no successful insole).

    "rolled" says that made again no insole comes from this scan, which holds only while the model and its
    preparation are the ones it was made from: a new model, or a new preparation, may read the ball of the foot
    level. So those two are asked first for it; a rolled insole is stale (and not downloadable) whichever is said."""
    ins = meta.get("insole") or {}
    if not ins or "error" in ins:
        return None
    try:
        if sole_scan_read_as_standing(folder, meta):  # made again from this model, or a rebuilt one: no insole
            return "standing"
        if ins.get("source") != source_stamp(insole_source(folder, meta)):
            return "model"
        if _made_from_a_rolled_forefoot(ins):
            return "prep" if _prepared_another_way(meta, ins) else "rolled"
        if _shoe_changed(folder, ins):
            return "shoe"
        if _prepared_another_way(meta, ins):
            return "prep"
        if _old_default_outline(ins):
            return "outline"
        if ins.get("surface", "scan") != STUDIO_SURFACE:
            return "surface"
        if _old_arch_wall(ins):
            return "arch_wall"
    except (ValueError, OSError):  # what it was made from can't be read (or is mid-rebuild): not current
        return "model"
    return None


def insole_is_stale(folder: Path, meta: dict) -> bool:
    """Was this capture's model (or the shoe's it was fitted to) replaced or rebuilt after its insole was made,
    or the way a sole scan is prepared changed?"""
    return insole_stale_reason(folder, meta) is not None


def insole_unavailable(folder: Path, meta: dict) -> str:
    """Why this capture's insole (one was made or tried) can't be downloaded, in the words its card shows: a
    rolled forefoot's says to scan that foot again (made again, its scan makes no insole); a failed attempt, what
    it said; an out-of-date one, why, and to make it again."""
    from .recon import foot_prep

    ins = listed_capture(folder, meta)["insole"]
    if ins.get("rescan"):
        return foot_prep.rolled_forefoot_said(ins["rescan"])
    if "error" in ins:
        said = str(ins["error"])
        return said[:1].upper() + said[1:]
    return ins.get("stale_message", STALE_MESSAGES[None]) + " Make the insole again."


def insole_downloadable(folder: Path, meta: dict) -> bool:
    """Only an insole from a successful build whose source model is still the current one."""
    ins = meta.get("insole") or {}
    if not ins or "error" in ins:
        return False
    try:
        return source_stamp(insole_source(folder, meta)) is not None and insole_stale_reason(folder, meta) is None
    except (ValueError, OSError):  # what it was made from can't be read (or is mid-rebuild): not current
        return False


def parse_shoe_length(value) -> float | None:
    """The shoe's insole length for Make insole (mm), or None: none given (the generic outline is then sized
    from the foot, the foot's own outline isn't lengthened, and a shoe's outline keeps its own length)."""
    if value in (None, ""):
        return None
    try:
        length = float(value)
    except (TypeError, ValueError):
        raise BadRequest("length_mm must be a number (mm)") from None
    if not SHOE_LENGTH_MM[0] <= length <= SHOE_LENGTH_MM[1]:
        raise BadRequest(f"length_mm must be between {SHOE_LENGTH_MM[0]:.0f} and {SHOE_LENGTH_MM[1]:.0f} mm")
    return length


SHOE_LENGTH_MM = (150.0, 360.0)


def shoe_capture(captures_dir: Path, cid) -> Path:
    """The folder of a shoe's-insole capture (condition shoe_insole, with a 3D model), for Make insole."""
    if not isinstance(cid, str) or not ID_RE.match(cid):
        raise BadRequest("shoe: a capture id")
    folder = captures_dir / cid
    if not (folder / "capture.json").is_file():
        raise BadRequest("shoe: no such capture")
    meta = read_json(folder / "capture.json")
    if meta.get("condition") != "shoe_insole":
        raise BadRequest("shoe: that capture isn't a shoe's insole")
    if insole_source(folder, meta) is None:
        raise BadRequest("shoe: that capture has no 3D model yet")
    return folder


def saved_shoe(shoes_dir: Path, sid) -> tuple[str, dict, str | None]:
    """A saved shoe for Make insole -> (its id, the saved shoe, its file's stamp)."""
    try:
        return (sid, *shoes_mod.load_stamped(shoes_dir, sid))
    except shoes_mod.ShoeLibraryError as e:
        raise BadRequest(f"saved_shoe: {e}") from None


def shoe_outline(folder: Path):
    """A shoe's-insole capture's outline -> (outline, read info), as recon/shoe.py reads it."""
    from .recon import shoe as shoe_mod
    from .recon.imported import load_geometry

    smeta = read_json(folder / "capture.json")
    return shoe_mod.outline_from_scan(load_geometry(insole_source(folder, smeta)),
                                      up=(smeta.get("mesh") or {}).get("up", "y"))


def shoe_stamp(folder: Path) -> dict:
    meta = read_json(folder / "capture.json")
    return dict(capture=folder.name, source=source_stamp(insole_source(folder, meta)))


def sole_scan_read_as_standing(folder: Path, meta: dict) -> str | None:
    """Why this capture's model can't make a footbed, or None: it is marked as a sole scan the arrival check reads
    (completeness.CHECKED_KINDS: sole up, legs flat), but its model is a photo reconstruction, not an imported one.
    A photo reconstruction is read as a foot standing on the mat (insole.from_scan), never prepared as the kind of
    sole scan it is, so the kind's preparation never measures the two sides of the ball and the rolled-forefoot
    refusal (foot_prep.rolled_forefoot_refusal) can't be asked: a forefoot rolled onto one edge would be filled
    under its raised side, a wedge (posting), which a first fit never has. No studio page makes such a capture
    (only the API takes a scan_kind with a photo method), so this refuses it rather than guessing."""
    from .recon import completeness

    kind = meta.get("scan_kind") or "foot"
    if kind not in completeness.CHECKED_KINDS:
        return None
    if meta.get("method") == "imported_mesh" and (folder / "mesh.ply").is_file():
        return None
    if not (folder / "recon" / "mesh.ply").is_file():
        return None  # no model at all: the caller says so
    return (f"this capture is marked as a {KIND_LABELS[kind]}, and only a sole scan imported from a scanning app is "
            "read as one and checked for a forefoot rolled onto one edge (which would put a wedge under the raised "
            "side: posting, which a first fit never has). Import the sole scan instead")


def make_insole(folder: Path, meta: dict, length_mm: float | None = None, shoe: Path | None = None,
                saved: tuple[str, dict, str | None] | None = None, foot_outline: bool = False,
                build: str = STUDIO_BUILD) -> dict:
    """First-fit insole for a foot capture: an imported model (iPhone app) or a footscan reconstruction.

    With none of the below, the outline is the generic insole outline (insole.generic_outline), sized from the
    foot. ``length_mm``: a shoe's insole length: the generic outline is made that long, scaled as a whole (with
    ``foot_outline``, the foot's own outline lengthened at the front only); never shorter than the foot.
    ``foot_outline``: the foot's own outline instead of the generic one.
    ``shoe``: a shoe's-insole capture's folder: the insole takes that insole's outline, fitted round the
    foot (recon/shoe.py). Not with ``length_mm``.
    ``saved``: (id, saved shoe, stamp) from <data>/shoes (footscan/shoes.py): the same, from the outline kept for
    that shoe model and size. Not with the others.
    Files go to <capture>/insole/. Returns a short report (or {"error": ...}).
    """
    import shutil

    from . import insole as insole_mod
    from .recon import foot_prep
    from .recon.imported import load_geometry

    foot = meta["foot"]
    if build not in insole_mod.BUILDS:
        return dict(error=f"unknown build {build!r}: one of {', '.join(insole_mod.BUILDS)}")
    unread = sole_scan_read_as_standing(folder, meta)
    if unread:
        # kept as a reason the studio reads (rolled_rescan, STANDING_REFUSED): made again, it is refused again, so
        # the library says to scan that foot again rather than counting a failed attempt and offering Make insole
        return dict(error=f"no insole is made from this model: {unread}.", refused="standing")
    stamp = source_stamp(insole_source(folder, meta))
    # the studio makes the designed top (a smooth standard footbed, the arch measured from the scan): the scan top
    # carried every bump of the phone's model (docs/insole.md, "The top's shape")
    params = insole_mod.InsoleParams(target_length_mm=length_mm, foot_outline=foot_outline, surface=STUDIO_SURFACE)
    shoe_info = None
    try:
        if shoe is not None:
            from .recon import shoe as shoe_mod

            shoe_info = shoe_stamp(shoe)
            outline, read = shoe_outline(shoe)
            shoe_info.update(length_mm=read["length_mm"], width_mm=read["width_mm"])
            params = insole_mod.InsoleParams(shoe_outline=shoe_mod.as_param(outline), surface=STUDIO_SURFACE)
        elif saved is not None:
            sid, s, sstamp = saved
            shoe_info = dict(saved=sid, source=sstamp,
                             name=shoes_mod.label(s), model=s["name"], size=s["size"], length_mm=s["length_mm"],
                             width_mm=s["width_mm"])
            # shoe_saved: one saved outline serves both feet, so mirroring it for the other foot is expected
            params = insole_mod.InsoleParams(shoe_outline=shoes_mod.outline_param(s), shoe_name=shoes_mod.label(s),
                                             shoe_saved=True, surface=STUDIO_SURFACE)
        params = insole_mod.with_build(params, build)
        if meta.get("method") == "imported_mesh" and (folder / "mesh.ply").is_file():
            up = (meta.get("mesh") or {}).get("up", "y")
            kind = meta.get("scan_kind") or "foot"
            ins, _ = foot_prep.insole_from_object_capture(load_geometry(folder / "mesh.ply"), foot, up=up, kind=kind,
                                                          params=params)
            source = f"{KIND_LABELS[kind]}, imported model ({(meta.get('notes') or 'scanning app')[:80]})"
        elif (folder / "recon" / "mesh.ply").is_file():
            ins = insole_mod.from_scan(load_geometry(folder / "recon" / "mesh.ply"), foot, params)
            source = "footscan photo reconstruction"
        else:
            return dict(error="this capture has no 3D model yet: build it (3D model) or import one first")
    except foot_prep.RolledForefootError as e:
        # said in words, and kept as a reason the studio reads (rolled_rescan): made again, this scan makes no
        # insole, so the library offers no Make insole for it and says to scan that foot again. ``prep``: a new
        # preparation may read the ball level, and then Make insole is offered again. ``roll_mm`` as measured, not
        # rounded: the card and the download's 409 word it again (rolled_rescan), and must say the same mm as this
        # error (9.46 mm prints "9"; rounded first to 9.5 it would print "10")
        return dict(error=str(e), refused="rolled", roll_mm=e.roll_mm,
                    prep=foot_prep.prep_version(meta.get("scan_kind")))
    except (ValueError, insole_mod.InsoleError) as e:  # (a ShoeError is a ValueError)
        return dict(error=str(e))
    except Exception as e:  # noqa: BLE001 - an unreadable or broken model is reported, never a crash
        return dict(error=f"couldn't make an insole from this model ({type(e).__name__}: {e})")
    out = folder / "insole"
    tmp = folder / f"insole.part-{secrets.token_hex(4)}"  # this request's own: never shared with another
    try:
        insole_mod.write_outputs(ins, tmp, "insole", f"{meta.get('capture_id', folder.name)}, {source}")
        (tmp / "insole-summary.html").rename(tmp / "summary.html")  # fixed names, so the studio can link them
        old = folder / f"insole.old-{secrets.token_hex(4)}"
        if out.exists():
            atomic.replace(out, old)  # tried again while a download has a file in it open (Windows)
        atomic.replace(tmp, out)
        shutil.rmtree(old, ignore_errors=True)
    except OSError as e:  # e.g. the disk filled while writing: a failed build, handled like any other
        return dict(error=f"couldn't save the insole files ({e})")
    except Exception as e:  # noqa: BLE001 - e.g. the 3-D preview couldn't be made: a failed build, not a crash
        return dict(error=f"couldn't write the insole files ({type(e).__name__}: {e})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    r = ins.report
    return dict(made=now_iso(), foot=foot, length_mm=r["length_mm"], width_mm=r["width_mm"], height_mm=r["height_mm"],
                max_fill_mm=r["max_fill_mm"], foot_max_fill_mm=r["foot_max_fill_mm"], sole=r["sole"], bed=r["bed_fit"], warnings=r["warnings"],
                files=sorted(INSOLE_FILES), source=stamp, prep=foot_prep.prep_version(meta.get("scan_kind")), shoe_length_mm=length_mm,
                surface=r["surface"], build=build, stack=r["stack"],
                # whether the designed top went on past the outline as the arch wall (insole_stale_reason: the
                # studio's insoles have none since 23 Dec 2026)
                arch_wall=r.get("arch_wall") is not None,
                # which outline was asked for, so the studio shows the same choice after a reload: a saved shoe,
                # a shoe's-insole scan, or the foot's own (lengthened or not)
                outline="saved" if saved is not None else "scan" if shoe is not None else r["outline_from"],
                # the outline's shape as made: "shoe", "generic" or "foot" (an insole without it was made when the
                # default was the foot's own outline: insole_stale_reason)
                outline_shape=r["outline_from"],
                generic=dict(length_mm=r["shoe_fit"]["outline_length_mm"], fit=r["shoe_fit"])
                if r["outline_from"] == "generic" else None,
                shoe=dict(shoe_info, fit=r.get("shoe_fit")) if shoe_info else None)


def _prepare_imported(folder: Path, meta: dict):
    """An imported model prepared as Make insole prepares it: (mat-frame mesh, the preparation's decisions)."""
    from .recon import foot_prep
    from .recon.imported import load_geometry

    kind = meta.get("scan_kind") or "foot"
    up = (meta.get("mesh") or {}).get("up", "y")
    mesh = load_geometry(folder / "mesh.ply")
    prep = foot_prep.PREPARE[kind]
    return prep(mesh, up, foot=meta["foot"])


def prepared_scan(folder: Path, meta: dict):
    """A capture's 3D model prepared as Make insole prepares it (mat frame), or None if it has none."""
    from .recon.imported import load_geometry

    if meta.get("method") == "imported_mesh" and (folder / "mesh.ply").is_file():
        return _prepare_imported(folder, meta)[0]
    if (folder / "recon" / "mesh.ply").is_file():
        return load_geometry(folder / "recon" / "mesh.ply")  # a photo reconstruction is already on the mat
    return None


# -- the clog (footwear.py): a shoe for the capture's foot, its footbed from the capture's sole scan ---------------
CLOG_VIEWS = ("views", "side", "quarter", "top", "bottom", "back", "front")           # footwear.VIEWS, and all of them
CLOG_TRIAL_PIECES = ("sole-block", "swatch", "toe-cap", "back-half")                  # footwear.trial_pieces
CLOG_FILES = {"clog.3mf": "model/3mf", "clog.stl": "model/stl",
              "summary.html": "text/html; charset=utf-8", "print-notes.txt": "text/plain; charset=utf-8",
              "clog.json": "application/json",
              "clog-preview.bin": "application/octet-stream", "clog-preview-open.bin": "application/octet-stream",
              **{f"clog-{v}.png": "image/png" for v in CLOG_VIEWS},
              **{f"clog-trial-{p}.{ext}": f"model/{ext}" for p in CLOG_TRIAL_PIECES for ext in ("3mf", "stl")},
              "clog-trials.txt": "text/plain; charset=utf-8", "clog-trials.json": "application/json",
              "clog-trials.png": "image/png"}


# Why a printed shoe no longer matches what it was made from, in the words the clog page and the library show (and a
# download answers, adding "Make the shoe again." where that helps), by clog_stale_reason
CLOG_STALE_MESSAGES = {
    "model": "The 3D model has changed since this shoe was made (it was replaced or rebuilt), so its footbed no "
             "longer matches.",
    "prep": "The way this kind of scan is prepared has changed since this shoe was made, so its footbed may no longer "
            "match.",
    "standing": "This shoe can't be downloaded: its capture is marked as a sole scan, but its 3D model is a photo "
                "reconstruction, which was never checked for a forefoot rolled onto one edge, so its footbed may "
                "have a wedge under the raised side (posting). Made again, it makes no shoe: scan this foot again, "
                "standing on the mat with the studio's scan page or as a sole scan with the iPhone app.",
}


def clog_stale_reason(folder: Path, meta: dict) -> str | None:
    """Why this capture's shoe can't be downloaded: "standing" (a sole scan's capture whose model is a photo
    reconstruction, which makes no shoe now: sole_scan_read_as_standing), "model" (its model was replaced or rebuilt
    since, or can't be read), "prep" (the way a sole scan is prepared changed), or None (it is current, or there is
    no shoe or only a failed attempt)."""
    clog = meta.get("clog") or {}
    if not clog or "error" in clog:
        return None
    try:
        if sole_scan_read_as_standing(folder, meta):
            return "standing"
        current = source_stamp(insole_source(folder, meta))
        if current is None or clog.get("source") != current:
            return "model"
        if _prepared_another_way(meta, clog):
            return "prep"
    except (ValueError, OSError):  # what it was made from can't be read (or is mid-rebuild): not current
        return "model"
    return None


def _clog_is_current(folder: Path, meta: dict) -> bool | None:
    """Is this capture's shoe from a successful build whose model is still the current one, prepared the way
    sole scans are prepared now, from a model that can make one (clog_stale_reason)? None where there is no shoe
    (or only a failed attempt)."""
    clog = meta.get("clog") or {}
    if not clog or "error" in clog:
        return None
    return clog_stale_reason(folder, meta) is None


def clog_downloadable(folder: Path, meta: dict) -> bool:
    """Only a shoe from a successful build whose source model is still the current one."""
    return _clog_is_current(folder, meta) is True


def make_clog(folder: Path, meta: dict, choices: dict | None = None, trials: bool = False) -> dict:
    """A clog for a foot capture (footwear.py): a standard-shape shoe in the foot's size with the first-fit
    insole's surface, made from this capture's model exactly as Make insole makes it, as its floor.

    ``choices``: the wearer's, as footwear_choices.checked leaves them (style, fit, toe, cushion, sole_mm,
    openness, sock_mm, and the foot's ruler length_mm and width_mm); kept in the report, so the studio's form
    opens as it was left. ``trials``: also cut the print-trial pieces from this shoe.
    Files go to <capture>/clog/. Returns a short report, or {"error": ...}; with "refused": True where the
    generator (or the scan's preparation) said no to these choices in its own words before anything was written.
    A sole scan that can't be a footbed at all (footwear.unfit_for_a_footbed) is an error whose earlier shoe from
    the same model is no better, and isn't kept. Each of those keeps why, as make_insole's do, so the studio offers
    no Make shoe for the scan again (made again, it is refused again): refused "standing" (a photo
    reconstruction marked as a sole scan, sole_scan_read_as_standing), refused "rolled" (its forefoot rolled
    onto one edge, with ``prep``: a new preparation may read the ball level, and listed_capture then drops it) and
    refused "unfit" for its other reasons (an end missing, torn, not one foot; with ``source`` and ``prep``:
    listed_capture drops it once the model or the preparation changes).
    """
    import shutil

    from . import footwear as fw
    from . import footwear_choices
    from . import insole as insole_mod
    from .recon import foot_prep
    from .recon.imported import load_geometry

    foot = meta["foot"]
    choices = dict(choices or {})
    unread = sole_scan_read_as_standing(folder, meta)
    if unread:  # the scan, not the choices: as footwear.unfit_for_a_footbed, no earlier shoe from it is kept
        return dict(error=f"no shoe is made from this model: its footbed is the first-fit insole's, and {unread}.",
                    refused="standing")
    stamp = source_stamp(insole_source(folder, meta))
    try:
        params = footwear_choices.params_from(choices)
        # the footbed stays the scan top (InsoleParams' own default), not STUDIO_SURFACE: the designed top is drawn to
        # the insole's outline (its cup's edge, its arch's side), and the shoe has its own; nor does the clog's sheet
        # describe it yet (code review, 30 Nov)
        if meta.get("method") == "imported_mesh" and (folder / "mesh.ply").is_file():
            kind = meta.get("scan_kind") or "foot"
            shoe = fw.from_scan(load_geometry(folder / "mesh.ply"), foot, params, kind=kind,
                                up=(meta.get("mesh") or {}).get("up", "y"))
            source = f"{KIND_LABELS[kind]}, imported model ({(meta.get('notes') or 'scanning app')[:80]})"
        elif (folder / "recon" / "mesh.ply").is_file():
            shoe = fw.from_scan(load_geometry(folder / "recon" / "mesh.ply"), foot, params)
            source = "footscan photo reconstruction"
        else:
            return dict(error="this capture has no 3D model yet: build it (3D model) or import one first")
    except fw.UnfitScan as e:
        # the scan, not the choices: a shoe made from this same model before stands no better, so nothing is kept.
        # A rolled forefoot is kept as a reason the studio reads: made again, this scan makes no shoe
        if e.rolled:
            return dict(error=str(e), refused="rolled", prep=foot_prep.prep_version(meta.get("scan_kind")))
        # so is any other reason (an end missing, torn, not one foot): made again from this model, prepared this
        # way, it is refused again. Kept with the model's stamp and the preparation, so listed_capture drops it
        # once either changes and Make shoe is offered again
        return dict(error=str(e), refused="unfit", source=stamp, prep=foot_prep.prep_version(meta.get("scan_kind")))
    except (ValueError, insole_mod.InsoleError) as e:  # (a FootwearError or a FootPrepError is a ValueError)
        return dict(error=str(e), refused=True)
    except Exception as e:  # noqa: BLE001 - an unreadable or broken model is reported, never a crash
        return dict(error=f"couldn't make a shoe from this model ({type(e).__name__}: {e})")
    out = folder / "clog"
    tmp = folder / f"clog.part-{secrets.token_hex(4)}"  # this request's own: never shared with another
    label = f"{meta.get('capture_id', folder.name)}, {source}"
    cut = None
    made = now_iso()  # before its files are written: the trial pieces' sheet names the shoe by this stamp too
    try:
        fw.write_outputs(shoe, tmp, "clog", label)
        (tmp / "clog-summary.html").rename(tmp / "summary.html")  # fixed names, so the studio can link them
        (tmp / "clog-print-notes.txt").rename(tmp / "print-notes.txt")
        fw.write_preview(shoe, tmp, "clog")
        if trials:
            try:
                _, left_out = fw.write_trials(shoe, tmp, "clog", label, made=made)
                written = json.loads((tmp / "clog-trials.json").read_text(encoding="utf-8"))
                cut = dict(pieces=written["pieces"], left_out=left_out, warning=fw.TRIAL_WARNING)
            except fw.FootwearError as e:  # the shoe stands; only its trial pieces are missing, and that is said
                cut = dict(error=str(e))
        old = folder / f"clog.old-{secrets.token_hex(4)}"
        if out.exists():
            atomic.replace(out, old)  # tried again while a download has a file in it open (Windows)
        atomic.replace(tmp, out)
        shutil.rmtree(old, ignore_errors=True)
    except OSError as e:  # e.g. the disk filled while writing: a failed build, handled like any other
        return dict(error=f"couldn't save the shoe's files ({e})")
    except Exception as e:  # noqa: BLE001 - e.g. the 3-D preview couldn't be made: a failed build, not a crash
        return dict(error=f"couldn't write the shoe's files ({type(e).__name__}: {e})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    r = shoe.report
    return dict(made=made, foot=foot, style=r["style"], choices=choices, made_for=r["made_for"], inside=r["inside"],
                length_mm=r["length_mm"], width_mm=r["width_mm"], height_mm=r["height_mm"], volume_cm3=r["volume_cm3"],
                sole=r["sole"], pattern=r["pattern"], bed=r["bed_fit"],
                footbed=None if r["footbed"] is None else {k: r["footbed"][k] for k in (
                    "max_fill_mm", "scan_length_mm", "scan_width_mm", "scaled_percent", "let_out", "overhang",
                    "room_past_scanned_toes_mm", "surface")},
                warnings=r["warnings"] + ((r["footbed"] or {}).get("insole_warnings") or []),
                untested=fw.UNTESTED, trials=cut,
                files=sorted(n for n in CLOG_FILES if (out / n).is_file()),
                source=stamp, prep=foot_prep.prep_version(meta.get("scan_kind")))


def _checked(meta: dict) -> bool:
    """Is this a capture the completeness check reads: an imported sole scan of one foot?"""
    from .recon import completeness

    return (meta.get("method") == "imported_mesh" and meta.get("foot") in FEET
            and meta.get("scan_kind") in completeness.CHECKED_KINDS)


def scan_measures(folder: Path, meta: dict) -> tuple[dict, dict]:
    """A sole scan's outline and end shapes (completeness.measure), with the preparation's decisions."""
    from .recon import completeness

    placed, info = _prepare_imported(folder, meta)
    return completeness.measure(placed, meta.get("scan_kind")), info


def other_scans(captures_dir: Path, meta: dict) -> list[dict]:
    """The newest kept sole scan of each foot of the same person (person_of), other than this capture, for
    completeness.against_others.

    Scans kept from before this check have no measures yet, and ones prepared another way (their
    ``measured_as`` isn't completeness.measure_version(kind)) have stale ones: they're measured now and the measures
    saved with them. One the check finds incomplete itself is passed over for the next newest (compared
    with a scan that's short itself, a short scan would pass)."""
    from .recon import completeness

    newest: dict[str, dict] = {}
    for m in list_captures(captures_dir):  # newest first
        if (m.get("capture_id") == meta.get("capture_id") or not _checked(m) or m["foot"] in newest
                or people.person_of(m) != people.person_of(meta)):  # another person's feet say nothing here
            continue
        folder = captures_dir / m["capture_id"]
        if m.get("status") != "complete" or not (folder / "mesh.ply").is_file():
            continue
        c = m.get("completeness")
        version = completeness.measure_version(m.get("scan_kind"))
        if c and "error" in c and c.get("measured_as") == version:
            continue  # couldn't be measured this way before: not tried again on every upload
        if not c or "measures" not in c or c["measures"].get("measured_as") != version:
            model = source_stamp(folder / "mesh.ply")
            try:
                measures, info = scan_measures(folder, m)
            except (FileNotFoundError, MemoryError):
                continue  # may pass (a file being replaced, a busy machine): tried again next time
            except Exception as e:  # noqa: BLE001 - a scan that can't be measured just isn't compared with
                c = dict(error=f"couldn't be measured ({type(e).__name__}: {e})", measured_as=version,
                         checked=now_iso())
            else:
                c = dict(measures=measures, problems=completeness.refusals(measures, info),
                         notes=completeness.notes(measures), checked=now_iso())
            # saved under that capture's own lock, re-read inside it, so an insole build or a model upload
            # there doesn't lose its write or this one; if it's busy, it's measured again next time
            # (and only if its model is still the one just measured: a new one may have come in meanwhile)
            lock = capture_lock(m["capture_id"])
            if lock.acquire(blocking=False):
                try:
                    if source_stamp(folder / "mesh.ply") == model:
                        full = read_json(folder / "capture.json")
                        # what Claude said of this model, read here: under the lock, capture.json goes with the
                        # model just measured (one uploaded meanwhile brings its own answer, and fails the check)
                        said = (full.get("completeness") or {}).get("second_look")
                        if said and "error" not in c:
                            c = dict(c, second_look=said)
                        full["completeness"] = c
                        write_json(folder / "capture.json", full)
                finally:
                    lock.release()
        if "error" in c or c.get("problems"):
            continue
        newest[m["foot"]] = dict(foot=m["foot"], same_foot=m["foot"] == meta["foot"], capture_id=m["capture_id"],
                                 length_mm=c["measures"]["length_mm"])
    return list(newest.values())


def check_completeness(captures_dir: Path, folder: Path, meta: dict, second_look=None) -> dict | None:
    """Is the whole foot in a sole scan that has just arrived? None for the kinds that aren't checked.

    Returns {"measures", "problems", "notes", "checked"}. Any problem (plain words, each ending with what to do)
    means the scan is refused; a note (completeness.notes) is kept with it and refuses nothing. A scan whose preparation fails can't make an insole either: refused too.
    If the check itself breaks, it says so under "error" and refuses nothing (Make insole then reports
    the scan's trouble in full), except what the preparation already found when only the measuring broke
    (completeness.from_prep): those are refused as usual, under "problems" beside the "error".

    ``second_look``: where the studio was started with --check-scans-with-claude, a scan that passes all of
    that is then looked at by Claude (``second_look.look(placed, scanned, measures, info, kind)``; the
    argument is that function, or a stand-in for it in tests). Its answer is saved under "second_look", and
    a scan_again from it is refused like the studio's own problems (second_look.refusals)."""
    from . import second_look as look_mod
    from .recon import completeness, foot_prep
    from .recon.imported import load_geometry

    if not _checked(meta):
        return None
    info = None
    try:
        placed, info = _prepare_imported(folder, meta)
        measures = completeness.measure(placed, meta.get("scan_kind"))
    except foot_prep.FootPrepError as e:
        return dict(problems=[f"THE STUDIO COULDN'T FIND THE WHOLE FOOT: {e} Scan again with the whole foot in view."],
                    checked=now_iso())
    except Exception as e:  # noqa: BLE001 - our own failure never blocks a scan
        out = dict(error=f"the completeness check couldn't run ({type(e).__name__}: {e})",
                   measured_as=completeness.measure_version(meta.get("scan_kind")), checked=now_iso())
        # The preparation ran and only the measuring broke: what the preparation found (a rolled forefoot, a torn
        # edge, the heel's underside missing) is still known, and still refuses the scan.
        if info is not None and (refused := completeness.from_prep(info)):
            out["problems"] = refused
        return out
    problems = completeness.refusals(measures, info) + completeness.against_others(measures, other_scans(captures_dir, meta))
    out = dict(measures=measures, problems=problems, notes=completeness.notes(measures), checked=now_iso())
    if second_look is not None and not problems:
        import numpy as np

        try:
            scanned = load_geometry(folder / "mesh.ply")
            if (meta.get("mesh") or {}).get("up", "y") == "z":
                # second_look.pictures takes the model as Object Capture makes it, Y up: a file sent with Z up
                # is turned that way first (x, y, z) -> (x, z, -y), or "as it arrived" is drawn on its side
                V = np.asarray(scanned.vertices)
                scanned.vertices = np.c_[V[:, 0], V[:, 2], -V[:, 1]]
        except Exception as e:  # noqa: BLE001 - our own failure never blocks a scan
            answer = dict(error=f"the model couldn't be read again for Claude ({type(e).__name__}: {e}). It was kept.")
        else:
            answer = second_look(placed, scanned, measures, info, meta.get("scan_kind"))
        out["second_look"] = dict(answer, checked=now_iso())
        out["problems"] = look_mod.refusals(answer)
        log_second_look(captures_dir, meta, out)
    return out


def log_second_look(captures_dir: Path, meta: dict, check: dict) -> None:
    """One line per look in data/second-looks.jsonl (never committed): the capture, Claude's answer and the
    measures, kept even when the scan is refused and its capture removed, so how often Claude asks for a scan
    again, and for what, can be checked against scans known good and bad. No pictures, no model."""
    line = dict(capture_id=meta.get("capture_id"), foot=meta.get("foot"), scan_kind=meta.get("scan_kind"),
                refused=bool(check["problems"]), second_look=check["second_look"], measures=check["measures"])
    try:
        with (captures_dir.parent / "second-looks.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
    except OSError:
        pass  # a log that can't be written (a full disk) never blocks a scan


def compare_captures(captures_dir: Path, a: str, b: str) -> dict:
    """How much two scans of the same foot agree (recon/compare.py). Returns the comparison or {"error": ...}."""
    from .recon import compare

    if not (ID_RE.match(a) and ID_RE.match(b)) or a == b:
        raise BadRequest("choose two different captures")
    metas = []
    for cid in (a, b):
        f = captures_dir / cid / "capture.json"
        if not f.is_file():
            raise FileNotFoundError
        metas.append(read_json(f))
    feet = {m.get("foot") for m in metas}
    if len(feet) != 1 or not feet <= set(FEET):
        raise BadRequest("both captures must be of the same foot")
    if people.person_of(metas[0]) != people.person_of(metas[1]):
        raise BadRequest("these are two people's feet: compare one person's scans")
    try:
        placed = [prepared_scan(captures_dir / cid, m) for cid, m in zip((a, b), metas)]
        if any(x is None for x in placed):
            return dict(error="both captures need a 3D model first")
        out = compare.compare_prepared(placed[0], placed[1], metas[0]["foot"])
    except (ValueError, KeyError) as e:
        return dict(error=str(e))
    except Exception as e:  # noqa: BLE001 - an unreadable model is reported, never a crash
        return dict(error=f"couldn't compare these scans ({type(e).__name__}: {e})")
    out.update(a=a, b=b, kinds=[m.get("scan_kind") or "foot" for m in metas], verdict=compare.verdict(out))
    return out


def score_imported(folder: Path, up: str) -> dict:
    """Accuracy study of an imported calibration-object model (see recon/imported.py)."""
    from .recon.imported import score_capture

    try:
        return score_capture(folder, up)
    except Exception as e:  # noqa: BLE001 - a model the study can't use is reported, not a crash
        return dict(error=f"the accuracy study couldn't run on this model: {e}")


def public_meta(meta: dict) -> dict:
    """Submission as the studio sees it: never includes the upload token."""
    out = {k: v for k, v in meta.items() if k != "upload_token"}
    out["scans"] = {f: {k: v for k, v in s.items() if k != "frames"} for f, s in meta.get("scans", {}).items()}
    return out


def list_submissions(submissions_dir: Path) -> list[dict]:
    out = []
    for f in submissions_dir.glob("*/submission.json") if submissions_dir.exists() else []:
        try:
            meta = read_json(f)
        except (ValueError, OSError):  # garbled or not UTF-8 (ValueErrors), or removed since the glob saw it
            continue
        out.append(public_meta(meta))
    return sorted(out, key=lambda m: m.get("created", ""), reverse=True)


def _no_longer_a_photo_sole_scan(folder: Path, meta: dict) -> bool:
    """Has this capture stopped being a photo reconstruction marked as a sole scan (sole_scan_read_as_standing)?
    Only when that is known: it is no longer marked as a checked kind of sole scan, or it has an imported model
    now. A missing reconstruction (removed, or mid-rebuild) says nothing either way, so a refusal stands."""
    from .recon import completeness

    return ((meta.get("scan_kind") or "foot") not in completeness.CHECKED_KINDS
            or (meta.get("method") == "imported_mesh" and (folder / "mesh.ply").is_file()))


def _unfit_scan_changed(folder: Path, meta: dict, clog: dict) -> bool:
    """Has the model a shoe refused "unfit" was refused for (make_clog: footwear.unfit_for_a_footbed's reasons other
    than a rolled forefoot) been replaced or rebuilt since, or is its kind of scan prepared another way (or is it
    marked as another kind)? Then made again it may make a shoe. No model at all now (removed, or mid-rebuild) says
    nothing either way, so the refusal stands."""
    from .recon import foot_prep

    if clog.get("prep") != foot_prep.prep_version(meta.get("scan_kind")):
        return True
    current = source_stamp(insole_source(folder, meta))
    return current is not None and clog.get("source") != current


def _without_refusal(made: dict) -> dict:
    return {k: v for k, v in made.items() if k != "refused"}


def listed_capture(folder: Path, meta: dict) -> dict:
    """A capture as the library shows it: without its per-frame data, its insole and shoe marked stale (and why)
    when they no longer match what they were made from, and ``sole_scan_read_as_standing`` (true for a photo
    reconstruction marked as a sole scan, which makes no insole or shoe: the library offers no Make printed shoe for
    it, even before anything was made). Such a capture whose insole doesn't say to scan again (none made yet, or a
    plain failed attempt) gets ``standing_rescan``: STANDING_REFUSED, the words Make insole would refuse it with, which
    its card shows up front in place of Make insole."""
    meta = dict(meta)
    meta.pop("frames", None)
    meta["sole_scan_read_as_standing"] = bool(sole_scan_read_as_standing(folder, meta))
    for made in ("insole", "clog"):
        if (meta.get(made) or {}).get("refused") == "standing" and _no_longer_a_photo_sole_scan(folder, meta):
            # refused as a photo reconstruction marked as a sole scan, and it is no longer one: a plain failed attempt
            meta[made] = _without_refusal(meta[made])
    if (meta.get("clog") or {}).get("refused") == "rolled" and _prepared_another_way(meta, meta["clog"]):
        # a new preparation may read the ball of the foot level: a plain failed attempt, Make shoe offered again
        meta["clog"] = _without_refusal(meta["clog"])
    if (meta.get("clog") or {}).get("refused") == "unfit" and _unfit_scan_changed(folder, meta, meta["clog"]):
        # an end missing, torn, not one foot: refused for this model prepared this way, and one has changed since
        meta["clog"] = _without_refusal(meta["clog"])
    why = insole_stale_reason(folder, meta) if meta.get("insole") else None
    rescan = rolled_rescan(meta, why) if meta.get("insole") else None
    if why:
        meta["insole"] = {**meta["insole"], "stale": True, "stale_reason": why, "stale_message": STALE_MESSAGES[why]}
    if rescan:
        from .recon import foot_prep

        meta["insole"] = {**meta["insole"], "rescan": rescan}
        if why in ("rolled", "standing"):
            meta["insole"]["stale_message"] = foot_prep.rolled_forefoot_said(rescan)
    elif (meta.get("insole") or {}).get("refused") == "rolled":  # prepared another way since: try it again
        # still no insole (the error), but out of date like one whose preparation changed: the library counts it to
        # make again (and Make the out-of-date ones again makes it), not as failed
        meta["insole"] = {**{k: v for k, v in meta["insole"].items() if k != "refused"}, "error": REFUSED_PREPARED_SINCE,
                          "stale": True, "stale_reason": "prep", "stale_message": REFUSED_PREPARED_SINCE}
    if meta["sole_scan_read_as_standing"] and not (meta.get("insole") or {}).get("rescan"):
        # nothing made from it that says to scan again yet (no insole, or a plain failed attempt): the card says so
        # up front, in the words Make insole would refuse it with, and offers no Make insole or printed shoe
        meta["standing_rescan"] = dict(STANDING_REFUSED)
    clog_why = clog_stale_reason(folder, meta) if meta.get("clog") else None
    if clog_why:
        meta["clog"] = {**meta["clog"], "stale": True, "stale_reason": clog_why,
                        "stale_message": CLOG_STALE_MESSAGES[clog_why]}
    return meta


def scan_again(listed: dict) -> bool:
    """Is this capture (as listed_capture lists it) one to scan again, so its card leads with that and offers no
    Make insole, and the library's summary and the Status page count it to scan again, never as failed or out of
    date? Its insole says so (``rescan``: a rolled forefoot or a photo reconstruction marked as a sole scan, refused
    or made before the refusal); or it is such a reconstruction whose insole doesn't say so yet (``standing_rescan``:
    nothing made, or a plain failed attempt); or no insole was made from it and Make shoe refused the scan for a
    rolled forefoot or as such a reconstruction (the shoe's refused "rolled" or "standing"): Make insole would refuse
    it by the same rule. The library's page asks the same (web/assets/insole-attention.js scanAgainFirst)."""
    ins = listed.get("insole")
    if (ins or {}).get("rescan") is not None or listed.get("standing_rescan") is not None:
        return True
    no_insole = ins is None or "error" in ins  # none tried yet, or the last attempt has an error
    return no_insole and (listed.get("clog") or {}).get("refused") in ("rolled", "standing")


def list_captures(captures_dir: Path) -> list[dict]:
    out = []
    for f in captures_dir.glob("*/capture.json") if captures_dir.exists() else []:
        try:
            meta = read_json(f)
        except (ValueError, OSError):  # garbled or not UTF-8, or removed since the glob saw it (a refused upload)
            continue
        out.append(listed_capture(f.parent, meta))
    return sorted(out, key=lambda m: m.get("created", ""), reverse=True)


class StudioServer(ThreadingHTTPServer):
    """The studio's web server: one thread per connection, HTTPS optional.

    With HTTPS, each connection's TLS handshake runs in that connection's own thread, with a time limit.
    Wrapping the listening socket instead (ssl's usual recipe) does the handshake inside accept(), in the
    one thread that takes every new connection: then the phone's connections queue behind each other's
    round trips over Wi-Fi, and one that opens and never finishes (a phone that went to sleep mid-way)
    stops the studio answering anyone.
    """

    def __init__(self, address, handler, ssl_context: ssl.SSLContext | None = None):
        super().__init__(address, handler)
        self.ssl_context = ssl_context

    def finish_request(self, request, client_address):
        if self.ssl_context is None:
            return super().finish_request(request, client_address)
        request.settimeout(TLS_HANDSHAKE_TIMEOUT_S)
        try:
            tls = self.ssl_context.wrap_socket(request, server_side=True)  # the handshake, in this thread
        except OSError:  # ssl.SSLError, a timeout, or the phone hanging up: drop just this connection
            return
        try:
            super().finish_request(tls, client_address)
        finally:
            # The plain socket handed over its file descriptor to `tls`, so close that one here.
            try:
                tls.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            tls.close()

def linger(conn, seconds: float = LINGER_S, limit: int = LINGER_BYTES) -> None:
    """Say we're done sending, then read and drop what the client is still sending (see LINGER_S)."""
    import time

    try:
        conn.shutdown(socket.SHUT_WR)  # the answer is complete: the client sees the end of it
    except OSError:
        return
    deadline, got = time.monotonic() + seconds, 0
    while got < limit and (left := deadline - time.monotonic()) > 0:
        try:
            conn.settimeout(left)
            chunk = conn.recv(65536)
        except OSError:  # a timeout, or the client already gone
            return
        if not chunk:  # the client finished sending, or read the answer and closed
            return
        got += len(chunk)


def ensure_cert(cert_dir: Path) -> tuple[Path, Path]:
    cert, key = cert_dir / "cert.pem", cert_dir / "key.pem"
    if not cert.exists():
        cert_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "825",
             "-keyout", str(key), "-out", str(cert), "-subj", "/CN=footscan-local"],
            check=True, capture_output=True,
        )
    return cert, key


def cert_fingerprint(cert_path: Path) -> str:
    """SHA-256 of the certificate (DER), hex: what the iPhone app pins."""
    der = ssl.PEM_cert_to_DER_cert(cert_path.read_text(encoding="utf-8"))
    return hashlib.sha256(der).hexdigest()


TAILNET = ipaddress.ip_network("100.64.0.0/10")  # the addresses Tailscale gives its devices


TAILNET_CACHE_S = 60.0
TAILNET_RETRY_S = 10.0


def tailnet_ip() -> str | None:
    """This computer's Tailscale address (100.64.0.0/10), or None without Tailscale.

    Asks the tailscale command first (`tailscale ip -4`). It is often not on the studio's PATH (a Windows service
    started before Tailscale was installed; the Mac app, whose command sits inside the app), so the install
    locations are tried too, each program once however many of those name it.

    The tailscale command's answer counts, and on Windows so does Tailscale's own network adapter, unless the
    command said Tailscale is stopped or logged out. A 100.64.0.0/10 address the computer has on any other
    adapter (or with Tailscale not installed) belongs to something else (Cloudflare WARP, a carrier's NAT), and
    handing it to the phone as "Tailscale, from anywhere" would send it to the wrong place.

    The adapter is needed on Windows because the studio's service runs as Local Service, and there the command
    gave the service no address (tank, 6 Nov 2026, also with Tailscale's "Run unattended" on), while the same
    command run by the signed-in user gave 100.113.53.83. Reading the adapter doesn't ask tailscaled. Only
    Tailscale's usual install folder (or the PATH) counts as "installed": one installed elsewhere and not on the
    service's PATH isn't found.
    """
    candidates = [shutil.which("tailscale"), r"C:\Program Files\Tailscale\tailscale.exe",
                  "/Applications/Tailscale.app/Contents/MacOS/Tailscale"]
    tried = set()
    for exe in filter(None, candidates):
        if not Path(exe).is_file():
            continue
        try:
            key = Path(exe).resolve()
        except OSError:
            key = Path(exe)
        if key in tried:  # which() found one of the install locations: don't wait on it twice
            continue
        tried.add(key)
        try:
            run = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=3)
        except subprocess.TimeoutExpired:
            # tailscaled is stuck: every program asks the same one (the Mac's /usr/local/bin/tailscale is a
            # script, not a link, so it isn't seen as the app's own program), and each would wait as long.
            # Its adapter can still be read: that doesn't ask tailscaled.
            break
        except (OSError, subprocess.SubprocessError):
            continue
        if ip := first_tailnet_ip(run.stdout.split()):
            return ip
        if TAILSCALE_OFF.search(run.stdout + run.stderr):  # every program asks the same tailscaled
            return None
    if tried and ON_WINDOWS:  # Tailscale is installed, and didn't say its address
        return windows_tailscale_adapter_ip()
    return None


# What `tailscale ip -4` says when Tailscale is off ("Tailscale is stopped.", "Logged out.", NeedsLogin): then
# an address left on its adapter isn't one the phone can reach.
TAILSCALE_OFF = re.compile(r"stopped|logged out|needslogin|not logged in", re.IGNORECASE)


ON_WINDOWS = os.name == "nt"
# Tailscale's adapter on Windows is called "Tailscale" (description "Tailscale Tunnel"). Its address counts only
# while the adapter is up, so a disconnected Tailscale's leftover address isn't offered.
WINDOWS_TAILSCALE_ADAPTER = ("$a = Get-NetAdapter -Name Tailscale -ErrorAction Stop; "
                             "if ($a.Status -eq 'Up') { (Get-NetIPAddress -InterfaceIndex $a.ifIndex "
                             "-AddressFamily IPv4 -ErrorAction Stop).IPAddress }")


def windows_tailscale_adapter_ip() -> str | None:
    """The 100.64.0.0/10 address on Windows' "Tailscale" network adapter, while that adapter is up, or None."""
    root = os.environ.get("SystemRoot", "")
    # Only a full path with a drive (C:\...) or a network share: a relative one, or "\Users\Public" (which
    # Python before 3.13 counts as absolute), would run powershell.exe from a folder users can write to.
    if not (ntpath.splitdrive(root)[0] and ntpath.isabs(root)):
        root = r"C:\Windows"
    powershell = ntpath.join(root, r"System32\WindowsPowerShell\v1.0\powershell.exe")
    try:
        out = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", WINDOWS_TAILSCALE_ADAPTER],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5).stdout
    except (OSError, subprocess.SubprocessError):  # no PowerShell, or it took too long (1-2 s on tank)
        return None
    return first_tailnet_ip(out.split())


def first_tailnet_ip(texts) -> str | None:
    """The first of these that is an IPv4 address inside Tailscale's range."""
    for t in texts:
        try:
            if (ip := ipaddress.ip_address(t.strip())).version == 4 and ip in TAILNET:
                return str(ip)
        except ValueError:
            continue
    return None


def lan_ip() -> str | None:
    """This computer's address on its own network (192.168.x.x and the like), the one phones on the same Wi-Fi
    reach: the address it would send from toward a private address (nothing is sent). With a Tailscale exit
    node or a subnet route over 10/8, that is the Tailscale address instead; then a private address of this
    computer's own is used, or None if it has none."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
    except OSError:
        return None
    if ipaddress.ip_address(ip) not in TAILNET:
        return ip
    try:
        found = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return None
    for *_rest, (addr, *_port) in found:
        a = ipaddress.ip_address(addr)
        if a.is_private and a not in TAILNET and not a.is_loopback and not a.is_link_local:
            return addr
    return None


def _second_look_by_claude(placed, scanned, measures, info, kind):
    from . import second_look

    return second_look.look(placed, scanned, measures, info, kind)


# The public site stays noindex (CLAUDE.md, deployment rules): on the internet, search engines are always told to
# stay out, and asking otherwise stops the studio before it starts.
PUBLIC_INDEXING_REFUSED = ("--allow-indexing can't be used with --public: the public site always stays hidden from "
                           "search engines (noindex). Start it without --allow-indexing.")


def serve(host: str = "127.0.0.1", port: int = 8765, https: bool = False, public: bool = False,
          data_dir: Path | None = None, allow_indexing: bool | None = None,
          describe_with_claude: bool = False, check_scans_with_claude: bool = False) -> None:
    """Run the site. ``public``: reachable from the internet through a tunnel or
    proxy, so nothing is trusted for being "local" and only the studio key
    opens the studio, and search engines are kept out (``allow_indexing`` True
    with it is refused: PUBLIC_INDEXING_REFUSED). ``describe_with_claude``: a
    description of a shoe typed in the studio is sent to Anthropic's API to be
    read into settings (the typed words only; footwear_choices.py); without it,
    it is read on this computer.
    ``check_scans_with_claude``: each sole scan that passes the studio's own checks
    on arrival is drawn from all sides and the pictures, with its measures, sent
    to Anthropic's API for Claude to say keep or scan again (second_look.py)."""
    def read_only_checkout(what: Path) -> SystemExit:
        return SystemExit(f"can't write {what}: this account may only read the checkout (the Windows service "
                          f"runs as Local Service). Start footscan serve{' --https' if https else ''} once as "
                          f"yourself to make it, then start the service.")

    if public and allow_indexing:  # first: refused before anything is written (.studio_key, .certs)
        raise SystemExit(PUBLIC_INDEXING_REFUSED)
    try:
        studio_key = load_studio_key(ROOT / ".studio_key")
    except PermissionError:
        raise read_only_checkout(ROOT / ".studio_key") from None
    if allow_indexing is None:
        allow_indexing = not public  # on the internet, always hidden from search engines
    cert_fp = None
    if https:
        try:
            cert_path, key_path = ensure_cert(ROOT / ".certs")
        except PermissionError:
            raise read_only_checkout(ROOT / ".certs") from None
        except subprocess.CalledProcessError as e:  # openssl failed: for any reason, so say what it said
            said = (e.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            raise SystemExit(f"openssl couldn't make the certificate in {ROOT / '.certs'}"
                             + (f": {said[-1]}" if said else "") + ". If this is the Windows service (Local "
                             "Service may only read the checkout), start footscan serve --https once as yourself "
                             "to make it.") from None
        cert_fp = cert_fingerprint(cert_path)
    handler = make_handler(data_dir=(data_dir or DATA_DIR).resolve(), studio_key=studio_key,
                           secure_cookie=https or public, local_check=never_local if public else is_loopback,
                           allow_indexing=allow_indexing, public=public, cert_fingerprint=cert_fp,
                           describe_with_claude=describe_with_claude,
                           second_look=_second_look_by_claude if check_scans_with_claude else None, tls=https)
    ctx = None
    if https:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert_path, key_path)
    httpd = StudioServer((host, port), handler, ssl_context=ctx)
    scheme = "https" if https else "http"
    print("footscan - NOT a medical device", flush=True)
    if check_scans_with_claude:
        print("Claude looks at each sole scan that passes the studio's checks (--check-scans-with-claude)"
              + ("" if os.environ.get("ANTHROPIC_API_KEY") else ": no ANTHROPIC_API_KEY is set here, so unless the "
                 "anthropic package finds another sign-in, every scan is kept without a look"), flush=True)
    if public:
        print("PUBLIC MODE: the studio opens only with the studio key, even on this computer.")
        print(f"studio link (keep private): <your public address>/studio/?key={studio_key}")
    print(f"studio on this computer: {scheme}://localhost:{port}/studio/" + (f"?key={studio_key}" if public else ""))
    if host == "0.0.0.0" and (ip := lan_ip()):
        print(f"scan page for phones on this Wi-Fi: {scheme}://{ip}:{port}/")
        print(f"studio on YOUR phone (keep this private): {scheme}://{ip}:{port}/studio/?key={studio_key}")
    else:
        print(f"scan page: {scheme}://localhost:{port}/")
    # the same answer the connect code gives (and its cache), also with no Wi-Fi address
    if https and host in ("0.0.0.0", "::") and (ts := handler.tailnet_cached()):
        print(f"over Tailscale, from anywhere (the connect code includes it): {scheme}://{ts}:{port}/")
    print("", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
