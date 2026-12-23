// Studio: which insoles in the capture library need something done before they can be downloaded, and what. Kept
// apart from captures-page.js (which needs the page) so the counts and words can be tested on their own.
import { esc } from "./studio.js";

// Why an insole is out of date, in a few words (STALE_MESSAGES on the server says it in full)
export const STALE_SHORT = {
  model: "the 3D model was replaced or rebuilt", shoe: "the shoe it was cut to was saved again or removed",
  prep: "the way sole scans are prepared has changed", outline: "cut to the foot's own outline, from before the generic outline",
  surface: "made before the smooth designed footbed",
  arch_wall: "its arch bulges past the outline, from before the plain outline (23 Dec 2026)",
  standing: "a photo reconstruction marked as a sole scan, never checked for a forefoot rolled onto one edge",
};

// An insole that can't be downloaded until it's made again: it no longer matches what it was made from, or the
// last attempt failed. A sole scan with a rolled forefoot makes no insole: Make insole refuses it (refused
// "rolled"), and one made from it before that refusal ("rolled") can't be downloaded. Made again, that scan makes
// no insole (the fill would be a wedge, posting), so that foot is scanned again instead: never made again from
// here, nor counted as failed. A new scan is a new capture; the old one stays in the library. A refusal whose kind
// of scan is prepared another way since comes stale (server.REFUSED_PREPARED_SINCE): to make again, not failed.
// An insole from a photo reconstruction marked as a sole scan ("standing", server.sole_scan_read_as_standing) is
// scanned again too: it was never checked for a rolled forefoot, and made again it makes no insole. So is such a
// capture Make insole refused (refused "standing"): made again, it is refused again, so it isn't counted as failed.
const standing = (c) => (Boolean(c.insole?.stale) && c.insole.stale_reason === "standing") || c.insole?.refused === "standing";
export const needsRescan = (c) => (Boolean(c.insole?.stale) && c.insole.stale_reason === "rolled")
  || c.insole?.refused === "rolled" || standing(c);
// the insole's last attempt has an error: its record has the key, whatever it holds (an empty one too), as
// server.scan_again and the Status page's counts ask it ("error" in the record)
const hasError = (r) => r != null && typeof r === "object" && "error" in r;
// no insole was made from this capture (none tried yet, or the last attempt has an error)
const noInsole = (c) => !c.insole || hasError(c.insole);
// A capture to scan again: one notion for the card (its Scan again badge, no Make insole), the summary, Show only
// these and the Status page's counts (server.scan_again, the same rule). Its insole says so (needsRescan); or it is a
// photo reconstruction marked as a sole scan whose insole doesn't say so yet (server.listed_capture's
// standing_rescan: nothing made, or a plain failed attempt); or no insole was made from it and Make shoe refused
// the scan for a rolled forefoot or as such a reconstruction (the shoe's refused "rolled" or "standing"): Make
// insole would refuse it by the same rule (completeness.ball_roll_mm). Counted to scan again, never as failed.
export const scanAgainFirst = (c) => needsRescan(c) || Boolean(c.standing_rescan)
  || (noInsole(c) && ["rolled", "standing"].includes(c.clog?.refused));
export const needsAttention = (c) => Boolean(c.insole?.stale) || hasError(c.insole) || scanAgainFirst(c);
export const remakeable = (c) => Boolean(c.insole?.stale) && !scanAgainFirst(c);
const failed = (c) => hasError(c.insole) && !c.insole.stale && !scanAgainFirst(c);
// to scan again as a photo reconstruction marked as a sole scan, in those words (else for a rolled forefoot)
const photoRescan = (c) => standing(c) || Boolean(c.standing_rescan) || c.clog?.refused === "standing";
// Why no printed shoe is offered from this capture (no Make printed shoe, no open or Make it again link, no Make
// button on the shoe's page), or null. "standing": a photo reconstruction marked as a sole scan
// (server.sole_scan_read_as_standing, which the library lists for every capture), whatever was made from it: its
// insole or shoe refused or made before the refusal ("standing", server.CLOG_STALE_MESSAGES), or nothing yet.
// "rolled": the card says to scan again for a rolled forefoot, or Make shoe refused the scan for one (the shoe's
// refused "rolled", server.make_clog). Made again, either makes no shoe, whatever the insole is (none yet, or a
// failed attempt). "unfit": Make shoe refused the scan for another of footwear.unfit_for_a_footbed's reasons (an end
// missing, torn, not one foot; the shoe's refused "unfit", which the library drops once the model or the
// preparation changes): made again from it, it is refused again. Its saved error says why.
export function noShoeReason(c) {
  if (standing(c) || c.sole_scan_read_as_standing || c.clog?.refused === "standing"
    || (Boolean(c.clog?.stale) && c.clog.stale_reason === "standing")) return "standing";
  if (needsRescan(c) || c.clog?.refused === "rolled") return "rolled";
  if (c.clog?.refused === "unfit") return "unfit";
  return null;
}
export const makesNoShoe = (c) => noShoeReason(c) !== null;
// The saved refusal of a shoe Make shoe refused for the scan itself ("rolled", "unfit", or "standing": a photo
// reconstruction marked as a sole scan), as the card's printed shoe line: the card offers no Make printed shoe for
// it, so it says why. A "standing" refusal stands while the reconstruction is missing (server
// _no_longer_a_photo_sole_scan), when the library lists no standing_rescan: with no insole made, these are then the
// only words on the card for its Scan again badge. "" when the card already shows the words to scan again (its
// insole's, or standing_rescan's), and for any other shoe.
export function refusedShoeHtml(c) {
  const r = c.clog;
  if (!r?.error || !["rolled", "unfit", "standing"].includes(r.refused) || needsRescan(c) || c.standing_rescan) return "";
  return `<p class="hint" style="color:var(--warn);margin:8px 0 0">${esc(sentence(r.error))}</p>`;
}
// The insole line on a card to scan again (scanAgainFirst) whose insole is listed out of date with no insole made (a
// refusal under an earlier preparation, server.REFUSED_PREPARED_SINCE, which says to make it again): Make shoe has
// refused the scan since, as it is prepared now, for a rolled forefoot (or as a photo reconstruction marked as a
// sole scan), and Make insole refuses it by the same rule, so the card offers no Make insole and this line says to
// scan again instead. The shoe's own refusal, below on the card (refusedShoeHtml), says what was found. "" otherwise.
export function scanAgainInsoleText(c) {
  if (!hasError(c.insole) || !c.insole.stale || !scanAgainFirst(c)) return "";
  return c.clog?.refused === "standing"
    ? `No insole from this capture: ${STALE_SHORT.standing}, so Make insole refuses it (Make shoe refused it for that). `
      + "Scan this foot again standing on the mat, or as a sole scan with the iPhone app; the old scan stays in the library."
    : "No insole from this scan: as sole scans are prepared now, its forefoot reads as rolled onto one edge (Make shoe "
      + "refused it for that), and Make insole refuses such a scan too. Scan this foot again with the ball of the foot "
      + "level; the old scan stays in the library.";
}
// A saved refusal starts in lower case ("no shoe is made from this sole scan: …"): as a line of its own, capitalised
export const sentence = (t) => String(t).charAt(0).toUpperCase() + String(t).slice(1);
// a scan to take again with no insole made from it (refused, failed or none tried), not an insole made before the
// refusal
const refusedScan = (c) => scanAgainFirst(c) && noInsole(c);

