// The break-in tracker page (care.html): moved out of the page so the site's CSP can forbid inline script.
// Schedule mirrors docs/SAFETY.md. Keep them in sync.
const SCHEDULE = [
  [1, 1, "1 h"], [2, 3, "2 h"], [4, 5, "3 h"], [6, 7, "4 h"], [8, 10, "6 h"], [11, 14, "All day"],
];
const targetFor = (d) => SCHEDULE.find(([a, b]) => d >= a && d <= b);
const hoursCap = (label) => (label === "All day" ? 16 : parseFloat(label));
const SKIN = [
  ["", "Choose one…"],
  ["clear", "All fine"],
  ["faded", "A red mark that went away"],
  ["persistent", "A red mark that stayed"],
  ["blister", "A blister or hot spot"],
  ["numb", "Numb or tingly"],
];
const STOP_SKIN = new Set(["blister", "numb"]);
const KEY = "footscan.breakin.v1";
const $ = (id) => document.getElementById(id);

const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } };
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch {} };
let state = Object.assign({ revision: "", start: "", days: {}, stopped: null, reviews: [] }, load());

// Which day of the plan today is: calendar days since the start date, plus one. Counted on the dates themselves
// (as UTC midnights, which are always 24 h apart), not on local midnights: a local day is 23 h long when the clocks
// go forward, and flooring that would put the person a day behind.
export function dayNumber(start = state.start, now = new Date()) {
  if (!start) return null;
  const [y, m, d] = String(start).split("-").map(Number);
  const days = Math.round((Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) - Date.UTC(y, m - 1, d)) / 86400000);
  return Number.isFinite(days) ? days + 1 : null;
}

function evaluateStop() {
  for (let d = 1; d <= 14; d++) {
    const e = state.days[d];
    if (!e) continue;
    if (e.pain === "yes") return `Day ${d}: something hurt.`;
    if (STOP_SKIN.has(e.skin)) return `Day ${d}: ${SKIN.find(([v]) => v === e.skin)[1].toLowerCase()}.`;
    if (e.skin === "persistent" && state.days[d + 1]?.skin === "persistent")
      return `Day ${d} and day ${d + 1}: a red mark was still there the next day.`;
  }
  return null;
}

// Day 1 as a person says it ("Wednesday 9 December"), for a start date still to come.
function dayOneWords(start) {
  const [y, m, d] = String(start).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
}

// The line under the start date: what to do before any day can be filled in, or when day 1 opens.
function startMessage(today) {
  if (state.stopped) return "";
  if (!state.start) {
    return state.reviews.length ? "Pick the day you start wearing it again." : "Pick the day you start wearing it.";
  }
  if (today != null && today < 1) return `Day 1 opens on ${dayOneWords(state.start)}.`;
  return "";
}

