"use strict";
/* reelcut web editor: vanilla JS, no build step.

   The screen is built around the cut itself:
     viewer          the edit itself, played live from the footage (live.js); the finished file is a second view
     stage (#insp)   the story: which pieces of the raw footage made it in, or the piece being trimmed
     tools (#panel)  one equal entry per tool: Claude, raw footage, texts, subtitles, sound, look, transitions…
     timeline (#tl)  one lane per layer; the sound and music lanes carry their own level lines            */

// ================================================================== helpers
const $ = (s, el = document) => el.querySelector(s);
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = !!v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const k of kids.flat(Infinity)) {
    if (k == null || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}
// replaceChildren() turns null into the text "null": drop empty kids first
function fill(el, ...kids) { el.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false)); return el; }
const fmt = (t) => (Math.round(t * 10) / 10).toFixed(1);
const r2 = (t) => Math.round(t * 100) / 100;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const clone = (o) => JSON.parse(JSON.stringify(o));
const pct = (v) => `${Math.round(v * 100)}%`;
function tc(t) { t = Math.max(0, t || 0); const m = Math.floor(t / 60); return `${String(m).padStart(2, "0")}:${(t - m * 60).toFixed(1).padStart(4, "0")}`; }
function mmss(t) { t = Math.max(0, Math.round(t || 0)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`; }
const secs = (t) => `${fmt(t)} שנ׳`;

const IC = {
  layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
  play: '<polygon points="6 4 20 12 6 20 6 4"/>',
  pause: '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
  cut: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.12 15.88M14.47 14.48 20 20M8.12 8.12 12 12"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  trash: '<path d="M3 6h18M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
  undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-15-6.7L3 13"/>',
  redo: '<path d="M21 7v6h-6"/><path d="M3 17a9 9 0 0 1 15-6.7L21 13"/>',
  chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  film: '<rect x="2" y="2" width="20" height="20" rx="2.5"/><path d="M7 2v20M17 2v20M2 12h20M2 7h5M2 17h5M17 17h5M17 7h5"/>',
  post: '<rect x="2" y="2" width="20" height="20" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r=".6"/>',
  sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  spark: '<path d="M12 3l1.9 5.8L20 10.7l-6.1 1.9L12 18.5l-1.9-5.9L4 10.7l6.1-1.9z"/>',
  down: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  send: '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4 20-7z"/>',
  zin: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35M11 8v6M8 11h6"/>',
  zout: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35M8 11h6"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  text: '<path d="M4 7V4h16v3M9 20h6M12 4v16"/>',
  video: '<path d="m23 7-7 5 7 5V7z"/><rect x="1" y="5" width="15" height="14" rx="2"/>',
  cc: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M7 15h4M13 15h4M7 11h10"/>',
  eye: '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
  eyeoff: '<path d="M17.9 17.9A10.9 10.9 0 0 1 12 20C5 20 1 12 1 12a18.5 18.5 0 0 1 5.1-5.9M9.9 4.2A9.1 9.1 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.2 3.2M1 1l22 22"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 1v4M12 19v4M1 12h4M19 12h4"/>',
  wand: '<path d="M15 4V2M15 16v-2M8 9h2M20 9h2M17.8 11.8 19 13M17.8 6.2 19 5M12.2 6.2 11 5M3 21l9-9"/>',
  beat: '<path d="M2 12h4l3-8 4 16 3-8h6"/>',
  up: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  vol: '<path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/>',
  mute: '<path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="m23 9-6 6M17 9l6 6"/>',
  look: '<path d="M12 2.7 6.3 8.4a8 8 0 1 0 11.4 0z"/>',
  trans: '<rect x="2" y="6" width="11" height="12" rx="2"/><path d="M17 6h3a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-3"/>',
  tall: '<path d="M12 3v18M7 8l5-5 5 5M7 16l5 5 5-5"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
  back: '<path d="M9 18l6-6-6-6"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  wave: '<path d="M3 10v4M7.5 6v12M12 3v18M16.5 7v10M21 10v4"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 6-7"/>',
};
function icon(n, size) { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "i"); if (size) { s.style.width = s.style.height = size + "px"; } s.innerHTML = IC[n] || ""; return s; }

let toastTimer;
function toast(msg, isErr = false) {
  let t = $("#toast");
  if (!t) { t = h("div", { id: "toast" }); document.body.append(t); }
  t.textContent = msg; t.className = "toast" + (isErr ? " err" : ""); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), isErr ? 7000 : 2600);
}
async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) { opts.headers["content-type"] = "application/json"; opts.body = JSON.stringify(body); }
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => null);
  if (!r.ok) { let d = data && data.detail; if (Array.isArray(d)) d = d.map((x) => x.msg).join(", "); throw new Error(d || `שגיאה ${r.status}`); }
  return data;
}
// opts: {value: label} or [[value, label], ...] (a list keeps its order; an object sorts numeric keys first)
function segc(opts, value, onChange) {
  const pairs = Array.isArray(opts) ? opts : Object.entries(opts);
  return h("div", { class: "segc" }, pairs.map(([v, l]) => h("button", { class: String(v) === String(value) ? "on" : "", onclick: () => onChange(v) }, l)));
}
// Redraw part of the page without throwing the user out of the field they are typing in.
// Fields that should survive a redraw carry a data-k name.
function keepFocus(el, draw) {
  const a = document.activeElement, key = a && el.contains(a) ? a.getAttribute("data-k") : null;
  const pos = key && typeof a.selectionStart === "number" ? [a.selectionStart, a.selectionEnd] : null;
  draw();
  const n = key ? el.querySelector(`[data-k="${key}"]`) : null;
  if (!n) return;
  n.focus();
  if (pos) { try { n.setSelectionRange(pos[0], pos[1]); } catch {} }
}
// value number `j` of the points ([time, value, value…]) at time t: straight lines between them, flat outside
function interp(points, t, j = 1) {
  if (!points.length) return 0.5;
  if (t <= points[0][0]) return points[0][j];
  for (let k = 1; k < points.length; k++) if (t <= points[k][0]) { const a = points[k - 1], b = points[k]; return a[j] + (b[j] - a[j]) * (t - a[0]) / Math.max(1e-6, b[0] - a[0]); }
  return points[points.length - 1][j];
}
function sw(label, checked, onChange) {
  return h("label", { class: "switch" }, h("input", { type: "checkbox", checked, onchange: (e) => onChange(e.target.checked) }), h("span", { class: "knob" }), h("span", {}, label));
}
// a labelled slider: the label shows the value while the thumb moves, the change is applied on release
function slider(label, value, { min, max, step, show = pct, k }, onChange) {
  const lab = h("span", {}, `${label} · ${show(value)}`);
  return h("div", { class: "field" }, lab,
    h("input", { type: "range", min, max, step, value, "data-k": k, oninput: (e) => (lab.textContent = `${label} · ${show(+e.target.value)}`), onchange: (e) => onChange(+e.target.value) }));
}

// ================================================================== words on the screen
const ROLES = { hook: "פתיחה", beat: "תוכן", payoff: "שיא", cta: "קריאה לפעולה", broll: "בי-רול" };
const REFRAME = { auto: "אוטומטי", left: "שמאל", center: "מרכז", right: "ימין", track: "מעקב אחרי פריט", fit: "כל התמונה" };
const NO_ZOOM = "בקטע שמוצג במלואו אין זום, ולכן הזום הוסר (⌘Z מחזיר)";
const ZOOMS = { none: "ללא", punch: "קירוב", in: "התקרבות איטית", out: "התרחקות איטית" };
const ZOOM_NAMES = { ...ZOOMS, keys: "נקודות" };   // a zoom drawn with points along the piece: named only where a piece has one
const LOOKS = {
  none: ["מקורי", "none"], warm: ["חם", "sepia(.22) saturate(1.15) hue-rotate(-6deg)"], cool: ["קר", "saturate(.9) hue-rotate(12deg) brightness(1.03)"],
  bw: ["שחור־לבן", "grayscale(1) contrast(1.12)"], vivid: ["צבעוני", "saturate(1.45) contrast(1.08)"],
  cinematic: ["קולנועי", "contrast(1.12) saturate(.85) hue-rotate(-10deg) brightness(.96)"], vintage: ["וינטג׳", "sepia(.45) contrast(.92) brightness(1.06) saturate(.85)"],
};
const TRANS = {
  cut: ["│", "ללא מעבר"], fade: ["◐", "עמעום"], dissolve: ["▒", "מיזוג"], fadeblack: ["■", "דרך שחור"], fadewhite: ["□", "דרך לבן"],
  slideleft: ["←", "החלקה"], slideright: ["→", "החלקה"], slideup: ["↑", "החלקה"], slidedown: ["↓", "החלקה"],
  wipeleft: ["◧", "ניגוב"], wiperight: ["◨", "ניגוב"], zoomin: ["⊕", "זום"], circleopen: ["◯", "עיגול"], pixelize: ["▦", "פיקסלים"], hblur: ["≋", "טשטוש"],
};
const POS = { top: "למעלה", center: "באמצע", bottom: "למטה" };
const OSTYLE = { hook: "כותרת", label: "תווית", cta: "קריאה לפעולה" };
const ANIMS = { fade: "עמעום", pop: "קפיצה", slide: "החלקה", none: "ללא" };
// what is running now (shown next to the spinner), and the same thing as a noun (when it did not finish)
const JOBNAME = { make: "מכין את הריל", analyze: "מנתח את החומר", plan: "Claude עורך", revise: "Claude עורך", review: "Claude בודק את התוצאה", hooks: "Claude מחפש פתיחות",
  preview: "מכין תצוגה מדויקת", render: "מייצא את הסרטון", learn: "לומד את הסגנון", export: "מכין חבילת עריכה", footage: "מנתח את החומר החדש", capcut: "מכין את הקבצים לקאפקאט" };
const JOBNOUN = { make: "הכנת הריל", analyze: "ניתוח החומר", plan: "העריכה", revise: "העריכה", review: "הבדיקה", hooks: "הצעת הפתיחות",
  preview: "התצוגה המדויקת", render: "ייצוא הסרטון", learn: "הלמידה", export: "חבילת העריכה", footage: "ניתוח החומר החדש", capcut: "הקבצים לקאפקאט" };
const CLAUDE_EDITS = ["make", "plan", "revise", "review"];  // jobs that replace the plan when they finish
const CAP_PRESETS = [
  ["קלאסי", { size: 84, color: "#FFFFFF", highlight: "#FFE500", position: "bottom", box: false, max_words: 3 }],
  ["מילה-מילה", { size: 112, color: "#FFFFFF", highlight: "#FFE500", position: "center", box: false, max_words: 1 }],
  ["נקי", { size: 68, color: "#FFFFFF", highlight: "#FFFFFF", position: "bottom", box: true, max_words: 4 }],
  ["ניאון", { size: 92, color: "#FFFFFF", highlight: "#00E5FF", position: "bottom", box: false, max_words: 2 }],
];
// what the learning is about (decisions only), and what rules were about before it was (a rule of the creator's keeps it)
const CATS = { content: "מה נכנס", order: "סדר", hook: "פתיחה", length: "אורך", pacing: "קצב", structure: "מבנה", other: "כללי" };
const OLD_CATS = { text: "טקסטים", captions: "כתוביות", look: "מראה", transitions: "מעברים", audio: "סאונד" };
// the numbers that say something about the editing (the opening, the pace), and the rest: shown, not learned from
const PERF_EDIT = { skip_rate: "אחוז דילוג (%)", avg_watch_s: "זמן צפייה ממוצע (שנ׳)", published_len_s: "אורך הסרטון שפורסם (שנ׳)" };
const PERF = { views: "צפיות", reach: "חשיפה", likes: "לייקים", comments: "תגובות", saves: "שמירות", shares: "שיתופים", follows: "עוקבים חדשים" };
const KEYS = [
  ["רווח", "ניגון ועצירה"], ["S", "חיתוך הקטע במקום הסמן"], ["D", "שכפול הנבחר"], ["Delete", "מחיקת הנבחר"],
  ["⌘Z", "ביטול הפעולה האחרונה"], ["⇧⌘Z", "ביצוע שוב"], ["← →", "פריים אחד (עם Shift: שנייה)"], ["Esc", "ביטול הבחירה"],
  ["⌘ + לחיצה על קטע", "הוספה לבחירה או הוצאה ממנה"], ["⇧ + לחיצה על קטע", "בחירת כל הקטעים עד אליו"],
  ["⌘C", "העתקת ההגדרות של הקטע הנבחר"], ["⌘V", "הדבקת ההגדרות על הקטעים הנבחרים"],
  ["⌘ + גלגלת", "הגדלה והקטנה של ציר הזמן"], ["גרירת קצה של קטע", "קיצור או הארכה"], ["גרירת קטע", "שינוי הסדר"], ["Alt בזמן גרירה", "בלי הצמדה (לקצב, לסמן, ל-100%)"],
  ["לחיצה כפולה על קו הסאונד", "נקודת עוצמה חדשה"], ["לחיצה כפולה על נקודה", "מחיקת הנקודה"],
];
const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2].map((v) => [v, `${v}×`]);

// ================================================================== timing (timing.js mirrors plan.py)
const { outDur, transAt, timeline, totalDur } = RC;
// a text as it is before anyone placed or styled it by hand (plan.TextOverlay)
const TEXT0 = { animation: "fade", x: null, y: null, size: 1, color: null, box: null, font: null };
function normalize(pl) {
  for (const s of pl.segments) { s.transition ??= "cut"; s.transition_duration ??= 0.4; s.zoom ??= "none"; s.zooms ??= []; s.zoom_amount ??= 1.15; s.zoom_x ??= 0.5; s.zoom_y ??= 0.5; s.look ??= "none"; s.volume ??= 1; s.levels ??= []; }
  pl.overlays = pl.overlays.map((o) => ({ ...TEXT0, ...o }));
  pl.layers = (pl.layers || []).map((L) => ({ ...LAYER0, ...L }));
  pl.sounds = (pl.sounds || []).map((x) => ({ ...SOUND0, ...x }));
  pl.fade_in ??= false; pl.fade_out ??= false;
  pl.music_start ??= 0; pl.music_levels ??= [];
  pl.clean_voice ??= false; pl.even_voice ??= false;
  return pl;
}
// what is shown over the picture (plan.Layer): footage or an uploaded image, at second `at` of the reel
const LAYER0 = { kind: "clip", clip_id: "", image: "", start: 0, end: 2, at: 0, over_clip: null, over_time: null, speed: 1, reframe: "auto",
  zoom: "none", zoom_amount: 1.15, zoom_x: 0.5, zoom_y: 0.5, look: "none", keep_audio: false, volume: 1, size: 1, x: 0.5, y: 0.5, corner: 0, fade: 0 };

// a sound heard on top of the reel (plan.Sound): an effect or a voice-over, from second `at` of the reel
const SOUND0 = { file: "", kind: "effect", at: 0, over_clip: null, over_time: null, start: 0, end: 1, volume: 1, fade: 0 };

// ================================================================== state
const S = {
  project: null, index: null, plan: null, sel: null, tool: "chat", allScope: false,
  tab: "decide", dec: null, decBusy: false,         // the page of a reel: the decisions (what is in, what is out and why) or the polish
  decNote: null, decFocus: null, nowSeg: null,       // the decisions page: what the last click did, the row clicked, the piece playing
  ask: null,                                         // ...and the question after a click that changed Claude's decision: why?
  hist: [], fut: [], manual: false, saveT: null, saving: false,
  pps: null, playhead: 0, job: null, pollTimer: null, showLog: false, showKeys: false,
  view: "live", live: null, liveSrc: null, liveTimer: null,   // the viewer: the live edit (live.js) or the finished file
  renderKey: null,                                   // fingerprint of the saved edit; a render is fresh when it carries the same one
  capcutKey: null, capOpen: false,                   // the same for the files for CapCut, and whether their panel is open
  draft: { chat: "", settings: null, perf: null },   // what the user typed and did not send/save yet
  music: null, peaks: {}, brand: null, csv: null, trk: null, preRevise: null, styleT: null,
  tap: null, pt: null,                               // the sound lane: the last click (for double clicks) and the point being dragged
  openMsgs: new Set(), openNotes: false, src: null,  // src: the source player of the piece being trimmed (kept across redraws)
  copied: null,                                      // the settings of a piece, copied with ⌘C: {seg, n (its number then), wide}
  addOver: false, brandImages: [], keepImages: false, // the raw-footage tool: a click puts footage over the picture; the images kept for every project
  brandSounds: [], keepSounds: false,                 // and the sounds (effects) kept for every project
  rec: null,                                         // a voice-over being recorded: {mr (the recorder), at (where in the reel it began), project}
  templates: null,                                   // the creator's video types (templates.py), once loaded
};

window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", (e) => { if (S.typesDirty) { e.preventDefault(); e.returnValue = ""; } });   // types not saved
document.addEventListener("keydown", onKey);
route();

function route() {
  // the video types edited on the style page and not saved: leaving asks first (and staying puts the address back)
  if (S.typesDirty && location.hash !== "#/style") {
    if (!confirm("יש שינויים בסוגי הסרטונים שלא נשמרו. לצאת בלי לשמור אותם?")) { history.pushState(null, "", "#/style"); return; }
    S.typesDirty = false;
  }
  // where "back" on the style page leads: the reel it was opened from, or the list of reels
  if (location.hash === "#/style" && S.here !== "#/style") {
    S.backTo = S.project && S.here ? { hash: S.here, label: `חזרה לריל ״${S.project.title}״` } : { hash: "#/", label: "חזרה לרילים שלי" };
  }
  S.here = location.hash;
  clearInterval(S.pollTimer);
  const m = location.hash.match(/^#\/p\/(.+)$/);
  if (m) return openProject(decodeURIComponent(m[1]));
  killLive();
  if (location.hash === "#/style") return renderStyle();
  renderHome();
}

function topbar(...mid) {
  const here = location.hash === "#/style";
  return h("div", { class: "topbar" },
    h("a", { class: "logo", href: "#/", title: "כל הרילים" }, h("span", {}, "reel"), "cut"),
    ...mid,
    h("div", { class: "grow" }),
    h("a", { class: "btn ghost sm" + (here ? " on" : ""), href: "#/style", "aria-current": here ? "page" : null,
      title: "מה Claude למד על סגנון העריכה שלכם, וסוגי הסרטונים" }, icon("spark"), "הסגנון שלי"));
}

// ================================================================== home
async function renderHome() {
  S.project = null;
  const app = $("#app");
  fill(app, topbar(), h("div", { class: "page" }, h("div", { class: "muted" }, "טוען…")));
  const asked = loadClaude(false);
  let projects = [];
  try { projects = await api("GET", "/api/projects"); } catch (e) { toast(e.message, true); }
  // Claude's state: when Claude cannot be used at all the card stands in place of the form, else one quiet line at
  // the bottom. With no key the answer comes at once (a saved key is checked once in ten minutes), so the page waits
  // for it a moment: a first look should not show a form that is taken away a second later.
  await Promise.race([asked, new Promise((r) => setTimeout(r, 300))]);
  const top = h("div", { id: "claudetop" }), bottom = h("div", { id: "claudebottom" }), news = h("div", { id: "news" });
  api("GET", "/api/about").then((a) => { if (a.update) fill(news, updateLine()); }).catch(() => {});
  fill($(".page"),
    news, top,
    newProjectForm(),
    projects.length ? h("section", { class: "mine" }, h("h2", {}, "הרילים שלי"),
      h("div", { class: "projects" }, projects.map((p) =>
        h("a", { class: "pcard", href: `#/p/${encodeURIComponent(p.name)}`, "data-name": p.name, title: p.has_plan ? "אפשר לגרור לכאן צילום מסך של התובנות מאינסטגרם" : null,
          ondragover: (e) => { if (p.has_plan && [...e.dataTransfer.items].some((x) => x.type.startsWith("image/"))) { e.preventDefault(); e.currentTarget.classList.add("over"); } },
          ondragleave: (e) => e.currentTarget.classList.remove("over"),
          ondrop: (e) => {
            const f = [...e.dataTransfer.files].find((x) => x.type.startsWith("image/"));
            e.currentTarget.classList.remove("over");
            if (!f || !p.has_plan) return;
            e.preventDefault();
            S.pendingShot = { name: p.name, file: f };
            location.hash = `#/p/${encodeURIComponent(p.name)}`;
          } },
          h("div", { class: "thumb", style: p.thumb ? { backgroundImage: `url("${p.thumb}")` } : {} }),
          h("div", { class: "body" }, h("strong", {}, p.title), h("div", { class: "brief" }, p.brief),
            h("div", { class: "row" },
              p.job && p.job.status === "running" ? h("span", { class: "chip warn" }, JOBNAME[p.job.kind] + "…") :
                p.outputs.final ? h("span", { class: "chip ok" }, "מוכן") : p.has_plan ? h("span", { class: "chip" }, "בעריכה") : h("span", { class: "chip" }, "חדש"),
              p.has_numbers ? h("span", { class: "chip", title: "הוזנו מספרים מאינסטגרם" }, icon("chart", 11), "יש מספרים") : null)))))) : null,
    projects.some((p) => p.has_plan) ? h("p", { class: "small muted" }, "אחרי הפרסום: גוררים צילום מסך של ״תובנות״ הריל מאינסטגרם אל הכרטיס שלו, ו-Claude קורא את המספרים.") : null,
    bottom);
  showClaude();
}

// ================================================================== Claude: the creator's key (machine.py)
// reelcut works with the creator's own Claude key. The home page says whether Claude can be reached; when it cannot,
// a card says how to get a key and takes it. The key is checked before it is kept, kept only on this computer, and
// shown masked.
const CONSOLE = "https://platform.claude.com";
const GUIDE = "https://github.com/amitzadok/reelcut/blob/main/GUIDE.md";
const INSTALL_LINE = "curl -LsSf https://raw.githubusercontent.com/amitzadok/reelcut/main/install.sh | sh";
const NO_CLAUDE = ["no_credential", "bad_key", "forbidden", "no_credit", "spend_limit"];   // nothing works until the creator acts
const ext = (href, text) => h("a", { href, target: "_blank", rel: "noopener" }, text);

async function loadClaude(fresh) {
  try { S.claude = await api("GET", "/api/claude" + (fresh ? "?fresh=1" : "")); }
  catch (e) { S.claude = { ok: false, kind: "other", message: e.message }; }
  showClaude();
}
function showClaude(open) {
  const top = $("#claudetop"), bottom = $("#claudebottom"), st = S.claude;
  if (!top || !bottom || !st) return;
  const big = !st.ok && NO_CLAUDE.includes(st.kind);
  const form = $(".startform"), waited = !!form && form.hidden;
  fill(top, big ? claudeCard(st) : null);
  fill(bottom, big ? null : open ? claudeCard(st) : claudeLine(st));
  // until Claude can be used the card is alone, with the one button that matters: the form would only refuse.
  // The reels already made stay listed: they open, and are exported, without Claude.
  if (form) form.hidden = big;
  if (waited && !big) form.querySelector("textarea").focus();   // the key works: on to the idea of the first reel
}
// the card: what to do, step by step, and the place to paste the key
function claudeCard(st) {
  const input = h("input", { id: "ckey", type: "password", dir: "ltr", autocomplete: "off", spellcheck: "false",
    placeholder: "sk-ant-…", "aria-label": "מפתח Claude" });
  const save = h("button", { class: "btn primary", type: "submit" }, "בדיקה ושמירה");
  const said = h("p", { class: "cmsg", role: "status" });
  const first = st.kind === "no_credential";
  return h("section", { class: "claude", id: "claude" },
    h("h2", {}, first ? "חיבור ל-Claude" : st.ok ? "החלפת המפתח" : "צריך לתקן את החיבור ל-Claude"),
    first ? h("p", {}, "reelcut עובד עם Claude, דרך מפתח משלכם. מחברים פעם אחת, והמפתח נשמר במחשב הזה.")
      : !st.ok ? h("p", { class: "cwarn" }, st.message) : null,
    h("ol", { class: "csteps" },
      h("li", {}, "נכנסים ל-", ext(CONSOLE, "Claude Console"), " ונרשמים. זה חשבון נפרד מ-claude.ai, ומנוי Pro לא כולל אותו."),
      h("li", {}, "בעמוד ", h("b", {}, "Billing"), " לוחצים ", h("b", {}, "Buy credits"), " (לפחות 5$), ובעמוד ",
        h("b", {}, "Spend limits"), " קובעים תקרת הוצאה לחודש."),
      h("li", {}, "בעמוד ", h("b", {}, "API keys"), " לוחצים ", h("b", {}, "Create key"),
        ", נותנים שם (למשל reelcut) ומעתיקים את המפתח. הוא מוצג רק פעם אחת."),
      h("li", {}, "מדביקים אותו כאן ולוחצים ״בדיקה ושמירה״.")),
    h("form", { class: "keyrow", onsubmit: async (e) => {
      e.preventDefault();
      if (!input.value.trim()) { input.focus(); return; }
      save.disabled = true; save.textContent = "בודק…"; said.className = "cmsg"; said.textContent = "";
      try {
        S.claude = await api("POST", "/api/claude/key", { key: input.value });
        input.value = "";
        toast(S.claude.ok ? "המפתח עובד ונשמר. אפשר ליצור ריל." : S.claude.message, !S.claude.ok);
        showClaude();
      } catch (err) {
        said.className = "cmsg cwarn"; said.textContent = err.message;
        save.disabled = false; save.textContent = "בדיקה ושמירה"; input.focus();
      }
    } }, input, save),
    said,
    h("p", { class: "small muted" }, "המפתח נשמר רק במחשב הזה, ונשלח רק ל-Claude. ", ext(GUIDE, "המדריך"),
      " מסביר כל שלב, וכמה זה עולה בערך."),
    !first ? h("button", { class: "btn ghost sm", type: "button", onclick: () => showClaude(false) }, "ביטול") : null);
}
// one quiet line when Claude can be reached (or for a moment cannot: no internet, busy, a limit)
function claudeLine(st) {
  const how = st.source === "saved" ? ["מפתח ", h("bdi", { dir: "ltr" }, st.key)]
    : st.source === "signin" ? ["דרך ", h("bdi", { dir: "ltr" }, "ant auth login")]
    : st.source === "env" ? ["מהמשתנה ", h("bdi", { dir: "ltr" }, "ANTHROPIC_API_KEY")] : [];
  return h("div", { class: "cline small" + (st.ok ? "" : " warn"), id: "claude" },
    st.ok ? h("span", { class: "chip ok" }, "✓ מחובר ל-Claude") : h("span", { class: "cwarn" }, st.message),
    how.length ? h("span", { class: "muted" }, ...how) : null,
    !st.ok ? h("button", { class: "btn ghost sm", onclick: () => loadClaude(true) }, "בדיקה חוזרת") : null,
    st.source !== "env" ? h("button", { class: "btn ghost sm", onclick: () => { showClaude(true); $("#ckey").focus(); } },
      st.source === "saved" ? "החלפת מפתח" : "הדבקת מפתח") : null,
    st.source === "saved" ? h("button", { class: "btn ghost sm", onclick: async () => {
      if (!confirm("למחוק את המפתח מהמחשב הזה? בלי מפתח, Claude לא יוכל לערוך.")) return;
      try { S.claude = await api("DELETE", "/api/claude/key"); showClaude(); } catch (e) { toast(e.message, true); }
    } }, "מחיקת המפתח") : null);
}
// a newer reelcut is out: the same line that installed it updates it
function updateLine() {
  const more = h("div", { class: "hidden small" },
    h("p", {}, "סוגרים את reelcut (את חלון הטרמינל שלו), פותחים Terminal, מדביקים את השורה הזו ולוחצים Enter:"),
    h("div", { class: "codeline" }, h("code", { dir: "ltr" }, INSTALL_LINE),
      h("button", { class: "btn sm", onclick: () => navigator.clipboard.writeText(INSTALL_LINE).then(() => toast("השורה הועתקה")) }, icon("copy", 12), "העתקה")),
    h("p", { class: "muted" }, "הרילים והמפתח נשארים כמו שהם."));
  return h("div", { class: "news small" }, h("span", {}, "יש גרסה חדשה של reelcut."),
    h("button", { class: "btn ghost sm", onclick: () => more.classList.toggle("hidden") }, "איך מעדכנים"), more);
}

const PHOTO_FILE = /\.(jpe?g|png|webp|heic|heif)$/i;   // a photo in the raw footage becomes a piece that stands still (and moves slowly)
const isVideo = (f) => !PHOTO_FILE.test(f.name) && (f.type.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi|mts)$/i.test(f.name));
const LENGTHS = [["", "Claude יחליט"], ["15", "15 שניות"], ["30", "30 שניות"], ["45", "45 שניות"], ["60", "דקה"], ["90", "דקה וחצי"]];
const LANGS = { he: "עברית", en: "English", ar: "العربية", ru: "Русский" };
// A new reel: what was filmed, what it is about, and one button. No name to think of: the folder is
// named by the date, and the reel by its idea (and then by Claude). Length and language wait behind a
// quiet link, set to what fits most reels; the reel starts being made as soon as the files are up.
function newProjectForm() {
  let files = [];
  const list = h("div", { class: "files" });
  const head = h("strong", {}), sub = h("span", { class: "muted" });
  const input = h("input", { type: "file", multiple: true, accept: "video/*,image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif", class: "hidden", onchange: () => { add(input.files); input.value = ""; } });
  const drop = h("div", { class: "drop big", tabindex: 0, role: "button", onclick: () => input.click(),
    onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } } },
  icon("up", 26), head, sub, list, input);
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => add(e.dataTransfer.files));
  function add(fl) {
    files = files.concat([...fl].filter((f) => isVideo(f) || PHOTO_FILE.test(f.name)));
    head.textContent = !files.length ? "גררו לכאן את הסרטונים והתמונות" : files.length === 1 ? "קובץ אחד מוכן" : `${files.length} קבצים מוכנים`;
    sub.textContent = files.length ? "אפשר לגרור עוד, או ללחוץ כדי להוסיף" : "או לחצו כדי לבחור מהמחשב";
    drop.classList.toggle("has", files.length > 0);
    fill(list, ...files.map((f, i) => h("span", { class: "chip" }, `${f.name} · ${PHOTO_FILE.test(f.name) ? "תמונה" : "סרטון"}`,
      h("a", { href: "#", title: "הסרה", onclick: (e) => { e.preventDefault(); e.stopPropagation(); files.splice(i, 1); add([]); } }, "✕"))));
  }
  add([]);
  const brief = h("textarea", { rows: 3, placeholder: "על מה הריל? למשל: הבוקר שלי בים, מהקפה הראשון ועד הגל הראשון. רגוע, ונגמר בקריאה לעקוב" });
  // the kind of reel: one of the creator's types (its parts are shown under it), or none. The last choice is remembered.
  let vtype = (() => { try { return localStorage.getItem(TYPE_KEY) || ""; } catch { return ""; } })();
  const types = h("div", { class: "types", id: "types" });
  const drawTypes = (list) => {
    if (vtype && !list.some((t) => t.key === vtype)) vtype = "";
    const pick = (k) => { vtype = k; try { localStorage.setItem(TYPE_KEY, k); } catch {} drawTypes(list); };
    fill(types,
      h("div", { class: "typechips", role: "radiogroup", "aria-label": "סוג הסרטון" }, h("span", { class: "small muted" }, "סוג הסרטון"),
        [...list.map((t) => [t.key, t.name]), ["", "בלי תבנית"]].map(([k, n]) => h("button", {
          type: "button", class: "pick" + (k === vtype ? " on" : ""), role: "radio", "aria-checked": String(k === vtype), "data-type": k, onclick: () => pick(k) }, n))),
      partsLine(list.find((t) => t.key === vtype)));
  };
  loadTemplates(true).then(drawTypes);
  const length = h("select", { onchange: () => sayOpts() }, LENGTHS.map(([v, l]) => h("option", { value: v }, l)));
  const lang = h("select", { onchange: () => sayOpts() }, Object.entries(LANGS).map(([v, l]) => h("option", { value: v }, l)));
  const opts = h("div", { class: "opts", hidden: true },
    h("label", {}, "אורך הריל", length), h("label", {}, "השפה שמדברים בצילומים", lang));
  const optsBtn = h("button", { type: "button", class: "linkbtn", "aria-expanded": "false", onclick: () => {
    opts.hidden = !opts.hidden; optsBtn.setAttribute("aria-expanded", String(!opts.hidden)); sayOpts();
  } });
  // the link says what was chosen, so the defaults are visible without opening it
  function sayOpts() {
    const len = LENGTHS.find(([v]) => v === length.value)[1];
    optsBtn.textContent = `אורך: ${len} · שפה: ${LANGS[lang.value]} ${opts.hidden ? "▾" : "▴"}`;
  }
  sayOpts();
  const prog = h("div", { class: "progress hidden" }, h("div"));
  const submit = h("button", { class: "btn primary big", type: "submit" }, "יצירת הריל");
  return h("form", { class: "startform", onsubmit: (e) => {
    e.preventDefault();
    if (!files.length) return toast("גררו לפחות סרטון או תמונה אחת", true);
    if (!brief.value.trim()) { brief.focus(); return toast("כתבו במשפט אחד על מה הריל", true); }
    const fd = new FormData();
    fd.append("brief", brief.value); fd.append("lang", lang.value); fd.append("start", "true");
    if (vtype) fd.append("video_type", vtype);
    if (length.value) fd.append("length", length.value);
    files.forEach((f) => fd.append("files", f));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/projects");
    prog.classList.remove("hidden"); submit.disabled = true; submit.textContent = "מעלה את הצילומים…";
    xhr.upload.onprogress = (ev) => {
      if (!ev.lengthComputable) return;
      prog.firstChild.style.width = (100 * ev.loaded / ev.total) + "%";
      submit.textContent = `מעלה את הצילומים… ${Math.round(100 * ev.loaded / ev.total)}%`;
    };
    const failed = (msg) => { submit.disabled = false; submit.textContent = "יצירת הריל"; prog.classList.add("hidden"); toast(msg, true); };
    xhr.onload = () => {
      let data = null; try { data = JSON.parse(xhr.responseText); } catch {}
      if (xhr.status >= 300) return failed((data && data.detail) || "ההעלאה לא הצליחה. נסו שוב.");
      location.hash = `#/p/${encodeURIComponent(data.name)}`;
    };
    xhr.onerror = () => failed("ההעלאה לא הצליחה: השרת לא עונה. בדקו שהוא עדיין רץ, ונסו שוב.");
    xhr.send(fd);
  } },
    h("h1", {}, "מה צילמתם היום?"), drop, brief, types,
    h("div", { class: "startrow" }, submit, h("div", { class: "grow" }), optsBtn), opts, prog);
}

// ================================================================== video types (templates.py)
// A type is a short template: the parts of a reel, in the order they play. The creator picks one for a new
// reel; Claude builds the reel along it and says which part each piece serves.
const TYPE_KEY = "reelcut.type";   // the type chosen last on the new-reel form, on this computer
async function loadTemplates(force) {
  if (!S.templates || force) {
    try { S.templates = (await api("GET", "/api/templates")).templates; } catch (e) { S.templates = S.templates || []; }
  }
  return S.templates;
}
// the parts of a type in a line, in the order they play (an optional one in brackets)
function partsLine(t) {
  return h("div", { class: "typeparts small" },
    t ? t.parts.map((p, k) => [k ? h("span", { class: "arrow" }, "←") : null,
      h("span", { class: "tpart" + (p.required ? "" : " opt"), title: [p.about, p.required ? "" : "לא חובה"].filter(Boolean).join(" · ") },
        p.required ? p.name : `(${p.name})`)])
      : h("span", { class: "muted" }, "בלי תבנית: Claude יבנה את הסדר לבד, לפי הרעיון."));
}
// the reel's type, to change: Claude's next changes follow the new one, and "עריכה חדשה מאפס" rebuilds the reel by it
function typeSelect() {
  const cur = S.project.video_type, list = S.templates || [];
  if (!S.templates) loadTemplates().then(() => { if (S.project) { renderTools(); renderDecisions(); } });
  const opts = [["", "בלי תבנית"], ...list.map((t) => [t.key, t.name])];
  if (cur && !list.some((t) => t.key === cur.key)) opts.push([cur.key, cur.name]);   // a type deleted since: still this reel's
  return h("select", { class: "typesel", "aria-label": "סוג הסרטון", "data-k": "vtype", disabled: claudeBusy(), onchange: async (e) => {
    const r = await putSettings({ video_type: e.target.value || null });
    if (!r) { e.target.value = cur ? cur.key : ""; return; }
    S.project.video_type = r.video_type;
    toast(r.video_type ? `הסוג עכשיו ${r.video_type.name}. Claude יעבוד לפיו מעכשיו. ״עריכה חדשה מאפס״ בונה את הריל מחדש לפיו.` : "הריל בלי תבנית עכשיו.");
    renderTools(); renderDecisions();
  } }, opts.map(([k, n]) => h("option", { value: k, selected: (cur ? cur.key : "") === k }, n)));
}
// on the decisions page: the parts of the reel's type in order, how much of the reel each one has, and the
// required ones with nothing in them. A click on a part plays the reel from its first piece and shows it.
function partsStrip() {
  const t = S.project.video_type, pl = S.plan;
  const head = h("div", { class: "pshead" }, h("span", { class: "small muted" }, "סוג הסרטון"), typeSelect());
  if (!t) return h("div", { class: "pstrip", id: "pstrip" }, head);
  const tl = timeline(pl), names = t.parts.map((p) => p.name);
  const loose = pl.segments.reduce((a, s, k) => a + (names.includes(s.part) ? 0 : tl[k].dur), 0);
  return h("div", { class: "pstrip", id: "pstrip" }, head,
    h("div", { class: "pparts" }, t.parts.map((p) => {
      const sec = pl.segments.reduce((a, s, k) => a + (s.part === p.name ? tl[k].dur : 0), 0);
      const k = pl.segments.findIndex((s) => s.part === p.name);
      const state = k >= 0 ? "has" : p.required ? "missing" : "none";
      const say = state === "has" ? "לחיצה מנגנת את הריל מהחלק הזה" : state === "missing" ? "חלק חובה שאין לו קטע בריל" : "לא חובה, ואין לו קטע בריל";
      return h("button", { class: "ppart " + state, "data-part": p.name, disabled: k < 0, title: [p.about, say].filter(Boolean).join(" · "),
        onclick: () => { setPlayhead(tl[k].start); showRowAt(tl[k].start + 0.01); } },
      h("span", { class: "pname" }, p.name), h("span", { class: "psec" }, state === "has" ? secs(sec) : state === "missing" ? "חסר" : "אין"));
    }),
    loose > 0.05 ? h("span", { class: "ppart loose", title: "קטעים בריל שלא שייכים לאף חלק של התבנית" },
      h("span", { class: "pname" }, "בלי חלק"), h("span", { class: "psec" }, secs(loose))) : null));
}
// the part of a piece in the reel, when it is one of the reel's type
const partOf = (s) => (S.project.video_type && s.part && S.project.video_type.parts.some((p) => p.name === s.part) ? s.part : null);

