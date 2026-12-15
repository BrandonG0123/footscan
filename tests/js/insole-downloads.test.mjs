// A made insole's download row (web/assets/insole-downloads.js), as the library's card and the 3D preview both draw
// it: the TPU project first when the studio wrote one, else the plain 3MF and an honest line saying why not.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { insoleDownloadsHtml, tpuProjectState } from "../../web/assets/insole-downloads.js";

const BASE = "/api/captures/c1/insole/";
const PREVIEW = "/studio/insole.html?capture=c1";
const ID = "3f9a0c5be17d42a8";
const PROJECT = { file: "insole-tpu.3mf", id: ID, printer: "Bambu Lab P1S", process: "0.20mm Standard @BBL P1S",
  filament: "Generic TPU 95A", bed_type: "Textured PEI Plate", firm_infill_pct: 40, base_infill_pct: 15 };
const UNREADABLE = "No TPU project: The studio's record of the TPU project can't be read. "
  + "The plain 3MF prints at one infill, with no firm arch zone.";

// The row's links in order ({cls, href, text}), and the hint after it as plain text
function read(html) {
  const end = html.indexOf("</p>");
  const row = html.slice(0, end);
  const links = [...row.matchAll(/<a class="([^"]*)" href="([^"]*)"[^>]*>(.*?)<\/a>/g)]
    .map(([, cls, href, text]) => ({ cls, href, text }));
  const hintHtml = html.slice(end + 4);
  const hint = hintHtml.replace(/<[^>]+>/g, "").replace(/&#39;/g, "'").replace(/\s+/g, " ").trim();
  return { row, links, hintHtml, hint };
}
const primary = (links) => links.filter((l) => l.cls === "btn");

test("with a TPU project and a firm arch zone, the project is the one main button and the plain 3MF says one infill", () => {
  const { links, hint, hintHtml } = read(insoleDownloadsHtml(BASE, PROJECT, { preview: PREVIEW }));
  assert.deepEqual(links.map((l) => l.text), ["TPU project for Bambu Studio (firm arch zone)", "3D preview", "Summary sheet",
    "Print notes", "Plain 3MF (one infill)", "STL"]);
  assert.deepEqual(primary(links).map((l) => l.text), ["TPU project for Bambu Studio (firm arch zone)"]);
  assert.equal(links[0].cls, "btn");
  assert.equal(links[0].href, `${BASE}insole-tpu.3mf?v=${ID}`);
  assert.equal(links[1].href, PREVIEW);
  assert.deepEqual(links[4], { cls: "btn secondary", href: `${BASE}insole.3mf`, text: "Plain 3MF (one infill)" });
  assert.equal(links[5].href, `${BASE}insole.stl`);
  assert.equal(hint, "TPU project: opens in Bambu Studio set up for the Bambu Lab P1S and Generic TPU 95A; the firm arch "
    + "zone prints at 40% infill, the rest at 15%. The plain 3MF and the STL are the shape only: one infill throughout, "
    + "no firm arch zone.");
  assert.ok(!hintHtml.includes("--warn"), "a project that was written isn't a warning");
});

test("with a TPU project but no firm arch zone, the label and the line say nothing of a zone it doesn't have", () => {
  const { links, hint } = read(insoleDownloadsHtml(BASE, { ...PROJECT, firm_infill_pct: null }, { preview: PREVIEW }));
  assert.deepEqual(primary(links).map((l) => l.text), ["TPU project for Bambu Studio"]);
  assert.equal(links[0].href, `${BASE}insole-tpu.3mf?v=${ID}`);
  assert.ok(links.some((l) => l.cls === "btn secondary" && l.text === "Plain 3MF (one infill)"));
  assert.equal(hint, "TPU project: opens in Bambu Studio set up for the Bambu Lab P1S and Generic TPU 95A. The plain 3MF "
    + "and the STL are the shape only: one infill throughout, no firm arch zone.");
});

test("the project's link carries its id, encoded, on the capture's own (encoded) address", () => {
  const base = `/api/captures/${encodeURIComponent("c 1&2")}/insole/`;
  const id = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";   // 64 hex: the longest taken
  const { links } = read(insoleDownloadsHtml(base, { ...PROJECT, id }));
  assert.equal(base, "/api/captures/c%201%262/insole/");
  assert.equal(links[0].href, `${base}insole-tpu.3mf?v=${encodeURIComponent(id)}`);
  assert.equal(new URLSearchParams(links[0].href.split("?")[1]).get("v"), id);
});

test("on the preview the project's row has no 3D preview button (it is that page)", () => {
  const { links } = read(insoleDownloadsHtml(BASE, PROJECT, { remake: "library" }));
  assert.deepEqual(links.map((l) => l.text), ["TPU project for Bambu Studio (firm arch zone)", "Summary sheet", "Print notes",
    "Plain 3MF (one infill)", "STL"]);
});

test("a legacy insole's card has no TPU link: the plain 3MF is the main button, and Remake insole gets the project", () => {
  for (const tpu of [undefined, null]) {
    const html = insoleDownloadsHtml(BASE, tpu, { preview: PREVIEW });
    const { links, hint, hintHtml } = read(html);
    assert.deepEqual(links.map((l) => l.text), ["Plain 3MF (one infill)", "3D preview", "Summary sheet", "Print notes", "STL"]);
    assert.deepEqual(primary(links), [{ cls: "btn", href: `${BASE}insole.3mf`, text: "Plain 3MF (one infill)" }]);
    assert.ok(!html.includes("TPU project for Bambu Studio") && !html.includes("insole-tpu.3mf"), String(tpu));
    assert.equal(hint, "This insole was made before the studio wrote a TPU project. The plain 3MF prints at one infill, "
      + "with no firm arch zone: press Remake insole to get the project that carries it.");
    assert.ok(!hintHtml.includes("--warn"));
  }
});

test("a legacy insole's preview sends you to its card in the research library to remake it", () => {
  const html = insoleDownloadsHtml(BASE, undefined, { remake: "library" });
  const { links, hint, hintHtml } = read(html);
  assert.deepEqual(links.map((l) => l.text), ["Plain 3MF (one infill)", "Summary sheet", "Print notes", "STL"]);
  assert.equal(primary(links)[0].text, "Plain 3MF (one infill)");
  assert.ok(!html.includes("insole-tpu.3mf"));
  assert.equal(hint, "This insole was made before the studio wrote a TPU project. The plain 3MF prints at one infill, "
    + "with no firm arch zone: remake it from its card in the research library.");
  assert.match(hintHtml, /<a href="\/studio\/captures\.html#c1">research library<\/a>\.<\/p>/);
  assert.ok(!hint.includes("press Remake insole"), "the preview page has no Remake insole button");
});

test("a failed TPU project: no TPU link, the plain 3MF is main, and the studio's reason as one sentence in warning colour", () => {
  for (const [error, said] of [
    ["the TPU printer profile is missing from this studio", "The TPU printer profile is missing from this studio."],
    ["  The project couldn't be written: disk full.  ", "The project couldn't be written: disk full."],
    ["no Bambu profiles found!", "No Bambu profiles found!"],
    ["the slicer settings didn't load..", "The slicer settings didn't load."],
  ]) {
    const html = insoleDownloadsHtml(BASE, { error }, { preview: PREVIEW });
    const { links, hint, hintHtml } = read(html);
    assert.deepEqual(primary(links), [{ cls: "btn", href: `${BASE}insole.3mf`, text: "Plain 3MF (one infill)" }]);
    assert.ok(!html.includes("TPU project for Bambu Studio") && !html.includes("insole-tpu.3mf"), error);
    assert.equal(hint, `No TPU project: ${said} The plain 3MF prints at one infill, with no firm arch zone.`);
    assert.match(hintHtml, /^\s*<p class="hint" style="[^"]*color:var\(--warn\)">/);
  }
});

test("a record that can't be read is shown as failed, in the studio's words, never as a TPU link", () => {
  const bad = [
    {}, "insole-tpu.3mf", [PROJECT], 42, { error: 7 }, { error: "  " },
    { ...PROJECT, id: undefined }, { ...PROJECT, id: 12345678 }, { ...PROJECT, id: "abc" },           // no id, a number, too short
    { ...PROJECT, id: "3F9A0C5BE17D42A8" }, { ...PROJECT, id: `${ID}"><script>` }, { ...PROJECT, id: "a".repeat(65) },
    { ...PROJECT, printer: 5 }, { ...PROJECT, filament: null }, { ...PROJECT, base_infill_pct: "15" },
    { ...PROJECT, base_infill_pct: undefined }, { ...PROJECT, firm_infill_pct: "40" }, { ...PROJECT, firm_infill_pct: 400 },
  ];
  for (const tpu of bad) {
    const html = insoleDownloadsHtml(BASE, tpu, { preview: PREVIEW });
    const { links, hint, hintHtml } = read(html);
    const what = JSON.stringify(tpu);
    assert.deepEqual(primary(links).map((l) => l.text), ["Plain 3MF (one infill)"], what);
    assert.ok(!html.includes("TPU project for Bambu Studio") && !html.includes("insole-tpu.3mf"), what);
    assert.equal(hint, UNREADABLE, what);
    assert.match(hintHtml, /color:var\(--warn\)/, what);
    assert.equal(tpuProjectState(tpu).kind, "failed", what);
  }
});

// PROJECT with one field taken out altogether (not set to undefined: the key is gone, as in a JSON record without it)
function without(key) {
  const { [key]: _gone, ...rest } = PROJECT;
  return rest;
}

test("every field of the project's record is checked: a missing, mistyped or out-of-range one is never a TPU link", () => {
  const bad = {
    "file false": { ...PROJECT, file: false },
    "file missing": without("file"),
    "file another name": { ...PROJECT, file: "insole.3mf" },
    "file empty": { ...PROJECT, file: "" },
    "process a number": { ...PROJECT, process: 42 },
    "process missing": without("process"),
    "process blank": { ...PROJECT, process: "   " },
    "bed_type missing": without("bed_type"),
    "bed_type null": { ...PROJECT, bed_type: null },
    "bed_type an object": { ...PROJECT, bed_type: { name: "Textured PEI Plate" } },
    "printer missing": without("printer"),
    "filament missing": without("filament"),
    "firm_infill_pct missing": without("firm_infill_pct"),
    "firm_infill_pct undefined": { ...PROJECT, firm_infill_pct: undefined },
    "firm_infill_pct fractional": { ...PROJECT, firm_infill_pct: 40.5 },
    "firm_infill_pct negative": { ...PROJECT, firm_infill_pct: -10 },
    "firm_infill_pct true": { ...PROJECT, firm_infill_pct: true },
    "base_infill_pct missing": without("base_infill_pct"),
    "base_infill_pct fractional": { ...PROJECT, base_infill_pct: 15.5 },
    "base_infill_pct over 100": { ...PROJECT, base_infill_pct: 101 },
    "base_infill_pct null": { ...PROJECT, base_infill_pct: null },
    "base_infill_pct infinite": { ...PROJECT, base_infill_pct: Infinity },
  };
  for (const [what, tpu] of Object.entries(bad)) {
    assert.deepEqual(tpuProjectState(tpu), { kind: "failed", error: "the studio's record of the TPU project can't be read" },
      what);
    const html = insoleDownloadsHtml(BASE, tpu, { preview: PREVIEW });
    const { links, hint, hintHtml } = read(html);
    assert.deepEqual(primary(links), [{ cls: "btn", href: `${BASE}insole.3mf`, text: "Plain 3MF (one infill)" }], what);
    assert.ok(!html.includes("TPU project for Bambu Studio") && !html.includes("insole-tpu.3mf"), what);
    assert.equal(hint, UNREADABLE, what);
    assert.match(hintHtml, /color:var\(--warn\)/, what);
  }
});

test("a whole record at the edges of what the studio writes is still the TPU project", () => {
  for (const [firm, base, label] of [
    [100, 15, "TPU project for Bambu Studio (firm arch zone)"],
    [0, 0, "TPU project for Bambu Studio (firm arch zone)"],
    [null, 100, "TPU project for Bambu Studio"],
  ]) {
    const tpu = { ...PROJECT, firm_infill_pct: firm, base_infill_pct: base };
    assert.equal(tpuProjectState(tpu).kind, "present", JSON.stringify(tpu));
    const { links } = read(insoleDownloadsHtml(BASE, tpu));
    assert.deepEqual(primary(links).map((l) => l.text), [label]);
  }
});

test("a record with an error is failed even when it also carries a project's fields", () => {
  const tpu = { ...PROJECT, error: "the project was written but its check failed" };
  assert.deepEqual(tpuProjectState(tpu), { kind: "failed", error: "the project was written but its check failed" });
  const html = insoleDownloadsHtml(BASE, tpu);
  assert.ok(!html.includes("insole-tpu.3mf"), html);
});

test("the studio's words are escaped: a hostile reason, printer or filament is shown as text, never as markup", () => {
  const hostile = `<img src=x onerror="alert(1)"> & 'quoted'`;
  const failed = insoleDownloadsHtml(BASE, { error: hostile });
  assert.ok(!failed.includes("<img"), failed);
  assert.ok(failed.includes("&#60;img src=x onerror=&#34;alert(1)&#34;&#62; &#38; &#39;quoted&#39;."), failed);
  const present = insoleDownloadsHtml(BASE, { ...PROJECT, printer: "<b>P1S</b>", filament: `TPU" onclick="x` });
  assert.ok(!present.includes("<b>") && !present.includes(`" onclick=`), present);
  assert.ok(present.includes("&#60;b&#62;P1S&#60;/b&#62;") && present.includes("TPU&#34; onclick=&#34;x"), present);
  const capture = insoleDownloadsHtml(`/api/captures/${encodeURIComponent(`"><i>`)}/insole/`, undefined, { remake: "library" });
  assert.ok(!capture.includes("<i>"), capture);
});

test("no state ends a sentence twice", () => {
  const states = [PROJECT, { ...PROJECT, firm_infill_pct: null }, undefined, null, { error: "it failed." },
    { error: "it failed" }, { error: "it failed..." }, {}, { id: "zz" }];
  for (const tpu of states) {
    for (const remake of ["card", "library"]) {
      const { hint } = read(insoleDownloadsHtml(BASE, tpu, { preview: PREVIEW, remake }));
      assert.ok(!/\.\s*\./.test(hint), `${JSON.stringify(tpu)} (${remake}): ${hint}`);
      assert.ok(!/[!?]\./.test(hint), `${JSON.stringify(tpu)} (${remake}): ${hint}`);
    }
  }
});

// The library's card (captures-page.js runs only in a page: it imports /assets/... by its served path, so it is
// read as text here, as import-page.test.mjs does): the safety note, then this row, for a made insole only.
test("the library's card draws the safety note, then the shared row with its insole's tpu_project and its 3D preview", () => {
  const page = readFileSync(new URL("../../web/assets/captures-page.js", import.meta.url), "utf8");
  assert.match(page, /^import \{ insoleDownloadsHtml \} from "\/assets\/insole-downloads\.js";$/m);
  const start = page.indexOf("function insoleHtml(");
  const fn = page.slice(start, page.indexOf("\nfunction ", start + 1));
  const call = fn.indexOf("insoleDownloadsHtml(base, r.tpu_project, { preview: `/studio/insole.html?capture=${encodeURIComponent(id)}` })");
  assert.ok(call > 0, "insoleHtml draws the shared row with r.tpu_project and the 3D preview's link");
  assert.ok(fn.indexOf("${safetyNote(") > 0 && fn.indexOf("${safetyNote(") < call, "the safety note comes before the row");
  // the stale, error and rescan answers come before any download, and show none
  const made = fn.indexOf("const base");
  assert.ok(made > 0 && fn.slice(0, made).match(/return /g).length === 3 && !fn.slice(0, made).includes("insole.3mf"));
  // the row is the only download markup left on the card
  assert.ok(!fn.includes('href="${base}insole.3mf"') && !fn.includes("3D preview</a>"));
});

test("the 3D preview draws the safety note, then the shared row from its own insole.json, sending Remake to the library", () => {
  const page = readFileSync(new URL("../../web/assets/insole-page.js", import.meta.url), "utf8");
  assert.match(page, /^import \{ insoleDownloadsHtml \} from "\.\/insole-downloads\.js";$/m);
  const call = page.indexOf('${insoleDownloadsHtml(base, report.tpu_project, { remake: "library" })}');
  assert.ok(call > 0 && page.indexOf("${safetyNote(") < call);
  assert.ok(!page.includes('href="${base}insole.3mf"'));
});
