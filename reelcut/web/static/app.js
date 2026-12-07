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
function segc(opts, value, onChange) {
  return h("div", { class: "segc" }, Object.entries(opts).map(([v, l]) => h("button", { class: v === String(value) ? "on" : "", onclick: () => onChange(v) }, l)));
}
function sw(label, checked, onChange) {
  return h("label", { class: "switch" }, h("input", { type: "checkbox", checked, onchange: (e) => onChange(e.target.checked) }), h("span", { class: "knob" }), h("span", {}, label));
}

// ================================================================== vocab
const ROLES = { hook: "הוק", beat: "ביט", payoff: "שיא", cta: "קריאה לפעולה", broll: "B-roll" };
const REFRAME = { auto: "אוטו", left: "שמאל", center: "מרכז", right: "ימין" };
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
const JOBNAME = { analyze: "מנתח חומר", plan: "Claude עורך", revise: "Claude עורך", preview: "מרנדר תצוגה", render: "מרנדר סופי", learn: "לומד את הסגנון" };
const CATS = { pacing: "קצב", structure: "מבנה", hook: "הוק", text: "טקסט", captions: "כתוביות", look: "מראה", transitions: "מעברים", audio: "סאונד", length: "אורך", other: "כללי" };
const PERF = { views: "צפיות", reach: "חשיפה", likes: "לייקים", comments: "תגובות", saves: "שמירות", shares: "שיתופים", follows: "עוקבים חדשים", avg_watch_s: "צפייה ממוצעת (ש')" };

// ================================================================== timing (mirrors plan.py)
const outDur = (s) => Math.max(0, s.end - s.start) / (s.speed || 1);
function transAt(pl, i) {
  if (i >= pl.segments.length - 1) return 0;
  const a = pl.segments[i], b = pl.segments[i + 1];
  if (!a.transition || a.transition === "cut") return 0;
  const td = Math.min(Math.max(a.transition_duration || 0.4, 0.1), 1.5, 0.45 * outDur(a), 0.45 * outDur(b));
  return td >= 0.05 ? td : 0;
}
function timeline(pl) { let t = 0; return pl.segments.map((s, i) => { const d = outDur(s); const r = { start: t, dur: d }; t += d - transAt(pl, i); return r; }); }
function totalDur(pl) { if (!pl || !pl.segments.length) return 0; const tl = timeline(pl); const l = tl[tl.length - 1]; return l.start + l.dur; }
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
  pps: null, playhead: 0, job: null, pollTimer: null, playerTab: null, useMusic: true, showLog: false,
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
    S.index = p.analyzed ? await api("GET", `/api/projects/${encodeURIComponent(name)}/index`) : null;
    S.plan = p.plan ? normalize(clone(p.plan)) : null;
    if (switching) { S.hist = []; S.fut = []; S.sel = null; S.pps = null; S.playhead = 0; S.manual = false; S.panel = "chat"; }
    fixSel();
    S.job = p.job;
    renderProject();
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
  renderTop(); renderViewer(); renderPanel();
}

const running = () => S.job && S.job.status === "running";
const claudeBusy = () => running() && ["plan", "revise"].includes(S.job.kind);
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
  const o = S.project.outputs, k = S.playerTab;
  if (!k || !o[k] || !S.project.plan_mtime) return false;
  return o[k].mtime < S.project.plan_mtime - 0.5;
}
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
      isStale() ? h("div", { class: "stale" }, h("button", { disabled: running(), onclick: () => doRender(true) }, "העריכה השתנתה · רענן תצוגה")) : null,
      video || h("div", { class: "empty" }, "עוד אין תצוגה", h("button", { class: "btn sm", disabled: running(), onclick: () => doRender(true) }, icon("play"), "צור תצוגה מקדימה"))),
    avail.length > 1 ? segc({ preview: "תצוגה", final: "סופי" }, S.playerTab, (k) => { S.playerTab = k; renderViewer(); }) : null);
}
const player = () => $("#player");