// the creator's types, on the style page: rename them, add, remove and move parts, add a type, go back to the default
async function typesEditor(card) {
  let data;
  try { data = await api("GET", "/api/templates"); } catch (e) { return fill(card, h("h2", {}, "סוגי סרטונים"), h("p", {}, e.message)); }
  let list = clone(data.templates), open = null;
  const defs = data.defaults;
  const flag = h("span", { class: "chip warn", hidden: true }, "לא נשמר");
  const saveBtn = h("button", { class: "btn primary sm", id: "savetypes", disabled: true, onclick: async () => {
    try {
      const r = await api("PUT", "/api/templates", { templates: list });
      list = clone(r.templates); S.templates = clone(r.templates);
      saveBtn.disabled = true; flag.hidden = true; S.typesDirty = false; toast("הסוגים נשמרו"); draw();
    } catch (e) { toast(e.message, true); }
  } }, "שמירת הסוגים");
  const touch = () => { saveBtn.disabled = false; flag.hidden = false; S.typesDirty = true; };
  const change = () => { touch(); draw(); };
  const move = (a, k, d) => { const [x] = a.splice(k, 1); a.splice(k + d, 0, x); };
  const newName = () => { let n = "סוג חדש", k = 2; while (list.some((t) => t.name === n)) n = `סוג חדש ${k++}`; return n; };
  const block = (t, i) => {
    const isOpen = open === t.key, def = defs.find((d) => d.key === t.key);
    return h("div", { class: "ttype" + (isOpen ? " open" : ""), "data-type": t.key },
      h("button", { class: "tthead", "aria-expanded": String(isOpen), onclick: () => { open = isOpen ? null : t.key; draw(); } },
        h("strong", {}, t.name || "בלי שם"), partsLine(t), h("span", { class: "small muted" }, isOpen ? "סגירה ▴" : "עריכה ▾")),
      isOpen ? h("div", { class: "ttbody stack" },
        h("label", { class: "field" }, "שם הסוג", h("input", { value: t.name, maxlength: 40, "data-k": "tname", oninput: (e) => { t.name = e.target.value; touch(); } })),
        h("div", { class: "small muted" }, "החלקים, לפי הסדר שבו הם מופיעים בסרטון. החלק הראשון הוא הפתיחה."),
        t.parts.map((p, k) => h("div", { class: "tpartrow", "data-part": k },
          h("span", { class: "num" }, k + 1),
          h("input", { value: p.name, maxlength: 40, placeholder: "שם החלק", "data-k": "pname", oninput: (e) => { p.name = e.target.value; touch(); } }),
          h("input", { value: p.about, maxlength: 200, placeholder: "מה נכנס בו (לא חובה)", "data-k": "pabout", oninput: (e) => { p.about = e.target.value; touch(); } }),
          h("label", { class: "tchk small", title: "כשאין לחלק חובה קטע בצילומים, הוא מסומן ״חסר״" },
            h("input", { type: "checkbox", checked: p.required, "data-k": "preq", onchange: (e) => { p.required = e.target.checked; touch(); } }), "חובה"),
          h("button", { class: "btn icon ghost", title: "להזיז למעלה", disabled: k === 0, onclick: () => { move(t.parts, k, -1); change(); } }, "↑"),
          h("button", { class: "btn icon ghost", title: "להזיז למטה", disabled: k === t.parts.length - 1, onclick: () => { move(t.parts, k, 1); change(); } }, "↓"),
          h("button", { class: "btn icon ghost danger", title: "מחיקת החלק", disabled: t.parts.length < 2, onclick: () => { t.parts.splice(k, 1); change(); } }, icon("x")))),
        h("div", { class: "row" },
          h("button", { class: "btn sm", "data-k": "addpart", disabled: t.parts.length >= 12, onclick: () => { t.parts.push({ name: "", about: "", required: true }); change(); } }, icon("plus"), "חלק"),
          h("div", { class: "grow" }),
          def ? h("button", { class: "btn sm ghost", "data-k": "reset", disabled: JSON.stringify(def) === JSON.stringify(t),
            onclick: () => { list[i] = clone(def); change(); } }, "החזרה לברירת המחדל") : null,
          h("button", { class: "btn sm ghost danger", "data-k": "deltype", disabled: list.length < 2,
            onclick: () => { if (confirm(`למחוק את הסוג ״${t.name}״? רילים שכבר נוצרו בו לא משתנים.`)) { list.splice(i, 1); open = null; change(); } } }, "מחיקת הסוג"))) : null);
  };
  const draw = () => fill(card,
    h("div", { class: "row" }, h("h2", { class: "grow" }, "סוגי סרטונים"), flag),
    h("p", { class: "muted", style: { margin: 0 } }, "לכל סוג יש תבנית: החלקים של הסרטון, לפי הסדר. כשיוצרים ריל בוחרים סוג, ו-Claude בונה את הריל לפי החלקים ואומר מה חסר. שינוי כאן חל על רילים חדשים."),
    list.map(block),
    h("div", { class: "row" },
      h("button", { class: "btn sm", id: "addtype", onclick: () => {
        const t = { key: "t" + Date.now().toString(36), name: newName(), parts: [{ name: "פתיחה", about: "", required: true }] };
        list.push(t); open = t.key; change();
      } }, icon("plus"), "סוג חדש"),
      h("div", { class: "grow" }), saveBtn));
  draw();
}

// ================================================================== style profile page
async function renderStyle() {
  S.project = null;
  const app = $("#app");
  const back = S.backTo || { hash: "#/", label: "חזרה לרילים שלי" };
  fill(app, topbar(h("a", { class: "btn ghost sm navback", id: "navback", href: back.hash, title: "חזרה למקום שממנו הגעתם" }, icon("back", 14), back.label)),
    h("div", { class: "page" }, "טוען…"));
  let prof, pub;
  try { [prof, pub] = await Promise.all([api("GET", "/api/profile"), api("GET", "/api/published")]); } catch (e) { return toast(e.message, true); }
  const page = $(".page");
  const typesCard = h("div", { class: "card stack", id: "typescard" }, h("h2", {}, "סוגי סרטונים"), h("div", { class: "muted" }, "טוען…"));
  typesEditor(typesCard);
  const pubCard = h("div", { class: "card stack", id: "pubcard" });
  let dirty = false;   // rules changed on the page and not saved: new rules from the learning wait for them
  const touch = () => { dirty = true; };
  const save = async () => {
    try { prof = await api("PUT", "/api/profile", { enabled: prof.enabled !== false, summary: prof.summary || "", rules: prof.rules || [] }); dirty = false; toast("נשמר"); draw(); }
    catch (e) { toast(e.message, true); }
  };
  // a published-videos job that finished: the rules it learned are shown, unless the page has changes of its own
  const reload = async () => {
    try {
      const fresh = await api("GET", "/api/profile");
      if (dirty) return toast("הכללים התעדכנו מהסרטונים. שמרו את השינויים שלכם ופתחו את העמוד שוב כדי לראות אותם.");
      prof = fresh; draw();
    } catch { /* the page stays as it is */ }
  };
  const draw = () => {
    const mine = (prof.rules || []).filter((r) => r.source === "user"), learned = (prof.rules || []).filter((r) => r.source !== "user");
    const ev = prof.evidence_count || {};
    const summary = h("textarea", { rows: 3, value: prof.summary || "", placeholder: "עוד אין תיאור. הוא ייכתב אחרי הלמידה הראשונה.", oninput: (e) => { prof.summary = e.target.value; touch(); } });
    const newRule = h("input", { placeholder: "כלל משלכם, למשל: תמיד לפתוח בתוצאה, לא בהקדמה" });
    const addRule = () => { if (!newRule.value.trim()) return; (prof.rules ||= []).push({ text: newRule.value.trim(), category: "other", source: "user" }); touch(); draw(); };
    newRule.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addRule(); } });
    const drop = (r) => h("button", { class: "btn icon ghost danger", title: "מחיקת הכלל", onclick: () => { prof.rules.splice(prof.rules.indexOf(r), 1); touch(); draw(); } }, icon("x"));
    fill(page,
      h("div", { class: "row" }, h("h1", { class: "grow" }, "הסגנון שלי"),
        sw("למידה מההחלטות שלי", prof.enabled !== false, (v) => { prof.enabled = v; touch(); })),
      h("p", { class: "muted", style: { margin: 0 } }, "Claude לומד איך אתם מחליטים: מה נכנס לסרטון, באיזה סדר, איך הוא נפתח, האורך והקצב. הוא לומד מהסרטונים שפרסמתם, מהתיקונים שלכם בדף ההחלטות (כשריל יוצא לקאפקאט או מיוצא), ומהמספרים מאינסטגרם. לא לומדים כאן ליטוש: כתוביות, מוזיקה, צבע ומעברים."),
      h("div", { class: "card stack" }, h("h2", {}, "הסגנון בקצרה"), summary),
      h("div", { class: "card", id: "minecard" },
        h("div", { class: "row", style: { marginBottom: "6px" } }, h("h2", { class: "grow" }, "הכללים שלי"), h("span", { class: "small muted" }, "הלמידה לא משנה ולא מוחקת אותם")),
        mine.length ? mine.map((r) => h("div", { class: "rule mine" },
          h("input", { value: r.text, onchange: (e) => { r.text = e.target.value; touch(); } }),
          h("select", { class: "catsel", onchange: (e) => { r.category = e.target.value; touch(); } },
            Object.entries({ ...CATS, ...(OLD_CATS[r.category] ? { [r.category]: OLD_CATS[r.category] } : {}) }).map(([v, l]) => h("option", { value: v, selected: (r.category || "other") === v }, l))),
          drop(r))) : h("p", { class: "muted" }, "עוד אין כללים שכתבתם."),
        h("div", { class: "row", style: { marginTop: "10px" } }, h("div", { class: "grow" }, newRule),
          h("button", { class: "btn sm", id: "addrule", onclick: addRule }, icon("plus"), "הוספה"))),
      h("div", { class: "card", id: "learnedcard" },
        h("div", { class: "row", style: { marginBottom: "6px" } }, h("h2", { class: "grow" }, "מה למדתי"),
          h("span", { class: "small muted" }, ev.corrections != null ? `מ־${ev.corrections} רילים שערכתם ו־${ev.published || 0} סרטונים שפרסמתם` : "")),
        learned.length ? learned.map((r) => h("div", { class: "rule learned" },
          h("input", { value: r.text, title: "עריכה של הכלל הופכת אותו לכלל שלכם", onchange: (e) => { r.text = e.target.value; r.source = "user"; touch(); draw(); } }),
          h("span", { class: "chip" }, CATS[r.category] || OLD_CATS[r.category] || CATS.other),
          ruleCount(r), drop(r))) :
          h("p", { class: "muted" }, "עוד לא למדתי כלום. אחרי שריל יוצא לקאפקאט או מיוצא, או אחרי ניתוח של סרטונים שפרסמתם, יופיעו כאן כללים."),
        h("p", { class: "small muted", style: { margin: "8px 0 0" } }, "״4 מתוך 5״: בכמה מהרילים או מהסרטונים שהכלל רלוונטי אליהם הוא באמת התקיים. Claude משתמש בכללים האלה בכל עריכה חדשה.")),
      hypothesesCard(prof, (p2) => { prof = p2; dirty = false; draw(); }),
      pubCard,
      typesCard,
      h("div", { class: "card stack" }, h("h2", {}, "עיצוב הכתוביות הקבוע"),
        prof.brand ? h("div", { class: "row" }, capPreview(prof.brand),
          h("span", { class: "small muted grow" }, `${prof.brand.font} · גודל ${prof.brand.size} · עד ${prof.brand.max_words} מילים בשורה. כל פרויקט חדש מתחיל מהעיצוב הזה.`),
          h("button", { class: "btn sm ghost danger", onclick: async () => { try { prof = await api("PUT", "/api/profile/brand", { style: null }); draw(); } catch (e) { toast(e.message, true); } } }, "הסרה")) :
          h("p", { class: "muted", style: { margin: 0 } }, "עוד לא נשמר. מעצבים את הכתוביות בתוך פרויקט (בכלי ״כתוביות״) ולוחצים על ״שמירה כעיצוב הקבוע שלי״.")),
      h("div", { class: "row" }, h("button", { class: "btn primary", id: "saveprofile", onclick: save }, "שמירה")));
  };
  draw();
  publishedCard(pubCard, pub, reload);
}
const SRC = { corrections: ["מהתיקונים שלך", "רילים"], published: ["מהסרטונים שפרסמת", "סרטונים"], performance: ["מהביצועים", "רילים"] };
// "4 of 5" next to a learned rule: in how many of the reels or videos it applies to the evidence agrees, and from where
function ruleCount(r) {
  if (!r.of) return h("span", { class: "chip", title: "נלמד לפני שהלמידה התחילה לספור. הלמידה הבאה תספור אותו מחדש." }, "בלי ספירה");
  const [from, unit] = SRC[r.evidence] || ["", "רילים"];
  return h("span", { class: "chip count" + (r.support / r.of >= 0.75 ? " ok" : ""), title: (r.seen_in || []).length ? "נראה ב: " + r.seen_in.join(", ") : "" },
    h("b", {}, `${r.support} מתוך ${r.of}`), ` ${unit} · ${from}`);
}
// what the numbers suggest: hypotheses, shown to the creator only, until there are numbers for enough reels
function hypothesesCard(prof, done) {
  const n = prof.perf_reels || 0, need = prof.perf_min || 15, hyp = prof.hypotheses || [];
  return h("div", { class: "card stack", id: "hypcard" },
    h("div", { class: "row" }, h("h2", { class: "grow" }, "השערות מהביצועים"),
      h("span", { class: "chip" + (n >= need ? " ok" : ""), id: "perfcount" }, `${n} רילים עם מספרים, מתוך ${need} שצריך`)),
    h("p", { class: "small muted", style: { margin: 0 } }, n >= need
      ? "יש מספיק רילים עם מספרים: מה שהמספרים מראים נכנס ל״מה למדתי״, ו-Claude משתמש בזה."
      : `עד ${need} רילים עם מספרים, מה שהמספרים מראים הוא השערה בלבד: Claude לא משתמש בזה. אם אתם מסכימים עם השערה, הפכו אותה לכלל שלכם. את המספרים מכניסים בכפתור ״ביצועים״ בכל ריל, או בגרירת צילום מסך אל הכרטיס של הריל.`),
    hyp.length ? hyp.map((r, i) => h("div", { class: "rule hyp" },
      h("span", { class: "grow htext" }, r.text), ruleCount(r),
      h("button", { class: "btn sm", "data-k": "adopt", title: "Claude ישתמש בזה כמו בכלל שכתבתם", onclick: async () => {
        try { done(await api("POST", `/api/profile/hypotheses/${i}/adopt`)); toast("ההשערה עברה ל״הכללים שלי״"); } catch (e) { toast(e.message, true); }
      } }, "להפוך לכלל"))) : n ? h("p", { class: "muted", style: { margin: 0 } }, "עוד אין השערות.") : null);
}
// the videos the creator already published: a folder on this computer, measured once (published.py)
function publishedCard(card, pub, onLearned) {
  let pasting = false, path = "";
  const busy = () => !!pub.job && pub.job.status === "running";
  const start = async (folder) => {
    try { pub = await api("POST", "/api/published", folder ? { folder } : {}); pasting = false; draw(); watch(); } catch (e) { toast(e.message, true); }
  };
  const pick = async () => {
    try {
      const r = await api("POST", "/api/published/pick");
      if (r.folder) start(r.folder); else { pasting = true; draw(); }
    } catch (e) { pasting = true; draw(); toast(e.message, true); }
  };
  const watch = () => {
    clearInterval(S.pollTimer);
    S.pollTimer = setInterval(async () => {
      if (!document.body.contains(card)) return clearInterval(S.pollTimer);
      try { pub = await api("GET", "/api/published"); } catch { return; }
      draw();
      if (!busy()) {
        clearInterval(S.pollTimer);
        if (pub.job && pub.job.status === "error") toast(pub.job.error || "משהו השתבש", true);
        else if (pub.job && pub.job.logs.some((l) => l.includes("התעדכן"))) { toast("״הסגנון שלי״ התעדכן מהסרטונים"); onLearned(); }
      }
    }, 1500);
  };
  const pct1 = (v) => (v == null ? "—" : `${Math.round(v * 100)}%`);
  const draw = () => {
    const vs = pub.videos || [], j = pub.job;
    const input = h("input", { id: "pubpath", class: "ltr", placeholder: "/Users/…/Movies/CapCut", value: path, oninput: (e) => (path = e.target.value),
      onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); start(path); } } });
    fill(card,
      h("div", { class: "row" }, h("h2", { class: "grow" }, "הסרטונים שפרסמתי"), vs.length ? h("span", { class: "small muted" }, `${vs.filter((v) => !v.error).length} סרטונים`) : null),
      h("p", { class: "small muted", style: { margin: 0 } }, "בחרו את התיקייה שבה נשמרים הסרטונים שפרסמתם, למשל תיקיית הייצוא של קאפקאט. כל סרטון נמדד פעם אחת, על המחשב: אורך, חיתוכים, כמה ממנו דיבור, ומה נאמר ונראה בשניות הראשונות. הסרטונים לא מועתקים. התמלול לוקח זמן בפעם הראשונה."),
      h("div", { class: "row" },
        h("span", { class: "grow one ltr pubfolder", id: "pubfolder", title: pub.folder || "" }, pub.folder || h("span", { class: "muted" }, "עוד לא נבחרה תיקייה")),
        h("button", { class: "btn sm", id: "pubpick", disabled: busy(), onclick: pick }, icon("folder", 14), pub.folder ? "תיקייה אחרת" : "בחירת תיקייה"),
        pub.folder ? h("button", { class: "btn sm", id: "pubrefresh", disabled: busy(), title: "מודד סרטונים חדשים בתיקייה, ולומד מכל הסרטונים", onclick: () => start(null) }, "בדיקת סרטונים חדשים") : null),
      pasting ? h("div", { class: "row" }, h("div", { class: "grow" }, input), h("button", { class: "btn sm primary", id: "pubgo", onclick: () => start(path) }, "ניתוח"),
        h("span", { class: "small muted" }, "הדביקו את הכתובת של התיקייה")) : null,
      j && j.status === "running" ? h("div", { class: "row small", id: "pubjob" }, h("span", { class: "spinner" }), h("span", { class: "grow" }, j.logs[j.logs.length - 1] || "מתחיל…")) : null,
      vs.length ? h("div", { class: "pubtable" },
        h("div", { class: "prow phead small muted" }, h("span", {}, "הפתיחה"), h("span", {}, "קובץ"), h("span", {}, "אורך"), h("span", {}, "חיתוכים"), h("span", {}, "שוט ממוצע"), h("span", {}, "דיבור"), h("span", {}, "מה נאמר ב־3 השניות הראשונות")),
        vs.map((v) => h("div", { class: "prow" + (v.error ? " err" : ""), "data-file": v.file },
          v.strip ? h("img", { src: v.strip, loading: "lazy", title: v.opening_look || "" }) : h("span", { class: "noimg" }),
          h("span", { class: "one ltr", title: v.file }, v.file),
          v.error ? h("span", { class: "small", style: { gridColumn: "span 5", color: "var(--err)" } }, "לא הצלחתי למדוד את הסרטון הזה") : [
            h("span", {}, secs(v.length_s)), h("span", {}, v.cuts), h("span", {}, secs(v.avg_shot_s)), h("span", {}, pct1(v.speech_share)),
            h("span", { class: "small one", title: v.opening_look || "" }, v.opening_words ? `״${v.opening_words}״` : h("span", { class: "muted" }, v.opening_look || "בלי דיבור"))]))) : null);
  };
  draw();
  if (busy()) watch();
}

// ================================================================== project load
const enc = () => encodeURIComponent(S.project.name);

async function openProject(name) {
  try {
    const p = await api("GET", `/api/projects/${encodeURIComponent(name)}`);
    const switching = !S.project || S.project.name !== name;
    S.project = p;
    S.renderKey = p.render_key;
    S.capcutKey = p.capcut_key;
    S.index = p.analyzed ? await api("GET", `/api/projects/${encodeURIComponent(name)}/index`) : null;
    S.plan = p.plan ? normalize(clone(p.plan)) : null;
    if (switching) {  // nothing of the previous project may leak into this one
      killLive();
      Object.assign(S, { hist: [], fut: [], sel: null, pps: null, playhead: 0, manual: false, saving: false, tool: "chat", allScope: false, tab: "decide", capOpen: false, dec: null, decBusy: false, decNote: null, decFocus: null, nowSeg: null, ask: null, wasPlaying: false, followed: null, decScrolled: 0,
        view: "live", preRevise: null, draft: { chat: "", settings: null, perf: null }, music: null, peaks: {}, csv: null, trk: null, perfOpen: false, shotBusy: false, perfRead: null,
        openMsgs: new Set(), openNotes: false, src: null, showKeys: false, copied: null, addOver: false });
      api("GET", "/api/profile").then((prof) => { S.brand = prof.brand || null; }).catch(() => {});
      api("GET", "/api/brand/images").then((r) => { S.brandImages = r.images || []; if (S.tool === "media") renderTools(); }).catch(() => {});
      api("GET", "/api/brand/sounds").then((r) => { S.brandSounds = r.sounds || []; if (S.tool === "sound") renderTools(); }).catch(() => {});
    }
    fixSel();
    S.job = p.job;
    renderProject();
    loadMusic();
    if (running()) poll();
    // a screenshot dropped on this reel's card in the list: its numbers are read here, to be checked and saved
    if (S.pendingShot && S.pendingShot.name === name) { const f = S.pendingShot.file; S.pendingShot = null; if (S.plan) { S.perfOpen = true; renderTop(); readShot(f); } }
  } catch (e) {
    toast(e.message, true);
    fill($("#app"), topbar(), h("div", { class: "center-card" }, h("p", {}, e.message), h("a", { class: "btn", href: "#/" }, "חזרה לפרויקטים")));
  }
}

// refresh server data without touching the plan being edited
async function refreshMeta() {
  const p = await api("GET", `/api/projects/${enc()}`);
  S.project = p;
  S.renderKey = p.render_key;
  S.capcutKey = p.capcut_key;
  renderTop(); renderViewer(); renderTools();
  loadMusic();
  syncLive(); loadLive();
}
async function putSettings(body, msg) {
  try { const r = await api("PUT", `/api/projects/${enc()}/settings`, body); setKeys(r); if (msg) toast(msg); return r; }
  catch (e) { toast(e.message, true); return null; }
}

// waveform and beats of the music track (computed once on the server, then cached)
async function loadMusic() {
  const p = S.project;
  if (!p || !p.music) { S.music = null; return; }
  if (S.music && S.music.file === p.music) return;
  S.music = { file: p.music, beats: [], peaks: [], duration: 0, loading: true };
  try {
    const d = await api("GET", `/api/projects/${encodeURIComponent(p.name)}/music-analysis`);
    if (S.project && S.project.name === p.name && S.project.music === p.music) { S.music = { file: p.music, ...d }; renderTimeline(); renderTools(); }
  } catch { /* the track still plays in the render; only the drawing is missing */ }
}
function loadPeaks(cid) {
  if (S.peaks[cid]) return;
  const name = S.project.name;
  S.peaks[cid] = { loading: true };
  api("GET", `/api/projects/${enc()}/peaks/${cid}`).then((d) => { if (S.project && S.project.name === name) { S.peaks[cid] = d; drawTracks(); } }).catch(() => {});
}
const useMusic = () => !!S.project.music && S.project.use_music !== false;
const hasBeats = () => useMusic() && !!S.music && S.music.beats.length > 1;
const beatsNow = () => (hasBeats() ? RC.loopBeats(S.music, totalDur(S.plan), S.plan.music_start) : []);

// S.starting covers the moment between a click and the server's answer, so two jobs are never started at once
const running = () => !!S.starting || (!!S.job && S.job.status === "running");
const jobIs = (...kinds) => !!S.job && S.job.status === "running" && kinds.includes(S.job.kind);
const claudeBusy = () => jobIs(...CLAUDE_EDITS);
function fixSel() {
  if (!S.plan || !S.sel) return;
  if (S.sel.kind === "seg" && S.sel.i >= S.plan.segments.length) S.sel = S.plan.segments.length ? { kind: "seg", i: S.plan.segments.length - 1 } : null;
  if (S.sel && S.sel.kind === "segs") {  // several pieces: the ones that are still there; one left is a plain selection
    const is = S.sel.is.filter((k) => k < S.plan.segments.length);
    if (is.length < 2) S.sel = is.length ? { kind: "seg", i: is[0] } : null;
    else S.sel = { ...S.sel, is, at: is.includes(S.sel.at) ? S.sel.at : is[0], from: is.includes(S.sel.from) ? S.sel.from : is[0] };
  }
  if (S.sel && S.sel.kind === "ov" && S.sel.i >= S.plan.overlays.length) S.sel = null;
  if (S.sel && S.sel.kind === "ly" && S.sel.i >= S.plan.layers.length) S.sel = null;
  if (S.sel && S.sel.kind === "snd" && S.sel.i >= S.plan.sounds.length) S.sel = null;
}
// the sound (an effect, a voice-over) that is selected, or null
const selSound = () => (S.plan && S.sel && S.sel.kind === "snd" && S.plan.sounds[S.sel.i] ? S.sel.i : null);
// the layer over the picture that is selected, or null
const selLayer = () => (S.plan && S.sel && S.sel.kind === "ly" && S.plan.layers[S.sel.i] ? S.sel.i : null);
// the piece that is selected on the timeline, or null (also when several are)
const selSeg = () => (S.plan && S.sel && S.sel.kind === "seg" && S.plan.segments[S.sel.i] ? S.sel.i : null);
// every piece that is selected, in order: one, several (⌘ / ⇧ + click) or none
function selIdx() {
  if (!S.plan || !S.sel) return [];
  if (S.sel.kind === "seg") return S.plan.segments[S.sel.i] ? [S.sel.i] : [];
  return S.sel.kind === "segs" ? S.sel.is.filter((k) => k < S.plan.segments.length) : [];
}
// one way to change what is selected; a text opens the texts tool, since that is where it is edited
function select(sel, tool) {
  S.sel = sel; S.allScope = false;
  if (sel && sel.kind === "ov") S.tool = "text";
  if (tool) S.tool = tool;
  renderTimeline(); renderStage(); renderTools();
}
/* A click on piece i, on the timeline or in the story: alone, or with ⌘ (in or out of the selection) and
   ⇧ (every piece from the one clicked before). Returns false for a plain click, which the caller handles. */
function pickSeg(e, i, tool) {
  const many = e.metaKey || e.ctrlKey, range = e.shiftKey;
  if (!many && !range) return false;
  const sel = RC.pickPieces(S.sel, i, range ? (many ? "add" : "range") : "toggle");
  select(sel && sel.kind === "seg" ? { ...sel, stay: true } : sel, tool);   // stay: the story stays in view, to pick more
  return true;
}
// does the picture of piece s need its sides cut for 9:16 (render.needs_side_crop)
function isWide(s) { const c = S.index.clips[s.clip_id]; return !!c && c.display_w / c.display_h > 9 / 16 + 0.01; }
// is piece s a wide picture shown whole, over its own blurred picture (reframe 'fit'): no zoom, nothing followed
const isWhole = (s) => s.reframe === "fit" && isWide(s);
function openTool(tool) { S.tool = tool; renderTools(); renderTimeline(); }

// ================================================================== project layout
function renderProject() {
  const p = S.project;
  const app = $("#app");
  const top = h("div", { id: "top" });
  if (!p.analyzed || !S.plan) {
    fill(app, top, making());
    updateMaking();
  } else if (S.tab === "decide") {
    fill(app, top,
      h("div", { class: "decide", id: "decide" },
        h("aside", { class: "panel", id: "panel" }),
        h("section", { class: "viewer", id: "viewer" }),
        h("section", { class: "dec", id: "dec", onwheel: decScrolledByHand, ontouchmove: decScrolledByHand, onpointerdown: decScrolledByHand },
          h("div", { class: "decplay", id: "decplay", hidden: true }), h("div", { id: "declist" })),
        divider("panel"), divider("viewer")));
    applyLayout();
    startLive();
    renderViewer(); renderTools(); renderDecisions();
    loadDecisions();
  } else {
    fill(app, top,
      h("div", { class: "editor", id: "editor" },
        h("aside", { class: "panel", id: "panel" }),
        h("section", { class: "viewer", id: "viewer" }),
        h("section", { class: "insp", id: "insp" }),
        h("section", { class: "tlwrap", id: "tl" }),
        divider("tl"), divider("panel"), divider("viewer")));
    applyLayout();
    startLive();
    renderViewer(); renderTools(); renderStage(); renderTimeline();
  }
  renderTop();
}

// ---- the sizes of the windows: the borders between them can be dragged, and the sizes are remembered on this computer
const LAYOUT_KEY = "reelcut.layout";
const LAYOUT = (() => { try { return JSON.parse(localStorage.getItem(LAYOUT_KEY)) || {}; } catch { return {}; } })();  // {tl, panel, viewer}: px
const PANE = { tl: "#tl", panel: "#panel", viewer: "#viewer" };
const layoutBox = () => $("#editor") || $("#decide");   // the polish page, or the decisions page (no timeline there)
function layoutLimits() {
  const ed = layoutBox(), w = ed.clientWidth, hgt = ed.clientHeight;
  const panel = [300, Math.max(300, Math.min(700, w - 560))], pw = clamp(LAYOUT.panel ?? 384, ...panel);
  return { tl: [tlBase(), Math.max(tlBase(), hgt - 140)], panel, viewer: [200, Math.max(200, w - pw - 280)] };
}
function applyLayout() {
  const ed = layoutBox();
  if (!ed) return;
  const lim = layoutLimits();
  for (const k of Object.keys(PANE)) {
    if (LAYOUT[k] == null && !(k === "tl" && overH())) ed.style.removeProperty(`--${k}-size`);
    else ed.style.setProperty(`--${k}-size`, clamp(LAYOUT[k] ?? tlBase(), ...lim[k]) + "px");
  }
}
function setLayout(k, px) {
  if (px == null) delete LAYOUT[k]; else LAYOUT[k] = Math.round(clamp(px, ...layoutLimits()[k]));
  applyLayout();
  try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(LAYOUT)); } catch { /* private window: the size holds until the page is closed */ }
}
const tallTimeline = () => !!$("#tl") && $("#tl").clientHeight > tlBase() + 40;
function toggleTallTimeline() { setLayout("tl", tallTimeline() ? null : Math.round($("#editor").clientHeight * 0.58)); renderTimeline(); }
function divider(k) {
  const el = h("div", { class: `rz rz-${k}`, title: "גרירה משנה את גודל החלון · לחיצה כפולה מחזירה אותו לגודל הרגיל" });
  el.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const box = $(PANE[k]).getBoundingClientRect(), size0 = k === "tl" ? box.height : box.width, x0 = e.clientX, y0 = e.clientY;
    let moved = false, raf = 0;
    const onMove = (ev) => {
      // the timeline grows upwards; the side windows grow to the left, since the page runs right to left
      const d = k === "tl" ? y0 - ev.clientY : x0 - ev.clientX;
      if (!moved && Math.abs(d) < 3) return;
      if (!moved) { moved = true; document.body.classList.add(k === "tl" ? "rz-row" : "rz-col"); }
      setLayout(k, size0 + d);
      if (!raf) raf = requestAnimationFrame(() => { raf = 0; renderTimeline(); });
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
      document.body.classList.remove("rz-row", "rz-col");
      if (moved) renderTimeline();
    };
    window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
  });
  el.addEventListener("dblclick", () => { setLayout(k, null); renderTimeline(); });
  return el;
}

// ---- while the reel is being made: the steps from the footage to the first reel, and how far they got.
// The page may be closed meanwhile: the work goes on in the server, and the reel waits here.
const STEPS = [
  ["upload", "הצילומים עלו"],
  ["listen", "הקשבה לצילומים ותמלול הדיבור", "התמלול נעשה על המחשב שלכם."],
  ["edit", "Claude בוחר את הרגעים הטובים ובונה ריל", "Claude קורא את הרעיון ואת כל מה שנאמר, ובוחר מה נכנס לריל."],
  ["review", "Claude צופה בריל ובודק את הבחירות", "Claude צופה בתוצאה כמו צופה באינסטגרם, ומתקן את מה שלא עובד."],
];
// said only while it is so: the server found the speech model missing when the listening began
const MODEL_NOTE = "הפעם יורד גם מודל התמלול. זה קורה רק בפעם הראשונה, ולוקח כמה דקות.";
const MAKING = ["make", "analyze", "plan"];
const clock = (sec) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
function making() {
  const p = S.project;
  const cids = Object.keys(p.clip_info || {}).slice(0, 8);
  return h("div", { class: "making", id: "making" },
    h("h1", { id: "mktitle" }),
    h("div", { class: "mkbrief" }, `״${p.brief}״`),
    cids.length ? h("div", { class: "mkfiles" }, cids.map((cid) =>
      h("video", { src: `/clip/${enc()}/${cid}#t=0.5`, muted: true, preload: "metadata", playsinline: true, title: p.clip_info[cid].file }))) : null,
    h("div", { class: "steps", id: "mksteps" }),
    h("div", { id: "mkfoot" }));
}
function updateMaking() {
  const box = $("#mksteps");
  if (!box) return;
  const p = S.project, j = S.job && MAKING.includes(S.job.kind) ? S.job : null;
  const run = !!j && j.status === "running", failed = !!j && j.status === "error";
  const stages = (j && j.stages) || [];
  const at = Object.fromEntries(stages.map((st, i) => [st.key, { from: st.at, to: stages[i + 1] ? stages[i + 1].at : (run ? j.now : null) }]));
  const cur = stages.length ? stages[stages.length - 1].key : null;
  const order = STEPS.map(([k]) => k).filter((k) => k !== "review" || p.review !== false);
  const lastErr = (p.chat || []).filter((m) => m.error).slice(-1)[0];
  fill(box, STEPS.filter(([k]) => order.includes(k)).map(([k, label, hint]) => {
    if (k === "listen" && j && j.model_download) hint = `${hint} ${MODEL_NOTE}`;
    const done = k === "upload" || (k === "listen" && p.analyzed && cur !== "listen") || (!!cur && order.indexOf(k) < order.indexOf(cur));
    const state = done ? "done" : k === cur ? (run ? "now" : failed ? "failed" : "later") : "later";
    const t = at[k], secs = t && t.to != null ? t.to - t.from : null;
    const when = k === "upload" ? (p.clips === 1 ? "קובץ אחד" : `${p.clips} קבצים`) : (state === "now" || state === "done") && secs != null ? clock(secs) : "";
    return h("div", { class: `step ${state}`, "data-step": k },
      h("span", { class: "mark" }, state === "done" ? "✓" : state === "now" ? h("span", { class: "spinner" }) : state === "failed" ? icon("x", 14) : null),
      h("span", {}, label), h("span", { class: "when" }, when),
      state === "now" && hint ? h("span", { class: "hint" }, j.detail ? `${j.detail}. ${hint}` : hint) : null);
  }));
  $("#mktitle").textContent = run ? "מכינים את הריל" : failed || lastErr ? "משהו נעצר בדרך" : "הכול מוכן להתחלה";
  const retry = (label) => h("button", { class: "btn primary big", disabled: running(), onclick: () => startJob("make") }, label);
  fill($("#mkfoot"),
    run ? h("p", { class: "mknote" }, "אפשר לסגור את הדף: הריל ממשיך להיבנות, ומחכה כאן כשתחזרו.") :
      failed || lastErr ? h("div", { class: "mkerr" }, h("strong", {}, "לא הצלחתי לסיים את הריל"),
        h("span", {}, failed ? j.error : lastErr.text), h("span", { class: "muted" }, "מה שכבר נעשה נשמר. אפשר לנסות שוב מאותה נקודה."), retry("לנסות שוב")) :
      h("div", { class: "row" }, retry("יצירת הריל")));
}

function renderTop() {
  const top = $("#top");
  if (!top) return;
  const p = S.project, o = p.outputs, has = !!S.plan && p.analyzed;
  let pill = null;
  if (has && S.job && (S.job.status === "running" || S.job.status === "error")) {
    const r = S.job.status === "running";
    pill = h("div", { class: "jobpill" + (r ? "" : " err"), title: "לחיצה מציגה את הפירוט", onclick: (e) => { if (e.target.closest(".joblog")) return; S.showLog = !S.showLog; renderTop(); } },
      r ? h("span", { class: "spinner" }) : icon("x"),
      r ? (JOBNAME[S.job.kind] || S.job.kind) + "…" : "לא הושלם: " + (JOBNOUN[S.job.kind] || ""),
      r ? h("span", { class: "jobline", id: "jobline" }, S.job.logs[S.job.logs.length - 1] || "") : null,
      S.showLog ? h("div", { class: "joblog", id: "joblog" }, S.job.error ? h("div", { style: { color: "var(--err)" } }, S.job.error, "\n\n") : null, S.job.logs.join("\n")) : null);
  }
  top.replaceWith(h("div", { id: "top" }, topbar(
    h("a", { class: "btn ghost sm navback", id: "navhome", href: "#/", title: "חזרה לרשימת הרילים" }, icon("back", 14), "הרילים שלי"),
    h("span", { class: "muted" }, "/"), h("span", { class: "crumb" }, p.title),
    has ? h("nav", { class: "tabs" }, [["decide", "החלטות", "מה נכנס לריל, מה נשאר בחוץ ולמה"], ["polish", "ליטוש", "ציר הזמן וכלי העריכה"]].map(([k, label, tip]) =>
      h("button", { class: S.tab === k ? "on" : "", id: `tab-${k}`, title: tip, onclick: () => setTab(k) }, label))) : null,
    h("span", { class: "savestate", id: "savestate" }),
    h("div", { class: "grow" }), pill, h("div", { class: "grow" }),
    has ? perfButton() : null,
    has ? capcutButton() : null,
    has ? h("button", { class: "btn sm", id: "btnrender", disabled: running(), onclick: () => doRender(false), title: "הסרטון המוכן עם כל הליטוש, באיכות מלאה, לפרסום ישר מכאן" }, "ייצוא הסרטון") : null,
    o.final ? h("a", { class: "btn sm icon", href: o.final.url, download: `${p.name}.mp4`, title: "הורדת הסרטון" }, icon("down")) : null)));
  setSaveState();
}

