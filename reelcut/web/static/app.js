"use strict";
/* reelcut web UI: vanilla JS, no build step. */

// ------------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const k of kids.flat(Infinity)) {
    if (k == null || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}
const fmt = (t) => (Math.round(t * 10) / 10).toFixed(1);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const clone = (o) => JSON.parse(JSON.stringify(o));

let toastTimer;
function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), isErr ? 7000 : 3000);
}

async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) {
    opts.headers["content-type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => null);
  if (!r.ok) {
    let d = data && data.detail;
    if (Array.isArray(d)) d = d.map((x) => x.msg).join(", ");
    throw new Error(d || `שגיאה ${r.status}`);
  }
  return data;
}

const ROLES = { hook: "הוק", beat: "ביט", payoff: "שיא", cta: "קריאה לפעולה", broll: "B-roll" };
const REFRAME = { auto: "אוטומטי (פנים)", center: "מרכז", left: "שמאל", right: "ימין" };
const POS = { top: "למעלה", center: "מרכז", bottom: "למטה" };
const OSTYLE = { hook: "כותרת הוק", label: "תווית", cta: "קריאה לפעולה" };
const JOBNAME = { analyze: "ניתוח חומר", plan: "תכנון עריכה", revise: "עדכון עריכה", preview: "תצוגה מקדימה", render: "רינדור סופי" };

// ------------------------------------------------------------------ state
const S = {
  project: null,   // server detail
  index: null,     // footage index
  plan: null,      // working copy of the plan
  dirty: false,
  sel: null,       // {kind:'seg'|'ov', i}
  job: null,
  pollTimer: null,
  playerTab: null, // 'preview' | 'final'
  useMusic: true,
};

// ------------------------------------------------------------------ router
window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });
route();

