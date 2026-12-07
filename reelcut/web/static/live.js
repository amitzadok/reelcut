/* reelcut live preview: plays the edit straight from the footage, so every change is seen and
   heard at once, without rendering.

   The picture is drawn on a canvas from <video> elements that hold light copies of the raw clips
   (proxies): crop, zoom, colour look, transitions and a wide picture shown whole over its own
   blurred picture are done in a WebGL shader with the formulas of the renderer (reelcut/render.py,
   ffmpeg's xfade). Texts and subtitles are HTML laid
   over the canvas, in the 1080x1920 coordinates of the subtitle file. Sound goes through Web
   Audio: a gain per piece, the music with its own level, lowered while someone speaks.

   What it cannot show exactly: the final loudness (the renderer brings the whole video to one
   level at the end) and the precise look of the letters (the browser draws them, not libass). */
(function (root, factory) {
  const RC = root.RC || (typeof require === "function" ? require("./timing.js") : null);
  const api = factory(RC);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.RCLive = api;
})(typeof self !== "undefined" ? self : this, function (RC) {
  "use strict";
  const W = 1080, H = 1920;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const LOOKS = ["none", "warm", "cool", "bw", "vivid", "cinematic", "vintage"];  // rows of /api/looks.png (render.LOOK_ORDER)
  const LUT_N = 16;
  const KINDS = { fade: 1, dissolve: 2, fadeblack: 3, fadewhite: 4, slideleft: 5, slideright: 6, slideup: 7, slidedown: 8,
    wipeleft: 9, wiperight: 10, zoomin: 11, circleopen: 12, pixelize: 13, hblur: 14 };
  const PRE = 0.45;       // seconds a piece's video runs, unseen and unheard, before its cut: it is up to speed when its moment comes
  const RTL = /[֐-ࣿיִ-﷿ﹰ-﻿]/;

  // ================================================================== arithmetic (no DOM: tested in node)
  /* The 9:16 window in a picture of dw x dh, as parts of the picture: {x, y, w, h}.
     Mirrors render.crop_window for a window that stands still. */
  function cropWindow(dw, dh, reframe) {
    const target = W / H;
    if (dw / dh > target + 0.01) {
      const cw = Math.floor(dh * target / 2) * 2;
      const fx = { left: 0.3, right: 0.7 }[reframe] ?? 0.5;
      return { x: Math.floor(clamp(fx * dw - cw / 2, 0, dw - cw)) / dw, y: 0, w: cw / dw, h: 1 };
    }
    if (dw / dh < target - 0.01) {
      const ch = Math.floor(dw / target / 2) * 2;
      return { x: 0, y: Math.floor((dh - ch) / 2) / dh, w: 1, h: ch / dh };
    }
    return { x: 0, y: 0, w: 1, h: 1 };
  }
  const followsSubject = (dw, dh, reframe) => dw / dh > W / H + 0.01 && (reframe === "auto" || reframe === "track");
  /* A wide picture shown whole (reframe 'fit'): across the width, over the middle 9:16 window of the same
     picture reduced to BACK_W x BACK_H, blurred and darkened (render._fit_head). */
  const BACK_W = 36, BACK_H = 64, BACK_DIM = 0.8;
  const showsWhole = (dw, dh, reframe) => reframe === "fit" && dw / dh > W / H + 0.01;
  // height of the picture shown whole across a frame w wide, in even pixels (render.fit_height)
  const fitHeight = (dw, dh, w) => Math.max(2, Math.floor(w * dh / dw / 2 + 0.5) * 2);
  /* ffmpeg's convolution with the 5x5 binomial kernel (1 4 6 4 1)²/256 on an image of w x h, `n` values a
     pixel (the first 3 are blurred); its edges are mirrored as in libavfilter/vf_convolution.c. */
  function blur5(px, w, h, n) {
    const K = [1, 4, 6, 4, 1], out = new Float32Array(w * h * 3);
    const at = (v, len) => { v = Math.abs(v); return v >= len ? 2 * len - 1 - v : v; };
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let c = 0; c < 3; c++) {
      let sum = 0;
      for (let j = 0; j < 5; j++) for (let i = 0; i < 5; i++) sum += K[i] * K[j] * px[(at(y + j - 2, h) * w + at(x + i - 2, w)) * n + c];
      out[(y * w + x) * 3 + c] = Math.min(255, Math.floor(sum / 256 + 0.5));
    }
    return out;
  }
  /* The background, from the rgba of the middle window drawn at f x BACK_W by f x BACK_H: each pixel the
     mean of its f x f (ffmpeg's area scale), blurred, darkened. Returns rgba of BACK_W x BACK_H. */
  function backdrop(rgba, f) {
    const w = BACK_W, h = BACK_H, sw = w * f, small = new Float32Array(w * h * 3);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let c = 0; c < 3; c++) {
      let sum = 0;
      for (let j = 0; j < f; j++) for (let i = 0; i < f; i++) sum += rgba[((y * f + j) * sw + x * f + i) * 4 + c];
      small[(y * w + x) * 3 + c] = Math.floor(sum / (f * f) + 0.5);
    }
    const soft = blur5(small, w, h, 3), out = new Uint8ClampedArray(w * h * 4);
    for (let k = 0; k < w * h; k++) { for (let c = 0; c < 3; c++) out[k * 4 + c] = Math.round(soft[k * 3 + c] * BACK_DIM); out[k * 4 + 3] = 255; }
    return out;
  }
  // linear between the points, held flat before and after (ffmpeg expression of render._piecewise)
  function along(points, t) {
    if (t <= points[0][0]) return points[0][1];
    for (let k = 1; k < points.length; k++) {
      if (t < points[k][0]) { const [t0, x0] = points[k - 1], [t1, x1] = points[k]; return t1 - t0 < 1e-3 ? x1 : x0 + (x1 - x0) * (t - t0) / (t1 - t0); }
    }
    return points[points.length - 1][1];
  }
  // how far piece `s` is zoomed in when `u` (0..1) of it has played (plan.Segment.zoom_at)
  function zoomAt(s, u) {
    const a = s.zoom_amount ?? 1.15;
    if (s.zoom === "punch") return a;
    if (s.zoom === "in") return Math.pow(a, clamp(u, 0, 1));
    if (s.zoom === "out") return Math.pow(a, 1 - clamp(u, 0, 1));
    return 1;
  }
  /* The window `base` ({x, y, w, h}) zoomed in `z` times, on the way to `amount` times at the
     point `focus` ({x, y}). At `amount` the focus is in the middle of the window, as far as the
     window can go without leaving `base` (render.zoom_rect). */
  function zoomRect(base, focus, amount, z) {
    z = clamp(z, 1, Math.max(amount, 1));
    if (amount <= 1 || z <= 1) return { x: base.x, y: base.y, w: base.w, h: base.h };
    const k = (1 - 1 / z) / (1 - 1 / amount), hx = base.w / (2 * amount), hy = base.h / (2 * amount);
    const cx = clamp(focus.x, base.x + hx, base.x + base.w - hx), cy = clamp(focus.y, base.y + hy, base.y + base.h - hy);
    const mx = base.x + base.w / 2 + (cx - base.x - base.w / 2) * k, my = base.y + base.h / 2 + (cy - base.y - base.h / 2) * k;
    return { x: mx - base.w / z / 2, y: my - base.h / z / 2, w: base.w / z, h: base.h / z };
  }
  // the point a zoom closes in on: the followed item (`item` = {x, y}, parts of the picture) or the point chosen in the 9:16 window
  const zoomFocus = (s, base, item) => item || { x: base.x + (s.zoom_x ?? 0.5) * base.w, y: base.y + (s.zoom_y ?? 0.5) * base.h };
  /* How many pixels of the 1080-wide video one pixel of the footage becomes: 1 or less = as sharp
     as the footage, 2 = every pixel doubled. dw: width of the picture; base: its 9:16 window. */
  const stretch = (dw, base, amount) => W * amount / (base.w * dw);
  /* Which pieces are on screen at second t: {a, b, p}. a = the piece that is leaving (or the only
     one), b = the piece coming in during a transition (-1 otherwise), p = how far the transition is. */
  function layout(pl, tl, t) {
    let i = 0;
    for (let k = 1; k < tl.length; k++) if (t >= tl[k].start) i = k;
    if (i > 0 && t < tl[i - 1].start + tl[i - 1].dur) {
      const td = tl[i - 1].start + tl[i - 1].dur - tl[i].start;
      if (td > 1e-6) return { a: i - 1, b: i, p: clamp((t - tl[i].start) / td, 0, 1) };
    }
    return { a: i, b: -1, p: 0 };
  }
  // the fades at both ends of the reel: {picture, sound}, 1 = untouched (render.render)
  function fades(pl, total, t) {
    let v = 1, s = 1;
    if (pl.fade_in) { v = Math.min(v, clamp(t / 0.5, 0, 1)); s = Math.min(s, clamp(t / 0.4, 0, 1)); }
    if (pl.fade_out) { v = Math.min(v, clamp((total - t) / 0.7, 0, 1)); s = Math.min(s, clamp((total - t) / 0.8, 0, 1)); }
    return { picture: v, sound: s };
  }
  /* How much the music is lowered while the pieces' own sound is at `level` (RMS, 0..1): the
     renderer's sidechain compressor (threshold 0.03, ratio 8). */
  const duck = (level) => (level > 0.03 ? Math.pow(level / 0.03, 1 / 8 - 1) : 1);
  /* How a text looks `dt` seconds after it appeared, `left` seconds before it goes
     (the \fad, \t and \move tags of captions.build_ass). */
  function pose(anim, dt, left) {
    const ramp = (inn, out) => clamp(Math.min(dt / inn, left / out), 0, 1);
    if (anim === "pop") return { opacity: ramp(0.06, 0.12), scale: 0.7 + 0.3 * clamp(dt / 0.18, 0, 1), dy: 0 };
    if (anim === "slide") return { opacity: ramp(0.12, 0.12), scale: 1, dy: 70 * (1 - clamp(dt / 0.22, 0, 1)) };
    if (anim === "none") return { opacity: 1, scale: 1, dy: 0 };
    return { opacity: ramp(0.15, 0.15), scale: 1, dy: 0 };
  }
  // one element per raw clip, and a second one where two neighbouring pieces come from the same clip
  function slots(pl) {
    const out = [];
    pl.segments.forEach((s, i) => out.push(i > 0 && pl.segments[i - 1].clip_id === s.clip_id ? 1 - out[i - 1] : 0));
    return out;
  }
  const math = { cropWindow, followsSubject, showsWhole, fitHeight, blur5, backdrop, BACK_W, BACK_H, along, zoomAt, zoomRect, zoomFocus, stretch, layout, fades, duck, pose, slots, KINDS, LOOKS };

  // ================================================================== the shader
  const VERT = "attribute vec2 pos; varying vec2 v; void main() { v = vec2(pos.x * 0.5 + 0.5, 0.5 - pos.y * 0.5); gl_Position = vec4(pos, 0.0, 1.0); }";
  /* q is ffmpeg's `progress`: 1 when a transition starts, 0 when it ends. The branches are the
     transitions of libavfilter/vf_xfade.c, in screen coordinates (0..1, from the top-left corner). */
  const FRAG = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
