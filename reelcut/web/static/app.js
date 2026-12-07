"use strict";
/* reelcut web editor: vanilla JS, no build step. */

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
function tc(t) { t = Math.max(0, t || 0); const m = Math.floor(t / 60); return `${String(m).padStart(2, "0")}:${(t - m * 60).toFixed(1).padStart(4, "0")}`; }

const IC = {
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
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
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
  back: '<path d="M9 18l6-6-6-6"/>',
  eye: '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 1v4M12 19v4M1 12h4M19 12h4"/>',
  wand: '<path d="M15 4V2M15 16v-2M8 9h2M20 9h2M17.8 11.8 19 13M17.8 6.2 19 5M12.2 6.2 11 5M3 21l9-9"/>',
  beat: '<path d="M2 12h4l3-8 4 16 3-8h6"/>',
  up: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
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
function interp(points, t) {
  if (!points.length) return 0.5;
  if (t <= points[0][0]) return points[0][1];
  for (let k = 1; k < points.length; k++) if (t <= points[k][0]) { const [t0, x0] = points[k - 1], [t1, x1] = points[k]; return x0 + (x1 - x0) * (t - t0) / Math.max(1e-6, t1 - t0); }
  return points[points.length - 1][1];
}
function sw(label, checked, onChange) {
  return h("label", { class: "switch" }, h("input", { type: "checkbox", checked, onchange: (e) => onChange(e.target.checked) }), h("span", { class: "knob" }), h("span", {}, label));
}

// ================================================================== vocab
const ROLES = { hook: "הוק", beat: "ביט", payoff: "שיא", cta: "קריאה לפעולה", broll: "B-roll" };
const REFRAME = { auto: "פנים (אוטו)", left: "שמאל", center: "מרכז", right: "ימין", track: "מעקב פריט" };
const ZOOMS = { none: "ללא", punch: "פאנץ'", in: "זום פנימה", out: "זום החוצה" };
const LOOKS = {
  none: ["ללא", "none"], warm: ["חם", "sepia(.22) saturate(1.15) hue-rotate(-6deg)"], cool: ["קר", "saturate(.9) hue-rotate(12deg) brightness(1.03)"],
  bw: ["שחור-לבן", "grayscale(1) contrast(1.12)"], vivid: ["חי", "saturate(1.45) contrast(1.08)"],
  cinematic: ["קולנועי", "contrast(1.12) saturate(.85) hue-rotate(-10deg) brightness(.96)"], vintage: ["וינטג'", "sepia(.45) contrast(.92) brightness(1.06) saturate(.85)"],
};
const TRANS = {
  cut: ["│", "חיתוך"], fade: ["◐", "עמעום"], dissolve: ["▒", "המסה"], fadeblack: ["■", "דרך שחור"], fadewhite: ["□", "דרך לבן"],
  slideleft: ["←", "החלקה"], slideright: ["→", "החלקה"], slideup: ["↑", "החלקה"], slidedown: ["↓", "החלקה"],
  wipeleft: ["◧", "מחיקה"], wiperight: ["◨", "מחיקה"], zoomin: ["⊕", "זום"], circleopen: ["◯", "עיגול"], pixelize: ["▦", "פיקסלים"], hblur: ["≋", "טשטוש"],
};
const POS = { top: "למעלה", center: "מרכז", bottom: "למטה" };
const OSTYLE = { hook: "כותרת", label: "תווית", cta: "קריאה לפעולה" };
const ANIMS = { fade: "עמעום", pop: "קפיצה", slide: "החלקה", none: "ללא" };
const JOBNAME = { analyze: "מנתח חומר", plan: "Claude עורך", revise: "Claude עורך", review: "Claude בודק את העריכה", hooks: "Claude מחפש פתיחות",
  preview: "מרנדר תצוגה", render: "מרנדר סופי", learn: "לומד את הסגנון", export: "מכין ייצוא" };
const CLAUDE_EDITS = ["plan", "revise", "review"];  // jobs that replace the plan when they finish
const CAP_PRESETS = [
  ["קלאסי", { size: 84, color: "#FFFFFF", highlight: "#FFE500", position: "bottom", box: false, max_words: 3 }],
  ["מילה-מילה", { size: 112, color: "#FFFFFF", highlight: "#FFE500", position: "center", box: false, max_words: 1 }],
  ["נקי", { size: 68, color: "#FFFFFF", highlight: "#FFFFFF", position: "bottom", box: true, max_words: 4 }],
  ["ניאון", { size: 92, color: "#FFFFFF", highlight: "#00E5FF", position: "bottom", box: false, max_words: 2 }],
];
const CATS = { pacing: "קצב", structure: "מבנה", hook: "הוק", text: "טקסט", captions: "כתוביות", look: "מראה", transitions: "מעברים", audio: "סאונד", length: "אורך", other: "כללי" };
const PERF = { views: "צפיות", reach: "חשיפה", likes: "לייקים", comments: "תגובות", saves: "שמירות", shares: "שיתופים", follows: "עוקבים חדשים", avg_watch_s: "צפייה ממוצעת (ש')" };

// ================================================================== timing (timing.js mirrors plan.py)
const { outDur, transAt, timeline, totalDur } = RC;
function normalize(pl) {
  for (const s of pl.segments) { s.transition ??= "cut"; s.transition_duration ??= 0.4; s.zoom ??= "none"; s.look ??= "none"; s.volume ??= 1; }
  for (const o of pl.overlays) o.animation ??= "fade";
  pl.fade_in ??= false; pl.fade_out ??= false;
  return pl;
}

// ================================================================== state
const S = {
  project: null, index: null, plan: null, sel: null, inspTab: "clip", panel: "chat",
  hist: [], fut: [], manual: false, saveT: null, saving: false,
  pps: null, playhead: 0, job: null, pollTimer: null, playerTab: null, showLog: false,
  renderKey: null,                                   // fingerprint of the saved edit; a render is fresh when it carries the same one
  draft: { chat: "", settings: null, perf: null },   // what the user typed and did not send/save yet
  music: null, peaks: {}, brand: null, csv: null, trk: null, preRevise: null, styleT: null,
};

window.addEventListener("hashchange", route);
document.addEventListener("keydown", onKey);
route();

function route() {
  clearInterval(S.pollTimer);
  const m = location.hash.match(/^#\/p\/(.+)$/);
  if (m) return openProject(decodeURIComponent(m[1]));
  if (location.hash === "#/style") return renderStyle();
  renderHome();
}

function topbar(...mid) {
  return h("div", { class: "topbar" },
    h("a", { class: "logo", href: "#/" }, h("span", {}, "reel"), "cut"),
    ...mid,
    h("div", { class: "grow" }),
    h("a", { class: "btn ghost sm", href: "#/style", title: "פרופיל הסגנון שלך" }, icon("spark"), "הסגנון שלי"));
}

// ================================================================== home
async function renderHome() {
  S.project = null;
  const app = $("#app");
  fill(app, topbar(), h("div", { class: "page" }, h("div", { class: "muted" }, "טוען…")));
  let projects = [];
  try { projects = await api("GET", "/api/projects"); } catch (e) { toast(e.message, true); }
  fill($(".page"), 
    h("h1", {}, "מחומר גלם לרילז"),
    newProjectForm(),
    projects.length ? h("div", { class: "projects" }, projects.map((p) =>
      h("a", { class: "pcard", href: `#/p/${encodeURIComponent(p.name)}` },
        h("div", { class: "thumb", style: p.thumb ? { backgroundImage: `url("${p.thumb}")` } : {} }),
        h("div", { class: "body" }, h("strong", {}, p.name), h("div", { class: "brief" }, p.brief),
          h("div", { class: "row" },
            p.job && p.job.status === "running" ? h("span", { class: "chip warn" }, JOBNAME[p.job.kind] + "…") :
              p.outputs.final ? h("span", { class: "chip ok" }, "מוכן") : p.has_plan ? h("span", { class: "chip" }, "בעריכה") : h("span", { class: "chip" }, "חדש")))))) : null);
}

function newProjectForm() {
  let files = [];
  const list = h("div", { class: "row", style: { justifyContent: "center", marginTop: "8px" } });
  const input = h("input", { type: "file", multiple: true, accept: "video/*", class: "hidden", onchange: () => add(input.files) });
  const drop = h("div", { class: "drop", onclick: () => input.click() }, h("div", {}, "גררו לכאן סרטונים או לחצו לבחירה"), list, input);
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => add(e.dataTransfer.files));
  function add(fl) {
    files = files.concat([...fl].filter((f) => f.type.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi|mts)$/i.test(f.name)));
    fill(list, ...files.map((f, i) => h("span", { class: "chip" }, `${f.name} · ${(f.size / 1e6).toFixed(0)}MB`,
      h("a", { href: "#", onclick: (e) => { e.preventDefault(); e.stopPropagation(); files.splice(i, 1); add([]); } }, "✕"))));
  }
  const name = h("input", { placeholder: "שם (באנגלית)", class: "ltr", dir: "ltr" });
  const brief = h("textarea", { rows: 3, placeholder: "מה הרעיון? הסיפור, הקהל, האווירה, איך זה נגמר" });
  const length = h("input", { type: "number", min: 5, max: 90, placeholder: "אורך (שניות)" });
  const lang = h("select", {}, Object.entries({ he: "עברית", en: "English", ar: "العربية", ru: "Русский" }).map(([v, l]) => h("option", { value: v }, l)));
  const prog = h("div", { class: "progress hidden" }, h("div"));
  const submit = h("button", { class: "btn primary", type: "submit" }, "צור פרויקט");
  return h("form", { class: "card", onsubmit: (e) => {
    e.preventDefault();
    const n = name.value.trim();
    if (!/^[\w\-]{1,60}$/u.test(n)) return toast("שם: אותיות, ספרות, '-' או '_' בלבד", true);
    if (!brief.value.trim()) return toast("כתבו את הרעיון", true);
    if (!files.length) return toast("בחרו לפחות סרטון אחד", true);
    const fd = new FormData();
    fd.append("name", n); fd.append("brief", brief.value); fd.append("lang", lang.value);
    if (length.value) fd.append("length", length.value);
    files.forEach((f) => fd.append("files", f));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/projects");
    prog.classList.remove("hidden"); submit.disabled = true;
    xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) prog.firstChild.style.width = (100 * ev.loaded / ev.total) + "%"; };
    xhr.onload = () => {
      submit.disabled = false;
      let data = null; try { data = JSON.parse(xhr.responseText); } catch {}
      if (xhr.status >= 300) { prog.classList.add("hidden"); return toast((data && data.detail) || "ההעלאה נכשלה", true); }
      location.hash = `#/p/${encodeURIComponent(n)}`;
    };
    xhr.onerror = () => { submit.disabled = false; toast("ההעלאה נכשלה", true); };
    xhr.send(fd);
  } },
    h("div", { class: "newform" },
      name, h("div", { class: "row" }, h("div", { class: "grow" }, length), h("div", { class: "grow" }, lang)),
      h("div", { class: "full" }, brief), h("div", { class: "full" }, drop), h("div", { class: "full" }, prog),
      h("div", { class: "full row" }, submit)));
}

