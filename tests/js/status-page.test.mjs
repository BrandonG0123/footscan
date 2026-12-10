import assert from "node:assert/strict";
import { test } from "node:test";

import { appRows, duration, errorsHtml, errorsText, notes, size, statusHtml, titleFor } from "../../web/assets/status-page.js";

const OK = {
  checkout: { commit: "36cc2ef", branch: "main" },
  data: { disk: { free_bytes: 200 * 1024 ** 3, total_bytes: 900 * 1024 ** 3, low: false }, insoles_out_of_date: 0 },
  claude: { check_scans: false, describe_shoes: false, api_key_set: false },
};

test("sizes and times read as a person says them", () => {
  assert.equal(size(200 * 1024 ** 3), "200 GB");
  assert.equal(size(5.5 * 1024 ** 3), "5.5 GB");
  assert.equal(size(300 * 1024 ** 2), "300 MB");
  assert.equal(duration(90), "1 min");
  assert.equal(duration(3 * 3600 + 120), "3 h 2 min");
  assert.equal(duration(2 * 86400 + 5 * 3600), "2 d 5 h");
});

test("a healthy studio has nothing to say", () => {
  assert.deepEqual(notes(OK), []);
});

test("a nearly full disk, insoles to make again and Claude on without a key are each said", () => {
  const st = structuredClone(OK);
  st.data.disk.low = true;
  st.data.insoles_out_of_date = 2;
  st.claude = { check_scans: true, describe_shoes: false, api_key_set: false };
  const n = notes(st);
  assert.equal(n.length, 3);
  assert.match(n[0], /nearly full/);
  assert.match(n[1], /^2 insoles can't be downloaded/);
  assert.match(n[2], /no ANTHROPIC_API_KEY/);
});

test("insoles from rolled forefoots' scans are said apart: scan that foot again, never make them again", () => {
  const st = structuredClone(OK);
  st.data.insoles_to_scan_again = 1;
  const n = notes(st);
  assert.equal(n.length, 1);
  // the count takes both reasons without saying which: neither is said as found (no "the forefoot was rolled")
  assert.match(n[0], /^1 insole can't be downloaded: either the sole scan's forefoot was rolled onto one edge, or its 3D model is a photo reconstruction, which is never checked for a rolled forefoot, so scan that foot again \(the old scan stays in the library\)/);
  assert.ok(!n[0].includes("made again"));
});

test("sole scans Make insole refused are counted apart from insoles: to take again, or to make again once prepared another way", () => {
  const st = structuredClone(OK);
  st.data.scans_to_take_again = 1;
  let n = notes(st);
  assert.equal(n.length, 1);
  // the count takes a photo reconstruction marked as a sole scan too (refused "standing"): the note names both reasons
  // and one with nothing tried yet: "made no insole" would say one was tried
  assert.match(n[0], /^1 scan to take again, with no insole made from it \(refused, failed, or none tried yet\): either the sole scan's forefoot was rolled onto one edge, or its 3D model is a photo reconstruction, which is never checked for a rolled forefoot, so scan that foot again/);
  assert.ok(!n[0].includes("made no insole"));
  assert.ok(!/: the (sole scan's )?forefoot was rolled/.test(n[0]));
  assert.ok(!n[0].includes("insole can't be downloaded"));
  st.data.scans_to_take_again = 0;
  st.data.scans_to_make_again = 2;
  n = notes(st);
  assert.equal(n.length, 1);
  assert.match(n[0], /^2 sole scans Make insole refused are prepared another way since: make the insole again/);
  Object.assign(st, { started: "2026-11-25T08:00:00", up_s: 60, python: "3.12", system: "Windows 11", sole_scan_preparation: "x",
    search_engines: "kept out (noindex)", address: { host: "127.0.0.1", port: 8766, https: false, public: false, phones_can_connect: false, tailscale: [] } });
  Object.assign(st.data, { folder: "d", captures: 3, sole_scans: 3, insoles: 2, scans_to_take_again: 1, shoes_saved: 0, submissions: 0 });
  const html = statusHtml(st);
  assert.match(html, /Sole scans<\/dt><dd>3 \(<a href="\/studio\/captures.html\?attention=1">2 to make the insole again<\/a>\)<\/dd>/);
  assert.match(html, /Insoles<\/dt><dd>2<\/dd>/);
});

test("scans to take again are counted on their own row, never beside the sole scans' total, which counts imported sole scans only", () => {
  // as server.status counts them: a photo reconstruction marked as a sole scan with nothing tried (standing_rescan)
  // is a scan to take again but not one of sole_scans (imported sole scans only)
  const st = structuredClone(OK);
  Object.assign(st, { started: "2026-11-25T08:00:00", up_s: 60, python: "3.12", system: "Linux", sole_scan_preparation: "x",
    search_engines: "kept out (noindex)", address: { host: "127.0.0.1", port: 8766, https: false, public: false, phones_can_connect: false, tailscale: [] } });
  Object.assign(st.data, { folder: "d", captures: 1, sole_scans: 0, insoles: 0, scans_to_take_again: 1, shoes_saved: 0, submissions: 0 });
  const html = statusHtml(st);
  assert.match(html, /Sole scans<\/dt><dd>0<\/dd>/);
  assert.ok(!html.includes("to take again)"), "no \"0 (1 to take again)\"");
  // its own row, linking the library's Show only these, as the out-of-date count does
  assert.match(html, /Scans to take again<\/dt><dd><a href="\/studio\/captures.html\?attention=1">1<\/a> \(no insole made from it\)<\/dd>/);
  st.data.scans_to_take_again = 0;
  assert.match(statusHtml(st), /Scans to take again<\/dt><dd>none<\/dd>/);
});

test("an app turned away for a wrong key since it last got in is told to scan the connect code again", () => {
  const reached = { at: "2026-11-25T09:00:00", address: "100.101.1.2", network: "Tailscale", asked: "connection test" };
  const wrong = { at: "2026-11-25T09:30:00", address: "192.168.11.40", network: "home network", asked: "connection test" };
  const st = structuredClone(OK);
  st.app = { reached, wrong_key: wrong, latest: "wrong_key" };
  const n = notes(st);
  assert.equal(n.length, 1);
  assert.match(n[0], /doesn't match .*over home network.*Scan the connect code again/);
  // got in again since (in the same second, too: the order is the studio's, not the clock's)
  st.app = { reached: { ...reached, at: wrong.at }, wrong_key: wrong, latest: "reached" };
  assert.deepEqual(notes(st), []);
  st.app = { reached: null, wrong_key: wrong, latest: "wrong_key" };
  assert.equal(notes(st).length, 1);
});

test("the app's rows say never until it has asked, and escape what they show", () => {
  assert.deepEqual(appRows({}).map((r) => r[1]), ["never", "never"]);
  const [row] = appRows({ reached: { at: "2026-11-25T09:00:00", address: "<b>", network: "Tailscale", asked: "connection test" } });
  assert.match(row[1], /2026-11-25 09:00:00.*connection test, over Tailscale \(&#60;b&#62;\)/);
});

test("unexpected errors are listed escaped, and their count is a note", () => {
  assert.match(errorsHtml([]), /None since the studio started/);
  const e = { at: "2026-11-25T09:00:00", request: "GET /api/captures", error: "RuntimeError: <b>", code: "server.py:12 (route)" };
  const html = errorsHtml([e]);
  assert.match(html, /2026-11-25 09:00:00 · GET \/api\/captures/);
  assert.ok(html.includes("RuntimeError: &#60;b&#62;") && !html.includes("<b>"));
  const st = structuredClone(OK);
  st.recent_errors = [e, e];
  assert.match(notes(st)[0], /^2 requests hit a problem/);
});

test("the Status page says which 3-D model is being built, escaped, or that none is", () => {
  const st = {
    ...structuredClone(OK), started: "2026-11-25T08:00:00", up_s: 60, python: "3.12", system: "Windows 11",
    sole_scan_preparation: "sole_up-7", search_engines: "kept out (noindex)",
    address: { host: "0.0.0.0", port: 8766, https: true, public: false, phones_can_connect: true, tailscale: [] },
  };
  Object.assign(st.data, { folder: "C:/srv/footscan/data", captures: 3, sole_scans: 1, insoles: 1, shoes_saved: 0, submissions: 0 });
  assert.match(statusHtml(st), /3D model being built<\/dt><dd>none \(one is built at a time\)/);
  assert.match(statusHtml(st), /Newest capture<\/dt><dd class="mono">none yet/);
  st.data.newest_capture = { id: "LIDAR_<x>", created: "2026-11-25T09:00:00" };
  assert.match(statusHtml(st), /href="\/studio\/captures.html#LIDAR_%3Cx%3E">LIDAR_&#60;x&#62;<\/a><br><span class="muted">2026-11-25 09:00:00/);
  st.working = { model_being_built: "captures/<b>" };
  assert.match(statusHtml(st), /3D model being built<\/dt><dd class="mono">captures\/&#60;b&#62;/);
});

test("the tab's title carries how many notes there are, and drops the count once there are none", () => {
  assert.equal(titleFor(2, "Status · Studio"), "(2) Status · Studio");
  assert.equal(titleFor(1, "(2) Status · Studio"), "(1) Status · Studio");
  assert.equal(titleFor(0, "(1) Status · Studio"), "Status · Studio");
  assert.equal(titleFor("!", "(1) Status · Studio"), "(!) Status · Studio");  // couldn't ask the studio
  assert.equal(titleFor(0, "(!) Status · Studio"), "Status · Studio");
});

test("the unexpected errors copy as plain text, with the code version they happened on", () => {
  const e = { at: "2026-11-25T09:00:00", request: "GET /api/captures", error: "RuntimeError: <b>", code: "server.py:12 (route)" };
  assert.equal(errorsText([e], "918345d"),
    "footscan studio at 918345d: unexpected errors, newest first\n2026-11-25 09:00:00  GET /api/captures\n  RuntimeError: <b>\n  server.py:12 (route)");
  assert.match(errorsHtml([e]), /id="copy-errors"/);
  assert.doesNotMatch(errorsHtml([]), /copy-errors/);
});