function route() {
  clearInterval(S.pollTimer);
  const m = location.hash.match(/^#\/p\/(.+)$/);
  if (m) openProject(decodeURIComponent(m[1]));
  else renderHome();
}

function topbar(...extra) {
  return h("div", { class: "topbar" },
    h("a", { class: "logo", href: "#/" }, h("span", {}, "reel"), "cut"),
    ...extra);
}

// ------------------------------------------------------------------ home
async function renderHome() {
  S.project = S.plan = S.index = null; S.dirty = false;
  const app = $("#app");
  app.replaceChildren(topbar(h("div", { class: "grow" })), h("div", { class: "home" }, h("div", { class: "muted" }, "טוען…")));
  let projects = [];
  try { projects = await api("GET", "/api/projects"); } catch (e) { toast(e.message, true); }

  const grid = h("div", { class: "projects" }, projects.map((p) =>
    h("a", { class: "pcard", href: `#/p/${encodeURIComponent(p.name)}` },
      h("div", { class: "thumb", style: p.thumb ? { backgroundImage: `url("${p.thumb}")` } : {} }),
      h("div", { class: "body" },
        h("strong", {}, p.name),
        h("div", { class: "brief" }, p.brief),
        h("div", { class: "chips" },
          h("span", { class: "chip" }, `${p.clips} קליפים`),
          p.job && p.job.status === "running" ? h("span", { class: "chip run" }, JOBNAME[p.job.kind] + "…") : null,
          p.outputs.final ? h("span", { class: "chip ok" }, "רילז מוכן") :
            p.has_plan ? h("span", { class: "chip" }, "יש עריכה") :
              p.analyzed ? h("span", { class: "chip" }, "נותח") : h("span", { class: "chip" }, "חדש"))))));

  $(".home").replaceChildren(
    h("div", { class: "hero" },
      h("h1", {}, "מחומר גלם לרילז"),
      h("p", { class: "muted" }, "מעלים את הצילומים, כותבים מה הרעיון, ו-Claude עורך. אחר כך משנים בשיחה או ידנית.")),
    newProjectForm(),
    projects.length ? h("div", {}, h("h2", { style: { marginBottom: "12px" } }, "הפרויקטים שלי"), grid) : null);
}

function newProjectForm() {
  let files = [];
  const list = h("div", { class: "filelist" });
  const input = h("input", { type: "file", multiple: true, accept: "video/*", class: "hidden", onchange: () => add(input.files) });
  const drop = h("div", { class: "drop", onclick: () => input.click() },
    h("div", {}, "גררו לכאן את קבצי חומר הגלם או לחצו לבחירה"), list, input);
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => add(e.dataTransfer.files));
  function add(fl) {
    files = files.concat([...fl].filter((f) => f.type.startsWith("video/") || /\.(mp4|mov|m4v|mkv|webm|avi|mts)$/i.test(f.name)));
    list.replaceChildren(...files.map((f, i) => h("span", { class: "chip" }, `${f.name} (${(f.size / 1e6).toFixed(0)}MB) `,
      h("a", { href: "#", onclick: (e) => { e.preventDefault(); e.stopPropagation(); files.splice(i, 1); add([]); } }, "✕"))));
  }
  const name = h("input", { placeholder: "למשל: boker-bayam", class: "ltr", dir: "ltr" });
  const brief = h("textarea", { rows: 4, placeholder: "מה הרעיון של הסרטון? מה הסיפור, למי הוא מיועד, איזו אווירה, איך הוא נגמר…" });
  const length = h("input", { type: "number", min: 5, max: 90, placeholder: "אוטומטי" });
  const lang = h("select", {}, h("option", { value: "he" }, "עברית"), h("option", { value: "en" }, "English"), h("option", { value: "ar" }, "العربية"), h("option", { value: "ru" }, "Русский"));
  const bar = h("div", {}, h("div"));
  const prog = h("div", { class: "progress hidden" }, bar.firstChild);
  const submit = h("button", { class: "btn primary", type: "submit" }, "צור פרויקט");

  const form = h("form", { class: "card", onsubmit: (e) => {
    e.preventDefault();
    const n = name.value.trim();
    if (!/^[\w\-]{1,60}$/u.test(n)) return toast("שם הפרויקט: אותיות, ספרות, '-' או '_' בלבד", true);
    if (!brief.value.trim()) return toast("כתבו את הרעיון של הסרטון", true);
    if (!files.length) return toast("בחרו לפחות קובץ וידאו אחד", true);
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
    h("div", { class: "head" }, h("h2", {}, "פרויקט חדש")),
    h("div", { class: "newform" },
      h("label", { class: "field" }, "שם הפרויקט", name),
      h("div", { class: "row" },
        h("label", { class: "field grow" }, "אורך יעד (שניות)", length),
        h("label", { class: "field grow" }, "שפת הדיבור", lang)),
      h("label", { class: "field full" }, "הרעיון שמאחורי הסרטון", brief),
      h("div", { class: "full" }, drop),
      h("div", { class: "full" }, prog),
      h("div", { class: "full row" }, submit)));
  return form;
}

// ------------------------------------------------------------------ project
async function openProject(name, keepSel = false) {
  try {
    const p = await api("GET", `/api/projects/${encodeURIComponent(name)}`);
    S.project = p;
    S.plan = p.plan ? clone(p.plan) : null;
    S.dirty = false;
    if (!keepSel) S.sel = S.plan && S.plan.segments.length ? { kind: "seg", i: 0 } : null;
    if (S.sel && S.plan && S.sel.kind === "seg" && S.sel.i >= S.plan.segments.length) S.sel = null;
    S.index = p.analyzed ? await api("GET", `/api/projects/${encodeURIComponent(name)}/index`) : null;
    S.job = p.job;
    renderProject();
    if (S.job && S.job.status === "running") poll();
  } catch (e) {
    toast(e.message, true);
    $("#app").replaceChildren(topbar(), h("div", { class: "home" }, h("p", {}, e.message), h("a", { class: "btn", href: "#/" }, "חזרה")));
  }
}

const enc = () => encodeURIComponent(S.project.name);
const planDuration = (pl) => (pl ? pl.segments.reduce((a, s) => a + Math.max(0, s.end - s.start) / (s.speed || 1), 0) : 0);
const running = () => S.job && S.job.status === "running";

function markDirty() {
  S.dirty = true;
  renderSaveBar();
}

function renderProject() {
  const p = S.project;
  const busy = running();
  const app = $("#app");
  const actions = h("div", { class: "row" },
    p.analyzed && S.plan ? h("button", { class: "btn", disabled: busy, onclick: () => doRender(true) }, "▶ תצוגה מקדימה") : null,
    p.analyzed && S.plan ? h("button", { class: "btn primary", disabled: busy, onclick: () => doRender(false) }, "רנדר סופי") : null);

  app.replaceChildren(
    topbar(h("span", { class: "muted" }, "/"), h("span", { class: "title" }, p.name), h("div", { class: "grow" }), actions),
    h("div", { class: "layout" },
      h("aside", { class: "side" }, playerCard(), jobCard(), S.plan ? chatCard() : null),
      h("main", { class: "main" }, ...mainCards())));
  renderSaveBar();
}

function mainCards() {
  const p = S.project;
  const steps = h("div", { class: "steps" },
    step("חומר הועלה", true), step("נותח", p.analyzed), step("עריכה", !!S.plan), step("רילז סופי", !!p.outputs.final));
  if (!p.analyzed) {
    return [steps, h("div", { class: "card cta" },
      h("div", { class: "grow" }, h("h2", {}, "שלב 1: ניתוח החומר"),
        h("p", {}, "תמלול הדיבור, זיהוי שוטים ושקטים ודגימת פריימים. רץ על המחשב שלך. בפעם הראשונה יורד מודל התמלול, אז זה לוקח קצת יותר.")),
      h("button", { class: "btn primary", disabled: running(), onclick: () => startJob("analyze") }, "נתח את החומר")),
      settingsCard()];
  }
  if (!S.plan) {
    return [steps, h("div", { class: "card cta" },
      h("div", { class: "grow" }, h("h2", {}, "שלב 2: Claude עורך"),
        h("p", {}, "Claude יצפה בחומר, יקרא את הרעיון ויבנה תוכנית עריכה. אפשר לשנות הכל אחר כך.")),
      h("button", { class: "btn primary", disabled: running(), onclick: () => startJob("plan") }, "צור עריכה")),
      settingsCard(), footageCard()];
  }
  return [steps, timelineCard(), inspectorCard(), overlaysCard(), postCard(), footageCard(), settingsCard(), versionsCard()];
}

const step = (label, done) => h("div", { class: "step" + (done ? " done" : "") }, h("span", { class: "dot" }), label);

// ---------------- player
function playerCard() {
  const o = S.project.outputs;
  const avail = ["preview", "final"].filter((k) => o[k]);
  if (!S.playerTab || !o[S.playerTab]) {
    S.playerTab = avail.sort((a, b) => o[b].mtime - o[a].mtime)[0] || null;
  }
  const out = S.playerTab ? o[S.playerTab] : null;
  const video = out ? h("video", { id: "player", src: `${out.url}?v=${out.mtime}`, controls: true, playsinline: true, ontimeupdate: updatePlayhead }) : null;
  const stale = out && S.project.versions.length && out.mtime < Math.max(...S.project.versions.map((v) => v.mtime));
  return h("div", { class: "card" },
    h("div", { class: "head" }, h("h2", {}, "הרילז"),
      avail.length > 1 ? h("div", { class: "tabs" }, avail.map((k) => h("button", { class: S.playerTab === k ? "on" : "", onclick: () => { S.playerTab = k; renderProject(); } }, k === "final" ? "סופי" : "תצוגה מקדימה"))) : null),
    h("div", { class: "phone" }, video || h("div", { class: "empty" }, S.plan ? "לחצו על \"תצוגה מקדימה\" כדי לראות את העריכה" : "הסרטון יופיע כאן")),
    stale ? h("p", { class: "small muted" }, "⚠ העריכה השתנתה מאז הרינדור האחרון") : null,
    o.final ? h("div", { class: "row", style: { marginTop: "12px" } },
      h("a", { class: "btn small", href: o.final.url, download: `${S.project.name}.mp4` }, "⬇ הורדת הרילז"),
      o.cover ? h("a", { class: "btn small", href: o.cover.url, download: "" }, "⬇ קאבר") : null,
      o.post ? h("a", { class: "btn small", href: o.post.url, target: "_blank" }, "טקסט לפוסט") : null) : null);
}

function updatePlayhead() {
  const v = $("#player"), ph = $("#playhead");
  if (!v || !ph) return;
  const total = planDuration(S.plan) || 1;
  ph.style.left = clamp(100 * v.currentTime / total, 0, 100) + "%";
}

// ---------------- jobs
function jobCard() {
  const j = S.job;
  if (!j) return null;
  const r = j.status === "running";
  return h("div", { class: "card job" },
    h("div", { class: "status" },
      r ? h("span", { class: "spinner" }) : j.status === "error" ? h("span", { class: "err" }, "✕") : h("span", { style: { color: "var(--ok)" } }, "✓"),
      `${JOBNAME[j.kind] || j.kind}${r ? "…" : j.status === "error" ? " נכשל" : " הסתיים"}`,
      h("div", { class: "grow" }),
      !r ? h("button", { class: "btn small ghost", onclick: () => { S.job = null; renderProject(); } }, "סגור") : null),
    j.error ? h("p", { class: "err" }, j.error) : null,
    h("div", { class: "log", id: "log" }, j.logs.join("\n")));
}

async function startJob(kind, body) {
  try {
    if (S.dirty && kind !== "analyze") await savePlan(true);
    const url = `/api/projects/${enc()}/${kind}`;
    S.job = await api("POST", url, body || {});
    renderProject();
    poll();
  } catch (e) { toast(e.message, true); }
}

function doRender(preview) {
  startJob("render", { preview, use_music: S.useMusic });
}

function poll() {
  clearInterval(S.pollTimer);
  const name = S.project.name;
  S.pollTimer = setInterval(async () => {
    try {
      const j = await api("GET", `/api/projects/${encodeURIComponent(name)}/job`);
      if (!S.project || S.project.name !== name) return clearInterval(S.pollTimer);
      S.job = j;
      if (!j || j.status !== "running") {
        clearInterval(S.pollTimer);
        if (j && j.status === "done") {
          toast(`${JOBNAME[j.kind]} הסתיים`);
          if (j.kind === "preview" || j.kind === "render") S.playerTab = j.kind === "render" ? "final" : "preview";
        }
        if (S.dirty && !(j && ["plan", "revise"].includes(j.kind))) { renderProject(); return; }
        await openProject(name, true);
        return;
      }
      const log = $("#log");
      if (log) { log.textContent = j.logs.join("\n"); log.scrollTop = log.scrollHeight; }
    } catch (e) { /* keep polling */ }
  }, 1000);
}

// ---------------- chat
function chatCard() {
  const msgs = S.project.versions.filter((v) => v.label).map((v) =>
    h("div", { class: "msg" + (/^(עריכה ראשונה|עריכה ידנית|שחזור)/.test(v.label) ? "" : " me") },
      h("div", {}, v.label), h("div", { class: "meta ltr" }, v.id)));
  const input = h("textarea", { rows: 2, placeholder: "מה לשנות? למשל: תפתח עם השוט הכי מפתיע ותקצר ל-20 שניות" });
  const send = () => {
    const t = input.value.trim();
    if (!t) return;
    startJob("revise", { instruction: t });
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); });
  const sug = ["תקצר את הפתיחה", "קצב מהיר יותר", "תוריד את החלקים החלשים", "תוסיף טקסט הוק חזק בהתחלה", "תסיים עם קריאה לעקוב"];
  const box = h("div", { class: "msgs" }, msgs);
  setTimeout(() => (box.scrollTop = box.scrollHeight));
  return h("div", { class: "card chat" },
    h("div", { class: "head", style: { marginBottom: 0 } }, h("h2", {}, "לשנות בשיחה")),
    box,
    h("div", { class: "suggest" }, sug.map((s) => h("button", { onclick: () => { input.value = s; input.focus(); } }, s))),
    input,
    h("div", { class: "row" }, h("span", { class: "small muted grow" }, "Ctrl/⌘ + Enter לשליחה"),
      h("button", { class: "btn primary small", disabled: running(), onclick: send }, "שלח ל-Claude")));
}