// ================================================================== style profile page
async function renderStyle() {
  S.project = null;
  const app = $("#app");
  fill(app, topbar(h("span", { class: "muted" }, "/"), h("span", { class: "crumb" }, "הסגנון שלי")), h("div", { class: "page" }, "טוען…"));
  let prof;
  try { prof = await api("GET", "/api/profile"); } catch (e) { return toast(e.message, true); }
  const page = $(".page");
  const draw = () => {
    const summary = h("textarea", { rows: 3, value: prof.summary || "", placeholder: "עוד אין תיאור. הוא ייכתב אחרי הרינדור הסופי הראשון.", oninput: (e) => (prof.summary = e.target.value) });
    const newRule = h("input", { placeholder: "הוסף כלל משלך, למשל: תמיד לפתוח בשוט של הפנים שלי" });
    fill(page, 
      h("div", { class: "row" }, h("h1", { class: "grow" }, "הסגנון שלי"),
        sw("ללמוד ולהשתמש בפרופיל", prof.enabled !== false, (v) => { prof.enabled = v; })),
      h("p", { class: "muted", style: { margin: 0 } }, "בכל רינדור סופי Claude משווה את העריכה הראשונה שלו למה שאישרת, ומעדכן כאן את הכללים. הכללים משמשים בכל עריכה חדשה."),
      h("div", { class: "card stack" }, h("h2", {}, "טביעת האצבע"), summary),
      h("div", { class: "card" },
        h("div", { class: "row", style: { marginBottom: "6px" } }, h("h2", { class: "grow" }, "כללים"), h("span", { class: "small muted" }, `נלמד מ-${(prof.learned || []).length} פרויקטים`)),
        (prof.rules || []).length ? prof.rules.map((r, i) => h("div", { class: "rule" },
          h("input", { value: r.text, onchange: (e) => { r.text = e.target.value; r.source = "user"; } }),
          h("select", { class: "catsel", onchange: (e) => (r.category = e.target.value) }, Object.entries(CATS).map(([v, l]) => h("option", { value: v, selected: (r.category || "other") === v }, l))),
          r.source === "user" ? h("span", { class: "chip ok", title: "כלל שכתבת או ערכת: הלמידה לא תמחק אותו" }, "שלך") :
            h("span", { class: "dots", title: `ביטחון ${r.confidence}/5` }, [1, 2, 3, 4, 5].map((k) => h("i", { class: k <= (r.confidence || 1) ? "on" : "" }))),
          h("button", { class: "btn icon ghost danger", title: "מחק", onclick: () => { prof.rules.splice(i, 1); draw(); } }, icon("x")))) :
          h("p", { class: "muted" }, "עוד אין כללים."),
        h("div", { class: "row", style: { marginTop: "10px" } }, h("div", { class: "grow" }, newRule),
          h("button", { class: "btn sm", onclick: () => { if (!newRule.value.trim()) return; (prof.rules ||= []).push({ text: newRule.value.trim(), category: "other", confidence: 5, source: "user" }); draw(); } }, icon("plus"), "הוסף"))),
      h("div", { class: "card stack" }, h("h2", {}, "ערכת המותג"),
        prof.brand ? h("div", { class: "row" }, capPreview(prof.brand),
          h("span", { class: "small muted grow" }, `${prof.brand.font} · גודל ${prof.brand.size} · ${prof.brand.max_words} מילים בשורה. כל פרויקט חדש מתחיל מהסגנון הזה.`),
          h("button", { class: "btn sm ghost danger", onclick: async () => { try { prof = await api("PUT", "/api/profile/brand", { style: null }); draw(); } catch (e) { toast(e.message, true); } } }, "הסר")) :
          h("p", { class: "muted", style: { margin: 0 } }, "עוד לא נשמרה. מעצבים את הכתוביות בתוך פרויקט (לחיצה על רקע ציר הזמן ‹ סגנון הכתוביות) ולוחצים \"שמור כערכת המותג שלי\".")),
      h("div", { class: "card stack" }, h("h2", {}, "תובנות מהביצועים"),
        (prof.insights || []).length ? prof.insights.map((t) => h("div", { class: "insight" }, t)) :
          h("p", { class: "muted", style: { margin: 0 } }, "מכניסים מספרים (צפיות, שמירות…) בלשונית \"פוסט\" של כל פרויקט, ואחרי כמה רילז יופיעו כאן תובנות.")),
      h("div", { class: "row" }, h("button", { class: "btn primary", onclick: async () => {
        try { prof = await api("PUT", "/api/profile", { enabled: prof.enabled !== false, summary: prof.summary || "", rules: prof.rules || [] }); toast("נשמר"); draw(); } catch (e) { toast(e.message, true); }
      } }, "שמור")));
  };
  draw();
}

// ================================================================== project load
const enc = () => encodeURIComponent(S.project.name);

async function openProject(name) {
  try {
    const p = await api("GET", `/api/projects/${encodeURIComponent(name)}`);
    const switching = !S.project || S.project.name !== name;
    S.project = p;
    S.renderKey = p.render_key;
    S.index = p.analyzed ? await api("GET", `/api/projects/${encodeURIComponent(name)}/index`) : null;
    S.plan = p.plan ? normalize(clone(p.plan)) : null;
    if (switching) {  // nothing of the previous project may leak into this one
      Object.assign(S, { hist: [], fut: [], sel: null, pps: null, playhead: 0, manual: false, saving: false, panel: "chat", inspTab: "clip",
        playerTab: null, preRevise: null, draft: { chat: "", settings: null, perf: null }, music: null, peaks: {}, csv: null, trk: null });
      api("GET", "/api/profile").then((prof) => { S.brand = prof.brand || null; }).catch(() => {});
    }
    fixSel();
    S.job = p.job;
    renderProject();
    loadMusic();
    if (running()) poll();
  } catch (e) {
    toast(e.message, true);
    fill($("#app"), topbar(), h("div", { class: "center-card" }, h("p", {}, e.message), h("a", { class: "btn", href: "#/" }, "חזרה")));
  }
}

// refresh server data without touching the plan being edited
async function refreshMeta() {
  const p = await api("GET", `/api/projects/${enc()}`);
  S.project = p;
  S.renderKey = p.render_key;
  renderTop(); renderViewer(); renderPanel();
  loadMusic();
}

// waveform and beats of the music track (computed once on the server, then cached)
async function loadMusic() {
  const p = S.project;
  if (!p || !p.music) { S.music = null; return; }
  if (S.music && S.music.file === p.music) return;
  S.music = { file: p.music, beats: [], peaks: [], duration: 0, loading: true };
  try {
    const d = await api("GET", `/api/projects/${encodeURIComponent(p.name)}/music-analysis`);
    if (S.project && S.project.name === p.name && S.project.music === p.music) { S.music = { file: p.music, ...d }; renderTimeline(); }
  } catch { /* the track still plays in the render; only the drawing is missing */ }
}
function loadPeaks(cid) {
  if (S.peaks[cid]) return;
  const name = S.project.name;
  S.peaks[cid] = { loading: true };
  api("GET", `/api/projects/${enc()}/peaks/${cid}`).then((d) => { if (S.project && S.project.name === name) { S.peaks[cid] = d; drawTracks(); } }).catch(() => {});
}
const useMusic = () => !!S.project.music && S.project.use_music !== false;
const beatsNow = () => (useMusic() && S.music && S.music.beats.length > 1 ? RC.loopBeats(S.music, totalDur(S.plan)) : []);

// S.starting covers the moment between a click and the server's answer, so two jobs are never started at once
const running = () => !!S.starting || (!!S.job && S.job.status === "running");
const jobIs = (...kinds) => !!S.job && S.job.status === "running" && kinds.includes(S.job.kind);
const claudeBusy = () => jobIs(...CLAUDE_EDITS);
function fixSel() {
  if (!S.plan || !S.sel) return;
  if (S.sel.kind === "seg" && S.sel.i >= S.plan.segments.length) S.sel = S.plan.segments.length ? { kind: "seg", i: S.plan.segments.length - 1 } : null;
  if (S.sel && S.sel.kind === "ov" && S.sel.i >= S.plan.overlays.length) S.sel = null;
}

// ================================================================== project layout
function renderProject() {
  const p = S.project;
  const app = $("#app");
  const top = h("div", { id: "top" });
  if (!p.analyzed || !S.plan) {
    fill(app, top, onboarding());
  } else {
    fill(app, top,
      h("div", { class: "editor" },
        h("aside", { class: "panel", id: "panel" }),
        h("section", { class: "viewer", id: "viewer" }),
        h("section", { class: "insp", id: "insp" }),
        h("section", { class: "tlwrap", id: "tl" })));
    renderViewer(); renderPanel(); renderInspector(); renderTimeline();
  }
  renderTop();
}

function onboarding() {
  const p = S.project;
  if (!p.analyzed) {
    return h("div", { class: "center-card" }, h("h1", {}, "ניתוח החומר"),
      h("p", {}, `${p.clips} קליפים. תמלול, שוטים ופריימים, על המחשב שלך.`),
      h("button", { class: "btn primary", disabled: running(), onclick: () => startJob("analyze") }, running() ? "מנתח…" : "נתח את החומר"));
  }
  const err = (p.chat || []).filter((m) => m.error).slice(-1)[0];
  return h("div", { class: "center-card" }, h("h1", {}, "העריכה הראשונה"),
    h("p", {}, "Claude יצפה בחומר, יקרא את הרעיון ויבנה עריכה."),
    err ? h("p", { style: { color: "var(--err)" } }, err.text) : null,
    h("button", { class: "btn primary", disabled: running(), onclick: () => startJob("plan") }, running() ? "Claude עורך…" : "צור עריכה"));
}

