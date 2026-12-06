import assert from "node:assert/strict";
import { test } from "node:test";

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