// ================================================================== panel
const PANELS = { chat: ["chat", "שיחה"], media: ["film", "חומר"], post: ["post", "פוסט"], settings: ["sliders", "הגדרות"], versions: ["clock", "גרסאות"] };
function renderPanel() {
  const el = $("#panel");
  if (!el) return;
  const body = S.panel === "chat" ? chatPanel() : S.panel === "media" ? mediaPanel() : S.panel === "post" ? postPanel() : S.panel === "settings" ? settingsPanel() : versionsPanel();
  fill(el, 
    h("div", { class: "ptabs" }, Object.entries(PANELS).map(([k, [ic, l]]) => h("button", { class: S.panel === k ? "on" : "", onclick: () => { S.panel = k; renderPanel(); } }, icon(ic), l))),
    S.panel === "chat" ? body : h("div", { class: "pbody" }, body));
  if (S.panel === "chat") { const m = $(".msgs", el); if (m) m.scrollTop = m.scrollHeight; }
}

function chatPanel() {
  const msgs = S.project.chat || [];
  const input = h("textarea", { rows: 1, placeholder: "מה לשנות? או לשאול משהו…" });
  const grow = () => { input.style.height = "auto"; input.style.height = Math.min(140, input.scrollHeight) + "px"; };
  input.addEventListener("input", grow);
  const send = async () => {
    const t = input.value.trim();
    if (!t || running()) return;
    input.value = ""; grow();
    S.project.chat = [...msgs, { role: "user", text: t }];
    await startJob("revise", { instruction: t });
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  const sugg = ["תקצר את הפתיחה", "קצב מהיר יותר", "תוסיף הוק חזק", "מה אפשר לשפר?"];
  return h("div", { class: "chatwrap" },
    h("div", { class: "msgs" },
      msgs.length ? msgs.map((m) => h("div", { class: "msg " + (m.role === "user" ? "user" : "ai") + (m.error ? " err" : "") },
        m.role !== "user" ? h("div", { class: "who" }, "Claude",
          m.version ? h("span", { class: "chip ok ltr" }, m.version) : m.changed === false ? h("span", { class: "chip" }, "בלי שינוי") : null) : null,
        m.text)) : h("div", { class: "muted small", style: { textAlign: "center", marginTop: "20px" } }, "כתבו ל-Claude מה לשנות"),
      claudeBusy() ? h("div", { class: "typing" }, h("i"), h("i"), h("i")) : null),
    h("div", { class: "composer" },
      msgs.length < 3 ? h("div", { class: "sugg" }, sugg.map((s) => h("button", { onclick: () => { input.value = s; input.focus(); grow(); } }, s))) : null,
      h("div", { class: "box" }, input, h("button", { class: "btn icon primary", disabled: running(), onclick: send, title: "שלח (Enter)" }, icon("send")))));
}

function mediaPanel() {
  if (!S.index) return h("p", { class: "muted" }, "החומר עוד לא נותח");
  return Object.entries(S.index.clips).map(([cid, c]) => h("div", { class: "mclip" },
    h("div", { class: "row" }, h("strong", {}, cid), h("span", { class: "small muted grow" }, `${c.file} · ${fmt(c.duration)}s`)),
    h("div", { class: "mframes" }, c.frames.map((f) => h("div", { class: "mframe" + (f.weak ? " weak" : ""), title: "הוסף אחרי הסמן", onclick: () => insertAtPlayhead(cid, f.t, f.t + 2) },
      h("img", { src: f.url, loading: "lazy" }), h("span", { class: "t" }, fmt(f.t))))),
    c.lines && c.lines.length ? h("details", {}, h("summary", { class: "small muted", style: { marginTop: "6px", cursor: "pointer" } }, "תמלול"),
      h("div", { class: "lines" }, c.lines.map((l) => h("div", { class: "line", onclick: () => insertAtPlayhead(cid, Math.max(0, l.start - 0.05), l.end + 0.1) },
        h("span", { class: "ts" }, fmt(l.start)), h("span", {}, l.text))))) : null));
}

function postPanel() {
  const pl = S.plan, o = S.project.outputs;
  const perf = { ...(S.project.performance || {}) };
  return h("div", { class: "stack" },
    h("div", { class: "field" }, "טקסט לפוסט", h("textarea", { rows: 4, value: pl.ig_caption, onchange: (e) => edit((p) => (p.ig_caption = e.target.value), { tl: false, insp: false }) })),
    h("div", { class: "field" }, "האשטגים", h("input", { value: pl.hashtags.join(" "), onchange: (e) => edit((p) => (p.hashtags = e.target.value.split(/[\s,]+/).filter(Boolean)), { tl: false, insp: false }) })),
    h("div", { class: "row" }, h("div", { class: "field grow" }, "קאבר (שנייה)", h("input", { type: "number", step: 0.1, value: fmt(pl.cover_time), onchange: (e) => edit((p) => (p.cover_time = +e.target.value || 0), { tl: false, insp: false }) })),
      h("button", { class: "btn sm", style: { alignSelf: "end" }, onclick: () => { edit((p) => (p.cover_time = r2(S.playhead)), { tl: false, insp: false }); renderPanel(); } }, "מהסמן")),
    o.final ? h("div", { class: "row" },
      h("a", { class: "btn sm", href: o.final.url, download: `${S.project.name}.mp4` }, icon("down"), "רילז"),
      o.cover ? h("a", { class: "btn sm", href: o.cover.url, download: "" }, icon("down"), "קאבר") : null,
      o.post ? h("a", { class: "btn sm", href: o.post.url, target: "_blank" }, "טקסט") : null) : null,
    h("h3", {}, "ביצועים אחרי פרסום"),
    h("div", { class: "grid2" }, Object.entries(PERF).map(([k, l]) => h("div", { class: "field" }, l,
      h("input", { type: "number", min: 0, step: k === "avg_watch_s" ? 0.1 : 1, value: perf[k] ?? "", oninput: (e) => (perf[k] = e.target.value === "" ? null : +e.target.value) })))),
    h("div", { class: "row" },
      h("button", { class: "btn sm", onclick: async () => {
        try { const r = await api("PUT", `/api/projects/${enc()}/performance`, perf); S.project.performance = r; toast("נשמר"); } catch (e) { toast(e.message, true); }
      } }, "שמור מספרים"),
      h("button", { class: "btn sm", disabled: running(), onclick: async () => {
        await api("PUT", `/api/projects/${enc()}/performance`, perf).catch(() => {});
        startJob("learn");
      } }, icon("spark"), "למד מהתוצאות")));
}

function settingsPanel() {
  const p = S.project;
  const brief = h("textarea", { rows: 5, value: p.brief });
  const len = h("input", { type: "number", min: 5, max: 90, value: p.target_len || "", placeholder: "אוטומטי" });
  const font = h("input", { value: p.font || "Arial", class: "ltr", dir: "ltr" });
  const musicIn = h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async () => {
    const fd = new FormData(); fd.append("file", musicIn.files[0]);
    try { await api("POST", `/api/projects/${enc()}/music`, fd); toast("המוזיקה נשמרה"); await refreshMeta(); renderTimeline(); } catch (e) { toast(e.message, true); }
  } });
  return h("div", { class: "stack" },
    h("div", { class: "field" }, "הרעיון", brief),
    h("div", { class: "grid2" }, h("div", { class: "field" }, "אורך יעד", len), h("div", { class: "field" }, "פונט", font)),
    h("div", { class: "row" },
      h("button", { class: "btn sm", onclick: async () => {
        try { await api("PUT", `/api/projects/${enc()}/settings`, { brief: brief.value, target_len: len.value ? +len.value : null, font: font.value }); toast("נשמר"); await refreshMeta(); } catch (e) { toast(e.message, true); }
      } }, "שמור"),
      h("button", { class: "btn sm ghost", disabled: running(), onclick: () => { if (confirm("לבנות עריכה חדשה מאפס? הנוכחית תישמר בגרסאות.")) startJob("plan"); } }, "עריכה מאפס")),
    h("h3", {}, "מוזיקה"),
    h("div", { class: "row" },
      p.music ? h("span", { class: "chip" }, icon("music", 12), p.music) : h("span", { class: "muted small" }, "ללא"),
      h("button", { class: "btn sm", onclick: () => musicIn.click() }, p.music ? "החלף" : "העלה"),
      p.music ? h("button", { class: "btn sm ghost danger", onclick: async () => { await api("DELETE", `/api/projects/${enc()}/music`); await refreshMeta(); renderTimeline(); } }, "הסר") : null, musicIn),
    p.music ? sw("להשתמש ברינדור", S.useMusic, (v) => (S.useMusic = v)) : null);
}

