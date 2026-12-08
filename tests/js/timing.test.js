/* Tests of the editing helpers in reelcut/web/static/timing.js. Run: node tests/js/timing.test.js
   (pytest runs this file too, see tests/test_js.py). */
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const RC = require(path.join(__dirname, "..", "..", "reelcut", "web", "static", "timing.js"));

const clone = (o) => JSON.parse(JSON.stringify(o));
const near = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-6, `${msg || ""} expected ${b}, got ${a}`);
const seg = (clip_id, start, end, extra) => Object.assign({ clip_id, start, end, role: "beat", reframe: "auto", keep_audio: true,
  speed: 1, reason: "", transition: "cut", transition_duration: 0.4, zoom: "none", look: "none", volume: 1 }, extra);
const text = (t, start, end, style) => ({ text: t, start, end, position: "top", style: style || "label", animation: "fade" });
const W = (start, end, word) => ({ start, end, word });
// speech of clip c1: a filler word and a 1.2s pause
const clips = () => ({
  c1: { duration: 10, words: [W(0.5, 0.9, "שלום"), W(1.05, 1.5, "לכולם,"), W(1.6, 2.0, "היום"), W(2.1, 2.3, "אה"), W(2.4, 2.7, "אני"),
    W(2.8, 3.2, "מראה"), W(3.3, 3.6, "לכם"), W(4.8, 5.1, "איך"), W(5.2, 5.7, "עורכים"), W(5.8, 6.3, "רילז")] },
  c2: { duration: 6, words: [] },
});
const plan = (segments, overlays, cover) => ({ segments, overlays: overlays || [], cover_time: cover || 0, captions: true });