// ---------------- timeline
function frameNear(cid, t) {
  const c = S.index && S.index.clips[cid];
  if (!c || !c.frames.length) return null;
  let best = c.frames[0];
  for (const f of c.frames) if (Math.abs(f.t - t) < Math.abs(best.t - t)) best = f;
  return best.url;
}

function timelineCard() {
  const pl = S.plan;
  const total = planDuration(pl) || 1;
  let dragFrom = null;
  const track = h("div", { class: "track" }, pl.segments.map((s, i) => {
    const d = (s.end - s.start) / (s.speed || 1);
    const img = frameNear(s.clip_id, s.start + Math.min(0.5, d / 2));
    const el = h("div", {
      class: "seg" + (S.sel && S.sel.kind === "seg" && S.sel.i === i ? " sel" : ""),
      style: { flex: `${d} 0 0`, backgroundImage: img ? `url("${img}")` : "none" },
      draggable: "true", title: s.reason,
      onclick: () => { select("seg", i); seekOutput(segOffset(i)); },
      ondragstart: (e) => { dragFrom = i; el.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; },
      ondragend: () => el.classList.remove("dragging"),
      ondragover: (e) => { e.preventDefault(); el.classList.add("dropbefore"); },
      ondragleave: () => el.classList.remove("dropbefore"),
      ondrop: (e) => {
        e.preventDefault(); el.classList.remove("dropbefore");
        if (dragFrom == null || dragFrom === i) return;
        const [m] = pl.segments.splice(dragFrom, 1);
        const to = dragFrom < i ? i - 1 : i;
        pl.segments.splice(to, 0, m);
        S.sel = { kind: "seg", i: to };
        markDirty(); rerenderEditor();
      },
    },
      h("div", { class: "bar", style: { background: `var(--${s.role})` } }),
      h("div", { class: "lbl" }, h("span", {}, `${i + 1}`), h("span", {}, `${fmt(d)}s`)));
    return el;
  }));
  const ov = h("div", { class: "otrack" }, pl.overlays.map((o, i) =>
    h("div", {
      class: "ov" + (S.sel && S.sel.kind === "ov" && S.sel.i === i ? " sel" : ""),
      style: { left: `${100 * o.start / total}%`, width: `${Math.max(1.5, 100 * (o.end - o.start) / total)}%` },
      title: o.text, onclick: () => { select("ov", i); seekOutput(o.start); },
    }, o.text)));
  const step = total > 40 ? 10 : total > 15 ? 5 : 2;
  const ticks = [];
  for (let t = 0; t <= total + 0.01; t += step) ticks.push(h("span", { style: { left: `${100 * t / total}%` } }, `${t}s`));
  const wrap = h("div", { style: { position: "relative" } }, h("div", { class: "playhead", id: "playhead", style: { left: "0%" } }),
    h("div", { class: "tl" }, h("div", { class: "ruler" }, ticks), track, ov));
  setTimeout(updatePlayhead);
  return h("div", { class: "card", id: "timeline" },
    h("div", { class: "head" }, h("h2", {}, `ציר הזמן`), h("span", { class: "muted small" }, `${fmt(total)} שניות · ${pl.segments.length} שוטים · גררו כדי לשנות סדר`)),
    wrap,
    h("div", { class: "legend", style: { marginTop: "10px" } },
      Object.entries(ROLES).map(([k, v]) => h("span", {}, h("i", { style: { background: `var(--${k})` } }), v)),
      h("span", {}, h("i", { style: { background: "var(--accent-2)" } }), "טקסט על המסך")));
}