function versionsPanel() {
  const vs = [...S.project.versions].reverse();
  return vs.map((v, k) => h("div", { class: "ver" },
    h("span", { class: "id" }, v.id), h("span", { class: "grow" }, v.label || "—"),
    h("span", { class: "small muted" }, new Date(v.mtime * 1000).toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit" })),
    k === 0 ? null : h("button", { class: "btn sm", onclick: async () => {
      try { await flushSave(false); await api("POST", `/api/projects/${enc()}/restore/${v.id}`); toast(`שוחזרה ${v.id}`); S.hist = []; S.fut = []; await openProject(S.project.name); } catch (e) { toast(e.message, true); }
    } }, "שחזר")));
}

// ================================================================== editing core
function snap() { S.hist.push(JSON.stringify(S.plan)); if (S.hist.length > 100) S.hist.shift(); S.fut = []; }
function edit(fn, opts = {}) {
  if (claudeBusy()) return toast("Claude עורך כרגע. רגע…", true);
  if (!opts.noSnap) snap();
  fn(S.plan);
  afterEdit(opts);
}
function afterEdit(opts = {}) {
  S.manual = true;
  fixSel();
  scheduleSave();
  if (opts.tl !== false) renderTimeline();
  if (opts.insp !== false) renderInspector();
}
function undo() { if (!S.hist.length) return; S.fut.push(JSON.stringify(S.plan)); S.plan = JSON.parse(S.hist.pop()); afterEdit(); }
function redo() { if (!S.fut.length) return; S.hist.push(JSON.stringify(S.plan)); S.plan = JSON.parse(S.fut.pop()); afterEdit(); }

function scheduleSave() { clearTimeout(S.saveT); setSaveState("saving"); S.saveT = setTimeout(() => flushSave(false).catch(() => {}), 700); }
async function flushSave(snapshot) {
  clearTimeout(S.saveT);
  if (!S.plan) return;
  if (!S.manual && !snapshot && S.saving !== "saving") return;
  try {
    const r = await api("PUT", `/api/projects/${enc()}/plan?snapshot=${snapshot ? "true" : "false"}`, S.plan);
    S.project.plan_mtime = r.plan_mtime;
    setSaveState("saved");
    if (!isStale() !== !$(".stale")) renderViewer();
  } catch (e) { setSaveState("error"); toast(e.message, true); throw e; }
}

// ================================================================== jobs
async function startJob(kind, body) {
  try {
    if (S.plan && kind !== "analyze") { await flushSave(S.manual && ["revise", "render", "plan"].includes(kind)); S.manual = false; }
    if (kind === "revise") S.preRevise = JSON.stringify(S.plan);
    S.job = await api("POST", `/api/projects/${enc()}/${kind}`, body || {});
    S.showLog = false;
    if (S.plan) { renderTop(); renderPanel(); renderTimeline(); renderViewer(); } else renderProject();
    poll();
  } catch (e) { toast(e.message, true); if (kind === "revise") await refreshMeta().catch(() => {}); }
}
function doRender(preview) { startJob("render", { preview, use_music: S.useMusic }); }

function poll() {
  clearInterval(S.pollTimer);
  const name = S.project.name;
  S.pollTimer = setInterval(async () => {
    let j;
    try { j = await api("GET", `/api/projects/${encodeURIComponent(name)}/job`); } catch { return; }
    if (!S.project || S.project.name !== name) return clearInterval(S.pollTimer);
    S.job = j;
    if (j && j.status === "running") { const l = $("#joblog"); if (l) { l.textContent = j.logs.join("\n"); l.scrollTop = l.scrollHeight; } return; }
    clearInterval(S.pollTimer);
    if (!j) return;
    if (j.status === "error") { toast(j.error || "נכשל", true); }
    if (["analyze", "plan", "revise"].includes(j.kind) || !S.plan) {
      if (j.kind === "revise" || j.kind === "plan") S.panel = "chat";
      const pre = S.preRevise; S.preRevise = null;
      await openProject(name);
      // after Claude changes the edit, Ctrl+Z goes back to the plan before it
      const last = (S.project.chat || []).slice(-1)[0];
      if (pre && j.status === "done" && last && last.version) { S.hist.push(pre); S.fut = []; renderTimeline(); }
    } else {
      if (j.status === "done") {
        if (j.kind === "render") { S.playerTab = "final"; toast("הרילז מוכן"); }
        if (j.kind === "preview") S.playerTab = "preview";
        if (j.kind === "learn") toast("פרופיל הסגנון עודכן");
        if (j.kind === "render" && j.logs.some((l) => l.includes("פרופיל הסגנון עודכן"))) toast("הרילז מוכן · הסגנון שלך עודכן");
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
  if (sel && sel.kind === "seg" && S.plan.segments[sel.i]) fill(el, ...segInspector(sel.i));
  else if (sel && sel.kind === "ov" && S.plan.overlays[sel.i]) fill(el, ...ovInspector(sel.i));
  else fill(el, ...reelInspector());
}

function reelInspector() {
  const pl = S.plan;
  return [
    h("div", { class: "ihead" }, h("h2", {}, pl.title || "הרילז"), h("span", { class: "chip" }, `${fmt(totalDur(pl))} ש' · ${pl.segments.length} שוטים`)),
    pl.concept ? h("p", { class: "why", style: { margin: "0 0 12px" } }, pl.concept) : null,
    sw("כתוביות לדיבור", pl.captions, (v) => edit((p) => (p.captions = v))),
    sw("פתיחה בעמעום", pl.fade_in, (v) => edit((p) => (p.fade_in = v))),
    sw("סיום בעמעום", pl.fade_out, (v) => edit((p) => (p.fade_out = v))),
    pl.notes ? h("div", { class: "insight", style: { marginTop: "12px" } }, h("strong", {}, "הערות של Claude: "), pl.notes) : null,
    h("p", { class: "small muted", style: { marginTop: "16px" } }, "בחרו שוט, טקסט או מעבר בציר הזמן · S חיתוך · Delete מחיקה · ⌘Z ביטול"),
  ];
}

function segInspector(i) {
  const pl = S.plan, s = pl.segments[i], clip = S.index.clips[s.clip_id];
  const set = (k, v, opts) => edit((p) => (p.segments[i][k] = v), opts);
  const tabs = { clip: "קליפ", look: "מראה", transition: "מעבר" };
  if (!tabs[S.inspTab]) S.inspTab = "clip";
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
    video.addEventListener("loadedmetadata", () => { video.currentTime = s.start; });
    video.addEventListener("timeupdate", () => { if (stopAt != null && video.currentTime >= stopAt) { video.pause(); stopAt = null; } });
    let crop = null;
    const ratio = (9 / 16) / (clip.display_w / clip.display_h);
    if (ratio < 0.99) {
      const fx = { left: 0.3, right: 0.7, center: 0.5, auto: 0.5 }[s.reframe];
      crop = h("div", { class: "cropbox" + (s.reframe === "auto" ? " auto" : ""), style: { left: `${clamp(fx - ratio / 2, 0, 1 - ratio) * 100}%`, width: `${ratio * 100}%` } });
    }
    const num = (k, step, min, max) => h("input", { type: "number", step, min, max, value: Number(s[k]).toFixed(2), onchange: (e) => set(k, clamp(parseFloat(e.target.value) || 0, min, max)) });
    const words = clip.words.filter((w) => w.end > s.start - 2 && w.start < s.end + 2);
    const inSeg = (w) => w.start >= s.start - 0.02 && w.end <= s.end + 0.05;
    body = h("div", { class: "isplit" },
      h("div", { class: "stack" }, h("div", { class: "src" }, video, crop),
        h("div", { class: "row" },
          h("button", { class: "btn sm", onclick: () => { video.currentTime = s.start; stopAt = s.end; video.play(); } }, icon("play", 12), "נגן"),
          h("button", { class: "btn sm", title: "נקודת התחלה במיקום הנגן", onclick: () => set("start", Math.min(r2(video.currentTime), s.end - 0.1)) }, "⇤ כאן"),
          h("button", { class: "btn sm", title: "נקודת סוף במיקום הנגן", onclick: () => set("end", Math.max(r2(video.currentTime), s.start + 0.1)) }, "כאן ⇥"))),
      h("div", { class: "stack" },
        h("div", { class: "grid2" },
          h("div", { class: "field" }, "התחלה", num("start", 0.05, 0, clip.duration)),
          h("div", { class: "field" }, "סוף", num("end", 0.05, 0, clip.duration))),
        h("div", { class: "field" }, "מהירות", segc({ 0.5: "0.5×", 0.75: "0.75×", 1: "1×", 1.25: "1.25×", 1.5: "1.5×", 2: "2×" }, String(s.speed), (v) => set("speed", +v))),
        h("div", { class: "field" }, `עוצמת סאונד ${Math.round(s.volume * 100)}%`,
          h("div", { class: "row" }, h("input", { type: "range", min: 0, max: 2, step: 0.05, value: s.volume, class: "grow", onchange: (e) => set("volume", +e.target.value) }),
            sw("סאונד", s.keep_audio, (v) => set("keep_audio", v)))),
        h("div", { class: "field" }, "תפקיד", segc(ROLES, s.role, (v) => set("role", v))),
        words.length ? h("div", { class: "field" }, "דיבור · לחיצה = התחלה · Shift = סוף",
          h("div", { class: "words" }, words.map((w) => h("span", { style: inSeg(w) ? {} : { opacity: 0.4 }, title: `${fmt(w.start)}-${fmt(w.end)}`,
            onclick: (e) => e.shiftKey ? set("end", r2(w.end + 0.08)) : set("start", Math.max(0, r2(w.start - 0.05))) }, w.word)))) : null));
  } else if (S.inspTab === "look") {
    const f = frameNear(s.clip_id, (s.start + s.end) / 2);
    body = h("div", { class: "stack" },
      h("div", { class: "field" }, "מסגור אנכי", segc(REFRAME, s.reframe, (v) => set("reframe", v))),
      h("div", { class: "field" }, "זום", segc(ZOOMS, s.zoom, (v) => set("zoom", v))),
      h("div", { class: "field" }, h("div", { class: "row" }, h("span", { class: "grow" }, "צבע"),
        h("button", { class: "btn sm ghost", onclick: () => edit((p) => p.segments.forEach((x) => (x.look = s.look))) }, "החל על כל השוטים")),
        h("div", { class: "looks" }, Object.entries(LOOKS).map(([k, [l, css]]) => h("div", { class: "look" + (s.look === k ? " on" : ""), onclick: () => set("look", k) },
          f ? h("img", { src: f, style: { filter: css } }) : null, l)))));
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

function ovInspector(i) {
  const o = S.plan.overlays[i];
  const set = (k, v, opts) => edit((p) => (p.overlays[i][k] = v), opts);
  return [
    h("div", { class: "ihead" }, h("h2", {}, "טקסט על המסך"),
      h("button", { class: "btn icon ghost danger", title: "מחק", onclick: deleteSel }, icon("trash"))),
    h("div", { class: "stack" },
      h("textarea", { rows: 2, value: o.text, onchange: (e) => set("text", e.target.value) }),
      h("div", { class: "grid2" },
        h("div", { class: "field" }, "מ-", h("input", { type: "number", step: 0.1, value: fmt(o.start), onchange: (e) => set("start", Math.max(0, +e.target.value)) })),
        h("div", { class: "field" }, "עד", h("input", { type: "number", step: 0.1, value: fmt(o.end), onchange: (e) => set("end", Math.max(o.start + 0.2, +e.target.value)) }))),
      h("div", { class: "field" }, "מיקום", segc(POS, o.position, (v) => set("position", v))),
      h("div", { class: "field" }, "סגנון", segc(OSTYLE, o.style, (v) => set("style", v))),
      h("div", { class: "field" }, "כניסה", segc(ANIMS, o.animation, (v) => set("animation", v)))),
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

function renderTimeline() {
  const el = $("#tl");
  if (!el || !S.plan) return;
  const pl = S.plan, tl = timeline(pl), total = totalDur(pl);
  const scroller0 = $(".tlscroll", el);
  const keepScroll = scroller0 ? scroller0.scrollLeft : 0;
  const avail = Math.max(300, (el.clientWidth || 900) - 60);
  if (!S.pps) S.pps = clamp(avail / Math.max(total, 1), 12, 220);
  const pps = S.pps, X = (t) => 12 + t * pps;
  const width = X(total) + 200;

  // ruler
  const step = [0.5, 1, 2, 5, 10, 15, 30].find((s) => s * pps >= 56) || 60;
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
    const fx = [s.zoom !== "none" ? "⤢" : "", s.speed !== 1 ? `${s.speed}×` : "", !s.keep_audio ? "🔇" : s.volume !== 1 ? `${Math.round(s.volume * 100)}%` : ""].filter(Boolean).join(" ");
    const c = h("div", { class: "tclip" + (S.sel && S.sel.kind === "seg" && S.sel.i === i ? " sel" : ""), "data-i": i,
      style: { left: X(start) + "px", width: w + "px", zIndex: i + 1 } },
      strip, h("div", { class: "bar", style: { background: `var(--${s.role})` } }),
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
  const ctrack = h("div", { class: "track h-cc" });
  if (pl.captions) for (const w of outputWords(pl, tl)) ctrack.append(h("div", { class: "ccw", style: { left: X(w.start) + "px", width: Math.max(3, (w.end - w.start) * pps - 1) + "px" }, title: w.word }, (w.end - w.start) * pps > 22 ? w.word : ""));

  // music track
  const mtrack = h("div", { class: "track h-music" },
    S.project.music ? h("div", { class: "mus", style: { width: (X(total) - 12) + "px", left: "12px", opacity: S.useMusic ? 1 : 0.4 } }, "♪ ", S.project.music) :
      h("span", { class: "addhint", onclick: () => { S.panel = "settings"; renderPanel(); } }, "+ מוזיקה"));

  const ph = h("div", { class: "ph", id: "ph", style: { left: X(S.playhead) + "px" } });
  const inner = h("div", { class: "tlinner", style: { width: width + "px" } }, ruler, ttrack, vtrack, ctrack, mtrack, ph);
  const scroller = h("div", { class: "tlscroll" }, inner);
  scroller.addEventListener("wheel", (e) => { if (e.ctrlKey || e.metaKey) { e.preventDefault(); zoomBy(e.deltaY < 0 ? 1.15 : 1 / 1.15); } }, { passive: false });

  const bar = h("div", { class: "tlbar" },
    h("button", { class: "btn icon ghost", id: "playbtn", title: "נגן/עצור (רווח)", onclick: togglePlay }, icon(player() && !player().paused ? "pause" : "play")),
    h("span", { class: "time", id: "tltime" }, `${tc(S.playhead)} / ${tc(total)}`),
    h("span", { class: "sep" }),
    h("button", { class: "btn icon ghost", title: "חתוך בסמן (S)", onclick: splitAtPlayhead }, icon("cut")),
    h("button", { class: "btn icon ghost", title: "שכפל (D)", disabled: !S.sel, onclick: duplicateSel }, icon("copy")),
    h("button", { class: "btn icon ghost", title: "מחק (Delete)", disabled: !S.sel, onclick: deleteSel }, icon("trash")),
    h("button", { class: "btn icon ghost", title: "הוסף טקסט בסמן", onclick: addText }, icon("text")),
    h("span", { class: "sep" }),
    h("button", { class: "btn icon ghost", title: "בטל (⌘Z)", disabled: !S.hist.length, onclick: undo }, icon("undo")),
    h("button", { class: "btn icon ghost", title: "בצע שוב (⇧⌘Z)", disabled: !S.fut.length, onclick: redo }, icon("redo")),
    h("div", { class: "grow" }),
    h("button", { class: "btn icon ghost", title: "הקטן", onclick: () => zoomBy(1 / 1.3) }, icon("zout")),
    h("input", { type: "range", min: 8, max: 260, value: pps, style: { width: "110px" }, oninput: (e) => { S.pps = +e.target.value; renderTimeline(); } }),
    h("button", { class: "btn icon ghost", title: "הגדל", onclick: () => zoomBy(1.3) }, icon("zin")),
    h("button", { class: "btn sm ghost", title: "התאם לרוחב", onclick: () => { S.pps = null; renderTimeline(); } }, "התאם"));

  const heads = h("div", { class: "tlheads" },
    h("div", { style: { height: "30px" }, title: "טקסטים" }, icon("text", 14)), h("div", { style: { height: "70px" }, title: "וידאו" }, icon("video", 14)),
    h("div", { style: { height: "22px" }, title: "כתוביות" }, icon("cc", 14)), h("div", { style: { height: "24px" }, title: "מוזיקה" }, icon("music", 14)));

  fill(el, bar, h("div", { class: "tlbody" }, heads, scroller), claudeBusy() ? h("div", { class: "tlbusy" }, "Claude עורך…") : null);
  scroller.scrollLeft = keepScroll;
}

function outputWords(pl, tl) {
  const out = [];
  pl.segments.forEach((s, i) => {
    if (!s.keep_audio) return;
    const c = S.index.clips[s.clip_id];
    if (!c) return;
    const sp = s.speed || 1, off = tl[i].start;
    const lo = off + (i > 0 ? transAt(pl, i - 1) / 2 : 0), hi = off + tl[i].dur - transAt(pl, i) / 2;
    for (const w of c.words) if (w.start >= s.start - 0.02 && w.end <= s.end + 0.05) {
      const ws = off + (w.start - s.start) / sp, we = off + (Math.min(w.end, s.end) - s.start) / sp;
      if (ws >= lo - 0.01 && ws < hi) out.push({ word: w.word, start: ws, end: Math.min(we, hi) });
    }
  });
  return out;
}

function zoomBy(f) { S.pps = clamp((S.pps || 40) * f, 8, 260); renderTimeline(); const sc = $(".tlscroll"); if (sc) sc.scrollLeft = Math.max(0, 12 + S.playhead * S.pps - sc.clientWidth / 2); }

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
  const sc = $(".tlscroll");
  if (sc && !seekPlayer) { const x = 12 + S.playhead * S.pps; if (x > sc.scrollLeft + sc.clientWidth - 40) sc.scrollLeft = x - 80; }
}
function togglePlay() { const v = player(); if (!v) return toast("אין עדיין תצוגה מקדימה"); v.paused ? v.play() : v.pause(); }
function updatePlayBtn() { const b = $("#playbtn"); const v = player(); if (b) fill(b, icon(v && !v.paused ? "pause" : "play")); }

function scrubStart(e, ruler) {
  const rect = () => ruler.getBoundingClientRect();
  const at = (ev) => (ev.clientX - rect().left - 12) / S.pps;
  S.scrubbing = true;
  setPlayhead(at(e));
  const move = (ev) => setPlayhead(at(ev));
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
  let moved = false, snapped = false, ins = null, marker = null;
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
    if (!snapped) { snap(); snapped = true; }
    const dsrc = (dx / S.pps) * (seg0.speed || 1);
    const s = S.plan.segments[i];
    if (mode === "trimL") s.start = r2(clamp(seg0.start + dsrc, 0, seg0.end - 0.15));
    else s.end = r2(clamp(seg0.end + dsrc, seg0.start + 0.15, clipDur));
    S.sel = { kind: "seg", i };
    renderTimeline();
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
    if (snapped) afterEdit({ tl: true });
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
    renderTimeline();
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
  if (S.sel.kind === "seg") { if (S.plan.segments.length <= 1) return toast("חייב להישאר שוט אחד"); edit((p) => p.segments.splice(S.sel.i, 1)); }
  else { edit((p) => p.overlays.splice(S.sel.i, 1)); S.sel = null; renderInspector(); }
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

function onKey(e) {
  if (!S.plan || !$("#tl")) return;
  const tag = (e.target.tagName || "").toLowerCase();
  if (["input", "textarea", "select"].includes(tag) || e.target.isContentEditable) return;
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
