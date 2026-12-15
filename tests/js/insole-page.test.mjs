// The insole's 3-D page (web/assets/insole-page.js) when there's no insole to show: why, in the studio's words, and
// where to go next, each sentence ended once. And when there is one: its downloads under the safety note, the TPU
// project's taken from the insole.json the page renders and nothing else.
import assert from "node:assert/strict";
import { test } from "node:test";

// Load the page against a studio that answers every file with ``status`` and ``body``: what the page then says
async function pageSays(status, body, tag) {
  const root = { innerHTML: "" };
  const els = { root, back: { innerHTML: "" }, title: { textContent: "" } };
  globalThis.document = { getElementById: (id) => els[id] ?? null };
  globalThis.location = { search: "?capture=c1" };
  globalThis.fetch = async () => ({
    ok: false, status, statusText: "", redirected: false,
    headers: { get: () => "application/json" }, json: async () => body,
  });
  await import(`../../web/assets/insole-page.js?${tag}`);
  for (let i = 0; i < 20 && !root.innerHTML; i++) await new Promise((r) => setTimeout(r, 5));
  return root.innerHTML.replace(/<\/?(p|div|ol|li)\b[^>]*>/g, " ").replace(/<[^>]+>/g, "").replace(/&#39;/g, "'").replace(/\s+/g, " ").trim();
}

test("a rolled forefoot's insole says to scan again, once, and never to make the insole first", async () => {
  const said = await pageSays(409, { error: "No insole from this scan: the forefoot was rolled onto one edge. Scan this foot again." }, "rolled");
  assert.equal(said, "Couldn't show it: No insole from this scan: the forefoot was rolled onto one edge. Scan this foot again. "
    + "Its card is in the research library.");
  assert.ok(!said.includes(".."));
});

test("a rolled forefoot's words in parts are shown as the library's card shows them: what to do first, then the steps", async () => {
  const said = await pageSays(409, { error: "No insole from this scan: … keep still.", rescan: {
    headline: "No insole from this scan: the forefoot was rolled onto one edge. Scan this foot again.",
    detail: "One side of the ball of the foot is 16 mm higher than the other.", steps: ["Relax the ankle."] } }, "parts");
  assert.equal(said, "No insole from this scan: the forefoot was rolled onto one edge. Scan this foot again. "
    + "One side of the ball of the foot is 16 mm higher than the other. No printed shoe is made from it either. "
    + "Before scanning again: Relax the ankle. Its card is in the research library.");
});

test("with no insole made yet, the page says to make it from the library", async () => {
  const said = await pageSays(404, { error: "not found" }, "none");
  assert.equal(said, "Couldn't show it: no insole has been made for this scan yet. Make the insole from the research library first.");
});

// A made insole. The preview files are one triangle in viewer.bin's format (viewer-math.js parseViewerBin: "FSV1",
// vertex and face counts, flags 0 for no colours, float32 positions, uint32 indices). WebGL isn't there in node, so
// the page says it can't show 3-D where the canvas was; everything above the canvas, the downloads included, is drawn
// before that.
function oneTriangleBin() {
  const buf = new ArrayBuffer(16 + 9 * 4 + 3 * 4);
  new Uint8Array(buf, 0, 4).set([..."FSV1"].map((c) => c.charCodeAt(0)));
  const dv = new DataView(buf);
  dv.setUint32(4, 3, true);
  dv.setUint32(8, 1, true);
  dv.setUint32(12, 0, true);
  new Float32Array(buf, 16, 9).set([0, 0, 0, 100, 0, 0, 0, 40, 0]);
  new Uint32Array(buf, 52, 3).set([0, 1, 2]);
  return buf;
}

const REPORT = { foot: "left", length_mm: 262, width_mm: 96, max_fill_mm: 11.4, sole: { seen: 0.93 },
  bed_fit: { how: "flat, heel toward the front" }, params: { relief_mm: 1 }, warnings: [] };
const BASE = "/api/captures/c1/insole/";

// Load the page against a studio that has made the insole ``report`` describes: what the page drew and fetched
async function madeInsole(report, tag) {
  const root = { innerHTML: "" };
  const canvas = { getContext: () => null, replaceWith(el) { canvas.replacedWith = el; } };
  const els = { root, back: { innerHTML: "" }, title: { textContent: "" }, canvas };
  globalThis.document = { getElementById: (id) => els[id] ?? null, createElement: (name) => ({ name }) };
  globalThis.location = { search: "?capture=c1" };
  const fetched = [];
  globalThis.fetch = async (url) => {
    fetched.push(String(url));
    const ok = (more) => ({ ok: true, status: 200, statusText: "OK", redirected: false, ...more });
    if (String(url) === `${BASE}insole.json`) return ok({ headers: { get: () => "application/json" }, json: async () => report });
    if (String(url).endsWith(".bin")) return ok({ headers: { get: () => "application/octet-stream" }, arrayBuffer: async () => oneTriangleBin() });
    return { ok: false, status: 404, statusText: "", redirected: false, headers: { get: () => "application/json" }, json: async () => ({}) };
  };
  await import(`../../web/assets/insole-page.js?${tag}`);
  for (let i = 0; i < 40 && !canvas.replacedWith; i++) await new Promise((r) => setTimeout(r, 5));
  const html = root.innerHTML;
  // blocks apart by a space, links and bold run into their sentence
  const text = html.replace(/<\/?(p|div|section|ul|ol|li|dl|dt|dd)\b[^>]*>/g, " ").replace(/<[^>]+>/g, "")
    .replace(/&#39;/g, "'").replace(/\s+/g, " ").trim();
  return { html, text, fetched, title: els.title.textContent, canvas };
}

test("a made insole's TPU project is the main download, below the safety note, for that insole.json's own id only", async () => {
  const id = "9f86d081884c7d65";
  const tpu = { file: "insole-tpu.3mf", id, printer: "Bambu Lab P1S", process: "0.20mm Standard @BBL P1S",
    filament: "Generic TPU 95A", bed_type: "Textured PEI Plate", firm_infill_pct: 40, base_infill_pct: 15 };
  const { html, text, fetched, title, canvas } = await madeInsole({ ...REPORT, tpu_project: tpu }, "tpu");
  assert.equal(title, "Left first-fit insole");
  assert.ok(canvas.replacedWith, "the page got as far as the 3-D view");
  // (a) the safety note comes before every download link
  const note = html.indexOf('class="callout warn safety-note"');
  const downloads = [...html.matchAll(new RegExp(`href="${BASE}`, "g"))].map((m) => m.index);
  assert.ok(note > 0 && downloads.length >= 5, html);
  assert.ok(downloads.every((at) => at > note), "the safety note comes before every download");
  // (b) the main button is the TPU project, and its v is this insole.json's id
  const main = [...html.matchAll(/<a class="btn" href="([^"]*)"[^>]*>(.*?)<\/a>/g)];
  assert.equal(main.length, 1);
  assert.equal(main[0][2], "TPU project for Bambu Studio (firm arch zone)");
  const href = new URL(main[0][1], "http://studio");
  assert.equal(href.pathname, `${BASE}insole-tpu.3mf`);
  assert.equal(href.searchParams.get("v"), id);
  assert.match(html, /<a class="btn secondary" href="\/api\/captures\/c1\/insole\/insole\.3mf">Plain 3MF \(one infill\)<\/a>/);
  assert.ok(!html.includes("3D preview</a>"), "no button to the page it is");
  assert.ok(text.includes("TPU project: opens in Bambu Studio set up for the Bambu Lab P1S and Generic TPU 95A; the firm arch "
    + "zone prints at 40% infill, the rest at 15%."), text);
  // (c) nothing fetched but the insole.json it renders and the preview's .bin files: no listing, no HEAD on the project
  assert.deepEqual(fetched, [`${BASE}insole.json`, `${BASE}insole-preview.bin`, `${BASE}insole-preview-sole.bin`]);
});

test("an insole made before TPU projects shows the plain 3MF as the main download and says to remake it from the library", async () => {
  const { html, text, fetched } = await madeInsole({ ...REPORT }, "legacy");
  assert.ok(!html.includes("TPU project for Bambu Studio") && !html.includes("insole-tpu.3mf"), html);
  assert.match(html, /<a class="btn" href="\/api\/captures\/c1\/insole\/insole\.3mf">Plain 3MF \(one infill\)<\/a>/);
  assert.ok(html.indexOf('class="callout warn safety-note"') < html.indexOf(`href="${BASE}`));
  assert.ok(text.includes("This insole was made before the studio wrote a TPU project. The plain 3MF prints at one infill, "
    + "with no firm arch zone: remake it from its card in the research library."), text);
  assert.match(html, /<a href="\/studio\/captures\.html#c1">research library<\/a>/);
  assert.deepEqual(fetched, [`${BASE}insole.json`, `${BASE}insole-preview.bin`, `${BASE}insole-preview-sole.bin`]);
});

test("an insole whose TPU project failed says why, in warning colour, with the plain 3MF as the main download", async () => {
  const { html, text } = await madeInsole({ ...REPORT, tpu_project: { error: "the TPU filament profile is missing" } }, "failed");
  assert.ok(!html.includes("insole-tpu.3mf"), html);
  assert.match(html, /<a class="btn" href="\/api\/captures\/c1\/insole\/insole\.3mf">Plain 3MF \(one infill\)<\/a>/);
  assert.ok(text.includes("No TPU project: The TPU filament profile is missing. The plain 3MF prints at one infill, "
    + "with no firm arch zone."), text);
  assert.match(html, /<p class="hint" style="[^"]*color:var\(--warn\)">No TPU project:/);
});
