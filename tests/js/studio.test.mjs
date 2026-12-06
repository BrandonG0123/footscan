import assert from "node:assert/strict";
import { test } from "node:test";

import { readFileSync } from "node:fs";

import { answer, ask, personOf } from "../../web/assets/studio.js";

const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json" } });

test("a JSON answer is read as it is, an error answer's own words included", async () => {
  assert.deepEqual(await answer(json({ id: "x" })), { id: "x" });
  assert.deepEqual(await answer(json({ error: "length_mm must be a number (mm)" }, 400)), { error: "length_mm must be a number (mm)" });
});

test("a login page in place of data says to sign in again, not 'Unexpected token <'", async () => {
  const page = new Response("<!doctype html><title>Sign in</title>", { status: 200, headers: { "Content-Type": "text/html" } });
  assert.match((await answer(page)).error, /sign in/);
});

test("the server's own error page says what was refused", async () => {
  const page = new Response("<html>Bad request</html>", { status: 501, statusText: "Not Implemented", headers: { "Content-Type": "text/html" } });
  assert.match((await answer(page)).error, /refused the request \(501 Not Implemented\)/);
});

test("an answer cut off part-way says so", async () => {
  const cut = new Response('{"made": "2026-', { status: 200, headers: { "Content-Type": "application/json" } });
  assert.match((await answer(cut)).error, /cut off/);
});

test("no connection at all is an answer too, with what to check", async () => {
  const real = globalThis.fetch;
  globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
  try {
    const [ok, data] = await ask("/api/captures");
    assert.equal(ok, false);
    assert.match(data.error, /can't reach the studio/);
  } finally {
    globalThis.fetch = real;
  }
});

test("only a JSON answer with a success status counts as ok", async () => {
  const real = globalThis.fetch;
  try {
    globalThis.fetch = async () => json({ error: "not found" }, 404);
    assert.equal((await ask("/api/x"))[0], false);
    globalThis.fetch = async () => new Response("<html></html>", { status: 200, headers: { "Content-Type": "text/html" } });
    assert.equal((await ask("/api/x"))[0], false);
    globalThis.fetch = async () => json({ ok: true });
    assert.deepEqual(await ask("/api/x"), [true, { ok: true }, 200]);
  } finally {
    globalThis.fetch = real;
  }
});

test("the answer's status comes back too: 0 when the studio couldn't be reached", async () => {
  const real = globalThis.fetch;
  try {
    globalThis.fetch = async () => json({ error: "not found" }, 404);
    assert.equal((await ask("/api/x"))[2], 404);
    globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
    assert.equal((await ask("/api/x"))[2], 0);
  } finally {
    globalThis.fetch = real;
  }
});

test("a page that moves on by itself keeps the studio key, before any #", async () => {
  const { withStudioKey } = await import("../../web/assets/studio.js");
  assert.equal(withStudioKey("/studio/", "k 1"), "/studio/?key=k%201");
  assert.equal(withStudioKey("/studio/captures.html#LIDAR_x", "k"), "/studio/captures.html?key=k#LIDAR_x");
  assert.equal(withStudioKey("/studio/captures.html?attention=1", "k"), "/studio/captures.html?attention=1&key=k");
  assert.equal(withStudioKey("/studio/?key=old", "k"), "/studio/?key=old");
  assert.equal(withStudioKey("/studio/", null), "/studio/");
});

test("whose foot a capture is reads as the studio's people.person_of does", () => {
  assert.equal(personOf({}), "");                             // the owner's
  assert.equal(personOf({ person: "   " }), "");
  assert.equal(personOf({ person: "  Ana   María " }), "ana maría");
  // split at the same characters as Python's str.split (people.person_of): \x1c-\x1f and \x85 too, \ufeff as well
  assert.equal(personOf({ person: "Ana\x1fLee\x85" }), "ana lee");
  assert.equal(personOf({ person: "\ufeffAna\ufeffLee" }), "ana lee");
  assert.equal(personOf({ person: "Straße" }), personOf({ person: "STRASSE" }));  // casefold: ß is ss
  assert.equal(personOf({ person: "Νίκος" }), "νίκοσ");                        // casefold: a final ς is σ
});

test("Compare scans offers only the same person's scans of that foot (the studio refuses two people's)", () => {
  const page = readFileSync(new URL("../../web/assets/captures-page.js", import.meta.url), "utf8");
  const compare = page.slice(page.indexOf("function compareHtml"), page.indexOf("document.addEventListener", page.indexOf("function compareHtml")));
  assert.match(compare, /personOf\(o\) === personOf\(c\)/);
});
