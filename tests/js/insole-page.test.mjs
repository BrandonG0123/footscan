// The insole's 3-D page (web/assets/insole-page.js) when there's no insole to show: why, in the studio's words, and
// where to go next, each sentence ended once.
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