function segOffset(i) {
  let t = 0;
  for (let k = 0; k < i; k++) { const s = S.plan.segments[k]; t += (s.end - s.start) / (s.speed || 1); }
  return t;
}

function seekOutput(t) {
  const v = $("#player");
  if (v && isFinite(v.duration)) v.currentTime = clamp(t + 0.02, 0, v.duration);
}

function select(kind, i) {
  S.sel = { kind, i };
  rerenderEditor();
}

// Re-render only the editing cards (keeps the player and chat untouched).
function rerenderEditor() {
  const main = $(".main");
  if (!main) return renderProject();
  const y = window.scrollY;
  main.replaceChildren(...mainCards());
  window.scrollTo(0, y);
  renderSaveBar();
}

// ---------------- inspector
function inspectorCard() {
  const pl = S.plan;
  if (!S.sel || S.sel.kind !== "seg" || !pl.segments[S.sel.i]) {
    return h("div", { class: "card" }, h("p", { class: "muted" }, "בחרו שוט בציר הזמן כדי לערוך אותו."));
  }
  const i = S.sel.i;
  const s = pl.segments[i];
  const clip = S.index.clips[s.clip_id];
  const set = (k, v, re = true) => { s[k] = v; markDirty(); if (re) rerenderEditor(); };

  const video = h("video", { src: clip.src, preload: "metadata", controls: true, muted: !s.keep_audio });
  let stopAt = null;
  video.addEventListener("loadedmetadata", () => { video.currentTime = s.start; });
  video.addEventListener("timeupdate", () => { if (stopAt != null && video.currentTime >= stopAt) { video.pause(); stopAt = null; } });
  const playSeg = () => { video.currentTime = s.start; stopAt = s.end; video.play(); };

  // 9:16 crop preview over horizontal footage
  let crop = null;
  const ratio = (9 / 16) / (clip.display_w / clip.display_h);
  if (ratio < 0.99) {
    const fx = { left: 0.3, right: 0.7, center: 0.5, auto: 0.5 }[s.reframe];
    const leftPct = clamp(fx - ratio / 2, 0, 1 - ratio) * 100;
    crop = h("div", { class: "cropbox" + (s.reframe === "auto" ? " auto" : ""), style: { left: `${leftPct}%`, width: `${ratio * 100}%` } });
  }

  const num = (k, stepv, min, max) => h("input", { type: "number", step: stepv, min, max, value: Number(s[k]).toFixed(2),
    onchange: (e) => set(k, clamp(parseFloat(e.target.value) || 0, min, max)) });
  const sel = (k, opts) => h("select", { onchange: (e) => set(k, e.target.value) },
    Object.entries(opts).map(([v, l]) => h("option", { value: v, selected: s[k] === v }, l)));

  const words = clip.words.filter((w) => w.end > s.start - 2 && w.start < s.end + 2);
  const inSeg = (w) => w.start >= s.start - 0.02 && w.end <= s.end + 0.05;

  return h("div", { class: "card" },
    h("div", { class: "head" },
      h("h2", {}, `שוט ${i + 1}`), h("span", { class: "chip" }, `${s.clip_id} · ${clip.file}`),
      h("button", { class: "btn small", disabled: i === 0, onclick: () => move(i, -1), title: "הזז אחורה" }, "→"),
      h("button", { class: "btn small", disabled: i === pl.segments.length - 1, onclick: () => move(i, 1), title: "הזז קדימה" }, "←"),
      h("button", { class: "btn small", onclick: () => { pl.segments.splice(i + 1, 0, clone(s)); S.sel = { kind: "seg", i: i + 1 }; markDirty(); rerenderEditor(); } }, "שכפל"),
      h("button", { class: "btn small danger", onclick: () => { pl.segments.splice(i, 1); S.sel = pl.segments.length ? { kind: "seg", i: Math.min(i, pl.segments.length - 1) } : null; markDirty(); rerenderEditor(); } }, "מחק")),
    h("div", { class: "insp" },
      h("div", {},
        h("div", { class: "srcwrap" }, video, crop),
        h("div", { class: "row", style: { marginTop: "8px" } },
          h("button", { class: "btn small", onclick: playSeg }, "▶ נגן את השוט"),
          h("button", { class: "btn small", onclick: () => set("start", Math.round(video.currentTime * 100) / 100) }, "התחלה = כאן"),
          h("button", { class: "btn small", onclick: () => set("end", Math.round(video.currentTime * 100) / 100) }, "סוף = כאן")),
        crop ? h("p", { class: "small muted" }, s.reframe === "auto" ? "המסגרת המקווקוות היא הערכה. בפועל החיתוך עוקב אחרי הפנים." : "המסגרת מראה מה ייכנס לרילז האנכי.") : null),
      h("div", { class: "fields" },
        h("label", { class: "field" }, "התחלה (שניות במקור)", num("start", 0.05, 0, clip.duration)),
        h("label", { class: "field" }, "סוף (שניות במקור)", num("end", 0.05, 0, clip.duration)),
        h("label", { class: "field" }, "תפקיד", sel("role", ROLES)),
        h("label", { class: "field" }, "מסגור אנכי", sel("reframe", REFRAME)),
        h("label", { class: "field" }, "מהירות", num("speed", 0.05, 0.5, 2)),
        h("label", { class: "field" }, "סאונד",
          h("label", { class: "check" }, h("input", { type: "checkbox", checked: s.keep_audio, onchange: (e) => set("keep_audio", e.target.checked) }), "להשאיר את הסאונד של השוט")),
        h("label", { class: "field full" }, "למה השוט הזה", h("input", { value: s.reason, onchange: (e) => set("reason", e.target.value, false) })),
        words.length ? h("div", { class: "full" },
          h("h3", { style: { marginBottom: "6px" } }, "דיבור סביב השוט (לחיצה על מילה מזיזה לשם את ההתחלה, Shift+לחיצה את הסוף)"),
          h("div", { class: "words" }, words.map((w) => h("span", {
            style: inSeg(w) ? {} : { opacity: 0.4 }, title: `${fmt(w.start)}-${fmt(w.end)}`,
            onclick: (e) => e.shiftKey ? set("end", Math.round((w.end + 0.08) * 100) / 100) : set("start", Math.max(0, Math.round((w.start - 0.05) * 100) / 100)),
          }, w.word)))) : null)));
}

