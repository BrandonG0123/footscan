// The break-in, in short, for the studio's pages that hand over something to wear (the insole, the clog): the
// default schedule, the skin check and the stop rule of docs/SAFETY.md, requirement 2, and where the whole of it
// is (/care.html, the break-in tracker). The summary sheet carries the full table. Each page leads with its own
// sport sentence: an insole only after a clinician has signed the sheet, a clog never. Don't soften or shorten this.

// One line each, so the stop rule reads as a rule and not as the tail of a paragraph.
export const BREAK_IN_LINES = [
  "<strong>Break-in:</strong> 1 hour on day one, building up over two weeks to all day, walking only.",
  "<strong>Skin check:</strong> Check the skin of both feet after every wear.",
  "<strong>Stop at once</strong> on any new pain (foot, ankle, shin, knee, hip or back), numbness, tingling or "
    + "burning, a red mark, blister or other skin finding still there the next day, or an old pain getting worse.",
  "<strong>Don't wear it again</strong> until it has been looked at.",
  '<a href="/care.html">The break-in and skin checks</a>.',
];

export const BREAK_IN_HTML = `<ul class="break-in">${BREAK_IN_LINES.map((l) => `<li>${l}</li>`).join("")}</ul>`;

// The safety note a page puts above its download buttons: the page's own sport sentence in bold first (`lead`),
// anything it adds in plain words (`more`), then the break-in lines.
export function safetyNote(lead, more = "") {
  return `<div class="callout warn safety-note" role="note"><p><strong>${lead}</strong>${more ? ` ${more}` : ""}</p>
    ${BREAK_IN_HTML}</div>`;
}
