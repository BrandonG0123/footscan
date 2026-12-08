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

// docs/SAFETY.md requirement 2: the break-in includes a skin check after every wear and stopping on new pain. Every
// short break-in line a person reads before wearing something says both, not only "a little at a time".
for (const page of ["web/index.html", "web/assets/break-in.js", "web/assets/captures-page.js"]) {
  test(`${page}'s break-in line says to check the skin after each wear and to stop on new pain`, () => {
    const text = read(page);
    assert.match(text, /BREAK_IN_HTML|safetyNote\(|check (my|the) skin|Check the skin/);
    if (!/BREAK_IN_HTML|safetyNote\(/.test(text) || page.endsWith("break-in.js")) {
      assert.match(text, /(check (my|the) skin|Check the skin)/i);
      assert.match(text, /new pain/);
    }
  });
}

// On a phone the safety strip shows only its short line: that line alone still carries requirement 1 (no sport
// until the summary sheet is signed), not just "see a doctor".
test("the phone's short safety strip on the customer pages says no sport until a clinician signs the summary sheet", () => {
  const short = read("web/assets/layout.js").match(/<span class="strip-short">\$\{(.*?)\}<\/span>/)?.[1];
  assert.ok(short, "strip-short line not found");
  const customer = short.split(":").at(-1);
  assert.match(customer, /No sport until a clinician signs the summary sheet/);
  assert.doesNotMatch(customer, /before sport/);
});

// The footer on every page and the scan page's "What happens now" steps carry the short break-in too, whole
// (docs/SAFETY.md requirement 2, as web/assets/break-in.js and the iPhone's safety page say it): the schedule, walking
// only, both feet's skin after every wear, every stop sign, and not wearing it again until it has been looked at.
const BREAK_IN_WHOLE = [
  /1 hour on day one, building up over two weeks to all day, walking only/,
  /[Cc]heck the skin of both feet after every wear/,
  // docs/SAFETY.md: "a skin check finding that has not resolved by the next day", so not only a red mark or blister
  /[Ss]top at once for any new pain, numbness, tingling or burning, a red mark, blister or other skin finding still there the next day, or an old pain getting worse/,
  /wear it again until it has been looked at/,
];

test("the footer's and the done page's break-in lines give the whole break-in and stop rule", () => {
  const footer = read("web/assets/layout.js").match(/footer\.innerHTML = `(.*?)`;/)?.[1];
  const done = read("web/index.html").match(/<section class="view" id="v-done"(.*?)<\/section>/)?.[1];
  for (const [name, text] of [["footer", footer], ["done page", done]]) {
    assert.ok(text, `${name} not found`);
    for (const said of BREAK_IN_WHOLE) assert.match(text, said, name);
    assert.doesNotMatch(text, /stop if anything hurts|a bit more each day/, name);
  }
});

// The scan page's break-in tick is the same promise the iPhone's safety page asks for (OnboardingView.acknowledgments),
// word for word. Each screen adds its own pointer to the schedule after it (here a link to /care.html; on the iPhone a
// control under the point), so neither point names one.
test("the scan page's break-in tick says what the iPhone's break-in point says", () => {
  const tick = read("web/index.html").match(/name="break_in">(.*?)<\/label>/)?.[1];
  assert.ok(tick, "break-in tick not found");
  const words = tick.replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
  const swift = read("ios/FootscanCapture/FootscanCapture/OnboardingView.swift");
  const phone = swift.match(/\("I'll wear it a little at a time\.", "(.*?)"\)/)?.[1];
  assert.ok(phone, "the iPhone's break-in point not found");
  assert.equal(words, `I will wear it a little at a time. ${phone} See how.`);
  assert.doesNotMatch(phone, /below/);
  for (const said of BREAK_IN_WHOLE) assert.match(words, said);
});

// The person ticks the sport box as their own promise ("I will have ... check it"), not as a promise made for them
// by someone else ("a foot doctor will check it").
test("the scan page's sport tick is the person's own promise to have it checked and the sheet signed", () => {
  const tick = read("web/index.html").match(/name="clinician_review">(.*?)<\/label>/)?.[1];
  assert.ok(tick, "sport tick not found");
  assert.match(tick.replace(/<\/?strong>/g, ""), /Before I play sport in it, I will have a foot doctor \(a podiatrist\), a sports doctor, a physical therapist or a certified athletic trainer check it and sign its summary sheet\. No signed sheet, no sport\./);
});

// docs/SAFETY.md's stop rule: "a skin check finding that has not resolved by the next day", so hot spots, hard skin
// and pressure marks too, not only a red mark or a blister.
test("every short stop rule on the site stops for any skin finding still there the next day, not only a red mark", () => {
  for (const page of ["web/index.html", "web/assets/layout.js", "web/assets/break-in.js", "web/studio/project.html"]) {
    const text = read(page);
    assert.match(text, /a red mark, blister or other skin finding still there the next day/, page);
  }
  const care = read("web/care.html");
  assert.match(care, /if a red mark, blister or anything else on the list above is still there the next day/);
  for (const page of ["web/index.html", "web/care.html", "web/assets/layout.js", "web/assets/break-in.js",
    "web/assets/care-page.js", "web/studio/project.html"]) {
    assert.doesNotMatch(read(page), /a red mark or blister still there|a red mark is still there the next day|a red mark was still there/, page);
  }
});