function renderTop() {
  const top = $("#top");
  if (!top) return;
  const p = S.project, o = p.outputs, has = !!S.plan && p.analyzed;
  let pill = null;
  if (S.job && (S.job.status === "running" || S.job.status === "error")) {
    const r = S.job.status === "running";
    pill = h("div", { class: "jobpill" + (r ? "" : " err"), onclick: (e) => { if (e.target.closest(".joblog")) return; S.showLog = !S.showLog; renderTop(); } },
      r ? h("span", { class: "spinner" }) : icon("x"),
      r ? (JOBNAME[S.job.kind] || S.job.kind) + "…" : "נכשל: " + (JOBNAME[S.job.kind] || ""),
      r ? h("span", { class: "jobline", id: "jobline" }, S.job.logs[S.job.logs.length - 1] || "") : null,
      S.showLog ? h("div", { class: "joblog", id: "joblog" }, S.job.error ? h("div", { style: { color: "var(--err)" } }, S.job.error, "\n\n") : null, S.job.logs.join("\n")) : null);
  }
  top.replaceWith(h("div", { id: "top" }, topbar(
    h("span", { class: "muted" }, "/"), h("span", { class: "crumb" }, p.name),
    h("span", { class: "savestate", id: "savestate" }),
    h("div", { class: "grow" }), pill, h("div", { class: "grow" }),
    has ? h("button", { class: "btn sm", disabled: running(), onclick: () => doRender(true), title: "תצוגה מקדימה מהירה" }, icon("play"), "תצוגה") : null,
    has ? h("button", { class: "btn sm primary", disabled: running(), onclick: () => doRender(false) }, "רנדר סופי") : null,
    o.final ? h("a", { class: "btn sm icon", href: o.final.url, download: `${p.name}.mp4`, title: "הורדת הרילז" }, icon("down")) : null)));
  setSaveState();
}

function setSaveState(state) {
  const el = $("#savestate");
  if (!el) return;
  if (state) S.saving = state;
  el.textContent = S.saving === "saving" ? "שומר…" : S.saving === "error" ? "השמירה נכשלה" : S.saving === "saved" ? "נשמר" : "";
}

// ================================================================== viewer
function isStale() {
  const out = S.project.outputs[S.playerTab];
  return !!out && !!S.renderKey && out.key !== S.renderKey;
}
// the badge is toggled in place: redrawing the viewer would restart the video
function updateStale() { const el = $("#stale"); if (el) el.hidden = !isStale(); }
function setRenderKey(k) { if (k) { S.renderKey = k; updateStale(); } }
function renderViewer() {
  const v = $("#viewer");
  if (!v) return;
  const o = S.project.outputs;
  const avail = ["preview", "final"].filter((k) => o[k]);
  if (!S.playerTab || !o[S.playerTab]) S.playerTab = avail.sort((a, b) => o[b].mtime - o[a].mtime)[0] || null;
  const out = S.playerTab ? o[S.playerTab] : null;
  let video = null;
  if (out) {
    video = h("video", { id: "player", src: `${out.url}?v=${out.mtime}`, controls: true, playsinline: true });
    video.addEventListener("timeupdate", () => { if (!S.scrubbing) setPlayhead(video.currentTime, false); });
    video.addEventListener("play", () => { const tick = () => { if (video.paused) return; setPlayhead(video.currentTime, false); requestAnimationFrame(tick); }; tick(); updatePlayBtn(); });
    video.addEventListener("pause", updatePlayBtn);
  }
  fill(v,
    h("div", { class: "phone" },
      h("div", { class: "stale", id: "stale", hidden: !isStale() }, h("button", { disabled: running(), onclick: () => doRender(true) }, "העריכה השתנתה · רענן תצוגה")),
      video || h("div", { class: "empty" }, "עוד אין תצוגה", h("button", { class: "btn sm", disabled: running(), onclick: () => doRender(true) }, icon("play"), "צור תצוגה מקדימה"))),
    avail.length > 1 ? segc({ preview: "תצוגה", final: "סופי" }, S.playerTab, (k) => { S.playerTab = k; renderViewer(); }) : null);
}
const player = () => $("#player");

// ================================================================== panel
const PANELS = { chat: ["chat", "שיחה"], media: ["film", "חומר"], post: ["post", "פוסט"], settings: ["sliders", "הגדרות"], versions: ["clock", "גרסאות"] };
function renderPanel() {
  const el = $("#panel");
  if (!el) return;
  const m0 = $(".msgs", el), atEnd = !m0 || m0.scrollTop + m0.clientHeight >= m0.scrollHeight - 40, top0 = m0 ? m0.scrollTop : 0;
  keepFocus(el, () => {
    const body = S.panel === "chat" ? chatPanel() : S.panel === "media" ? mediaPanel() : S.panel === "post" ? postPanel() : S.panel === "settings" ? settingsPanel() : versionsPanel();
    fill(el,
      h("div", { class: "ptabs" }, Object.entries(PANELS).map(([k, [ic, l]]) => h("button", { class: S.panel === k ? "on" : "", onclick: () => { S.panel = k; renderPanel(); } }, icon(ic), l))),
      S.panel === "chat" ? body : h("div", { class: "pbody" }, body));
  });
  const m = S.panel === "chat" ? $(".msgs", el) : null;
  if (m) m.scrollTop = atEnd ? m.scrollHeight : top0;
}

function chatPanel() {
  const msgs = S.project.chat || [];
  const input = h("textarea", { rows: 1, "data-k": "chat", placeholder: "מה לשנות? או לשאול משהו…", value: S.draft.chat });
  const grow = () => { input.style.height = "auto"; input.style.height = Math.min(140, input.scrollHeight) + "px"; };
  input.addEventListener("input", () => { S.draft.chat = input.value; grow(); });
  requestAnimationFrame(grow);
  const send = async () => {
    const t = input.value.trim();
    if (!t) return;
    if (running()) return toast(`${(S.job && S.job.status === "running" && JOBNAME[S.job.kind]) || "תהליך אחר"} עדיין רץ. ההודעה מחכה בתיבה, שלחו כשיסתיים.`);
    S.draft.chat = "";
    const ok = await startJob("revise", { instruction: t }, () => { S.project.chat = [...(S.project.chat || []), { role: "user", text: t }]; });
    if (!ok) { S.draft.chat = t; renderPanel(); }
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  const sugg = ["תקצר את הפתיחה", "קצב מהיר יותר", "תוסיף הוק חזק", "מה אפשר לשפר?"];
  const lastHooks = S.project.hooks ? S.project.hooks.ts : null;
  return h("div", { class: "chatwrap" },
    h("div", { class: "msgs" },
      msgs.length ? msgs.map((m) => h("div", { class: "msg " + (m.role === "user" ? "user" : "ai") + (m.error ? " err" : "") },
        m.role !== "user" ? h("div", { class: "who" }, "Claude",
          m.review ? h("span", { class: "chip" }, "ביקורת") : null,
          m.version ? h("span", { class: "chip ok ltr" }, m.version) : m.hooks ? null : m.changed === false ? h("span", { class: "chip" }, "בלי שינוי") : null) : null,
        m.text,
        m.hooks && m.hooks === lastHooks ? hookCards() : null)) : h("div", { class: "muted small", style: { textAlign: "center", marginTop: "20px" } }, "כתבו ל-Claude מה לשנות"),
      claudeBusy() || jobIs("hooks") ? h("div", { class: "typing" }, h("i"), h("i"), h("i")) : null),
    h("div", { class: "composer" },
      h("div", { class: "sugg" },
        h("button", { class: "act", disabled: running(), title: "Claude יציע שלוש פתיחות שונות מהחומר, לבחירה", onclick: () => startJob("hooks") }, icon("spark", 12), "3 פתיחות"),
        h("button", { class: "act", disabled: running(), title: "Claude יצפה בתצוגה המקדימה ויתקן מה שלא עובד על המסך", onclick: () => startJob("review") }, icon("eye", 12), "ביקורת"),
        msgs.length < 3 ? sugg.map((t) => h("button", { onclick: () => { input.value = S.draft.chat = t; input.focus(); grow(); } }, t)) : null),
      h("div", { class: "box" }, input, h("button", { class: "btn icon primary", onclick: send, title: "שלח (Enter)" }, icon("send")))));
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
        h("div", { class: "small muted" }, `${fmt(len)} ש'`, o.overlay && o.overlay.text ? ` · "${o.overlay.text}"` : ""),
        h("div", { class: "small" }, o.why),
        hk.applied === k ? h("span", { class: "chip ok" }, "נבחרה") : h("button", { class: "btn sm", disabled: running(), onclick: () => applyHook(k) }, "החל")));
  }));
}
async function applyHook(k) {
  try {
    const manual = S.manual;
    await flushSave(manual);
    if (manual) S.manual = false;
    const pre = JSON.stringify(S.plan);
    const r = await api("POST", `/api/projects/${enc()}/hooks/apply`, { option: k });
    await openProject(S.project.name);
    S.hist.push(pre); S.fut = [];  // Ctrl+Z brings the previous opening back
    S.sel = null;
    renderTimeline(); renderInspector();
    toast(`הפתיחה הוחלפה (${r.version}). רעננו את התצוגה כדי לראות.`);
  } catch (e) { toast(e.message, true); }
}

function mediaPanel() {
  if (!S.index) return h("p", { class: "muted" }, "החומר עוד לא נותח");
  return Object.entries(S.index.clips).map(([cid, c]) => h("div", { class: "mclip" },
    h("div", { class: "row" }, h("strong", {}, cid), h("span", { class: "small muted grow" }, `${c.file} · ${fmt(c.duration)}s`),
      (S.project.clip_info[cid] || {}).hdr ? h("span", { class: "chip", title: "צולם ב-HDR (אייפון). הצבעים מומרים אוטומטית כדי שלא ייצאו דהויים." }, "HDR") : null,
      (S.project.targets || {})[cid] ? h("span", { class: "chip", title: "סומן בקליפ הזה פריט למעקב" }, icon("target", 11), "מעקב") : null),
    h("div", { class: "mframes" }, c.frames.map((f) => h("div", { class: "mframe" + (f.weak ? " weak" : ""), title: "הוסף אחרי הסמן", onclick: () => insertAtPlayhead(cid, f.t, f.t + 2) },
      h("img", { src: f.url, loading: "lazy" }), h("span", { class: "t" }, fmt(f.t))))),
    c.lines && c.lines.length ? h("details", {}, h("summary", { class: "small muted", style: { marginTop: "6px", cursor: "pointer" } }, "תמלול"),
      h("div", { class: "lines" }, c.lines.map((l) => h("div", { class: "line", onclick: () => insertAtPlayhead(cid, Math.max(0, l.start - 0.05), l.end + 0.1) },
        h("span", { class: "ts" }, fmt(l.start)), h("span", {}, l.text))))) : null));
}

