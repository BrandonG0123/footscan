// The break-in tracker (web/assets/care-page.js) against a small stand-in DOM: the page runs its top-level code on
// import, so each test imports a fresh copy after setting up the elements and the saved list.
import assert from "node:assert/strict";
import { test } from "node:test";

// Set before any Date is made: Node reads TZ again when it is assigned.
process.env.TZ = "America/New_York";

function el(id) {
  const handlers = {};
  return {
    id, value: "", checked: false, disabled: false, hidden: false, textContent: "", innerHTML: "", title: "", open: false,
    classList: { toggle() {}, add() {}, remove() {} },
    addEventListener(type, fn) { (handlers[type] ||= []).push(fn); },
    fire(type, extra = {}) { for (const fn of handlers[type] || []) fn({ target: this, ...extra }); },
    querySelector() { return null; },
  };
}

async function loadPage(saved) {
  const ids = ["revision", "start", "stop", "stop-reason", "btn-reset", "days", "ramp", "reviewer", "reviewed-ack", "btn-resume"];
  const els = Object.fromEntries(ids.map((id) => [id, el(id)]));
  const details = el("details");
  els.stop.querySelector = (sel) => (sel === "details" ? details : null);
  const store = new Map(saved ? [["footscan.breakin.v1", JSON.stringify(saved)]] : []);
  globalThis.document = { getElementById: (id) => els[id] ?? null };
  globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  globalThis.matchMedia = () => ({ matches: true });
  globalThis.confirm = () => true;
  const mod = await import(`../../web/assets/care-page.js?fresh=${Math.random()}`);
  const state = () => JSON.parse(store.get("footscan.breakin.v1"));
  return { mod, els, details, state };
}

// Ticks the box and names the doctor the way a person does, so the page's own listeners run.
function signOff(els, name) {
  els.reviewer.value = name;
  els.reviewer.fire("input");
  els["reviewed-ack"].checked = true;
  els["reviewed-ack"].fire("change");
}

test("starting again clears the doctor's name, the tick and the open panel, and turns the button off", async () => {
  const { els, details, state } = await loadPage({ start: "2027-01-04", days: { 2: { pain: "yes" } } });
  assert.equal(state().stopped, "Day 2: something hurt.");
  details.open = true;
  signOff(els, "Dr A, podiatrist");
  assert.equal(els["btn-resume"].disabled, false);
  els["btn-resume"].fire("click");
  assert.equal(state().stopped, null);
  assert.equal(state().reviews.length, 1);
  assert.equal(els.reviewer.value, "");
  assert.equal(els["reviewed-ack"].checked, false);
  assert.equal(els["btn-resume"].disabled, true);
  assert.equal(details.open, false);
});

test("a later stop is not cleared by the sign-off given for the one before", async () => {
  const { els, state } = await loadPage({ start: "2027-01-04", days: { 2: { pain: "yes" } } });
  signOff(els, "Dr A, podiatrist");
  els["btn-resume"].fire("click");
  // A new start and a new problem: the page stops again.
  els.start.value = "2027-02-01";
  els.start.fire("change");
  els.days.fire("change", { target: { dataset: { day: "1", k: "skin" }, value: "blister" } });
  assert.equal(state().stopped, "Day 1: a blister or hot spot.");
  // Pressing Start again without a new sign-off (a stale enabled button, or a script) changes nothing.
  els["btn-resume"].fire("click");
  assert.equal(state().stopped, "Day 1: a blister or hot spot.");
  assert.equal(state().reviews.length, 1);
  // Only the tick, or only the name, is not enough either.
  els["reviewed-ack"].checked = true;
  els["btn-resume"].fire("click");
  assert.equal(state().stopped, "Day 1: a blister or hot spot.");
});

test("the day number counts calendar days, also across the clocks going forward", async () => {
  const { mod } = await loadPage(null);
  // 2027-03-14 is the spring-forward Sunday in New York: that local day is 23 hours long.
  assert.equal(mod.dayNumber("2027-03-12", new Date(2027, 2, 12, 9)), 1);
  assert.equal(mod.dayNumber("2027-03-12", new Date(2027, 2, 14, 0, 30)), 3);
  assert.equal(mod.dayNumber("2027-03-12", new Date(2027, 2, 15, 0, 30)), 4);
  assert.equal(mod.dayNumber("2027-03-12", new Date(2027, 2, 15, 23, 59)), 4);
  // ... and back (2027-11-07, a 25-hour day).
  assert.equal(mod.dayNumber("2027-11-06", new Date(2027, 10, 8, 23, 59)), 3);
  assert.equal(mod.dayNumber("", new Date()), null);
});