// ---- the hand-off to CapCut: the rough cut and its subtitles (capcut.py)
function capStale() { const c = S.project.outputs.capcut; return !!c && !!S.capcutKey && c.key !== S.capcutKey; }
function capcutButton() {
  const c = S.project.outputs.capcut;
  return h("div", { class: "capwrap" },
    h("button", { class: "btn sm primary", id: "btncapcut", disabled: running(),
      title: "חיתוך גס אחד וקובץ כתוביות, להמשך העריכה בקאפקאט", onclick: () => {
        if (c) { S.capOpen = !S.capOpen; renderTop(); } else startJob("capcut");
      } }, "לקאפקאט", h("span", { class: "capdot", id: "capdot", hidden: !capStale(), title: "העריכה השתנתה מאז שהקבצים הוכנו" })),
    S.capOpen && c ? capPanel() : null);
}
function closeCap() { if (S.capOpen) { S.capOpen = false; renderTop(); } }
function capPanel() {
  const o = S.project.outputs, c = o.capcut, srt = o.capcut_srt, stale = capStale();
  return h("div", { class: "cappanel", id: "cappanel" },
    h("div", { class: "row" },
      h("b", { class: "grow" }, stale ? "העריכה השתנתה מאז שהקבצים הוכנו" : "הקבצים לקאפקאט מוכנים"),
      h("button", { class: "btn icon ghost sm", title: "סגירה", onclick: closeCap }, icon("x"))),
    stale ? h("div", { class: "row" },
      h("button", { class: "btn sm primary", id: "capremake", disabled: running(), onclick: () => { S.capOpen = false; startJob("capcut"); } }, "הכנה מחדש"),
      h("span", { class: "small muted" }, "הקבצים הקודמים נשארים בתיקייה.")) : null,
    h("div", { class: "capfiles" },
      h("div", { class: "capfile" }, icon("video", 14), h("span", { id: "capname" }, c.name)),
      srt ? h("div", { class: "capfile" }, icon("cc", 14), h("span", { id: "capsrtname" }, srt.name))
        : h("div", { class: "small muted" }, "בריל אין דיבור, ולכן אין קובץ כתוביות.")),
    h("div", { class: "row" },
      h("button", { class: "btn sm", id: "capopen", title: "פותח את התיקייה במחשב, כדי לגרור את הסרטון לקאפקאט", onclick: openCapFolder }, icon("folder", 14), "פתיחת התיקייה"),
      h("a", { class: "btn sm", id: "capvideo", href: c.url, download: c.name }, icon("down", 14), "הסרטון"),
      srt ? h("a", { class: "btn sm", id: "capsrt", href: srt.url, download: srt.name }, icon("down", 14), "הכתוביות") : null),
    h("p", { class: "small muted" }, "בקאפקאט במחשב: גוררים את הסרטון לפרויקט. את הכתוביות מוסיפים בתפריט Captions → Add Captions, ובוחרים את קובץ ה־srt. באפליקציה בטלפון אי אפשר לייבא כתוביות."),
    h("p", { class: "small muted" }, "בסרטון יש רק את החיתוכים, במהירות רגילה. זום, צבע, מעברים, מוזיקה, טקסטים וכתוביות מהליטוש לא נכנסים אליו."));
}
async function openCapFolder() {
  try {
    const r = await api("POST", `/api/projects/${enc()}/capcut/open`);
    if (!r.opened) toast(`לא הצלחתי לפתוח את התיקייה. הקבצים נמצאים ב: ${r.folder}`, true);
  } catch (e) { toast(e.message, true); }
}
// a click anywhere else closes the panel
document.addEventListener("click", (e) => { if (S.capOpen && !e.target.closest(".capwrap")) closeCap(); if (S.perfOpen && !e.target.closest(".perfwrap")) closePerf(); });

// ---- the reel's numbers after it was published: from a screenshot of its Instagram insights (Claude reads it,
// the creator checks it), from a CSV, or typed. Only the skip rate and the watch time are learned from.
function perfButton() {
  return h("div", { class: "capwrap perfwrap" },
    h("button", { class: "btn sm", id: "btnperf", title: "המספרים של הריל מאינסטגרם, אחרי הפרסום", onclick: () => { S.perfOpen = !S.perfOpen; renderTop(); } },
      icon("chart", 14), "ביצועים"),
    S.perfOpen ? perfPanel() : null);
}
function closePerf() { if (S.perfOpen && !S.shotBusy) { S.perfOpen = false; renderTop(); } }
async function readShot(f) {
  if (!f || S.shotBusy) return;
  S.shotBusy = true; renderTop();
  const fd = new FormData(); fd.append("file", f);
  try {
    const r = await api("POST", `/api/projects/${enc()}/performance/screenshot`, fd);
    S.draft.perf = { ...(S.draft.perf || S.project.performance || {}), ...r.numbers };
    S.perfRead = Object.keys(r.numbers);
  } catch (e) { toast(e.message, true); }
  finally { S.shotBusy = false; S.perfOpen = true; renderTop(); }
}
function perfPanel() {
  const perf = S.draft.perf || (S.draft.perf = { ...(S.project.performance || {}) });
  const read = new Set(S.perfRead || []);
  const savePerf = () => api("PUT", `/api/projects/${enc()}/performance`, perf).then((r) => { S.project.performance = r; S.draft.perf = null; S.perfRead = null; });
  const field = ([k, l]) => h("div", { class: "field" + (read.has(k) ? " filled" : "") }, l,
    h("input", { type: "number", min: 0, step: k === "avg_watch_s" || k === "published_len_s" || k === "skip_rate" ? 0.1 : 1, "data-k": "perf-" + k, value: perf[k] ?? "",
      placeholder: k === "published_len_s" ? `בכלי: ${fmt(totalDur(S.plan))}` : "", oninput: (e) => (perf[k] = e.target.value === "" ? null : +e.target.value) }));
  const shotIn = h("input", { type: "file", accept: "image/*", class: "hidden", id: "shotfile", onchange: () => readShot(shotIn.files[0]) });
  const csvIn = h("input", { type: "file", accept: ".csv,.tsv,.txt,text/csv", class: "hidden", id: "csvfile", onchange: async () => {
    const fd = new FormData(); fd.append("file", csvIn.files[0]);
    try {
      const r = await api("POST", `/api/projects/${enc()}/performance/import`, fd);
      if (r.rows.length === 1) pickCsv(r.rows[0]); else { S.csv = r.rows; renderTop(); }
    } catch (e) { toast(e.message, true); }
  } });
  const over = (on) => (e) => { e.preventDefault(); e.currentTarget.classList.toggle("over", on); };
  return h("div", { class: "cappanel perfpanel", id: "perfpanel" },
    h("div", { class: "row" }, h("b", { class: "grow" }, "ביצועים אחרי הפרסום"), h("button", { class: "btn icon ghost sm", title: "סגירה", onclick: closePerf }, icon("x"))),
    h("label", { class: "shotdrop" + (S.shotBusy ? " busy" : ""), id: "shotdrop", ondragenter: over(true), ondragover: over(true), ondragleave: over(false),
      ondrop: (e) => { over(false)(e); readShot([...e.dataTransfer.files].find((x) => x.type.startsWith("image/"))); } },
      S.shotBusy ? [h("span", { class: "spinner" }), "Claude קורא את המספרים…"]
        : [icon("up", 16), h("span", {}, "גררו לכאן צילום מסך של ״תובנות״ הריל באינסטגרם, או לחצו לבחירה")], shotIn),
    read.size ? h("div", { class: "small readnote", id: "readnote" }, "Claude קרא את המספרים המסומנים. בדקו שהם נכונים, תקנו אם צריך, ולחצו על ״שמירה״.") : null,
    S.csv ? h("div", { class: "csvlist" },
      h("div", { class: "row small muted" }, h("span", { class: "grow" }, "איזו שורה היא הסרטון הזה?"), h("a", { href: "#", onclick: (e) => { e.preventDefault(); S.csv = null; renderTop(); } }, "ביטול")),
      S.csv.map((row) => h("div", { class: "line", onclick: () => pickCsv(row) },
        h("span", { class: "ts" }, (row.date || "").slice(0, 10)), h("span", { class: "grow" }, row.label || "(ללא תיאור)"),
        h("span", { class: "small muted" }, row.numbers.views != null ? `${row.numbers.views.toLocaleString()} צפיות` : "")))) : null,
    h("div", { class: "grid2" }, Object.entries(PERF_EDIT).map(field)),
    h("p", { class: "small muted" }, "אחוז הדילוג מראה איך עבדה הפתיחה, וזמן הצפייה ביחס לאורך מראה את הקצב. מאלה Claude לומד. אם קיצרתם את הסרטון בקאפקאט, כתבו את האורך שפורסם."),
    h("details", { class: "moreperf" }, h("summary", { class: "small" }, "עוד מספרים"),
      h("div", { class: "grid2" }, Object.entries(PERF).map(field)),
      h("p", { class: "small muted" }, "צפיות, לייקים ושיתופים תלויים בעיקר בנושא, ולכן לא לומדים מהם על העריכה.")),
    h("div", { class: "row" },
      h("button", { class: "btn sm primary", id: "saveperf", disabled: S.shotBusy, onclick: () => savePerf().then(() => { toast("המספרים נשמרו"); renderTop(); }).catch((e) => toast(e.message, true)) }, "שמירה"),
      h("button", { class: "btn sm", title: "קובץ CSV מ-Meta Business Suite, או כל טבלה עם עמודות של צפיות, לייקים, שמירות ועוד", onclick: () => csvIn.click() }, icon("up"), "מקובץ CSV"), csvIn,
      h("div", { class: "grow" }),
      h("button", { class: "btn sm ghost", id: "learn", disabled: running() || S.shotBusy, title: "Claude ילמד מההחלטות שלכם ומהמספרים, ויעדכן את ״הסגנון שלי״",
        onclick: async () => { try { await savePerf(); } catch (e) { return toast(e.message, true); } S.perfOpen = false; startJob("learn"); } }, icon("spark"), "למידה עכשיו")));
}

function setSaveState(state) {
  const el = $("#savestate");
  if (!el) return;
  if (state) S.saving = state;
  el.textContent = S.saving === "saving" ? "שומר…" : S.saving === "error" ? "השמירה לא הצליחה" : S.saving === "saved" ? "נשמר" : "";
}

// ================================================================== the decisions page
// Everything that was filmed, in the order it was filmed, marked with what was decided about it: in the
// reel (with its part in the reel and why), out (with the kind of reason and the reason) or unsure (out,
// and worth a look). A click takes a stretch out of the reel or brings it back. The takes of a line said
// more than once sit together, with the one in the reel marked; a click puts another one in. Shots without
// speech are pictures in the same list. The server keeps the decisions, so they are fetched, not worked out here.
const KINDS = { repeat: "חזרה", retake: "טעות שנאמרה שוב", off_topic: "סטייה מהנושא", silence: "שתיקה", filler: "מילות מילוי", weak: "חלש" };

function setTab(k) {
  if (S.tab === k) return;
  S.tab = k;
  S.decNote = null;
  if (k === "decide") S.sel = null;   // nothing stays picked on a page that has no timeline
  renderProject();
}
async function loadDecisions() {
  const name = S.project.name;
  try {
    if (S.saving === "saving") await flushSave(false);   // a change made in the polish a moment ago is part of the decisions
    const d = await api("GET", `/api/projects/${encodeURIComponent(name)}/decisions`);
    if (!S.project || S.project.name !== name) return;
    S.dec = d;
  } catch (e) { S.dec = { error: e.message }; }
  renderDecisions();
}
// what a piece says about itself: its part in the reel, or why it is out
function decWhy(it) {
  if (it.status === "in") {
    const tag = it.layer != null ? h("span", { class: "tag", style: { color: "var(--broll)" } }, "מעל התמונה")
      : h("span", { class: "tag", style: { color: `var(--${it.role})` } }, partOf(it) || ROLES[it.role] || "");
    return [tag, it.reason ? ` · ${it.reason}` : null];
  }
  const undecided = it.by === "auto" && !it.kind;
  const tag = it.by === "creator" ? "הוצא על ידך" : undecided ? "Claude לא החליט על הקטע הזה" : KINDS[it.kind] || "";
  return [h("span", { class: "tag" }, tag), it.by === "creator" && it.kind ? ` · ${KINDS[it.kind]}` : null, it.reason && it.by !== "auto" ? ` · ${it.reason}` : null,
    it.status === "unsure" ? h("span", { class: "chip unsure" }, "לא בטוח") : null];
}
function playBtn(cid, a, b) {
  if (S.index.clips[cid].photo) return null;
  return h("button", { class: "btn icon ghost dplay", title: "ניגון הקטע מחומר הגלם", onclick: (e) => { e.stopPropagation(); playSource(cid, a, b); } }, icon("play", 12));
}
function pieceRow(it) {
  const clickable = it.layer == null;
  const title = !clickable ? "מופיע מעל התמונה. משנים אותו בליטוש." : it.status === "in" ? "לחיצה מוציאה מהריל" : "לחיצה מכניסה לריל";
  const span = { clip_id: it.clip_id, start: it.start, end: it.end };
  const go = clickable ? (e) => decide({ op: it.status === "in" ? "out" : "in", ...span }, e.currentTarget) : null;
  const r = it.status === "in" && it.layer == null ? pieceAt(it.clip_id, it.start, it.end) : null;   // where it plays in the reel
  const attrs = { class: `dp ${it.status} ${it.unit}` + (r && r.k === S.nowSeg ? " now" : ""), "data-clip": it.clip_id, "data-start": it.start, "data-end": it.end,
    "data-status": it.status, title, onclick: go, ...(r ? { "data-seg": r.k, "data-at": r2(r.at), "data-to": r2(r.end) } : {}) };
  const mark = h("span", { class: "mark" }, it.status === "in" ? "✓" : it.status === "unsure" ? "?" : "–");
  // what a click does, on the row itself: the hint shows under the mouse; a piece Claude was not sure about
  // offers both choices, so that "leave it out" is a decision too and the question mark goes
  const acts = !clickable ? null : it.status === "unsure"
    ? h("span", { class: "acts" },
        h("button", { class: "btn sm ghost actin", onclick: (e) => { e.stopPropagation(); decide({ op: "in", ...span }, e.currentTarget.closest(".dp")); } }, "להכניס"),
        h("button", { class: "btn sm ghost actkeep", title: "בדקתי: הקטע נשאר בחוץ, וסימן השאלה יורד", onclick: (e) => { e.stopPropagation(); decide({ op: "keep", ...span }, e.currentTarget.closest(".dp")); } }, "להשאיר בחוץ"))
    : h("span", { class: "act" }, it.status === "in" ? "להוציא מהריל" : "להכניס לריל");
  if (it.unit === "scene") {
    const img = frameNear(it.clip_id, (it.start + it.end) / 2);
    return h("div", attrs,
      img ? keptImg(img) : h("span", { class: "noimg" }),
      h("div", { class: "dsrow" }, mark, h("span", { class: "t ltr" }, `${tc(it.start)}–${tc(it.end)}`), reelChip(r), playBtn(it.clip_id, it.start, it.end)),
      h("div", { class: "why" }, decWhy(it)), acts);
  }
  const say = it.unit === "pause" ? `${secs(it.end - it.start)} בלי דיבור` : `״${it.text}״`;
  return h("div", attrs, mark,
    h("div", { class: "dbody" }, h("span", { class: "say" }, say), h("div", { class: "why" }, decWhy(it)), acts),
    h("div", { class: "dmeta" }, reelChip(r) || h("span", { class: "t ltr", title: "השנייה בחומר הגלם" }, tc(it.start)), playBtn(it.clip_id, it.start, it.end)));
}
// The pictures of the scenes are the same ones after a click: the list is drawn again, but each picture element
// is taken over, so nothing flickers while a new one would be decoded.
const IMGS = new Map();
function keptImg(src) {
  const list = IMGS.get(src);
  if (list && list.length) return list.pop();
  return h("img", { src, loading: "lazy" });
}
// on a piece that is in the reel: the second of the reel where it plays. A click plays the reel from there.
function reelChip(r) {
  if (!r) return null;
  return h("button", { class: "rtime ltr", title: "איפה הקטע בריל. לחיצה מנגנת את הריל מכאן.", onclick: (e) => { e.stopPropagation(); playReelFrom(r.at); } },
    icon("play", 10), `בריל ${tc(r.at)}`);
}
// a line said more than once: all its takes together, the one in the reel marked, and why it was picked
function takesBlock(gi, g) {
  const files = new Set(g.takes.map((t) => t.clip_id)).size > 1;
  return h("div", { class: "dtakes", "data-group": gi },
    h("div", { class: "dthead" }, icon("copy", 12), h("strong", {}, `המשפט נאמר ${g.takes.length} פעמים`),
      h("span", { class: "small muted" }, "לחיצה על גרסה מכניסה אותה לריל במקום האחרת")),
    g.takes.map((t, k) => h("div", { class: "dtake" + (t.in_reel ? " in" : ""), "data-take": k + 1,
      ...((r) => (r ? { "data-seg": r.k, "data-at": r2(r.at), "data-to": r2(r.end) } : {}))(t.in_reel ? pieceAt(t.clip_id, t.start, t.end) : null),
      title: t.in_reel ? "זו הגרסה שבריל" : "לחיצה מכניסה את הגרסה הזאת לריל",
      onclick: t.in_reel ? null : (e) => decide({ op: "take", group: gi, take: k + 1 }, e.currentTarget.closest(".dtakes")) },
      h("span", { class: "mark" }, t.in_reel ? "✓" : k + 1),
      h("span", { class: "say" }, `״${t.text}״`),
      h("div", { class: "dmeta" }, files ? h("span", { class: "t ltr" }, S.index.clips[t.clip_id].file) : null,
        (t.in_reel && reelChip(pieceAt(t.clip_id, t.start, t.end))) || h("span", { class: "t ltr" }, tc(t.start)), playBtn(t.clip_id, t.start, t.end)))),
    g.reason ? h("div", { class: "why" }, h("span", { class: "tag" }, g.by === "creator" ? "נבחרה על ידך" : "למה נבחרה"), ` · ${g.reason}`)
      : g.by === "creator" ? h("div", { class: "why" }, h("span", { class: "tag" }, "נבחרה על ידך")) : null);
}
function renderDecisions() {
  const el = $("#declist");
  if (!el) return;
  const d = S.dec, pl = S.plan;
  if (!d) return fill(el, h("div", { class: "muted" }, "טוען…"));
  if (d.error) return fill(el, h("p", {}, d.error), h("button", { class: "btn sm", onclick: loadDecisions }, "לנסות שוב"));
  const c = d.counts;
  const nextUnsure = () => {   // the chip of the unsure ones leads from one to the next
    const all = [...document.querySelectorAll(".dp.unsure")];
    if (!all.length) return;
    const box = $("#dec"), now = box.getBoundingClientRect().top + 60;
    const next = all.find((x) => x.getBoundingClientRect().top > now + 4) || all[0];
    next.scrollIntoView({ block: "center", behavior: "smooth" });
    next.classList.remove("flash"); void next.offsetWidth; next.classList.add("flash");
  };
  IMGS.clear();
  for (const im of el.querySelectorAll(".dp.scene img")) { const k = im.getAttribute("src"); if (!IMGS.has(k)) IMGS.set(k, []); IMGS.get(k).push(im); }
  fill(el,
    h("div", { class: "ihead" }, h("h2", {}, pl.title || "הסרטון"),
      h("span", { class: "chip", id: "declen" }, `${secs(totalDur(pl))} · ${pl.segments.length} קטעים`)),
    pl.concept ? h("p", { class: "concept", title: pl.concept }, pl.concept) : null,
    partsStrip(),
    h("div", { class: "deccount", id: "deccount" },
      h("span", { class: "chip in" }, `${c.in} בפנים`),
      h("span", { class: "chip out" }, `${c.out} בחוץ`),
      c.unsure ? h("button", { class: "chip unsure", title: "מעבר לקטע הבא ש-Claude לא בטוח בו", onclick: nextUnsure }, `${c.unsure} לא בטוח`) : null,
      c.takes ? h("span", { class: "chip" }, c.takes === 1 ? "משפט אחד נאמר כמה פעמים" : `${c.takes} משפטים נאמרו כמה פעמים`) : null),
    h("p", { class: "small muted" }, "כל מה שצולם, לפי סדר הצילום. לחיצה על קטע מכניסה אותו לריל או מוציאה אותו."),
    c.unsure ? h("p", { class: "small unsurehelp", id: "unsurehelp" }, h("b", {}, "? "),
      "קטע ש־Claude השאיר בחוץ ולא היה בטוח בו, או שלא החליט עליו. כדאי לעבור עליהם: ״להכניס״ מכניס לריל, ו״להשאיר בחוץ״ אומר שבדקת והוא נשאר בחוץ. בשני המקרים סימן השאלה יורד.") : null,
    d.clips.map((cl) => {
      const clip = S.index.clips[cl.clip_id];
      return h("section", { class: "dclip", "data-clip": cl.clip_id },
        h("div", { class: "dchead" }, h("strong", { class: "one ltr" }, clip.file),
          h("span", { class: "small muted" }, cl.photo ? "תמונה" : mmss(clip.duration) + (cl.speech ? "" : " · בלי דיבור"))),
        h("div", { class: cl.speech ? "dlist" : "dscenes" }, cl.items.map((it) => it.type === "takes" ? takesBlock(it.group, d.takes[it.group]) : pieceRow(it))));
    }));
  el.classList.toggle("busy", S.decBusy);
  placeAfter(el);
  const f = S.decFocus;
  if (f && !S.decBusy) {
    S.decFocus = null;
    const row = rowOf(el, f);
    if (row) {
      // no jump: what was clicked stays under the mouse. A piece that joined the row before it is at the end of
      // that row now, so the row's end stays where the piece's end was.
      if (f.top != null) {
        const r = row.getBoundingClientRect(), joined = f.group == null && +row.dataset.start < f.start - 0.02;
        $("#dec").scrollTop += joined ? r.bottom - f.bottom : r.top - f.top;
      }
      const lit = f.group != null ? "lit-in" : `lit-${row.dataset.status}`;
      row.classList.add(lit);
      setTimeout(() => row.classList.remove(lit), 2200);
    }
  }
}
// a click: the server changes the cut, keeps the decision, and sends the edit and the decisions back. The page
// stays as it was around the click: the row stays under the mouse, the list is not dimmed, the pictures are kept,
// and the live view stays on the picture it showed (its second in the reel moves with what came in or went out
// before it). What the click did is said right under the row.
async function decide(body, row) {
  if (S.decBusy) return;
  if (claudeBusy()) return toast(BUSY, true);
  S.decBusy = true;
  if (S.ask && !S.ask.sent) S.ask = null;   // a question not answered: the next click goes on without it
  const el = $("#declist");
  if (el) el.classList.add("busy");
  if (row) row.classList.add("pending");
  const mid = body.op === "take" ? null : (body.start + body.end) / 2;
  const box = row ? row.getBoundingClientRect() : null;
  S.decFocus = { clip: body.clip_id, t: mid, start: body.start, group: body.op === "take" ? body.group : null, top: box ? box.top : null, bottom: box ? box.bottom : null };
  const len0 = totalDur(S.plan), was = body.op === "out" ? pieceAt(body.clip_id, body.start, body.end) : null, here = momentAt(S.playhead);
  try {
    if (S.saving === "saving") await flushSave(false);
    const r = await api("POST", `/api/projects/${enc()}/decide`, body);
    snap();   // ⌘Z in the polish goes back over it too
    S.plan = normalize(clone(r.plan));
    S.dec = r.decisions;
    S.manual = true;   // a change by hand: the next job of Claude keeps a version of it first
    setKeys(r);
    fixSel();
    noteClick(body, len0, was);
    S.ask = r.ask ? { ...r.ask, clip: body.clip_id, t: mid, group: body.op === "take" ? body.group : null } : null;
    const still = here && pieceAt(here.clip, here.t, here.t);
    S.playhead = clamp(still ? still.at : S.playhead, 0, totalDur(S.plan));
    syncLive();
    if (S.live) S.live.seek(S.playhead);
    setSaveState("saved");
  } catch (e) { S.decFocus = null; toast(e.message, true); }
  finally { S.decBusy = false; renderDecisions(); }
}
// the moment of the footage at second t of the reel: {clip, t} (null past the end)
function momentAt(t) {
  const pl = S.plan, k = segAt(t);
  if (!pl || k == null || k < 0 || !pl.segments[k]) return null;
  const s = pl.segments[k], tl = timeline(pl);
  return { clip: s.clip_id, t: s.start + clamp(t - tl[k].start, 0, tl[k].dur) * (s.speed || 1) };
}
// What a click did, in words, right under the row clicked: where the piece is in the reel now (or where it was
// taken from) and how long the reel is, with a button to hear it. The reel's bar marks the place.
function noteClick(body, len0, was) {
  const len = totalDur(S.plan), d = len - len0;
  const longer = Math.abs(d) < 0.05 ? `הריל ${secs(len)}` : d > 0 ? `הריל התארך ב־${secs(d)} (עכשיו ${secs(len)})` : `הריל התקצר ב־${secs(-d)} (עכשיו ${secs(len)})`;
  const where = { clip: body.clip_id, t: body.op === "take" ? null : (body.start + body.end) / 2, group: body.op === "take" ? body.group : null };
  let n;
  if (body.op === "keep") {
    n = { kind: "keep", text: "נשאר בחוץ, וסימן השאלה ירד." };
  } else if (body.op === "out") {
    const cut = was ? Math.min(was.at, len) : null;
    n = { kind: "out", text: `הוצא מהריל. ${longer}.`, cut, play: cut != null ? Math.max(0, cut - 1.5) : null, hear: "לשמוע את המעבר" };
  } else {
    const t = body.op === "take" ? S.dec.takes[body.group].takes[body.take - 1] : body;
    const r = pieceAt(t.clip_id, t.start, t.end);
    const what = body.op === "take" ? `גרסה ${body.take} נכנסה לריל` : "נכנס לריל";
    n = r ? { kind: "in", text: `${what} ב־${tc(r.at)}. ${longer}.`, mark: [r.at, r.end], play: Math.max(0, r.at - 0.5), hear: "לשמוע" }
      : { kind: "out", text: "הקטע לא נכנס לריל." };
  }
  S.decNote = { ...n, ...where, sig: segSig(S.plan), fresh: true };
}
// ---- why? After a click that changed one of Claude's decisions, the creator is asked why, right under the row.
// The answer is what the learning trusts most (lessons.py). Answering is optional, and a click elsewhere skips it.
const ASK = {
  in: { q: "למה החזרת את זה?", chips: ["חשוב לרעיון", "סיפור אישי", "מצחיק", "בלי זה לא מבינים", "רגע חזק", "טוב לפתיחה"] },
  out: { q: "למה הוצאת את זה?", chips: ["לא קשור לנושא", "חוזר על עצמו", "ארוך מדי", "לא יצא טוב", "חלש", "לא מתאים לסגנון שלי"] },
  take: { q: "למה הגרסה הזאת?", chips: ["נשמעת טבעית יותר", "קצרה יותר", "בלי טעויות", "יותר אנרגיה"] },
};
// the row a click was about, after the list was drawn again (it may have joined the piece it continues)
function rowOf(el, w) {
  if (w.group != null) return $(`.dtakes[data-group="${w.group}"]`, el);
  const rows = [...el.querySelectorAll(`.dp[data-clip="${w.clip}"]`)];
  // the row that holds the moment, or else the nearest one of the same file: the answer to a click is never lost
  const off = (x) => Math.max(0, +x.dataset.start - w.t, w.t - +x.dataset.end);
  return rows.find((x) => off(x) <= 0.02) || rows.sort((x, y) => off(x) - off(y))[0];
}
// Under the row clicked: what the click did (with "hear it"), and the question why, when there is one.
function placeAfter(el) {
  const n = S.decNote && S.decNote.sig === segSig(S.plan) ? S.decNote : null, a = S.ask;
  const at = n || a;
  if (!at) return;
  const row = rowOf(el, at);
  if (!row) return;
  const close = () => { S.decNote = null; S.ask = null; renderDecisions(); renderReelBar(); };
  const box = h("div", { class: "dafter " + (n ? n.kind : ""), id: "dafter" },
    n ? h("div", { class: "row dres", id: "dres" }, h("b", { class: "rmark" }, n.kind === "in" ? "✓" : "–"), h("span", { class: "grow" }, n.text),
      n.play != null ? h("button", { class: "btn sm ghost", id: "dhear", onclick: () => playReelFrom(n.play) }, icon("play", 11), n.hear) : null,
      h("button", { class: "btn icon ghost", id: "dclose", title: "סגירה", onclick: close }, icon("x", 12))) : null,
    a ? askPart(a) : null);
  row.after(box);
}
function askPart(a) {
  if (a.sent) return h("div", { class: "dask done", id: "dask" }, icon("spark", 12), h("span", {}, `נשמר: ${a.why}. כך Claude לומד את הטעם שלך.`));
  const k = ASK[a.op];
  const input = h("input", { id: "askwhy", placeholder: "או במילים שלך…", maxlength: 200,
    onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); sendWhy(input.value); } else if (e.key === "Escape") { S.ask = null; renderDecisions(); } } });
  return h("div", { class: "dask", id: "dask" },
    h("div", { class: "row" }, h("strong", {}, k.q), h("span", { class: "small muted grow" }, "לא חובה. התשובה עוזרת ל-Claude ללמוד את ההחלטות שלך."),
      h("button", { class: "btn sm ghost", id: "askskip", title: "בלי סיבה", onclick: () => { S.ask = null; renderDecisions(); } }, "דילוג")),
    h("div", { class: "askchips" }, k.chips.map((t) => h("button", { class: "chip pick", onclick: () => sendWhy(t) }, t))),
    h("div", { class: "row" }, h("div", { class: "grow" }, input), h("button", { class: "btn sm", id: "asksend", onclick: () => sendWhy(input.value) }, "שמירה")));
}
async function sendWhy(text) {
  const a = S.ask;
  text = String(text || "").trim();
  if (!a || !text) return;
  try {
    const r = await api("POST", `/api/projects/${enc()}/why`, { id: a.id, why: text });
    if (S.ask !== a) return;
    S.ask = { ...a, why: r.why, sent: true };
    if (r.decisions) S.dec = r.decisions;
    renderDecisions();
    setTimeout(() => { if (S.ask && S.ask.id === a.id && S.ask.sent) { S.ask = null; const el = $("#dask"); if (el) el.remove(); } }, 4000);
  } catch (e) { toast(e.message, true); }
}
// where seconds a-b of a clip play in the reel: the segment, and the seconds of the reel (null: not in it)
function pieceAt(cid, a, b) {
  const pl = S.plan, tl = timeline(pl), m = (a + b) / 2;
  const k = pl.segments.findIndex((s) => s.clip_id === cid && s.start - 0.02 <= m && m <= s.end + 0.02);
  if (k < 0) return null;
  const s = pl.segments[k], sp = s.speed || 1, at = (t) => tl[k].start + clamp(t - s.start, 0, s.end - s.start) / sp;
  return { k, at: at(a), end: at(b) };
}
// ---- the bar of the reel, under the live view: the reel's pieces in order, coloured by their part, and the
// playhead. A click or a drag moves through the reel; a click also shows the piece in the list.
function renderReelBar() {
  const box = $("#reelbar");
  if (!box || !S.plan) return;
  const pl = S.plan, tl = timeline(pl), len = totalDur(pl), X = (t) => (100 * clamp(t, 0, len) / (len || 1)) + "%";
  const n = S.decNote && S.decNote.sig === segSig(pl) ? S.decNote : null;
  const said = (s) => (s.keep_audio ? wordsOf(s).map((w) => w.word).join(" ") : "");
  S.nowSeg = segAt(S.playhead);
  fill(box,
    h("div", { class: "rbrow" },
      h("button", { class: "btn icon", id: "rbplay", title: "ניגון ועצירה (רווח)", onclick: togglePlay }, icon(S.live && S.live.playing ? "pause" : "play")),
      h("span", { class: "rbtime ltr", id: "rbtime" }, `${tc(S.playhead)} / ${tc(len)}`),
      h("span", { class: "small muted" }, `${pl.segments.length} קטעים`)),
    h("div", { class: "rbtrack", id: "rbtrack", onpointerdown: reelBarPointer },
      pl.segments.map((s, k) => h("div", { class: "rbseg" + (k === S.nowSeg ? " now" : ""), "data-seg": k,
        style: { left: X(tl[k].start), width: `calc(${X(tl[k].dur)} - 1px)`, background: `var(--${s.role})` },
        title: `${k + 1}. ${partOf(s) || ROLES[s.role] || ""}` + (said(s) ? ` · ״${said(s).slice(0, 90)}״` : "") })),
      n && n.mark ? h("div", { class: "rbmark" + (n.fresh ? " fresh" : ""), id: "rbmark", style: { left: X(n.mark[0]), width: X(Math.max(0.15, n.mark[1] - n.mark[0])) } }) : null,
      n && n.cut != null ? h("div", { class: "rbcut" + (n.fresh ? " fresh" : ""), id: "rbcut", style: { left: X(n.cut) } }) : null,
      h("div", { class: "rbph", id: "rbph", style: { left: X(S.playhead) } })));   // what the click did is said under its row
  if (n) n.fresh = false;
}
function reelBarPointer(e) {
  if (e.button !== 0) return;
  e.preventDefault();
  const tr = e.currentTarget, x0 = e.clientX;
  const at = (ev) => clamp((ev.clientX - tr.getBoundingClientRect().left) / tr.clientWidth, 0, 1) * totalDur(S.plan);
  S.scrubbing = true;
  setPlayhead(at(e));
  const move = (ev) => { if (tr.isConnected) setPlayhead(at(ev)); };
  const up = (ev) => {
    S.scrubbing = false; window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
    if (Math.abs(ev.clientX - x0) < 4) showRowAt(S.playhead);
  };
  window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
}
// the row of the list that plays at second t of the reel, brought into view
function showRowAt(t) {
  const rows = [...document.querySelectorAll("#declist [data-at]")];
  const row = rows.find((x) => +x.dataset.at - 0.01 <= t && t < +x.dataset.to) || rows.find((x) => +x.dataset.seg === segAt(t));
  if (!row) return;
  const box = $("#dec"), r = row.getBoundingClientRect(), b = box.getBoundingClientRect();
  if (r.top < b.top + 40 || r.bottom > b.bottom - 10) row.scrollIntoView({ block: "center", behavior: "smooth" });
  row.classList.remove("lit-in"); void row.offsetWidth; row.classList.add("lit-in");
  setTimeout(() => row.classList.remove("lit-in"), 2200);
}
// While the reel plays, the list follows it: the row that is playing is brought into view when it is not
// (to the middle of the list, so that what comes next is seen too). When the creator scrolls the list
// themselves, it waits a few seconds before it follows again; play from a stop always takes them there.
const FOLLOW_PAUSE = 4000;
function followRow() {
  const box = $("#dec");
  if (!box || !S.live || !S.live.playing || Date.now() - (S.decScrolled || 0) < FOLLOW_PAUSE) return;
  const t = S.playhead, rows = [...box.querySelectorAll("#declist [data-at]")];
  const row = rows.find((x) => +x.dataset.at - 0.01 <= t && t < +x.dataset.to) || rows.find((x) => +x.dataset.seg === segAt(t));
  if (!row || row === S.followed) return;
  S.followed = row;
  const r = row.getBoundingClientRect(), b = box.getBoundingClientRect();
  if (r.top < b.top + 40 || r.bottom > b.bottom - 40) row.scrollIntoView({ block: "center", behavior: "smooth" });
}
function decScrolledByHand(e) {
  // a wheel, a finger, or the scrollbar (a press on the list itself, not on a row)
  if (e.type !== "pointerdown" || e.target === e.currentTarget) S.decScrolled = Date.now();
}
// while the reel plays, the piece that is playing is marked in the list and on the bar
function markNow() {
  const k = segAt(S.playhead);
  if (k === S.nowSeg) return;
  S.nowSeg = k;
  document.querySelectorAll(".dp.now, .rbseg.now").forEach((x) => x.classList.remove("now"));
  document.querySelectorAll(`.dp[data-seg="${k}"], .rbseg[data-seg="${k}"]`).forEach((x) => x.classList.add("now"));
}
function playReelFrom(t) {
  if (!S.live) return;
  setPlayhead(t);
  if (!S.live.playing) togglePlay();
}
// the stretch of the footage a piece came from, in a small player at the top of the list
function playSource(cid, a, b) {
  const box = $("#decplay");
  if (!box) return;
  const light = S.liveSrc && S.liveSrc.clips[cid] && S.liveSrc.clips[cid].src;
  const src = light || S.index.clips[cid].src;
  let v = $("video", box);
  if (!v || v.getAttribute("data-cid") !== cid) {
    v = h("video", { src, "data-cid": cid, preload: "auto", controls: true, playsinline: true });
    v.addEventListener("timeupdate", () => { if (v.stopAt != null && v.currentTime >= v.stopAt) { v.pause(); v.stopAt = null; } });
    v.addEventListener("play", () => { if (S.live) S.live.pause(); });
    fill(box, v, h("div", { class: "dpinfo" }, h("strong", { class: "one ltr" }, S.index.clips[cid].file), h("span", { class: "small muted ltr", id: "decplayat" }),
      h("button", { class: "btn icon ghost", title: "סגירה", onclick: () => { v.pause(); box.hidden = true; fill(box); } }, icon("x", 14))));
  }
  box.hidden = false;
  $("#decplayat", box).textContent = `${tc(a)}–${tc(b)}`;
  const go = () => { v.currentTime = a; v.stopAt = b; v.play().catch(() => {}); };
  if (v.readyState >= 1) go(); else v.addEventListener("loadedmetadata", go, { once: true });
}

// ================================================================== viewer
// The viewer shows the edit as it is right now, played straight from the footage. Once a file was
// made (an export, or the quick exact preview), it can be watched in the second view.
function fileOut() {
  const o = S.project.outputs, k = ["preview", "final"].filter((x) => o[x]).sort((x, y) => o[y].mtime - o[x].mtime)[0];
  return k ? { kind: k, ...o[k] } : null;
}
function isStale() { const out = fileOut(); return !!out && !!S.renderKey && out.key !== S.renderKey; }
// the badge is toggled in place: redrawing the viewer would restart the video
function updateStale() { const el = $("#stale"); if (el) el.hidden = !isStale(); }
function setRenderKey(k) { if (k) { S.renderKey = k; updateStale(); } }
// the files for CapCut are up to date while their key is the edit's (a change on the polish tab keeps it)
function setKeys(r) {
  if (!r) return;
  if (r.capcut_key && r.capcut_key !== S.capcutKey) { S.capcutKey = r.capcut_key; const d = $("#capdot"); if (d) d.hidden = !capStale(); }
  setRenderKey(r.render_key);
}

// ---- the live view
const liveData = () => ({ plan: S.plan, clips: S.index.clips, info: S.project.clip_info, style: S.project.style, targets: S.project.targets || {},
  music: { on: useMusic(), volume: S.project.music_volume }, images: S.project.images || {}, sounds: S.project.sounds || {} });