function postPanel() {
  const pl = S.plan, o = S.project.outputs;
  const perf = S.draft.perf || (S.draft.perf = { ...(S.project.performance || {}) });
  const savePerf = () => api("PUT", `/api/projects/${enc()}/performance`, perf).then((r) => { S.project.performance = r; S.draft.perf = null; });
  const csvIn = h("input", { type: "file", accept: ".csv,.tsv,.txt,text/csv", class: "hidden", onchange: async () => {
    const fd = new FormData(); fd.append("file", csvIn.files[0]);
    try {
      const r = await api("POST", `/api/projects/${enc()}/performance/import`, fd);
      if (r.rows.length === 1) pickCsv(r.rows[0]); else { S.csv = r.rows; renderPanel(); }
    } catch (e) { toast(e.message, true); }
  } });
  const stale = o.export && S.renderKey && o.export.key !== S.renderKey;
  return h("div", { class: "stack" },
    h("div", { class: "field" }, "טקסט לפוסט", h("textarea", { rows: 4, "data-k": "igcap", value: pl.ig_caption, onchange: (e) => edit((p) => (p.ig_caption = e.target.value), { tl: false, insp: false }) })),
    h("div", { class: "field" }, "האשטגים", h("input", { "data-k": "tags", value: pl.hashtags.join(" "), onchange: (e) => edit((p) => (p.hashtags = e.target.value.split(/[\s,]+/).filter(Boolean)), { tl: false, insp: false }) })),
    h("div", { class: "row" }, h("div", { class: "field grow" }, "קאבר (שנייה)", h("input", { type: "number", step: 0.1, value: fmt(pl.cover_time), onchange: (e) => edit((p) => (p.cover_time = +e.target.value || 0), { tl: false, insp: false }) })),
      h("button", { class: "btn sm", style: { alignSelf: "end" }, onclick: () => { edit((p) => (p.cover_time = r2(S.playhead)), { tl: false, insp: false }); renderPanel(); } }, "מהסמן")),
    o.final ? h("div", { class: "row" },
      h("a", { class: "btn sm", href: o.final.url, download: `${S.project.name}.mp4` }, icon("down"), "רילז"),
      o.cover ? h("a", { class: "btn sm", href: o.cover.url, download: "" }, icon("down"), "קאבר") : null,
      o.post ? h("a", { class: "btn sm", href: o.post.url, target: "_blank" }, "טקסט") : null) : null,

    h("h3", {}, "המשך עריכה בתוכנה אחרת"),
    h("div", { class: "row" },
      h("button", { class: "btn sm", disabled: running(), onclick: () => startJob("export") }, icon("up"), o.export ? "ייצא מחדש" : "ייצא"),
      o.export ? h("a", { class: "btn sm", href: o.export.url, download: `${S.project.name}_export.zip` }, icon("down"), "הורד ZIP") : null,
      stale ? h("span", { class: "chip warn" }, "העריכה השתנתה מאז") : null),
    h("p", { class: "small muted", style: { margin: 0 } }, "בחבילה: ציר זמן ל-Premiere ול-DaVinci (חיתוכים בלבד), כל שוט כקובץ אנכי מוכן לגרירה ל-CapCut, וכתוביות SRT."),

    h("h3", {}, "ביצועים אחרי פרסום"),
    S.csv ? h("div", { class: "csvlist" },
      h("div", { class: "row small muted" }, h("span", { class: "grow" }, "איזו שורה היא הרילז הזה?"), h("a", { href: "#", onclick: (e) => { e.preventDefault(); S.csv = null; renderPanel(); } }, "ביטול")),
      S.csv.map((row) => h("div", { class: "line", onclick: () => pickCsv(row) },
        h("span", { class: "ts" }, (row.date || "").slice(0, 10)), h("span", { class: "grow" }, row.label || "(בלי תיאור)"),
        h("span", { class: "small muted" }, row.numbers.views != null ? `${row.numbers.views.toLocaleString()} צפיות` : "")))) : null,
    h("div", { class: "grid2" }, Object.entries(PERF).map(([k, l]) => h("div", { class: "field" }, l,
      h("input", { type: "number", min: 0, step: k === "avg_watch_s" ? 0.1 : 1, "data-k": "perf-" + k, value: perf[k] ?? "", oninput: (e) => (perf[k] = e.target.value === "" ? null : +e.target.value) })))),
    h("div", { class: "row" },
      h("button", { class: "btn sm", onclick: () => savePerf().then(() => toast("נשמר")).catch((e) => toast(e.message, true)) }, "שמור מספרים"),
      h("button", { class: "btn sm", title: "קובץ CSV מ-Meta Business Suite או מכל טבלה עם עמודות צפיות, לייקים, שמירות…", onclick: () => csvIn.click() }, icon("up"), "ייבוא מ-CSV"), csvIn,
      h("button", { class: "btn sm", disabled: running(), onclick: async () => { try { await savePerf(); } catch (e) { return toast(e.message, true); } startJob("learn"); } }, icon("spark"), "למד מהתוצאות")));
}
function pickCsv(row) {
  S.draft.perf = { ...(S.draft.perf || {}), ...row.numbers };
  if (row.permalink) S.draft.perf.url = row.permalink;
  S.csv = null;
  renderPanel();
  toast("המספרים מולאו. בדקו אותם ולחצו \"שמור מספרים\".");
}

function settingsPanel() {
  const p = S.project;
  const d = S.draft.settings || (S.draft.settings = { brief: p.brief, len: p.target_len || "" });
  const put = async (body, msg) => {
    try { const r = await api("PUT", `/api/projects/${enc()}/settings`, body); setRenderKey(r.render_key); if (msg) toast(msg); return true; } catch (e) { toast(e.message, true); return false; }
  };
  const musicIn = h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async () => {
    const fd = new FormData(); fd.append("file", musicIn.files[0]);
    try { await api("POST", `/api/projects/${enc()}/music`, fd); toast("המוזיקה נשמרה"); await refreshMeta(); renderTimeline(); } catch (e) { toast(e.message, true); }
  } });
  return h("div", { class: "stack" },
    h("div", { class: "field" }, "הרעיון", h("textarea", { rows: 5, "data-k": "brief", value: d.brief, oninput: (e) => (d.brief = e.target.value) })),
    h("div", { class: "field" }, "אורך יעד (שניות)", h("input", { type: "number", min: 5, max: 90, "data-k": "len", value: d.len, placeholder: "אוטומטי", oninput: (e) => (d.len = e.target.value) })),
    h("div", { class: "row" },
      h("button", { class: "btn sm", onclick: async () => {
        if (await put({ brief: d.brief, target_len: d.len ? +d.len : null }, "נשמר")) { S.draft.settings = null; await refreshMeta(); }
      } }, "שמור"),
      h("button", { class: "btn sm ghost", disabled: running(), onclick: () => { if (confirm("לבנות עריכה חדשה מאפס? הנוכחית תישמר בגרסאות.")) startJob("plan"); } }, "עריכה מאפס")),
    sw("ביקורת אוטומטית: Claude בודק את התצוגה של העריכה הראשונה ומתקן", p.review !== false, async (v) => { if (await put({ review: v })) p.review = v; }),
    h("h3", {}, "מוזיקה"),
    h("div", { class: "row" },
      p.music ? h("span", { class: "chip" }, icon("music", 12), p.music) : h("span", { class: "muted small" }, "ללא"),
      S.music && S.music.bpm ? h("span", { class: "chip" }, `${Math.round(S.music.bpm)} BPM`) : null,
      h("button", { class: "btn sm", onclick: () => musicIn.click() }, p.music ? "החלף" : "העלה"),
      p.music ? h("button", { class: "btn sm ghost danger", onclick: async () => { try { await api("DELETE", `/api/projects/${enc()}/music`); await refreshMeta(); renderTimeline(); } catch (e) { toast(e.message, true); } } }, "הסר") : null, musicIn),
    p.music ? sw("להשתמש במוזיקה ברינדור", p.use_music !== false, async (v) => { if (await put({ use_music: v })) { p.use_music = v; renderTimeline(); } }) : null);
}

