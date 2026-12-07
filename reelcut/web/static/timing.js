/* reelcut timing: the same arithmetic as reelcut/plan.py and reelcut/captions.py, plus the pure
   editing helpers of the timeline (texts that follow their shots, silence removal, cutting on the
   beat). No DOM in this file, so the tests run it in node and compare it with the Python side. */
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
  /* What the subtitles show, moment by moment: [{start, end, words, hi}]. `st` = the project's
     subtitle style (size, max_words, lead, punct). */
  function captionEvents(pl, clips, st) {
    const out = [], early = (t) => Math.max(0, t - st.lead);
    for (const line of captionLines(pl, clips, st.max_words, maxCharsFor(st.size), 0.4)) {
      const c = line.words, shown = c.map((w) => (st.punct ? w.word : w.word.replace(SOFT_PUNCT, "") || w.word));
      c.forEach((w, i) => {
        const start = early(w.start), end = early(i + 1 < c.length ? c[i + 1].start : line.end);
        if (end > start) out.push({ start, end, words: shown, hi: i });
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
  function anchors(pl) {
    const tl = timeline(pl);
    return {
      cover: anchorAt(pl, tl, pl.cover_time || 0),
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
  /* Put every text and the cover frame back on its picture. Returns how many texts were removed
     (only with opts.dropOrphans: a text that lived on a deleted shot goes with it). */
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
     or null for all. Changes pl.segments; returns { removed: seconds of the reel, cuts }. */
  function cleanSilences(pl, clips, only, opts) {
    const o = Object.assign({ maxGap: 0.45, pad: 0.12 }, opts);
    let removed = 0, cuts = 0;
    const out = [];
    pl.segments.forEach((s, i) => {
      const c = clips[s.clip_id];
      const words = c && s.keep_audio && (only == null || only === i) ? c.words.filter((w) => w.end > s.start + 0.02 && w.start < s.end - 0.02) : [];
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
  function loopBeats(music, total) {
    const out = [];
    if (!music || !music.beats || music.beats.length < 2 || !(music.duration > 0)) return out;
    for (let off = 0; off <= total + 1; off += music.duration) {
      for (const b of music.beats) { if (off + b > total + 1) break; out.push(off + b); }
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

  return { r2, clamp, outDur, transAt, timeline, totalDur, outputWords, captionEvents, anchors, reattach,
    isFiller, cleanSilences, loopBeats, nearest, hurtsSpeech, snapToBeats };
});
