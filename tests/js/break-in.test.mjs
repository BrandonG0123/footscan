import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { BREAK_IN_HTML, BREAK_IN_LINES, safetyNote } from "../../web/assets/break-in.js";

const page = (name) => readFileSync(new URL(`../../web/assets/${name}`, import.meta.url), "utf8");

test("the break-in shown with a made insole or shoe is docs/SAFETY.md's schedule, skin check and stop rule", () => {
  for (const must of ["1 hour on day one", "over two weeks", "walking only", "skin of both feet after every wear",
    "Stop at once", "any new pain", "(foot, ankle, shin, knee, hip or back)", "numbness, tingling or burning",
    "a red mark, blister or other skin finding still there the next day", "old pain getting worse",
    "Don't wear it again</strong> until it has been looked at", '<a href="/care.html">']) {
    assert.ok(BREAK_IN_HTML.includes(must), must);
  }
  // docs/SAFETY.md stops on any skin check finding not resolved by the next day, not only a red mark or blister
  assert.ok(!BREAK_IN_HTML.includes("a red mark or blister still there"));
});

test("the break-in is one line each for the schedule, the skin check, the stop signs and not wearing it again", () => {
  assert.equal(BREAK_IN_LINES.length, 5);
  assert.match(BREAK_IN_LINES[0], /^<strong>Break-in:<\/strong>/);
  assert.match(BREAK_IN_LINES[1], /^<strong>Skin check:<\/strong>/);
  assert.match(BREAK_IN_LINES[2], /^<strong>Stop at once<\/strong> on any new pain/);
  assert.match(BREAK_IN_LINES[3], /^<strong>Don't wear it again<\/strong>/);
  assert.equal(BREAK_IN_HTML.match(/<li>/g).length, 5);
});

test("the safety note is a warning callout that leads with the page's sport rule in bold, then the break-in", () => {
  const html = safetyNote("Lead sentence.", "More words.");
  assert.match(html, /^<div class="callout warn safety-note" role="note"><p><strong>Lead sentence\.<\/strong> More words\.<\/p>/);
  assert.ok(html.indexOf("Lead sentence.") < html.indexOf("Break-in:"));
  assert.ok(html.includes(BREAK_IN_HTML));
});

test("the studio's insole, library and clog pages put the note above their files, each with its own sport rule", () => {
  for (const name of ["insole-page.js", "captures-page.js", "clog-page.js"]) {
    const js = page(name);
    assert.match(js, /^import \{ safetyNote \} from "(\.|\/assets)\/break-in\.js";$/m, name);
    assert.ok(!js.includes("break-in as on the"), name);          // not only a pointer to the sheet
    assert.ok(!js.includes("${BREAK_IN_HTML}"), name);           // not the old small print under the buttons
    const note = js.indexOf("${safetyNote(");
    assert.ok(note > 0, name);
    assert.ok(note < js.indexOf("3MF for Bambu Studio"), `${name}: the note comes before the download buttons`);
  }
  for (const name of ["insole-page.js", "captures-page.js"]) {
    assert.match(page(name), /safetyNote\("Not a medical device\. No sport until a clinician has signed the summary sheet\."/, name);
  }
  assert.match(page("insole-page.js"), /podiatrist, sports-medicine physician, physical therapist or certified athletic trainer/);
  assert.match(page("clog-page.js"), /safetyNote\("Not a medical device\. Walking and casual wear only: never for sport, even with a signed summary sheet\."/);
});