function move(i, d) {
  const segs = S.plan.segments;
  const j = i + d;
  if (j < 0 || j >= segs.length) return;
  [segs[i], segs[j]] = [segs[j], segs[i]];
  S.sel = { kind: "seg", i: j };
  markDirty(); rerenderEditor();
}

// ---------------- overlays
function overlaysCard() {
  const pl = S.plan;
  const total = planDuration(pl);
  const rows = pl.overlays.map((o, i) => {
    const set = (k, v) => { o[k] = v; markDirty(); };
    return h("div", { class: "ovrow" + (S.sel && S.sel.kind === "ov" && S.sel.i === i ? " sel" : ""), onclick: () => { if (!(S.sel && S.sel.kind === "ov" && S.sel.i === i)) { S.sel = { kind: "ov", i }; } } },
      h("input", { value: o.text, onchange: (e) => set("text", e.target.value) }),
      h("input", { type: "number", step: 0.1, min: 0, value: fmt(o.start), title: "התחלה", onchange: (e) => set("start", clamp(+e.target.value, 0, total)) }),
      h("input", { type: "number", step: 0.1, min: 0, value: fmt(o.end), title: "סוף", onchange: (e) => set("end", clamp(+e.target.value, 0, total)) }),
      h("select", { onchange: (e) => set("position", e.target.value) }, Object.entries(POS).map(([v, l]) => h("option", { value: v, selected: o.position === v }, l))),
      h("select", { onchange: (e) => set("style", e.target.value) }, Object.entries(OSTYLE).map(([v, l]) => h("option", { value: v, selected: o.style === v }, l))),
      h("button", { class: "btn small danger", onclick: () => { pl.overlays.splice(i, 1); S.sel = null; markDirty(); rerenderEditor(); } }, "✕"));
  });
  return h("div", { class: "card" },
    h("div", { class: "head" }, h("h2", {}, "טקסטים על המסך"),
      h("button", { class: "btn small", onclick: () => {
        const v = $("#player");
        const t = v ? Math.min(v.currentTime, Math.max(0, total - 2)) : 0;
        pl.overlays.push({ text: "טקסט חדש", start: +fmt(t), end: +fmt(Math.min(total, t + 2.5)), position: "top", style: "label" });
        S.sel = { kind: "ov", i: pl.overlays.length - 1 }; markDirty(); rerenderEditor();
      } }, "+ הוסף טקסט")),
    rows.length ? h("div", {}, h("div", { class: "ovrow small muted" }, h("span", {}, "טקסט"), h("span", {}, "מ-"), h("span", {}, "עד"), h("span", {}, "מיקום"), h("span", {}, "סגנון"), h("span")), rows)
      : h("p", { class: "muted" }, "אין טקסטים על המסך."),
    h("p", { class: "small muted" }, "הזמנים הם בשניות מתחילת הרילז. \"הוסף טקסט\" ממקם אותו בנקודה שבה הנגן עומד."));
}