// after every change of the edit, of the subtitle style or of the music: the live view shows it at once
function syncLive() {
  if (!S.live || !S.plan || !S.index) return;
  S.live.setEdit(liveData());
  renderReelBar();
  if (S.liveMode != null && S.liveMode !== voiceMode()) loadLive();   // the voice clean-up was switched: other copies, other levels
}
// which voice clean-up the edit asks for: the live view plays other copies of the footage for it
const voiceMode = () => (S.plan ? `${+!!S.plan.clean_voice}${+!!S.plan.even_voice}` : "00");
function startLive() {
  if (!S.plan || !S.index) return;
  if (!S.live) {
    const name = encodeURIComponent(S.project.name);
    S.live = RCLive.create({
      onTime: (t) => { if (S.live) setPlayhead(t, false); },
      onState: () => {
        if (!S.live) return;
        updatePlayBtn();
        if (S.rec && !S.live.playing) stopRecord();   // a recording ends when the reel stops
        if (S.live.playing && !S.wasPlaying) { S.decScrolled = 0; S.followed = null; followRow(); }   // play: the list goes to what plays
        S.wasPlaying = S.live.playing;
      },
      framing: (q) => api("GET", `/api/projects/${name}/framing/${q.clip_id}?start=${q.start}&end=${q.end}&reframe=${q.reframe}`),
    });
    S.live.el.addEventListener("click", togglePlay);
  }
  syncLive();
  S.live.seek(S.playhead);
  loadLive();
}
function killLive() {
  clearTimeout(S.liveTimer);
  if (S.rec) stopRecord();
  const l = S.live;
  S.live = null; S.liveSrc = null; S.liveMode = null;
  if (l) l.destroy();
}
// The live view plays light copies of the footage. The server makes them once per file, in the
// background; until the ones this edit uses are there, the viewer says how far it is.
async function loadLive() {
  clearTimeout(S.liveTimer);
  const p = S.project;
  if (!p || !S.live) return;
  let d = null;
  const mode = S.liveMode = voiceMode();
  paintLiveWait();
  try { d = await api("GET", `/api/projects/${encodeURIComponent(p.name)}/live` + (mode === "00" ? "" : `?clean=${mode[0]}&even=${mode[1]}`)); } catch { /* asked again below */ }
  if (!S.project || S.project.name !== p.name || !S.live || mode !== S.liveMode) return;   // a later request is on its way
  if (d) {
    const was = JSON.stringify(S.liveSrc ? S.liveSrc.voice : null);
    d.mode = mode;
    S.liveSrc = d; S.live.setSources(d); paintLiveWait();
    const bad = Object.keys(d.clips).find((c) => d.clips[c].clean_error);
    if ((bad || d.voice_error) && !S.voiceTold) { S.voiceTold = true; toast("לא הצלחתי לנקות את הקול" + (bad ? ` של ${S.index.clips[bad].file}` : "") + ". בתצוגה החיה הוא נשמע כמו שהוא.", true); }
    if (S.tool === "sound" && was !== JSON.stringify(d.voice)) renderTools();   // by how much every file was raised or lowered
  }
  const pending = !d || Object.values(d.clips).some((c) => !c.ready && !c.error) || (!!p.music && !d.music && !d.music_error)
    || (mode[1] === "1" && !d.voice && !d.voice_error);
  if (pending) S.liveTimer = setTimeout(loadLive, 1500);
}
// null when the live view can play; otherwise what it is waiting for
function liveWait() {
  if (!S.plan || !S.live) return null;
  const d = S.liveSrc, used = [...new Set(S.plan.segments.concat(S.plan.layers.filter((L) => L.kind !== "image")).map((s) => s.clip_id))];
  if (!d || d.mode !== voiceMode()) return { text: "טוען את התצוגה החיה…" };
  const bad = used.find((c) => d.clips[c] && d.clips[c].error);
  if (bad) return { text: `לא הצלחתי להכין את ${S.index.clips[bad].file} לתצוגה חיה`, sub: d.clips[bad].error, err: true };
  const todo = used.filter((c) => !d.clips[c] || !d.clips[c].ready);
  if (!todo.length) return S.plan.even_voice && !d.voice && !d.voice_error ? { text: "מודד את עוצמת הדיבור בקבצים…" } : null;
  const done = used.length - todo.length, cur = Math.max(...todo.map((c) => (d.clips[c] || {}).progress || 0));
  if (todo.every((c) => d.clips[c] && d.clips[c].cleaning)) return { text: "מנקה את הקול בחומר הגלם", sub: used.length > 1 ? `קובץ ${done + 1} מתוך ${used.length} · ${pct(cur)}` : pct(cur),
    frac: (done + cur) / used.length, note: "קורה פעם אחת לכל קובץ. אפשר להמשיך לערוך בינתיים." };
  return { text: "מכין את חומר הגלם לתצוגה חיה", sub: used.length > 1 ? `קובץ ${done + 1} מתוך ${used.length} · ${pct(cur)}` : pct(cur),
    frac: (done + cur) / used.length, note: "קורה פעם אחת לכל קובץ. אפשר להמשיך לערוך בינתיים." };
}
function paintLiveWait() {
  const el = $("#livewait");
  if (!el) return;
  const w = liveWait();
  el.hidden = !w;
  if (w) fill(el, w.err ? icon("x", 22) : h("span", { class: "spinner" }), h("strong", {}, w.text), w.sub ? h("span", { class: "small" }, w.sub) : null,
    w.frac != null ? h("div", { class: "progress" }, h("div", { style: { width: pct(w.frac) } })) : null, w.note ? h("span", { class: "small muted" }, w.note) : null);
  updatePlayBtn();
}
function setView(v) {
  S.view = v;
  renderViewer();
  if (v === "live" && S.live) S.live.seek(S.playhead);
}
function renderViewer() {
  const v = $("#viewer");
  if (!v) return;
  const out = fileOut();
  const old = $("#player", v);
  if (old && !old.paused) old.pause();   // a video taken off the page would go on sounding
  let phone, under = null;
  if (S.view === "file") {
    if (S.live) S.live.pause();
    if (out) {
      phone = h("div", { class: "phone" },
        h("div", { class: "stale", id: "stale", hidden: !isStale() }, h("button", { disabled: running(), onclick: () => doRender(true), title: "הקובץ הזה נוצר לפני השינויים האחרונים. לחיצה מכינה אותו מחדש, באיכות נמוכה." }, "העריכה השתנתה מאז · רענון")),
        h("video", { id: "player", src: `${out.url}?v=${out.mtime}`, controls: true, playsinline: true }));
      under = out.kind === "final" ? "הסרטון שיוצא, באיכות מלאה" : "תצוגה מדויקת, באיכות נמוכה";
    } else {
      phone = h("div", { class: "phone" }, h("div", { class: "empty" }, "כאן יופיע הסרטון אחרי הייצוא.",
        h("button", { class: "btn sm primary", disabled: running(), onclick: () => doRender(false) }, "ייצוא הסרטון"),
        h("button", { class: "btn sm ghost", id: "btnpreview", disabled: running(), onclick: () => doRender(true), title: "אותו סרטון באיכות נמוכה: מוכן מהר יותר, ומראה בדיוק איך ייראו הכתוביות ואיך יישמע הסאונד" }, "תצוגה מדויקת, מהירה יותר")));
    }
  } else {
    phone = h("div", { class: "phone live", title: "לחיצה: ניגון ועצירה (רווח)" }, S.live ? S.live.el : null,
      h("div", { class: "bigplay", id: "bigplay" }, icon("play", 26)),
      h("div", { class: "livewait", id: "livewait", hidden: true, onclick: (e) => e.stopPropagation() }));
  }
  const bar = S.tab === "decide" && S.view !== "file" ? h("div", { class: "reelbar", id: "reelbar", dir: "ltr" }) : null;
  fill(v, phone, bar,
    h("div", { class: "vrow" },
      segc([["live", "תצוגה חיה"], ["file", "הסרטון המוכן"]], S.view, setView),
      under ? h("span", { class: "small muted" }, under) : null));
  renderReelBar();
  paintLiveWait();
  paintFrames();
}

// ================================================================== tools
// Every tool gets the same button on the rail. null = a gap between the groups.
const TOOLS = [
  ["chat", "chat", "Claude"], ["media", "film", "חומר גלם"], null,
  ["text", "text", "טקסטים"], ["captions", "cc", "כתוביות"], ["sound", "wave", "סאונד"], ["look", "look", "מראה"], ["trans", "trans", "מעברים"], null,
  ["post", "post", "פרסום"], ["project", "sliders", "פרויקט"],
];
const TOOL_TITLE = { chat: "שיחה עם Claude", media: "חומר הגלם", text: "טקסטים על המסך", captions: "כתוביות", sound: "סאונד ומוזיקה", look: "מראה", trans: "מעברים", post: "פרסום", project: "הפרויקט" };
const TOOL_BODY = { chat: chatTool, media: mediaTool, text: textTool, captions: captionsTool, sound: soundTool, look: lookTool, trans: transTool, post: postTool, project: projectTool };

function renderTools() {
  const el = $("#panel");
  if (!el || !S.plan) return;
  if (!TOOL_BODY[S.tool]) S.tool = "chat";
  if (S.tab === "decide") {   // the decisions page keeps the conversation with Claude, and none of the polish tools
    const m0 = $(".msgs", el), atEnd = !m0 || m0.scrollTop + m0.clientHeight >= m0.scrollHeight - 40, top0 = m0 ? m0.scrollTop : 0;
    keepFocus(el, () => fill(el, h("div", { class: "tool" }, h("div", { class: "thead" }, h("h2", {}, TOOL_TITLE.chat)), chatTool())));
    const m = $(".msgs", el);
    if (m) m.scrollTop = atEnd ? m.scrollHeight : top0;
    return;
  }
  const m0 = $(".msgs", el), atEnd = !m0 || m0.scrollTop + m0.clientHeight >= m0.scrollHeight - 40, top0 = m0 ? m0.scrollTop : 0;
  const b0 = $(".tbody", el), keepTop = b0 && b0.getAttribute("data-tool") === S.tool ? b0.scrollTop : 0;
  keepFocus(el, () => {
    const body = TOOL_BODY[S.tool]();
    fill(el,
      h("nav", { class: "rail" }, TOOLS.map((t) => t ? h("button", { class: S.tool === t[0] ? "on" : "", "data-tool": t[0], onclick: () => openTool(t[0]) }, icon(t[1], 18), t[2]) : h("i"))),
      h("div", { class: "tool" },
        h("div", { class: "thead" }, h("h2", {}, TOOL_TITLE[S.tool])),
        S.tool === "chat" ? body : h("div", { class: "tbody", "data-tool": S.tool }, body)));
  });
  const m = S.tool === "chat" ? $(".msgs", el) : null;
  if (m) m.scrollTop = atEnd ? m.scrollHeight : top0;
  const b = $(".tbody", el);
  if (b) b.scrollTop = keepTop;
}

// ---- which pieces a tool works on: the selected ones, or all of them
function scopeBar() {
  const sel = selIdx();
  if (!sel.length) return h("div", { class: "scope small muted" }, "חל על כל הקטעים. כדי לשנות קטע אחד, בחרו אותו בציר הזמן (⌘ או ⇧ בלחיצה: כמה קטעים).");
  return h("div", { class: "scope" }, segc([["seg", sel.length === 1 ? `קטע ${sel[0] + 1}` : `${sel.length} הקטעים שנבחרו`], ["all", "כל הקטעים"]],
    S.allScope ? "all" : "seg", (v) => { S.allScope = v === "all"; renderTools(); renderTimeline(); }));
}
function scopeIdx() { const sel = selIdx(); return !sel.length || S.allScope ? S.plan.segments.map((_, k) => k) : sel; }
// the value all of these pieces share, or null when they differ
function common(idx, key) { if (!idx.length) return null; const v = S.plan.segments[idx[0]][key]; return idx.every((k) => S.plan.segments[k][key] === v) ? v : null; }
const setSegs = (idx, key, v) => edit((p) => idx.forEach((k) => (p.segments[k][key] = v)));
const hasSound = (s) => !!S.index.clips[s.clip_id].has_audio;

// ---- Claude
function chatTool() {
  const msgs = S.project.chat || [];
  const input = h("textarea", { rows: 1, "data-k": "chat", placeholder: "מה לשנות? אפשר גם לשאול…", value: S.draft.chat });
  const grow = () => { input.style.height = "auto"; input.style.height = Math.min(140, input.scrollHeight) + "px"; };
  input.addEventListener("input", () => { S.draft.chat = input.value; grow(); });
  requestAnimationFrame(grow);
  const send = async () => {
    const t = input.value.trim();
    if (!t) return;
    if (running()) return toast(`עדיין בעבודה: ${(S.job && S.job.status === "running" && JOBNOUN[S.job.kind]) || "פעולה אחרת"}. ההודעה נשארת בתיבה; שלחו אותה כשזה יסתיים.`);
    S.draft.chat = "";
    const ok = await startJob("revise", { instruction: t }, () => { S.project.chat = [...(S.project.chat || []), { role: "user", text: t }]; });
    if (!ok) { S.draft.chat = t; renderTools(); }
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  const sugg = ["לקצר את הפתיחה", "קצב מהיר יותר", "פתיחה חזקה יותר", "מה כדאי לשפר?"];
  const lastHooks = S.project.hooks ? S.project.hooks.ts : null;
  // a long answer is folded, so the conversation stays easy to scan
  const body = (m, k) => {
    const long = m.role !== "user" && ((m.text || "").length > 220 || ((m.text || "").match(/\n/g) || []).length > 3);
    if (!long) return m.text;
    const open = S.openMsgs.has(k);
    return [h("div", { class: open ? "" : "fold" }, m.text),
      h("a", { href: "#", class: "more", onclick: (e) => { e.preventDefault(); open ? S.openMsgs.delete(k) : S.openMsgs.add(k); renderTools(); } }, open ? "פחות" : "עוד")];
  };
  return h("div", { class: "chatwrap" },
    h("div", { class: "msgs" },
      msgs.length ? msgs.map((m, k) => h("div", { class: "msg " + (m.role === "user" ? "user" : "ai") + (m.error ? " err" : "") },
        m.role !== "user" ? h("div", { class: "who" }, "Claude",
          m.review ? h("span", { class: "chip" }, "בדיקה") : null,
          m.version ? h("span", { class: "chip ok ltr" }, m.version) : m.hooks ? null : m.changed === false ? h("span", { class: "chip" }, "ללא שינוי") : null) : null,
        body(m, k),
        m.hooks && m.hooks === lastHooks ? hookCards() : null)) : h("div", { class: "muted small", style: { textAlign: "center", marginTop: "20px" } }, "כתבו ל-Claude מה לשנות בסרטון."),
      claudeBusy() || jobIs("hooks") ? h("div", { class: "typing" }, h("i"), h("i"), h("i")) : null),
    h("div", { class: "composer" },
      h("div", { class: "sugg" },
        h("button", { class: "act", id: "askhooks", disabled: running(), title: "Claude יציע שלוש פתיחות אחרות מתוך החומר, לבחירתכם", onclick: () => startJob("hooks") }, icon("spark", 12), "הצעות לפתיחה"),
        h("button", { class: "act", id: "askreview", disabled: running(), title: "Claude יצפה בסרטון ויתקן מה שלא עובד על המסך", onclick: () => startJob("review") }, icon("eye", 12), "בדיקת התוצאה"),
        msgs.length < 3 ? sugg.map((t) => h("button", { onclick: () => { input.value = S.draft.chat = t; input.focus(); grow(); } }, t)) : null),
      h("div", { class: "box" }, input, h("button", { class: "btn icon primary", onclick: send, title: "שליחה (Enter)" }, icon("send")))));
}

// the openings Claude proposed: pick one and it replaces the start of the reel
function hookCards() {
  const hk = S.project.hooks;
  return h("div", { class: "hooks" }, hk.options.map((o, k) => {
    const s0 = o.segments[0], img = s0 ? frameNear(s0.clip_id, s0.start + 0.2) : null;
    const len = o.segments.reduce((a, x) => a + outDur(x), 0);
    return h("div", { class: "hook" + (hk.applied === k ? " on" : "") },
      img ? h("img", { src: img }) : null,
      h("div", { class: "hb" },
        h("strong", {}, o.title),
        h("div", { class: "small muted" }, secs(len), o.overlay && o.overlay.text ? ` · ״${o.overlay.text}״` : ""),
        h("div", { class: "small two", title: o.why }, o.why),
        hk.applied === k ? h("span", { class: "chip ok" }, "נבחרה") : h("button", { class: "btn sm", disabled: running(), onclick: () => applyHook(k) }, "בחירה")));
  }));
}
async function applyHook(k) {
  try {
    const manual = S.manual;
    await flushSave(manual);
    if (manual) S.manual = false;
    const pre = JSON.stringify(S.plan);
    await api("POST", `/api/projects/${enc()}/hooks/apply`, { option: k });
    await openProject(S.project.name);
    S.hist.push(pre); S.fut = [];  // Ctrl+Z brings the previous opening back
    select(null);
    setPlayhead(0);
    toast("הפתיחה הוחלפה");
  } catch (e) { toast(e.message, true); }
}

// ---- raw footage: what was shot, and which parts of it are in the reel
function usedOf(cid) { return S.plan.segments.reduce((a, s) => a + (s.clip_id === cid ? s.end - s.start : 0), 0); }
function mediaTool() {
  if (!S.index) return h("p", { class: "muted" }, "החומר עוד לא נותח.");
  const clips = Object.entries(S.index.clips);
  const raw = clips.reduce((a, [, c]) => a + c.duration, 0), used = clips.reduce((a, [cid]) => a + usedOf(cid), 0);
  const over = S.addOver, tip = over ? "הוספה מעל התמונה, במקום הסמן" : "הוספה לסרטון, אחרי הסמן";
  const insertAtPlayhead = (cid, a, b) => (over ? addLayer({ kind: "clip", clip_id: cid, start: a, end: b }) : insertPiece(cid, a, b));
  return [
    h("div", { class: "field", id: "addwhere" }, "לחיצה על תמונה או על שורה בתמלול מוסיפה אותה",
      segc([["seg", "לסרטון, כקטע"], ["over", "מעל התמונה"]], over ? "over" : "seg", (v) => { S.addOver = v === "over"; renderTools(); })),
    h("div", { class: "small muted" }, over ? "מה שנוסף מעל התמונה מכסה אותה במקום הסמן, והקטעים שמתחת ממשיכים להישמע. מתאים לתמונות המחשה מעל דיבור, או לחלון קטן בפינה."
      : `בסרטון ${mmss(used)} מתוך ${mmss(raw)} שצולמו. הקטע החדש נכנס אחרי הסמן.`),
    footageRow(),
    clips.map(([cid, c]) => {
      const u = usedOf(cid);
      return h("div", { class: "mclip" },
        h("div", { class: "row" }, h("strong", { class: "one grow", title: c.file }, c.file),
          c.photo ? h("span", { class: "chip", title: `תמונה נכנסת לסרטון כקטע שעומד במקום, עד ${Math.round(c.duration)} שניות, עם התקרבות איטית` }, "תמונה") : h("span", { class: "small muted" }, mmss(c.duration)),
          (S.project.clip_info[cid] || {}).hdr ? h("span", { class: "chip", title: "צולם ב-HDR. הצבעים מומרים אוטומטית כדי שלא ייראו דהויים." }, "HDR") : null,
          (S.project.targets || {})[cid] ? h("span", { class: "chip", title: "בקובץ הזה סומן פריט למעקב" }, icon("target", 11), "מעקב") : null),
        c.photo ? null : h("div", { class: "usage", title: "החלקים הצבועים נמצאים בסרטון" }, S.plan.segments.map((s, i) => s.clip_id !== cid ? null :
          h("i", { title: `קטע ${i + 1}`, style: { left: `${100 * s.start / c.duration}%`, width: `${Math.max(1, 100 * (s.end - s.start) / c.duration)}%`, background: `var(--${s.role})` },
            onclick: () => { select({ kind: "seg", i }); setPlayhead(timeline(S.plan)[i].start + 0.01); } }))),
        h("div", { class: "small muted" }, c.photo ? (u > 0.05 ? "נמצאת בסרטון" : "לא נכנסה לסרטון") : u > 0.05 ? `בסרטון: ${mmss(u)} מתוך ${mmss(c.duration)}` : "לא נכנס לסרטון"),
        h("div", { class: "mframes" }, c.frames.map((f) => h("div", { class: "mframe" + (f.weak && !c.photo ? " weak" : ""), title: tip,
          onclick: () => (c.photo ? insertAtPlayhead(cid, 0, PHOTO_LEN) : insertAtPlayhead(cid, f.t, f.t + 2)) },
          h("img", { src: f.url, loading: "lazy" }), c.photo ? null : h("span", { class: "t" }, fmt(f.t))))),
        c.lines && c.lines.length ? h("details", {}, h("summary", { class: "small muted" }, "תמלול"),
          h("div", { class: "lines" }, c.lines.map((l) => h("div", { class: "line", title: tip, onclick: () => insertAtPlayhead(cid, Math.max(0, l.start - 0.05), l.end + 0.1) },
            h("span", { class: "ts" }, fmt(l.start)), h("span", {}, l.text))))) : null);
    }),
    imagesBox()];
}
// more raw footage while the reel is being edited. A photo becomes footage at once (a piece that stands still and
// moves in slowly) and goes in after the playhead; a video is looked through and transcribed first, like the
// footage the project began with, and is then in the list here, to take pieces from
const PHOTO_LEN = 3, PHOTO_ZOOM = 1.12;   // how long a photo stays on screen when it is put in, and how far its slow push-in goes
function footageRow() {
  const busy = jobIs("footage");
  const file = h("input", { type: "file", id: "footagefile", multiple: true, accept: "video/*,image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif", hidden: true,
    onchange: () => { if (file.files.length) uploadFootage([...file.files]); file.value = ""; } });
  return h("div", { class: "row", id: "addfootage" },
    h("span", { class: "small muted grow" }, busy ? "החומר החדש מנותח ומתומלל. אפשר להמשיך לערוך בינתיים, והוא יופיע כאן כשיהיה מוכן."
      : "סרטון חדש מנותח ומתומלל ואז מופיע כאן. תמונה נכנסת לסרטון כקטע, עם התקרבות איטית."),
    h("button", { class: "btn sm", id: "addclips", disabled: busy, title: "סרטונים ותמונות (JPG, PNG, HEIC) שנוספים לחומר הגלם של הפרויקט", onclick: () => file.click() }, icon("plus", 13), "הוספת חומר גלם"), file);
}
async function uploadFootage(files) {
  const photos = files.filter((f) => PHOTO_FILE.test(f.name)), videos = files.filter(isVideo);
  if (photos.length + videos.length < files.length) toast("חלק מהקבצים אינם סרטון או תמונה, והם לא נוספו", true);
  if (!photos.length && !videos.length) return;
  if (running()) return toast(`עדיין בעבודה: ${(S.job && S.job.status === "running" && JOBNOUN[S.job.kind]) || "פעולה אחרת"}. נסו שוב כשזה יסתיים.`, true);
  if (photos.length && !(await uploadPhotos(photos))) return;
  if (!videos.length) return;
  const fd = new FormData();
  videos.forEach((f) => fd.append("files", f));
  toast(videos.length === 1 ? "מעלה את הסרטון…" : `מעלה ${videos.length} סרטונים…`);
  await startJob("footage", fd);
}
async function uploadPhotos(files) {
  if (claudeBusy()) { toast(BUSY, true); return false; }
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  toast(files.length === 1 ? "מכין את התמונה…" : `מכין ${files.length} תמונות…`);
  try {
    const r = await api("POST", `/api/projects/${enc()}/photos`, fd);
    S.index = await api("GET", `/api/projects/${enc()}/index`);
    await refreshMeta();          // the list of files, and the light copies the live view plays
    insertPhotos(r.clips);
    return true;
  } catch (e) { toast(e.message, true); return false; }
}
// the new photos as pieces, one after the other, after the piece under the playhead: one step for ⌘Z
function insertPhotos(cids) {
  const i = segAt(S.playhead), at = i < 0 ? S.plan.segments.length : i + 1;
  edit((p) => {
    cids.forEach((cid, k) => p.segments.splice(at + k, 0, newPiece(cid, 0, PHOTO_LEN)));
    S.sel = { kind: "seg", i: at };
  });
  toast(cids.length === 1 ? `התמונה נכנסה לסרטון, כקטע ${at + 1}` : `${cids.length} תמונות נכנסו לסרטון, מקטע ${at + 1}`);
}

// the images of the project (a logo, a sticker, a still): a click puts one over the picture
function imagesBox() {
  const mine = S.project.images || {}, names = Object.keys(mine), kept = (S.brandImages || []).filter((b) => !mine[b.name]);
  const thumbs = (list, fn) => h("div", { class: "mframes imgs" }, list.map(([name, url]) => h("div", { class: "mframe", title: `${name} · הוספה מעל התמונה, במקום הסמן`, onclick: () => fn(name) }, h("img", { src: url, loading: "lazy" }))));
  const file = h("input", { type: "file", id: "imgfile", accept: "image/png,image/jpeg,image/webp", hidden: true, onchange: (e) => { if (e.target.files[0]) uploadImage(e.target.files[0]); } });
  return h("div", { class: "mclip", id: "images" },
    h("div", { class: "row" }, h("strong", { class: "grow" }, "תמונות ולוגו"),
      h("button", { class: "btn sm", id: "addimage", onclick: () => file.click() }, icon("plus", 13), "העלאת תמונה"), file),
    h("div", { class: "small muted" }, names.length ? "לחיצה על תמונה שמה אותה מעל התמונה, במקום הסמן." : "לוגו, מדבקה או תמונת מוצר שיופיעו מעל התמונה. ב-PNG עם רקע שקוף הרקע נשאר שקוף."),
    names.length ? thumbs(names.map((n) => [n, mine[n].url]), (n) => addLayer({ kind: "image", image: n })) : null,
    sw("לשמור את מה שאני מעלה גם לפרויקטים הבאים", S.keepImages, (v) => { S.keepImages = v; }),
    kept.length ? [h("div", { class: "small muted" }, "נשמרו מפרויקטים קודמים:"), thumbs(kept.map((b) => [b.name, b.url]), useKeptImage)] : null);
}
async function uploadImage(f) {
  const fd = new FormData(); fd.append("file", f); fd.append("keep", S.keepImages ? "true" : "false");
  try {
    const r = await api("POST", `/api/projects/${enc()}/images`, fd);
    S.project.images = r.images; S.brandImages = r.brand || S.brandImages;
    syncLive();
    addLayer({ kind: "image", image: r.name });
  } catch (e) { toast(e.message, true); }
}
async function useKeptImage(name) {
  try {
    const r = await api("POST", `/api/projects/${enc()}/images/brand`, { file: name });
    S.project.images = r.images;
    syncLive();
    addLayer({ kind: "image", image: r.name });
  } catch (e) { toast(e.message, true); }
}

// ---- texts on the screen
function textTool() {
  const pl = S.plan, cur = S.sel && S.sel.kind === "ov" ? S.sel.i : -1;
  const order = pl.overlays.map((o, i) => i).sort((a, b) => pl.overlays[a].start - pl.overlays[b].start);
  return h("div", { class: "stack" },
    h("div", { class: "row" }, h("button", { class: "btn sm", id: "addtext", onclick: addText }, icon("plus", 13), "הוספת טקסט"),
      h("span", { class: "small muted grow" }, "הטקסט נכנס במקום הסמן")),
    order.length ? order.map((i) => {
      const o = pl.overlays[i];
      if (i !== cur) return h("div", { class: "item", onclick: () => { select({ kind: "ov", i }); setPlayhead(ovMoment(o)); } },
        h("span", { class: "ts" }, fmt(o.start)), h("span", { class: "one grow" }, o.text), h("span", { class: "small muted" }, OSTYLE[o.style]));
      const set = (k, v) => edit((p) => (p.overlays[i][k] = v));
      const put = (patch) => edit((p) => Object.assign(p.overlays[i], patch));
      const lk = RC.textLook(o, S.project.style.highlight), free = RC.freeText(o), styled = (o.size ?? 1) !== 1 || !!(o.color || o.box || o.font);
      return h("div", { class: "item open" },
        h("div", { class: "row" }, h("strong", { class: "grow" }, "הטקסט הנבחר"),
          h("button", { class: "btn icon ghost danger", title: "מחיקת הטקסט (Delete)", onclick: deleteSel }, icon("trash"))),
        h("textarea", { rows: 2, "data-k": "ovtext", value: o.text, onchange: (e) => set("text", e.target.value) }),
        h("div", { class: "grid2" },
          h("div", { class: "field" }, "מופיע בשנייה", h("input", { type: "number", step: 0.1, value: fmt(o.start), onchange: (e) => set("start", Math.max(0, +e.target.value)) })),
          h("div", { class: "field" }, "נעלם בשנייה", h("input", { type: "number", step: 0.1, value: fmt(o.end), onchange: (e) => set("end", Math.max(o.start + 0.2, +e.target.value)) }))),
        h("div", { class: "field", "data-f": "ovpos" }, free ? "מיקום · חופשי (בחירה כאן מחזירה למקום קבוע)" : "מיקום", segc(POS, free ? "" : o.position, (v) => put({ position: v, x: null, y: null }))),
        h("div", { class: "field" }, "סגנון", segc(OSTYLE, o.style, (v) => set("style", v))),
        h("div", { class: "field" }, "כניסה", segc(ANIMS, o.animation, (v) => set("animation", v))),
        h("details", { id: "ovmore", open: styled || S.ovMore, ontoggle: (e) => (S.ovMore = e.target.open) },
          h("summary", { class: "small" }, "עיצוב אישי לטקסט הזה"),
          h("div", { class: "stack", style: { marginTop: "8px" } },
            slider("גודל האותיות", o.size ?? 1, { min: 0.4, max: 3, step: 0.05, k: "ovsize" }, (v) => set("size", v)),
            h("div", { class: "grid2" },
              h("div", { class: "field" }, "צבע האותיות", h("input", { type: "color", "data-k": "ovcolor", value: lk.fg, onchange: (e) => set("color", e.target.value.toUpperCase()) })),
              o.box && o.box !== "none" ? h("div", { class: "field" }, "צבע הרקע", h("input", { type: "color", "data-k": "ovbox", value: o.box, onchange: (e) => set("box", e.target.value.toUpperCase()) })) : null),
            h("div", { class: "field", "data-f": "ovbg" }, "רקע", segc([["", "כמו בסגנון"], ["none", "בלי"], ["color", "צבע"]], o.box == null ? "" : o.box === "none" ? "none" : "color",
              (v) => set("box", v === "" ? null : v === "none" ? "none" : o.box && o.box !== "none" ? o.box : lk.bg || "#000000"))),
            h("div", { class: "field" }, "גופן (שם של גופן שמותקן במחשב; ריק = הגופן של הסרטון)",
              h("input", { class: "ltr", dir: "ltr", "data-k": "ovfont", value: o.font || "", placeholder: S.project.style.font, onchange: (e) => set("font", e.target.value.trim() || null) })),
            styled ? h("div", { class: "row" }, h("button", { class: "btn sm", id: "ovreset", onclick: () => put({ size: 1, color: null, box: null, font: null }) }, "חזרה לעיצוב של הסגנון")) : null)),
        h("p", { class: "small muted", style: { margin: 0 } }, "כדי למקם: גוררים את הטקסט בתצוגה החיה. גרירת פינה של המסגרת משנה את גודל האותיות."));
    }) : h("p", { class: "muted", style: { margin: 0 } }, "עוד אין טקסטים על המסך."),
    h("p", { class: "small muted", style: { margin: 0 } }, "טקסט צמוד לתמונה שמתחתיו: כשמקצרים, מזיזים או מוחקים קטעים, הוא זז איתה."));
}

// ---- subtitles
function capPreview(st) {
  return h("div", { class: "capprev" + (st.box ? " box" : ""), style: { fontFamily: `"${st.font}", sans-serif`, fontSize: Math.round(st.size / 4.4) + "px", color: st.color } },
    h("span", { style: { color: st.highlight } }, "ככה"), " זה ייראה");
}
function saveStyle() {
  clearTimeout(S.styleT);
  S.styleT = setTimeout(async () => { const r = await putSettings({ style: S.project.style }); if (r) { S.project.style = r.style; syncLive(); } }, 300);
}
const leadText = (v) => (Math.abs(v) < 0.005 ? "בדיוק עם המילה" : v > 0 ? `${v.toFixed(2)} שנ׳ לפני המילה` : `${(-v).toFixed(2)} שנ׳ אחרי המילה`);
function captionsTool() {
  const pl = S.plan, st = S.project.style;
  const set = (patch) => { S.project.style = { ...S.project.style, ...patch }; saveStyle(); renderTools(); syncLive(); };
  const sel = selIdx(), i = sel.length === 1 ? sel[0] : null, idx = sel.length ? sel : pl.segments.map((_, k) => k);
  const groups = idx.map((k) => {
    const s = pl.segments[k];
    return [k, s.keep_audio ? S.index.clips[s.clip_id].words.filter((w) => w.start >= s.start - 0.02 && w.end <= s.end + 0.05) : []];
  }).filter(([, ws]) => ws.length);
  return h("div", { class: "stack" },
    sw("כתוביות לדיבור", pl.captions, (v) => edit((p) => (p.captions = v))),
    !pl.captions ? h("p", { class: "muted small", style: { margin: 0 } }, "הכתוביות כבויות בסרטון הזה.") : [
      h("h3", {}, "עיצוב"),
      h("div", { class: "capstyle stack" },
        capPreview(st),
        h("div", { class: "sugg" }, CAP_PRESETS.map(([name, p]) => h("button", { onclick: () => set(p) }, name))),
        slider("גודל", st.size, { min: 48, max: 130, step: 2, show: (v) => v, k: "capsize" }, (v) => set({ size: v })),
        h("div", { class: "field" }, "מילים בשורה, לכל היותר", segc([1, 2, 3, 4, 5].map((n) => [n, String(n)]), st.max_words, (v) => set({ max_words: +v }))),
        h("div", { class: "grid2" },
          h("div", { class: "field" }, "צבע הטקסט", h("input", { type: "color", value: st.color, onchange: (e) => set({ color: e.target.value.toUpperCase() }) })),
          h("div", { class: "field" }, "צבע המילה שנאמרת", h("input", { type: "color", value: st.highlight, onchange: (e) => set({ highlight: e.target.value.toUpperCase() }) }))),
        h("div", { class: "field" }, "מיקום", segc(POS, st.position, (v) => set({ position: v }))),
        sw("רקע כהה מאחורי המילים", st.box, (v) => set({ box: v })),
        sw("סימני פיסוק", st.punct, (v) => set({ punct: v })),
        slider("הדגשת המילה", st.lead, { min: -0.2, max: 0.3, step: 0.02, show: leadText, k: "caplead" }, (v) => set({ lead: v })),
        h("div", { class: "field" }, "גופן (שם של גופן שמותקן במחשב ותומך בעברית)", h("input", { class: "ltr", dir: "ltr", "data-k": "font", value: st.font, onchange: (e) => set({ font: e.target.value.trim() || "Arial" }) })),
        h("div", { class: "row" },
          h("button", { class: "btn sm", id: "savebrand", title: "פרויקטים חדשים יתחילו מהעיצוב הזה", onclick: async () => {
            try { const prof = await api("PUT", "/api/profile/brand", { style: S.project.style }); S.brand = prof.brand; toast("נשמר. פרויקטים חדשים יתחילו מהעיצוב הזה."); renderTools(); } catch (e) { toast(e.message, true); }
          } }, "שמירה כעיצוב הקבוע שלי"),
          S.brand ? h("button", { class: "btn sm ghost", onclick: () => set({ ...S.brand }) }, "חזרה לעיצוב הקבוע") : null)),
      h("h3", {}, i != null ? `תיקון מילים · קטע ${i + 1}` : sel.length ? `תיקון מילים · ${sel.length} הקטעים שנבחרו` : "תיקון מילים"),
      groups.length ? groups.map(([k, ws]) => h("div", { class: "wgroup" },
        i == null ? h("span", { class: "small muted" }, `קטע ${k + 1}`) : null,
        h("div", { class: "wedit" }, ws.map((w) => wordInput(pl.segments[k].clip_id, w))))) :
        h("p", { class: "muted small", style: { margin: 0 } }, sel.length > 1 ? "אין דיבור בקטעים שנבחרו." : i == null ? "אין דיבור בסרטון." : pl.segments[i].keep_audio ? "אין דיבור בקטע הזה." : "הסאונד של הקטע מושתק, ולכן אין לו כתוביות."),
      groups.length ? h("p", { class: "small muted", style: { margin: 0 } }, "מתקנים מילה שהתמלול שמע לא נכון. × מוחק מילה מהכתוביות (↺ מחזיר אותה), ו־+ מוסיף מילה אחריה. התיקון חל בכל מקום שבו המילה נאמרת.") : null]);
}
// one transcribed word, editable in place. Empty = hidden from the subtitles. Next to it: × hides it
// (↺ brings it back), and + adds a word after it, one the transcription missed.
function wordInput(cid, w) {
  const paint = (el) => { el.className = "wd" + (w.orig != null ? " changed" : "") + (w.added ? " added" : "") + (!w.word ? " off" : ""); el.title = w.added ? "מילה שהוספת" : w.orig != null ? `במקור: ${w.orig}` : `שנייה ${fmt(w.start)}`; el.style.width = (Math.max(2, (el.value || w.word || w.orig || "").length) * 8 + 20) + "px"; };
  const put = async (text) => {
    const r = await api("PUT", `/api/projects/${enc()}/words`, { clip_id: cid, edits: [{ start: w.start, word: text }] });
    setKeys(r);
    if (w.added && !text) return wordsChanged();   // an added word that was emptied is gone
    if (w.orig == null && !w.added && text !== w.word) w.orig = w.word;
    w.word = text;
    if (w.orig === text) delete w.orig;
    el.value = text; paint(el); paintX();
    drawTracks(); renderStage(); syncLive();
  };
  const el = h("input", { value: w.word, placeholder: w.orig != null ? w.orig : "", oninput: () => paint(el), onchange: async () => {
    try { await put(el.value.trim().replace(/\s+/g, " ")); } catch (e) { toast(e.message, true); el.value = w.word; paint(el); }
  } });
  const x = h("button", { class: "wx", onclick: async () => {
    try { await put(w.word ? "" : w.orig || ""); } catch (e) { toast(e.message, true); }
  } });
  const paintX = () => { x.textContent = w.word ? "×" : "↺"; x.title = w.word ? "מחיקת המילה מהכתוביות" : `החזרת המילה ״${w.orig || ""}״`; };
  const plus = h("button", { class: "wplus", title: "הוספת מילה אחרי המילה הזאת", onclick: () => {
    if (box.nextElementSibling && box.nextElementSibling.classList.contains("wnew")) return box.nextElementSibling.querySelector("input").focus();
    let done = false;
    const add = async () => {
      if (done) return;
      done = true;
      const text = inp.value.trim().replace(/\s+/g, " ");
      if (!text) return wrap.remove();
      try {
        const r = await api("POST", `/api/projects/${enc()}/words/add`, { clip_id: cid, after: w.start, word: text });
        setKeys(r);
        await wordsChanged();
      } catch (e) { toast(e.message, true); wrap.remove(); }
    };
    const inp = h("input", { class: "wd added", placeholder: "מילה חדשה", style: { width: "96px" },
      onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } else if (e.key === "Escape") { e.stopPropagation(); done = true; wrap.remove(); } },
      onblur: add });
    const wrap = h("span", { class: "wbox wnew" }, inp);
    box.after(wrap);
    inp.focus();
  } }, "+");
  const box = h("span", { class: "wbox" }, el, x, plus);
  paint(el); paintX();
  return box;
}
// a word was added or one that was added is gone: the words are read again, and everything that shows them is redrawn
async function wordsChanged() {
  S.index = await api("GET", `/api/projects/${enc()}/index`);
  renderTools(); drawTracks(); renderStage(); syncLive();
}

