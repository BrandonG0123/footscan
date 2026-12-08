import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

// import-page.js runs against the page (it imports /assets/studio.js by its served path), so it is read as text.
const page = readFileSync(new URL("../../web/assets/import-page.js", import.meta.url), "utf8");

test("the scale reading is sent only when its field is shown (a loaded foot scan), never left over from another choice", () => {
  const sent = page.match(/load_kg:([^,]+),/);
  assert.ok(sent, "the import sends load_kg");
  assert.match(sent[1], /^\s*\$\("load-field"\)\.hidden \? null : /);
  assert.match(page, /\$\("load-field"\)\.hidden = \(c !== "swb" && c !== "fwb"\) \|\| kind === "impression";/);
});