// ---------------- post / captions
function postCard() {
  const pl = S.plan;
  const set = (k, v) => { pl[k] = v; markDirty(); };
  return h("div", { class: "card" },
    h("div", { class: "head" }, h("h2", {}, "כתוביות ופוסט")),
    h("div", { class: "fields" },
      h("label", { class: "check full" }, h("input", { type: "checkbox", checked: pl.captions, onchange: (e) => set("captions", e.target.checked) }), "כתוביות אוטומטיות לדיבור (מילה אחרי מילה)"),
      h("label", { class: "field full" }, "טקסט לפוסט", h("textarea", { rows: 3, value: pl.ig_caption, onchange: (e) => set("ig_caption", e.target.value) })),
      h("label", { class: "field" }, "האשטגים (מופרדים ברווח)", h("input", { value: pl.hashtags.join(" "), onchange: (e) => set("hashtags", e.target.value.split(/[\s,]+/).filter(Boolean)) })),
      h("label", { class: "field" }, "שנייה לקאבר", h("input", { type: "number", step: 0.1, min: 0, value: fmt(pl.cover_time), onchange: (e) => set("cover_time", +e.target.value || 0) })),
      pl.music_mood ? h("p", { class: "full small muted" }, `מוזיקה מומלצת: ${pl.music_mood}`) : null,
      pl.notes ? h("div", { class: "full notes" }, h("strong", {}, "הערות של Claude: "), pl.notes) : null));
}

