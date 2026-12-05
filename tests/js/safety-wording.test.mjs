// docs/SAFETY.md requirement 1: no sport until a podiatrist, sports-medicine physician, physical therapist or
// certified athletic trainer has reviewed the insole and signed its summary sheet. The pages a person reads say so.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (p) => readFileSync(new URL(`../../${p}`, import.meta.url), "utf8").replace(/\s+/g, " ");
const PAGES = ["web/index.html", "web/care.html", "web/assets/layout.js", "web/assets/insole-page.js", "web/studio/project.html"];

for (const page of PAGES) {
  test(`${page} names a certified athletic trainer, never an uncertified one, and says the summary sheet is signed`, () => {
    const text = read(page);
    assert.match(text, /certified athletic trainer/);
    assert.doesNotMatch(text, /(?<!certified )athletic trainer/);
    assert.match(text, /sign(s|ed)? (its|the) summary sheet|to sign\. No sign-off, no sport/);
  });
}

test("the scan page's sport tick and its after-sending steps both say the summary sheet gets signed", () => {
  const text = read("web/index.html");
  assert.equal(text.match(/sign its summary sheet|signs its summary sheet/g)?.length, 2);
});
