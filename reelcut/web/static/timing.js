/* reelcut timing: the same arithmetic as reelcut/plan.py and reelcut/captions.py, plus the pure
   editing helpers of the timeline (texts that follow their shots, silence removal, cutting on the
   beat, choosing several pieces and copying the settings of one piece to others). No DOM in this
   file, so the tests run it in node and compare it with the Python side. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.RC = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const r2 = (t) => Math.round(t * 100) / 100;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

  // ------------------------------------------------------------------ mirrors plan.py
  const outDur = (s) => Math.max(0, s.end - s.start) / (s.speed || 1);
  function transAt(pl, i) {
    if (i >= pl.segments.length - 1) return 0;
    const a = pl.segments[i], b = pl.segments[i + 1];
    if (!a.transition || a.transition === "cut") return 0;
    const td = Math.min(Math.max(a.transition_duration || 0.4, 0.1), 1.5, 0.45 * outDur(a), 0.45 * outDur(b));
    return td >= 0.05 ? td : 0;
  }
  function timeline(pl) {
    let t = 0;
    return pl.segments.map((s, i) => { const d = outDur(s); const r = { start: t, dur: d }; t += d - transAt(pl, i); return r; });
  }
  function totalDur(pl) {
    if (!pl || !pl.segments.length) return 0;
    const tl = timeline(pl), l = tl[tl.length - 1];
    return l.start + l.dur;
  }

  // ------------------------------------------------------------------ level points (mirrors plan.py)
  const LEVEL_GAP = 0.02, MAX_LEVEL_POINTS = 60, MAX_ZOOM_POINTS = 24, ZOOM_MAX = 3;
  const r3 = (t) => Math.round(t * 1000) / 1000;
  function onLine(pts, t) {
    if (t <= pts[0].t) return pts[0].v;
    for (let k = 1; k < pts.length; k++) {
      const a = pts[k - 1], b = pts[k];
      if (t <= b.t) return b.t - a.t > 1e-9 ? a.v + (b.v - a.v) * (t - a.t) / (b.t - a.t) : b.v;
    }
    return pts[pts.length - 1].v;
  }
  /* Level of a shot's own sound at second t of its source clip: `volume`, or the line through
     its level points (flat before the first one and after the last). */
  const levelAt = (s, t) => (s.levels && s.levels.length ? onLine(s.levels, t) : s.volume ?? 1);
  /* The level points of a shot in order, in range and inside the shot, as a new list. Points that
     fell outside (the shot was trimmed or cut in two) become one point on the edge, so the line
     that is heard inside the shot does not change. */
  function tidyLevels(s) {
    const pts = (s.levels || []).filter((p) => isFinite(p.t) && isFinite(p.v)).map((p) => ({ t: p.t, v: clamp(p.v, 0, 2) })).sort((a, b) => a.t - b.t);
    if (!pts.length) return [];
    const lo = s.start, hi = s.end;
    const out = pts.filter((p) => p.t >= lo && p.t <= hi);
    if (pts[0].t < lo && !(out.length && out[0].t - lo < LEVEL_GAP)) out.unshift({ t: lo, v: onLine(pts, lo) });
    if (pts[pts.length - 1].t > hi && !(out.length && hi - out[out.length - 1].t < LEVEL_GAP)) out.push({ t: hi, v: onLine(pts, hi) });
    const kept = [];
    for (const p of out) {
      p.t = r3(p.t); p.v = r3(p.v);
      if (kept.length && p.t - kept[kept.length - 1].t < LEVEL_GAP) continue;
      kept.push(p);
    }
    return kept.slice(0, MAX_LEVEL_POINTS);
  }

  /* The zoom at second t on the way through the zoom points `pts`, in order (plan._on_curve):
     between two points it moves at a steady pace to the eye (the amount grows as a power), before
     the first and after the last it stays. */
  function zoomOnCurve(pts, t) {
    if (t <= pts[0].t) return pts[0].v;
    for (let k = 1; k < pts.length; k++) {
      const a = pts[k - 1], b = pts[k];
      if (t <= b.t) return b.t - a.t > 1e-9 ? a.v * Math.pow(b.v / a.v, (t - a.t) / (b.t - a.t)) : b.v;
    }
    return pts[pts.length - 1].v;
  }
  /* The zoom points of shot `s` in order, in range and inside the shot, as tidyLevels does for
     level points; a shot whose points never zoom in has no zoom, and with points `zoom_amount` is
     the closest they get (plan.Segment.tidy_zooms). Changes `s` and returns it. */
  function tidyZooms(s) {
    if (s.zoom !== "keys") { s.zooms = []; return s; }
    const pts = (s.zooms || []).filter((p) => isFinite(p.t) && isFinite(p.v)).map((p) => ({ t: p.t, v: clamp(p.v, 1, ZOOM_MAX) })).sort((a, b) => a.t - b.t);
    const lo = s.start, hi = s.end, out = pts.filter((p) => p.t >= lo && p.t <= hi);
    if (pts.length && pts[0].t < lo && !(out.length && out[0].t - lo < LEVEL_GAP)) out.unshift({ t: lo, v: zoomOnCurve(pts, lo) });
    if (pts.length && pts[pts.length - 1].t > hi && !(out.length && hi - out[out.length - 1].t < LEVEL_GAP)) out.push({ t: hi, v: zoomOnCurve(pts, hi) });
    let kept = [];
    for (const p of out) {
      p.t = r3(p.t); p.v = r3(p.v);
      if (kept.length && p.t - kept[kept.length - 1].t < LEVEL_GAP) continue;
      kept.push(p);
    }
    kept = kept.slice(0, MAX_ZOOM_POINTS);
    const top = kept.length ? Math.max(...kept.map((p) => p.v)) : 0;
    if (top < 1.005) { s.zoom = "none"; s.zooms = []; return s; }
    s.zooms = kept; s.zoom_amount = r3(top);
    return s;
  }

  /* The music: how loud it is at second t of the reel, as a part of its own level (the line through
     its level points; plan.music_level_at), and its points kept in order, in range and inside the
     reel (plan.tidy_music). */
  const musicLevelAt = (pl, t) => (pl.music_levels && pl.music_levels.length ? onLine(pl.music_levels, t) : 1);
  function tidyMusic(pl, total) {
    const ms = pl.music_start;
    pl.music_start = typeof ms === "number" && isFinite(ms) ? r2(clamp(ms, 0, 3600)) : 0;
    const pts = (pl.music_levels || []).filter((p) => isFinite(p.t) && isFinite(p.v)).map((p) => ({ t: Math.max(0, p.t), v: clamp(p.v, 0, 2) })).sort((a, b) => a.t - b.t);
    const out = pts.filter((p) => p.t <= total);
    if (pts.length && pts[pts.length - 1].t > total && !(out.length && total - out[out.length - 1].t < LEVEL_GAP)) out.push({ t: total, v: onLine(pts, total) });
    const kept = [];
    for (const p of out) {
      p.t = r3(p.t); p.v = r3(p.v);
      if (kept.length && p.t - kept[kept.length - 1].t < LEVEL_GAP) continue;
      kept.push(p);
    }
    pl.music_levels = kept.slice(0, MAX_LEVEL_POINTS);
    return pl;
  }
  // which second of a song of `length` seconds is heard at second t of the reel (the song plays in a loop; render._music_from)
  const musicAt = (pl, t, length) => (length > 0 ? ((t + (pl.music_start || 0)) % length + length) % length : 0);

  // ------------------------------------------------------------------ mirrors captions.output_words
  function outputWords(pl, clips) {
    const tl = timeline(pl), out = [];
    pl.segments.forEach((s, i) => {
      const c = clips[s.clip_id];
      if (!s.keep_audio || !c) return;
      const sp = s.speed || 1, off = tl[i].start;
      const lo = off + (i > 0 ? transAt(pl, i - 1) / 2 : 0), hi = off + tl[i].dur - transAt(pl, i) / 2;
      for (const w of c.words) {
        if (!w.word.trim()) continue;
        if (w.start >= s.start - 0.02 && w.end <= s.end + 0.05) {
          const ws = off + (w.start - s.start) / sp, we = off + (Math.min(w.end, s.end) - s.start) / sp;
          if (ws < hi && (ws >= lo - 0.01 || we > lo + 0.08)) out.push({ word: w.word, start: Math.max(ws, lo), end: Math.min(we, hi) });
        }
      }
    });
    return out;
  }

  // ------------------------------------------------------------------ mirrors captions.caption_events
  const PUNCT = /[.,!?;:…]$/, SOFT_PUNCT = /[.,;:…]+$/;
  const chars = (s) => Array.from(s).length;  // letters, as Python counts them
  function phrases(words, maxGap) {
    const out = [];
    let cur = [];
    for (const w of words) {
      if (cur.length && (w.start - cur[cur.length - 1].end > maxGap || PUNCT.test(cur[cur.length - 1].word))) { out.push(cur); cur = []; }
      cur.push(w);
    }
    if (cur.length) out.push(cur);
    return out;
  }
  function chunks(words, maxWords, maxChars) {
    const out = [];
    for (const ph of phrases(words, 0.6)) {
      const n = ph.length;
      let k = Math.max(1, Math.ceil(n / Math.max(1, maxWords))), parts;
      for (;;) {
        parts = [];
        for (let j = 0, i = 0; j < k; j++) { const size = Math.floor(n / k) + (j < n % k ? 1 : 0); parts.push(ph.slice(i, i + size)); i += size; }
        if (k >= n || parts.every((p) => p.length === 1 || chars(p.map((w) => w.word).join(" ")) <= maxChars)) break;
        k++;
      }
      out.push(...parts);
    }
    return out;
  }
  const maxCharsFor = (size) => Math.max(8, Math.floor((1080 - 180) / (0.55 * size)));
  function captionLines(pl, clips, maxWords, maxChars, hold) {
    const ch = chunks(outputWords(pl, clips), maxWords, maxChars);
    return ch.map((c, n) => {
      let end = c[c.length - 1].end + hold;
      if (n + 1 < ch.length) end = Math.min(end, ch[n + 1][0].start);
      return { start: c[0].start, end: Math.max(end, c[0].start + 0.05), words: c };
    });
  }
  // Where things sit in the 1080x1920 frame (captions.py has the same numbers and explains them).
  const FRAME_H = 1920, TEXT_Y = { top: 330, center: 960, bottom: 1520 }, TEXT_SIZE = { hook: 86, label: 64, cta: 70 },
    TEXT_PAD = { hook: 18, label: 5, cta: 18 }, CAPTION_MARGIN = { bottom: 560, top: 420 }, CLEAR = 12;
  const pyRound = (x) => { const r = Math.round(x); return Math.abs(x % 1) === 0.5 && r % 2 ? r - 1 : r; };  // halves go to the even number, as in Python
  const freeText = (o) => o.x != null && o.y != null;
  const dark = (hex) => 0.299 * parseInt(hex.slice(1, 3), 16) + 0.587 * parseInt(hex.slice(3, 5), 16) + 0.114 * parseInt(hex.slice(5, 7), 16) < 115;
  /* How one on-screen text is drawn: its letters (px of the 1080x1920 frame), their colour, the box
     behind them (null: letters with an outline), how far the box or outline reaches, and the
     outline's colour. captions.py (text_look) has the same numbers. */
  function textLook(o, highlight = "#FFE500") {
    const k = Math.min(3, Math.max(0.4, o.size || 1));
    const bg = o.box === "none" ? null : o.box || { hook: "#000000", cta: highlight }[o.style] || null;
    const fg = o.color || (o.style === "cta" ? "#000000" : "#FFFFFF");
    const base = bg === null ? TEXT_PAD.label : TEXT_PAD[o.style === "label" ? "hook" : o.style];
    return { size: Math.max(20, Math.floor(TEXT_SIZE[o.style] * k + 0.5)), pad: Math.max(2, Math.floor(base * k + 0.5)), fg, bg, line: dark(fg) ? "#FFFFFF" : "#000000" };
  }
  function textBox(o) {
    const { size, pad } = textLook(o);
    const perRow = Math.max(6, Math.floor((1080 - 180) / (0.55 * size)));
    const rows = o.text.split("\n").reduce((n, row) => n + Math.max(1, Math.ceil(chars(row) / perRow)), 0);
    const hgt = rows * size + 2 * pad;
    if (freeText(o)) return [o.y * FRAME_H - hgt / 2, o.y * FRAME_H + hgt / 2];
    const y = TEXT_Y[o.position];
    if (o.position === "top") return [y - pad, y - pad + hgt];
    if (o.position === "bottom") return [y + pad - hgt, y + pad];
    return [y - hgt / 2, y + hgt / 2];
  }
  /* How far (px) a subtitle line shown from start to end moves out of its usual place, to stay
     clear of on-screen texts that are up at the same time in the same part of the frame. A text
     placed by hand is in the way only when it covers the place of the subtitles, and moves them
     only as far as they stay in the part of the frame that Instagram shows. */
  function captionShift(pl, st, start, end) {
    const pos = st.position, pad = st.box ? 14 : 6, M = CAPTION_MARGIN;
    const [band, room] = pos === "bottom" ? [[FRAME_H - M.bottom - st.size - pad, FRAME_H - M.bottom + pad], FRAME_H - M.bottom - st.size - 150]
      : pos === "top" ? [[M.top - pad, M.top + st.size + pad], FRAME_H - 400 - M.top - st.size]
        : [[FRAME_H / 2 - st.size / 2 - pad, FRAME_H / 2 + st.size / 2 + pad], FRAME_H / 2 - 400 - st.size / 2];
    let shift = 0;
    for (const o of pl.overlays) {
      if (!o.text.trim() || o.end <= start + 0.05 || o.start >= end - 0.05) continue;
      const free = freeText(o);
      if (!free && o.position !== pos) continue;
      const [top, bottom] = textBox(o);
      if (free && !(top < band[1] + CLEAR && bottom > band[0] - CLEAR)) continue;
      const need = pos === "bottom" ? (FRAME_H - M.bottom + pad + CLEAR) - top
        : pos === "top" ? bottom - (M.top - pad - CLEAR) : bottom + CLEAR + pad + st.size / 2 - FRAME_H / 2;
      if (free && need > room) continue;
      shift = Math.max(shift, need);
    }
    return pyRound(shift);
  }
  /* What the subtitles show, moment by moment: [{start, end, words, hi, shift}]. `st` = the
     project's subtitle style (size, max_words, lead, punct, position, box). */
  function captionEvents(pl, clips, st) {
    const out = [], early = (t) => Math.max(0, t - st.lead);
    for (const line of captionLines(pl, clips, st.max_words, maxCharsFor(st.size), 0.4)) {
      const c = line.words, shown = c.map((w) => (st.punct ? w.word : w.word.replace(SOFT_PUNCT, "") || w.word));
      const shift = captionShift(pl, st, early(line.start), early(line.end));
      c.forEach((w, i) => {
        const start = early(w.start), end = early(i + 1 < c.length ? c[i + 1].start : line.end);
        if (end > start) out.push({ start, end, words: shown, hi: i, shift });
      });
    }
    return out;
  }

  // ------------------------------------------------------------------ texts follow their shots
  // An anchor remembers which shot a moment of the reel belongs to and which moment of the source
  // clip it shows. After the shots change (trim, delete, reorder, insert...) the same picture is
  // found again and the text (or the cover frame) goes back onto it.
  function anchorAt(pl, tl, t) {
    let i = -1;
    for (let k = tl.length - 1; k >= 0; k--) if (t >= tl[k].start - 1e-6) { i = k; break; }
    if (i < 0) { if (!tl.length) return null; i = 0; }
    const s = pl.segments[i];
    return { seg: s, clip: s.clip_id, src: s.start + (t - tl[i].start) * (s.speed || 1), i };
  }
  // ------------------------------------------------------------------ layers over the picture
  const LAYER_MIN = 0.2;   // a layer is on screen for at least this long (plan.LAYER_MIN)
  // how long a layer is on screen (plan.Layer.out_duration)
  const layerDur = (L) => Math.max(0, L.end - L.start) / (L.speed || 1);
  // does a layer show its whole picture, in the picture's own shape? (plan.Layer.whole)
  const layerWhole = (L) => L.kind === "image" || L.reframe === "fit";
  /* Keep a layer inside a reel of `total` seconds: it starts in it and ends with it at the latest.
     Returns false when nothing of it is left to show (director._place_layers). */
  function fitLayer(L, total) {
    L.at = r3(Math.max(0, L.at));
    if (L.at > total - LAYER_MIN + 1e-6) return false;   // it would begin as the reel ends
    if (L.at + layerDur(L) > total + 1e-6) L.end = r3(L.start + (total - L.at) * (L.speed || 1));
    return layerDur(L) >= LAYER_MIN - 1e-6;
  }

  // ------------------------------------------------------------------ sounds on top of the reel: effects and voice-over
  const SOUND_MIN = 0.1, SOUND_FADE = 3;   // plan.SOUND_MIN, plan.SOUND_FADE
  // how long a sound is heard (plan.Sound.out_duration)
  const soundDur = (s) => Math.max(0, s.end - s.start);
  // how loud sound s is t seconds after it started: its volume, less inside its fades (plan.Sound.level_at)
  function soundLevelAt(s, t) {
    const d = soundDur(s), f = Math.min(s.fade || 0, d / 2);
    if (t < 0 || t >= d) return 0;
    return (s.volume ?? 1) * (f <= 1e-6 ? 1 : clamp(Math.min(t / f, (d - t) / f), 0, 1));
  }
  // its values in range; `length`: how long its file is, when known (plan.Sound.tidy)
  function tidySound(s, length) {
    const ok = (v, d) => (typeof v === "number" && isFinite(v) ? v : d);
    const top = length > 0 ? length : 3600;
    s.start = r3(Math.min(Math.max(0, ok(s.start, 0)), Math.max(0, top - SOUND_MIN)));
    s.end = r3(Math.min(Math.max(s.start + SOUND_MIN, ok(s.end, top)), Math.max(top, s.start + SOUND_MIN)));
    s.at = r3(Math.max(0, ok(s.at, 0)));
    s.volume = r3(clamp(ok(s.volume, 1), 0, 2));
    s.fade = r2(clamp(ok(s.fade, 0), 0, SOUND_FADE));
    return s;
  }
  /* Keep a sound inside a reel of `total` seconds: it starts in it and stops with it at the latest.
     Returns false when nothing of it is left to hear (plan.Sound.fit). */
  function fitSound(s, total) {
    if (s.at > total - SOUND_MIN + 1e-6) return false;
    if (s.at + soundDur(s) > total + 1e-6) s.end = r3(s.start + (total - s.at));
    return soundDur(s) >= SOUND_MIN - 1e-6;
  }

  function anchors(pl) {
    const tl = timeline(pl);
    return {
      layers: (pl.layers || []).map((L) => {
        const a = anchorAt(pl, tl, L.at);
        if (!a) return null;
        const len = layerDur(L), shotEnd = tl[a.i].start + tl[a.i].dur, total = totalDur(pl);
        return Object.assign(a, { L, len, inside: Math.min(L.at + len, shotEnd) - L.at >= 0.6 * len,
          always: L.kind === "image" && L.at <= 0.05 && L.at + len >= total - 0.05 });  // an image over the whole reel (a logo)
      }),
      // a sound belongs to the picture it starts over
      sounds: (pl.sounds || []).map((x) => {
        const a = anchorAt(pl, tl, x.at);
        if (!a) return null;
        const len = soundDur(x), shotEnd = tl[a.i].start + tl[a.i].dur;
        return Object.assign(a, { x, len, inside: Math.min(x.at + len, shotEnd) - x.at >= 0.6 * len });   // mostly on this one shot
      }),
      cover: anchorAt(pl, tl, pl.cover_time || 0),
      // the music's level points belong to the picture they were drawn under; one on the reel's last moment stays there
      music: (pl.music_levels || []).map((p) => (p.t >= totalDur(pl) - 0.05 ? { last: true, p } : Object.assign(anchorAt(pl, tl, p.t) || {}, { p }))),
      overlays: pl.overlays.map((o) => {
        const a = anchorAt(pl, tl, o.start);
        if (!a) return null;
        const len = o.end - o.start, shotEnd = tl[a.i].start + tl[a.i].dur;
        return Object.assign(a, { o, len, inside: Math.min(o.end, shotEnd) - o.start >= 0.6 * len });  // mostly on this one shot
      }),
    };
  }
  function place(pl, tl, a) {
    let i = pl.segments.indexOf(a.seg);
    if (i < 0) return null;  // the shot is gone
    let s = a.seg;
    if (a.src < s.start - 0.01 || a.src > s.end + 0.01) {
      // the shot was cut in pieces (split, silence removal): the moment may now be in another piece
      let best = -1;
      pl.segments.forEach((x, k) => {
        if (x.clip_id === a.clip && a.src >= x.start - 0.01 && a.src <= x.end + 0.01 && (best < 0 || Math.abs(k - i) < Math.abs(best - i))) best = k;
      });
      if (best >= 0) { i = best; s = pl.segments[i]; }
    }
    return { i, t: tl[i].start + clamp((a.src - s.start) / (s.speed || 1), 0, tl[i].dur) };
  }
  /* Put every text, every layer, every sound and the cover frame back on its picture. Returns how many
     texts were removed (only with opts.dropOrphans: a text that lived on a deleted shot goes with it); how
     many layers and sounds went the same way is left in an.goneLayers and an.goneSounds. */
  function reattach(pl, an, opts) {
    const tl = timeline(pl), total = totalDur(pl), keep = [];
    let dropped = 0;
    for (const o of pl.overlays) {
      const a = an.overlays.find((x) => x && x.o === o);
      const p = a ? place(pl, tl, a) : null;
      if (a && !p && opts && opts.dropOrphans && a.inside) { dropped++; continue; }
      if (p) {
        let st = p.t;
        if (a.inside) {  // a text that lived on one shot stays on that shot, even when its moment was trimmed away
          const shotEnd = tl[p.i].start + tl[p.i].dur;
          st = Math.max(tl[p.i].start, Math.min(st, shotEnd - Math.min(a.len, tl[p.i].dur)));
        }
        o.start = r2(st); o.end = r2(st + a.len);
      }
      o.end = r2(Math.min(o.end, total));
      o.start = r2(clamp(o.start, 0, Math.max(0, o.end - 0.2)));
      keep.push(o);
    }
    pl.overlays = keep;
    // what is over the picture stays on the picture it was put over; a layer whose piece was deleted goes with it
    an.goneLayers = 0;
    if (pl.layers && an.layers) {
      pl.layers = pl.layers.filter((L) => {
        const a = an.layers.find((x) => x && x.L === L), p = a ? place(pl, tl, a) : null;
        if (a && a.always) { L.at = 0; L.start = 0; L.end = r3(total); return true; }   // it goes on lying over all of it
        if (a && !p && opts && opts.dropOrphans && a.inside) { an.goneLayers++; return false; }
        if (p) L.at = r3(a.inside ? Math.max(tl[p.i].start, Math.min(p.t, tl[p.i].start + tl[p.i].dur - Math.min(a.len, tl[p.i].dur))) : p.t);
        if (!fitLayer(L, total)) { an.goneLayers++; return false; }
        return true;
      });
    }
    // a sound stays on the picture it starts over; an effect whose piece was deleted goes with it
    an.goneSounds = 0;
    if (pl.sounds && an.sounds) {
      pl.sounds = pl.sounds.filter((x) => {
        const a = an.sounds.find((q) => q && q.x === x), p = a ? place(pl, tl, a) : null;
        if (a && !p && opts && opts.dropOrphans && a.inside) { an.goneSounds++; return false; }
        if (p) x.at = r3(p.t);
        if (!fitSound(x, total)) { an.goneSounds++; return false; }
        return true;
      });
    }
    if (an.music && pl.music_levels) {
      for (const p of pl.music_levels) {
        const a = an.music.find((x) => x.p === p), q = a && a.seg ? place(pl, tl, a) : null;
        if (a && a.last) p.t = total; else if (q) p.t = q.t;
      }
      tidyMusic(pl, total);
    }
    const c = an.cover ? place(pl, tl, an.cover) : null;
    if (c) pl.cover_time = r2(c.t);
    pl.cover_time = clamp(pl.cover_time || 0, 0, Math.max(0, total - 0.1));
    return dropped;
  }

  // ------------------------------------------------------------------ silences and filler words
  const FILLERS = new Set(["אה", "אהה", "אההה", "אמ", "אממ", "אמממ", "המ", "הממ", "המממ", "אהמ", "אהם", "אהממ",
    "uh", "uhh", "uhm", "um", "umm", "er", "erm", "hmm", "hm", "mmm"]);
  const isFiller = (w) => FILLERS.has(String(w).toLowerCase().replace(/[^\p{L}\p{N}]/gu, ""));

  /* Cut dead air and filler words out of shots that keep their sound. `only` = index of one shot,
     a list of indices, or null for all. Changes pl.segments; returns { removed: seconds of the reel, cuts }. */
  function cleanSilences(pl, clips, only, opts) {
    const o = Object.assign({ maxGap: 0.45, pad: 0.12 }, opts);
    let removed = 0, cuts = 0;
    const out = [];
    const mine = (i) => only == null || (Array.isArray(only) ? only.includes(i) : only === i);
    pl.segments.forEach((s, i) => {
      const c = clips[s.clip_id];
      const words = c && s.keep_audio && mine(i) ? c.words.filter((w) => w.end > s.start + 0.02 && w.start < s.end - 0.02) : [];
      if (!words.some((w) => !isFiller(w.word))) return out.push(s);  // ambient sound, or nothing to keep: leave the shot alone
      const pieces = [];
      let cur = null, prevEnd = s.start, filler = false, fillerEnd = s.start;
      for (const w of words) {
        const ws = Math.max(s.start, w.start), we = Math.min(s.end, w.end);
        if (isFiller(w.word)) { filler = true; fillerEnd = we; if (cur) cur.b = Math.min(cur.b, Math.max(cur.a, ws)); continue; }
        const near = !filler && ws - prevEnd <= o.maxGap;
        if (cur && near) cur.b = Math.min(s.end, we + o.pad);
        else {
          if (cur) pieces.push(cur);
          // no dead air before the first word: the shot keeps its own in-point
          cur = { a: !cur && near ? s.start : Math.max(s.start, ws - o.pad, filler ? fillerEnd : s.start), b: Math.min(s.end, we + o.pad) };
        }
        prevEnd = we; filler = false;
      }
      if (!filler && s.end - prevEnd <= o.maxGap) cur.b = s.end;  // no dead air after the last word: keep the out-point
      pieces.push(cur);
      const good = pieces.filter((p) => p.b - p.a >= 0.12);
      const kept = good.reduce((sum, p) => sum + (p.b - p.a), 0);
      if (!good.length || s.end - s.start - kept < 0.15) return out.push(s);
      removed += (s.end - s.start - kept) / (s.speed || 1);
      cuts += good.length - 1 + (good[0].a > s.start + 0.01 ? 1 : 0) + (good[good.length - 1].b < s.end - 0.01 ? 1 : 0);
      const tr = s.transition, td = s.transition_duration;
      good.forEach((p, k) => {
        const seg = k === 0 ? s : Object.assign({}, s);  // the first piece stays the same object, so texts keep their anchor
        seg.start = r2(p.a); seg.end = r2(p.b);
        seg.transition = k === good.length - 1 ? tr : "cut";
        seg.transition_duration = td;
        out.push(seg);
      });
    });
    pl.segments = out;
    return { removed, cuts };
  }

  // ------------------------------------------------------------------ cutting on the beat
  /* Beats of the music along the whole reel (the renderer loops the track from the start). */
  // `from`: the second of the song that is heard when the reel starts (plan.music_start)
  function loopBeats(music, total, from) {
    const out = [];
    if (!music || !music.beats || music.beats.length < 2 || !(music.duration > 0)) return out;
    const lead = ((from || 0) % music.duration + music.duration) % music.duration;
    for (let off = -lead; off <= total + 1; off += music.duration) {
      for (const b of music.beats) { if (off + b > total + 1) break; if (off + b >= 0) out.push(lead ? r3(off + b) : off + b); }
    }
    return out;
  }
  function nearest(sorted, t) {
    let lo = 0, hi = sorted.length - 1;
    if (hi < 0) return NaN;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (sorted[m] < t) lo = m; else hi = m; }
    return Math.abs(sorted[lo] - t) <= Math.abs(sorted[hi] - t) ? sorted[lo] : sorted[hi];
  }
  /* Would moving the out-point of `s` to `end` cut a word, lose one, or let a new one in? */
  function hurtsSpeech(s, clip, end) {
    if (!s.keep_audio || !clip) return false;
    return clip.words.some((w) => {
      if (!w.word.trim()) return false;
      if (w.start >= s.start - 0.02 && w.end <= s.end + 0.05) return w.end > end + 0.05;  // a word of the shot
      return w.start >= s.end - 0.05 && w.start < end - 0.02;                           // a word after it
    });
  }
  /* Move every cut to the nearest beat by changing the out-point of the shot before it: by at most
     half a beat (and opts.maxShift), and only where no spoken word is touched. */
  function snapToBeats(pl, clips, beats, opts) {
    const o = Object.assign({ maxShift: 0.3 }, opts);
    let moved = 0, skipped = 0;
    if (beats.length < 2) return { moved, skipped };
    const gaps = beats.slice(1).map((b, k) => b - beats[k]).sort((a, b) => a - b);
    const lim = Math.min(o.maxShift, gaps[gaps.length >> 1] / 2);
    for (let i = 0; i < pl.segments.length - 1; i++) {
      const tl = timeline(pl), s = pl.segments[i], c = clips[s.clip_id];
      const cut = tl[i + 1].start + transAt(pl, i) / 2;  // the moment the eye sees the change of shot
      const d = nearest(beats, cut) - cut;
      if (Math.abs(d) < 0.015) continue;
      const end = s.end + d * (s.speed || 1);
      if (Math.abs(d) > lim || end < s.start + 0.3 || end > (c ? c.duration : s.end) || hurtsSpeech(s, c, end)) { skipped++; continue; }
      s.end = r2(end);
      moved++;
    }
    return { moved, skipped };
  }

  // ------------------------------------------------------------------ several pieces at once
  /* Which pieces are selected after a click on piece i.
     mode: "one" (a plain click: that piece alone), "toggle" (⌘: in or out of the selection), "range" (⇧: every
     piece from the one clicked before), "add" (⌘⇧: that range added to the selection).
     sel: the selection before: {kind: "seg", i}, {kind: "segs", is, at, from}, or anything else (nothing, a text).
     Returns null, {kind: "seg", i}, or {kind: "segs", is (in order), at, from}: `at` is where the next ⇧-click
     counts from, `from` the piece the selection started from (the one whose settings "the rest" can get). */
  function pickPieces(sel, i, mode) {
    const cur = sel && sel.kind === "seg" ? [sel.i] : sel && sel.kind === "segs" ? sel.is.slice() : [];
    const at = sel && sel.kind === "seg" ? sel.i : sel && sel.kind === "segs" ? sel.at : null;
    const from = sel && sel.kind === "segs" ? sel.from : at;
    let is;
    if (mode === "toggle") is = cur.includes(i) ? cur.filter((k) => k !== i) : cur.concat(i);
    else if ((mode === "range" || mode === "add") && at != null) {
      const run = [];
      for (let k = Math.min(at, i); k <= Math.max(at, i); k++) run.push(k);
      is = mode === "add" ? [...new Set(cur.concat(run))] : run;
    } else is = [i];
    is.sort((a, b) => a - b);
    if (!is.length) return null;
    if (is.length === 1) return { kind: "seg", i: is[0] };
    const next = (mode === "range" || mode === "add") && at != null ? at : i;   // a range keeps where it counts from
    return { kind: "segs", is, at: next, from: from != null && is.includes(from) ? from : is.includes(next) ? next : is[0] };
  }
  /* Copy the settings of piece `src` onto piece `dst`: the colour, the zoom (kind, amount, focus), the speed,
     the framing, the transition into the next piece and the level of its sound. Never what makes the piece
     itself: its footage, in- and out-points, role, level points or mute.
     how: {srcWide, wide: the picture of src / dst is wider than 9:16 (only then is there a framing to copy),
     item: an item is marked on dst's footage (else 'track' is not copied), sound: dst has sound, last: dst
     is the last piece (it has no transition)}. A wide piece shown whole (reframe 'fit') gets no zoom.
     Changes dst; returns the names of the fields that changed. */
  function pasteSettings(src, dst, how) {
    how = how || {};
    const changed = [];
    const put = (k, v) => { if (v !== undefined && dst[k] !== v) { dst[k] = v; changed.push(k); } };
    put("look", src.look);
    put("speed", src.speed);
    if (how.srcWide && how.wide && (src.reframe !== "track" || how.item)) put("reframe", src.reframe);
    if (how.wide && dst.reframe === "fit") put("zoom", "none");   // shown whole: no zoom
    // a zoom drawn with points belongs to its own footage, like a level drawn with points
    else if (src.zoom !== "keys" && dst.zoom !== "keys") for (const k of ["zoom", "zoom_amount", "zoom_x", "zoom_y"]) put(k, src[k]);
    if (!how.last) { put("transition", src.transition); put("transition_duration", src.transition_duration); }
    // a level drawn with points belongs to its own footage: neither copied from it nor pasted over it
    if (how.sound && !(src.levels && src.levels.length) && !(dst.levels && dst.levels.length)) put("volume", src.volume);
    return changed;
  }

  return { r2, clamp, outDur, transAt, timeline, totalDur, levelAt, tidyLevels, LEVEL_GAP, zoomOnCurve, tidyZooms, ZOOM_MAX, MAX_ZOOM_POINTS, outputWords, captionEvents, captionShift, textBox, textLook, freeText,
    TEXT_Y, CAPTION_MARGIN, anchors, reattach, layerDur, layerWhole, fitLayer, LAYER_MIN,
    soundDur, soundLevelAt, tidySound, fitSound, SOUND_MIN, SOUND_FADE,
    isFiller, cleanSilences, musicLevelAt, tidyMusic, musicAt, loopBeats, nearest, hurtsSpeech, snapToBeats, pickPieces, pasteSettings };
});
