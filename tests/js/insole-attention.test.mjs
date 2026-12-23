// The capture library's out-of-date insoles (web/assets/insole-attention.js), and how captures-page.js uses them.
import assert from "node:assert/strict";
import { test } from "node:test";

import { readFileSync } from "node:fs";

import { attentionSummary, earlierClogHtml, makesNoShoe, needsAttention, needsRescan, noShoeReason, refusedShoeHtml, remakeable, rescanHtml, scanAgainFirst, scanAgainInsoleText, STALE_SHORT } from "../../web/assets/insole-attention.js";

const stale = (id, reason) => ({ capture_id: id, insole: { stale: true, stale_reason: reason } });
const page = readFileSync(new URL("../../web/assets/captures-page.js", import.meta.url), "utf8");

test("an insole from a rolled forefoot's scan isn't counted as one to make again: it says to scan that foot again", () => {
  const sum = attentionSummary([stale("a", "model"), stale("b", "rolled"), { capture_id: "c", insole: { error: "x" } },
    { capture_id: "d", insole: {} }]);
  assert.deepEqual(sum.remake.map((c) => c.capture_id), ["a"]);
  assert.deepEqual(sum.rescan.map((c) => c.capture_id), ["b"]);
  assert.equal(sum.headline, "3 insoles can't be downloaded");
  // one line per group, scan again first; nothing promises the old scan goes away
  assert.match(sum.lines[0], /^1 to scan again: .*rolled onto one edge.*Scan that foot again .*the old scan stays in the library\.$/);
  assert.equal(sum.lines[1], "1 out of date, to make again: the 3D model was replaced or rebuilt (1).");
  assert.equal(sum.lines[2], "1 failed the last time; the card says why.");
  assert.ok(!sum.lines.join(" ").includes("until"));
});

test("with only rolled forefoots' insoles, nothing is offered to make again", () => {
  const sum = attentionSummary([stale("b", "rolled")]);
  assert.equal(sum.shown, true);
  assert.equal(sum.remake.length, 0);
  assert.equal(sum.headline, "1 insole can't be downloaded");
  assert.equal(sum.lines.length, 1);
  assert.ok(needsAttention(stale("b", "rolled")) && needsRescan(stale("b", "rolled")) && !remakeable(stale("b", "rolled")));
  assert.equal(attentionSummary([]).shown, false);
  assert.equal(attentionSummary([]).headline, "Every insole is up to date.");
});

test("a scan Make insole refused for a rolled forefoot is counted to scan again, not as failed or to make again", () => {
  const refused = { capture_id: "r", insole: { error: "No insole from this scan: …", refused: "rolled" } };
  assert.ok(needsAttention(refused) && needsRescan(refused) && !remakeable(refused));
  const sum = attentionSummary([refused, { capture_id: "f", insole: { error: "couldn't read the model" } }]);
  assert.deepEqual(sum.rescan.map((c) => c.capture_id), ["r"]);
  assert.deepEqual(sum.failed.map((c) => c.capture_id), ["f"]);
  // no insole was made from the refused scan: it is a scan to take again, not an insole
  assert.equal(sum.headline, "1 insole can't be downloaded; 1 scan to take again");
  assert.match(sum.lines[0], /^1 to scan again: /);
  assert.equal(sum.lines[1], "1 failed the last time; the card says why.");
});

test("a refused scan beside good insoles isn't called an insole that can't be downloaded", () => {
  const refused = { capture_id: "r", insole: { error: "No insole from this scan: …", refused: "rolled" } };
  const sum = attentionSummary([{ capture_id: "a", insole: {} }, { capture_id: "b", insole: {} }, refused]);
  assert.equal(sum.shown, true);
  assert.equal(sum.headline, "1 scan to take again");
  // an insole made from a rolled forefoot before the refusal is a real insole, and still counted as one
  assert.equal(attentionSummary([refused, stale("m", "rolled")]).headline, "1 insole can't be downloaded; 1 scan to take again");
});

test("a refused scan prepared another way since is counted to make again, and Make the out-of-date ones again makes it", () => {
  // as server.listed_capture lists it (REFUSED_PREPARED_SINCE): no insole yet, out of date like a "prep" one
  const since = { capture_id: "p", insole: { error: "Make insole refused this scan: … make the insole again to see whether it still is.",
    stale: true, stale_reason: "prep", stale_message: "…" } };
  assert.ok(needsAttention(since) && remakeable(since) && !needsRescan(since));
  const sum = attentionSummary([since]);
  assert.deepEqual(sum.remake.map((c) => c.capture_id), ["p"]);
  assert.deepEqual(sum.failed, []);
  assert.deepEqual(sum.lines, [`1 out of date, to make again: ${STALE_SHORT.prep} (1).`]);
});