// ---- sound: the pieces' own sound, and the music under them
function soundTool() {
  const p = S.project, pl = S.plan;
  const idx = scopeIdx().filter((k) => hasSound(pl.segments[k]));
  const one = selSeg() != null && !S.allScope;
  const vol = common(idx, "volume"), on = idx.some((k) => pl.segments[k].keep_audio);
  const drawn = idx.filter((k) => pl.segments[k].levels.length);   // pieces with level points on their line
  const musicIn = h("input", { type: "file", accept: "audio/*", class: "hidden", id: "musicfile", onchange: async () => {
    const fd = new FormData(); fd.append("file", musicIn.files[0]);
    try { await api("POST", `/api/projects/${enc()}/music`, fd); toast("המוזיקה נוספה"); await refreshMeta(); renderTimeline(); } catch (e) { toast(e.message, true); }
  } });
  const mine = S.project.sounds || {}, names = Object.keys(mine), kept = (S.brandSounds || []).filter((b) => !mine[b.name]);
  const sndIn = h("input", { type: "file", accept: "audio/*,.m4a,.mp3,.wav", class: "hidden", id: "soundfile", onchange: () => { if (sndIn.files[0]) uploadSound(sndIn.files[0]); sndIn.value = ""; } });
  return h("div", { class: "stack" },
    h("h3", { class: "first" }, "הסאונד המקורי"),
    scopeBar(),
    !idx.length ? h("p", { class: "muted small", style: { margin: 0 } }, one ? "בקטע הזה אין סאונד." : selIdx().length > 1 && !S.allScope ? "בקטעים שנבחרו אין סאונד." : "בחומר אין סאונד.") : [
      sw(one ? "להשמיע את הסאונד של הקטע" : "להשמיע את הסאונד המקורי", on, (v) => setSegs(idx, "keep_audio", v)),
      on && !(one && drawn.length) ? slider("עוצמה", vol ?? pl.segments[idx[0]].volume, { min: 0, max: 2, step: 0.05, k: "segvol" },
        (v) => edit((q) => idx.forEach((k) => { q.segments[k].volume = v; q.segments[k].levels = []; }))) : null,
      on && !one && drawn.length ? h("div", { class: "small muted" }, "על חלק מהקטעים יש נקודות עוצמה. הזזת המחוון תסיר אותן ותשווה את העוצמה בכל הקטעים.")
        : on && vol == null && !drawn.length ? h("div", { class: "small muted" }, "לקטעים עוצמות שונות. הזזת המחוון תשווה ביניהם.") : null,
      on && one ? [
        drawn.length ? h("div", { class: "row", id: "ptsrow" }, h("span", { class: "small" }, `על הקטע ${pl.segments[idx[0]].levels.length} נקודות עוצמה`), h("div", { class: "grow" }),
          h("button", { class: "btn sm ghost", id: "pts-clear", onclick: () => edit((q) => clearLevels(q.segments[idx[0]])) }, "הסרת הנקודות")) : null,
        h("div", { class: "row" },
          h("button", { class: "btn sm", id: "fade-in", title: "הסאונד של הקטע עולה בהדרגה בתחילתו", onclick: () => fadeSound(idx[0], "in") }, "פייד אין"),
          h("button", { class: "btn sm", id: "fade-out", title: "הסאונד של הקטע יורד בהדרגה בסופו", onclick: () => fadeSound(idx[0], "out") }, "פייד אאוט"),
          h("button", { class: "btn sm ghost", id: "pt-add", title: "נקודת עוצמה חדשה בדיוק במקום שבו עומד הסמן", onclick: () => pointAtPlayhead(idx[0]) }, icon("plus", 13), "נקודה במקום הסמן"))] : null,
      on ? h("div", { class: "small muted" }, "בציר הזמן: גרירת הקו הלבן שעל הקטע משנה את העוצמה של כולו. לחיצה כפולה על הקו מוסיפה נקודה, גרירת נקודה יוצרת עלייה או ירידה, ולחיצה כפולה על נקודה מוחקת אותה.") : null],
    h("h3", {}, "ניקוי קול"),
    h("div", { id: "voiceclean", class: "stack" },
      sw("הפחתת רעש רקע", !!pl.clean_voice, (v) => edit((q) => { q.clean_voice = v; })),
      sw("עוצמת דיבור אחידה בין הקבצים", !!pl.even_voice, (v) => edit((q) => { q.even_voice = v; })),
      h("div", { class: "small muted", id: "voicenote" }, voiceNote())),
    h("h3", {}, "מוזיקה"),
    p.music ? [
      h("div", { class: "row" }, h("span", { class: "chip one", title: p.music }, icon("music", 12), p.music),
        S.music && S.music.bpm ? h("span", { class: "chip", title: "קצב המוזיקה, בפעימות לדקה" }, `${Math.round(S.music.bpm)} BPM`) : null),
      sw("להשמיע את המוזיקה", p.use_music !== false, async (v) => { if (await putSettings({ use_music: v })) { p.use_music = v; renderTimeline(); renderTools(); syncLive(); } }),
      useMusic() ? slider("עוצמה", p.music_volume, { min: 0, max: 1, step: 0.05, k: "musvol" }, async (v) => { if (await putSettings({ music_volume: v })) { p.music_volume = v; renderTimeline(); renderTools(); syncLive(); } }) : null,
      useMusic() ? h("div", { class: "small muted" }, "כשמדברים, המוזיקה מונמכת מעצמה.") : null,
      useMusic() ? h("div", { class: "field" }, "השיר מתחיל מהשנייה", h("input", { type: "number", step: 0.5, min: 0, "data-k": "musfrom", value: Number(pl.music_start || 0).toFixed(1),
        onchange: (e) => edit((q) => (q.music_start = Math.max(0, parseFloat(e.target.value) || 0))) })) : null,
      useMusic() && pl.music_levels.length ? h("div", { class: "row", id: "mptsrow" }, h("span", { class: "small" }, `על המוזיקה ${pl.music_levels.length} נקודות עוצמה`), h("div", { class: "grow" }),
        h("button", { class: "btn sm ghost", id: "mpts-clear", onclick: () => edit((q) => (q.music_levels = [])) }, "הסרת הנקודות")) : null,
      useMusic() ? h("div", { class: "small muted" }, "בציר הזמן: גרירת פס המוזיקה ימינה או שמאלה מזיזה את השיר מתחת לסרטון. לחיצה כפולה על הפס מוסיפה נקודת עוצמה, וגרירת נקודה מנמיכה או מגבירה את המוזיקה מאותו רגע.") : null,
      h("div", { class: "row" },
        h("button", { class: "btn sm", id: "beatsnap", disabled: !hasBeats(), title: hasBeats() ? "כל חיתוך זז לפעימה הקרובה במוזיקה, בלי לחתוך מילים באמצע" : "צריך מוזיקה מושמעת עם קצב ברור", onclick: beatSnapCmd }, icon("beat", 13), "התאמת החיתוכים לקצב")),
      h("div", { class: "row" },
        h("button", { class: "btn sm ghost", onclick: () => musicIn.click() }, "החלפת הקובץ"),
        h("button", { class: "btn sm ghost danger", onclick: async () => { try { await api("DELETE", `/api/projects/${enc()}/music`); await refreshMeta(); renderTimeline(); } catch (e) { toast(e.message, true); } } }, "הסרת המוזיקה"))] : [
      h("p", { class: "muted small", style: { margin: 0 } }, "עוד אין מוזיקה בסרטון."),
      h("div", { class: "row" }, h("button", { class: "btn sm", onclick: () => musicIn.click() }, icon("up", 13), "העלאת מוזיקה"))],
    h("h3", {}, "אפקטים וקריינות"),
    names.length ? h("div", { class: "row wrap", id: "sndlist" }, names.map((n) => h("button", { class: "chip pick", title: `הוספת ״${n}״ לסרטון, במקום הסמן`, onclick: () => addSound(n) },
      icon("wave", 11), n.replace(/\.[^.]+$/, ""), h("span", { class: "muted" }, secs(mine[n].duration)))))
      : h("p", { class: "muted small", style: { margin: 0 } }, "צליל קצר על חיתוך או על רגע בסרטון, או קריינות שמקליטים מעל התמונה."),
    h("div", { class: "row" },
      h("button", { class: "btn sm", id: "addsound", onclick: () => sndIn.click() }, icon("up", 13), "העלאת צליל"),
      h("button", { class: "btn sm" + (S.rec ? " danger" : ""), id: "recvoice", title: S.rec ? "סיום ההקלטה" : "הסרטון מתנגן מהסמן בלי קול, ומה שנאמר למיקרופון מוקלט מעליו", onclick: toggleRecord },
        icon(S.rec ? "stop" : "mic", 13), S.rec ? "עצירת ההקלטה" : "הקלטת קריינות")),
    S.rec ? h("div", { class: "small rec", id: "recnote" }, "מקליט… הסרטון מתנגן בלי קול, כדי שלא ייכנס להקלטה. ההקלטה נעצרת גם כשעוצרים את הניגון.")
      : names.length ? h("div", { class: "small muted" }, "לחיצה על צליל מוסיפה אותו במקום הסמן. בציר הזמן גוררים אותו למקומו, ולחיצה עליו פותחת את ההגדרות שלו.") : null,
    sw("לשמור צלילים שאני מעלה גם לפרויקטים הבאים", S.keepSounds, (v) => { S.keepSounds = v; }),
    kept.length ? [h("div", { class: "small muted" }, "נשמרו מפרויקטים קודמים:"),
      h("div", { class: "row wrap", id: "sndkept" }, kept.map((b) => h("button", { class: "chip pick", title: `הוספת ״${b.name}״ לפרויקט ולסרטון, במקום הסמן`, onclick: () => useKeptSound(b.name) },
        icon("wave", 11), b.name.replace(/\.[^.]+$/, ""), h("span", { class: "muted" }, secs(b.duration)))))] : null,
    musicIn, sndIn);
}

// what the voice clean-up does to this edit, in a line or two
function voiceNote() {
  const pl = S.plan, d = S.liveSrc, out = [];
  if (!Object.values(S.index.clips).some((c) => c.words && c.words.length)) return "בחומר הגלם לא נמצא דיבור, ולכן אין כאן מה לנקות.";
  if (!pl.clean_voice && !pl.even_voice) return "לקבצים שיש בהם דיבור: פחות רחש וזמזום מתחת לקול, ועוצמת דיבור אחת בכל הקבצים. קובץ בלי דיבור נשאר כמו שהוא.";
  if (pl.clean_voice) out.push("רחש, זמזום ורעש קבוע מונמכים מתחת לדיבור.");
  if (pl.even_voice) {
    const g = d && d.mode === voiceMode() ? d.voice : null;
    if (!g) out.push(d && d.voice_error ? "לא הצלחתי למדוד את עוצמת הדיבור." : "מודד את עוצמת הדיבור…");
    else {
      const moved = Object.keys(g).filter((c) => Math.abs(g[c]) >= 0.5 && S.index.clips[c]);
      out.push(Object.keys(g).length < 2 ? "יש דיבור רק בקובץ אחד, ואין למה להשוות אותו."
        : !moved.length ? "הדיבור כבר באותה עוצמה בכל הקבצים."
        : moved.map((c) => `${S.index.clips[c].file} ${g[c] > 0 ? "הוגבר" : "הונמך"} ב־${Math.abs(g[c]).toFixed(1)} dB`).join(" · "));
    }
  }
  return out.join(" ");
}

// ---- look: colour and zoom
function lookTool() {
  const pl = S.plan, idx = scopeIdx(), zidx = idx.filter((k) => !isWhole(pl.segments[k]));   // pieces shown whole have no zoom
  const look = common(idx, "look"), zoom = common(zidx, "zoom");
  const s0 = pl.segments[idx[0]], f = frameNear(s0.clip_id, (s0.start + s0.end) / 2);
  return h("div", { class: "stack" },
    scopeBar(),
    h("h3", {}, "צבע"),
    h("div", { class: "looks" }, Object.entries(LOOKS).map(([k, [l, css]]) => h("div", { class: "look" + (look === k ? " on" : ""), "data-look": k, onclick: () => setSegs(idx, "look", k) },
      f ? h("img", { src: f, style: { filter: css } }) : null, l))),
    h("h3", {}, "זום"),
    !zidx.length ? h("div", { class: "small muted", id: "nozoom" }, idx.length === 1 ? "הקטע מוצג במלואו (מסגור ״כל התמונה״), ולכן אין בו זום ואין מעקב אחרי פריט."
      : "הקטעים מוצגים במלואם (מסגור ״כל התמונה״), ולכן אין בהם זום.") : [
      segc(zidx.some((k) => pl.segments[k].zoom === "keys") ? ZOOM_NAMES : ZOOMS, zoom,
        (v) => (v === "keys" ? edit((p) => zidx.forEach((k) => toKeys(p.segments[k]))) : setSegs(zidx, "zoom", v))),
      h("div", { class: "small muted" }, "קירוב: התמונה קרובה יותר לאורך כל הקטע. התקרבות והתרחקות: תנועה איטית במהלכו." +
        (zidx.length < idx.length ? " בקטעים שמוצגים במלואם אין זום." : "")),
      zoom !== "none" ? zoomControls(zidx) : null,
      zidx.length === 1 && idx.length === 1 ? zoomPoints(zidx[0]) : null]);
}
// ---- a zoom that changes along a piece: zoom points, and a zoom on a word
const ZOOM_WORD = 1.25, ZOOM_IN = 0.12, ZOOM_OUT = 0.2;   // how close a word brings the picture, and how fast it moves in and back out (seconds)
const zoomNow = (s, t) => RCLive.math.zoomAt(s, s.end > s.start ? (t - s.start) / (s.end - s.start) : 0, t);
// the zoom of a piece as points, whatever it was: this is what a point can be added to
function toKeys(s) {
  if (s.zoom === "keys") return;
  const a = s.zoom_amount ?? 1.15;
  s.zooms = s.zoom === "punch" ? [{ t: s.start, v: a }, { t: s.end, v: a }] : s.zoom === "in" ? [{ t: s.start, v: 1 }, { t: s.end, v: a }]
    : s.zoom === "out" ? [{ t: s.start, v: a }, { t: s.end, v: 1 }] : [{ t: s.start, v: 1 }, { t: s.end, v: 1 }];
  s.zoom = "keys";
}
// a new point sits on the line; on a piece that is not zoomed at all it comes in a little closer, or nothing would be seen
function addZoomPoint(s, t) {
  toKeys(s);
  t = r2(clamp(t, s.start, s.end));
  const flat = s.zooms.every((p) => p.v < 1.005), v = flat ? ZOOM_WORD : Math.round(zoomNow(s, t) * 100) / 100;
  const near = s.zooms.findIndex((p) => Math.abs(p.t - t) < 0.05);
  if (near >= 0) { if (flat) s.zooms[near].v = v; return near; }
  s.zooms.push({ t, v });
  s.zooms.sort((a, b) => a.t - b.t);
  return s.zooms.findIndex((p) => p.t === t);
}
// when the points that are left are all as close as each other, the piece goes back to a plain zoom
function dropZoomPoint(s, k) {
  s.zooms.splice(k, 1);
  const left = s.zooms;
  if (left.every((p) => Math.abs(p.v - left[0].v) < 0.005)) {
    const v = left.length ? left[0].v : 1;
    s.zoom = v > 1.005 ? "punch" : "none"; s.zooms = [];
    if (v > 1.005) s.zoom_amount = Math.max(1.05, v);
  }
}
function clearZooms(s) { s.zoom = "none"; s.zooms = []; }
function zoomPointAtPlayhead(i) {
  const tl = timeline(S.plan)[i], s = S.plan.segments[i];
  if (S.playhead < tl.start - 0.001 || S.playhead > tl.start + tl.dur + 0.001) return toast("הסמן לא עומד על הקטע הזה");
  const t = s.start + (S.playhead - tl.start) * (s.speed || 1);
  if (s.zoom === "keys" && s.zooms.some((p) => Math.abs(p.t - t) < 0.05)) return toast("כבר יש נקודת זום במקום הזה");
  edit((p) => addZoomPoint(p.segments[i], t));
}
const wordsOf = (s) => S.index.clips[s.clip_id].words.filter((w) => w.word && w.start >= s.start - 0.02 && w.end <= s.end + 0.05);
// is the picture closer for the length of word `w`, with a point on each end of it?
function wordZoomed(s, w) {
  if (s.zoom !== "keys") return false;
  const at = (t) => s.zooms.some((p) => Math.abs(p.t - clamp(t, s.start, s.end)) < 0.03);
  return at(w.start) && at(w.end) && zoomNow(s, (w.start + w.end) / 2) > 1.02;
}
// a zoom on a word: a quick move in that lands on the word's first moment, held to its last, and a move back out.
// A second click takes it off again.
function zoomOnWord(i, w) {
  edit((p) => {
    const s = p.segments[i], sp = s.speed || 1, on = wordZoomed(s, w);
    toKeys(s);
    const b = clamp(w.start, s.start, s.end), c = clamp(w.end, s.start, s.end);
    const a = Math.max(s.start, b - ZOOM_IN * sp), d = Math.min(s.end, c + ZOOM_OUT * sp);
    const before = zoomNow(s, a - 0.006), after = zoomNow(s, d + 0.006);
    const top = Math.max(...s.zooms.map((q) => q.v)), z = top > 1.005 ? top : ZOOM_WORD;
    s.zooms = s.zooms.filter((q) => q.t < a - 0.005 || q.t > d + 0.005);
    if (on) {   // what is around the word joins up again
      if (Math.abs(before - after) > 0.005) s.zooms.push({ t: r2(a), v: before }, { t: r2(Math.min(d, a + ZOOM_OUT * sp)), v: after });
    } else {
      if (b - a > 0.03) s.zooms.push({ t: r2(a), v: before });
      s.zooms.push({ t: r2(b), v: Math.max(z, before) }, { t: r2(c), v: Math.max(z, before) });
      if (d - c > 0.03) s.zooms.push({ t: r2(d), v: after });
    }
    s.zooms.sort((x, y) => x.t - y.t);
  });
}
// what the look tool says about the zoom points of piece i: the words to zoom on, a point at the playhead, and clearing them
function zoomPoints(i) {
  const s = S.plan.segments[i], words = wordsOf(s), keys = s.zoom === "keys";
  return h("div", { class: "stack", id: "zoompts" },
    words.length ? [
      h("div", { class: "small" }, "זום על מילה"),
      h("div", { class: "row wrap", id: "zwords" }, words.map((w) => h("button", { class: "chip pick" + (wordZoomed(s, w) ? " on" : ""),
        title: wordZoomed(s, w) ? "הסרת הזום מהמילה" : "התמונה מתקרבת כשהמילה נאמרת, וחוזרת אחריה", onclick: () => zoomOnWord(i, w) }, w.word)))] : null,
    h("div", { class: "row", id: "zptsrow" },
      keys ? h("span", { class: "small" }, `על הקטע ${s.zooms.length} נקודות זום`) : null, h("div", { class: "grow" }),
      h("button", { class: "btn sm ghost", id: "zpt-add", title: "נקודת זום חדשה בדיוק במקום שבו עומד הסמן", onclick: () => zoomPointAtPlayhead(i) }, icon("plus", 13), "נקודת זום במקום הסמן"),
      keys ? h("button", { class: "btn sm ghost", id: "zpts-clear", onclick: () => edit((q) => clearZooms(q.segments[i])) }, "הסרת הנקודות") : null),
    keys ? h("div", { class: "small muted" }, "במסלול ״זום״ שבציר הזמן: גרירת נקודה קובעת מתי ועד כמה התמונה מתקרבת, לחיצה כפולה על הקו מוסיפה נקודה, ולחיצה כפולה על נקודה מוחקת אותה.") : null);
}
// how soft a zoom makes piece `s`: every pixel of its footage becomes `x` pixels of the video
function zoomSharpness(s, amount = s.zoom_amount) {
  const c = S.index.clips[s.clip_id], M = RCLive.math;
  const x = M.stretch(c.display_w, M.cropWindow(c.display_w, c.display_h, s.reframe), amount);
  return { x, level: x <= 1.3 ? "ok" : x <= 2 ? "mid" : "soft" };
}
const SHARP = { ok: "חד", mid: "מעט רך", soft: "רך" };
// the pieces of `idx` that are zoomed, and the one a slider shows: the selected piece when it is among them
function zoomedOf(idx) { return idx.filter((k) => S.plan.segments[k].zoom !== "none"); }
function zoomControls(idx) {
  const zi = zoomedOf(idx), one = idx.length === 1 ? S.plan.segments[idx[0]] : null;
  const amount = () => Math.max(...zi.map((k) => S.plan.segments[k].zoom_amount));
  const lab = h("span", {}), meter = h("div", { class: "sharp", id: "sharp" }), live = h("div", { class: "small muted" });
  const show = (a) => {
    // the softest of the zoomed pieces is the one to worry about
    const worst = zi.map((k) => zoomSharpness(S.plan.segments[k], a)).sort((p, q) => q.x - p.x)[0];
    lab.textContent = `עוצמת הזום · ${pct(a)}`;
    meter.className = "sharp " + worst.level;
    fill(meter, h("b", {}, `חדות: ${SHARP[worst.level]}`),
      h("span", {}, worst.x <= 1.02 ? "הזום נחתך מהצילום המקורי, בלי לאבד חדות." : `כל פיקסל בצילום נמתח פי ${worst.x.toFixed(1)}.`),
      h("span", {}, `על המסך: ${Math.round(100 / (a * a))}% מהתמונה.`));
    live.textContent = a > 1.5 ? "בתצוגה החיה זום חזק נראה רך יותר מאשר בסרטון המוכן." : "";
  };
  show(amount());
  let grabbed = false, drawn = [];
  const range = h("input", { type: "range", min: 1.05, max: 3, step: 0.05, value: amount(), "data-k": "zoomamt", id: "zoomamt",
    oninput: (e) => {  // the picture answers while the thumb moves; the tools are redrawn only on release
      if (claudeBusy()) return;
      if (!grabbed) { snap(); grabbed = true; drawn = zi.map((k) => clone(S.plan.segments[k].zooms)); }
      const a = +e.target.value;
      zi.forEach((k, n) => {   // a zoom drawn with points keeps its shape: its closest point comes to the amount, the rest in proportion
        const q = S.plan.segments[k], top = Math.max(1.005, ...drawn[n].map((x) => x.v));
        if (q.zoom === "keys") q.zooms = drawn[n].map((x) => ({ t: x.t, v: Math.round((1 + (x.v - 1) * (a - 1) / (top - 1)) * 1000) / 1000 }));
        q.zoom_amount = a;
      });
      show(a); syncLive(); renderStage();
    },
    onchange: () => { if (claudeBusy()) { renderTools(); return toast(BUSY, true); } grabbed = false; afterEdit({ tl: false }); } });
  const following = one && one.reframe === "track" && (S.project.targets || {})[one.clip_id];
  return [
    h("div", { class: "field" }, lab, range),
    meter, live,
    h("div", { class: "small muted", id: "zoomhint" }, !one ? "כדי לבחור במה הזום מתמקד, בוחרים קטע אחד." :
      following ? "הזום עוקב אחרי הפריט שסימנתם בקטע הזה." :
        ["במה הזום מתמקד: גוררים את המסגרת שעל התמונה של הקטע. ",
          one.zoom_x !== 0.5 || one.zoom_y !== 0.5 ? h("a", { href: "#", id: "zoomcenter", onclick: (e) => { e.preventDefault(); edit((p) => zi.forEach((k) => Object.assign(p.segments[k], { zoom_x: 0.5, zoom_y: 0.5 }))); } }, "חזרה למרכז") : null]),
  ];
}

// ---- transitions between pieces, and the fades at both ends
function transTool() {
  const pl = S.plan, i = selSeg(), one = i != null && !S.allScope, some = selIdx().length > 1 && !S.allScope;
  const idx = scopeIdx().filter((k) => k < pl.segments.length - 1);
  const tr = common(idx, "transition"), td = common(idx, "transition_duration");
  return h("div", { class: "stack" },
    scopeBar(),
    h("h3", {}, one ? (idx.length ? `המעבר מקטע ${i + 1} לקטע ${i + 2}` : "המעבר לקטע הבא") : some ? "המעבר שאחרי כל קטע שנבחר" : "המעברים בין הקטעים"),
    !idx.length ? h("p", { class: "muted small", style: { margin: 0 } }, one ? "זה הקטע האחרון, אין אחריו מעבר." : "יש בסרטון קטע אחד בלבד.") : [
      h("div", { class: "trs" }, Object.entries(TRANS).map(([k, [g, l]]) => h("div", { class: "tr-tile" + (tr === k ? " on" : ""), "data-tr": k, onclick: () => setSegs(idx, "transition", k) }, h("b", {}, g), l))),
      tr && tr !== "cut" ? slider("משך המעבר", td ?? 0.4, { min: 0.2, max: 1.2, step: 0.05, show: secs, k: "trdur" }, (v) => setSegs(idx, "transition_duration", v)) : null,
      h("div", { class: "small muted" }, "מעבר נוסף גם בלחיצה על הסימן שבין שני קטעים בציר הזמן.")],
    h("h3", {}, "פתיחה וסיום"),
    sw("הסרטון נפתח בעמעום", pl.fade_in, (v) => edit((p) => (p.fade_in = v))),
    sw("הסרטון מסתיים בעמעום", pl.fade_out, (v) => edit((p) => (p.fade_out = v))));
}

// ---- publishing: post text, cover, downloads, export, results
function postTool() {
  const pl = S.plan, o = S.project.outputs;
  const quiet = { tl: false, stage: false, tools: false };
  const stale = o.export && S.renderKey && o.export.key !== S.renderKey;
  return h("div", { class: "stack" },
    h("div", { class: "field" }, "הטקסט לפוסט", h("textarea", { rows: 4, "data-k": "igcap", value: pl.ig_caption, onchange: (e) => edit((p) => (p.ig_caption = e.target.value), quiet) })),
    h("div", { class: "field" }, "האשטגים", h("input", { "data-k": "tags", value: pl.hashtags.join(" "), onchange: (e) => edit((p) => (p.hashtags = e.target.value.split(/[\s,]+/).filter(Boolean)), quiet) })),
    h("div", { class: "row" }, h("div", { class: "field grow" }, "תמונת השער (שנייה בסרטון)", h("input", { type: "number", step: 0.1, value: fmt(pl.cover_time), onchange: (e) => edit((p) => (p.cover_time = +e.target.value || 0), quiet) })),
      h("button", { class: "btn sm", style: { alignSelf: "end" }, title: "תמונת השער תילקח מהמקום שבו הסמן עומד", onclick: () => { edit((p) => (p.cover_time = r2(S.playhead)), quiet); renderTools(); } }, "לפי הסמן")),
    o.final ? [h("h3", {}, "הורדה"), h("div", { class: "row" },
      h("a", { class: "btn sm", href: o.final.url, download: `${S.project.name}.mp4` }, icon("down"), "הסרטון"),
      o.cover ? h("a", { class: "btn sm", href: o.cover.url, download: "" }, icon("down"), "תמונת השער") : null,
      o.post ? h("a", { class: "btn sm", href: o.post.url, target: "_blank" }, "הטקסט") : null)] :
      h("div", { class: "small muted" }, "אחרי ״ייצוא הסרטון״ יופיעו כאן הקבצים להורדה."),

    h("h3", {}, "המשך עריכה בתוכנה אחרת"),
    h("div", { class: "row" },
      h("button", { class: "btn sm", id: "mkexport", disabled: running(), onclick: () => startJob("export") }, icon("up"), o.export ? "הכנה מחדש" : "הכנת חבילה"),
      o.export ? h("a", { class: "btn sm", id: "dlexport", href: o.export.url, download: `${S.project.name}_export.zip` }, icon("down"), "הורדת החבילה") : null,
      stale ? h("span", { class: "chip warn" }, "העריכה השתנתה מאז") : null),
    h("p", { class: "small muted", style: { margin: 0 } }, "בחבילה: ציר זמן ל-Premiere ול-DaVinci (חיתוכים בלבד), כל קטע כקובץ אנכי נפרד, וכתוביות בקובץ SRT. לקאפקאט יש כפתור משלו למעלה: ״לקאפקאט״."),

    h("h3", {}, "ביצועים אחרי הפרסום"),
    h("p", { class: "small muted", style: { margin: 0 } }, "המספרים מאינסטגרם נכנסים בכפתור ״ביצועים״ למעלה, מצילום מסך של התובנות או מקובץ CSV."));
}
function pickCsv(row) {
  S.draft.perf = { ...(S.draft.perf || S.project.performance || {}), ...row.numbers };
  if (row.permalink) S.draft.perf.url = row.permalink;
  S.csv = null;
  S.perfRead = Object.keys(row.numbers);
  renderTop();
  toast("המספרים מולאו. בדקו אותם ולחצו על ״שמירה״.");
}