function render() {
  $("revision").value = state.revision;
  $("start").value = state.start;
  const reason = state.stopped ?? evaluateStop();
  if (reason && !state.stopped) { state.stopped = reason; save(); }
  $("stop").hidden = !state.stopped;
  $("stop-reason").textContent = state.stopped || "";
  // A stop can only be cleared through the review step, never by resetting.
  $("btn-reset").disabled = !!state.stopped;
  $("btn-reset").title = state.stopped ? "See a doctor first, then use the button above" : "";

  const today = dayNumber();
  $("start-msg").textContent = startMessage(today);
  // A day with entries saved and no start date (saved before one was needed, or the date cleared after) stays open,
  // so pain or a skin change can still be reported there and the stop rule still applies; the line above still asks
  // for the date. Every other day stays shut until the date is set: with no date there is no today, and opening
  // days ahead would undo the day-by-day ramp.
  const entered = (e) => !!e && Object.values(e).some((v) => v != null && v !== "");
  const html = [];
  for (let d = 1; d <= 14; d++) {
    const [, , label] = targetFor(d);
    const e = state.days[d] || {};
    const future = today != null && d > today;
    // No start date, no day to fill in: a day's hours only mean something against the plan for that day.
    const locked = !!state.stopped || future || (!state.start && !entered(e));
    const over = e.hours != null && e.hours !== "" && Number(e.hours) > hoursCap(label);
    const persistentOnce = e.skin === "persistent";
    html.push(`<div class="card day${d === today ? " today" : ""}${locked ? " locked" : ""}">
      <div><div class="num">Day ${d}${d === today ? ' <span class="badge brand">today</span>' : ""}</div>
        <div class="target">target ${label}</div><div class="hint">walking only</div></div>
      <div class="inputs">
        <div class="field"><label for="h${d}">Hours worn</label>
          <input id="h${d}" data-day="${d}" data-k="hours" type="number" min="0" max="24" step="0.25" inputmode="decimal" value="${e.hours ?? ""}" ${locked ? "disabled" : ""}></div>
        <div class="field skin"><label for="s${d}">How did your feet look?</label>
          <select id="s${d}" data-day="${d}" data-k="skin" ${locked ? "disabled" : ""}>${SKIN.map(([v, t]) =>
            `<option value="${v}"${e.skin === v ? " selected" : ""}>${t}</option>`).join("")}</select></div>
        <div class="field"><label for="p${d}">Did anything hurt?</label>
          <select id="p${d}" data-day="${d}" data-k="pain" ${locked ? "disabled" : ""}>
            <option value=""${!e.pain ? " selected" : ""}>—</option>
            <option value="no"${e.pain === "no" ? " selected" : ""}>No</option>
            <option value="yes"${e.pain === "yes" ? " selected" : ""}>Yes</option></select></div>
        ${over ? `<p class="flag" style="color:var(--warn)">That is more than today's plan. Going faster can hurt.</p>` : ""}
        ${persistentOnce && !state.stopped ? `<p class="flag" style="color:var(--warn)">Leave the insole out until the red mark is gone. If it is still there tomorrow, stop and see a doctor.</p>` : ""}
      </div></div>`);
  }
  $("days").innerHTML = html.join("");
  renderRamp(today);
}

// The plan at a glance, drawn from the same SCHEDULE as the day list.
function renderRamp(today) {
  const caps = SCHEDULE.map(([a, b, label]) =>
    `<span class="ramp-cap" style="grid-column:${a} / ${b + 1}">${label}</span>`).join("");
  const bars = [];
  for (let d = 1; d <= 14; d++) {
    const [, , label] = targetFor(d);
    const logged = state.days[d]?.hours != null && state.days[d].hours !== "";
    const cls = [d === today ? "today" : "", logged ? "logged" : ""].join(" ");
    bars.push(`<button type="button" class="ramp-day ${cls}" data-day="${d}" style="grid-column:${d}"
      aria-label="Day ${d}: up to ${label === "All day" ? "all day" : label.replace(" h", " hours")}${d === today ? ", today" : ""}. Go to day ${d}.">
      <span class="bar" style="height:${(100 * hoursCap(label)) / 16}%"></span><span class="ramp-num">${d}</span></button>`);
  }
  $("ramp").innerHTML = caps + bars.join("");
  $("ramp").classList.toggle("stopped", !!state.stopped);
}

$("ramp").addEventListener("click", (e) => {
  const btn = e.target.closest(".ramp-day");
  if (!btn) return;
  const card = $(`h${btn.dataset.day}`)?.closest(".day");
  if (!card) return;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  card.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "center" });
  card.classList.remove("flash");
  void card.offsetWidth; // restart the highlight if it's tapped twice
  card.classList.add("flash");
});

$("days").addEventListener("change", (ev) => {
  const el = ev.target;
  if (!el.dataset.day) return;
  const d = el.dataset.day;
  state.days[d] = { ...(state.days[d] || {}), [el.dataset.k]: el.value };
  save(); render();
});
$("revision").addEventListener("input", (e) => { state.revision = e.target.value; save(); });
$("start").addEventListener("change", (e) => { state.start = e.target.value; save(); render(); });
$("btn-reset").addEventListener("click", () => {
  if (state.stopped) return;
  if (!confirm("Clear all entries?")) return;
  state = { revision: "", start: "", days: {}, stopped: null, reviews: state.reviews };
  save(); render();
});

const signedOff = () => $("reviewed-ack").checked && !!$("reviewer").value.trim();
const syncResume = () => {
  $("btn-resume").disabled = !signedOff();
  $("resume-hint").hidden = signedOff();       // why the button is off, while it is
};
$("reviewer").addEventListener("input", syncResume);
$("reviewed-ack").addEventListener("change", syncResume);
$("btn-resume").addEventListener("click", () => {
  // Checked again here, not only through the button's disabled state: a stop is only cleared by a sign-off made for it.
  if (!state.stopped || !signedOff()) { syncResume(); return; }
  state.reviews.push({ at: new Date().toISOString(), by: $("reviewer").value.trim(), reason: state.stopped });
  // Resuming starts the protocol again from day 1: the flagged entries stay in the review log.
  state = { ...state, days: {}, start: "", stopped: null };
  // The sign-off was for this stop only. Clear it, so a later stop needs a new one.
  $("reviewed-ack").checked = false;
  $("reviewer").value = "";
  $("stop").querySelector("details").open = false;
  syncResume();
  save(); render();
  // The start date was cleared with the days: take the person to it, with the line under it saying what to do.
  $("start").focus();
});

render();
import("/assets/interact.js").then(({ growBars }) => growBars($("ramp")), () => {}); // the bars' grow-in is decoration only