function versionsPanel() {
  const vs = [...S.project.versions].reverse();
  return vs.map((v, k) => h("div", { class: "ver" },
    h("span", { class: "id" }, v.id), h("span", { class: "grow" }, v.label || "—"),
    h("span", { class: "small muted" }, new Date(v.mtime * 1000).toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit" })),
    k === 0 ? null : h("button", { class: "btn sm", onclick: async () => {
      try {
        // manual edits that were only autosaved become a version first, so restoring never loses them
        const manual = S.manual;
        await flushSave(manual);
        if (manual) S.manual = false;
        await api("POST", `/api/projects/${enc()}/restore/${v.id}`);
        toast(`שוחזרה ${v.id}`); S.hist = []; S.fut = [];
        await openProject(S.project.name);
      } catch (e) { toast(e.message, true); }
    } }, "שחזר")));
}

// ================================================================== editing core
function snap() { S.hist.push(JSON.stringify(S.plan)); if (S.hist.length > 100) S.hist.shift(); S.fut = []; }
const segSig = (pl) => pl.segments.map((s) => [s.clip_id, s.start, s.end, s.speed, s.transition, s.transition_duration].join(":")).join("|");
function edit(fn, opts = {}) {
  if (claudeBusy()) return toast("Claude עורך כרגע. רגע…", true);
  if (!opts.noSnap) snap();
  // texts and the cover frame are tied to the picture under them: when the shots change, they follow
  const an = RC.anchors(S.plan), sig = segSig(S.plan);
  fn(S.plan);
  if (segSig(S.plan) !== sig) {
    const gone = RC.reattach(S.plan, an, { dropOrphans: opts.dropOrphans });
    if (gone) toast(gone === 1 ? "הטקסט שהיה על השוט נמחק איתו (⌘Z מחזיר)" : `${gone} טקסטים שהיו על השוט נמחקו איתו (⌘Z מחזיר)`);
  }
  afterEdit(opts);
}
function afterEdit(opts = {}) {
  S.manual = true;
  fixSel();
  scheduleSave();
  if (opts.tl !== false) renderTimeline();
  if (opts.insp !== false) renderInspector();
}
// while Claude is editing, the plan on screen is about to be replaced: changing it now would be lost
function undo() { if (claudeBusy()) return toast("Claude עורך כרגע. רגע…", true); if (!S.hist.length) return; S.fut.push(JSON.stringify(S.plan)); S.plan = JSON.parse(S.hist.pop()); afterEdit(); }
function redo() { if (claudeBusy()) return toast("Claude עורך כרגע. רגע…", true); if (!S.fut.length) return; S.hist.push(JSON.stringify(S.plan)); S.plan = JSON.parse(S.fut.pop()); afterEdit(); }

function scheduleSave() { clearTimeout(S.saveT); setSaveState("saving"); S.saveT = setTimeout(() => flushSave(false).catch(() => {}), 700); }
async function flushSave(snapshot) {
  clearTimeout(S.saveT);
  if (!S.plan) return;
  if (!S.manual && !snapshot && S.saving !== "saving") return;
  try {
    const r = await api("PUT", `/api/projects/${enc()}/plan?snapshot=${snapshot ? "true" : "false"}`, S.plan);
    setSaveState("saved");
    setRenderKey(r.render_key);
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
    if (S.plan) { renderTop(); renderPanel(); renderTimeline(); renderViewer(); } else renderProject();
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
      return;
    }
    clearInterval(S.pollTimer);
    if (!j) return;
    if (j.status === "error") { toast(j.error || "נכשל", true); }
    if (["analyze", ...CLAUDE_EDITS].includes(j.kind) || !S.plan) {
      if (j.kind !== "analyze") S.panel = "chat";
      if (j.kind === "plan" || j.kind === "review") S.playerTab = "preview";  // the review leaves a fresh preview behind
      const pre = S.preRevise; S.preRevise = null;
      await openProject(name);
      // after Claude changes the edit, Ctrl+Z goes back to the plan before it
      const last = (S.project.chat || []).slice(-1)[0];
      if (pre && j.status === "done" && last && last.version) { S.hist.push(pre); S.fut = []; renderTimeline(); }
    } else {
      if (j.status === "done") {
        if (j.kind === "render") { S.playerTab = "final"; toast("הרילז מוכן"); }
        if (j.kind === "preview") S.playerTab = "preview";
        if (j.kind === "learn") toast(j.logs.some((l) => l.includes("כבר למדתי")) ? "כבר למדתי מהעריכה הזו, אין מה לעדכן" : "פרופיל הסגנון עודכן");
        if (j.kind === "hooks") { S.panel = "chat"; toast("הפתיחות מוכנות בשיחה"); }
        if (j.kind === "export") { S.panel = "post"; toast("חבילת הייצוא מוכנה להורדה"); }
      }
      await refreshMeta();
      renderTimeline();
    }
  }, 1000);
}
// ================================================================== inspector
function renderInspector() {
  const el = $("#insp");
  if (!el || !S.plan) return;
  const sel = S.sel;
  keepFocus(el, () => {
    if (sel && sel.kind === "seg" && S.plan.segments[sel.i]) fill(el, ...segInspector(sel.i));
    else if (sel && sel.kind === "ov" && S.plan.overlays[sel.i]) fill(el, ...ovInspector(sel.i));
    else fill(el, ...reelInspector());
  });
}

function capPreview(st) {
  return h("div", { class: "capprev" + (st.box ? " box" : ""), style: { fontFamily: `"${st.font}", sans-serif`, fontSize: Math.round(st.size / 4.4) + "px", color: st.color } },
    h("span", { style: { color: st.highlight } }, "ככה"), " זה ייראה");
}
function saveStyle() {
  clearTimeout(S.styleT);
  S.styleT = setTimeout(async () => {
    try { const r = await api("PUT", `/api/projects/${enc()}/settings`, { style: S.project.style }); S.project.style = r.style; setRenderKey(r.render_key); }
    catch (e) { toast(e.message, true); }
  }, 300);
}
function styleControls() {
  const st = S.project.style;
  const set = (patch) => { S.project.style = { ...S.project.style, ...patch }; saveStyle(); renderInspector(); };
  return h("div", { class: "stack capstyle" },
    h("h3", {}, "סגנון הכתוביות"),
    h("div", { class: "row" }, capPreview(st), h("div", { class: "sugg grow" }, CAP_PRESETS.map(([name, p]) => h("button", { onclick: () => set(p) }, name)))),
    h("div", { class: "grid2" },
      h("div", { class: "field" }, `גודל ${st.size}`, h("input", { type: "range", min: 48, max: 130, step: 2, value: st.size, onchange: (e) => set({ size: +e.target.value }) })),
      h("div", { class: "field" }, "מילים בשורה", segc([1, 2, 3, 4, 5].map((n) => [n, String(n)]), st.max_words, (v) => set({ max_words: +v })))),
    h("div", { class: "grid2" },
      h("div", { class: "field" }, "צבע הטקסט", h("input", { type: "color", value: st.color, onchange: (e) => set({ color: e.target.value.toUpperCase() }) })),
      h("div", { class: "field" }, "המילה שנאמרת", h("input", { type: "color", value: st.highlight, onchange: (e) => set({ highlight: e.target.value.toUpperCase() }) }))),
    h("div", { class: "field" }, "מיקום", segc([["top", "למעלה"], ["center", "מרכז"], ["bottom", "למטה"]], st.position, (v) => set({ position: v }))),
    sw("רקע כהה מאחורי המילים", st.box, (v) => set({ box: v })),
    h("div", { class: "field" }, "פונט (שם של פונט שמותקן במחשב, ותומך בעברית)", h("input", { class: "ltr", dir: "ltr", "data-k": "font", value: st.font, onchange: (e) => set({ font: e.target.value.trim() || "Arial" }) })),
    h("div", { class: "row" },
      h("button", { class: "btn sm", title: "פרויקטים חדשים יתחילו מהסגנון הזה", onclick: async () => {
        try { const prof = await api("PUT", "/api/profile/brand", { style: S.project.style }); S.brand = prof.brand; toast("נשמר כערכת המותג. פרויקטים חדשים יתחילו ממנה."); renderInspector(); } catch (e) { toast(e.message, true); }
      } }, icon("spark", 12), "שמור כערכת המותג שלי"),
      S.brand ? h("button", { class: "btn sm ghost", onclick: () => set({ ...S.brand }) }, "החל את ערכת המותג") : null),
    h("p", { class: "small muted", style: { margin: 0 } }, "השינוי נראה אחרי רענון התצוגה המקדימה."));
}

function reelInspector() {
  const pl = S.plan;
  return [
    h("div", { class: "ihead" }, h("h2", {}, pl.title || "הרילז"), h("span", { class: "chip" }, `${fmt(totalDur(pl))} ש' · ${pl.segments.length} שוטים`)),
    pl.concept ? h("p", { class: "why", style: { margin: "0 0 12px" } }, pl.concept) : null,
    h("div", { class: "isplit" },
      h("div", {},
        sw("כתוביות לדיבור", pl.captions, (v) => edit((p) => (p.captions = v))),
        sw("פתיחה בעמעום", pl.fade_in, (v) => edit((p) => (p.fade_in = v))),
        sw("סיום בעמעום", pl.fade_out, (v) => edit((p) => (p.fade_out = v))),
        pl.notes ? h("div", { class: "insight", style: { marginTop: "12px" } }, h("strong", {}, "הערות של Claude: "), pl.notes) : null,
        h("p", { class: "small muted", style: { marginTop: "16px" } }, "בחרו שוט, טקסט או מעבר בציר הזמן · S חיתוך · Delete מחיקה · ⌘Z ביטול · Esc חזרה לכאן")),
      styleControls()),
  ];
}

// ---- item tracking: the creator marks an item on the source clip, the 9:16 crop follows it
async function setTarget(i, box) {
  const cid = S.plan.segments[i].clip_id;
  try {
    const r = await api("PUT", `/api/projects/${enc()}/targets/${cid}`, box);
    (S.project.targets ||= {})[cid] = r.target;
    S.trk = null;
    setRenderKey(r.render_key);
    if (S.plan.segments[i].reframe !== "track") edit((p) => (p.segments[i].reframe = "track"));
    else renderInspector();
    toast("הפריט סומן. החיתוך האנכי יעקוב אחריו.");
  } catch (e) { toast(e.message, true); }
}
async function clearTarget(cid) {
  try {
    const r = await api("DELETE", `/api/projects/${enc()}/targets/${cid}`);
    delete S.project.targets[cid];
    S.trk = null;
    setRenderKey(r.render_key);
    if (S.plan.segments.some((x) => x.clip_id === cid && x.reframe === "track")) edit((p) => p.segments.forEach((x) => { if (x.clip_id === cid && x.reframe === "track") x.reframe = "auto"; }));
    else renderInspector();
  } catch (e) { toast(e.message, true); }
}
// where the item is during shot i: null while the server is still working on it
function trackFor(i) {
  const s = S.plan.segments[i], t = S.project.targets[s.clip_id];
  const key = [S.project.name, s.clip_id, s.start, s.end, t.t, t.x, t.y, t.w, t.h].join(":");
  if (S.trk && S.trk.key === key) return S.trk.data;
  const mine = (S.trk = { key, data: null });
  const done = (d) => { if (S.trk !== mine) return; mine.data = d; if (S.sel && S.sel.kind === "seg" && S.sel.i === i && S.inspTab === "clip") renderInspector(); };
  api("GET", `/api/projects/${enc()}/track/${s.clip_id}?start=${s.start}&end=${s.end}`).then(done).catch((e) => done({ found: 0, points: [], error: e.message }));
  return null;
}