// ---------------- footage browser
function footageCard() {
  if (!S.index) return null;
  const used = new Set();
  if (S.plan) for (const s of S.plan.segments) {
    const c = S.index.clips[s.clip_id];
    if (c) for (const f of c.frames) if (f.t >= s.start && f.t <= s.end) used.add(`${s.clip_id}@${f.t}`);
  }
  const addSeg = (cid, start, end) => {
    if (!S.plan) return;
    const c = S.index.clips[cid];
    const seg = { clip_id: cid, start: +start.toFixed(2), end: +Math.min(c.duration, end).toFixed(2), role: "beat", reframe: "auto",
      keep_audio: c.has_audio, speed: 1, reason: "נוסף ידנית" };
    const at = S.sel && S.sel.kind === "seg" ? S.sel.i + 1 : S.plan.segments.length;
    S.plan.segments.splice(at, 0, seg);
    S.sel = { kind: "seg", i: at };
    markDirty(); rerenderEditor();
    toast(`נוסף שוט מ-${cid} (${fmt(seg.start)}-${fmt(seg.end)})`);
    $("#timeline") && $("#timeline").scrollIntoView({ behavior: "smooth", block: "center" });
  };
  return h("div", { class: "card" },
    h("div", { class: "head" }, h("h2", {}, "חומר הגלם"),
      S.plan ? h("span", { class: "small muted" }, "לחיצה על פריים או משפט מוסיפה שוט אחרי השוט שנבחר") : null),
    Object.entries(S.index.clips).map(([cid, c]) => h("div", { class: "clip" },
      h("div", { class: "row" }, h("strong", {}, cid), h("span", { class: "muted small" }, `${c.file} · ${fmt(c.duration)}s · ${c.display_w}×${c.display_h}${c.has_audio ? "" : " · ללא סאונד"}`)),
      h("div", { class: "frames" }, c.frames.map((f) => h("div", {
        class: "frame" + (f.weak ? " weak" : "") + (used.has(`${cid}@${f.t}`) ? " used" : ""),
        title: f.weak ? "ייתכן שמטושטש או חשוך" : "", onclick: () => addSeg(cid, f.t, f.t + 2),
      }, h("img", { src: f.url, loading: "lazy" }), h("span", { class: "t" }, `${fmt(f.t)}s${f.weak ? " ⚠" : ""}`)))),
      c.lines && c.lines.length ? h("details", {}, h("summary", { class: "small muted" }, `תמלול (${c.lines.length} משפטים)`),
        h("div", { class: "lines" }, c.lines.map((l) => h("div", { class: "line", onclick: () => addSeg(cid, Math.max(0, l.start - 0.05), l.end + 0.1) },
          h("span", { class: "ts" }, `${fmt(l.start)}–${fmt(l.end)}`), h("span", {}, l.text))))) : null)));
}

