// The capture library's out-of-date insoles (web/assets/insole-attention.js), and how captures-page.js uses them.
import assert from "node:assert/strict";
import { test } from "node:test";

import { readFileSync } from "node:fs";

import { attentionSummary, needsAttention, needsRescan, remakeable, STALE_SHORT } from "../../web/assets/insole-attention.js";

const stale = (id, reason) => ({ capture_id: id, insole: { stale: true, stale_reason: reason } });
const page = readFileSync(new URL("../../web/assets/captures-page.js", import.meta.url), "utf8");

test("an insole from a rolled forefoot's scan isn't counted as one to make again: it says to scan that foot again", () => {
  const sum = attentionSummary([stale("a", "model"), stale("b", "rolled"), { capture_id: "c", insole: { error: "x" } },
    { capture_id: "d", insole: {} }]);
  assert.deepEqual(sum.remake.map((c) => c.capture_id), ["a"]);
  assert.deepEqual(sum.rescan.map((c) => c.capture_id), ["b"]);
  assert.equal(sum.headline, "2 insoles can't be downloaded until made again; 1 insole can't be downloaded until that foot is scanned again");
  assert.equal(sum.lines[0], "1 out of date: the 3D model was replaced or rebuilt (1).");
  assert.match(sum.lines[1], /^1 made from a sole scan with its forefoot rolled onto one edge: .*scan that foot again/);
  assert.equal(sum.lines[2], "1 failed the last time; the card says why.");
});

test("with only rolled forefoots' insoles, nothing is offered to make again", () => {
  const sum = attentionSummary([stale("b", "rolled")]);
  assert.equal(sum.shown, true);
  assert.equal(sum.remake.length, 0);
  assert.equal(sum.headline, "1 insole can't be downloaded until that foot is scanned again");
  assert.ok(!sum.headline.includes("until made again"));
  assert.ok(needsAttention(stale("b", "rolled")) && needsRescan(stale("b", "rolled")) && !remakeable(stale("b", "rolled")));
  assert.equal(attentionSummary([]).shown, false);
  assert.equal(attentionSummary([]).headline, "Every insole is up to date.");
});

test("an insole whose top is from before the designed footbed is counted under its own reason", () => {
  assert.ok(STALE_SHORT.surface);
  assert.equal(attentionSummary([stale("s", "surface")]).lines[0], `1 out of date: ${STALE_SHORT.surface} (1).`);
  // every reason the studio gives (server.STALE_MESSAGES) has its short words, "rolled" said on its own line
  const server = readFileSync(new URL("../../src/footscan/server.py", import.meta.url), "utf8");
  const block = server.slice(server.indexOf("STALE_MESSAGES = {"), server.indexOf("None:", server.indexOf("STALE_MESSAGES = {")));
  const reasons = [...block.matchAll(/^ {4}"(\w+)":/gm)].map((m) => m[1]);
  assert.deepEqual(reasons, ["model", "shoe", "prep", "outline", "surface", "rolled"]);
  for (const reason of reasons) assert.ok(reason === "rolled" || STALE_SHORT[reason], reason);
});

test("Make the out-of-date ones again makes only the ones it counts, and a rolled forefoot's card offers no Remake", () => {
  const all = page.slice(page.indexOf('closest("#remake-all")'));
  assert.match(all.slice(0, 400), /all\.filter\(\(c\) => remakeable\(c\) && !building\.has\(c\.capture_id\)\)/);
  const row = page.slice(page.indexOf("${shoePicker(c)}") - 200, page.indexOf('"Make insole"}</button>') + 40);
  assert.match(row, /needsRescan\(c\) \? "" : `\$\{shoePicker\(c\)\}/);
  assert.match(row, /"Make insole"}<\/button>`}/);
});