// ---- the project: the idea behind it, and its versions
function projectTool() {
  const p = S.project;
  const d = S.draft.settings || (S.draft.settings = { title: p.title, brief: p.brief, len: p.target_len || "" });
  const vs = [...p.versions].reverse();
  return h("div", { class: "stack" },
    h("div", { class: "field" }, "שם הריל", h("input", { "data-k": "title", value: d.title, oninput: (e) => (d.title = e.target.value) })),
    h("div", { class: "field" }, "על מה הסרטון", h("textarea", { rows: 5, "data-k": "brief", value: d.brief, oninput: (e) => (d.brief = e.target.value) })),
    h("div", { class: "field" }, "אורך רצוי (שניות)", h("input", { type: "number", min: 5, max: 90, "data-k": "len", value: d.len, placeholder: "לפי שיקול דעתו של Claude", oninput: (e) => (d.len = e.target.value) })),
    h("div", { class: "field" }, "סוג הסרטון", typeSelect(), partsLine(p.video_type)),
    h("div", { class: "row" },
      h("button", { class: "btn sm", onclick: async () => {
        if (await putSettings({ title: d.title, brief: d.brief, target_len: d.len ? +d.len : null }, "נשמר")) { S.draft.settings = null; await refreshMeta(); renderTop(); }
      } }, "שמירה"),
      h("button", { class: "btn sm ghost", disabled: running(), title: "Claude יבנה את הסרטון מחדש לפי הרעיון. העריכה הנוכחית נשמרת בגרסאות.", onclick: () => { if (confirm("לבנות עריכה חדשה מאפס? העריכה הנוכחית תישמר ברשימת הגרסאות.")) startJob("plan"); } }, "עריכה חדשה מאפס")),
    sw("בדיקה אוטומטית של העריכה הראשונה", p.review !== false, async (v) => { if (await putSettings({ review: v })) p.review = v; }),
    h("div", { class: "small muted" }, "Claude צופה בתוצאה ומתקן אותה לפני שהיא מגיעה אליכם."),
    h("h3", {}, "גרסאות"),
    vs.map((v, k) => h("div", { class: "ver" },
      h("span", { class: "id" }, v.id), h("span", { class: "grow one", title: v.label || "" }, v.label || "—"),
      h("span", { class: "small muted" }, new Date(v.mtime * 1000).toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit" })),
      k === 0 ? h("span", { class: "chip ok" }, "נוכחית") : h("button", { class: "btn sm", onclick: async () => {
        try {
          // manual edits that were only autosaved become a version first, so restoring never loses them
          const manual = S.manual;
          await flushSave(manual);
          if (manual) S.manual = false;
          await api("POST", `/api/projects/${enc()}/restore/${v.id}`);
          toast(`הגרסה ${v.id} שוחזרה`); S.hist = []; S.fut = [];
          await openProject(S.project.name);
        } catch (e) { toast(e.message, true); }
      } }, "שחזור"))));
}

// ================================================================== editing core
function snap() { S.hist.push(JSON.stringify(S.plan)); if (S.hist.length > 100) S.hist.shift(); S.fut = []; }
const segSig = (pl) => pl.segments.map((s) => [s.clip_id, s.start, s.end, s.speed, s.transition, s.transition_duration].join(":")).join("|");
const BUSY = "Claude עורך כרגע. עוד רגע…";
function edit(fn, opts = {}) {
  if (claudeBusy()) return toast(BUSY, true);
  if (!opts.noSnap) snap();
  // texts and the cover frame are tied to the picture under them: when the shots change, they follow
  const an = RC.anchors(S.plan), sig = segSig(S.plan);
  fn(S.plan);
  if (segSig(S.plan) !== sig) {
    const gone = RC.reattach(S.plan, an, { dropOrphans: opts.dropOrphans }), lost = an.goneLayers || 0, quiet = an.goneSounds || 0;
    const what = [gone === 1 ? "הטקסט" : gone ? `${gone} טקסטים` : "", lost === 1 ? "השכבה" : lost ? `${lost} שכבות` : "", quiet === 1 ? "הצליל" : quiet ? `${quiet} צלילים` : ""].filter(Boolean);
    const and = (w) => "ו" + (/^\d/.test(w) ? "-" : "") + w;   // "הטקסט, השכבה ו-2 צלילים"
    if (what.length) toast(`${what.length > 1 ? what.slice(0, -1).join(", ") + " " + and(what[what.length - 1]) : what[0]} ${gone + lost + quiet === 1 ? (lost ? "שהייתה מעל הקטע נמחקה" : "שהיה על הקטע נמחק") : "שהיו על הקטע נמחקו"} יחד איתו (⌘Z מחזיר)`);
  }
  afterEdit(opts);
}
function afterEdit(opts = {}) {
  S.manual = true;
  for (const s of S.plan.segments) { s.levels = RC.tidyLevels(s); RC.tidyZooms(s); }  // points of a piece that was trimmed or cut stay inside it
  const total = totalDur(S.plan);
  S.plan.layers = S.plan.layers.filter((L) => RC.fitLayer(L, total));   // nothing lies over the picture after the reel has ended
  RC.tidyMusic(S.plan, total);
  S.plan.sounds = S.plan.sounds.filter((x) => RC.fitSound(RC.tidySound(x, soundLen(x.file)), total));   // nor is anything heard after it
  fixSel();
  scheduleSave();
  syncLive();
  if (opts.tl !== false) renderTimeline();
  if (opts.stage !== false) renderStage();
  if (opts.tools !== false) renderTools();
}
// while Claude is editing, the plan on screen is about to be replaced: changing it now would be lost
function undo() { if (claudeBusy()) return toast(BUSY, true); if (!S.hist.length) return; S.fut.push(JSON.stringify(S.plan)); S.plan = JSON.parse(S.hist.pop()); afterEdit(); }
function redo() { if (claudeBusy()) return toast(BUSY, true); if (!S.fut.length) return; S.hist.push(JSON.stringify(S.plan)); S.plan = JSON.parse(S.fut.pop()); afterEdit(); }

function scheduleSave() { clearTimeout(S.saveT); setSaveState("saving"); S.saveT = setTimeout(() => flushSave(false).catch(() => {}), 700); }
async function flushSave(snapshot) {
  clearTimeout(S.saveT);
  if (!S.plan) return;
  if (!S.manual && !snapshot && S.saving !== "saving") return;
  try {
    const r = await api("PUT", `/api/projects/${enc()}/plan?snapshot=${snapshot ? "true" : "false"}`, S.plan);
    setSaveState("saved");
    setKeys(r);
  } catch (e) { setSaveState("error"); toast(e.message, true); throw e; }
}

// ================================================================== jobs
const SNAPSHOT_BEFORE = ["revise", "render", "plan", "review"];  // manual edits become a version before these
async function startJob(kind, body, onStart) {
  if (S.starting) return false;
  S.starting = true;
  try {
    if (S.plan && kind !== "analyze") {
      const manual = S.manual && SNAPSHOT_BEFORE.includes(kind);
      await flushSave(manual);
      if (manual) S.manual = false;
    }
    if (kind === "revise" || kind === "review") S.preRevise = JSON.stringify(S.plan);
    S.job = await api("POST", `/api/projects/${enc()}/${kind}`, body || {});
    if (onStart) onStart();
    S.showLog = false;
    if (S.plan) { if (S.live && CLAUDE_EDITS.includes(kind)) S.live.pause(); renderTop(); renderTools(); renderTimeline(); renderViewer(); } else renderProject();
    poll();
    return true;
  } catch (e) { toast(e.message, true); return false; }
  finally { S.starting = false; }
}
function doRender(preview) { startJob("render", { preview }); }

function poll() {
  clearInterval(S.pollTimer);
  const name = S.project.name;
  S.pollTimer = setInterval(async () => {
    let j;
    try { j = await api("GET", `/api/projects/${encodeURIComponent(name)}/job`); } catch { return; }
    if (!S.project || S.project.name !== name) return clearInterval(S.pollTimer);
    S.job = j;
    if (j && j.status === "running") {
      const l = $("#joblog"); if (l) { l.textContent = j.logs.join("\n"); l.scrollTop = l.scrollHeight; }
      const line = $("#jobline"); if (line) line.textContent = j.logs[j.logs.length - 1] || "";
      updateMaking();
      return;
    }
    clearInterval(S.pollTimer);
    if (!j) return;
    if (j.status === "error" && S.plan) { toast(j.error || "משהו השתבש", true); }   // before the first edit, the steps show it
    if (["analyze", ...CLAUDE_EDITS].includes(j.kind) || !S.plan) {
      if (j.kind !== "analyze") S.tool = "chat";
      const pre = S.preRevise; S.preRevise = null;
      await openProject(name);
      // after Claude changes the edit, Ctrl+Z goes back to the plan before it
      const last = (S.project.chat || []).slice(-1)[0];
      if (pre && j.status === "done" && last && last.version) { S.hist.push(pre); S.fut = []; renderTimeline(); }
    } else {
      if (j.status === "done") {
        if (j.kind === "render") { S.view = "file"; toast("הסרטון מוכן"); }
        if (j.kind === "preview") S.view = "file";
        if (j.kind === "learn") toast(j.logs.some((l) => l.includes("כבר למדתי")) ? "כבר למדתי מכל זה, אין מה לעדכן" : "״הסגנון שלי״ התעדכן");
        if (j.kind === "hooks") { S.tool = "chat"; toast("הפתיחות מחכות בשיחה עם Claude"); }
        if (j.kind === "export") { S.tool = "post"; toast("החבילה מוכנה להורדה"); }
        if (j.kind === "capcut") { S.capOpen = true; toast("הקבצים לקאפקאט מוכנים"); }
        if (j.kind === "footage") {
          try { S.index = await api("GET", `/api/projects/${encodeURIComponent(name)}/index`); } catch { /* the list stays as it was until the page is opened again */ }
          S.tool = "media";
          toast("החומר החדש נוסף לחומר הגלם. אפשר לקחת ממנו קטעים, או לבקש מ-Claude לשלב אותו.");
        }
      }
      await refreshMeta();
      renderTimeline();
    }
  }, 1000);
}

// ================================================================== stage: the story, or the piece being trimmed
function renderStage() {
  const el = $("#insp");
  if (!el || !S.plan) return;
  const i = S.sel && S.sel.stay ? null : selSeg();   // one piece picked with ⌘ / ⇧ is not opened
  const ly = selLayer(), sn = selSound();
  keepFocus(el, () => fill(el, ...(ly != null ? layerView(ly) : sn != null ? soundView(sn) : i != null ? pieceView(i) : storyView())));
  paintFrames();
}
// what is said in a piece (empty when it is silent or muted)
function spoken(s) {
  if (!s.keep_audio) return "";
  return S.index.clips[s.clip_id].words.filter((w) => w.word && w.start >= s.start - 0.02 && w.end <= s.end + 0.05).map((w) => w.word).join(" ");
}

// The cut at a glance: every piece that made it out of the raw footage, in order. With several pieces
// selected (⌘ / ⇧ + click, here or on the timeline), what can be set on all of them at once comes first.
function storyView() {
  const pl = S.plan, tl = timeline(pl), sel = selIdx(), on = new Set(sel);
  const raw = Object.values(S.index.clips).reduce((a, c) => a + c.duration, 0);
  return [
    sel.length > 1 ? groupView(sel) : [
      h("div", { class: "ihead" }, h("h2", {}, pl.title || "הסרטון"),
        h("span", { class: "chip" }, `${secs(totalDur(pl))} · ${pl.segments.length} קטעים`),
        h("span", { class: "chip", title: "כמה מחומר הגלם נכנס לסרטון" }, `מתוך ${mmss(raw)} של חומר גלם`)),
      pl.concept ? h("p", { class: "concept", title: pl.concept }, pl.concept) : null,
      pl.notes ? h("div", { class: "note" + (S.openNotes ? " open" : ""), title: S.openNotes ? "" : "לחיצה מציגה את ההערה במלואה", onclick: () => { S.openNotes = !S.openNotes; renderStage(); } },
        h("strong", {}, "הערה מ-Claude: "), pl.notes) : null,
      h("div", { class: "small muted", style: { margin: "2px 0 6px" } }, "הקטעים שנבחרו מחומר הגלם, לפי הסדר. לחיצה על קטע פותחת אותו לעריכה.")],
    h("div", { class: "story" }, pl.segments.map((s, i) => {
      const say = spoken(s), img = frameNear(s.clip_id, (s.start + s.end) / 2);
      return h("div", { class: "srow" + (on.has(i) ? " on" : ""), "data-i": i, onclick: (e) => { if (pickSeg(e, i)) return; select({ kind: "seg", i }); setPlayhead(tl[i].start + 0.01); } },
        h("span", { class: "n" }, i + 1),
        img ? h("img", { src: img, loading: "lazy", style: { filter: LOOKS[s.look] ? LOOKS[s.look][1] : "none" } }) : h("span", { class: "noimg" }),
        h("span", { class: "role", style: { color: `var(--${s.role})` } }, ROLES[s.role]),
        h("span", { class: "say one" + (say ? "" : " muted"), title: s.reason || "" }, say ? `״${say}״` : (s.reason || "ללא דיבור")),
        h("span", { class: "dur" }, secs(tl[i].dur)));
    })),
  ];
}

// Several pieces selected: their speed and framing, the tools that work on all of them, and the settings of
// the piece the selection started from, for the rest.
function groupView(idx) {
  const pl = S.plan, tl = timeline(pl), from = S.sel.from ?? idx[0];
  const wide = idx.filter((k) => isWide(pl.segments[k]));
  const link = (tool, ic, label) => h("button", { "data-go": tool, title: `פתיחת הכלי ״${TOOL_TITLE[tool]}״`, onclick: () => openTool(tool) }, icon(ic, 12), label);
  return [
    h("div", { class: "ihead" },
      h("button", { class: "btn icon ghost", title: "ביטול הבחירה (Esc)", onclick: () => select(null) }, icon("back")),
      h("h2", { id: "grouptitle" }, `${idx.length} קטעים נבחרו`),
      h("span", { class: "chip" }, secs(idx.reduce((a, k) => a + tl[k].dur, 0))),
      h("button", { class: "btn icon ghost danger", title: "מחיקת הקטעים שנבחרו (Delete)", onclick: deleteSel }, icon("trash"))),
    h("div", { class: "group" },
      h("div", { class: "field", "data-f": "speed" }, "מהירות", segc(SPEEDS, common(idx, "speed"), (v) => setSegs(idx, "speed", +v))),
      wide.length ? h("div", { class: "field", "data-f": "reframe" }, wide.length < idx.length ? "מסגור (בקטעים הרחבים מ-9:16)" : "מסגור: איזה חלק מהתמונה נשאר בפורמט האנכי",
        segc(REFRAME, common(wide, "reframe"), (v) => setFraming(wide, v))) : null,
      h("div", { class: "field" }, "עוד על הקטעים שנבחרו",
        h("div", { class: "sugg" },
          idx.some((k) => hasSound(pl.segments[k])) ? link("sound", "vol", "סאונד") : null,
          link("look", "look", "צבע וזום"), link("trans", "trans", "מעברים"),
          h("button", { id: "pastefrom", title: `הצבע, הזום, המהירות, המסגור, המעבר ועוצמת הסאונד של קטע ${from + 1} יחולו על שאר הקטעים שנבחרו`,
            onclick: () => pasteOnto({ seg: clone(pl.segments[from]), n: from + 1, wide: isWide(pl.segments[from]) }, idx.filter((k) => k !== from)) },
          icon("copy", 12), `החלת ההגדרות של קטע ${from + 1} על השאר`)))),
    h("div", { class: "small muted", style: { margin: "2px 0 6px" } }, "⌘ או ⇧ בלחיצה על קטע מוסיפים או מוציאים קטעים מהבחירה. Esc מבטל אותה."),
  ];
}
// the framing of several pieces: 'track' only where an item is marked on the footage
function setFraming(idx, v) {
  const t = S.project.targets || {}, ok = v === "track" ? idx.filter((k) => t[S.plan.segments[k].clip_id]) : idx;
  if (!ok.length) return toast("קודם מסמנים את הפריט: פותחים קטע ולוחצים ״סימון פריט למעקב״");
  if (v === "fit") {   // shown whole: no zoom, in the same step
    const zoomed = ok.some((k) => S.plan.segments[k].zoom !== "none");
    edit((p) => ok.forEach((k) => Object.assign(p.segments[k], { reframe: "fit", zoom: "none" })));
    return zoomed && toast("בקטעים שמוצגים במלואם אין זום, ולכן הזום הוסר (⌘Z מחזיר)");
  }
  setSegs(ok, "reframe", v);
  if (ok.length < idx.length) toast(`המעקב הופעל ב-${ok.length} מתוך ${idx.length} הקטעים: רק בהם סומן פריט`);
}
// the settings copied from a piece (c: {seg, n, wide}) put on the pieces `idx`; one step of ⌘Z
function pasteOnto(c, idx) {
  if (claudeBusy()) return toast(BUSY, true);
  const t = S.project.targets || {};
  const how = (pl, k) => ({ srcWide: c.wide, wide: isWide(pl.segments[k]), item: !!t[pl.segments[k].clip_id], sound: hasSound(pl.segments[k]), last: k === pl.segments.length - 1 });
  const dry = clone(S.plan), hit = idx.filter((k) => RC.pasteSettings(c.seg, dry.segments[k], how(dry, k)).length);  // no undo step when nothing changes
  if (!hit.length) return toast(`לקטעים שנבחרו כבר יש את ההגדרות של קטע ${c.n}`);
  edit((p) => hit.forEach((k) => RC.pasteSettings(c.seg, p.segments[k], how(p, k))));
  toast(`ההגדרות של קטע ${c.n} הוחלו על ${hit.length === 1 ? "קטע אחד" : hit.length + " קטעים"} (⌘Z מבטל)`);
}
function copySel() {
  const i = selSeg();
  if (i == null) return toast(selIdx().length ? "כדי להעתיק הגדרות, בוחרים קטע אחד" : "בוחרים קטע, ואז ⌘C מעתיק את ההגדרות שלו");
  S.copied = { seg: clone(S.plan.segments[i]), n: i + 1, wide: isWide(S.plan.segments[i]) };
  toast(`ההגדרות של קטע ${i + 1} הועתקו. בוחרים קטעים אחרים ולוחצים ⌘V.`);
}
function pasteSel() {
  const idx = selIdx();
  if (!S.copied) return toast("עוד לא הועתקו הגדרות: בוחרים קטע ולוחצים ⌘C");
  if (!idx.length) return toast("בוחרים את הקטעים שיקבלו את ההגדרות, ואז ⌘V");
  pasteOnto(S.copied, idx);
}

// ---- item tracking: the creator marks an item on the source clip; the 9:16 crop and a zoom follow it
async function setTarget(i, box) {
  const cid = S.plan.segments[i].clip_id;
  try {
    const r = await api("PUT", `/api/projects/${enc()}/targets/${cid}`, box);
    (S.project.targets ||= {})[cid] = r.target;
    S.trk = null;
    setKeys(r);
    if (S.plan.segments[i].reframe !== "track") edit((p) => (p.segments[i].reframe = "track"));
    else { renderStage(); syncLive(); }
    const c = S.index.clips[cid], wide = c.display_w / c.display_h > 9 / 16 + 0.01;
    toast(wide ? "הפריט סומן. המסגור יעקוב אחריו, וגם זום בקטע." : "הפריט סומן. זום בקטע הזה יעקוב אחריו.");
  } catch (e) { toast(e.message, true); }
}
async function clearTarget(cid) {
  try {
    const r = await api("DELETE", `/api/projects/${enc()}/targets/${cid}`);
    delete S.project.targets[cid];
    S.trk = null;
    setKeys(r);
    if (S.plan.segments.some((x) => x.clip_id === cid && x.reframe === "track")) edit((p) => p.segments.forEach((x) => { if (x.clip_id === cid && x.reframe === "track") x.reframe = "auto"; }));
    else { renderStage(); syncLive(); }
  } catch (e) { toast(e.message, true); }
}
// where the item is during piece i: null while the server is still working on it
function trackFor(i) {
  const s = S.plan.segments[i], t = S.project.targets[s.clip_id];
  const key = [S.project.name, s.clip_id, s.start, s.end, t.t, t.x, t.y, t.w, t.h].join(":");
  if (S.trk && S.trk.key === key) return S.trk.data;
  const mine = (S.trk = { key, data: null });
  const done = (d) => { if (S.trk !== mine) return; mine.data = d; if (selSeg() === i) renderStage(); };
  api("GET", `/api/projects/${enc()}/track/${s.clip_id}?start=${s.start}&end=${s.end}`).then(done).catch((e) => done({ found: 0, points: [], error: e.message }));
  return null;
}

// The source player lives on across redraws (so it keeps its place while values around it change),
// and is replaced only when a piece of another file is opened.
const sourcePlayer = (i) => playerFor(S.plan.segments[i], i);
// s: a piece, or a layer over the picture (id tells them apart)
function playerFor(s, i) {
  const clip = S.index.clips[s.clip_id];
  if (!S.src || S.src.cid !== s.clip_id) {
    const light = S.liveSrc && S.liveSrc.clips[s.clip_id] && S.liveSrc.clips[s.clip_id].src;
    const video = h("video", { src: light || clip.src, preload: "metadata", controls: true, playsinline: true });
    const P = (S.src = { cid: s.clip_id, video, at: null, stopAt: null, shown: null, follow: () => {} });
    video.addEventListener("loadedmetadata", () => { if (P.at != null) { video.currentTime = P.at; P.at = null; } });
    video.addEventListener("timeupdate", () => { if (P.stopAt != null && video.currentTime >= P.stopAt) { video.pause(); P.stopAt = null; } P.follow(); });
    video.addEventListener("seeked", () => P.follow());
    video.addEventListener("play", () => { if (S.live) S.live.pause(); const tick = () => { if (video.paused || !video.isConnected) return; P.follow(); requestAnimationFrame(tick); }; tick(); });
  }
  const P = S.src, key = `${i}:${s.start}`;
  if (P.shown !== key) {  // another piece, or a new in-point: show the frame it starts on
    P.shown = key; P.stopAt = null;
    if (P.video.readyState >= 1) { P.video.pause(); P.video.currentTime = s.start; } else P.at = s.start;
  }
  P.video.controls = true;
  P.video.muted = !s.keep_audio;
  P.video.volume = clamp(s.volume, 0, 1);
  return P;
}

function pieceView(i) {
  const pl = S.plan, s = pl.segments[i], clip = S.index.clips[s.clip_id];
  const set = (k, v, opts) => edit((p) => (p.segments[i][k] = v), opts);
  const ratio = (9 / 16) / (clip.display_w / clip.display_h), side = ratio < 0.99;  // side: the sides get cropped
  const whole = isWhole(s);   // the picture shown whole: nothing is cropped, zoomed or followed
  const target = (S.project.targets || {})[s.clip_id];
  const P = sourcePlayer(i), video = P.video, M = RCLive.math;
  const zoomOn = s.zoom !== "none";
  const tracked = s.reframe === "track" && !!target;   // the piece follows the marked item: with its 9:16 window (a wide picture) and with its zoom
  const following = tracked && (side || zoomOn);
  const trk = following ? trackFor(i) : null;
  const cropLeft = (fx) => `${clamp(fx - ratio / 2, 0, 1 - ratio) * 100}%`;
  const crop = side && !whole ? h("div", { class: "cropbox" + (["auto", "track"].includes(s.reframe) ? " auto" : ""),
    style: { left: cropLeft({ left: 0.3, right: 0.7 }[s.reframe] ?? 0.5), width: `${ratio * 100}%` } }) : null;
  const tbox = target ? h("div", { class: "tbox", hidden: true, style: { left: `${target.x * 100}%`, top: `${target.y * 100}%`, width: `${target.w * 100}%`, height: `${target.h * 100}%` } }) : null;
  // the 9:16 window at the moment the source player shows, as parts of the picture
  const baseNow = () => {
    const b = M.cropWindow(clip.display_w, clip.display_h, s.reframe);
    if (side && tracked && trk && trk.points.length) b.x = clamp(interp(trk.points, video.currentTime) - b.w / 2, 0, 1 - b.w);
    return b;
  };
  // the zoom frame: the part of the picture that fills the screen when the zoom is all the way in
  const zbox = zoomOn ? h("div", { class: "zoombox" + (tracked ? " auto" : ""), id: "zoombox", title: tracked ? "הזום עוקב אחרי הפריט המסומן" : "גוררים כדי לבחור במה הזום מתמקד" },
    h("span", {}, pct(s.zoom_amount))) : null;
  const placeZoom = () => {
    const seg = S.plan.segments[i];
    if (!zbox || !seg) return;   // the piece can be gone while its player still reports (a seek that ends after a delete)
    const b = baseNow();
    const item = tracked && trk && trk.points.length ? { x: interp(trk.points, video.currentTime), y: interp(trk.points, video.currentTime, 2) } : null;
    const r = M.zoomRect(b, M.zoomFocus(seg, b, item), seg.zoom_amount, seg.zoom_amount);
    Object.assign(zbox.style, { left: `${r.x * 100}%`, top: `${r.y * 100}%`, width: `${r.w * 100}%`, height: `${r.h * 100}%` });
  };
  P.follow = () => {  // the frames move with the tracked item while the source plays
    if (tbox) tbox.hidden = Math.abs(video.currentTime - target.t) > 0.12;
    if (crop && trk && trk.points.length) crop.style.left = cropLeft(interp(trk.points, video.currentTime));
    placeZoom();
  };
  P.follow();
  const layer = h("div", { class: "marklayer", hidden: true });
  const srcBox = h("div", { class: "src" }, video, crop, zbox, tbox, layer);
  if (zbox && !tracked) zbox.addEventListener("pointerdown", (e) => {  // dragging the frame chooses what the zoom closes in on
    if (e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    if (claudeBusy()) return toast(BUSY, true);
    const seg = S.plan.segments[i], rc = srcBox.getBoundingClientRect(), b = baseNow(), x0 = e.clientX, y0 = e.clientY;
    const lim = 1 / (2 * seg.zoom_amount);  // how near the edge of the 9:16 window the frame's centre can get
    const c0 = { x: clamp(seg.zoom_x, lim, 1 - lim), y: clamp(seg.zoom_y, lim, 1 - lim) };
    let moved = false;
    const onMove = (ev) => {
      if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 3) return;
      if (!moved) { snap(); moved = true; zbox.classList.add("drag"); }
      const to = (c, d) => {
        const v = clamp(c + d, lim, 1 - lim);
        if (v <= lim + 1e-6) return 0;          // against the edge: it stays there when the zoom gets stronger
        if (v >= 1 - lim - 1e-6) return 1;
        return !ev.altKey && Math.abs(v - 0.5) < 0.025 ? 0.5 : Math.round(v * 1000) / 1000;   // the middle holds on a little; Alt = free
      };
      seg.zoom_x = to(c0.x, (ev.clientX - x0) / (rc.width * b.w));
      seg.zoom_y = to(c0.y, (ev.clientY - y0) / (rc.height * b.h));
      placeZoom(); syncLive();
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
      zbox.classList.remove("drag");
      if (moved) afterEdit({ tl: false });
    };
    window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
  });
  layer.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    const rc = layer.getBoundingClientRect(), x0 = e.clientX - rc.left, y0 = e.clientY - rc.top;
    const box = h("div", { class: "tbox new" });
    layer.append(box);
    const upd = (ev) => {
      const x1 = clamp(ev.clientX - rc.left, 0, rc.width), y1 = clamp(ev.clientY - rc.top, 0, rc.height);
      const r = [Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0)];
      Object.assign(box.style, { left: r[0] + "px", top: r[1] + "px", width: r[2] + "px", height: r[3] + "px" });
      return r;
    };
    const up = (ev) => {
      window.removeEventListener("pointermove", upd); window.removeEventListener("pointerup", up);
      const [x, y, w, hh] = upd(ev);
      layer.hidden = true; srcBox.classList.remove("marking"); video.controls = true; box.remove();
      if (w < 8 || hh < 8) return toast("המלבן קטן מדי. נסו שוב.");
      setTarget(i, { t: video.currentTime, x: x / rc.width, y: y / rc.height, w: w / rc.width, h: hh / rc.height });
    };
    window.addEventListener("pointermove", upd); window.addEventListener("pointerup", up);
  });
  const startMark = () => { video.pause(); video.controls = false; layer.hidden = false; srcBox.classList.add("marking"); toast("עצרו על פריים שבו הפריט נראה היטב, וגררו סביבו מלבן"); };
  const found = trk ? Math.round(trk.found * 100) : 0;
  const act = (label, fn, id) => h("a", { href: "#", id, onclick: (e) => { e.preventDefault(); fn(); } }, label);
  const letGo = side ? null : [" ", act("לא לעקוב בקטע הזה", () => set("reframe", "auto"), "untrack")];  // a wide picture has the framing buttons for that
  const trackNote = following ? h("div", { class: "small " + (trk && found < 60 ? "warnt" : "muted"), id: "tracknote" },
    !trk ? "מחשב את המעקב…" : trk.error ? `המעקב לא הצליח: ${trk.error}` :
      found < 60 ? `הפריט זוהה רק ב-${found}% מהקטע. כדאי לסמן אותו שוב, במלבן הדוק, בפריים מתוך הקטע הזה.` :
        `${!side ? "הזום עוקב" : zoomOn ? "המסגור והזום עוקבים" : "המסגור עוקב"} אחרי הפריט (זוהה ב-${found}% מהקטע). נגנו את הקטע כדי לראות.`, letGo) :
    tracked ? h("div", { class: "small muted", id: "tracknote" }, "הפריט מסומן. התמונה תעקוב אחריו כשיהיה בקטע זום: ", act("לכלי ״מראה״", () => openTool("look")), ".", letGo) :
      target ? h("div", { class: "small muted", id: "tracknote" }, "בקובץ הזה כבר סומן פריט. ", act("לעקוב אחריו גם בקטע הזה", () => set("reframe", "track"), "retrack")) : null;
  const num = (k, step, min, max) => h("input", { type: "number", step, min, max, value: Number(s[k]).toFixed(2), onchange: (e) => set(k, clamp(parseFloat(e.target.value) || 0, min, max)) });
  const words = clip.words.filter((w) => w.end > s.start - 2 && w.start < s.end + 2 && w.word);
  const inSeg = (w) => w.start >= s.start - 0.02 && w.end <= s.end + 0.05;
  const last = i === pl.segments.length - 1;
  const link = (id, tool, ic, label) => h("button", { "data-go": id, title: `פתיחת הכלי ״${TOOL_TITLE[tool]}״`, onclick: () => openTool(tool) }, icon(ic, 12), label);
  return [
    h("div", { class: "ihead" },
      h("button", { class: "btn icon ghost", title: "חזרה לכל הקטעים (Esc)", onclick: () => select(null) }, icon("back")),
      h("h2", {}, `קטע ${i + 1}`),
      h("span", { class: "chip one", title: clip.file }, `${clip.file} · ${secs(outDur(s))}`),
      h("button", { class: "btn icon ghost", title: "שכפול הקטע (D)", onclick: duplicateSel }, icon("copy")),
      h("button", { class: "btn icon ghost danger", title: "מחיקת הקטע (Delete)", onclick: deleteSel }, icon("trash"))),
    s.reason ? h("div", { class: "why", title: s.reason }, s.reason) : null,
    h("div", { class: "piece" },
      h("div", { class: "stack" }, h("div", { class: "srcwrap" }, srcBox),
        clip.photo ? h("div", { class: "small muted", id: "photonote" }, "זו תמונה: היא עומדת במקום, והזום נותן לה תנועה איטית. את סוג התנועה ואת העוצמה שלה קובעים ",
          act("בכלי ״מראה״", () => openTool("look")), ".") : h("div", { class: "row" },
          h("button", { class: "btn sm", onclick: () => { video.currentTime = s.start; P.stopAt = s.end; video.play(); } }, icon("play", 12), "ניגון הקטע"),
          h("button", { class: "btn sm", title: "הקטע יתחיל במקום שבו הנגן עומד", onclick: () => set("start", Math.min(r2(video.currentTime), s.end - 0.1)) }, "התחלה כאן"),
          h("button", { class: "btn sm", title: "הקטע יסתיים במקום שבו הנגן עומד", onclick: () => set("end", Math.max(r2(video.currentTime), s.start + 0.1)) }, "סיום כאן")),
        whole ? h("div", { class: "small muted", id: "wholenote" }, "הקטע מוצג במלואו, ומעליו ומתחתיו אותה תמונה מטושטשת. לכן אין בו זום ואין מעקב אחרי פריט.") : h("div", { class: "row" },
          h("button", { class: "btn sm", id: "marktarget", title: side ? "מסמנים מלבן סביב פריט (מוצר, כדור, אדם…). המסגור האנכי עוקב אחריו, וגם זום בקטע" : "מסמנים מלבן סביב פריט (מוצר, כדור, אדם…), וזום בקטע עוקב אחריו",
            onclick: startMark }, icon("target", 12), target ? "סימון מחדש" : "סימון פריט למעקב"),
          target ? h("button", { class: "btn sm ghost", title: "מעבר לפריים שבו סומן הפריט", onclick: () => { video.pause(); video.currentTime = target.t; } }, `סומן בשנייה ${fmt(target.t)}`) : null,
          target ? h("button", { class: "btn sm ghost danger", title: "הפסקת המעקב בקובץ הזה", onclick: () => clearTarget(s.clip_id) }, "ביטול המעקב") : null),
        whole ? null : trackNote),
      h("div", { class: "stack" },
        // a photo has no beginning, end or pace: only how long it stays on screen
        clip.photo ? h("div", { class: "field", id: "photolen" }, `כמה זמן התמונה על המסך, בשניות (עד ${Math.round(clip.duration)})`,
          h("input", { type: "number", step: 0.1, min: 0.3, max: clip.duration, value: outDur(s).toFixed(1), onchange: (e) => edit((p) => {
            const q = p.segments[i], len = clamp(parseFloat(e.target.value) || PHOTO_LEN, 0.3, clip.duration);
            q.speed = 1; q.start = r2(Math.min(q.start, clip.duration - len)); q.end = r2(q.start + len);
          }) })) : [
          h("div", { class: "grid2" },
            h("div", { class: "field" }, "מתחיל בשנייה", num("start", 0.05, 0, clip.duration)),
            h("div", { class: "field" }, "מסתיים בשנייה", num("end", 0.05, 0, clip.duration))),
          h("div", { class: "field", "data-f": "speed" }, "מהירות", segc(SPEEDS, s.speed, (v) => set("speed", +v)))],
        side ? h("div", { class: "field", "data-f": "reframe" }, "מסגור: איזה חלק מהתמונה נשאר בפורמט האנכי",
          segc(REFRAME, s.reframe, (v) => {
            if (v === "track" && !target) return toast("קודם מסמנים את הפריט: ״סימון פריט למעקב״, מתחת לסרטון");
            if (v === "fit" && zoomOn) { edit((p) => Object.assign(p.segments[i], { reframe: "fit", zoom: "none" })); return toast(NO_ZOOM); }   // one step of ⌘Z
            set("reframe", v);
          })) : null,
        h("div", { class: "field", "data-f": "role" }, "התפקיד בסיפור", segc(ROLES, s.role, (v) => set("role", v))),
        words.length ? h("div", { class: "field" }, "מה נאמר (לחיצה על מילה: שם הקטע מתחיל · לחיצה עם Shift: שם הוא מסתיים)",
          h("div", { class: "words" }, words.map((w) => h("span", { class: RC.isFiller(w.word) ? "filler" : "", style: inSeg(w) ? {} : { opacity: 0.4 }, title: `${fmt(w.start)}–${fmt(w.end)}`,
            onclick: (e) => e.shiftKey ? set("end", r2(w.end + 0.08)) : set("start", Math.max(0, r2(w.start - 0.05))) }, w.word)))) : null,
        h("div", { class: "field" }, "עוד על הקטע הזה",
          h("div", { class: "sugg" },
            hasSound(s) ? link("sound", "sound", s.keep_audio ? "vol" : "mute", s.keep_audio ? `סאונד ${pct(s.volume)}` : "סאונד מושתק") : null,
            link("look", "look", "look", `צבע: ${LOOKS[s.look][0]} · זום: ${ZOOM_NAMES[s.zoom]}${zoomOn ? " " + pct(s.zoom_amount) : ""}`),
            last ? null : link("trans", "trans", "trans", `מעבר: ${TRANS[s.transition][1]}`),
            s.keep_audio && spoken(s) ? link("captions", "captions", "cc", "תיקון מילים בכתוביות") : null)))),
  ];
}

// ================================================================== timeline
function frameNear(cid, t) {
  const c = S.index && S.index.clips[cid];
  if (!c || !c.frames.length) return null;
  let best = c.frames[0];
  for (const f of c.frames) if (Math.abs(f.t - t) < Math.abs(best.t - t)) best = f;
  return best.url;
}
function thumbAspect(cid) { const c = S.index.clips[cid]; return c ? Math.min(1.78, c.display_w / c.display_h) : 0.56; }
const LANE0 = { text: 28, video: 58, sound: 60, cc: 20, music: 32 }, TL_H = 284;  // lane heights, px, in a timeline of the standard height
let LANES = { ...LANE0 };
/* The lane of what is over the picture is there only when something is. Layers that are on screen together
   sit in rows, one above the other: {row: the row of every layer, n: how many rows}. */
const OVER_ROW = 24;
function layerRows(pl) {
  const ends = [], row = [];
  pl.layers.map((L, i) => i).sort((a, b) => pl.layers[a].at - pl.layers[b].at).forEach((i) => {
    const L = pl.layers[i];
    let r = ends.findIndex((t) => t <= L.at + 1e-6);
    if (r < 0) r = Math.min(ends.length, 3);
    ends[r] = Math.max(ends[r] || 0, L.at + RC.layerDur(L)); row[i] = r;
  });
  return { row, n: ends.length };
}
const overH = () => (S.plan && S.plan.layers && S.plan.layers.length ? layerRows(S.plan).n * OVER_ROW + 6 : 0);
/* The same for the lane of effects and voice-over: there only when the edit has a sound, with the sounds
   that are heard together in rows. */
const SND_ROW = 22;
function soundRows(pl) {
  const ends = [], row = [];
  pl.sounds.map((x, i) => i).sort((a, b) => pl.sounds[a].at - pl.sounds[b].at).forEach((i) => {
    const x = pl.sounds[i];
    let r = ends.findIndex((t) => t <= x.at + 1e-6);
    if (r < 0) r = Math.min(ends.length, 3);
    ends[r] = Math.max(ends[r] || 0, x.at + RC.soundDur(x)); row[i] = r;
  });
  return { row, n: ends.length };
}
const sndH = () => (S.plan && S.plan.sounds && S.plan.sounds.length ? soundRows(S.plan).n * SND_ROW + 6 : 0);
// and the lane of the zoom: there only when a piece has zoom points
const ZOOM_LANE = 42;
const zoomH = () => (S.plan && S.plan.segments.some((s) => s.zoom === "keys") ? ZOOM_LANE : 0);
const tlBase = () => TL_H + overH() + sndH() + zoomH();   // the standard height of the timeline
// a taller timeline gives its extra height to the lanes where precise work happens: sound first, then picture and music
function sizeLanes(el) {
  const extra = Math.max(0, (el.clientHeight || tlBase()) - tlBase()), v = Math.round(extra * 0.32), m = Math.round(extra * 0.2);
  LANES = { ...LANE0, over: overH(), snd: sndH(), zoom: zoomH(), video: LANE0.video + v, music: LANE0.music + m, sound: LANE0.sound + extra - v - m };
}
// where the level line sits inside a lane block of height H: 0 at the bottom, `max` at the top
const laneH = (k) => LANES[k] - 9;  // a block inside a lane: 4px above and below, and the lane's own border
const levelY = (v, max, H) => 1 + (H - 3) * (1 - clamp(v / max, 0, 1));
const levelStep = (H) => (H > 110 ? 0.01 : H > 60 ? 0.02 : 0.05);  // a taller lane gives finer steps
const SVGNS = "http://www.w3.org/2000/svg";
// the level line of a piece: straight lines through `pts` ([x, y] in the block's own pixels)
function levelLine(pts, w, hgt) {
  const svg = document.createElementNS(SVGNS, "svg"), ln = document.createElementNS(SVGNS, "polyline");
  svg.setAttribute("class", "lvls"); svg.setAttribute("width", w); svg.setAttribute("height", hgt);
  ln.setAttribute("points", pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" "));
  svg.append(ln);
  return svg;
}

// The toolbar is drawn once per render; the tracks below it are redrawn on their own (drawTracks),
// so dragging the zoom slider or a clip edge never replaces the control under the pointer.
function renderTimeline() {
  const el = $("#tl");
  if (!el || !S.plan) return;
  applyLayout();   // the lane of what is over the picture comes and goes with it
  sizeLanes(el);
  const pl = S.plan, total = totalDur(pl);
  const sc0 = $(".tlscroll", el);
  const keepScroll = sc0 ? sc0.scrollLeft : 0;
  if (!S.pps) S.pps = clamp(Math.max(300, (el.clientWidth || 900) - 160) / Math.max(total, 1), 12, 220);
  const lb = (ic, label, attrs) => h("button", { class: "btn sm ghost", ...attrs }, icon(ic, 14), label);
  const bar = h("div", { class: "tlbar" },
    h("button", { class: "btn icon ghost", id: "playbtn", title: "ניגון ועצירה (רווח)", onclick: togglePlay }, icon(S.live && S.live.playing ? "pause" : "play")),
    h("span", { class: "time", id: "tltime" }, `${tc(S.playhead)} / ${tc(total)}`),
    h("span", { class: "sep" }),
    lb("cut", "חיתוך", { id: "cmd-split", title: "חיתוך הקטע במקום הסמן (S)", onclick: splitAtPlayhead }),
    lb("copy", "שכפול", { id: "cmd-dup", title: "שכפול הקטע, הטקסט, השכבה או הצליל שנבחרו (D)", disabled: !S.sel || S.sel.kind === "segs", onclick: duplicateSel }),
    lb("trash", "מחיקה", { id: "cmd-del", title: "מחיקת הקטע, הטקסט, השכבה או הצליל שנבחרו (Delete)", disabled: !S.sel, onclick: deleteSel }),
    h("span", { class: "sep" }),
    h("button", { class: "btn icon ghost", title: "ביטול הפעולה האחרונה (⌘Z)", disabled: !S.hist.length, onclick: undo }, icon("undo")),
    h("button", { class: "btn icon ghost", title: "ביצוע שוב (⇧⌘Z)", disabled: !S.fut.length, onclick: redo }, icon("redo")),
    h("span", { class: "sep" }),
    lb("wand", "קיצור הפסקות", { id: "cmd-tighten", title: "מקצר שתיקות ארוכות ומוריד ״אה״ ו״אממ״: בקטעים שנבחרו, או בכל הסרטון כשלא נבחר קטע", onclick: tightenCmd }),
    h("div", { class: "grow" }),
    h("button", { class: "btn icon ghost", title: "הקטנת ציר הזמן", onclick: () => zoomBy(1 / 1.3) }, icon("zout")),
    h("input", { type: "range", id: "zoomr", min: 8, max: 260, value: S.pps, style: { width: "110px" }, oninput: (e) => { S.pps = +e.target.value; drawTracks(); } }),
    h("button", { class: "btn icon ghost", title: "הגדלת ציר הזמן", onclick: () => zoomBy(1.3) }, icon("zin")),
    h("button", { class: "btn sm ghost", id: "cmd-fit", title: "כל הסרטון ברוחב המסך", onclick: () => { S.pps = null; renderTimeline(); } }, "התאמה לרוחב"),
    h("button", { class: "btn icon ghost" + (tallTimeline() ? " on" : ""), id: "cmd-tall", title: tallTimeline() ? "ציר זמן בגובה הרגיל" : "ציר זמן גבוה, לעבודה מדויקת (אפשר גם לגרור את הגבול העליון שלו)", onclick: toggleTallTimeline }, icon("tall")),
    h("button", { class: "btn icon ghost" + (S.showKeys ? " on" : ""), title: "קיצורי מקלדת", onclick: () => { S.showKeys = !S.showKeys; renderTimeline(); } }, icon("help")));

  // lane headers: a name (it opens the lane's tool) and, where it makes sense, an on/off button
  const head = (lane, ic, label, tool, btn) => h("div", { class: "th", style: { height: LANES[lane] + "px" } },
    h("span", { class: "nm" + (tool ? " link" : ""), title: tool ? `פתיחת הכלי ״${TOOL_TITLE[tool]}״` : null, onclick: tool ? () => openTool(tool) : null }, icon(ic, 13), label), btn);
  const tog = (id, on, tOn, tOff, fn) => h("button", { class: "thb" + (on ? "" : " off"), id, title: on ? tOn : tOff, onclick: fn }, icon(id === "tog-cc" ? (on ? "eye" : "eyeoff") : on ? "vol" : "mute", 13));
  const withSound = pl.segments.filter(hasSound), anyOn = withSound.some((s) => s.keep_audio);
  const heads = h("div", { class: "tlheads" },
    head("text", "text", "טקסטים", "text", h("button", { class: "thb", title: "הוספת טקסט במקום הסמן", onclick: addText }, icon("plus", 13))),
    pl.layers.length ? head("over", "layers", "מעל התמונה", "media") : null,
    head("video", "video", "וידאו", "media"),
    zoomH() ? head("zoom", "zin", "זום", "look") : null,
    head("sound", "wave", "סאונד", "sound", withSound.length ? tog("tog-sound", anyOn, "השתקת הסאונד של כל הקטעים", "החזרת הסאונד לכל הקטעים",
      () => edit((p) => p.segments.forEach((s) => { if (hasSound(s)) s.keep_audio = !anyOn; }))) : null),
    pl.sounds.length ? head("snd", "mic", "צלילים", "sound") : null,
    head("cc", "cc", "כתוביות", "captions", tog("tog-cc", pl.captions, "הסתרת הכתוביות", "הצגת כתוביות", () => edit((p) => (p.captions = !p.captions)))),
    head("music", "music", "מוזיקה", "sound", S.project.music ? tog("tog-music", useMusic(), "השתקת המוזיקה", "השמעת המוזיקה",
      async () => { const v = !useMusic(); if (await putSettings({ use_music: v })) { S.project.use_music = v; renderTimeline(); renderTools(); syncLive(); } }) : null));
  fill(el, bar, h("div", { class: "tlbody" }, heads, h("div", { class: "tlscroll", id: "tlscroll" })),
    S.showKeys ? h("div", { class: "keys" }, KEYS.map(([k, d]) => h("div", {}, h("kbd", {}, k), h("span", {}, d)))) : null,
    claudeBusy() ? h("div", { class: "tlbusy" }, "Claude עורך…") : null);
  const sc = $("#tlscroll");
  sc.addEventListener("wheel", (e) => { if (e.ctrlKey || e.metaKey) { e.preventDefault(); zoomBy(e.deltaY < 0 ? 1.15 : 1 / 1.15); } }, { passive: false });
  drawTracks();
  sc.scrollLeft = keepScroll;
}

// a small bar graph of loudness; amp(x) = 0..1 for pixel column x
function drawWave(cv, w, hgt, amp, color) {
  const dpr = w > 6000 ? 1 : Math.min(2, window.devicePixelRatio || 1);
  cv.width = Math.round(w * dpr); cv.height = Math.round(hgt * dpr);
  cv.style.width = w + "px"; cv.style.height = hgt + "px";
  const g = cv.getContext("2d");
  g.scale(dpr, dpr);
  g.fillStyle = color;
  for (let x = 0; x < w; x++) { const bh = Math.max(1, Math.min(1, amp(x)) * hgt); g.fillRect(x, (hgt - bh) / 2, 1, bh); }
  return g;
}
function peakAt(pk, t0, t1) {
  let m = 0;
  for (let k = Math.max(0, Math.floor(t0 * pk.per_sec)), e = Math.min(pk.peaks.length, Math.max(k + 1, Math.ceil(t1 * pk.per_sec))); k < e; k++) if (pk.peaks[k] > m) m = pk.peaks[k];
  return m / 255;
}