test("a refusal prepared another way since, whose shoe is refused for a rolled forefoot as prepared now, says to scan again, not make again", () => {
  // as server.listed_capture lists it: the insole's refusal is from an earlier preparation (REFUSED_PREPARED_SINCE),
  // the shoe's from this one (kept, so refused "rolled"): Make insole would refuse it by the same rule
  const since = { capture_id: "p", insole: { error: "Make insole refused this scan: … make the insole again to see whether it still is.",
    stale: true, stale_reason: "prep", stale_message: "…" },
  clog: { error: "no shoe is made from this sole scan: … THE FOREFOOT WAS ROLLED ONTO ONE EDGE: …", refused: "rolled" } };
  assert.ok(scanAgainFirst(since) && !remakeable(since));
  // the card offers no Make insole, so its insole line says to scan again, never to make the insole again
  const line = scanAgainInsoleText(since);
  assert.match(line, /^No insole from this scan: .*rolled onto one edge.*Scan this foot again with the ball of the foot level/);
  assert.ok(!/make the insole again/i.test(line), line);
  // the card shows that line in the insole's place, ahead of the saved error
  const ins = page.slice(page.indexOf("function insoleHtml("), page.indexOf("function insoleRequest("));
  assert.ok(ins.indexOf("scanAgainInsoleText(c)") > 0 && ins.indexOf("scanAgainInsoleText(c)") < ins.indexOf("if (r.error)"));
  assert.match(page, /: c\.insole \? insoleHtml\(c\) : ""\}/);
  // with no shoe refusal it is one to make again, in the refusal's own words
  const { clog, ...alone } = since;
  assert.ok(clog && remakeable(alone));
  assert.equal(scanAgainInsoleText(alone), "");
  // nor for a plain failed attempt or an insole made
  assert.equal(scanAgainInsoleText({ ...since, insole: { error: "couldn't read the model" } }), "");
  assert.equal(scanAgainInsoleText({ ...since, insole: {} }), "");
});

test("an insole record with an error key, even an empty one, counts as tried with no insole made, as the server counts it", () => {
  for (const error of ["", null]) {
    // no insole made, and Make shoe refused the scan for a rolled forefoot: a scan to take again (server.scan_again)
    const c = { capture_id: "e", insole: { error }, clog: { error: "…", refused: "rolled" } };
    assert.ok(scanAgainFirst(c) && needsAttention(c), String(error));
    // on its own, a failed attempt (the Status page's insoles_failed counts "error" in the record too)
    const alone = { capture_id: "f", insole: { error } };
    assert.ok(needsAttention(alone));
    assert.deepEqual(attentionSummary([alone]).failed.map((x) => x.capture_id), ["f"]);
  }
  // an insole made (no error key) is neither
  assert.ok(!scanAgainFirst({ capture_id: "m", insole: {}, clog: { error: "…", refused: "rolled" } }));
  assert.ok(!needsAttention({ capture_id: "m", insole: {} }));
  // the server asks the same: the key, not its value
  const server = readFileSync(new URL("../../src/footscan/server.py", import.meta.url), "utf8");
  assert.match(server, /no_insole = ins is None or "error" in ins/);
  assert.match(server, /tried = \[c for c in captures if "error" in \(c\.get\("insole"\) or \{\}\)\]/);
});

test("an insole whose top is from before the designed footbed is counted under its own reason", () => {
  assert.ok(STALE_SHORT.surface);
  assert.equal(attentionSummary([stale("s", "surface")]).lines[0], `1 out of date, to make again: ${STALE_SHORT.surface} (1).`);
  // every reason the studio gives (server.STALE_MESSAGES) has its short words, "rolled" said on its own line
  const server = readFileSync(new URL("../../src/footscan/server.py", import.meta.url), "utf8");
  const block = server.slice(server.indexOf("STALE_MESSAGES = {"), server.indexOf("None:", server.indexOf("STALE_MESSAGES = {")));
  const reasons = [...block.matchAll(/^ {4}"(\w+)":/gm)].map((m) => m[1]);
  assert.deepEqual(reasons, ["model", "shoe", "prep", "outline", "surface", "arch_wall", "rolled", "standing"]);
  for (const reason of reasons) assert.ok(reason === "rolled" || STALE_SHORT[reason], reason);
});

