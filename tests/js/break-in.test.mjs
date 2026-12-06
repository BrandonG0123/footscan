import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { BREAK_IN_HTML } from "../../web/assets/break-in.js";

const page = (name) => readFileSync(new URL(`../../web/assets/${name}`, import.meta.url), "utf8");

test("the break-in shown with a made insole or shoe is docs/SAFETY.md's schedule, skin check and stop rule", () => {
  for (const must of ["1 hour on day one", "over two weeks", "walking only", "skin of both feet after every wear",
    "Stop at once", "any new pain", "numbness, tingling or burning", "still there the next day", "old pain getting worse",
    '<a href="/care.html">']) {
    assert.ok(BREAK_IN_HTML.includes(must), must);
  }
});

test("the studio's insole and clog pages carry it next to their files, each with its own sport rule", () => {
  for (const name of ["insole-page.js", "clog-page.js"]) {
    const js = page(name);
    assert.match(js, /^import \{ BREAK_IN_HTML \} from "\.\/break-in\.js";$/m, name);
    assert.ok(js.includes("${BREAK_IN_HTML}"), name);
    assert.ok(!js.includes("break-in as on the"), name);          // not only a pointer to the sheet
  }
  assert.match(page("insole-page.js"), /no sport until a [^<]*signed the summary sheet/);
  assert.match(page("clog-page.js"), /never sport, whoever signs\s+the summary sheet/);
});