function drawTracks() {
  const sc = $("#tlscroll");
  if (!sc || !S.plan) return;
  const pl = S.plan, tl = timeline(pl), total = totalDur(pl);
  const pps = S.pps, X = (t) => 12 + t * pps;
  const width = X(total) + 200;
  const picked = new Set(selIdx());

  // ruler
  const step = [0.5, 1, 2, 5, 10, 15, 30].find((x) => x * pps >= 56) || 60;
  const ruler = h("div", { class: "ruler" });
  for (let t = 0; t <= total + step; t += step) ruler.append(h("i", { style: { left: X(t) + "px" } }), h("span", { style: { left: X(t) + "px" } }, t >= 60 ? tc(t).slice(0, 5) : `${+t.toFixed(1)}s`));
  ruler.addEventListener("pointerdown", (e) => scrubStart(e, ruler));

  // texts
  const ttrack = h("div", { class: "track h-text", style: { height: LANES.text + "px" } });
  if (!pl.overlays.length) ttrack.append(h("span", { class: "addhint", onclick: addText }, "+ טקסט"));
  pl.overlays.forEach((o, i) => {
    const el2 = h("div", { class: "tov" + (S.sel && S.sel.kind === "ov" && S.sel.i === i ? " sel" : ""), title: o.text,
      style: { left: X(o.start) + "px", width: Math.max(14, (o.end - o.start) * pps) + "px" } },
      h("div", { class: "hdl l" }), h("div", { class: "hdl r" }), o.text);
    el2.addEventListener("pointerdown", (e) => ovPointer(e, i));
    ttrack.append(el2);
  });

  // what is over the picture: footage and images, each on its moment
  let otrack = null;
  if (pl.layers.length) {
    const rows = layerRows(pl);
    otrack = h("div", { class: "track h-over", style: { height: LANES.over + "px" } });
    pl.layers.forEach((L, i) => {
      const dur = RC.layerDur(L), thumb = L.kind === "image" ? ((S.project.images || {})[L.image] || {}).url : frameNear(L.clip_id, (L.start + L.end) / 2);
      const b = h("div", { class: "tly" + (S.sel && S.sel.kind === "ly" && S.sel.i === i ? " sel" : "") + (L.kind === "image" ? " img" : ""), "data-i": i,
        title: `${layerName(L)} · ${secs(dur)} · ${isWindow(L) ? "בחלון" : "על כל המסך"}`,
        style: { left: X(L.at) + "px", width: Math.max(10, dur * pps) + "px", top: 3 + rows.row[i] * OVER_ROW + "px", height: OVER_ROW - 3 + "px" } },
        thumb ? h("img", { src: thumb, draggable: "false" }) : null, h("span", {}, layerName(L)),
        h("div", { class: "hdl l", title: "גרירה מקצרת או מאריכה את השכבה" }), h("div", { class: "hdl r", title: "גרירה מקצרת או מאריכה את השכבה" }));
      b.addEventListener("pointerdown", (e) => lyPointer(e, i));
      otrack.append(b);
    });
  }

  // picture
  const vtrack = h("div", { class: "track h-video", style: { height: LANES.video + "px" } });
  pl.segments.forEach((s, i) => {
    const { start, dur } = tl[i];
    const w = Math.max(6, dur * pps);
    const strip = h("div", { class: "strip" });
    const tw = Math.max(20, (LANES.video - 8) * thumbAspect(s.clip_id));
    const n = Math.max(1, Math.min(40, Math.ceil(w / tw)));
    for (let k = 0; k < n; k++) { const url = frameNear(s.clip_id, s.start + (s.end - s.start) * (k + 0.5) / n); if (url) strip.append(h("img", { src: url, style: { width: tw + "px", filter: LOOKS[s.look] ? LOOKS[s.look][1] : "none" }, draggable: "false" })); }
    const fx = [s.reframe === "track" ? "◎" : "", s.zoom !== "none" ? "⤢" : "", s.speed !== 1 ? `${s.speed}×` : ""].filter(Boolean).join(" ");
    const c = h("div", { class: "tclip" + (picked.has(i) ? " sel" : ""), "data-i": i,
      style: { left: X(start) + "px", width: w + "px", zIndex: i + 1 } },
      strip, h("div", { class: "bar", style: { background: `var(--${s.role})` } }),
      h("div", { class: "lbl" }, h("span", {}, i + 1), w > 60 ? h("span", {}, `${fmt(dur)}s`) : null, w > 90 && fx ? h("span", { class: "fx" }, fx) : null),
      h("div", { class: "hdl l", title: "גרירה מקצרת או מאריכה את הקטע" }), h("div", { class: "hdl r", title: "גרירה מקצרת או מאריכה את הקטע" }));
    c.addEventListener("pointerdown", (e) => clipPointer(e, i));
    vtrack.append(c);
    if (i < pl.segments.length - 1) {
      const td = transAt(pl, i), x = X(tl[i + 1].start + td / 2);
      const has = s.transition !== "cut";
      vtrack.append(h("div", { class: "trb" + (has ? " has" : "") + (S.tool === "trans" && picked.has(i) && !S.allScope ? " sel" : ""),
        style: { left: x + "px" }, title: has ? `מעבר: ${TRANS[s.transition][1]}` : "הוספת מעבר",
        onpointerdown: (e) => e.stopPropagation(),
        onclick: (e) => pickSeg(e, i, "trans") || select({ kind: "seg", i }, "trans") }, has ? TRANS[s.transition][0] : "+"));
    }
  });

  // the zoom along the pieces, when one of them has zoom points: its line, and the points to drag
  let ztrack = null;
  if (LANES.zoom) {
    const ZH = laneH("zoom"), top = S.ztop || zoomTop(pl), zy = (v) => levelY(Math.log(Math.max(1, v)), Math.log(top), ZH) + 1;
    ztrack = h("div", { class: "track h-zoom", style: { height: LANES.zoom + "px" } });
    pl.segments.forEach((s, i) => {
      if (s.zoom === "none" || isWhole(s)) return;
      const { start, dur } = tl[i], w = Math.max(6, dur * pps), keys = s.zoom === "keys", span = (s.end - s.start) / w, px = (t) => (t - s.start) / span;
      const n = Math.max(2, Math.min(80, Math.round(w / 6))), kids = [];
      // the line is drawn through enough moments to show its bends; every point is on it
      const ts = [...new Set([...Array.from({ length: n + 1 }, (_, k) => s.start + (s.end - s.start) * k / n), ...(keys ? s.zooms.map((q) => q.t) : [])])].sort((a, b) => a - b);
      kids.push(levelLine(ts.map((t) => [px(t), zy(zoomNow(s, t))]), w, ZH));
      if (keys) s.zooms.forEach((q, k) => {
        const held = S.zpt && S.zpt.i === i && S.zpt.k === k;
        const dot = h("div", { class: "lpt zpt" + (held ? " held" : ""), "data-k": k, title: "גרירה מזיזה את הנקודה · לחיצה כפולה מוחקת אותה", style: { left: clamp(px(q.t), 5, Math.max(5, w - 5)) + "px", top: clamp(zy(q.v), 5, ZH - 5) + "px" } });
        dot.addEventListener("pointerdown", (e) => zoomPointPointer(e, i, k));
        kids.push(dot);
        if (held) kids.push(h("span", { class: "lptip" + (px(q.t) > w - 96 ? " left" : "") + (zy(q.v) < 22 ? " under" : ""), style: { left: px(q.t) + "px", top: zy(q.v) + "px" } }, `${pct(q.v)} · ${tc(start + (q.t - s.start) / (s.speed || 1))}`));
      });
      const z = h("div", { class: "zclip" + (keys ? "" : " plain") + (picked.has(i) ? " sel" : ""), "data-i": i, title: "לחיצה כפולה מוסיפה נקודת זום על הקו",
        style: { left: X(start) + "px", width: w + "px", height: ZH + "px", zIndex: i + 1 } }, kids);
      z.addEventListener("pointerdown", (e) => zoomLanePointer(e, i));
      ztrack.append(z);
    });
  }

  // sound of the pieces: waveform, a level line to drag (through the points the creator placed on it), a mute button
  const atrack = h("div", { class: "track h-sound", style: { height: LANES.sound + "px" } }), AH = laneH("sound");
  pl.segments.forEach((s, i) => {
    const { start, dur } = tl[i];
    const w = Math.max(6, dur * pps), has = hasSound(s), on = has && s.keep_audio;
    const kids = [];
    if (on) {
      const span = (s.end - s.start) / w, pk = S.peaks[s.clip_id];
      if (!pk) loadPeaks(s.clip_id);
      else if (pk.peaks && pk.peaks.length) {
        const cv = h("canvas", { class: "awave" });
        drawWave(cv, Math.round(w), AH, (x) => peakAt(pk, s.start + x * span, s.start + (x + 1) * span) * RC.levelAt(s, s.start + (x + 0.5) * span), "rgba(130,170,255,.8)");
        kids.push(cv);
      }
      const px = (t) => (t - s.start) / span, py = (v) => levelY(v, 2, AH) + 1;
      const shown = s.levels.map((p, k) => [p, k]).filter(([p]) => p.t >= s.start - 1e-6 && p.t <= s.end + 1e-6);
      kids.push(levelLine([[0, py(RC.levelAt(s, s.start))], ...shown.map(([p]) => [px(p.t), py(p.v)]), [w, py(RC.levelAt(s, s.end))]], w, AH));
      for (const [p, k] of shown) {
        const held = S.pt && S.pt.i === i && S.pt.k === k;
        const dot = h("div", { class: "lpt" + (held ? " held" : ""), "data-k": k, title: "גרירה מזיזה את הנקודה · לחיצה כפולה מוחקת אותה", style: { left: clamp(px(p.t), 5, Math.max(5, w - 5)) + "px", top: clamp(py(p.v), 5, AH - 5) + "px" } });
        dot.addEventListener("pointerdown", (e) => pointPointer(e, i, k));
        kids.push(dot);
        if (held) kids.push(h("span", { class: "lptip" + (px(p.t) > w - 96 ? " left" : "") + (py(p.v) < 22 ? " under" : ""), style: { left: px(p.t) + "px", top: py(p.v) + "px" } }, `${pct(p.v)} · ${tc(start + (p.t - s.start) / (s.speed || 1))}`));
      }
    }
    if (has && w > 26) kids.push(h("button", { class: "spk", title: on ? "השתקת הקטע" : "החזרת הסאונד לקטע", onpointerdown: (e) => e.stopPropagation(), onclick: () => setSegs([i], "keep_audio", !s.keep_audio) }, icon(on ? "vol" : "mute", 11)));
    if (w > (has ? 70 : 84)) kids.push(h("span", { class: "pct" + (has ? "" : " lone") }, !has ? "ללא סאונד" : on ? levelLabel(s) : "מושתק"));
    const a = h("div", { class: "aclip" + (on ? "" : " off") + (picked.has(i) ? " sel" : ""), "data-i": i,
      title: on ? "גרירה למעלה או למטה משנה את העוצמה · לחיצה כפולה מוסיפה נקודה על הקו" : null,
      style: { left: X(start) + "px", width: w + "px", height: AH + "px", zIndex: i + 1 } }, kids);
    a.addEventListener("pointerdown", (e) => levelPointer(e, i));
    atrack.append(a);
  });

  // effects and voice-over: each on its moment, with its waveform
  let strack = null;
  if (pl.sounds.length) {
    const rows = soundRows(pl), BH = SND_ROW - 3;
    strack = h("div", { class: "track h-snd", style: { height: LANES.snd + "px" } });
    pl.sounds.forEach((x, i) => {
      const dur = RC.soundDur(x), w = Math.max(8, dur * pps), voice = x.kind === "voice", pk = S.peaks["snd:" + x.file], kids = [];
      if (!pk) loadSoundPeaks(x.file);
      else if (pk.peaks && pk.peaks.length) {
        const cv = h("canvas", { class: "awave" });
        drawWave(cv, Math.round(w), BH, (c) => peakAt(pk, x.start + c / pps, x.start + (c + 1) / pps) * Math.min(1, RC.soundLevelAt(x, (c + 0.5) / pps)), voice ? "rgba(255,196,120,.75)" : "rgba(214,180,255,.75)");
        kids.push(cv);
      }
      const b = h("div", { class: "tsn" + (S.sel && S.sel.kind === "snd" && S.sel.i === i ? " sel" : "") + (voice ? " voice" : ""), "data-i": i,
        title: `${soundName(x)} · ${voice ? "קריינות" : "אפקט"} · ${secs(dur)} · ${pct(x.volume)}`,
        style: { left: X(x.at) + "px", width: w + "px", top: 3 + rows.row[i] * SND_ROW + "px", height: BH + "px" } },
        kids, h("span", {}, soundName(x)),
        h("div", { class: "hdl l", title: "גרירה מקצרת או מאריכה את הצליל" }), h("div", { class: "hdl r", title: "גרירה מקצרת או מאריכה את הצליל" }));
      b.addEventListener("pointerdown", (e) => sndPointer(e, i));
      strack.append(b);
    });
  }

  // subtitles
  const ctrack = h("div", { class: "track h-cc", title: "כתוביות. לעיצוב ולתיקון מילים: הכלי ״כתוביות״" });
  ctrack.addEventListener("click", () => openTool("captions"));
  if (pl.captions) for (const w of RC.outputWords(pl, S.index.clips)) ctrack.append(h("div", { class: "ccw", style: { left: X(w.start) + "px", width: Math.max(3, (w.end - w.start) * pps - 1) + "px" }, title: w.word }, (w.end - w.start) * pps > 22 ? w.word : ""));
  else ctrack.append(h("span", { class: "addhint" }, "הכתוביות כבויות"));

  // music: waveform (the track loops, as in the render), a tick on every beat, and its level line
  const mtrack = h("div", { class: "track h-music", style: { height: LANES.music + "px" } }), MH = laneH("music");
  if (S.project.music) {
    const mw = Math.max(10, Math.round(X(total) - 12));
    const cv = h("canvas", { class: "mwave" });
    const m = S.music, on = useMusic(), mv = S.project.music_volume, pts = pl.music_levels || [];
    if (m && m.peaks && m.peaks.length && m.duration > 0) {
      const g = drawWave(cv, mw, MH, (x) => { const t = RC.musicAt(pl, x / pps, m.duration); return peakAt(m, t, t + 1 / pps) * (0.3 + 0.7 * mv) * (0.2 + 0.8 * Math.min(1, RC.musicLevelAt(pl, x / pps))); }, "rgba(60,207,145,.8)");
      g.fillStyle = "rgba(255,255,255,.7)";
      for (const b of RC.loopBeats(m, total, pl.music_start)) g.fillRect(Math.round(b * pps), 0, 1, MH);
    }
    // the level line: flat at the music's level, or through the points drawn on it (each a part of that level)
    const my = (v) => levelY(Math.min(1, mv * v), 1, MH) + 1, kids = [cv];
    if (on && !pts.length) kids.push(h("div", { class: "lvl", style: { top: `${levelY(mv, 1, MH)}px` } }));
    if (on && pts.length) {
      kids.push(levelLine([[0, my(RC.musicLevelAt(pl, 0))], ...pts.map((q) => [q.t * pps, my(q.v)]), [mw, my(RC.musicLevelAt(pl, total))]], mw, MH));
      pts.forEach((q, k) => {
        const held = S.pt && S.pt.music && S.pt.k === k, x = q.t * pps;
        const dot = h("div", { class: "lpt mpt" + (held ? " held" : ""), "data-k": k, title: "גרירה מזיזה את הנקודה · לחיצה כפולה מוחקת אותה", style: { left: clamp(x, 5, Math.max(5, mw - 5)) + "px", top: clamp(my(q.v), 5, MH - 5) + "px" } });
        dot.addEventListener("pointerdown", (e) => musicPointPointer(e, k));
        kids.push(dot);
        if (held) kids.push(h("span", { class: "lptip" + (x > mw - 96 ? " left" : "") + (my(q.v) < 22 ? " under" : ""), style: { left: x + "px", top: my(q.v) + "px" } }, `${pct(mv * q.v)} · ${tc(q.t)}`));
      });
    }
    kids.push(h("span", {}, "♪ ", S.project.music, m && m.bpm ? ` · ${Math.round(m.bpm)} BPM` : "", on ? ` · ${pct(mv)}` : " · מושתקת", on && pl.music_start ? ` · מהשנייה ${Number(pl.music_start).toFixed(1)} בשיר` : ""));
    const blk = h("div", { class: "mus" + (on ? "" : " off"), title: on ? "גרירה למעלה או למטה: עוצמת המוזיקה · ימינה או שמאלה: מאיזה מקום בשיר מתחילים · לחיצה כפולה: נקודת עוצמה" : "המוזיקה מושתקת",
      style: { width: mw + "px", height: MH + "px", left: "12px" } }, kids);
    blk.addEventListener("pointerdown", musicPointer);
    mtrack.append(blk);
  } else mtrack.append(h("span", { class: "addhint", onclick: () => openTool("sound") }, "+ מוזיקה"));

  const ph = h("div", { class: "ph", id: "ph", style: { left: X(S.playhead) + "px" } });
  const inner = h("div", { class: "tlinner", style: { width: width + "px" } }, ruler, ttrack, otrack, vtrack, ztrack, atrack, strack, ctrack, mtrack, ph);
  // a click on an empty part of the picture, sound or text lanes clears the selection: back to the whole story
  inner.addEventListener("pointerdown", (e) => { if (e.target.classList.contains("track") && !e.target.classList.contains("h-cc") && S.sel) select(null); });
  const keep = sc.scrollLeft;
  fill(sc, inner);
  sc.scrollLeft = keep;
  const tt = $("#tltime");
  if (tt) tt.textContent = `${tc(S.playhead)} / ${tc(total)}`;
}

function zoomBy(f) {
  S.pps = clamp((S.pps || 40) * f, 8, 260);
  drawTracks();
  const z = $("#zoomr"); if (z) z.value = S.pps;
  const sc = $("#tlscroll"); if (sc) sc.scrollLeft = Math.max(0, 12 + S.playhead * S.pps - sc.clientWidth / 2);
}

// The playhead and the live view are one clock. seek = false: the live view is reporting where it is.
function setPlayhead(t, seek = true) {
  const total = totalDur(S.plan);
  S.playhead = clamp(t, 0, total);
  const ph = $("#ph");
  if (ph) ph.style.left = (12 + S.playhead * S.pps) + "px";
  const tt = $("#tltime");
  if (tt) tt.textContent = `${tc(S.playhead)} / ${tc(total)}`;
  const rph = $("#rbph");
  if (rph) { rph.style.left = (100 * S.playhead / (total || 1)) + "%"; $("#rbtime").textContent = `${tc(S.playhead)} / ${tc(total)}`; markNow(); if (!seek) followRow(); }
  if (seek && S.live) { goLive(); S.live.seek(S.playhead); }
  paintFrames();
  // keep the playhead visible while playing
  const sc = $("#tlscroll");
  if (sc && !seek) { const x = 12 + S.playhead * S.pps; if (x > sc.scrollLeft + sc.clientWidth - 40 || x < sc.scrollLeft) sc.scrollLeft = Math.max(0, x - 80); }
}
// whatever is done on the timeline is about the edit: the viewer goes back to it
function goLive() { if (S.view !== "live") { S.view = "live"; renderViewer(); } }
function togglePlay() {
  if (!S.live) return;
  goLive();
  if (liveWait()) return toast("התצוגה החיה עוד בהכנה. עוד רגע…");
  if (S.src && !S.src.video.paused) S.src.video.pause();
  S.live.toggle();
}
function updatePlayBtn() {
  const on = !!S.live && S.live.playing;
  const b = $("#playbtn");
  if (b) fill(b, icon(on ? "pause" : "play"));
  const rb = $("#rbplay");
  if (rb) fill(rb, icon(on ? "pause" : "play"));
  const big = $("#bigplay");
  if (big) big.hidden = on || !!liveWait();
  paintFrames();
}

