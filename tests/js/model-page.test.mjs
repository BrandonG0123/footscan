import assert from "node:assert/strict";
import { test } from "node:test";

const realSetTimeout = globalThis.setTimeout;  // a test that stands in for it puts it back

// Just enough of a page for model-page.js: elements by id, each remembering what was written into it and how
// often, and an element found inside whatever HTML holds its id.
function fakePage() {
  const els = new Map();
  const el = (id) => {
    if (!els.has(id)) {
      let html = "";
      els.set(id, {
        writes: 0, textContent: "", addEventListener() {},
        get innerHTML() { return html; },
        set innerHTML(v) { html = v; this.writes += 1; },
      });
    }
    return els.get(id);
  };
  for (const id of ["root", "calipers", "root-rest", "title", "back"]) el(id);
  return {
    els,
    getElementById: (id) => els.get(id) ?? ([...els.values()].some((e) => e.innerHTML.includes(`id="${id}"`)) ? el(id) : null),
  };
}

test("readings typed into the caliper form while a model builds aren't wiped by the page's redraw", async () => {
  const page = fakePage();
  globalThis.document = page;
  globalThis.location = { search: "?capture=cal-1", href: "http://localhost/studio/model.html?capture=cal-1" };
  const json = (obj) => new Response(JSON.stringify(obj), { status: 200, headers: { "Content-Type": "application/json" } });
  let builds = 0;
  globalThis.fetch = async (url) => {
    if (String(url).endsWith("/recon")) return json(builds++ ? { state: "done" } : { state: "running", stage: "depth", calipers: {} });
    return json({ condition: "calibration" });
  };
  const { render } = await import("../../web/assets/model-page.js");
  for (let i = 0; i < 20 && !page.els.get("calipers").writes; i++) await new Promise((r) => setTimeout(r, 5));
  assert.match(page.els.get("calipers").innerHTML, /id="caliper-form"/);
  render({ state: "running", stage: "surface", calipers: {} });  // the 2 s redraw
  render({ state: "running", stage: "surface", calipers: {} });
  assert.equal(page.els.get("calipers").writes, 1);
  assert.equal(page.els.get("root").writes, 3);
  assert.doesNotMatch(page.els.get("root").innerHTML, /caliper-form/);
});

test("each caliper box says its readings are in mm, with the model's size in mm on a line of its own", async () => {
  const page = fakePage();
  globalThis.document = page;
  globalThis.location = { search: "?capture=cal-2", href: "http://localhost/studio/model.html?capture=cal-2" };
  const json = (obj) => new Response(JSON.stringify(obj), { status: 200, headers: { "Content-Type": "application/json" } });
  globalThis.fetch = async (url) => json(String(url).endsWith("/recon") ? { state: "running", stage: "depth", calipers: {} } : { condition: "calibration" });
  await import("../../web/assets/model-page.js?units");
  for (let i = 0; i < 20 && !page.els.get("calipers").writes; i++) await new Promise((r) => setTimeout(r, 5));
  const html = page.els.get("calipers").innerHTML;
  assert.match(html, /Overall length \(mm\) <span class="hint caliper-model">model 150 mm<\/span><\/label>/);
  assert.equal((html.match(/\(mm\) <span class="hint caliper-model">model \d+ mm<\/span>/g) || []).length, 6);
});

test("the banner for a studio that can't be asked keeps a gap before the card under it", async () => {
  const page = fakePage();
  globalThis.document = page;
  globalThis.location = { search: "?capture=cal-3", href: "http://localhost/studio/model.html?capture=cal-3" };
  globalThis.fetch = async (url) => new Response(JSON.stringify(String(url).endsWith("/recon") ? { error: "busy" } : { condition: "calibration" }),
    { status: String(url).endsWith("/recon") ? 503 : 200, headers: { "Content-Type": "application/json" } });
  globalThis.setTimeout = (fn, ms) => (ms >= 1000 ? 0 : realSetTimeout(fn, ms));  // no 5 s retry
  try {
    await import("../../web/assets/model-page.js?banner");
    for (let i = 0; i < 20 && !page.els.get("root").innerHTML.includes("callout"); i++) await new Promise((r) => setTimeout(r, 5));
    assert.match(page.els.get("root").innerHTML, /<div class="callout stop" style="margin:0 0 16px"><p>Couldn't ask the studio/);
  } finally {
    globalThis.setTimeout = realSetTimeout;
    // The pages imported by the tests above still poll the studio on real timers: from here they get no answer, so
    // they ask no more and the run can end (with a studio answering 503 they would ask again every 5 s for ever).
    globalThis.fetch = () => new Promise(() => {});
  }
});

test("the timers are the real ones again after a test that stood in for them", () => {
  assert.equal(globalThis.setTimeout, realSetTimeout);
});