function segInspector(i) {
  const pl = S.plan, s = pl.segments[i], clip = S.index.clips[s.clip_id];
  const set = (k, v, opts) => edit((p) => (p.segments[i][k] = v), opts);
  const tabs = { clip: "קליפ", look: "מראה", transition: "מעבר", captions: "כתוביות" };
  if (!tabs[S.inspTab]) S.inspTab = "clip";
  const ratio = (9 / 16) / (clip.display_w / clip.display_h), side = ratio < 0.99;  // side: the sides get cropped
  const target = (S.project.targets || {})[s.clip_id];
  const head = h("div", { class: "ihead" },
    h("h2", {}, `שוט ${i + 1}`), h("span", { class: "chip" }, `${s.clip_id} · ${fmt(outDur(s))}s`),
    h("button", { class: "btn icon ghost", title: "שכפל (D)", onclick: duplicateSel }, icon("copy")),
    h("button", { class: "btn icon ghost danger", title: "מחק (Delete)", onclick: deleteSel }, icon("trash")));
  const why = s.reason ? h("div", { class: "why" }, s.reason) : null;
  const tabbar = h("div", { class: "itabs" }, Object.entries(tabs).map(([k, l]) => h("button", { class: S.inspTab === k ? "on" : "", onclick: () => { S.inspTab = k; renderInspector(); renderTimeline(); } }, l)));
  let body;
  if (S.inspTab === "clip") {
    const video = h("video", { src: clip.src, preload: "metadata", controls: true });
    video.muted = !s.keep_audio;
    let stopAt = null;
    const following = side && s.reframe === "track" && target;
    const trk = following ? trackFor(i) : null;
    const cropLeft = (fx) => `${clamp(fx - ratio / 2, 0, 1 - ratio) * 100}%`;
    const crop = side ? h("div", { class: "cropbox" + (["auto", "track"].includes(s.reframe) ? " auto" : ""),
      style: { left: cropLeft({ left: 0.3, right: 0.7 }[s.reframe] ?? 0.5), width: `${ratio * 100}%` } }) : null;
    const tbox = target ? h("div", { class: "tbox", hidden: true, style: { left: `${target.x * 100}%`, top: `${target.y * 100}%`, width: `${target.w * 100}%`, height: `${target.h * 100}%` } }) : null;
    const follow = () => {  // the crop frame moves with the tracked item while the source plays
      if (tbox) tbox.hidden = Math.abs(video.currentTime - target.t) > 0.12;
      if (crop && trk && trk.points.length) crop.style.left = cropLeft(interp(trk.points, video.currentTime));
    };
    video.addEventListener("loadedmetadata", () => { video.currentTime = s.start; });
    video.addEventListener("timeupdate", () => { if (stopAt != null && video.currentTime >= stopAt) { video.pause(); stopAt = null; } follow(); });
    video.addEventListener("seeked", follow);
    video.addEventListener("play", () => { const tick = () => { if (video.paused || !video.isConnected) return; follow(); requestAnimationFrame(tick); }; tick(); });
    const layer = h("div", { class: "marklayer", hidden: true });
    const srcBox = h("div", { class: "src" }, video, crop, tbox, layer);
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
    const startMark = () => { video.pause(); video.controls = false; layer.hidden = false; srcBox.classList.add("marking"); toast("עצרו על פריים שבו הפריט נראה היטב, וגררו מלבן סביבו"); };
    const pct = trk ? Math.round(trk.found * 100) : 0;
    const trackNote = !side ? null : following ? h("div", { class: "small " + (trk && pct < 60 ? "warnt" : "muted") },
      !trk ? "מחשב את המעקב…" : trk.error ? `המעקב נכשל: ${trk.error}` :
        pct < 60 ? `הפריט נמצא רק ב-${pct}% מהשוט. נסו לסמן אותו שוב, מלבן הדוק, בפריים מתוך השוט הזה.` :
          `עוקב אחרי הפריט (נמצא ב-${pct}% מהשוט). נגנו את השוט כדי לראות את המסגרת זזה איתו.`) :
      target ? h("div", { class: "small muted" }, "יש בקליפ הזה פריט מסומן. ", h("a", { href: "#", onclick: (e) => { e.preventDefault(); set("reframe", "track"); } }, "עקוב אחריו בשוט הזה")) : null;
    const num = (k, step, min, max) => h("input", { type: "number", step, min, max, value: Number(s[k]).toFixed(2), onchange: (e) => set(k, clamp(parseFloat(e.target.value) || 0, min, max)) });
    const words = clip.words.filter((w) => w.end > s.start - 2 && w.start < s.end + 2 && w.word);
    const inSeg = (w) => w.start >= s.start - 0.02 && w.end <= s.end + 0.05;
    body = h("div", { class: "isplit" },
      h("div", { class: "stack" }, h("div", { class: "srcwrap" }, srcBox),
        h("div", { class: "row" },
          h("button", { class: "btn sm", onclick: () => { video.currentTime = s.start; stopAt = s.end; video.play(); } }, icon("play", 12), "נגן"),
          h("button", { class: "btn sm", title: "נקודת התחלה במיקום הנגן", onclick: () => set("start", Math.min(r2(video.currentTime), s.end - 0.1)) }, "⇤ כאן"),
          h("button", { class: "btn sm", title: "נקודת סוף במיקום הנגן", onclick: () => set("end", Math.max(r2(video.currentTime), s.start + 0.1)) }, "כאן ⇥")),
        side ? h("div", { class: "row" },
          h("button", { class: "btn sm", title: "מסמנים מלבן סביב פריט (מוצר, כדור, אדם…), והחיתוך ל-9:16 עוקב אחריו", onclick: startMark }, icon("target", 12), target ? "סמן פריט מחדש" : "סמן פריט למעקב"),
          target ? h("button", { class: "btn sm ghost", title: "קפוץ לפריים שבו סומן הפריט", onclick: () => { video.pause(); video.currentTime = target.t; } }, `מסומן ב-${fmt(target.t)}s`) : null,
          target ? h("button", { class: "btn sm ghost danger", title: "בטל את המעקב בקליפ הזה", onclick: () => clearTarget(s.clip_id) }, "הסר") : null) : null,
        trackNote),
      h("div", { class: "stack" },
        h("div", { class: "grid2" },
          h("div", { class: "field" }, "התחלה", num("start", 0.05, 0, clip.duration)),
          h("div", { class: "field" }, "סוף", num("end", 0.05, 0, clip.duration))),
        h("div", { class: "field" }, "מהירות", segc([0.5, 0.75, 1, 1.25, 1.5, 2].map((v) => [v, `${v}×`]), s.speed, (v) => set("speed", +v))),
        h("div", { class: "field" }, `עוצמת סאונד ${Math.round(s.volume * 100)}%`,
          h("div", { class: "row" }, h("input", { type: "range", min: 0, max: 2, step: 0.05, value: s.volume, class: "grow", onchange: (e) => set("volume", +e.target.value) }),
            sw("סאונד", s.keep_audio, (v) => set("keep_audio", v)))),
        h("div", { class: "field" }, "תפקיד", segc(ROLES, s.role, (v) => set("role", v))),
        words.length ? h("div", { class: "field" }, "דיבור · לחיצה = התחלה · Shift = סוף",
          h("div", { class: "words" }, words.map((w) => h("span", { class: RC.isFiller(w.word) ? "filler" : "", style: inSeg(w) ? {} : { opacity: 0.4 }, title: `${fmt(w.start)}-${fmt(w.end)}`,
            onclick: (e) => e.shiftKey ? set("end", r2(w.end + 0.08)) : set("start", Math.max(0, r2(w.start - 0.05))) }, w.word)))) : null,
        s.keep_audio && words.length ? h("div", { class: "row" }, h("button", { class: "btn sm", title: "מקצר הפסקות ארוכות ומוציא \"אה\" ו\"אמ\" מהשוט הזה", onclick: cleanSilencesCmd }, icon("wand", 12), "נקה שקטים ומילוי בשוט")) : null));
  } else if (S.inspTab === "look") {
    const f = frameNear(s.clip_id, (s.start + s.end) / 2);
    const frames = side ? REFRAME : { auto: "אוטו" };
    body = h("div", { class: "stack" },
      h("div", { class: "field" }, side ? "מסגור אנכי: על מה החיתוך ל-9:16 נשאר" : "מסגור אנכי (הקליפ כבר אנכי, אין מה לחתוך בצדדים)",
        segc(frames, side ? s.reframe : "auto", (v) => {
          if (v === "track" && !target) { S.inspTab = "clip"; renderInspector(); return toast("קודם מסמנים את הפריט: \"סמן פריט למעקב\" מתחת לסרטון"); }
          set("reframe", v);
        })),
      h("div", { class: "field" }, "זום", segc(ZOOMS, s.zoom, (v) => set("zoom", v))),
      h("div", { class: "field" }, h("div", { class: "row" }, h("span", { class: "grow" }, "צבע"),
        h("button", { class: "btn sm ghost", onclick: () => edit((p) => p.segments.forEach((x) => (x.look = s.look))) }, "החל על כל השוטים")),
        h("div", { class: "looks" }, Object.entries(LOOKS).map(([k, [l, css]]) => h("div", { class: "look" + (s.look === k ? " on" : ""), onclick: () => set("look", k) },
          f ? h("img", { src: f, style: { filter: css } }) : null, l)))));
  } else if (S.inspTab === "captions") {
    const ws = clip.words.filter((w) => w.start >= s.start - 0.02 && w.end <= s.end + 0.05);
    body = h("div", { class: "stack" },
      !pl.captions ? h("div", { class: "row" }, h("span", { class: "muted grow" }, "הכתוביות כבויות ברילז הזה."), h("button", { class: "btn sm", onclick: () => edit((p) => (p.captions = true)) }, "הפעל")) : null,
      !s.keep_audio ? h("p", { class: "muted", style: { margin: 0 } }, "הסאונד של השוט כבוי, ולכן אין לו כתוביות.") :
        ws.length ? h("div", { class: "wedit" }, ws.map((w) => wordInput(s.clip_id, w))) : h("p", { class: "muted", style: { margin: 0 } }, "אין דיבור בשוט הזה."),
      ws.length ? h("p", { class: "small muted", style: { margin: 0 } }, "מתקנים מילה שהתמלול טעה בה, או מוחקים את הטקסט כדי להסתיר אותה. התיקון חל בכל מקום שהמילה מופיעה, וגם Claude רואה אותו.") : null);
  } else {
    const last = i === pl.segments.length - 1;
    body = last ? h("div", { class: "stack" }, h("p", { class: "muted", style: { margin: 0 } }, "זה השוט האחרון."), sw("סיום בעמעום לשחור", pl.fade_out, (v) => edit((p) => (p.fade_out = v)))) :
      h("div", { class: "stack" },
        h("div", { class: "small muted" }, `המעבר משוט ${i + 1} לשוט ${i + 2}`),
        h("div", { class: "trs" }, Object.entries(TRANS).map(([k, [g, l]]) => h("div", { class: "tr-tile" + (s.transition === k ? " on" : ""), title: k, onclick: () => set("transition", k) }, h("b", {}, g), l))),
        s.transition !== "cut" ? h("div", { class: "field" }, `משך ${fmt(s.transition_duration)} ש'`,
          h("input", { type: "range", min: 0.2, max: 1.2, step: 0.05, value: s.transition_duration, onchange: (e) => set("transition_duration", +e.target.value) })) : null,
        h("div", { class: "row" }, h("button", { class: "btn sm ghost", onclick: () => edit((p) => p.segments.slice(0, -1).forEach((x) => { x.transition = s.transition; x.transition_duration = s.transition_duration; })) }, "החל על כל המעברים")));
  }
  return [head, why, tabbar, body];
}