test("Make the out-of-date ones again makes only the ones it counts, and a rolled forefoot's card offers no Remake", () => {
  const all = page.slice(page.indexOf('closest("#remake-all")'));
  assert.match(all.slice(0, 400), /all\.filter\(\(c\) => remakeable\(c\) && !building\.has\(c\.capture_id\)\)/);
  const row = page.slice(page.indexOf("${shoePicker(c)}") - 200, page.indexOf('"Make insole"}</button>') + 40);
  assert.match(row, /scanAgainFirst\(c\) \? "" : `\$\{shoePicker\(c\)\}/);
  assert.match(row, /"Make insole"}<\/button>`}/);
});

test("a rolled forefoot's card offers no printed shoe either, and shows its headline, why and the retake steps", () => {
  const shoe = page.slice(page.indexOf('"Make insole"}</button>'), page.indexOf('"Make printed shoe"}</a>') + 30);
  assert.match(shoe, /makesNoShoe\(c\) \? ""/);
  const card = page.slice(page.indexOf("function insoleHtml("), page.indexOf("function insoleHtml(") + 300);
  assert.match(card, /if \(r\.rescan\) return rescanHtml\(r\.rescan\);/);
  const html = rescanHtml({ headline: "No insole from this scan: … Scan this foot again.", detail: "One side <is> 9 mm higher.",
    steps: ["Relax the ankle.", "Lay a book across it."] });
  assert.ok(html.includes("<strong>No insole from this scan") && html.includes("One side &#60;is&#62; 9 mm higher."));
  assert.ok(html.indexOf("<strong>No insole from this scan") < html.indexOf("One side &#60;is&#62; 9 mm higher."));
  assert.ok(html.indexOf("9 mm higher.") < html.indexOf("Before scanning again:"));
  assert.match(html, /<ol[^>]*><li>Relax the ankle\.<\/li><li>Lay a book across it\.<\/li><\/ol>/);
  assert.match(page, /scanAgainFirst\(c\) \? `<span class="badge warn">Scan again<\/span>` : remakeable\(c\) \? `<span class="badge warn">Out of date<\/span>`/);
});