function scrubStart(e, ruler) {
  const at = (ev) => (ev.clientX - ruler.getBoundingClientRect().left - 12) / S.pps;
  S.scrubbing = true;
  setPlayhead(at(e));
  const move = (ev) => { if (ruler.isConnected) setPlayhead(at(ev)); };
  const up = () => { S.scrubbing = false; window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
  window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
}

// clip interactions: click = select, drag body = reorder, drag edge = trim
function clipPointer(e, i) {
  if (e.button !== 0) return;
  e.preventDefault();
  if (claudeBusy() || pickSeg(e, i)) return;   // ⌘ / ⇧: into or out of the selection, no drag
  const el = e.currentTarget, x0 = e.clientX;
  const mode = e.target.classList.contains("hdl") ? (e.target.classList.contains("l") ? "trimL" : "trimR") : "move";
  const seg0 = clone(S.plan.segments[i]);
  const clipDur = S.index.clips[seg0.clip_id].duration;
  const beats = mode === "move" ? [] : beatsNow();
  let moved = false, anchors = null, ins = null, marker = null;
  const vtrack = el.parentElement;
  const onMove = (ev) => {
    const dx = ev.clientX - x0;
    if (!moved && Math.abs(dx) < 4) return;
    moved = true;
    if (mode === "move") {
      el.classList.add("dragging");
      el.style.transform = `translateX(${dx}px)`;
      const x = ev.clientX - vtrack.getBoundingClientRect().left;
      const tl = timeline(S.plan);
      ins = tl.findIndex((t) => x < 12 + (t.start + t.dur / 2) * S.pps);
      if (ins === -1) ins = tl.length;
      const mx = ins < tl.length ? 12 + tl[ins].start * S.pps : 12 + (tl[tl.length - 1].start + tl[tl.length - 1].dur) * S.pps;
      if (!marker) { marker = h("div", { class: "insmark" }); vtrack.append(marker); }
      marker.style.left = (mx - 1) + "px";
      return;
    }
    if (!anchors) { snap(); anchors = RC.anchors(S.plan); }  // taken once, before the first change of this drag
    const sp = seg0.speed || 1, dsrc = (dx / S.pps) * sp;
    const s = S.plan.segments[i];
    if (mode === "trimL") s.start = r2(clamp(seg0.start + dsrc, 0, seg0.end - 0.15));
    else s.end = r2(clamp(seg0.end + dsrc, seg0.start + 0.15, clipDur));
    if (beats.length && !ev.altKey) {  // magnet: the cut lands on a beat of the music (Alt turns it off)
      const endT = timeline(S.plan)[i].start + outDur(s), d = RC.nearest(beats, endT) - endT;
      if (Math.abs(d) * S.pps < 7) {
        if (mode === "trimR") s.end = r2(clamp(s.end + d * sp, s.start + 0.15, clipDur));
        else s.start = r2(clamp(s.start - d * sp, 0, s.end - 0.15));
      }
    }
    RC.reattach(S.plan, anchors);  // texts and the cover frame move with their picture
    S.sel = { kind: "seg", i };
    drawTracks();
    // the viewer shows the frame the piece now starts or ends on
    syncLive();
    const now = timeline(S.plan)[i];
    setPlayhead(mode === "trimL" ? now.start + 0.001 : now.start + now.dur - 0.04);
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (mode === "move") {
      if (moved && ins != null && ins !== i && ins !== i + 1) {
        edit((p) => { const [m] = p.segments.splice(i, 1); const to = ins > i ? ins - 1 : ins; p.segments.splice(to, 0, m); S.sel = { kind: "seg", i: to }; });
        return;
      }
      if (moved) { renderTimeline(); return; }
      select({ kind: "seg", i });
      setPlayhead(timeline(S.plan)[i].start + 0.01);
      return;
    }
    if (anchors) afterEdit();
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}

// "80%", or "20–100%" when the level changes along the piece
function levelLabel(s) {
  if (!s.levels.length) return pct(s.volume);
  const vs = s.levels.map((p) => p.v), lo = Math.min(...vs), hi = Math.max(...vs);
  return hi - lo < 0.005 ? pct(hi) : h("bdi", { dir: "ltr" }, `${Math.round(lo * 100)}–${Math.round(hi * 100)}%`);
}
// the first point on a piece comes with a point on each edge of it, so pulling it makes a slope right away
function addLevelPoint(s, t) {
  const v = r2(RC.levelAt(s, t)), gap = 0.05;
  t = r2(clamp(t, s.start, s.end));
  if (!s.levels.length) s.levels = [{ t: s.start, v }, { t: s.end, v }];
  if (s.levels.some((p) => Math.abs(p.t - t) < gap)) return s.levels.findIndex((p) => Math.abs(p.t - t) < gap);
  s.levels.push({ t, v });
  s.levels.sort((a, b) => a.t - b.t);
  return s.levels.findIndex((p) => p.t === t);
}
// when the points that are left are all on one level, the piece goes back to a plain line at that level
function dropLevelPoint(s, k) {
  const last = s.levels.splice(k, 1)[0], left = s.levels;
  if (left.every((p) => Math.abs(p.v - left[0].v) < 0.005)) { s.volume = left.length ? left[0].v : last.v; s.levels = []; }
}
// without points the piece has one level again: the loudest it had
function clearLevels(s) { if (s.levels.length) { s.volume = Math.max(...s.levels.map((p) => p.v)); s.levels = []; } }
function pointAtPlayhead(i) {
  const tl = timeline(S.plan)[i], s = S.plan.segments[i];
  if (S.playhead < tl.start - 0.001 || S.playhead > tl.start + tl.dur + 0.001) return toast("הסמן לא עומד על הקטע הזה");
  edit((p) => addLevelPoint(p.segments[i], s.start + (S.playhead - tl.start) * (s.speed || 1)));
}
// a ready-made slope at the start or the end of a piece
function fadeSound(i, side) {
  edit((p) => {
    const s = p.segments[i], len = Math.min(0.6 * (s.speed || 1), (s.end - s.start) / 3);
    const top = s.levels.length ? Math.max(...s.levels.map((q) => q.v)) : s.volume || 1;
    if (!s.levels.length) s.levels = [{ t: s.start, v: top }, { t: s.end, v: top }];
    const a = side === "in" ? s.start : s.end - len, b = side === "in" ? s.start + len : s.end;
    const after = RC.levelAt(s, side === "in" ? b : a) || top;
    s.levels = s.levels.filter((q) => q.t < a - 0.02 || q.t > b + 0.02);
    s.levels.push(side === "in" ? { t: r2(a), v: 0 } : { t: r2(a), v: after }, side === "in" ? { t: r2(b), v: after } : { t: r2(b), v: 0 });
    s.levels.sort((x, y) => x.t - y.t);
  });
}

// the top of the zoom lane: a little above the closest zoom of the reel, so a small zoom is not a flat line at the bottom
const zoomTop = (pl) => clamp(Math.max(1.5, ...pl.segments.filter((s) => s.zoom !== "none").map((s) => (s.zoom_amount ?? 1.15) * 1.12)), 1.5, RC.ZOOM_MAX);
// the zoom lane: a click selects the piece and opens the look tool, a double click puts a new point on the line
function zoomLanePointer(e, i) {
  if (e.button !== 0) return;
  e.preventDefault();
  if (claudeBusy() || pickSeg(e, i, "look")) return;
  const s0 = S.plan.segments[i], box = e.currentTarget.getBoundingClientRect(), at = s0.start + clamp((e.clientX - box.left) / box.width, 0, 1) * (s0.end - s0.start);
  const twice = S.tap && S.tap.z === i && e.timeStamp - S.tap.at < 400 && Math.hypot(e.clientX - S.tap.x, e.clientY - S.tap.y) < 6;
  S.tap = { z: i, at: e.timeStamp, x: e.clientX, y: e.clientY };
  if (twice) {
    S.tap = null;
    return edit((p) => { addZoomPoint(p.segments[i], at); S.sel = { kind: "seg", i }; });
  }
  select({ kind: "seg", i }, "look");
  setPlayhead(timeline(S.plan)[i].start + (at - s0.start) / (s0.speed || 1));
}
// a zoom point: drag = move it (in time between its neighbours, in zoom from 100% up), double click = remove it.
// It catches on 100%, on the zoom of the points next to it, on the words of the piece and on the playhead; Alt lets it move freely.
function zoomPointPointer(e, i, k) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  if (claudeBusy()) return;
  const s0 = S.plan.segments[i], p0 = { ...s0.zooms[k] }, x0 = e.clientX, y0 = e.clientY, H = laneH("zoom"), top = zoomTop(S.plan);
  const twice = S.tap && S.tap.z === i && S.tap.k === k && e.timeStamp - S.tap.at < 400;
  S.tap = { z: i, k, at: e.timeStamp, x: x0, y: y0 };
  if (twice) {
    S.tap = null; S.zpt = null;
    return edit((p) => dropZoomPoint(p.segments[i], k));
  }
  const pxPerLog = (H - 3) / Math.log(top), stopsT = wordsOf(s0).flatMap((w) => [w.start, w.end]);
  let moved = false;
  const onMove = (ev) => {
    const dx = ev.clientX - x0, dy = ev.clientY - y0;
    if (!moved && Math.hypot(dx, dy) < 3) return;
    if (!moved) { snap(); moved = true; S.tap = null; S.ztop = top; }   // the lane keeps its scale while a point is held
    const s = S.plan.segments[i], pts = s.zooms, sp = s.speed || 1, free = ev.altKey;
    const lo = k > 0 ? pts[k - 1].t + RC.LEVEL_GAP : s.start, hi = k < pts.length - 1 ? pts[k + 1].t - RC.LEVEL_GAP : s.end;
    let t = p0.t + (dx / S.pps) * sp, v = clamp(Math.exp(Math.log(p0.v) - dy / pxPerLog), 1, RC.ZOOM_MAX);
    if (!free) {
      const head = s.start + (S.playhead - timeline(S.plan)[i].start) * sp;   // the playhead, in the piece's own footage
      const stop = [head, ...stopsT].filter((x) => Math.abs(x - t) / sp * S.pps < 6).sort((a, b) => Math.abs(a - t) - Math.abs(b - t))[0];
      if (stop != null) t = stop;
      const level = [1, k > 0 ? pts[k - 1].v : null, k < pts.length - 1 ? pts[k + 1].v : null].filter((x) => x != null).find((x) => Math.abs(Math.log(x / v)) * pxPerLog < 4);
      if (level != null) v = level;
    }
    pts[k] = { t: r2(clamp(t, Math.min(lo, hi), Math.max(lo, hi))), v: Math.round(v * 100) / 100 };
    s.zoom_amount = Math.max(1.05, ...pts.map((q) => q.v));
    S.sel = { kind: "seg", i }; S.zpt = { i, k };
    drawTracks();
    syncLive();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    S.zpt = null; S.ztop = null;
    if (moved) return afterEdit();
    if (selSeg() !== i) select({ kind: "seg", i }, "look");
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}

// the sound lane: drag up/down = the piece's level (the whole line), double click = a new point on
// the line, click = select the piece and open the sound tool
function levelPointer(e, i) {
  if (e.button !== 0) return;
  e.preventDefault();
  if (claudeBusy() || pickSeg(e, i, "sound")) return;
  const s0 = S.plan.segments[i], y0 = e.clientY, v0 = s0.volume, pts0 = clone(s0.levels), H = laneH("sound"), step = levelStep(H);
  const live = hasSound(s0) && s0.keep_audio;
  const box = e.currentTarget.getBoundingClientRect(), at = s0.start + clamp((e.clientX - box.left) / box.width, 0, 1) * (s0.end - s0.start);
  const twice = live && S.tap && S.tap.i === i && e.timeStamp - S.tap.at < 400 && Math.hypot(e.clientX - S.tap.x, e.clientY - S.tap.y) < 6;
  S.tap = { i, at: e.timeStamp, x: e.clientX, y: e.clientY };
  if (twice) {
    S.tap = null;
    return edit((p) => { addLevelPoint(p.segments[i], at); S.sel = { kind: "seg", i }; });
  }
  let moved = false;
  const onMove = (ev) => {
    const dy = ev.clientY - y0;
    if (!live || (!moved && Math.abs(dy) < 3)) return;
    if (!moved) { snap(); moved = true; S.tap = null; }   // a drag is not the first half of a double click
    const s = S.plan.segments[i], dv = -dy * 2 / (H - 3);
    if (pts0.length) s.levels = pts0.map((p) => ({ t: p.t, v: Math.round(clamp(p.v + dv, 0, 2) * 100) / 100 }));
    else {
      let v = Math.round(clamp(v0 + dv, 0, 2) / step) * step;
      if (Math.abs(v - 1) < Math.min(0.08, 6 / (H - 3))) v = 1;  // 100% is easy to land on
      s.volume = Math.round(v * 100) / 100;
    }
    S.sel = { kind: "seg", i };
    drawTracks();
    syncLive();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (moved) return afterEdit();
    select({ kind: "seg", i }, "sound");
    setPlayhead(timeline(S.plan)[i].start + 0.01);
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}
// a point on the level line: drag = move it (in time between its neighbours, in level 0-200%), double click = remove it.
// It catches on 100%, on the level of the points next to it and on the playhead; Alt lets it move freely.
function pointPointer(e, i, k) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  if (claudeBusy()) return;
  const s0 = S.plan.segments[i], p0 = { ...s0.levels[k] }, x0 = e.clientX, y0 = e.clientY, H = laneH("sound");
  const twice = S.tap && S.tap.i === i && S.tap.k === k && e.timeStamp - S.tap.at < 400;
  S.tap = { i, k, at: e.timeStamp, x: x0, y: y0 };
  if (twice) {
    S.tap = null; S.pt = null;
    return edit((p) => dropLevelPoint(p.segments[i], k));
  }
  const pxPerLevel = (H - 3) / 2, near = (a, b) => Math.abs(a - b) < Math.min(0.08, 3 / pxPerLevel);
  let moved = false;
  const onMove = (ev) => {
    const dx = ev.clientX - x0, dy = ev.clientY - y0;
    if (!moved && Math.hypot(dx, dy) < 3) return;
    if (!moved) { snap(); moved = true; S.tap = null; }
    const s = S.plan.segments[i], pts = s.levels, sp = s.speed || 1, free = ev.altKey;
    const lo = k > 0 ? pts[k - 1].t + RC.LEVEL_GAP : s.start, hi = k < pts.length - 1 ? pts[k + 1].t - RC.LEVEL_GAP : s.end;
    let t = p0.t + (dx / S.pps) * sp, v = clamp(p0.v - dy / pxPerLevel, 0, 2);
    if (!free) {
      const head = s.start + (S.playhead - timeline(S.plan)[i].start) * sp;   // the playhead, in the piece's own footage
      if (Math.abs(head - t) / sp * S.pps < 6) t = head;
      const stops = [1, k > 0 ? pts[k - 1].v : null, k < pts.length - 1 ? pts[k + 1].v : null].filter((x) => x != null);
      const stop = stops.find((x) => near(x, v));
      if (stop != null) v = stop;
    }
    pts[k] = { t: r2(clamp(t, Math.min(lo, hi), Math.max(lo, hi))), v: Math.round(v * 100) / 100 };
    S.sel = { kind: "seg", i }; S.pt = { i, k };
    drawTracks();
    syncLive();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    S.pt = null;
    if (moved) return afterEdit();
    if (selSeg() !== i) select({ kind: "seg", i }, "sound");
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}
// a level point on the music at second t of the reel; the first one comes with a point on each end of the reel
function addMusicPoint(pl, t) {
  const total = totalDur(pl), v = r2(RC.musicLevelAt(pl, t)), gap = 0.05;
  t = r2(clamp(t, 0, total));
  if (!pl.music_levels.length) pl.music_levels = [{ t: 0, v }, { t: r2(total), v }];
  const near = pl.music_levels.findIndex((q) => Math.abs(q.t - t) < gap);
  if (near >= 0) return near;
  pl.music_levels.push({ t, v });
  pl.music_levels.sort((x, y) => x.t - y.t);
  return pl.music_levels.findIndex((q) => q.t === t);
}
// when the points that are left are all at 100%, the music goes back to its plain line
function dropMusicPoint(pl, k) {
  pl.music_levels.splice(k, 1);
  if (pl.music_levels.every((q) => Math.abs(q.v - 1) < 0.005)) pl.music_levels = [];
}
/* The music lane: drag up/down = the music's level, drag sideways = which part of the song is under
   the reel, double click = a new level point, click = open the sound tool. */
function musicPointer(e) {
  if (e.button !== 0) return;
  e.preventDefault();
  const x0 = e.clientX, y0 = e.clientY, v0 = S.project.music_volume, H = laneH("music"), from0 = S.plan.music_start || 0, len = S.music && S.music.duration > 0 ? S.music.duration : 0;
  const box = e.currentTarget.getBoundingClientRect(), at = (x0 - box.left) / S.pps;
  const twice = useMusic() && S.tap && S.tap.music && e.timeStamp - S.tap.at < 400 && Math.hypot(x0 - S.tap.x, y0 - S.tap.y) < 6;
  S.tap = { music: true, at: e.timeStamp, x: x0, y: y0 };
  if (twice) {
    S.tap = null;
    return edit((p) => addMusicPoint(p, at));
  }
  let mode = null;   // "level" or "slide", by the way the drag sets out
  const onMove = (ev) => {
    const dx = ev.clientX - x0, dy = ev.clientY - y0;
    if (!useMusic() || (!mode && Math.hypot(dx, dy) < 4)) return;
    if (!mode) {
      mode = Math.abs(dx) > Math.abs(dy) && len ? "slide" : "level";
      S.tap = null;
      if (mode === "slide") { if (claudeBusy()) { mode = "none"; return toast(BUSY, true); } snap(); }
    }
    if (mode === "level") S.project.music_volume = Math.round(clamp(v0 - dy / H, 0, 1) * 20) / 20;
    else if (mode === "slide") S.plan.music_start = r2(((from0 - dx / S.pps) % len + len) % len);   // the song moves with the pointer
    drawTracks();
    syncLive();
  };
  const onUp = async () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (!mode) return openTool("sound");
    if (mode === "slide") return afterEdit();
    if (mode !== "level") return;
    if (!(await putSettings({ music_volume: S.project.music_volume }))) S.project.music_volume = v0;
    drawTracks(); renderTools(); syncLive();
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}
// a point on the music's level line: drag = move it (along the reel between its neighbours, from silence to twice
// the music's level), double click = remove it. It catches on 100% and on the playhead; Alt lets it move freely.
function musicPointPointer(e, k) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  if (claudeBusy()) return;
  const p0 = { ...S.plan.music_levels[k] }, x0 = e.clientX, y0 = e.clientY, H = laneH("music"), mv = Math.max(0.05, S.project.music_volume);
  const twice = S.tap && S.tap.mk === k && e.timeStamp - S.tap.at < 400;
  S.tap = { mk: k, at: e.timeStamp, x: x0, y: y0 };
  if (twice) {
    S.tap = null; S.pt = null;
    return edit((p) => dropMusicPoint(p, k));
  }
  let moved = false;
  const onMove = (ev) => {
    const dx = ev.clientX - x0, dy = ev.clientY - y0;
    if (!moved && Math.hypot(dx, dy) < 3) return;
    if (!moved) { snap(); moved = true; S.tap = null; }
    const pts = S.plan.music_levels, total = totalDur(S.plan);
    const lo = k > 0 ? pts[k - 1].t + RC.LEVEL_GAP : 0, hi = k < pts.length - 1 ? pts[k + 1].t - RC.LEVEL_GAP : total;
    let t = p0.t + dx / S.pps, v = clamp(p0.v - dy / (H - 3) / mv, 0, 2);
    if (!ev.altKey) {
      if (Math.abs(S.playhead - t) * S.pps < 6) t = S.playhead;
      if (Math.abs(v - 1) * mv * (H - 3) < 4) v = 1;
    }
    pts[k] = { t: r2(clamp(t, Math.min(lo, hi), Math.max(lo, hi))), v: Math.round(v * 100) / 100 };
    S.pt = { music: true, k };
    drawTracks();
    syncLive();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    S.pt = null;
    if (moved) afterEdit(); else drawTracks();
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}

function ovPointer(e, i) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  if (claudeBusy()) return;
  const x0 = e.clientX, o0 = clone(S.plan.overlays[i]), total = totalDur(S.plan);
  const mode = e.target.classList.contains("hdl") ? (e.target.classList.contains("l") ? "l" : "r") : "move";
  let moved = false, snapped = false;
  const onMove = (ev) => {
    const dx = ev.clientX - x0;
    if (!moved && Math.abs(dx) < 4) return;
    moved = true;
    if (!snapped) { snap(); snapped = true; }
    const dt = dx / S.pps, o = S.plan.overlays[i];
    if (mode === "move") { const len = o0.end - o0.start; o.start = r2(clamp(o0.start + dt, 0, Math.max(0, total - len))); o.end = r2(o.start + len); }
    else if (mode === "l") o.start = r2(clamp(o0.start + dt, 0, o0.end - 0.3));
    else o.end = r2(clamp(o0.end + dt, o0.start + 0.3, total));
    S.sel = { kind: "ov", i }; S.tool = "text";
    drawTracks();
    syncLive();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (snapped) return afterEdit();
    select({ kind: "ov", i });
    setPlayhead(ovMoment(S.plan.overlays[i]));
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}

// ---- what is over the picture
// the picture a layer shows, as the live view and the renderer measure it: {w, h}
function layerPic(L) {
  if (L.kind === "image") return (S.project.images || {})[L.image] || { w: 1, h: 1 };
  const c = S.index.clips[L.clip_id];
  return { w: c.display_w, h: c.display_h };
}
const layerName = (L) => (L.kind === "image" ? L.image : (S.index.clips[L.clip_id] || {}).file || L.clip_id);
const isWindow = (L) => L.size < 0.995;
// a layer on its lane: click = select, drag = move it in time, drag an edge = trim it.
// It catches on the cuts, on the playhead and on both ends of the reel; Alt lets it move freely.
function lyPointer(e, i) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  if (claudeBusy()) return;
  const x0 = e.clientX, L0 = clone(S.plan.layers[i]), total = totalDur(S.plan), sp = L0.speed || 1, len0 = RC.layerDur(L0);
  const mode = e.target.classList.contains("hdl") ? (e.target.classList.contains("l") ? "l" : "r") : "move";
  const marks = [0, total, S.playhead, ...timeline(S.plan).map((x) => x.start)];
  const near = (t, ev) => { if (ev.altKey) return t; const m = marks.reduce((b, x) => (Math.abs(x - t) < Math.abs(b - t) ? x : b)); return Math.abs(m - t) * S.pps < 7 ? m : t; };
  const room = L0.kind === "image" ? 600 : S.index.clips[L0.clip_id].duration;   // how far the out-point can go
  let moved = false, snapped = false;
  const onMove = (ev) => {
    const dx = ev.clientX - x0;
    if (!moved && Math.abs(dx) < 4) return;
    moved = true;
    if (!snapped) { snap(); snapped = true; }
    const dt = dx / S.pps, L = S.plan.layers[i];
    if (mode === "move") {
      let at = near(L0.at + dt, ev);
      if (at === L0.at + dt) { const end = near(at + len0, ev); if (end !== at + len0) at = end - len0; }   // or its end catches
      L.at = r2(clamp(at, 0, Math.max(0, total - len0)));
    } else if (mode === "l") {   // the in-point moves with the edge: what was on screen at a moment stays on that moment
      const d = clamp(near(L0.at + dt, ev) - L0.at, L0.kind === "image" ? -L0.at : Math.max(-L0.at, -L0.start / sp), len0 - 0.3);
      L.at = r2(L0.at + d);
      if (L0.kind === "image") L.end = r2(L0.end - d); else L.start = r2(L0.start + d * sp);
    } else {
      const d = clamp(near(L0.at + len0 + dt, ev) - (L0.at + len0), 0.3 - len0, Math.min(total - L0.at - len0, (room - L0.end) / sp));
      L.end = r2(L0.end + d * sp);
    }
    S.sel = { kind: "ly", i };
    drawTracks();
    syncLive();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (snapped) return afterEdit();
    const L = S.plan.layers[i], len = RC.layerDur(L);
    select({ kind: "ly", i });
    if (S.playhead < L.at || S.playhead >= L.at + len) setPlayhead(L.at + Math.min(len / 2, Math.max(0.05, L.fade + 0.02)));   // on a moment where it is fully there
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}
// The settings of one layer. Where it sits in the frame is set on the live view itself (paintLayerBox).
function layerView(i) {
  const pl = S.plan, L = pl.layers[i], isImg = L.kind === "image", clip = isImg ? null : S.index.clips[L.clip_id];
  const total = totalDur(pl), len = RC.layerDur(L), sp = L.speed || 1;
  const set = (k, v, opts) => edit((p) => (p.layers[i][k] = v), opts);
  const put = (patch) => edit((p) => Object.assign(p.layers[i], patch));
  const shaped = !isImg && Math.abs(clip.display_w / clip.display_h - 9 / 16) > 0.01;   // its picture is not 9:16: something is cut, or it is shown whole
  const whole = RC.layerWhole(L), win = isWindow(L), zoomOn = !whole && L.zoom !== "none";
  const num = (value, step, min, max, fn) => h("input", { type: "number", step, min, max, value: Number(value).toFixed(2), onchange: (e) => fn(clamp(parseFloat(e.target.value) || 0, min, max)) });
  let media, P = null;
  if (isImg) media = h("div", { class: "src lyimg" }, h("img", { src: ((S.project.images || {})[L.image] || {}).url, alt: L.image }));
  else { P = playerFor(L, "L" + i); P.follow = () => {}; media = h("div", { class: "src" }, P.video); }
  return [
    h("div", { class: "ihead" },
      h("button", { class: "btn icon ghost", title: "חזרה לכל הקטעים (Esc)", onclick: () => select(null) }, icon("back")),
      h("h2", {}, isImg ? "תמונה מעל התמונה" : "שכבה מעל התמונה"),
      h("span", { class: "chip one", title: layerName(L) }, `${layerName(L)} · ${secs(len)}`),
      h("button", { class: "btn icon ghost", title: "שכפול השכבה (D)", onclick: duplicateSel }, icon("copy")),
      h("button", { class: "btn icon ghost danger", title: "מחיקת השכבה (Delete)", onclick: deleteSel }, icon("trash"))),
    h("div", { class: "why" }, isImg ? "התמונה מופיעה מעל הסרטון. הקטעים שמתחתיה ממשיכים כרגיל." : "השכבה מכסה את התמונה, והקטעים שמתחתיה ממשיכים להישמע."),
    h("div", { class: "piece" },
      h("div", { class: "stack" }, h("div", { class: "srcwrap" }, media),
        isImg ? null : h("div", { class: "row" },
          h("button", { class: "btn sm", onclick: () => { P.video.currentTime = L.start; P.stopAt = L.end; P.video.play(); } }, icon("play", 12), "ניגון השכבה"),
          h("button", { class: "btn sm", title: "השכבה תתחיל במקום שבו הנגן עומד", onclick: () => set("start", Math.min(r2(P.video.currentTime), L.end - 0.3 * sp)) }, "התחלה כאן"),
          h("button", { class: "btn sm", title: "השכבה תסתיים במקום שבו הנגן עומד", onclick: () => set("end", Math.max(r2(P.video.currentTime), L.start + 0.3 * sp)) }, "סיום כאן")),
        h("div", { class: "small muted", id: "lyhint" }, win ? "כדי למקם: גוררים את החלון בתצוגה החיה. גרירת פינה שלו משנה את הגודל." : "גרירת פינה של המסגרת בתצוגה החיה מקטינה את השכבה לחלון."),
        h("div", { class: "small muted" }, "השכבה צמודה לתמונה שמתחתיה: כשמקצרים, מזיזים או מוחקים קטעים, היא זזה איתם.")),
      h("div", { class: "stack" },
        h("div", { class: "grid2" },
          h("div", { class: "field" }, "מופיעה בשנייה", num(L.at, 0.05, 0, Math.max(0, total - RC.LAYER_MIN), (v) => set("at", v))),
          isImg ? h("div", { class: "field" }, "נשארת (שניות)", num(len, 0.1, 0.3, 600, (v) => set("end", v))) : h("div", { class: "field" }, "מהירות", segc(SPEEDS, L.speed, (v) => set("speed", +v)))),
        isImg ? h("div", { class: "row" }, h("button", { class: "btn sm", id: "lyalways", disabled: L.at <= 0.05 && L.at + len >= total - 0.05, title: "מתאים ללוגו: התמונה נשארת מההתחלה ועד הסוף, גם כשהסרטון מתארך או מתקצר", onclick: () => put({ at: 0, end: r2(total) }) }, "לאורך כל הסרטון"))
          : h("div", { class: "grid2" },
            h("div", { class: "field" }, "מתחילה בשנייה (בצילום)", num(L.start, 0.05, 0, clip.duration, (v) => set("start", Math.min(v, L.end - 0.3 * sp)))),
            h("div", { class: "field" }, "מסתיימת בשנייה (בצילום)", num(L.end, 0.05, 0, clip.duration, (v) => set("end", Math.max(v, L.start + 0.3 * sp))))),
        h("div", { class: "field", "data-f": "lymode" }, "איך היא מוצגת", segc([["full", "על כל המסך"], ["win", "בחלון"]], win ? "win" : "full",
          (v) => { if ((v === "win") !== win) put(v === "win" ? { size: 0.4, x: 0.72, y: 0.22, corner: isImg ? 0 : 0.08 } : { size: 1, x: 0.5, y: 0.5, corner: 0 }); })),
        win ? slider("גודל החלון", L.size, { min: 0.08, max: 1, step: 0.01, k: "lysize" }, (v) => set("size", v)) : null,
        win ? slider("פינות מעוגלות", L.corner, { min: 0, max: 0.5, step: 0.01, k: "lycorner", show: (v) => (v ? pct(v * 2) : "ללא") }, (v) => set("corner", v)) : null,
        shaped ? h("div", { class: "field", "data-f": "lyframe" }, "מסגור: איזה חלק מהתמונה נראה",
          segc(Object.entries(REFRAME).filter(([k]) => k !== "track"), L.reframe, (v) => (v === "fit" ? put({ reframe: "fit", zoom: "none" }) : set("reframe", v)))) : null,
        slider("עמעום בכניסה וביציאה", L.fade, { min: 0, max: 1, step: 0.05, k: "lyfade", show: (v) => (v ? secs(v) : "ללא") }, (v) => set("fade", v)),
        !isImg && clip.has_audio ? sw("להשמיע גם את הסאונד של השכבה", L.keep_audio, (v) => set("keep_audio", v)) : null,
        !isImg && clip.has_audio && L.keep_audio ? slider("עוצמת הסאונד", L.volume, { min: 0, max: 2, step: 0.05, k: "lyvol" }, (v) => set("volume", v)) : null,
        isImg ? null : h("div", { class: "field", "data-f": "lylook" }, "צבע", segc(Object.entries(LOOKS).map(([k, v]) => [k, v[0]]), L.look, (v) => set("look", v))),
        isImg || whole ? null : h("div", { class: "field", "data-f": "lyzoom" }, "זום", segc(ZOOMS, L.zoom, (v) => set("zoom", v))),
        zoomOn ? slider("עוצמת הזום", L.zoom_amount, { min: 1.05, max: 3, step: 0.05, k: "lyzoomamt" }, (v) => set("zoom_amount", v)) : null)),
  ];
}
/* The selected layer's frame, drawn over the live view while the playhead is on it: dragging it moves the
   layer inside the picture, dragging a corner changes its size. A click on it plays, as anywhere on the view. */
function paintLayerBox() {
  const phone = $(".phone.live"), i = selLayer(), L = i == null ? null : S.plan.layers[i];
  let box = $("#lybox");
  const on = !!phone && !!L && S.view === "live" && !(S.live && S.live.playing) && S.playhead >= L.at - 1e-6 && S.playhead < L.at + RC.layerDur(L) + 1e-6;
  if (!on) { if (box) box.remove(); return; }
  if (!box || box.parentNode !== phone) {
    if (box) box.remove();
    box = h("div", { class: "lybox", id: "lybox", title: "גרירה מזיזה את השכבה · גרירת פינה משנה את הגודל" }, ["tl", "tr", "bl", "br"].map((c) => h("i", { class: "c " + c })));
    box.addEventListener("pointerdown", lyBoxPointer);
    box.addEventListener("click", (e) => e.stopPropagation());
    phone.append(box);
  }
  const b = RCLive.math.boxOf(L, layerPic(L));
  Object.assign(box.style, { left: `${b.x / 10.8}%`, top: `${b.y / 19.2}%`, width: `${b.w / 10.8}%`, height: `${b.h / 19.2}%` });
}
/* The selected text's frame on the live view, while the playhead is on it: dragging it puts the text
   anywhere in the picture, dragging a corner changes the size of its letters. */
function paintTextBox() {
  const phone = $(".phone.live"), i = S.sel && S.sel.kind === "ov" ? S.sel.i : null;
  let box = $("#txbox");
  const r = phone && i != null && S.plan.overlays[i] && S.view === "live" && S.live && !S.live.playing ? S.live.textRect(i) : null;
  if (!r) { if (box) box.remove(); return; }
  if (!box || box.parentNode !== phone) {
    if (box) box.remove();
    box = h("div", { class: "lybox", id: "txbox", title: "גרירה מזיזה את הטקסט · גרירת פינה משנה את גודל האותיות" }, ["tl", "tr", "bl", "br"].map((c) => h("i", { class: "c " + c })));
    box.addEventListener("pointerdown", txBoxPointer);
    box.addEventListener("click", (e) => e.stopPropagation());
    phone.append(box);
  }
  Object.assign(box.style, { left: `${(r.x - r.w / 2) * 100}%`, top: `${(r.y - r.h / 2) * 100}%`, width: `${r.w * 100}%`, height: `${r.h * 100}%` });
}
function paintFrames() { paintLayerBox(); paintTextBox(); }
function txBoxPointer(e) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  const i = S.sel && S.sel.kind === "ov" ? S.sel.i : null, r0 = i == null ? null : S.live.textRect(i);
  if (!r0) return;
  if (claudeBusy()) return toast(BUSY, true);
  const view = $(".phone.live").getBoundingClientRect(), o0 = clone(S.plan.overlays[i]), x0 = e.clientX, y0 = e.clientY, corner = e.target.classList.contains("c");
  const d0 = Math.hypot((x0 - view.left) / view.width - r0.x, ((y0 - view.top) / view.height - r0.y) * 16 / 9) || 0.01;
  const r4 = (v) => Math.round(v * 10000) / 10000;
  let moved = false;
  const onMove = (ev) => {
    if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 3) return;
    if (!moved) { snap(); moved = true; }
    const o = S.plan.overlays[i];
    if (corner) {   // the text stays where it is; the pointer's distance from its middle says how large the letters are
      const d = Math.hypot((ev.clientX - view.left) / view.width - r0.x, ((ev.clientY - view.top) / view.height - r0.y) * 16 / 9);
      o.size = Math.round(clamp((o0.size || 1) * d / d0, 0.4, 3) * 100) / 100;
      if (RC.freeText(o0)) {   // larger letters do not push a text that was placed by hand out of the picture
        o.x = o0.x; o.y = o0.y;
        syncLive();
        const r = S.live.textRect(i);
        if (r) { o.x = r4(r.w < 0.96 ? clamp(o0.x, r.w / 2 + 0.02, 0.98 - r.w / 2) : 0.5); o.y = r4(r.h < 0.96 ? clamp(o0.y, r.h / 2 + 0.02, 0.98 - r.h / 2) : 0.5); }
      }
    } else {        // from the first move the text sits where it is put, not in one of the three fixed places
      const hw = Math.min(0.5, r0.w / 2), hh = Math.min(0.5, r0.h / 2);
      let x = r0.w < 0.96 ? clamp(r0.x + (ev.clientX - x0) / view.width, hw + 0.02, 0.98 - hw) : 0.5, y = r0.h < 0.96 ? clamp(r0.y + (ev.clientY - y0) / view.height, hh + 0.02, 0.98 - hh) : 0.5;
      if (!ev.altKey && Math.abs(x - 0.5) < 0.02) x = 0.5;   // the middle holds on a little; Alt = free
      o.x = r4(x); o.y = r4(y);
    }
    syncLive(); paintTextBox();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (moved) afterEdit({ tl: false, stage: false }); else togglePlay();
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}
function lyBoxPointer(e) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  const i = selLayer();
  if (i == null) return;
  if (claudeBusy()) return toast(BUSY, true);
  const view = $(".phone.live").getBoundingClientRect(), L0 = clone(S.plan.layers[i]), pic = layerPic(L0);
  const b0 = RCLive.math.boxOf(L0, pic), x0 = e.clientX, y0 = e.clientY, corner = e.target.classList.contains("c");
  const cx = (b0.x + b0.w / 2) / 1080, cy = (b0.y + b0.h / 2) / 1920;   // where its middle really is: the frame keeps it inside the picture
  const shape = RC.layerWhole(L0) ? (pic.w / pic.h) / (9 / 16) : 1;      // how much wider than the frame's own shape
  const r3 = (v) => Math.round(v * 1000) / 1000;
  let moved = false;
  const onMove = (ev) => {
    if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 3) return;
    if (!moved) { snap(); moved = true; }
    const L = S.plan.layers[i];
    if (corner) {   // the middle stays where it is; the corner under the pointer says how large the window is
      const px = Math.abs((ev.clientX - view.left) / view.width - cx), py = Math.abs((ev.clientY - view.top) / view.height - cy);
      Object.assign(L, { x: r3(cx), y: r3(cy), size: Math.round(clamp(2 * Math.max(px, py * shape), 0.08, 1) * 100) / 100 });
    } else {
      const hw = b0.w / 2160, hh = b0.h / 3840;
      let x = clamp(cx + (ev.clientX - x0) / view.width, hw, 1 - hw), y = clamp(cy + (ev.clientY - y0) / view.height, hh, 1 - hh);
      if (!ev.altKey) { if (Math.abs(x - 0.5) < 0.02) x = 0.5; if (Math.abs(y - 0.5) < 0.012) y = 0.5; }   // the middle holds on a little; Alt = free
      L.x = r3(x); L.y = r3(y);
    }
    paintLayerBox(); syncLive();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (moved) afterEdit({ tl: false }); else togglePlay();
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}

// ================================================================== commands
// ---- effects and voice-over: sounds heard on top of the reel
const soundLen = (file) => ((S.project.sounds || {})[file] || {}).duration || 0;
const soundName = (x) => String(x.file).replace(/\.[^.]+$/, "");
function loadSoundPeaks(file) {
  const key = "snd:" + file;
  if (S.peaks[key] || !(S.project.sounds || {})[file]) return;
  const name = S.project.name;
  S.peaks[key] = { loading: true };
  api("GET", `/api/projects/${enc()}/sound-peaks/${encodeURIComponent(file)}`).then((d) => { if (S.project && S.project.name === name) { S.peaks[key] = d; drawTracks(); } }).catch(() => {});
}
// a sound on its lane: click = select, drag = move it in time, drag an edge = trim it.
// It catches on the cuts, on the beats, on the playhead and on both ends of the reel; Alt lets it move freely.
function sndPointer(e, i) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  if (claudeBusy()) return;
  const x0 = e.clientX, A = clone(S.plan.sounds[i]), total = totalDur(S.plan), len0 = RC.soundDur(A), room = soundLen(A.file) || A.end;
  const mode = e.target.classList.contains("hdl") ? (e.target.classList.contains("l") ? "l" : "r") : "move";
  const marks = [0, total, S.playhead, ...timeline(S.plan).map((q) => q.start), ...beatsNow()];
  const near = (t, ev) => { if (ev.altKey) return t; const m = marks.reduce((b, q) => (Math.abs(q - t) < Math.abs(b - t) ? q : b)); return Math.abs(m - t) * S.pps < 7 ? m : t; };
  let snapped = false;
  const onMove = (ev) => {
    const dx = ev.clientX - x0;
    if (!snapped && Math.abs(dx) < 4) return;
    if (!snapped) { snap(); snapped = true; }
    const dt = dx / S.pps, x = S.plan.sounds[i];
    if (mode === "move") x.at = r2(clamp(near(A.at + dt, ev), 0, Math.max(0, total - len0)));
    else if (mode === "l") {   // the in-point moves with the edge: what was heard at a moment stays on that moment
      const d = clamp(near(A.at + dt, ev) - A.at, Math.max(-A.at, -A.start), len0 - RC.SOUND_MIN);
      x.at = r2(A.at + d); x.start = r2(A.start + d);
    } else {
      const d = clamp(near(A.at + len0 + dt, ev) - (A.at + len0), RC.SOUND_MIN - len0, Math.max(0, Math.min(total - A.at - len0, room - A.end)));
      x.end = r2(A.end + d);
    }
    S.sel = { kind: "snd", i };
    drawTracks();
    syncLive();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (snapped) return afterEdit();
    const x = S.plan.sounds[i];
    select({ kind: "snd", i });
    if (S.playhead < x.at || S.playhead >= x.at + RC.soundDur(x)) setPlayhead(x.at);
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}
// The settings of one sound. Where it is heard is set on its lane, by dragging it.
function soundView(i) {
  const pl = S.plan, x = pl.sounds[i], info = (S.project.sounds || {})[x.file] || {}, voice = x.kind === "voice";
  const total = totalDur(pl), len = RC.soundDur(x), room = info.duration || x.end;
  const set = (k, v) => edit((p) => (p.sounds[i][k] = v));
  const num = (k, value, step, min, max, fn) => h("input", { type: "number", step, min, max, "data-k": k, value: Number(value).toFixed(2), onchange: (e) => fn(clamp(parseFloat(e.target.value) || 0, min, max)) });
  return [
    h("div", { class: "ihead" },
      h("button", { class: "btn icon ghost", title: "חזרה לכל הקטעים (Esc)", onclick: () => select(null) }, icon("back")),
      h("h2", {}, voice ? "קריינות" : "אפקט"),
      h("span", { class: "chip one", title: x.file }, `${soundName(x)} · ${secs(len)}`),
      h("button", { class: "btn icon ghost", title: "שכפול הצליל (D)", onclick: duplicateSel }, icon("copy")),
      h("button", { class: "btn icon ghost danger", title: "מחיקת הצליל (Delete)", onclick: deleteSel }, icon("trash"))),
    h("div", { class: "why" }, voice ? "הקריינות נשמעת מעל הסרטון, והמוזיקה מונמכת מעצמה בזמן שהיא נשמעת." : "האפקט נשמע מעל הסאונד של הסרטון, מהרגע שבו הוא מונח בציר הזמן."),
    h("div", { class: "piece" },
      h("div", { class: "stack" },
        info.url ? h("audio", { class: "sndplay", controls: true, preload: "metadata", src: info.url }) : h("div", { class: "small muted" }, "קובץ הצליל לא נמצא בפרויקט."),
        h("div", { class: "small muted" }, "כדי למקם: גוררים את הצליל בפס ״צלילים״ שבציר הזמן. גרירת קצה שלו מקצרת או מאריכה אותו."),
        h("div", { class: "small muted" }, "הצליל צמוד לתמונה שמתחתיו: כשמקצרים, מזיזים או מוחקים קטעים, הוא זז איתם.")),
      h("div", { class: "stack" },
        h("div", { class: "field", "data-f": "sndkind" }, "סוג הצליל", segc([["effect", "אפקט"], ["voice", "קריינות"]], x.kind, (v) => set("kind", v))),
        slider("עוצמה", x.volume, { min: 0, max: 2, step: 0.05, k: "sndvol" }, (v) => set("volume", v)),
        slider("עמעום בכניסה וביציאה", Math.min(x.fade, len / 2), { min: 0, max: Math.max(0.05, Math.min(RC.SOUND_FADE, r2(len / 2))), step: 0.05, k: "sndfade", show: (v) => (v ? secs(v) : "ללא") }, (v) => set("fade", v)),
        h("div", { class: "grid2" },
          h("div", { class: "field" }, "נשמע מהשנייה", num("sndat", x.at, 0.05, 0, Math.max(0, total - RC.SOUND_MIN), (v) => set("at", v))),
          h("div", { class: "field" }, "אורך (שניות)", num("sndlen", len, 0.1, RC.SOUND_MIN, Math.max(RC.SOUND_MIN, room - x.start), (v) => set("end", r2(x.start + v))))),
        h("div", { class: "field" }, "מתחיל בשנייה (בקובץ הצליל)", num("sndstart", x.start, 0.05, 0, Math.max(0, x.end - RC.SOUND_MIN), (v) => set("start", v))))),
  ];
}
// a sound of the project onto the reel, from the playhead
function addSound(file, patch = {}) {
  if (claudeBusy()) return toast(BUSY, true);
  const info = (S.project.sounds || {})[file];
  if (!info) return;
  const total = totalDur(S.plan), x = { ...SOUND0, file, start: 0, end: info.duration, at: r2(clamp(S.playhead, 0, Math.max(0, total - 0.3))), ...patch };
  x.at = r2(clamp(x.at, 0, Math.max(0, total - RC.SOUND_MIN)));
  if (total - x.at < RC.SOUND_MIN) return toast("הסמן בסוף הסרטון: אין שם מקום לצליל");
  edit((p) => { p.sounds.push(x); S.sel = { kind: "snd", i: p.sounds.length - 1 }; });
  const cut = RC.soundDur(x) < info.duration - 0.05 && !patch.end;
  toast(x.kind === "voice" ? "הקריינות נוספה לסרטון" : cut ? "הצליל נוסף, וקוצר כדי להסתיים עם הסרטון" : "הצליל נוסף במקום הסמן. גוררים אותו בציר הזמן כדי למקם.");
}
async function uploadSound(f, patch) {
  const fd = new FormData(); fd.append("file", f, f.name || "sound");
  fd.append("keep", S.keepSounds && !patch ? "true" : "false");   // a file that was uploaded; a voice-over recorded here belongs to its reel
  const name = S.project.name;
  try {
    const r = await api("POST", `/api/projects/${enc()}/sounds`, fd);
    if (!S.project || S.project.name !== name) return;
    S.project.sounds = r.sounds; S.brandSounds = r.brand || S.brandSounds;
    syncLive();
    addSound(r.name, patch);
  } catch (e) { toast(e.message, true); }
}
// a sound kept from an earlier project: into this project, and onto the reel at the playhead
async function useKeptSound(file) {
  if (claudeBusy()) return toast(BUSY, true);
  const name = S.project.name;
  try {
    const r = await api("POST", `/api/projects/${enc()}/sounds/brand`, { file });
    if (!S.project || S.project.name !== name) return;
    S.project.sounds = r.sounds;
    syncLive();
    addSound(r.name);
  } catch (e) { toast(e.message, true); }
}
/* Recording a voice-over: the reel plays from the playhead without its sound (so nothing of it gets into
   the microphone) while the creator speaks over the picture. It ends at a second click, when the reel is
   paused or when it ends; the recording then lies on the reel from where it began. */
async function toggleRecord() {
  if (S.rec) return stopRecord();
  if (claudeBusy()) return toast(BUSY, true);
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) return toast("הדפדפן הזה לא תומך בהקלטה. אפשר להקליט באפליקציה אחרת ולהעלות את הקובץ.", true);
  if (liveWait()) return toast("התצוגה החיה עוד בהכנה. עוד רגע…");
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch { return toast("אין גישה למיקרופון. צריך לאשר אותה בדפדפן.", true); }
  if (!S.plan || !S.live || S.rec) { stream.getTracks().forEach((t) => t.stop()); return; }
  let mr;
  try { mr = new MediaRecorder(stream); } catch { stream.getTracks().forEach((t) => t.stop()); return toast("ההקלטה לא התחילה", true); }
  const parts = [], project = S.project.name;
  if (S.playhead >= totalDur(S.plan) - 0.3) setPlayhead(0);
  const at = r2(S.playhead);
  mr.ondataavailable = (ev) => { if (ev.data && ev.data.size) parts.push(ev.data); };
  mr.onstop = () => {
    stream.getTracks().forEach((t) => t.stop());
    if (!parts.length || !S.project || S.project.name !== project) return;
    const type = mr.mimeType || parts[0].type || "audio/webm";
    uploadSound(new File(parts, "voiceover" + (/mp4|aac/.test(type) ? ".mp4" : /ogg/.test(type) ? ".ogg" : ".webm"), { type }), { kind: "voice", at });
  };
  S.rec = { mr, at, project };
  goLive();
  S.live.hush(true);
  if (S.src && !S.src.video.paused) S.src.video.pause();
  if (!S.live.playing) S.live.play();
  mr.start();
  renderTools();
}
function stopRecord() {
  const r = S.rec;
  if (!r) return;
  S.rec = null;
  if (S.live) { if (S.live.playing) S.live.pause(); S.live.hush(false); }
  try { if (r.mr.state !== "inactive") r.mr.stop(); } catch {}
  renderTools();
}

function segAt(t) {
  const tl = timeline(S.plan);
  for (let i = tl.length - 1; i >= 0; i--) if (t >= tl[i].start && t < tl[i].start + tl[i].dur) return i;
  return -1;
}
function splitAtPlayhead() {
  const i = segAt(S.playhead);
  if (i < 0) return toast("הסמן לא עומד על קטע");
  const tl = timeline(S.plan), s = S.plan.segments[i];
  const src = s.start + (S.playhead - tl[i].start) * (s.speed || 1);
  if (src - s.start < 0.15 || s.end - src < 0.15) return toast("הסמן קרוב מדי לקצה הקטע");
  edit((p) => {
    const a = p.segments[i], b = clone(a);
    a.end = r2(src); b.start = r2(src); a.transition = "cut";
    p.segments.splice(i + 1, 0, b);
    S.sel = { kind: "seg", i: i + 1 };
  });
}
function duplicateSel() {
  if (!S.sel) return;
  if (S.sel.kind === "segs") return toast("שכפול עובד על קטע אחד");
  if (S.sel.kind === "seg") edit((p) => { const i = S.sel.i; p.segments.splice(i + 1, 0, clone(p.segments[i])); S.sel = { kind: "seg", i: i + 1 }; });
  else if (S.sel.kind === "ly") edit((p) => {   // the copy comes right after, where there is room for it
    const L = clone(p.layers[S.sel.i]), len = RC.layerDur(L);
    L.at = r2(clamp(L.at + len, 0, Math.max(0, totalDur(p) - len)));
    p.layers.push(L); S.sel = { kind: "ly", i: p.layers.length - 1 };
  });
  else if (S.sel.kind === "snd") edit((p) => {   // the copy comes right after
    const x = clone(p.sounds[S.sel.i]), len = RC.soundDur(x);
    x.at = r2(clamp(x.at + len, 0, Math.max(0, totalDur(p) - Math.min(len, 0.3))));
    p.sounds.push(x); S.sel = { kind: "snd", i: p.sounds.length - 1 };
  });
  else edit((p) => { const o = clone(p.overlays[S.sel.i]); const len = o.end - o.start; o.start = r2(o.end); o.end = r2(o.start + len); p.overlays.push(o); S.sel = { kind: "ov", i: p.overlays.length - 1 }; });
}
function deleteSel() {
  if (!S.sel) return;
  if (S.sel.kind === "segs") {   // several pieces: all of them go in one step of ⌘Z
    const idx = selIdx();
    if (idx.length >= S.plan.segments.length) return toast("חייב להישאר לפחות קטע אחד");
    edit((p) => { idx.slice().reverse().forEach((k) => p.segments.splice(k, 1)); S.sel = null; }, { dropOrphans: true });
  } else if (S.sel.kind === "seg") {
    if (S.plan.segments.length <= 1) return toast("חייב להישאר לפחות קטע אחד");
    edit((p) => p.segments.splice(S.sel.i, 1), { dropOrphans: true });
  } else if (S.sel.kind === "ly") edit((p) => { p.layers.splice(S.sel.i, 1); S.sel = null; });
  else if (S.sel.kind === "snd") edit((p) => { p.sounds.splice(S.sel.i, 1); S.sel = null; });
  else edit((p) => { p.overlays.splice(S.sel.i, 1); S.sel = null; });  // deselect before the redraw, or the next text looks selected
}
function addText() {
  const total = totalDur(S.plan), t = Math.min(S.playhead, Math.max(0, total - 1));
  edit((p) => {
    p.overlays.push({ ...TEXT0, text: "טקסט חדש", start: r2(t), end: r2(Math.min(total, t + 2.5)), position: "top", style: "label" });
    S.sel = { kind: "ov", i: p.overlays.length - 1 }; S.tool = "text";
  });
  if (S.sel && S.sel.kind === "ov") setPlayhead(ovMoment(S.plan.overlays[S.sel.i]));
}
// a moment at which a text is fully on screen (it has finished coming in), to look at it and to place it
const ovMoment = (o) => o.start + Math.min(0.4, (o.end - o.start) / 2);
// footage or an image over the picture, from the playhead. Footage covers the frame; an image starts as a small window in a corner.
function addLayer(base) {
  if (claudeBusy()) return toast(BUSY, true);
  const total = totalDur(S.plan), at = r2(clamp(S.playhead, 0, Math.max(0, total - 0.3)));
  const L = { ...LAYER0, ...base, at };
  if (L.kind === "image") Object.assign(L, { start: 0, end: 3, size: 0.3, x: 0.78, y: 0.14 });
  else { const c = S.index.clips[L.clip_id]; L.start = r2(clamp(L.start, 0, Math.max(0, c.duration - 0.2))); L.end = r2(Math.min(c.duration, L.end)); }
  L.end = r2(Math.min(L.end, L.start + (total - at)));
  if (RC.layerDur(L) < RC.LAYER_MIN) return toast("הסמן בסוף הסרטון: אין שם מקום לשכבה");
  edit((p) => { p.layers.push(L); S.sel = { kind: "ly", i: p.layers.length - 1 }; });
  toast(L.kind === "image" ? "התמונה נוספה מעל התמונה. גוררים אותה בתצוגה החיה כדי למקם." : "נוסף מעל התמונה. הקטעים שמתחת ממשיכים להישמע.");
}
// a piece put in by hand. A photo would stand still, so it comes with a slow push-in (the look tool changes it or takes it off)
function newPiece(cid, start, end) {
  const c = S.index.clips[cid];
  return { clip_id: cid, start: r2(start), end: r2(Math.min(c.duration, end)), role: "beat", reframe: "auto", keep_audio: c.has_audio,
    speed: 1, reason: "נוסף ידנית", transition: "cut", transition_duration: 0.4, zoom: c.photo ? "in" : "none", zoom_amount: c.photo ? PHOTO_ZOOM : 1.15,
    zoom_x: 0.5, zoom_y: 0.5, zooms: [], look: "none", volume: 1, levels: [] };
}
function insertPiece(cid, start, end) {
  const c = S.index.clips[cid];
  const i = segAt(S.playhead);
  const at = i < 0 ? S.plan.segments.length : i + 1;
  edit((p) => {
    p.segments.splice(at, 0, newPiece(cid, start, end));
    S.sel = { kind: "seg", i: at };
  });
  toast(`נוסף לסרטון, כקטע ${at + 1}`);
}
// dead air and "uh"s out, in the selected pieces or in the whole reel. Runs here, without Claude.
function tightenCmd() {
  if (claudeBusy()) return toast(BUSY, true);
  const sel = selIdx(), only = sel.length ? sel : null;
  const probe = RC.cleanSilences(clone(S.plan), S.index.clips, only);  // dry run on a copy: no undo step when there is nothing to do
  if (!probe.cuts) return toast(only == null ? "לא נמצאו הפסקות ארוכות או מילות מילוי" : sel.length > 1 ? "לא נמצאו בקטעים שנבחרו הפסקות ארוכות או מילות מילוי" : "לא נמצאו בקטע הזה הפסקות ארוכות או מילות מילוי");
  edit((p) => { RC.cleanSilences(p, S.index.clips, only); S.sel = null; });
  toast(`הסרטון התקצר ב-${fmt(probe.removed)} שניות (${probe.cuts === 1 ? "חיתוך אחד" : probe.cuts + " חיתוכים"}). ⌘Z מבטל.`);
}
function beatSnapCmd() {
  if (claudeBusy()) return toast(BUSY, true);
  const beats = beatsNow();
  if (beats.length < 2) return toast("לא זוהה במוזיקה קצב ברור");
  const probe = RC.snapToBeats(clone(S.plan), S.index.clips, beats);
  const skipped = probe.skipped ? ` · ${probe.skipped === 1 ? "אחד נשאר במקומו" : probe.skipped + " נשארו במקומם"}, כדי לא לחתוך מילה באמצע` : "";
  if (!probe.moved) return toast("אין חיתוכים שאפשר להזיז לקצב" + skipped);
  edit((p) => RC.snapToBeats(p, S.index.clips, beats));
  toast(`${probe.moved === 1 ? "חיתוך אחד הותאם" : probe.moved + " חיתוכים הותאמו"} לקצב` + skipped);
}

function onKey(e) {
  if (S.capOpen && e.code === "Escape") { closeCap(); return; }
  if (S.perfOpen && e.code === "Escape" && !["input", "textarea"].includes((e.target.tagName || "").toLowerCase())) { closePerf(); return; }
  if (S.plan && $("#decide")) return decideKey(e);
  if (!S.plan || !$("#tl")) return;
  const tag = (e.target.tagName || "").toLowerCase(), kind = tag === "input" ? (e.target.type || "").toLowerCase() : "";
  const mod = e.metaKey || e.ctrlKey;
  if (["input", "textarea", "select"].includes(tag) || e.target.isContentEditable) {
    if (e.code === "Escape") e.target.blur();  // first Esc leaves the field, the next one deselects
    // a slider or a switch that was just used keeps the focus, and nothing is typed into it: undo
    // and play still work from there. Its other keys stay its own.
    const free = ["range", "checkbox"].includes(kind) && ((mod && ["KeyZ", "KeyY"].includes(e.code)) || (kind === "range" && !mod && e.code === "Space"));
    if (!free) return;
  }
  if (mod && e.code === "KeyZ") { e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
  if (mod && e.code === "KeyY") { e.preventDefault(); redo(); return; }
  // the settings of a piece, onto others. Text selected on the page is copied as usual.
  if (mod && e.code === "KeyC" && !e.shiftKey && !e.altKey && selIdx().length && !String(window.getSelection() || "")) { e.preventDefault(); copySel(); return; }
  if (mod && e.code === "KeyV" && !e.shiftKey && !e.altKey && S.copied) { e.preventDefault(); pasteSel(); return; }
  if (mod) return;
  if (e.code === "Space") { e.preventDefault(); togglePlay(); }
  else if (e.code === "KeyS") { e.preventDefault(); splitAtPlayhead(); }
  else if (e.code === "KeyD") { e.preventDefault(); duplicateSel(); }
  else if (e.code === "Delete" || e.code === "Backspace") { e.preventDefault(); deleteSel(); }
  else if (e.code === "ArrowRight") { e.preventDefault(); setPlayhead(S.playhead + (e.shiftKey ? 1 : 1 / 30)); }
  else if (e.code === "ArrowLeft") { e.preventDefault(); setPlayhead(S.playhead - (e.shiftKey ? 1 : 1 / 30)); }
  else if (e.code === "Escape") { S.showKeys = false; select(null); }
}
// the decisions page has no timeline: space plays and stops, the arrows step through the reel
function decideKey(e) {
  const tag = (e.target.tagName || "").toLowerCase();
  if (["input", "textarea", "select", "button", "video"].includes(tag) || e.target.isContentEditable || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.code === "Space") { e.preventDefault(); togglePlay(); }
  else if (e.code === "ArrowRight") { e.preventDefault(); setPlayhead(S.playhead + (e.shiftKey ? 1 : 1 / 30)); }
  else if (e.code === "ArrowLeft") { e.preventDefault(); setPlayhead(S.playhead - (e.shiftKey ? 1 : 1 / 30)); }
}
window.addEventListener("resize", () => { if ($("#tl")) { applyLayout(); renderTimeline(); } });
window.addEventListener("beforeunload", () => {
  if (S.saving === "saving" && S.project && S.plan) fetch(`/api/projects/${enc()}/plan`, { method: "PUT", keepalive: true, headers: { "content-type": "application/json" }, body: JSON.stringify(S.plan) });
});