varying vec2 v;
uniform sampler2D A, B, LUT, GA, GB;
uniform vec4 ra, rb;
uniform vec2 fa, fb;
uniform float la, lb, lut, p, fade;
uniform int kind;
uniform vec2 res;
const float N = ${LUT_N}.0;
const float ROWS = ${LOOKS.length}.0;
vec3 look(vec3 c, float row) {
  if (lut < 0.5 || row < 0.5) return c;
  c = clamp(c, 0.0, 1.0);
  float bl = c.b * (N - 1.0), b0 = floor(bl), b1 = min(b0 + 1.0, N - 1.0);
  float x = (c.r * (N - 1.0) + 0.5) / (N * N), y = (row * N + c.g * (N - 1.0) + 0.5) / (N * ROWS);
  return mix(texture2D(LUT, vec2(x + b0 / N, y)).rgb, texture2D(LUT, vec2(x + b1 / N, y)).rgb, bl - b0);
}
// fa, fb: a picture shown whole, its band (top, height) on the screen; height 0 = it fills the screen.
// Outside the band: its blurred background GA, GB.
vec3 a(vec2 uv) {
  uv = clamp(uv, 0.0, 1.0);
  if (fa.y > 0.0) { if (uv.y < fa.x || uv.y > fa.x + fa.y) return look(texture2D(GA, uv).rgb, la); uv.y = (uv.y - fa.x) / fa.y; }
  return look(texture2D(A, ra.xy + uv * ra.zw).rgb, la);
}
vec3 b(vec2 uv) {
  uv = clamp(uv, 0.0, 1.0);
  if (fb.y > 0.0) { if (uv.y < fb.x || uv.y > fb.x + fb.y) return look(texture2D(GB, uv).rgb, lb); uv.y = (uv.y - fb.x) / fb.y; }
  return look(texture2D(B, rb.xy + uv * rb.zw).rgb, lb);
}
void main() {
  float q = 1.0 - p;
  vec3 c;
  if (kind == 0) c = a(v);
  else if (kind == 1) c = mix(b(v), a(v), q);
  else if (kind == 2) { float r = fract(sin(dot(floor(v * res), vec2(12.9898, 78.233))) * 43758.545); c = r * 2.0 + q * 2.0 - 1.5 >= 0.5 ? a(v) : b(v); }
  else if (kind == 3 || kind == 4) {
    vec3 bg = vec3(kind == 3 ? 0.0 : 1.0);
    c = mix(mix(b(v), bg, smoothstep(0.2, 1.0, q)), mix(bg, a(v), smoothstep(0.8, 1.0, q)), q);
  }
  else if (kind == 5) c = v.x < q ? a(vec2(v.x + p, v.y)) : b(vec2(v.x - q, v.y));
  else if (kind == 6) c = v.x < p ? b(vec2(v.x + q, v.y)) : a(vec2(v.x - p, v.y));
  else if (kind == 7) c = v.y < q ? a(vec2(v.x, v.y + p)) : b(vec2(v.x, v.y - q));
  else if (kind == 8) c = v.y < p ? b(vec2(v.x, v.y + q)) : a(vec2(v.x, v.y - p));
  else if (kind == 9) c = v.x > q ? b(v) : a(v);
  else if (kind == 10) c = v.x > p ? a(v) : b(v);
  else if (kind == 11) { float zf = smoothstep(0.5, 1.0, q); c = mix(b(v), a((v - 0.5) * zf + 0.5), smoothstep(0.0, 0.5, q)); }
  else if (kind == 12) { float s = length(v * res - res * 0.5) / length(res * 0.5) + (q - 0.5) * 3.0; c = mix(b(v), a(v), smoothstep(0.0, 1.0, s)); }
  else if (kind == 13) {
    float dist = ceil(min(q, p) * 50.0) / 50.0;
    vec2 uv = v;
    if (dist > 0.0) { vec2 sq = vec2(dist / 10.0, dist / 10.0 * res.x / res.y); uv = min((floor(v / sq) + 0.5) * sq, vec2(1.0)); }
    c = mix(b(uv), a(uv), q);
  }
  else {
    float size = min(q, p);
    vec3 sa = vec3(0.0), sb = vec3(0.0);
    for (int i = 0; i < 16; i++) { vec2 uv = vec2(v.x + (float(i) + 0.5) / 16.0 * size, v.y); sa += a(uv); sb += b(uv); }
    c = mix(sb, sa, q) / 16.0;
  }
  gl_FragColor = vec4(c * fade, 1.0);
}`;

  // ================================================================== the player
  /* opts: onTime(t), onState(), framing(seg) -> Promise<{points}>, looksUrl */
  function create(opts) {
    opts = opts || {};
    const doc = document;
    const el = doc.createElement("div");
    el.className = "lv";
    const canvas = doc.createElement("canvas");
    canvas.width = W / 2; canvas.height = H / 2;
    const txt = doc.createElement("div");
    txt.className = "lv-txt";
    const capEl = doc.createElement("div");
    capEl.className = "lv-cap";
    txt.append(capEl);
    el.append(canvas, txt);
    // the videos themselves stay out of sight: only the canvas shows their frames
    const poolEl = doc.createElement("div");
    poolEl.className = "lv-pool";
    poolEl.setAttribute("aria-hidden", "true");
    doc.body.append(poolEl);

    let pl = null, tl = [], total = 0, slot = [], clips = {}, info = {}, style = null, targets = {};
    let music = { on: false, volume: 0.35 };
    let sources = { clips: {}, music: null };
    let T = 0, playing = false, waiting = false, raf = 0, drawQueued = false, lastNow = 0, waitSince = 0, dead = false;
    let jump = false;         // the clock was moved by hand: the piece on screen has to go there, whatever its video says
    let events = [], evShown = -2, ovEls = [], k = 1;
    const pool = new Map();   // "clip#slot" -> {el, tex, texT, gain, ...}
    let mus = null;           // the music: {el, gain, src}
    let ac, master = null, voice = null, analyser = null, abuf = null, duckNow = 1;
    const frames = new Map(); // how a piece is framed: key -> {done, points, focus} (null while the server works)
    let frameTimer = 0, frameBusy = 0;

    // ---------------------------------------------------------------- drawing surface
    let gl = null, g2 = null, U = {}, lutTex = null, lutOk = false, blank = null;
    try { gl = canvas.getContext("webgl", { alpha: false, antialias: false, preserveDrawingBuffer: true }); } catch { gl = null; }
    if (gl) {
      const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
      try {
        const prog = gl.createProgram();
        gl.attachShader(prog, sh(gl.VERTEX_SHADER, VERT)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FRAG));
        gl.linkProgram(prog);
        if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
        gl.useProgram(prog);
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        const loc = gl.getAttribLocation(prog, "pos");
        gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
        for (const n of ["A", "B", "LUT", "GA", "GB", "ra", "rb", "fa", "fb", "la", "lb", "lut", "p", "fade", "kind", "res"]) U[n] = gl.getUniformLocation(prog, n);
        gl.uniform1i(U.A, 0); gl.uniform1i(U.B, 1); gl.uniform1i(U.LUT, 2); gl.uniform1i(U.GA, 3); gl.uniform1i(U.GB, 4);
        gl.uniform2f(U.res, canvas.width, canvas.height);
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
        gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
        blank = newTex();
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, 1, 1, 0, gl.RGB, gl.UNSIGNED_BYTE, new Uint8Array([0, 0, 0]));
        const img = new Image();
        img.onload = () => {
          if (dead) return;
          lutTex = newTex();
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, img);
          lutOk = true;
          queueDraw();
        };
        img.src = opts.looksUrl || "/api/looks.png";
      } catch (e) { console.warn("reelcut live: WebGL is not usable, drawing without looks and transitions", e); gl = null; }
    }
    if (!gl) { const c2 = doc.createElement("canvas"); c2.width = canvas.width; c2.height = canvas.height; canvas.replaceWith(c2); g2 = c2.getContext("2d"); }
    const surface = () => el.querySelector("canvas");
    function newTex() {
      const t = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return t;
    }
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(fit) : null;
    if (ro) ro.observe(el);
    function fit() { k = (el.clientWidth || 270) / W; txt.style.transform = `scale(${k})`; }

    // ---------------------------------------------------------------- media elements
    function media(key, src, isMusic) {
      const m = doc.createElement(isMusic ? "audio" : "video");
      m.preload = "auto"; m.playsInline = true; m.setAttribute("playsinline", ""); m.disableRemotePlayback = true;
      if (isMusic) m.loop = true;
      const e = { key, el: m, src, tex: null, texT: -1e9, gain: null, primed: false, aim: null, pre: -1, live: false, failed: false, isMusic: !!isMusic, used: 0 };
      const again = () => { if (dead) return; if (!playing && e.aim != null) aim(e, e.aim); queueDraw(); setTimeout(queueDraw, 70); };
      m.addEventListener("loadedmetadata", again);
      m.addEventListener("loadeddata", again);
      m.addEventListener("seeked", again);
      m.addEventListener("error", () => { e.failed = true; state(); });
      m.src = src;
      poolEl.append(m);
      if (ac) wire(e);
      return e;
    }
    function drop(e) { try { e.el.pause(); e.el.removeAttribute("src"); e.el.load(); } catch {} e.el.remove(); if (e.tex && gl) gl.deleteTexture(e.tex); if (e.bgTex && gl) gl.deleteTexture(e.bgTex); }
    // the element that plays piece i (made when first needed), or null while its proxy is not there
    function elemFor(i) {
      const s = pl.segments[i], key = `${s.clip_id}#${slot[i]}`, src = (sources.clips[s.clip_id] || {}).src;
      if (!src) return null;
      let e = pool.get(key);
      if (e && e.src !== src) { drop(e); pool.delete(key); e = null; }
      if (!e) {
        if (pool.size >= 10) {  // browsers allow only so many video decoders: the one unused for longest goes
          const old = [...pool.values()].sort((x, y) => x.used - y.used)[0];
          drop(old); pool.delete(old.key);
        }
        e = media(key, src, false);
        pool.set(key, e);
      }
      e.used = performance.now();
      return e;
    }
    const srcTime = (i, t) => { const s = pl.segments[i]; return s.start + (t - tl[i].start) * (s.speed || 1); };
    const ready = (e) => e && !e.failed && e.el.readyState >= 2 && !e.el.seeking;
    /* A browser may refuse to start an element that no click has started yet (one made after the
       last click on play). It is then played without its sound, so the picture goes on, and gets
       its sound back at the next click (see prime). */
    function start(e) {
      const pr = e.el.play();
      if (pr && pr.catch) pr.catch((err) => {
        if (dead || !err || err.name !== "NotAllowedError" || e.el.muted) return;
        e.hushed = true; e.el.muted = true;
        const again = e.el.play();
        if (again && again.catch) again.catch(() => {});
      });
    }
    // paused: put the element on a moment, and again when it gets there if the target moved meanwhile
    function aim(e, t) {
      e.aim = t;
      const m = e.el;
      if (m.readyState < 1 || m.seeking) return;
      const top = isFinite(m.duration) ? Math.max(0, m.duration - 0.04) : t;
      if (Math.abs(m.currentTime - Math.min(t, top)) > 0.012) m.currentTime = Math.min(t, top);
    }

    // ---------------------------------------------------------------- sound
    function audio() {
      if (ac !== undefined) return ac;
      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        ac = new AC();
        master = ac.createGain(); master.connect(ac.destination);
        voice = ac.createGain(); voice.connect(master);
        analyser = ac.createAnalyser(); analyser.fftSize = 1024; voice.connect(analyser);
        abuf = new Float32Array(analyser.fftSize);
        for (const e of pool.values()) wire(e);
        if (mus) wire(mus);
      } catch { ac = null; }
      return ac;
    }
    function wire(e) {
      if (!ac || e.gain || e.wired) return;
      e.wired = true;
      try {
        const node = ac.createMediaElementSource(e.el);
        e.gain = ac.createGain(); e.gain.gain.value = 0; e.level = 0;
        node.connect(e.gain); e.gain.connect(e.isMusic ? master : voice);
      } catch { e.gain = null; }
    }
    function level(e, v) {
      v = Math.max(0, v);
      if (e.gain) { if (Math.abs((e.level ?? -1) - v) > 0.001) { e.level = v; e.gain.gain.setTargetAtTime(v, ac.currentTime, 0.006); } }
      else { e.level = v; e.el.muted = v < 0.001; e.el.volume = clamp(v, 0, 1); }
    }
    // Safari lets an element start by itself only after it was started once inside a click
    function prime() {
      const all = [...pool.values()].concat(mus ? [mus] : []);
      for (const e of all) {
        wire(e);
        if (e.hushed) { e.hushed = false; e.primed = false; if (e.gain) e.el.muted = false; }
        if (e.primed) continue;
        e.primed = true;
        if (!e.gain) e.el.muted = true;
        const pr = e.el.play();
        if (pr && pr.then) pr.then(() => { if (!e.live) e.el.pause(); }).catch(() => {});
      }
    }

    // ---------------------------------------------------------------- where the 9:16 window is
    const frameKey = (s) => [s.clip_id, s.reframe, s.start, s.end, s.reframe === "track" ? JSON.stringify(targets[s.clip_id] || null) : ""].join("|");
    // does the server have to say how piece `s` is framed? (a window that follows a face or an item, a zoom that follows an item)
    const asksServer = (s, c) => followsSubject(c.display_w, c.display_h, s.reframe) || (s.reframe === "track" && s.zoom !== "none" && !!targets[s.clip_id]);
    function pathOf(s, k) {
      const hit = frames.get(frameKey(s));
      if (hit && hit.done) return hit[k];
      // the server is still looking: meanwhile, what it found for the same clip before the piece changed
      const pre = `${s.clip_id}|${s.reframe}|`;
      let found = null;
      for (const [key, f] of frames) if (f && f[k] && key.startsWith(pre)) found = f[k];
      return found;
    }
    function windowOf(i, tSrc) {
      const s = pl.segments[i], c = info[s.clip_id] || { display_w: 9, display_h: 16 };
      const r = cropWindow(c.display_w, c.display_h, s.reframe);
      if (!followsSubject(c.display_w, c.display_h, s.reframe)) return r;
      const pts = pathOf(s, "points");
      if (pts && pts.length) r.x = clamp(along(pts, tSrc), 0, 1 - r.w);
      return r;
    }
    // what fills the screen: the 9:16 window, zoomed in as far as the piece is at `u` (0..1) of its length
    function shownOf(i, tSrc, u) {
      const s = pl.segments[i], base = windowOf(i, tSrc);
      if (s.zoom === "none") return base;
      const pts = s.reframe === "track" ? pathOf(s, "focus") : null;
      const item = pts && pts.length ? { x: along(pts, tSrc), y: along(pts.map((q) => [q[0], q[2]]), tSrc) } : null;
      return zoomRect(base, zoomFocus(s, base, item), s.zoom_amount ?? 1.15, zoomAt(s, u));
    }
    function askFraming() {
      clearTimeout(frameTimer);
      if (!pl || !opts.framing) return;
      frameTimer = setTimeout(() => {
        if (dead || !pl) return;
        const cur = layout(pl, tl, T).a;
        const want = pl.segments.map((s, i) => [s, i]).filter(([s]) => { const c = info[s.clip_id]; return c && asksServer(s, c) && !frames.has(frameKey(s)); })
          .sort((x, y) => Math.abs(x[1] - cur) - Math.abs(y[1] - cur));
        const next = () => {
          if (dead || frameBusy >= 2 || !want.length) return;
          const [s] = want.shift(), key = frameKey(s);
          if (frames.has(key)) return next();
          frames.set(key, null);
          frameBusy++;
          Promise.resolve(opts.framing({ clip_id: s.clip_id, start: s.start, end: s.end, reframe: s.reframe }))
            .then((r) => { frames.set(key, { done: true, points: r && r.points && r.points.length ? r.points : null, focus: r && r.focus && r.focus.length ? r.focus : null }); queueDraw(); })
            .catch(() => frames.set(key, { done: true, points: null, focus: null }))
            .finally(() => { frameBusy--; next(); });
          next();
        };
        next();
      }, 250);
    }

    // ---------------------------------------------------------------- texts and subtitles
    const meter = doc.createElement("canvas").getContext("2d");
    // libass sizes a font by its full line height; CSS by its em square
    function metrics(font) {
      let hgt = 1.117;
      try { meter.font = `bold 100px "${font}", Arial, sans-serif`; const m = meter.measureText("אבגHxg"); const v = (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent) / 100; if (v > 0.8 && v < 1.7) hgt = v; } catch {}
      return hgt;
    }
    function setText(node, st) {
      const hgt = metrics(st.font);
      node.style.fontFamily = `"${st.font}", Arial, sans-serif`;
      node.style.fontSize = `${st.size / hgt}px`;
      node.style.lineHeight = String(hgt);
    }
    function buildTexts() {
      for (const o of ovEls) o.el.remove();
      ovEls = [];
      evShown = -2;
      capEl.textContent = "";
      if (!pl || !style) return;
      const font = style.font || "Arial";
      events = pl.captions ? RC.captionEvents(pl, clips, style) : [];
      capEl.className = `lv-cap at-${style.position}${style.box ? " boxed" : ""}`;
      capEl.style.top = capEl.style.bottom = "";
      setText(capEl, { font, size: style.size });
      capEl.style.color = style.color;
      capEl.style.setProperty("--hi", style.highlight);
      for (const o of pl.overlays) {
        if (!o.text || !o.text.trim()) continue;
        const node = doc.createElement("div");
        node.className = `lv-ov ov-${o.style} at-${o.position}`;
        setText(node, { font, size: { hook: 86, label: 64, cta: 70 }[o.style] || 64 });
        if (o.style === "cta") node.style.setProperty("--hi", style.highlight);
        for (const row of o.text.split("\n")) {
          const line = doc.createElement("div"), span = doc.createElement("span");
          line.dir = RTL.test(row) ? "rtl" : "ltr";
          span.textContent = row || " ";
          line.append(span); node.append(line);
        }
        node.hidden = true;
        txt.append(node);
        ovEls.push({ o, el: node });
      }
    }
    function drawTexts() {
      if (!pl) return;
      // subtitles: the line of the word being spoken, with that word in the highlight colour
      let lo = 0, hi = events.length - 1, n = -1;
      while (lo <= hi) { const m = (lo + hi) >> 1; if (events[m].start <= T) { n = m; lo = m + 1; } else hi = m - 1; }
      if (n >= 0 && T >= events[n].end) n = -1;
      if (n !== evShown) {
        evShown = n;
        capEl.textContent = "";
        if (n >= 0) {
          const ev = events[n], line = doc.createElement("span"), at = style.position, sh = ev.shift || 0;
          // a line that stays clear of an on-screen text sits further from its edge of the frame
          if (at === "center") capEl.style.top = `${RC.TEXT_Y.center + sh}px`;
          else capEl.style[at] = `${RC.CAPTION_MARGIN[at] + sh}px`;
          capEl.dir = RTL.test(ev.words.join(" ")) ? "rtl" : "ltr";
          ev.words.forEach((w, j) => { const s = doc.createElement("span"); s.textContent = w; if (j === ev.hi) s.className = "hi"; if (j) line.append(" "); line.append(s); });
          capEl.append(line);
        }
      }
      for (const { o, el: node } of ovEls) {
        const on = T >= o.start && T < o.end;
        if (node.hidden === on) node.hidden = !on;
        if (!on) continue;
        const ps = pose(o.animation, T - o.start, o.end - T);
        node.style.opacity = ps.opacity;
        node.style.setProperty("--dy", `${ps.dy}px`);
        node.style.setProperty("--sc", ps.scale);
      }
      txt.style.opacity = fades(pl, total, T).picture;
    }

    // ---------------------------------------------------------------- one frame
    // piece i shown whole: its band on the screen {y, h}, as parts of the height; null when it fills the screen
    function fitOf(i) {
      const s = pl.segments[i], c = info[s.clip_id];
      if (!c || !showsWhole(c.display_w, c.display_h, s.reframe)) return null;
      const fh = fitHeight(c.display_w, c.display_h, W);
      return { y: Math.floor((H - fh) / 2) / H, h: fh / H };
    }
    /* The blurred background of a piece shown whole, from the frame its element shows now (taken again
       with every new frame). It is kept on the element: e.bgTex for WebGL, e.bgCv for the plain canvas. */
    let backCv = null;
    function background(e, win) {
      const m = e.el, key = `${e.texT}|${win.x}|${win.y}`;
      if (e.bgKey === key || !ready(e) || !m.videoWidth) return;
      const f = 4;
      if (!backCv) { backCv = doc.createElement("canvas"); backCv.width = BACK_W * f; backCv.height = BACK_H * f; }
      const g = backCv.getContext("2d", { willReadFrequently: true });
      g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
      g.drawImage(m, win.x * m.videoWidth, win.y * m.videoHeight, win.w * m.videoWidth, win.h * m.videoHeight, 0, 0, backCv.width, backCv.height);
      let px;
      try { px = backdrop(g.getImageData(0, 0, backCv.width, backCv.height).data, f); } catch { return; }
      if (gl) {
        if (!e.bgTex) e.bgTex = newTex();
        gl.bindTexture(gl.TEXTURE_2D, e.bgTex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, BACK_W, BACK_H, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(px.buffer));
      } else {
        if (!e.bgCv) { e.bgCv = doc.createElement("canvas"); e.bgCv.width = BACK_W; e.bgCv.height = BACK_H; }
        e.bgCv.getContext("2d").putImageData(new ImageData(px, BACK_W, BACK_H), 0, 0);
      }
      e.bgKey = key;
    }
    function layer(i) {
      const e = elemFor(i), want = srcTime(i, T), s = pl.segments[i];
      if (!e) return null;
      const m = e.el;
      // a new frame is taken only when the element really is on this piece (not still on its way to it)
      if (ready(e) && m.videoWidth && m.currentTime >= s.start - 0.03 && Math.abs(m.currentTime - want) < 0.3) {
        if (gl) {
          if (!e.tex) e.tex = newTex();
          gl.bindTexture(gl.TEXTURE_2D, e.tex);
          try { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, m); e.texT = m.currentTime; } catch {}
        } else e.texT = m.currentTime;
      }
      if (Math.abs(e.texT - want) > 0.3) return null;
      const u = tl[i].dur > 0 ? (T - tl[i].start) / tl[i].dur : 0, fit = fitOf(i);
      if (fit) background(e, windowOf(i, want));   // the whole picture, no zoom: its window is its background
      return { e, rect: fit ? { x: 0, y: 0, w: 1, h: 1 } : shownOf(i, want, u), fit, look: Math.max(0, LOOKS.indexOf(s.look)) };
    }
    function draw() {
      drawQueued = false;
      if (dead || !pl || !pl.segments.length) return;
      drawTexts();
      const lay = layout(pl, tl, T);
      const A = layer(lay.a), B = lay.b >= 0 ? layer(lay.b) : null;
      if (!A && !B) return;                       // nothing new to show: the last picture stays
      const fd = fades(pl, total, T).picture;
      const first = A || B, second = A && B ? B : null;
      const kind = second ? KINDS[pl.segments[lay.a].transition] || 1 : 0;
      if (gl) {
        gl.viewport(0, 0, canvas.width, canvas.height);
        gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, first.e.tex || blank);
        gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, second ? second.e.tex || blank : first.e.tex || blank);
        gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, lutTex || blank);
        gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, first.e.bgTex || blank);
        gl.activeTexture(gl.TEXTURE4); gl.bindTexture(gl.TEXTURE_2D, (second || first).e.bgTex || blank);
        gl.uniform4f(U.ra, first.rect.x, first.rect.y, first.rect.w, first.rect.h);
        const r2 = (second || first).rect;
        gl.uniform4f(U.rb, r2.x, r2.y, r2.w, r2.h);
        const band = (L) => (L.fit ? [L.fit.y, L.fit.h] : [0, 0]);
        gl.uniform2f(U.fa, ...band(first)); gl.uniform2f(U.fb, ...band(second || first));
        gl.uniform1f(U.la, first.look); gl.uniform1f(U.lb, (second || first).look);
        gl.uniform1f(U.lut, lutOk ? 1 : 0);
        gl.uniform1i(U.kind, kind); gl.uniform1f(U.p, second ? lay.p : 0); gl.uniform1f(U.fade, fd);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      } else {
        const cw = g2.canvas.width, ch = g2.canvas.height;
        const put = (L, alpha) => {
          const m = L.e.el;
          g2.globalAlpha = alpha;
          if (L.fit) {   // shown whole: the blurred background, the picture across the width
            if (L.e.bgCv) g2.drawImage(L.e.bgCv, 0, 0, cw, ch); else { g2.fillStyle = "#000"; g2.fillRect(0, 0, cw, ch); }
            g2.drawImage(m, 0, 0, m.videoWidth, m.videoHeight, 0, L.fit.y * ch, cw, L.fit.h * ch);
            return;
          }
          g2.drawImage(m, L.rect.x * m.videoWidth, L.rect.y * m.videoHeight, L.rect.w * m.videoWidth, L.rect.h * m.videoHeight, 0, 0, cw, ch);
        };
        put(first, 1);
        if (second) put(second, lay.p);
        g2.globalAlpha = 1 - fd; g2.fillStyle = "#000"; g2.fillRect(0, 0, cw, ch); g2.globalAlpha = 1;
      }
    }
    function queueDraw() { if (!drawQueued && !dead) { drawQueued = true; requestAnimationFrame(draw); } }

    // ---------------------------------------------------------------- paused: every needed element goes to its frame
    function cue() {
      if (!pl || !pl.segments.length) return;
      const lay = layout(pl, tl, T), need = new Set();
      for (const i of [lay.a, lay.b]) {
        if (i < 0) continue;
        const e = elemFor(i);
        if (!e) continue;
        need.add(e);
        e.live = false; e.pre = -1;
        if (!e.el.paused) e.el.pause();
        aim(e, srcTime(i, T));
      }
      for (const e of pool.values()) if (!need.has(e)) { e.live = false; e.aim = null; e.pre = -1; if (!e.el.paused) e.el.pause(); }
      if (mus && !mus.el.paused) mus.el.pause();
      queueDraw();
    }

    // ---------------------------------------------------------------- playing
    /* The piece on screen is the clock: the time of the reel is read from its video, so picture,
       sound, subtitles and playhead cannot drift apart. The next piece's video starts a moment
       early, silent and unseen, and is steered (by its speed) to be exactly on its first frame
       when the cut comes. */
    function tick(now) {
      raf = 0;
      if (!playing || dead) return;
      const dt = Math.min(0.1, Math.max(0, (now - lastNow) / 1000));
      lastNow = now;
      const n = pl.segments.length;
      if (!n) return pause(false);
      let i = 0;
      for (let q = 1; q < n; q++) if (T >= tl[q].start) i = q;
      const s = pl.segments[i], sp = s.speed || 1, e = elemFor(i), want = srcTime(i, T);
      const live = new Map();   // element -> how loud
      let stuck = true;
      if (e && !e.failed) {
        const m = e.el;
        e.live = true; e.aim = null;
        if (m.readyState >= 2 && !m.seeking) {
          if (m.ended) { T += dt; stuck = false; }                       // the file ran out a touch before the piece does
          else if (m.paused) {
            if (Math.abs(m.currentTime - want) > 0.04 && e.pre !== i) m.currentTime = clamp(want, 0, isFinite(m.duration) ? m.duration : want);
            else { m.playbackRate = sp; start(e); }
          } else {
            const at = tl[i].start + (m.currentTime - s.start) / sp;
            if (jump || Math.abs(at - T) > 0.35) m.currentTime = clamp(want, 0, isFinite(m.duration) ? m.duration : want);
            else { if (at > T) T = at; m.playbackRate = sp; stuck = m.readyState < 3; }
          }
          jump = false;
        }
        e.pre = i;
        const on = !m.paused && m.currentTime >= s.start - 0.005;
        live.set(e, on && s.keep_audio ? RC.levelAt(s, m.currentTime) : 0);
      }
      // the piece that is leaving, during a transition: it follows the clock
      let p = 0;
      if (i > 0 && T < tl[i - 1].start + tl[i - 1].dur) {
        const td = tl[i - 1].start + tl[i - 1].dur - tl[i].start, o = pl.segments[i - 1], eo = elemFor(i - 1);
        p = td > 1e-6 ? clamp((T - tl[i].start) / td, 0, 1) : 1;
        if (eo && eo !== e && !eo.failed) {
          eo.live = true; eo.aim = null;
          steer(eo, srcTime(i - 1, T), o.speed || 1);
          live.set(eo, o.keep_audio ? RC.levelAt(o, eo.el.currentTime) * (1 - p) : 0);
          if (live.has(e)) live.set(e, live.get(e) * p);
        }
      }
      // the piece that comes next: on its mark before the cut
      if (i + 1 < n) {
        const j = i + 1, sj = pl.segments[j], spj = sj.speed || 1, ej = elemFor(j), gap = tl[j].start - T;
        if (ej && !live.has(ej) && !ej.failed) {
          const m = ej.el;
          if (gap > PRE) {  // far ahead: wait near the in-point, paused
            ej.live = false; ej.pre = -1;
            if (!m.paused) m.pause();
            aim(ej, Math.max(0, sj.start - PRE * spj));
          } else {
            const wantj = sj.start - gap * spj - 0.012;   // a hair late rather than early: nothing from before the in-point is ever shown
            ej.live = true; ej.aim = null;
            if (m.readyState >= 2 && !m.seeking) {
              if (wantj < 0) { if (!m.paused) m.pause(); if (Math.abs(m.currentTime - sj.start) > 0.02) m.currentTime = sj.start; }
              else if (ej.pre !== j) { ej.pre = j; if (Math.abs(m.currentTime - wantj) > 0.25) m.currentTime = wantj + 0.06 * spj; }
              else steer(ej, wantj, spj);
            }
            live.set(ej, 0);
          }
        }
      }
      const fd = fades(pl, total, T), own = master ? 1 : fd.sound;   // without Web Audio every element carries the fade itself
      for (const x of pool.values()) {
        if (live.has(x)) level(x, live.get(x) * own);
        else if (x.live) { x.live = false; x.pre = -1; level(x, 0); if (!x.el.paused) x.el.pause(); }
        else level(x, 0);
      }
      if (master) master.gain.setTargetAtTime(fd.sound, ac.currentTime, 0.01);
      tickMusic(fd.sound);

      if (stuck) { if (!waitSince) waitSince = now; } else waitSince = 0;
      const w = !!waitSince && now - waitSince > 350;
      if (w !== waiting) { waiting = w; state(); }
      if (T >= total - 0.001) { T = total; draw(); if (opts.onTime) opts.onTime(T); return pause(true); }
      draw();
      if (opts.onTime) opts.onTime(T);
      raf = requestAnimationFrame(tick);
    }
    // keep a running element on `want` by small changes of its speed (it is silent, or fading, while steered)
    function steer(e, want, sp) {
      const m = e.el;
      if (m.readyState < 2 || m.seeking) return;
      if (m.paused) { m.playbackRate = sp; return start(e); }
      const err = m.currentTime - want;
      if (Math.abs(err) > 0.4) m.currentTime = Math.max(0, want);
      else m.playbackRate = clamp(sp * (1 - clamp(err * 6, -0.5, 0.5)), 0.1, 4);
    }
    function tickMusic(fadeSound) {
      const on = music.on && sources.music && sources.music.src;
      if (!on) { if (mus) { level(mus, 0); if (!mus.el.paused) mus.el.pause(); } return; }
      if (!mus || mus.src !== sources.music.src) { if (mus) drop(mus); mus = media("music", sources.music.src, true); if (ac) wire(mus); }
      const m = mus.el;
      mus.live = true;
      if (m.readyState >= 2 && !m.seeking && isFinite(m.duration) && m.duration > 0) {
        const want = T % m.duration;                               // the renderer loops the track
        let err = m.currentTime - want;
        if (err > m.duration / 2) err -= m.duration; else if (err < -m.duration / 2) err += m.duration;
        if (m.paused) { if (Math.abs(err) > 0.03) m.currentTime = want; else start(mus); }
        else if (Math.abs(err) > 0.3) m.currentTime = want;
        else if (Math.abs(err) > 0.035 || (m.playbackRate !== 1 && Math.abs(err) > 0.008)) m.playbackRate = err > 0 ? 0.96 : 1.04;
        else m.playbackRate = 1;
      }
      // lowered while someone speaks, like the renderer's compressor: quick down, slow back up
      let d = 1;
      if (analyser) {
        analyser.getFloatTimeDomainData(abuf);
        let sum = 0;
        for (let q = 0; q < abuf.length; q++) sum += abuf[q] * abuf[q];
        d = duck(Math.sqrt(sum / abuf.length));
      }
      duckNow += (d - duckNow) * (d < duckNow ? 0.5 : 0.04);
      const tail = clamp((total - T) / 1.5, 0, 1);                  // the music always fades out at the end
      level(mus, music.volume * duckNow * tail * (mus.gain ? 1 : fadeSound));
    }

    // ---------------------------------------------------------------- controls
    function state() { el.classList.toggle("waiting", waiting); if (opts.onState) opts.onState(); }
    function play() {
      if (!pl || !pl.segments.length || playing) return;
      if (T >= total - 0.05) T = 0;
      audio();
      if (ac && ac.state === "suspended") ac.resume();
      // every element is made now, inside the click, so that it may start by itself later (see prime)
      for (let i = layout(pl, tl, T).a; i < pl.segments.length && pool.size < 10; i++) elemFor(i);
      prime();
      for (const e of pool.values()) e.pre = -1;
      jump = true;
      playing = true; waiting = false; waitSince = 0; lastNow = performance.now(); duckNow = 1;
      state();
      raf = requestAnimationFrame(tick);
    }
    function pause(atEnd) {
      if (!playing) return;
      playing = false; waiting = false; waitSince = 0;
      cancelAnimationFrame(raf); raf = 0;
      for (const e of pool.values()) { e.live = false; e.pre = -1; level(e, 0); if (!e.el.paused) e.el.pause(); }
      if (mus) { mus.live = false; level(mus, 0); if (!mus.el.paused) mus.el.pause(); }
      if (!atEnd) cue();
      state();
    }
    function seek(t) {
      T = clamp(t, 0, total);
      if (playing) { jump = true; for (const e of pool.values()) e.pre = -1; }
      else cue();
      drawTexts();
    }
    /* d: {plan, clips (the words), info (display size of every clip), style, targets, music: {on, volume}} */
    function setEdit(d) {
      pl = d.plan; clips = d.clips || {}; info = d.info || {}; style = d.style; targets = d.targets || {};
      music = d.music || { on: false, volume: 0.35 };
      tl = pl ? RC.timeline(pl) : []; total = pl ? RC.totalDur(pl) : 0; slot = pl ? slots(pl) : [];
      T = clamp(T, 0, total);
      buildTexts();
      askFraming();
      if (!playing) cue();
      else if (mus) level(mus, music.on ? music.volume * duckNow : 0);
    }
    function setSources(s) {
      sources = s || { clips: {}, music: null };
      if (!pl) return;
      if (!playing) cue();
    }
    const onHide = () => { if (doc.hidden) pause(); };
    doc.addEventListener("visibilitychange", onHide);
    function destroy() {
      dead = true;
      pause();
      cancelAnimationFrame(raf); clearTimeout(frameTimer);
      doc.removeEventListener("visibilitychange", onHide);
      if (ro) ro.disconnect();
      for (const e of pool.values()) drop(e);
      pool.clear();
      if (mus) drop(mus);
      poolEl.remove(); el.remove();
      if (ac) ac.close().catch(() => {});
    }
    // colours of the picture at points given as parts of the frame: [[x, y], ...] -> [[r, g, b], ...]
    function pixels(points) {
      const c = surface(), cw = c.width, ch = c.height;
      return points.map(([x, y]) => {
        const px = clamp(Math.floor(x * cw), 0, cw - 1), py = clamp(Math.floor(y * ch), 0, ch - 1);
        if (gl) { const b = new Uint8Array(4); gl.readPixels(px, ch - 1 - py, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, b); return [b[0], b[1], b[2]]; }
        return Array.from(g2.getImageData(px, py, 1, 1).data.slice(0, 3));
      });
    }
    // what is going on inside, for the tests and for finding problems
    function debug() {
      const lay = pl && pl.segments.length ? layout(pl, tl, T) : null;
      return {
        time: T, total, playing, waiting, webgl: !!gl, looks: lutOk, layout: lay,
        elements: [...pool.values()].map((e) => ({ key: e.key, t: e.el.currentTime, paused: e.el.paused, ready: e.el.readyState, level: e.level ?? 0, rate: e.el.playbackRate, failed: e.failed })),
        music: mus ? { t: mus.el.currentTime, paused: mus.el.paused, level: mus.level ?? 0, duck: duckNow } : null,
        audio: ac ? ac.state : "none",
        caption: evShown >= 0 ? { words: events[evShown].words, hi: events[evShown].hi, dir: capEl.dir, shift: events[evShown].shift || 0 } : null,
        texts: ovEls.filter((o) => !o.el.hidden).map((o) => o.o.text),
        window: lay ? windowOf(lay.a, srcTime(lay.a, T)) : null,
        whole: lay ? fitOf(lay.a) : null,   // the piece on screen shown whole: its band, as parts of the height
        // the part of the picture that fills the screen (the window, zoomed), as parts of the picture
        shown: lay ? shownOf(lay.a, srcTime(lay.a, T), tl[lay.a].dur > 0 ? (T - tl[lay.a].start) / tl[lay.a].dur : 0) : null,
        // how far the picture on screen is from the moment it should show, in seconds, per piece on screen
        late: lay ? [lay.a, lay.b].filter((i) => i >= 0).map((i) => { const e = pool.get(`${pl.segments[i].clip_id}#${slot[i]}`); return e ? e.texT - srcTime(i, T) : null; }) : [],
        framing: [...frames.entries()].map(([key, f]) => [key, f ? (f.points ? f.points.length : 0) : null, f && f.focus ? f.focus.length : 0]),
      };
    }
    fit();
    return { el, play, pause: () => pause(false), toggle: () => (playing ? pause(false) : play()), seek, setEdit, setSources, destroy, pixels, debug, redraw: queueDraw,
      get time() { return T; }, get playing() { return playing; }, get waiting() { return waiting; }, get total() { return total; } };
  }

  return { create, math };
});