const tests = {
  "timeline: transitions overlap, speed shortens"() {
    const pl = plan([seg("c1", 0, 2, { transition: "fade" }), seg("c2", 0, 2, { speed: 2 }), seg("c1", 4, 5)]);
    assert.deepEqual(RC.timeline(pl).map((x) => [RC.r2(x.start), RC.r2(x.dur)]), [[0, 2], [1.6, 1], [2.6, 1]]);
    near(RC.totalDur(pl), 3.6);
    near(RC.totalDur(plan([])), 0);
  },

  "texts follow their shot when an earlier shot is trimmed"() {
    const pl = plan([seg("c1", 0, 2), seg("c2", 0, 2), seg("c1", 4, 6)], [text("open", 0, 1.5, "hook"), text("late", 4.5, 5.5)], 4.2);
    const an = RC.anchors(pl);
    pl.segments[0].end = 1.5;                       // the first shot got 0.5s shorter
    assert.equal(RC.reattach(pl, an), 0);
    assert.deepEqual(pl.overlays.map((o) => [o.start, o.end]), [[0, 1.5], [4, 5]]);
    near(pl.cover_time, 3.7);                       // the cover frame is still the same picture
  },

  "what is over the picture follows the piece under it"() {
    const lay = (at, start, end, extra) => Object.assign({ kind: "clip", clip_id: "c2", start, end, at, speed: 1 }, extra);
    const make = () => Object.assign(plan([seg("c1", 0, 2), seg("c2", 0, 2), seg("c1", 4, 6)]),
      { layers: [lay(0.5, 1, 2), lay(4.4, 0, 1.2), lay(1.5, 0, 2, { speed: 2 }), { kind: "image", image: "logo.png", start: 0, end: 6, at: 0, speed: 1 }] });
    let pl = make(), an = RC.anchors(pl);
    pl.segments[0].end = 1.5;                       // the first piece got 0.5s shorter
    assert.equal(RC.reattach(pl, an), 0);
    assert.equal(an.goneLayers, 0);
    // the ones that begin on the first piece stay on their moment of it; the one over a later piece moves
    // with that piece; the image that lay over the whole reel still does
    assert.deepEqual(pl.layers.map((L) => [L.at, L.end]), [[0.5, 2], [3.9, 1.2], [1.5, 2], [0, 5.5]]);
    // the piece under a layer is deleted: the layer goes with it, and the count says so. One that only
    // began on that piece, and lay mostly over the next, stays.
    pl = make(); an = RC.anchors(pl);
    pl.segments.splice(0, 1);
    RC.reattach(pl, an, { dropOrphans: true });
    assert.equal(an.goneLayers, 1);
    assert.deepEqual(pl.layers.map((L) => [L.at, L.end]), [[2.4, 1.2], [1.5, 2], [0, 4]]);
    // pieces change places: each layer goes along with its own piece
    pl = make(); an = RC.anchors(pl);
    pl.segments.push(pl.segments.shift());
    RC.reattach(pl, an);
    assert.deepEqual(pl.layers.map((L) => L.at), [4.5, 2.4, 5.5, 0]);
    assert.equal(pl.layers[2].end, 1);              // at double speed half a second of the reel is left: it ends with the reel
    // a layer may not begin as the reel ends, and never runs past it
    const short = lay(3.9, 0, 2), late = lay(5.9, 0, 2);
    assert.equal(RC.fitLayer(short, 6), true); near(RC.layerDur(short), 2);
    assert.equal(RC.fitLayer(short, 5), true); near(short.end, 1.1);
    assert.equal(RC.fitLayer(late, 6), false);
    near(RC.layerDur(lay(0, 1, 3, { speed: 2 })), 1);
    assert.equal(RC.layerWhole({ kind: "image" }), true); assert.equal(RC.layerWhole(lay(0, 0, 1, { reframe: "fit" })), true); assert.equal(RC.layerWhole(lay(0, 0, 1)), false);
    // a plan from before there were layers
    pl = plan([seg("c1", 0, 2)]); an = RC.anchors(pl);
    assert.deepEqual(an.layers, []);
    assert.equal(RC.reattach(pl, an), 0);
  },

  "texts follow their shot when shots change places"() {
    const a = seg("c1", 0, 2), b = seg("c2", 0, 3);
    const pl = plan([a, b], [text("on b", 2.5, 3.5)]);
    const an = RC.anchors(pl);
    pl.segments = [b, a];
    RC.reattach(pl, an);
    assert.deepEqual([pl.overlays[0].start, pl.overlays[0].end], [0.5, 1.5]);
  },

  "a text leaves with its deleted shot, a long text stays"() {
    const a = seg("c1", 0, 2), b = seg("c2", 0, 2), c = seg("c1", 4, 6);
    const pl = plan([a, b, c], [text("on b", 2.2, 3.4), text("across", 1, 5.5)]);
    const an = RC.anchors(pl);
    pl.segments = [a, c];
    assert.equal(RC.reattach(pl, an, { dropOrphans: true }), 1);
    assert.deepEqual(pl.overlays.map((o) => o.text), ["across"]);
    assert.ok(pl.overlays[0].end <= RC.totalDur(pl) + 1e-9);
    // without dropOrphans (e.g. Claude replaced the shots) nothing is removed, only kept inside the reel
    const pl2 = plan([a, b, c], [text("on b", 2.2, 3.4)]);
    const an2 = RC.anchors(pl2);
    pl2.segments = [a, c];
    assert.equal(RC.reattach(pl2, an2), 0);
    assert.equal(pl2.overlays.length, 1);
  },

  "a text whose moment was trimmed away stays on its shot"() {
    const pl = plan([seg("c1", 0, 2), seg("c2", 0, 3)], [text("end of b", 4, 4.8)]);
    const an = RC.anchors(pl);
    pl.segments[1].end = 1.5;                       // the part of the shot under the text is gone
    RC.reattach(pl, an);
    const o = pl.overlays[0];
    assert.ok(o.start >= 2 - 1e-9 && o.end <= 3.5 + 1e-9, JSON.stringify(o));
    near(o.end - o.start, 0.8);
  },

  "filler words"() {
    for (const w of ["אה", "אממ", "Um,", "uh…", "hmm"]) assert.ok(RC.isFiller(w), w);
    for (const w of ["אהבה", "אני", "under", ""]) assert.ok(!RC.isFiller(w), w);
  },

  "silence removal cuts the pause and the filler, and keeps texts on their words"() {
    const pl = plan([seg("c1", 0.4, 6.4, { transition: "fade" }), seg("c2", 0, 2, { keep_audio: false })], [text("on איך", 4.4, 5.2)]);  // 4.4 on the reel = 4.8 in the clip
    const before = RC.totalDur(pl), an = RC.anchors(pl), first = pl.segments[0];
    const res = RC.cleanSilences(pl, clips(), null);
    assert.equal(pl.segments.length, 4);            // speech in 3 pieces + the b-roll
    assert.equal(pl.segments[0], first);            // the first piece is the same object (texts keep their anchor)
    assert.equal(res.cuts, 2);
    near(before - RC.totalDur(pl), res.removed, "reported seconds");
    // the 1.2s pause minus a breath on each side (0.96s) + the filler word (0.2s)
    assert.ok(Math.abs(res.removed - 1.16) < 0.02, String(res.removed));
    // no word was lost or cut, the filler is gone
    const words = RC.outputWords(pl, clips()).map((w) => w.word);
    assert.deepEqual(words, ["שלום", "לכולם,", "היום", "אני", "מראה", "לכם", "איך", "עורכים", "רילז"]);
    // only the last piece carries the transition of the original shot
    assert.deepEqual(pl.segments.map((s) => s.transition), ["cut", "cut", "fade", "cut"]);
    RC.reattach(pl, an);
    const tl = RC.timeline(pl), ik = RC.outputWords(pl, clips()).find((w) => w.word === "איך");
    assert.ok(Math.abs(pl.overlays[0].start - ik.start) < 0.03, "the text still appears with its word");
    assert.ok(pl.overlays[0].start >= tl[2].start - 1e-9);
  },

  "silence removal leaves alone what has nothing to cut"() {
    const pl = plan([seg("c1", 0.4, 2.05), seg("c2", 0, 2), seg("c1", 4.7, 6.4, { keep_audio: false })]);
    const res = RC.cleanSilences(pl, clips(), null);
    assert.deepEqual([res.cuts, res.removed, pl.segments.length], [0, 0, 3]);
    // one shot only
    const pl2 = plan([seg("c1", 0.4, 3.7), seg("c1", 2.3, 6.4)]);
    RC.cleanSilences(pl2, clips(), 1);
    assert.equal(pl2.segments[0].end, 3.7);
    assert.ok(pl2.segments.length > 2);
    // the pieces selected together: a list of them works like one piece each
    const pl3 = plan([seg("c1", 0.4, 3.7), seg("c1", 2.3, 6.4)]);
    RC.cleanSilences(pl3, clips(), [1]);
    assert.deepEqual(pl3, pl2);
    const pl4 = plan([seg("c1", 0.4, 3.7), seg("c1", 2.3, 6.4), seg("c1", 0.4, 3.7)]);
    const both = RC.cleanSilences(pl4, clips(), [0, 2]);
    assert.ok(both.cuts >= 2);
    assert.deepEqual(pl4.segments.filter((s) => s.start === 2.3 && s.end === 6.4).length, 1, "the piece in the middle stays whole");
    assert.equal(RC.cleanSilences(plan([seg("c1", 0.4, 3.7)]), clips(), []).cuts, 0);
  },

  "picking pieces: a click, ⌘ + click and ⇧ + click"() {
    const one = (i) => ({ kind: "seg", i });
    assert.deepEqual(RC.pickPieces(null, 2, "one"), one(2));
    assert.deepEqual(RC.pickPieces(one(4), 2, "one"), one(2));
    // ⌘ adds the piece and keeps the one the selection started from
    let sel = RC.pickPieces(one(1), 3, "toggle");
    assert.deepEqual(sel, { kind: "segs", is: [1, 3], at: 3, from: 1 });
    sel = RC.pickPieces(sel, 0, "toggle");
    assert.deepEqual(sel, { kind: "segs", is: [0, 1, 3], at: 0, from: 1 });
    // ⌘ on a selected piece takes it out; one piece left is a plain selection, none is no selection
    assert.deepEqual(RC.pickPieces(sel, 1, "toggle"), { kind: "segs", is: [0, 3], at: 1, from: 0 });
    assert.deepEqual(RC.pickPieces({ kind: "segs", is: [1, 3], at: 3, from: 1 }, 1, "toggle"), one(3));
    assert.equal(RC.pickPieces(one(2), 2, "toggle"), null);
    assert.deepEqual(RC.pickPieces(null, 2, "toggle"), one(2));
    // ⇧: every piece from the one clicked before, either way; it replaces the selection
    assert.deepEqual(RC.pickPieces(one(2), 5, "range"), { kind: "segs", is: [2, 3, 4, 5], at: 2, from: 2 });
    assert.deepEqual(RC.pickPieces(one(4), 1, "range"), { kind: "segs", is: [1, 2, 3, 4], at: 4, from: 4 });
    assert.deepEqual(RC.pickPieces({ kind: "segs", is: [0, 3], at: 3, from: 0 }, 5, "range"), { kind: "segs", is: [3, 4, 5], at: 3, from: 3 });
    assert.deepEqual(RC.pickPieces(null, 3, "range"), one(3));
    assert.deepEqual(RC.pickPieces({ kind: "ov", i: 0 }, 3, "range"), one(3));
    // ⌘ + ⇧: the range is added to what is selected
    assert.deepEqual(RC.pickPieces({ kind: "segs", is: [0, 6], at: 6, from: 0 }, 4, "add"), { kind: "segs", is: [0, 4, 5, 6], at: 6, from: 0 });
  },

  "copying the settings of one piece onto another"() {
    const src = seg("c1", 1, 3, { look: "warm", speed: 1.5, reframe: "left", zoom: "in", zoom_amount: 1.3, zoom_x: 0.3, zoom_y: 0.6,
      transition: "fade", transition_duration: 0.6, volume: 0.5, role: "hook", keep_audio: false, levels: [] });
    const all = { srcWide: true, wide: true, sound: true };
    const dst = seg("c2", 2, 4, { levels: [], zoom_amount: 1.15, zoom_x: 0.5, zoom_y: 0.5 });
    assert.deepEqual(RC.pasteSettings(src, dst, all).sort(),
      ["look", "reframe", "speed", "transition", "transition_duration", "volume", "zoom", "zoom_amount", "zoom_x", "zoom_y"]);
    for (const k of ["look", "speed", "reframe", "zoom", "zoom_amount", "zoom_x", "zoom_y", "transition", "transition_duration", "volume"]) assert.equal(dst[k], src[k], k);
    // what belongs to the piece itself stays
    assert.deepEqual([dst.clip_id, dst.start, dst.end, dst.role, dst.keep_audio], ["c2", 2, 4, "beat", true]);
    assert.deepEqual(RC.pasteSettings(src, dst, all), [], "nothing left to change");
    // the last piece has no transition after it; a picture that is not wider than 9:16 has no framing
    const last = seg("c2", 0, 2, { levels: [] });
    RC.pasteSettings(src, last, { srcWide: true, wide: false, sound: true, last: true });
    assert.deepEqual([last.transition, last.reframe, last.look], ["cut", "auto", "warm"]);
    const tall = seg("c2", 0, 2, { levels: [], reframe: "right" });
    RC.pasteSettings(seg("c1", 0, 1, { reframe: "auto" }), tall, { srcWide: false, wide: true, sound: true });
    assert.equal(tall.reframe, "right", "no framing from a vertical picture");
    // following an item only where an item is marked on the footage
    const t1 = seg("c2", 0, 2), t2 = seg("c2", 0, 2);
    RC.pasteSettings(seg("c1", 0, 1, { reframe: "track" }), t1, { srcWide: true, wide: true, item: false });
    RC.pasteSettings(seg("c1", 0, 1, { reframe: "track" }), t2, { srcWide: true, wide: true, item: true });
    assert.deepEqual([t1.reframe, t2.reframe], ["auto", "track"]);
    // the volume: only between pieces with sound and without level points
    const quiet = seg("c2", 0, 2, { levels: [] }), pts = seg("c2", 0, 2, { levels: [{ t: 0.5, v: 0.4 }, { t: 1.5, v: 1 }] });
    RC.pasteSettings(src, quiet, { sound: false });
    RC.pasteSettings(src, pts, { sound: true });
    assert.deepEqual([quiet.volume, pts.volume], [1, 1]);
    const fromPts = seg("c2", 0, 2, { levels: [] });
    RC.pasteSettings(Object.assign(clone(src), { levels: [{ t: 1.2, v: 0.3 }, { t: 2, v: 1 }] }), fromPts, { sound: true });
    assert.equal(fromPts.volume, 1);
    assert.deepEqual(fromPts.levels, []);
    // a wide piece shown whole (reframe 'fit') gets no zoom: not when it is one already, not when it becomes one
    const whole = seg("c2", 0, 2, { reframe: "fit", levels: [] });
    RC.pasteSettings(seg("c1", 0, 1, { zoom: "punch", zoom_amount: 2, look: "cool" }), whole, { srcWide: false, wide: true });
    assert.deepEqual([whole.reframe, whole.zoom, whole.look], ["fit", "none", "cool"]);
    const becomes = seg("c2", 0, 2, { zoom: "in", zoom_amount: 1.6, levels: [] });
    RC.pasteSettings(seg("c1", 0, 1, { reframe: "fit" }), becomes, { srcWide: true, wide: true });
    assert.deepEqual([becomes.reframe, becomes.zoom], ["fit", "none"]);
    // a zoom drawn with points belongs to its own footage: neither copied from it nor pasted over it; the rest still goes
    const word = [{ t: 0.5, v: 1 }, { t: 0.6, v: 1.25 }, { t: 0.9, v: 1.25 }, { t: 1.1, v: 1 }];
    const drawn = seg("c1", 0, 2, { zoom: "keys", zooms: clone(word), zoom_amount: 1.25, zoom_x: 0.3, look: "warm" });
    const other = seg("c2", 0, 2, { zoom: "punch", zoom_amount: 2, zoom_x: 0.8, zooms: [] });
    RC.pasteSettings(drawn, other, { sound: true });
    assert.deepEqual([other.zoom, other.zoom_amount, other.zoom_x, other.zooms, other.look], ["punch", 2, 0.8, [], "warm"]);
    RC.pasteSettings(seg("c2", 0, 2, { zoom: "in", zoom_amount: 2, zoom_x: 0.8, look: "cool" }), drawn, { sound: true });
    assert.deepEqual([drawn.zoom, drawn.zoom_amount, drawn.zoom_x, drawn.zooms, drawn.look], ["keys", 1.25, 0.3, word, "cool"]);
  },

  "zoom points: the line between them, and what is kept of them when the piece changes"() {
    const word = [{ t: 0.93, v: 1 }, { t: 1.05, v: 1.25 }, { t: 1.5, v: 1.25 }, { t: 1.7, v: 1 }];
    const z = (t) => RC.zoomOnCurve(word, t);
    assert.deepEqual([0.4, 0.93, 1.05, 1.3, 1.5, 1.7, 3].map(z), [1, 1, 1.25, 1.25, 1.25, 1, 1]);
    near(z(0.99), Math.sqrt(1.25), "halfway in time is halfway in size");
    near(z(1.6), Math.sqrt(1.25));
    // trimmed into the word: a point on the new edge, and what is seen inside the piece stays the same
    const s = seg("c1", 1.2, 1.6, { zoom: "keys", zooms: clone(word), zoom_amount: 1.25 });
    RC.tidyZooms(s);
    assert.deepEqual(s.zooms, [{ t: 1.2, v: 1.25 }, { t: 1.5, v: 1.25 }, { t: 1.6, v: 1.118 }]);
    assert.deepEqual([s.zoom, s.zoom_amount], ["keys", 1.25]);
    // out of order, on top of each other, out of range and too many
    const messy = seg("c1", 1, 4, { zoom: "keys", zooms: [{ t: 3, v: 9 }, { t: 2, v: 0.2 }, { t: 2.005, v: 2 }, { t: 9, v: 1.5 }] });
    RC.tidyZooms(messy);
    assert.deepEqual(messy.zooms, [{ t: 2, v: 1 }, { t: 3, v: 3 }, { t: 4, v: 2.673 }]);
    assert.equal(messy.zoom_amount, 3);
    const many = seg("c1", 0, 6, { zoom: "keys", zooms: Array.from({ length: 100 }, (_, k) => ({ t: k * 0.05, v: 1.1 })) });
    RC.tidyZooms(many);
    assert.equal(many.zooms.length, RC.MAX_ZOOM_POINTS);
    // points that never zoom in are no zoom, and so are points left outside a piece that was cut before them
    const flat = seg("c1", 0, 2, { zoom: "keys", zooms: [{ t: 0.5, v: 1 }, { t: 1.5, v: 1 }] });
    const before = seg("c1", 0.4, 0.9, { zoom: "keys", zooms: clone(word) });
    [flat, before].forEach((x) => { RC.tidyZooms(x); assert.deepEqual([x.zoom, x.zooms], ["none", []]); });
    // and a zoom that is not drawn with points has none
    const punch = seg("c1", 0, 2, { zoom: "punch", zoom_amount: 1.4, zooms: clone(word) });
    RC.tidyZooms(punch);
    assert.deepEqual([punch.zoom, punch.zoom_amount, punch.zooms], ["punch", 1.4, []]);
  },

  "beats of a looped track"() {
    const music = { duration: 2, beats: [0.25, 0.75, 1.25, 1.75] };
    assert.deepEqual(RC.loopBeats(music, 3), [0.25, 0.75, 1.25, 1.75, 2.25, 2.75, 3.25, 3.75]);
    assert.deepEqual(RC.loopBeats({ duration: 2, beats: [] }, 3), []);
    assert.deepEqual(RC.loopBeats(null, 3), []);
    assert.equal(RC.nearest([0, 1, 2], 1.4), 1);
    assert.equal(RC.nearest([0, 1, 2], 9), 2);
    assert.ok(Number.isNaN(RC.nearest([], 1)));
  },

  "a song that starts later: its beats, the second that is heard, its level line"() {
    const music = { duration: 2, beats: [0.25, 0.75, 1.25, 1.75] };
    assert.deepEqual(RC.loopBeats(music, 2, 0.5), [0.25, 0.75, 1.25, 1.75, 2.25, 2.75]);   // every beat half a second earlier in the reel
    assert.deepEqual(RC.loopBeats(music, 1, 4.6), [0.15, 0.65, 1.15, 1.65]);                // the start wraps around the song's length
    near(RC.musicAt({ music_start: 1.5 }, 0.2, 2), 1.7);
    near(RC.musicAt({ music_start: 1.5 }, 0.8, 2), 0.3);                                    // past its end: on from its beginning
    near(RC.musicAt({}, 5, 2), 1);
    const pl = { music_levels: [{ t: 1, v: 1 }, { t: 2, v: 0.2 }] };
    near(RC.musicLevelAt(pl, 0), 1); near(RC.musicLevelAt(pl, 1.5), 0.6); near(RC.musicLevelAt(pl, 9), 0.2);
    near(RC.musicLevelAt({ music_levels: [] }, 3), 1);
  },

  "the music's level points stay under the picture they were drawn on"() {
    // shot A is 0-2 of the reel, shot B 2-5. The music goes down under B, and back up at the very end
    const a = seg("c1", 0, 2), b = seg("c2", 1, 4);
    const pl = Object.assign(plan([a, b]), { music_start: 3, music_levels: [{ t: 1.8, v: 1 }, { t: 2.2, v: 0.3 }, { t: 4.5, v: 0.3 }, { t: 5, v: 1 }] });
    const an = RC.anchors(pl);
    a.end = 1.5;                                               // A loses its last half second
    RC.reattach(pl, an);
    assert.deepEqual(pl.music_levels.map((q) => [q.t, q.v]), [[1.5, 1], [1.7, 0.3], [4, 0.3], [4.5, 1]]);
    assert.equal(pl.music_start, 3);                           // the song itself does not move
    const an2 = RC.anchors(pl);
    pl.segments = [b, a];                                      // the shots change places: the quiet stretch goes with B
    RC.reattach(pl, an2);
    assert.deepEqual(pl.music_levels.map((q) => [q.t, q.v]), [[0, 1], [0.2, 0.3], [2.5, 0.3], [4.5, 1]]);
    // a reel that got shorter keeps what was heard until its new end
    const cut = RC.tidyMusic({ music_start: -3, music_levels: [{ t: 0, v: 1 }, { t: 4, v: 0 }] }, 2);
    assert.deepEqual([cut.music_start, cut.music_levels], [0, [{ t: 0, v: 1 }, { t: 2, v: 0.5 }]]);
  },

  "effects and voice-over stay on the picture they start over"() {
    // shot A is 0-2 of the reel, shot B 2-5. A whoosh on the cut into B, a ding inside A, a voice-over across both
    const a = seg("c1", 0, 2), b = seg("c2", 1, 4);
    const snd = (file, at, end, extra) => Object.assign({ file, kind: "effect", at, start: 0, end, volume: 1, fade: 0 }, extra);
    const whoosh = snd("whoosh.m4a", 2, 0.6), ding = snd("ding.m4a", 0.5, 0.4), voice = snd("voice.m4a", 1, 3.5, { kind: "voice" });
    const pl = Object.assign(plan([a, b]), { sounds: [whoosh, ding, voice] });
    const an = RC.anchors(pl);
    a.start = 0.3;                                             // A loses its first 0.3 seconds
    RC.reattach(pl, an);
    assert.deepEqual(pl.sounds.map((x) => x.at), [1.7, 0.2, 0.7]);
    const an2 = RC.anchors(pl);
    pl.segments = [b, a];                                      // the shots change places: the whoosh goes with B's first frame
    RC.reattach(pl, an2);
    assert.deepEqual([whoosh.at, ding.at], [0, 3.2]);
    assert.equal(voice.at, 3.7);                               // the voice starts over A, and stops with the reel
    near(RC.soundDur(voice), 1, "what is left of the voice");
    // deleting A takes the ding with it (it lived on A); the voice, which ran on over B, is not anybody's
    const an3 = RC.anchors(pl);
    pl.segments = [b];
    RC.reattach(pl, an3, { dropOrphans: true });
    assert.deepEqual(pl.sounds.map((x) => x.file), ["whoosh.m4a"]);
    assert.equal(an3.goneSounds, 2);                           // the ding with its piece, the voice because the reel ends before it starts
    // how loud a sound is along the way, and its values put right
    const fade = RC.tidySound({ file: "v.m4a", at: -1, start: NaN, end: 99, volume: 5, fade: 9 }, 4);
    assert.deepEqual([fade.at, fade.start, fade.end, fade.volume, fade.fade], [0, 0, 4, 2, 3]);
    assert.deepEqual([0, 1, 2, 3, 4].map((t) => RC.soundLevelAt(fade, t)), [0, 1, 2, 1, 0]);   // a fade is never longer than half the sound
    assert.equal(RC.fitSound(fade, 2.5), true);
    assert.equal(fade.end, 2.5);
    assert.equal(RC.fitSound({ at: 2.45, start: 0, end: 1 }, 2.5), false);
  },

  "cuts move to the beat, but never into a word"() {
    const beats = RC.loopBeats({ duration: 8, beats: Array.from({ length: 16 }, (_, k) => 0.25 + k * 0.5) }, 8);
    // cut 1 at 2.1 (silent b-roll): moves to 2.25. cut 2 after speech that ends at 2.0 in the clip:
    // moving the out-point later would let "אה" (2.1) in, so it stays.
    const pl = plan([seg("c2", 0, 2.1, { keep_audio: false }), seg("c1", 0.4, 2.05), seg("c2", 2, 4, { keep_audio: false })]);
    const res = RC.snapToBeats(pl, clips(), beats);
    assert.deepEqual([res.moved, res.skipped], [1, 1]);
    assert.equal(pl.segments[0].end, 2.25);
    assert.equal(pl.segments[1].end, 2.05);
    // a cut that is already on a beat is neither moved nor counted
    const pl2 = plan([seg("c2", 0, 2.25, { keep_audio: false }), seg("c2", 3, 5, { keep_audio: false })]);
    assert.deepEqual(RC.snapToBeats(pl2, clips(), beats), { moved: 0, skipped: 0 });
    // with a transition, the middle of the transition is what lands on the beat
    const pl3 = plan([seg("c2", 0, 2.4, { keep_audio: false, transition: "fade" }), seg("c2", 3, 5.5, { keep_audio: false })]);
    RC.snapToBeats(pl3, clips(), beats);
    const tl = RC.timeline(pl3);
    near((tl[1].start + RC.transAt(pl3, 0) / 2 - 0.25) % 0.5, 0, "middle of the fade on a beat");
    // speed: the out-point moves by the shift times the speed
    const pl4 = plan([seg("c2", 0, 4.2, { keep_audio: false, speed: 2 }), seg("c2", 3, 5, { keep_audio: false })]);
    RC.snapToBeats(pl4, clips(), beats);
    assert.equal(pl4.segments[0].end, 4.5);
  },
};

let failed = 0;
for (const [name, fn] of Object.entries(tests)) {
  try { fn(); console.log("ok   " + name); }
  catch (e) { failed++; console.log("FAIL " + name + "\n     " + String(e.message).split("\n").join("\n     ")); }
}
console.log(failed ? `${failed} failed` : `all ${Object.keys(tests).length} passed`);
process.exit(failed ? 1 : 0);
