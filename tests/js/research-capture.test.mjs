// The studio's research capture (web/assets/research-capture.js) runs against the page and imports the scanner by
// its served path, so its Save handler is read as text and run here with a stubbed page and scanner.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const page = readFileSync(new URL("../../web/assets/research-capture.js", import.meta.url), "utf8");

// The body of $("btn-save")'s click handler, as an async function over the names it uses.
function saveHandler() {
  const start = page.indexOf('$("btn-save").addEventListener("click", async () => {');
  assert.ok(start >= 0, "Save handler not found");
  const open = page.indexOf("{", page.indexOf("async () =>", start));
  const end = page.indexOf("\n});", open);
  const body = page.slice(open + 1, end);
  // eslint-disable-next-line no-new-func
  return new Function("$", "scanner", "fetch", "navigator", "withStudioKey", "location", "setTimeout", `
    let saving = false, saved = false;
    const setup = {};
    const run = async () => {${body}};
    return { run, state: () => ({ saving, saved }) };`);
}

function stubPage() {
  const els = {};
  return { els, $: (id) => (els[id] ??= { disabled: false, hidden: true, textContent: "", style: {} }) };
}

test("when the photos take too long to get ready, Save gives the buttons back and says why", async () => {
  const { els, $ } = stubPage();
  const fetched = [];
  const scanner = {
    simulated: false,
    ready: () => Promise.reject(Object.assign(new Error("the photos took too long to get ready"), { encoding: true })),
    keptFrames: () => [{ blob: null }],
  };
  const { run, state } = saveHandler()($, scanner, (...a) => fetched.push(a), {}, (u) => u, {}, () => {});
  await run();   // resolves: the wait running out is handled, not thrown out of the handler
  assert.deepEqual(state(), { saving: false, saved: false });
  for (const id of ["btn-save", "btn-more", "btn-discard"]) assert.equal(els[id].disabled, false, id);
  assert.equal(els["upload-label"].textContent, "Couldn't save: the photos took too long to get ready. Press Save to try again.");
  assert.equal(fetched.length, 0);   // nothing is sent before the photos are ready
});

test("an upload that fails still gives the buttons back and says it failed", async () => {
  const { els, $ } = stubPage();
  const scanner = { simulated: false, ready: async () => {}, keptFrames: () => [{ blob: "jpeg" }] };
  const fetch = async () => ({ ok: false, json: async () => ({ error: "the studio said no" }) });
  const { run, state } = saveHandler()($, scanner, fetch, {}, (u) => u, {}, () => {});
  await run();
  assert.equal(state().saving, false);
  for (const id of ["btn-save", "btn-more", "btn-discard"]) assert.equal(els[id].disabled, false, id);
  assert.equal(els["upload-label"].textContent, "Upload failed: the studio said no");
});
