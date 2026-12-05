import assert from "node:assert/strict";
import { test } from "node:test";

import { ScreenAwake } from "../../web/assets/cues.js";

// A wake lock request that answers only when the test says so, as a phone's does a moment later.
function fakeWakeLock() {
  const made = [];
  let answer;
  const wakeLock = {
    request: () => new Promise((resolve) => { answer = resolve; }),
  };
  const grant = () => {
    const lock = { released: false, release() { this.released = true; return Promise.resolve(); } };
    made.push(lock);
    answer(lock);
  };
  return { wakeLock, grant, made };
}

test("a wake lock that arrives after scanning ended is let go at once, and the screen isn't kept on", async () => {
  const { wakeLock, grant, made } = fakeWakeLock();
  Object.defineProperty(globalThis, "navigator", { value: { wakeLock }, configurable: true });
  const listeners = [];
  globalThis.document = {
    visibilityState: "visible",
    addEventListener: (t, fn) => listeners.push(fn),
    removeEventListener: (t, fn) => listeners.splice(listeners.indexOf(fn), 1),
  };
  const awake = new ScreenAwake();
  const pending = awake.acquire();
  awake.release(); // the scan ends before the phone answers
  grant();
  await pending;
  assert.equal(made[0].released, true);
  assert.equal(awake.lock, null);
  assert.equal(listeners.length, 0);
});