// one transcribed word, editable in place. Empty = hidden from the subtitles.
function wordInput(cid, w) {
  const paint = (el) => { el.className = "wd" + (w.orig != null ? " changed" : "") + (!w.word ? " off" : ""); el.title = w.orig != null ? `במקור: ${w.orig}` : `${fmt(w.start)}s`; el.size = Math.max(2, w.word.length + 1); };
  const el = h("input", { value: w.word, placeholder: w.orig != null ? w.orig : "", onchange: async () => {
    const text = el.value.trim().replace(/\s+/g, " ");
    try {
      const r = await api("PUT", `/api/projects/${enc()}/words`, { clip_id: cid, edits: [{ start: w.start, word: text }] });
      if (w.orig == null && text !== w.word) w.orig = w.word;
      w.word = text;
      if (w.orig === text) delete w.orig;
      el.value = text; paint(el);
      setRenderKey(r.render_key);
      drawTracks();
    } catch (e) { toast(e.message, true); el.value = w.word; }
  } });
  paint(el);
  return el;
}

function ovInspector(i) {
  const o = S.plan.overlays[i];
  const set = (k, v, opts) => edit((p) => (p.overlays[i][k] = v), opts);
  return [
    h("div", { class: "ihead" }, h("h2", {}, "טקסט על המסך"),
      h("button", { class: "btn icon ghost danger", title: "מחק", onclick: deleteSel }, icon("trash"))),
    h("div", { class: "stack" },
      h("textarea", { rows: 2, "data-k": "ovtext", value: o.text, onchange: (e) => set("text", e.target.value) }),
      h("div", { class: "grid2" },
        h("div", { class: "field" }, "מ-", h("input", { type: "number", step: 0.1, value: fmt(o.start), onchange: (e) => set("start", Math.max(0, +e.target.value)) })),
        h("div", { class: "field" }, "עד", h("input", { type: "number", step: 0.1, value: fmt(o.end), onchange: (e) => set("end", Math.max(o.start + 0.2, +e.target.value)) }))),
      h("div", { class: "field" }, "מיקום", segc(POS, o.position, (v) => set("position", v))),
      h("div", { class: "field" }, "סגנון", segc(OSTYLE, o.style, (v) => set("style", v))),
      h("div", { class: "field" }, "כניסה", segc(ANIMS, o.animation, (v) => set("animation", v))),
      h("p", { class: "small muted", style: { margin: 0 } }, "הטקסט צמוד לתמונה שמתחתיו: כשמקצרים, מזיזים או מוחקים שוטים, הוא זז איתה.")),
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

// The toolbar is drawn once per render; the tracks below it are redrawn on their own (drawTracks),
// so dragging the zoom slider or a clip edge never replaces the control under the pointer.
function renderTimeline() {
  const el = $("#tl");
  if (!el || !S.plan) return;
  const total = totalDur(S.plan);
  const sc0 = $(".tlscroll", el);
  const keepScroll = sc0 ? sc0.scrollLeft : 0;
  if (!S.pps) S.pps = clamp(Math.max(300, (el.clientWidth || 900) - 60) / Math.max(total, 1), 12, 220);
  const hasBeats = useMusic() && S.music && S.music.beats.length > 1;
  const bar = h("div", { class: "tlbar" },
    h("button", { class: "btn icon ghost", id: "playbtn", title: "נגן/עצור (רווח)", onclick: togglePlay }, icon(player() && !player().paused ? "pause" : "play")),
    h("span", { class: "time", id: "tltime" }, `${tc(S.playhead)} / ${tc(total)}`),
    h("span", { class: "sep" }),
    h("button", { class: "btn icon ghost", title: "חתוך בסמן (S)", onclick: splitAtPlayhead }, icon("cut")),
    h("button", { class: "btn icon ghost", title: "שכפל (D)", disabled: !S.sel, onclick: duplicateSel }, icon("copy")),
    h("button", { class: "btn icon ghost", title: "מחק (Delete)", disabled: !S.sel, onclick: deleteSel }, icon("trash")),
    h("button", { class: "btn icon ghost", title: "הוסף טקסט בסמן", onclick: addText }, icon("text")),
    h("span", { class: "sep" }),
    h("button", { class: "btn sm ghost", title: "מקצר הפסקות ארוכות ומוציא \"אה\" ו\"אמ\": בשוט הנבחר, או בכל הרילז כשלא נבחר שוט. בלי Claude.", onclick: cleanSilencesCmd }, icon("wand", 13), "נקה שקטים"),
    h("button", { class: "btn sm ghost", disabled: !hasBeats, title: hasBeats ? "מזיז כל חיתוך לביט הקרוב של המוזיקה, רק היכן שזה לא חותך דיבור" : "צריך מוזיקה עם קצב ברור (הגדרות ‹ מוזיקה)", onclick: beatSnapCmd }, icon("beat", 13), "יישר לביט"),
    h("span", { class: "sep" }),
    h("button", { class: "btn icon ghost", title: "בטל (⌘Z)", disabled: !S.hist.length, onclick: undo }, icon("undo")),
    h("button", { class: "btn icon ghost", title: "בצע שוב (⇧⌘Z)", disabled: !S.fut.length, onclick: redo }, icon("redo")),
    h("div", { class: "grow" }),
    h("button", { class: "btn icon ghost", title: "הקטן", onclick: () => zoomBy(1 / 1.3) }, icon("zout")),
    h("input", { type: "range", id: "zoomr", min: 8, max: 260, value: S.pps, style: { width: "110px" }, oninput: (e) => { S.pps = +e.target.value; drawTracks(); } }),
    h("button", { class: "btn icon ghost", title: "הגדל", onclick: () => zoomBy(1.3) }, icon("zin")),
    h("button", { class: "btn sm ghost", title: "התאם לרוחב", onclick: () => { S.pps = null; renderTimeline(); } }, "התאם"));
  const heads = h("div", { class: "tlheads" },
    h("div", { style: { height: "30px" }, title: "טקסטים" }, icon("text", 14)), h("div", { style: { height: "70px" }, title: "וידאו" }, icon("video", 14)),
    h("div", { style: { height: "22px" }, title: "כתוביות" }, icon("cc", 14)), h("div", { style: { height: "24px" }, title: "מוזיקה" }, icon("music", 14)));
  fill(el, bar, h("div", { class: "tlbody" }, heads, h("div", { class: "tlscroll", id: "tlscroll" })), claudeBusy() ? h("div", { class: "tlbusy" }, "Claude עורך…") : null);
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
  for (let x = 0; x < w; x++) { const bh = Math.max(1, amp(x) * hgt); g.fillRect(x, (hgt - bh) / 2, 1, bh); }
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

  // ruler
  const step = [0.5, 1, 2, 5, 10, 15, 30].find((x) => x * pps >= 56) || 60;
  const ruler = h("div", { class: "ruler" });
  for (let t = 0; t <= total + step; t += step) ruler.append(h("i", { style: { left: X(t) + "px" } }), h("span", { style: { left: X(t) + "px" } }, t >= 60 ? tc(t).slice(0, 5) : `${+t.toFixed(1)}s`));
  ruler.addEventListener("pointerdown", (e) => scrubStart(e, ruler));

  // text track
  const ttrack = h("div", { class: "track h-text" });
  if (!pl.overlays.length) ttrack.append(h("span", { class: "addhint", onclick: addText }, "+ טקסט"));
  pl.overlays.forEach((o, i) => {
    const el2 = h("div", { class: "tov" + (S.sel && S.sel.kind === "ov" && S.sel.i === i ? " sel" : ""), title: o.text,
      style: { left: X(o.start) + "px", width: Math.max(14, (o.end - o.start) * pps) + "px" } },
      h("div", { class: "hdl l" }), h("div", { class: "hdl r" }), o.text);
    el2.addEventListener("pointerdown", (e) => ovPointer(e, i));
    ttrack.append(el2);
  });

  // video track
  const vtrack = h("div", { class: "track h-video" });
  pl.segments.forEach((s, i) => {
    const { start, dur } = tl[i];
    const w = Math.max(6, dur * pps);
    const strip = h("div", { class: "strip" });
    const tw = Math.max(20, 62 * thumbAspect(s.clip_id));
    const n = Math.max(1, Math.min(40, Math.ceil(w / tw)));
    for (let k = 0; k < n; k++) { const url = frameNear(s.clip_id, s.start + (s.end - s.start) * (k + 0.5) / n); if (url) strip.append(h("img", { src: url, style: { width: tw + "px", filter: LOOKS[s.look] ? LOOKS[s.look][1] : "none" }, draggable: "false" })); }
    const fx = [s.reframe === "track" ? "◎" : "", s.zoom !== "none" ? "⤢" : "", s.speed !== 1 ? `${s.speed}×` : "", !s.keep_audio ? "🔇" : s.volume !== 1 ? `${Math.round(s.volume * 100)}%` : ""].filter(Boolean).join(" ");
    let wave = null;
    const pk = S.peaks[s.clip_id];
    if (s.keep_audio && S.index.clips[s.clip_id].has_audio) {
      if (!pk) loadPeaks(s.clip_id);
      else if (pk.peaks && pk.peaks.length) {
        wave = h("canvas", { class: "cwave" });
        const span = (s.end - s.start) / w;
        drawWave(wave, Math.round(w), 16, (x) => peakAt(pk, s.start + x * span, s.start + (x + 1) * span), "rgba(255,255,255,.75)");
      }
    }
    const c = h("div", { class: "tclip" + (S.sel && S.sel.kind === "seg" && S.sel.i === i ? " sel" : ""), "data-i": i,
      style: { left: X(start) + "px", width: w + "px", zIndex: i + 1 } },
      strip, wave, h("div", { class: "bar", style: { background: `var(--${s.role})` } }),
      h("div", { class: "lbl" }, h("span", {}, i + 1), w > 60 ? h("span", {}, `${fmt(dur)}s`) : null, w > 90 && fx ? h("span", { class: "fx" }, fx) : null),
      h("div", { class: "hdl l", title: "גרור לקיצור/הארכה" }), h("div", { class: "hdl r", title: "גרור לקיצור/הארכה" }));
    c.addEventListener("pointerdown", (e) => clipPointer(e, i));
    vtrack.append(c);
    if (i < pl.segments.length - 1) {
      const td = transAt(pl, i), x = X(tl[i + 1].start + td / 2);
      const has = s.transition !== "cut";
      vtrack.append(h("div", { class: "trb" + (has ? " has" : "") + (S.sel && S.sel.kind === "seg" && S.sel.i === i && S.inspTab === "transition" ? " sel" : ""),
        style: { left: x + "px" }, title: has ? `מעבר: ${TRANS[s.transition][1]}` : "הוסף מעבר",
        onpointerdown: (e) => e.stopPropagation(),
        onclick: () => { S.sel = { kind: "seg", i }; S.inspTab = "transition"; renderInspector(); renderTimeline(); } }, has ? TRANS[s.transition][0] : "+"));
    }
  });

  // captions track
  const ctrack = h("div", { class: "track h-cc", title: "כתוביות. לתיקון מילה: בוחרים שוט ‹ לשונית כתוביות" });
  if (pl.captions) for (const w of RC.outputWords(pl, S.index.clips)) ctrack.append(h("div", { class: "ccw", style: { left: X(w.start) + "px", width: Math.max(3, (w.end - w.start) * pps - 1) + "px" }, title: w.word }, (w.end - w.start) * pps > 22 ? w.word : ""));

  // music track: waveform (the track loops, as in the render) and a tick on every beat
  const mtrack = h("div", { class: "track h-music" });
  if (S.project.music) {
    const mw = Math.max(10, Math.round(X(total) - 12));
    const cv = h("canvas", { class: "mwave" });
    const m = S.music;
    if (m && m.peaks && m.peaks.length && m.duration > 0) {
      const g = drawWave(cv, mw, 16, (x) => { const t = (x / pps) % m.duration; return peakAt(m, t, t + 1 / pps); }, "rgba(60,207,145,.8)");
      g.fillStyle = "rgba(255,255,255,.7)";
      for (const b of RC.loopBeats(m, total)) g.fillRect(Math.round(b * pps), 0, 1, 16);
    }
    mtrack.append(h("div", { class: "mus", style: { width: mw + "px", left: "12px", opacity: useMusic() ? 1 : 0.4 } }, cv,
      h("span", {}, "♪ ", S.project.music, m && m.bpm ? ` · ${Math.round(m.bpm)} BPM` : "")));
  } else mtrack.append(h("span", { class: "addhint", onclick: () => { S.panel = "settings"; renderPanel(); } }, "+ מוזיקה"));

  const ph = h("div", { class: "ph", id: "ph", style: { left: X(S.playhead) + "px" } });
  const inner = h("div", { class: "tlinner", style: { width: width + "px" } }, ruler, ttrack, vtrack, ctrack, mtrack, ph);
  // a click on empty timeline deselects, which brings back the reel's own settings
  inner.addEventListener("pointerdown", (e) => { if (e.target.classList.contains("track") && S.sel) { S.sel = null; renderTimeline(); renderInspector(); } });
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

function setPlayhead(t, seekPlayer = true) {
  const total = totalDur(S.plan);
  S.playhead = clamp(t, 0, total);
  const ph = $("#ph");
  if (ph) ph.style.left = (12 + S.playhead * S.pps) + "px";
  const tt = $("#tltime");
  if (tt) tt.textContent = `${tc(S.playhead)} / ${tc(total)}`;
  const v = player();
  if (seekPlayer && v && isFinite(v.duration)) v.currentTime = Math.min(S.playhead, v.duration - 0.01);
  // keep the playhead visible while playing
  const sc = $("#tlscroll");
  if (sc && !seekPlayer) { const x = 12 + S.playhead * S.pps; if (x > sc.scrollLeft + sc.clientWidth - 40) sc.scrollLeft = x - 80; }
}
function togglePlay() { const v = player(); if (!v) return toast("אין עדיין תצוגה מקדימה"); v.paused ? v.play() : v.pause(); }
function updatePlayBtn() { const b = $("#playbtn"); const v = player(); if (b) fill(b, icon(v && !v.paused ? "pause" : "play")); }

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
  if (claudeBusy()) return;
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
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (mode === "move") {
      if (moved && ins != null && ins !== i && ins !== i + 1) {
        edit((p) => { const [m] = p.segments.splice(i, 1); const to = ins > i ? ins - 1 : ins; p.segments.splice(to, 0, m); S.sel = { kind: "seg", i: to }; });
        return;
      }
      if (moved) { renderTimeline(); return; }
      S.sel = { kind: "seg", i }; if (S.inspTab === "transition") S.inspTab = "clip";
      setPlayhead(timeline(S.plan)[i].start + 0.01);
      renderTimeline(); renderInspector();
      return;
    }
    if (anchors) afterEdit({ tl: true });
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
    S.sel = { kind: "ov", i };
    drawTracks();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp);
    if (snapped) return afterEdit();
    S.sel = { kind: "ov", i }; setPlayhead(S.plan.overlays[i].start + 0.01); renderTimeline(); renderInspector();
  };
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp);
}

