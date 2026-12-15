// Studio: a made insole's download row, the same on its library card (captures-page.js) and its 3D preview
// (insole-page.js): the buttons, then one line saying what the files are. Pure (no page, no fetch), so it can be
// tested on its own. Each page puts its safety note (break-in.js safetyNote) ABOVE this row: keep it there.
//
// The insole's TPU project (``tpu_project`` in its report: insole.json, and the capture listing's insole) comes in
// three shapes:
//   present  {file, id, printer, process, filament, bed_type, firm_infill_pct: int|null, base_infill_pct: int}:
//            the project is the main button. It downloads as insole-tpu.3mf?v=<id>; the studio refuses (409) a v
//            that isn't the current insole's, so a page drawn for an older insole can't hand out a newer one's.
//   failed   {error}: the studio tried and couldn't write it. The plain 3MF is the main button and the line says why.
//   absent   an insole made before the studio wrote projects ("legacy"): the plain 3MF, and how to get the project.
// Anything else (no valid id and no error, a field missing, a field of the wrong type, another file name, a fractional
// or out-of-range percentage) is read as failed, in the studio's words
// that its record can't be read: never a TPU link built from a record that doesn't hold together.
import { esc } from "./studio.js";

// The project's id as the studio writes it (a hex digest); nothing else goes on the download's ?v=
const VALID_ID = /^[0-9a-f]{8,64}$/;
// The project's file name: the download link is built for this name, so a record naming any other file doesn't hold
const PROJECT_FILE = "insole-tpu.3mf";
const UNREADABLE = "the studio's record of the TPU project can't be read";

// An infill percentage as the studio writes it: a whole number from 0 to 100 (no fractions, no strings)
const isPct = (v) => Number.isInteger(v) && v >= 0 && v <= 100;
const isText = (v) => typeof v === "string" && v.trim() !== "";
const has = (o, key) => Object.prototype.hasOwnProperty.call(o, key);

// Every field of a present record, of the type the studio writes (server._write_tpu_project): the file, a valid id,
// four non-empty names, the base infill, and firm_infill_pct always there, either null (no zone) or a percentage
function isPresent(tpu) {
  return tpu.file === PROJECT_FILE
    && typeof tpu.id === "string" && VALID_ID.test(tpu.id)
    && ["printer", "process", "filament", "bed_type"].every((k) => isText(tpu[k]))
    && isPct(tpu.base_infill_pct)
    && has(tpu, "firm_infill_pct") && (tpu.firm_infill_pct === null || isPct(tpu.firm_infill_pct));
}

/**
 * Which of the shapes ``tpu`` is: {kind: "present", tpu} | {kind: "legacy"} | {kind: "failed", error}.
 * Malformed records come back as failed with UNREADABLE as their error.
 */
export function tpuProjectState(tpu) {
  if (tpu === undefined || tpu === null) return { kind: "legacy" };
  if (typeof tpu !== "object" || Array.isArray(tpu)) return { kind: "failed", error: UNREADABLE };
  if (has(tpu, "error")) return { kind: "failed", error: isText(tpu.error) ? tpu.error : UNREADABLE };
  return isPresent(tpu) ? { kind: "present", tpu } : { kind: "failed", error: UNREADABLE };
}

// The studio's words as one sentence: first letter upper case, ended once (no "..")
function sentence(said) {
  const s = said.trim().replace(/\.{2,}$/, ".");
  const up = s.charAt(0).toUpperCase() + s.slice(1);
  return /[.!?…]$/.test(up) ? up : `${up}.`;
}

// /studio/captures.html#<capture>, the capture read back from the insole's files' address (/api/captures/<id>/insole/)
function libraryHref(base) {
  const m = /\/api\/captures\/([^/]+)\/insole\/$/.exec(base);
  if (!m) return "/studio/captures.html";
  let id;
  try { id = decodeURIComponent(m[1]); } catch { id = m[1]; }
  return `/studio/captures.html#${id}`;
}

/**
 * The download row and its one-line hint, for the insole whose files are at ``base`` (ending in /insole/).
 * ``tpu``: the report's tpu_project as it came (undefined for a legacy insole).
 * ``preview``: the 3D preview page's address, for a 3D preview button (the card); null on the preview itself.
 * ``remake``: where Remake insole is: "card" (this card's button) or "library" (the preview page: its card there).
 */
export function insoleDownloadsHtml(base, tpu, { preview = null, remake = "card" } = {}) {
  const state = tpuProjectState(tpu);
  const plain = (cls) => `<a class="${cls}" href="${esc(base)}insole.3mf">Plain 3MF (one infill)</a>`;
  const middle = [
    preview ? `<a class="btn secondary" href="${esc(preview)}">3D preview</a>` : "",
    `<a class="btn secondary" href="${esc(base)}summary.html" target="_blank" rel="noopener">Summary sheet</a>`,
    `<a class="btn secondary" href="${esc(base)}print-notes.txt" target="_blank" rel="noopener">Print notes</a>`,
  ];
  const stl = `<a class="btn secondary" href="${esc(base)}insole.stl">STL</a>`;
  let buttons, hint;
  if (state.kind === "present") {
    const t = state.tpu;
    const zone = t.firm_infill_pct !== null;
    const tpuHref = `${base}insole-tpu.3mf?v=${encodeURIComponent(t.id)}`;
    buttons = [`<a class="btn" href="${esc(tpuHref)}">TPU project for Bambu Studio${zone ? " (firm arch zone)" : ""}</a>`,
      ...middle, plain("btn secondary"), stl];
    hint = `<p class="hint" style="margin:8px 0 0">TPU project: opens in Bambu Studio set up for the ${esc(t.printer)} and
      ${esc(t.filament)}${zone ? `; the firm arch zone prints at ${esc(t.firm_infill_pct)}% infill, the rest at ${esc(t.base_infill_pct)}%` : ""}.
      The plain 3MF and the STL are the shape only: one infill throughout, no firm arch zone.</p>`;
  } else if (state.kind === "legacy") {
    buttons = [plain("btn"), ...middle, stl];
    const next = remake === "library"
      ? `remake it from its card in the <a href="${esc(libraryHref(base))}">research library</a>.`
      : "press Remake insole to get the project that carries it.";
    hint = `<p class="hint" style="margin:8px 0 0">This insole was made before the studio wrote a TPU project. The plain 3MF
      prints at one infill, with no firm arch zone: ${next}</p>`;
  } else {
    buttons = [plain("btn"), ...middle, stl];
    hint = `<p class="hint" style="margin:8px 0 0;color:var(--warn)">No TPU project: ${esc(sentence(state.error))}
      The plain 3MF prints at one infill, with no firm arch zone.</p>`;
  }
  return `<p class="btn-row insole-downloads" style="margin:var(--gap-s) 0 0">
      ${buttons.filter(Boolean).join("\n      ")}</p>
    ${hint}`;
}