// ---------------- settings
function settingsCard() {
  const p = S.project;
  const brief = h("textarea", { rows: 4, value: p.brief });
  const len = h("input", { type: "number", min: 5, max: 90, value: p.target_len || "", placeholder: "אוטומטי" });
  const font = h("input", { value: p.font || "Arial", class: "ltr", dir: "ltr" });
  const musicIn = h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async () => {
    const fd = new FormData(); fd.append("file", musicIn.files[0]);
    try { await api("POST", `/api/projects/${enc()}/music`, fd); toast("המוזיקה נשמרה"); await reloadKeepingEdits(); } catch (e) { toast(e.message, true); }
  } });
  return h("div", { class: "card" },
    h("div", { class: "head" }, h("h2", {}, "הרעיון וההגדרות")),
    h("div", { class: "fields" },
      h("label", { class: "field full" }, "הרעיון שמאחורי הסרטון", brief),
      h("label", { class: "field" }, "אורך יעד (שניות)", len),
      h("label", { class: "field" }, "פונט (חייב לתמוך בעברית)", font),
      h("div", { class: "full row" },
        h("button", { class: "btn small", onclick: async () => {
          try {
            await api("PUT", `/api/projects/${enc()}/settings`, { brief: brief.value, target_len: len.value ? +len.value : null, font: font.value });
            toast("נשמר. הרעיון המעודכן ישמש בתכנון ובשינויים הבאים.");
            await reloadKeepingEdits();
          } catch (e) { toast(e.message, true); }
        } }, "שמור הגדרות"),
        S.plan ? h("button", { class: "btn small", disabled: running(), onclick: () => { if (confirm("לבנות עריכה חדשה מאפס? הגרסה הנוכחית תישמר בהיסטוריה.")) startJob("plan"); } }, "עריכה חדשה מאפס") : null),
      h("div", { class: "full row", style: { borderTop: "1px solid var(--line)", paddingTop: "12px" } },
        h("strong", {}, "מוזיקה:"),
        p.music ? h("span", { class: "chip" }, p.music) : h("span", { class: "muted small" }, "ללא"),
        h("button", { class: "btn small", onclick: () => musicIn.click() }, p.music ? "החלף" : "העלה קובץ"),
        p.music ? h("button", { class: "btn small danger", onclick: async () => { await api("DELETE", `/api/projects/${enc()}/music`); await reloadKeepingEdits(); } }, "הסר") : null,
        p.music ? h("label", { class: "check small" }, h("input", { type: "checkbox", checked: S.useMusic, onchange: (e) => (S.useMusic = e.target.checked) }), "להשתמש ברינדור") : null,
        musicIn),
      h("p", { class: "full small muted", style: { margin: 0 } }, "המוזיקה מונמכת אוטומטית כשמדברים.")));
}

async function reloadKeepingEdits() {
  const plan = S.plan, dirty = S.dirty, sel = S.sel;
  await openProject(S.project.name, true);
  if (dirty) { S.plan = plan; S.dirty = true; S.sel = sel; renderProject(); }
}

// ---------------- versions
function versionsCard() {
  const vs = [...S.project.versions].reverse();
  return h("div", { class: "card" },
    h("div", { class: "head" }, h("h2", {}, "היסטוריית גרסאות")),
    h("div", { class: "versions" }, vs.map((v, k) => h("div", { class: "ver" },
      h("span", { class: "id" }, v.id),
      h("span", { class: "grow" }, v.label || "—"),
      h("span", { class: "small muted" }, new Date(v.mtime * 1000).toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit" })),
      k === 0 ? h("span", { class: "chip ok" }, "נוכחית") : h("button", { class: "btn small", onclick: async () => {
        if (S.dirty && !confirm("יש שינויים שלא נשמרו. לשחזר בכל זאת?")) return;
        try { await api("POST", `/api/projects/${enc()}/restore/${v.id}`); toast(`שוחזרה ${v.id}`); await openProject(S.project.name); } catch (e) { toast(e.message, true); }
      } }, "שחזר")))));
}

// ---------------- save
function renderSaveBar() {
  let bar = $("#savebar");
  if (!S.dirty) { if (bar) bar.remove(); return; }
  if (bar) return;
  bar = h("div", { class: "savebar", id: "savebar" },
    h("span", {}, "יש שינויים שלא נשמרו"),
    h("button", { class: "btn small ghost", onclick: () => { S.plan = clone(S.project.plan); S.dirty = false; rerenderEditor(); renderSaveBar(); } }, "בטל"),
    h("button", { class: "btn small primary", onclick: () => savePlan() }, "שמור"));
  document.body.append(bar);
}

async function savePlan(quiet = false) {
  const r = await api("PUT", `/api/projects/${enc()}/plan`, S.plan).catch((e) => { toast(e.message, true); throw e; });
  S.dirty = false;
  if (!quiet) toast(`נשמר (${r.version})`);
  await openProject(S.project.name, true);
}
