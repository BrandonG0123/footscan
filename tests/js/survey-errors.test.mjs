// The scan page's questions (web/assets/app.js) when an answer needs another look, from the page's own checks or
// from the studio's (src/footscan/survey.py validate). app.js runs the whole page on import, so these read its source.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (p) => readFileSync(new URL(`../../${p}`, import.meta.url), "utf8").replace(/\s+/g, " ");
const app = read("web/assets/app.js");

test("a question's error line sits under its title, before its answers, with an id the inputs point to", () => {
  assert.match(app, /const qError = \(q\) => `<p class="q-error" id="q-error-\$\{q\.id\}"><\/p>`/);
  assert.match(app, /<legend>\$\{esc\(q\.label\)\}<\/legend>\$\{hint\}\$\{qError\(q\)\}<div class="choices">/);
  assert.match(app, /\$\{hint\} \$\{qError\(q\)\}<input id="q-/);
  assert.doesNotMatch(app, /<\/div><p class="q-error"><\/p>/);
  assert.match(app, /input\.setAttribute\("aria-invalid", "true"\); input\.setAttribute\("aria-describedby", line\.id\);/);
});

test("the first question with a problem is scrolled to the top, clear of the header, and its first input focused", () => {
  assert.match(app, /first\.scrollIntoView\(\{ block: "start"/);
  assert.match(app, /first\.querySelector\("input:not\(:disabled\)"\)\?\.focus\(\{ preventScroll: true \}\)/);
  assert.match(read("web/index.html"), /\.q \{ scroll-margin-top: \d+px;/);
});

test("the line under the form doesn't rely on colour, and the studio's words are shown as they are", () => {
  assert.doesNotMatch(app, /marked in red/);
  assert.match(app, /const CHECK_BELOW = "Please check the answers marked below\.";/);
  assert.doesNotMatch(app, /Please check this answer: \$\{msg\}/);
});

test("a question with a limit greys out the boxes it can't take and says how many are picked", () => {
  assert.match(read("web/assets/style.css"), /\.choice:has\(input:disabled\) \{ color: var\(--muted\); cursor: not-allowed; \}/);
  assert.match(app, /<p class="hint q-status" id="q-status-\$\{q\.id\}" role="status"><\/p>/);
  assert.match(app, /n >= q\.max_select \? `\$\{n\} picked\. Untick one to choose another\.` : ""/);
});

test("the page's own check and the studio's say the same words: one limit wording, 'required' worded by question type", () => {
  assert.match(app, /const requiredMessage = \(q\) => q\.type === "confirm" \? "Please tick this to carry on\." : "Please answer this one\.";/);
  assert.match(app, /if \(q\.required && empty\) errors\[q\.id\] = requiredMessage\(q\);/);
  assert.match(app, /msg === "required" \? requiredMessage\(q\) : msg/);
  assert.doesNotMatch(app, /Choose up to/);
  assert.match(app, /errors\[q\.id\] = `Pick up to \$\{q\.max_select\}\.`/);
  // survey.py's limit message, which the page shows as it is
  assert.match(read("src/footscan/survey.py"), /errors\[qid\] = f"Pick up to \{q\['max_select'\]\}\."/);
});