// The library's summary of them: a short headline, then one line per group (scan again first), plain text
// (nothing in it comes from a capture). The headline counts scans Make insole refused apart from insoles: none was
// made from them.
export function attentionSummary(captures) {
  const remake = captures.filter(remakeable), rescan = captures.filter(scanAgainFirst), broke = captures.filter(failed);
  const s = (k) => (k === 1 ? "" : "s");
  const why = {};
  for (const c of remake) why[c.insole.stale_reason] = (why[c.insole.stale_reason] || 0) + 1;
  const reasons = Object.entries(why).map(([k, m]) => `${STALE_SHORT[k] || "it no longer matches"} (${m})`).join("; ");
  const scans = rescan.filter(refusedScan).length;
  const n = remake.length + broke.length + rescan.length - scans;
  const said = [n ? `${n} insole${s(n)} can't be downloaded` : "", scans ? `${scans} scan${s(scans)} to take again` : ""];
  const headline = said.filter(Boolean).join("; ") || "Every insole is up to date.";
  const rolled = rescan.filter((c) => !photoRescan(c)).length, photo = rescan.filter(photoRescan).length;
  const stay = (k) => `the old scan${s(k)} stay${k === 1 ? "s" : ""} in the library.`;
  const lines = [
    rolled ? `${rolled} to scan again: the sole scan's forefoot was rolled onto one edge, so it makes no `
      + "insole (it would put a wedge under the raised side). Scan that foot again with the ball of the foot level; "
      + stay(rolled) : "",
    photo ? `${photo} to scan again: ${STALE_SHORT.standing}, so it makes no insole (a rolled forefoot would get a `
      + "wedge under the raised side). Scan that foot again standing on the mat, or as a sole scan with the iPhone "
      + `app; ${stay(photo)}` : "",
    remake.length ? `${remake.length} out of date, to make again: ${reasons}.` : "",
    broke.length ? `${broke.length} failed the last time; the card says why.` : "",
  ].filter(Boolean);
  return { headline, lines, remake, rescan, failed: broke, shown: Boolean(n + scans) };
}

// A sole scan whose forefoot was rolled onto one edge makes no insole (server.rolled_rescan's words): what to do
// first, then what was found and why, then the retake steps. The library's card (which then offers no Make insole
// or printed shoe) and the insole's 3-D page both show it so.
export function rescanHtml(w) {
  return `<div style="margin:8px 0 0">
    <p class="hint" style="color:var(--warn);margin:0"><strong>${esc(w.headline)}</strong></p>
    <p class="hint" style="margin:4px 0 0">${esc(w.detail)} No printed shoe is made from it either.</p>
    <p class="hint" style="margin:6px 0 2px">Before scanning again:</p>
    <ol class="hint" style="margin:0;padding-left:1.3em">${(w.steps || []).map((t) => `<li>${esc(t)}</li>`).join("")}</ol></div>`;
}

// The printed shoe line on a card that says to scan again (``rescanHtml``): no shoe is made from that scan (the
// clog page refuses it, footwear.unfit_for_a_footbed), so a shoe made from this capture before isn't offered as one
// to open or make again. Made from this model before the refusal, its footbed has the same wedge; made from an
// earlier model (stale), it no longer matches. "" when there is no shoe (or only a failed attempt).
export function earlierClogHtml(clog) {
  if (!clog || clog.error) return "";
  // a photo reconstruction marked as a sole scan: its shoe says why in its own words (server.CLOG_STALE_MESSAGES)
  if (clog.stale_reason === "standing") return `<p class="hint" style="color:var(--warn);margin:8px 0 0">${esc(clog.stale_message)}</p>`;
  return `<p class="hint" style="color:var(--warn);margin:8px 0 0">${clog.stale
    ? "A printed shoe was made from an earlier 3D model of this capture: it no longer matches, and none is made from this scan."
    : "A printed shoe was made from this scan before such a scan was refused: its footbed has the same wedge under the raised side, so don't print it."}</p>`;
}
