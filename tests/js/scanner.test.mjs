// The scanner engine (web/assets/scanner.js) with stand-in canvases: no camera, no browser.
import assert from "node:assert/strict";
import { test } from "node:test";

let toBlob = (cb) => cb({ size: 1 }); // what the grab canvas does with a photo; each test picks
const ctx = {
  drawImage() {},
  getImageData: (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4).fill(128) }),
};
globalThis.document = {
  createElement: () => ({ width: 0, height: 0, getContext: () => ctx, toBlob: (cb) => toBlob(cb), remove() {} }),
  addEventListener() {}, removeEventListener() {},
};
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.URL.createObjectURL = () => "blob:x";

const { MAX_FRAMES, Scanner, loadBoards, matDetectionReady } = await import("../../web/assets/scanner.js");

const newScanner = (opts = {}) => new Scanner({ stage: null, ...opts });
const INFO = { sharpScore: 1, relative: 1, exposure: {}, view: null, cell: null, viewSource: null, mat: null };

test("a photo the browser can't turn into a JPEG is left out, and saving doesn't wait for it", async () => {
  toBlob = (cb) => cb(null);
  const s = newScanner();
  s.grabFrame({}, 4, 3, INFO);
  assert.equal(s.frames[0].excluded, true);
  assert.equal(s.keptFrames().length, 0);
  await s.ready(200); // resolves, rather than looping for ever
});

test("saving gives up with an error when a photo never finishes encoding, so Try again is shown", async () => {
  toBlob = () => {}; // never calls back
  const s = newScanner();
  s.grabFrame({}, 4, 3, INFO);
  await assert.rejects(s.ready(120), (e) => e.encoding === true && /took too long/.test(e.message));
});

test(`the scanner keeps no more than ${MAX_FRAMES} photos, and says a side is still missing`, () => {
  toBlob = (cb) => cb({ size: 1 });
  const s = newScanner({ targetFrames: 60 });
  s.drawable = { width: 40, height: 30 };
  s.judge = { judge: () => ({ ok: true, relative: 1 }) };
  s.started = true;
  s.capturing = true;
  s.startedAt = 0;
  let grabbed = 0;
  s.grabFrame = () => grabbed++;
  let update = null;
  s.onUpdate = (u) => (update = u);
  s.frames = Array.from({ length: MAX_FRAMES - 1 }, (_, i) => ({ n: i + 1, excluded: false, blob: {}, cell: "low-0" }));
  s.tick(10000);
  assert.equal(grabbed, 1); // one under the limit: still keeps photos
  s.frames.push({ n: MAX_FRAMES, excluded: false, blob: {}, cell: "low-0" });
  s.lastOpportunityAt = 0;
  s.tick(20000);
  assert.equal(grabbed, 1);
  assert.match(update.guidance.text, /as many photos as one scan can send \(200\)/);
});

test("a mat that must be seen is never quietly dropped when its details are missing", () => {
  delete globalThis.AR;
  const s = newScanner({ requireMat: true, boards: [] });
  assert.equal(s.requireMat, true);
  assert.equal(matDetectionReady([]), false);
  globalThis.AR = { Detector: class {} };
  assert.equal(matDetectionReady([]), false);
  assert.equal(matDetectionReady([{ paper: "a4" }]), true);
  delete globalThis.AR;
});

test("a failed load of the mat's details isn't kept: the next scan asks again", async () => {
  let ok = false;
  globalThis.fetch = async (url) => (ok
    ? { ok: true, json: async () => ({ paper: url.includes("a4") ? "a4" : "letter" }) }
    : { ok: false, json: async () => ({}) });
  assert.deepEqual(await loadBoards(), []);
  ok = true;
  assert.deepEqual((await loadBoards()).map((b) => b.paper), ["letter", "a4"]);
  ok = false;
  assert.equal((await loadBoards()).length, 2); // a good load is kept
});
