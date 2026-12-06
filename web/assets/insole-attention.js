// Studio: which insoles in the capture library need something done before they can be downloaded, and what. Kept
// apart from captures-page.js (which needs the page) so the counts and words can be tested on their own.

// Why an insole is out of date, in a few words (STALE_MESSAGES on the server says it in full)
export const STALE_SHORT = {
  model: "the 3D model was replaced or rebuilt", shoe: "the shoe it was cut to was saved again or removed",
  prep: "the way sole scans are prepared has changed", outline: "cut to the foot's own outline, from before the generic outline",
  surface: "its top follows the scan's every bump, from before the smooth designed footbed",
};

// An insole that can't be downloaded until it's made again: it no longer matches what it was made from, or the
// last attempt failed. One made from a sole scan with a rolled forefoot ("rolled") can't be downloaded either, but
// made again that scan makes no insole (the studio refuses it: the fill would be a wedge, posting): that foot is
// scanned again instead, so it is never made again from here.
export const needsAttention = (c) => Boolean(c.insole?.stale || c.insole?.error);
export const needsRescan = (c) => Boolean(c.insole?.stale) && c.insole.stale_reason === "rolled";
export const remakeable = (c) => Boolean(c.insole?.stale) && !needsRescan(c);

// The library's summary of them: a headline and one line per group, plain text (nothing in it comes from a capture)
export function attentionSummary(captures) {
  const remake = captures.filter(remakeable), rescan = captures.filter(needsRescan);
  const failed = captures.filter((c) => c.insole?.error);
  const s = (k) => (k === 1 ? "" : "s");
  const why = {};
  for (const c of remake) why[c.insole.stale_reason] = (why[c.insole.stale_reason] || 0) + 1;
  const reasons = Object.entries(why).map(([k, m]) => `${STALE_SHORT[k] || "it no longer matches"} (${m})`).join("; ");
  const n = remake.length + failed.length;
  const headline = [
    n ? `${n} insole${s(n)} can't be downloaded until made again` : "",
    rescan.length ? `${rescan.length} insole${s(rescan.length)} can't be downloaded until that foot is scanned again` : "",
  ].filter(Boolean).join("; ") || "Every insole is up to date.";
  const lines = [
    remake.length ? `${remake.length} out of date: ${reasons}.` : "",
    rescan.length ? `${rescan.length} made from a sole scan with its forefoot rolled onto one edge: made again, that scan `
      + "makes no insole (it would put a wedge under the raised side), so scan that foot again with the ball of the foot level." : "",
    failed.length ? `${failed.length} failed the last time; the card says why.` : "",
  ].filter(Boolean);
  return { headline, lines, remake, rescan, failed, shown: Boolean(n || rescan.length) };
}