// ================================================================== commands
function segAt(t) {
  const tl = timeline(S.plan);
  for (let i = tl.length - 1; i >= 0; i--) if (t >= tl[i].start && t < tl[i].start + tl[i].dur) return i;
  return -1;
}
function splitAtPlayhead() {
  const i = segAt(S.playhead);
  if (i < 0) return toast("הסמן לא נמצא על שוט");
  const tl = timeline(S.plan), s = S.plan.segments[i];
  const src = s.start + (S.playhead - tl[i].start) * (s.speed || 1);
  if (src - s.start < 0.15 || s.end - src < 0.15) return toast("קרוב מדי לקצה השוט");
  edit((p) => {
    const a = p.segments[i], b = clone(a);
    a.end = r2(src); b.start = r2(src); a.transition = "cut";
    p.segments.splice(i + 1, 0, b);
    S.sel = { kind: "seg", i: i + 1 };
  });
}
function duplicateSel() {
  if (!S.sel) return;
  if (S.sel.kind === "seg") edit((p) => { const i = S.sel.i; p.segments.splice(i + 1, 0, clone(p.segments[i])); S.sel = { kind: "seg", i: i + 1 }; });
  else edit((p) => { const o = clone(p.overlays[S.sel.i]); const len = o.end - o.start; o.start = r2(o.end); o.end = r2(o.start + len); p.overlays.push(o); S.sel = { kind: "ov", i: p.overlays.length - 1 }; });
}
function deleteSel() {
  if (!S.sel) return;
  if (S.sel.kind === "seg") {
    if (S.plan.segments.length <= 1) return toast("חייב להישאר שוט אחד");
    edit((p) => p.segments.splice(S.sel.i, 1), { dropOrphans: true });
  } else edit((p) => { p.overlays.splice(S.sel.i, 1); S.sel = null; });  // deselect before the redraw, or the next text looks selected
}
function addText() {
  const total = totalDur(S.plan), t = Math.min(S.playhead, Math.max(0, total - 1));
  edit((p) => { p.overlays.push({ text: "טקסט חדש", start: r2(t), end: r2(Math.min(total, t + 2.5)), position: "top", style: "label", animation: "fade" }); S.sel = { kind: "ov", i: p.overlays.length - 1 }; });
}
function insertAtPlayhead(cid, start, end) {
  const c = S.index.clips[cid];
  const i = segAt(S.playhead);
  const at = i < 0 ? S.plan.segments.length : i + 1;
  edit((p) => {
    p.segments.splice(at, 0, { clip_id: cid, start: r2(start), end: r2(Math.min(c.duration, end)), role: "beat", reframe: "auto", keep_audio: c.has_audio,
      speed: 1, reason: "נוסף ידנית", transition: "cut", transition_duration: 0.4, zoom: "none", look: "none", volume: 1 });
    S.sel = { kind: "seg", i: at }; S.inspTab = "clip";
  });
  toast(`נוסף שוט ${at + 1}`);
}
// dead air and "uh"s out, in the selected shot or in the whole reel. Runs here, without Claude.
function cleanSilencesCmd() {
  if (claudeBusy()) return toast("Claude עורך כרגע. רגע…", true);
  const only = S.sel && S.sel.kind === "seg" ? S.sel.i : null;
  const probe = RC.cleanSilences(clone(S.plan), S.index.clips, only);  // dry run on a copy: no undo step when there is nothing to do
  if (!probe.cuts) return toast(only == null ? "לא מצאתי הפסקות ארוכות או מילות מילוי" : "לא מצאתי בשוט הזה הפסקות ארוכות או מילות מילוי");
  edit((p) => { RC.cleanSilences(p, S.index.clips, only); S.sel = null; });
  toast(`ירדו ${fmt(probe.removed)} שניות ב-${probe.cuts} חיתוכים (⌘Z מבטל)`);
}
function beatSnapCmd() {
  if (claudeBusy()) return toast("Claude עורך כרגע. רגע…", true);
  const beats = beatsNow();
  if (beats.length < 2) return toast("לא זוהה קצב ברור במוזיקה");
  const probe = RC.snapToBeats(clone(S.plan), S.index.clips, beats);
  const skipped = probe.skipped ? ` · ${probe.skipped} נשארו במקום כדי לא לחתוך דיבור או כי הביט רחוק מדי` : "";
  if (!probe.moved) return toast("אין חיתוכים שאפשר להזיז לביט" + skipped);
  edit((p) => RC.snapToBeats(p, S.index.clips, beats));
  toast(`${probe.moved} חיתוכים יושרו לביט` + skipped);
}

function onKey(e) {
  if (!S.plan || !$("#tl")) return;
  const tag = (e.target.tagName || "").toLowerCase();
  if (["input", "textarea", "select"].includes(tag) || e.target.isContentEditable) {
    if (e.code === "Escape") e.target.blur();  // first Esc leaves the field, the next one deselects
    return;
  }
  const mod = e.metaKey || e.ctrlKey;
  if (mod && e.code === "KeyZ") { e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
  if (mod && e.code === "KeyY") { e.preventDefault(); redo(); return; }
  if (mod) return;
  if (e.code === "Space") { e.preventDefault(); togglePlay(); }
  else if (e.code === "KeyS") { e.preventDefault(); splitAtPlayhead(); }
  else if (e.code === "KeyD") { e.preventDefault(); duplicateSel(); }
  else if (e.code === "Delete" || e.code === "Backspace") { e.preventDefault(); deleteSel(); }
  else if (e.code === "ArrowRight") { e.preventDefault(); setPlayhead(S.playhead + (e.shiftKey ? 1 : 1 / 30)); }
  else if (e.code === "ArrowLeft") { e.preventDefault(); setPlayhead(S.playhead - (e.shiftKey ? 1 : 1 / 30)); }
  else if (e.code === "Escape") { S.sel = null; renderTimeline(); renderInspector(); }
}
window.addEventListener("resize", () => { if ($("#tl")) renderTimeline(); });
window.addEventListener("beforeunload", () => {
  if (S.saving === "saving" && S.project && S.plan) fetch(`/api/projects/${enc()}/plan`, { method: "PUT", keepalive: true, headers: { "content-type": "application/json" }, body: JSON.stringify(S.plan) });
});