test("a card that says to scan again shows a printed shoe made before without a link to open or make it again", () => {
  const clog = page.slice(page.indexOf("function clogHtml("), page.indexOf("function clogHtml(") + 300);
  assert.match(clog, /if \(makesNoShoe\(c\)\) return earlierClogHtml\(r\);/);
  const made = earlierClogHtml({ style: "classic", length_mm: 270, width_mm: 100 });
  assert.match(made, /made from this scan before such a scan was refused: .*so don't print it\./);
  const older = earlierClogHtml({ style: "classic", stale: true });
  assert.match(older, /earlier 3D model of this capture: it no longer matches, and none is made from this scan\./);
  for (const html of [made, older]) assert.ok(!html.includes("<a ") && !html.includes("open it") && !html.includes("Make it again"));
  assert.equal(earlierClogHtml(undefined), "");
  assert.equal(earlierClogHtml({ error: "x" }), "");
});

test("an insole from a photo reconstruction marked as a sole scan is counted to scan again, in its own words", () => {
  const photo = stale("p", "standing");
  assert.ok(needsAttention(photo) && needsRescan(photo) && !remakeable(photo));
  assert.ok(STALE_SHORT.standing);
  const sum = attentionSummary([photo, stale("b", "rolled"), stale("a", "model")]);
  assert.deepEqual(sum.rescan.map((c) => c.capture_id), ["p", "b"]);
  assert.deepEqual(sum.remake.map((c) => c.capture_id), ["a"]);
  assert.equal(sum.headline, "3 insoles can't be downloaded");
  // the rolled forefoot's line counts only its own; the photo reconstruction's says what it is and how to scan again
  assert.match(sum.lines[0], /^1 to scan again: the sole scan's forefoot was rolled onto one edge/);
  assert.equal(sum.lines[1], `1 to scan again: ${STALE_SHORT.standing}, so it makes no insole (a rolled forefoot would `
    + "get a wedge under the raised side). Scan that foot again standing on the mat, or as a sole scan with the iPhone "
    + "app; the old scan stays in the library.");
  assert.equal(sum.lines[2], "1 out of date, to make again: the 3D model was replaced or rebuilt (1).");
  assert.deepEqual(attentionSummary([photo]).lines.length, 1);
});

test("a printed shoe from a photo reconstruction marked as a sole scan says why, with no link to make it again", () => {
  const html = earlierClogHtml({ style: "classic", stale: true, stale_reason: "standing",
    stale_message: "This shoe is not offered: <photo reconstruction>." });
  assert.ok(html.includes("This shoe is not offered: &#60;photo reconstruction&#62;."));
  assert.ok(!html.includes("<a ") && !html.includes("earlier 3D model") && !html.includes("Make it again"));
});

test("the library's and the clog page's out-of-date shoe show the studio's reason, and the clog page offers no remake for a photo reconstruction", () => {
  const clog = page.slice(page.indexOf("function clogHtml("), page.indexOf("function insoleHtml("));
  assert.match(clog, /if \(r\.stale\) return .*r\.stale_message/s);
  const shoePage = readFileSync(new URL("../../web/assets/clog-page.js", import.meta.url), "utf8");
  const result = shoePage.slice(shoePage.indexOf("function resultHtml("), shoePage.indexOf("const fb = r.footbed;"));
  assert.match(result, /if \(r\.stale_reason === "standing"\) return `<div class="callout stop"><p>\$\{esc\(r\.stale_message\)\}<\/p><\/div>`;/);
  assert.match(result, /esc\(r\.stale_message\)/);
});

test("a capture Make insole refused as a photo reconstruction marked as a sole scan is a scan to take again, not failed", () => {
  // as server.listed_capture lists it: an error with refused "standing" and its words (server.STANDING_REFUSED)
  const refused = { capture_id: "s", insole: { error: "no insole is made from this model: …", refused: "standing", rescan: {} } };
  assert.ok(needsAttention(refused) && needsRescan(refused) && !remakeable(refused));
  const sum = attentionSummary([refused, { capture_id: "f", insole: { error: "couldn't read the model" } }]);
  assert.deepEqual(sum.rescan.map((c) => c.capture_id), ["s"]);
  assert.deepEqual(sum.failed.map((c) => c.capture_id), ["f"]);
  assert.equal(sum.headline, "1 insole can't be downloaded; 1 scan to take again");
  // in the photo reconstruction's words, not the rolled forefoot's
  assert.match(sum.lines[0], new RegExp(`^1 to scan again: ${STALE_SHORT.standing}, so it makes no insole`));
  assert.equal(sum.lines[1], "1 failed the last time; the card says why.");
});

test("a printed shoe from a photo reconstruction marked as a sole scan is offered no remake whatever the insole is", () => {
  const shoe = { style: "classic", stale: true, stale_reason: "standing", stale_message: "This shoe can't be downloaded: …" };
  // no insole made yet, or a failed attempt: the insole alone doesn't say to scan again, the shoe does
  for (const insole of [undefined, { error: "couldn't read the model" }]) {
    const c = { capture_id: "p", foot: "right", insole, clog: shoe };
    assert.ok(!needsRescan(c) && makesNoShoe(c));
  }
  // a shoe out of date for another reason is made again as usual; one that says to scan again offers none either
  assert.ok(!makesNoShoe({ capture_id: "m", insole: {}, clog: { stale: true, stale_reason: "model" } }));
  assert.ok(makesNoShoe(stale("b", "rolled")));
  // the card's Make printed shoe button and its shoe line both ask makesNoShoe, not the insole alone
  const row = page.slice(page.indexOf('"Make insole"}</button>'), page.indexOf('"Make printed shoe"}</a>') + 30);
  assert.match(row, /\$\{makesNoShoe\(c\) \? ""/);
  const clog = page.slice(page.indexOf("function clogHtml("), page.indexOf("function insoleHtml("));
  assert.ok(clog.indexOf("makesNoShoe(c)") < clog.indexOf("Make it again") && !/needsRescan/.test(clog));
});

test("a capture whose shoe Make shoe refused for the scan, or a photo reconstruction marked as a sole scan, offers no printed shoe", () => {
  // pressed Make shoe once more on such a capture: the shoe's record keeps why (server.make_clog), not a plain error
  for (const refused of ["standing", "rolled"]) {
    const c = { capture_id: "r", foot: "right", clog: { error: "no shoe is made from …", refused } };
    assert.ok(!needsRescan(c) && makesNoShoe(c), refused);
    assert.equal(noShoeReason(c), refused);
  }
  // nothing made yet, a photo reconstruction marked as a sole scan (the library says so of every capture)
  assert.equal(noShoeReason({ capture_id: "p", foot: "left", sole_scan_read_as_standing: true }), "standing");
  // its insole refused for it, no shoe yet
  assert.equal(noShoeReason({ capture_id: "q", insole: { error: "…", refused: "standing" } }), "standing");
  assert.equal(noShoeReason({ capture_id: "q", insole: { error: "…", refused: "rolled" } }), "rolled");
  // a plain failed shoe, or a capture that is no such scan, is offered a shoe as usual
  assert.ok(!makesNoShoe({ capture_id: "f", sole_scan_read_as_standing: false, clog: { error: "couldn't read the model" } }));
  assert.ok(!makesNoShoe({ capture_id: "n", sole_scan_read_as_standing: false }));
});

test("a shoe Make shoe refused for an end missing, a tear or more than one foot offers no printed shoe, and the card says why", () => {
  // as server.make_clog keeps it (refused "unfit"): made again from that model, prepared that way, refused again
  const c = { capture_id: "u", foot: "right", insole: {},
    clog: { error: "no shoe is made from this sole scan: … THE TOES ARE MISSING <here>. Scan again.", refused: "unfit" } };
  assert.equal(noShoeReason(c), "unfit");
  assert.ok(makesNoShoe(c) && !needsRescan(c) && !scanAgainFirst(c));
  // the card's printed shoe line is the refusal, in its own words: no link to make it again
  const line = refusedShoeHtml(c);
  assert.ok(line.includes("No shoe is made from this sole scan: … THE TOES ARE MISSING &#60;here&#62;. Scan again."), line);
  assert.ok(!line.includes("<a "));
  // so is a rolled forefoot's when nothing else on the card says to scan again
  assert.match(refusedShoeHtml({ capture_id: "r", clog: { error: "no shoe is made from this sole scan: …", refused: "rolled" } }),
    /No shoe is made from this sole scan/);
  // a card that already says to scan again, a plain failed shoe or a choice refused say nothing more here
  assert.equal(refusedShoeHtml({ ...c, insole: { error: "…", refused: "rolled", rescan: {} } }), "");
  assert.equal(refusedShoeHtml({ ...c, standing_rescan: { headline: "…" } }), "");
  assert.equal(refusedShoeHtml({ capture_id: "f", clog: { error: "couldn't read the model" } }), "");
  assert.ok(!makesNoShoe({ capture_id: "f", clog: { error: "couldn't read the model" } }));
  // the card's shoe line asks it for a shoe with an error
  const clog = page.slice(page.indexOf("function clogHtml("), page.indexOf("function insoleHtml("));
  assert.match(clog, /if \(r\.error\) return refusedShoeHtml\(c\);/);
});

test("a photo reconstruction marked as a sole scan with nothing made yet leads with scanning again and offers no Make insole or printed shoe", () => {
  // as server.listed_capture lists it: sole_scan_read_as_standing, and standing_rescan in Make insole's refusal's words
  const words = { headline: "No insole from this capture: it is marked as a sole scan, but … Scan this foot again.",
    detail: "A photo reconstruction is read as a foot standing on the mat …", steps: ["Scan it standing on the mat …"] };
  const c = { capture_id: "p", foot: "left", sole_scan_read_as_standing: true, standing_rescan: words };
  assert.ok(scanAgainFirst(c) && makesNoShoe(c));
  // a scan to take again, as its badge says: in Show only these and the summary, not an insole (none was made)
  assert.ok(needsAttention(c) && !needsRescan(c) && !remakeable(c));
  const sum = attentionSummary([c]);
  assert.equal(sum.shown, true);
  assert.equal(sum.headline, "1 scan to take again");
  assert.deepEqual(sum.rescan.map((x) => x.capture_id), ["p"]);
  assert.match(sum.lines[0], new RegExp(`^1 to scan again: ${STALE_SHORT.standing}, so it makes no insole`));
  // the card: the Scan again badge, no Make insole (nor its outline and length), no Make printed shoe
  assert.match(page, /scanAgainFirst\(c\) \? `<span class="badge warn">Scan again<\/span>`/);
  const row = page.slice(page.indexOf("${shoePicker(c)}") - 200, page.indexOf('"Make printed shoe"}</a>') + 30);
  assert.match(row, /scanAgainFirst\(c\) \? "" : `\$\{shoePicker\(c\)\}/);
  assert.match(row, /makesNoShoe\(c\) \? ""/);
  // and in the insole's place, the words up front: what to do first, then why, then the steps
  assert.match(page, /\$\{c\.standing_rescan \? rescanHtml\(c\.standing_rescan\)\s*: c\.insole \? insoleHtml\(c\) : ""\}/);
  const html = rescanHtml(words);
  assert.ok(html.indexOf("<strong>No insole from this capture") < html.indexOf("A photo reconstruction is read"));
  assert.ok(html.includes("<li>Scan it standing on the mat …</li>"));
});

test("a photo reconstruction marked as a sole scan whose last insole attempt failed is counted to scan again, not failed", () => {
  // as server.listed_capture lists it: a plain failed attempt (no refused), and standing_rescan
  const c = { capture_id: "p", foot: "left", sole_scan_read_as_standing: true, standing_rescan: { headline: "…" },
    insole: { error: "couldn't read the model" } };
  assert.ok(scanAgainFirst(c) && needsAttention(c) && !remakeable(c));
  const sum = attentionSummary([c, { capture_id: "f", insole: { error: "couldn't read the model" } }]);
  assert.deepEqual(sum.failed.map((x) => x.capture_id), ["f"]);
  assert.deepEqual(sum.rescan.map((x) => x.capture_id), ["p"]);
  // no insole was made from it: a scan to take again, beside the one insole that failed
  assert.equal(sum.headline, "1 insole can't be downloaded; 1 scan to take again");
  assert.match(sum.lines[0], new RegExp(`^1 to scan again: ${STALE_SHORT.standing}`));
  assert.equal(sum.lines[1], "1 failed the last time; the card says why.");
});

test("a capture with no insole whose shoe Make shoe refused for a rolled forefoot leads with scanning again, not Make insole", () => {
  // Make insole refuses it by the same rule (completeness.ball_roll_mm): the card says to scan again instead
  for (const insole of [undefined, { error: "couldn't read the model" }]) {
    const c = { capture_id: "r", foot: "right", sole_scan_read_as_standing: false, insole,
      clog: { error: "no shoe is made from this sole scan: … THE FOREFOOT WAS ROLLED ONTO ONE EDGE: …", refused: "rolled" } };
    assert.ok(scanAgainFirst(c) && needsAttention(c) && makesNoShoe(c) && !remakeable(c));
    const sum = attentionSummary([c]);
    assert.equal(sum.headline, "1 scan to take again");
    assert.deepEqual(sum.failed, []);
    assert.match(sum.lines[0], /^1 to scan again: the sole scan's forefoot was rolled onto one edge/);
    // nothing else on the card says why: the shoe's line is its refusal, in its own words
    assert.match(refusedShoeHtml(c), /No shoe is made from this sole scan: … THE FOREFOOT WAS ROLLED/);
  }
  // so does one refused as a photo reconstruction marked as a sole scan
  assert.ok(scanAgainFirst({ capture_id: "s", clog: { error: "…", refused: "standing" } }));
  // an insole made from the scan stands on its own: the shoe's refusal doesn't hide it; nor does a shoe refused
  // for another reason (unfit) or a plain failed shoe call for scanning again
  assert.ok(!scanAgainFirst({ capture_id: "i", insole: {}, clog: { error: "…", refused: "rolled" } }));
  assert.ok(!scanAgainFirst({ capture_id: "u", clog: { error: "…", refused: "unfit" } }));
  assert.ok(!scanAgainFirst({ capture_id: "f", clog: { error: "couldn't read the model" } }));
});

test("a photo reconstruction's shoe refused as one, with no insole and no standing_rescan, says why on the card", () => {
  // as server.listed_capture lists it while recon/mesh.ply is missing: the refusal stands, but the library can't read
  // the capture as one (sole_scan_read_as_standing false), so there is no standing_rescan; the shoe's refusal is the
  // card's only words for its Scan again badge
  const photo = { capture_id: "s", insole: null, sole_scan_read_as_standing: false,
    clog: { error: "no shoe is made from this model: its footbed is the first-fit insole's, and this capture is marked as a sole scan …",
      refused: "standing" } };
  assert.ok(scanAgainFirst(photo) && makesNoShoe(photo));
  assert.match(refusedShoeHtml(photo), /No shoe is made from this model: .*marked as a sole scan/);
  // once the card shows standing_rescan's words (or its insole's), not again
  assert.equal(refusedShoeHtml({ ...photo, standing_rescan: { headline: "…" } }), "");
  assert.equal(refusedShoeHtml({ ...photo, insole: { error: "…", refused: "standing", rescan: {} } }), "");
});
