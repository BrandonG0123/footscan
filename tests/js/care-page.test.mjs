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
    focus() { globalThis.document.activeElement = this; },
  };
}

async function loadPage(saved) {
  const ids = ["revision", "start", "start-msg", "stop", "stop-reason", "btn-reset", "days", "ramp", "reviewer", "reviewed-ack",
    "btn-resume", "resume-hint"];
  const els = Object.fromEntries(ids.map((id) => [id, el(id)]));
  const details = el("details");
  els.stop.querySelector = (sel) => (sel === "details" ? details : null);
  const store = new Map(saved ? [["footscan.breakin.v1", JSON.stringify(saved)]] : []);
  globalThis.document = { getElementById: (id) => els[id] ?? null, activeElement: null };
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

// Every day's inputs carry "disabled" in the list the page wrote.
const allLocked = (els) => (els.days.innerHTML.match(/ disabled/g) || []).length === 14 * 3;

// The days whose inputs are shut, by number.
const lockedDays = (els) => [...els.days.innerHTML.matchAll(/id="h(\d+)"[^>]*\bdisabled\b/g)].map((m) => Number(m[1]));

test("starting again takes the person to the start date and says to pick it, with every day open until it is set", async () => {
  const { els } = await loadPage({ start: "2027-01-04", days: { 2: { pain: "yes" } } });
  signOff(els, "Dr A, podiatrist");
  els["btn-resume"].fire("click");
  assert.equal(document.activeElement, els.start);
  assert.equal(els["start-msg"].textContent, "Pick the day you start wearing it again.");
  assert.deepEqual(lockedDays(els), []);
  const ago = new Date();
  ago.setDate(ago.getDate() - 2);            // started two days ago: today is day 3, days 4 to 14 still to come
  els.start.value = `${ago.getFullYear()}-${String(ago.getMonth() + 1).padStart(2, "0")}-${String(ago.getDate()).padStart(2, "0")}`;
  els.start.fire("change");
  assert.equal(els["start-msg"].textContent, "");
  assert.deepEqual(lockedDays(els), [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]);
});

test("with no start date a red mark on day 3 still there on day 4 stops the plan", async () => {
  const { els, state } = await loadPage(null);
  assert.equal(els["start-msg"].textContent, "Pick the day you start wearing it.");
  els.days.fire("change", { target: { dataset: { day: "3", k: "skin" }, value: "persistent" } });
  assert.equal(state().stopped, null);
  assert.ok(!lockedDays(els).includes(4), "day 4 shut, so the second red mark can't be reported");
  els.days.fire("change", { target: { dataset: { day: "4", k: "skin" }, value: "persistent" } });
  assert.equal(state().stopped, "Day 3 and day 4: a skin finding was still there the next day.");
  assert.equal(lockedDays(els).length, 14);   // stopped: shut until the doctor's sign-off, as always
});

test("with no start date, clearing the only value on a day leaves that day open", async () => {
  const { els, state } = await loadPage(null);
  els.days.fire("change", { target: { dataset: { day: "1", k: "hours" }, value: "1" } });
  els.days.fire("change", { target: { dataset: { day: "1", k: "hours" }, value: "" } });
  assert.equal(state().days[1].hours, "");
  assert.deepEqual(lockedDays(els), []);
  els.days.fire("change", { target: { dataset: { day: "1", k: "pain" }, value: "yes" } });
  assert.equal(state().stopped, "Day 1: something hurt.");
});

test("clearing the start date opens every day again and asks for the date", async () => {
  const { els, state } = await loadPage(null);
  const now = new Date();                     // started today: day 1 open, the rest still to come
  els.start.value = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  els.start.fire("change");
  assert.deepEqual(lockedDays(els), [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14]);
  els.start.value = "";
  els.start.fire("change");
  assert.equal(state().start, "");
  assert.equal(els["start-msg"].textContent, "Pick the day you start wearing it.");
  assert.deepEqual(lockedDays(els), []);
});

test("a start date still to come says when day 1 opens", async () => {
  const { els } = await loadPage(null);
  assert.equal(els["start-msg"].textContent, "Pick the day you start wearing it.");
  const soon = new Date();
  soon.setDate(soon.getDate() + 3);
  const iso = `${soon.getFullYear()}-${String(soon.getMonth() + 1).padStart(2, "0")}-${String(soon.getDate()).padStart(2, "0")}`;
  els.start.value = iso;
  els.start.fire("change");
  const words = soon.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
  assert.equal(els["start-msg"].textContent, `Day 1 opens on ${words}.`);
  assert.ok(allLocked(els));
});

test("the Start again button says why it is off until the doctor is named and the box ticked", async () => {
  const { els } = await loadPage({ start: "2027-01-04", days: { 2: { pain: "yes" } } });
  els.reviewer.value = "Dr A, podiatrist";
  els.reviewer.fire("input");
  assert.equal(els["btn-resume"].disabled, true);
  assert.equal(els["resume-hint"].hidden, false);
  els["reviewed-ack"].checked = true;
  els["reviewed-ack"].fire("change");
  assert.equal(els["btn-resume"].disabled, false);
  assert.equal(els["resume-hint"].hidden, true);
});

test("the sign-off tick is the site's tick box, a whole row at least 44 px tall", async () => {
  const { readFileSync } = await import("node:fs");
  const html = readFileSync(new URL("../../web/care.html", import.meta.url), "utf8").replace(/\s+/g, " ");
  assert.match(html, /<div class="ack"><label><input type="checkbox" id="reviewed-ack"><span class="tick"/);
  const min = Number(html.match(/\.ack label \{[^}]*min-height: (\d+)px/)?.[1]);
  assert.ok(min >= 44, `min-height ${min}`);
});
