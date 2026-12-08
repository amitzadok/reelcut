/* Tests of the arithmetic of the live view (reelcut/web/static/live.js). Run: node tests/js/live.test.js
   (pytest runs this file too, see tests/test_js.py). The drawing itself needs a browser and is
   covered by tests/e2e/e2e.js. */
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const stat = path.join(__dirname, "..", "..", "reelcut", "web", "static");
const RC = require(path.join(stat, "timing.js"));
const L = require(path.join(stat, "live.js")).math;

const near = (a, b, msg, eps = 1e-6) => assert.ok(Math.abs(a - b) < eps, `${msg || ""} expected ${b}, got ${a}`);
const seg = (clip_id, start, end, extra) => Object.assign({ clip_id, start, end, role: "beat", reframe: "auto", keep_audio: true,
  speed: 1, reason: "", transition: "cut", transition_duration: 0.4, zoom: "none", look: "none", volume: 1 }, extra);
const plan = (segments, extra) => Object.assign({ segments, overlays: [], cover_time: 0, captions: true }, extra);

const tests = {
  "one piece on screen, two during a transition"() {
    const pl = plan([seg("c1", 0, 2, { transition: "fade" }), seg("c2", 0, 2), seg("c1", 4, 5)]), tl = RC.timeline(pl);
    assert.deepEqual(L.layout(pl, tl, 0), { a: 0, b: -1, p: 0 });
    assert.deepEqual(L.layout(pl, tl, 1.59), { a: 0, b: -1, p: 0 });
    const mid = L.layout(pl, tl, 1.8);                 // the fade runs from 1.6 to 2.0
    assert.deepEqual([mid.a, mid.b], [0, 1]); near(mid.p, 0.5);
    assert.deepEqual(L.layout(pl, tl, 2.0), { a: 1, b: -1, p: 0 });
    assert.deepEqual(L.layout(pl, tl, 3.6), { a: 2, b: -1, p: 0 });   // a plain cut: never two pieces
    assert.deepEqual(L.layout(pl, tl, 99), { a: 2, b: -1, p: 0 });
  },

  "the window follows its points and stands still outside them"() {
    const pts = [[1, 0.1], [2, 0.3], [4, 0.2]];
    near(L.along(pts, 0), 0.1); near(L.along(pts, 1.5), 0.2); near(L.along(pts, 3), 0.25); near(L.along(pts, 9), 0.2);
    near(L.along([[1, 0.4]], 5), 0.4);
  },

  "zoom: a punch-in is steady, in and out move through the piece, as far as the piece says"() {
    const z = (zoom, amount) => seg("c1", 0, 2, amount == null ? { zoom } : { zoom, zoom_amount: amount });
    near(L.zoomAt(z("none"), 0.5), 1); near(L.zoomAt(z("punch"), 0), 1.15); near(L.zoomAt(z("punch", 2.5), 1), 2.5);
    near(L.zoomAt(z("in", 3), 0), 1); near(L.zoomAt(z("in", 3), 1), 3); near(L.zoomAt(z("out", 3), 0), 3); near(L.zoomAt(z("out", 3), 1), 1);
    near(L.zoomAt(z("in", 3), 7), 3);
    near(L.zoomAt(z("in", 4), 0.5), 2);   // a steady pace to the eye: half-way through, half-way in
    // all the way in, the focus is in the middle of the window; not zoomed, the window is untouched
    const base = { x: 0.2, y: 0, w: 0.4, h: 1 };
    let r = L.zoomRect(base, { x: 0.4, y: 0.5 }, 2, 2);
    near(r.x + r.w / 2, 0.4); near(r.y + r.h / 2, 0.5); near(r.w, 0.2); near(r.h, 0.5);
    assert.deepEqual(L.zoomRect(base, { x: 0.3, y: 0.2 }, 2, 1), base);
    r = L.zoomRect(base, { x: 0.3, y: 0.8 }, 2, 2);
    near(r.x + r.w / 2, 0.3); near(r.y + r.h / 2, 0.75);   // as far down as the window can go
    r = L.zoomRect(base, { x: -5, y: -5 }, 3, 3);
    near(r.x, 0.2); near(r.y, 0);                          // a focus outside the window: its corner, never beyond
    // the point chosen in the 9:16 window, or the followed item when there is one
    let f = L.zoomFocus({ zoom_x: 0.25, zoom_y: 1 }, base, null);
    near(f.x, 0.3); near(f.y, 1);
    f = L.zoomFocus({}, base, null);
    near(f.x, 0.4); near(f.y, 0.5);
    assert.deepEqual(L.zoomFocus({ zoom_x: 0.25, zoom_y: 1 }, base, { x: 0.7, y: 0.1 }), { x: 0.7, y: 0.1 });
    // how far the footage is stretched: an upright 4K clip stays sharp at twice as close, a horizontal HD clip does not
    near(L.stretch(2160, L.cropWindow(2160, 3840, "center"), 2), 1);
    near(L.stretch(1080, L.cropWindow(1080, 1920, "center"), 1.5), 1.5);
    assert.ok(Math.abs(L.stretch(1920, L.cropWindow(1920, 1080, "center"), 2) - 3.56) < 0.02);
  },

  "the reel fades at its ends only when asked to"() {
    const pl = plan([seg("c1", 0, 10)]);
    assert.deepEqual(L.fades(pl, 10, 0), { picture: 1, sound: 1 });
    pl.fade_in = true; pl.fade_out = true;
    assert.deepEqual(L.fades(pl, 10, 0), { picture: 0, sound: 0 });
    near(L.fades(pl, 10, 0.25).picture, 0.5); near(L.fades(pl, 10, 0.2).sound, 0.5);
    assert.deepEqual(L.fades(pl, 10, 5), { picture: 1, sound: 1 });
    near(L.fades(pl, 10, 9.65).picture, 0.5); near(L.fades(pl, 10, 9.6).sound, 0.5);
    assert.deepEqual(L.fades(pl, 10, 10), { picture: 0, sound: 0 });
  },

  "the music goes down under speech and stays up in silence"() {
    near(L.duck(0), 1); near(L.duck(0.03), 1);
    assert.ok(L.duck(0.06) < L.duck(0.04) && L.duck(0.3) < L.duck(0.06));
    // ratio 8: sound 20 dB over the threshold leaves the music 17.5 dB lower
    near(20 * Math.log10(L.duck(0.3)), -17.5, "", 1e-3);
  },

  "texts come in the way the subtitle file says"() {
    assert.deepEqual(L.pose("none", 0, 0), { opacity: 1, scale: 1, dy: 0 });
    near(L.pose("fade", 0.075, 2).opacity, 0.5); near(L.pose("fade", 1, 0.075).opacity, 0.5); near(L.pose("fade", 1, 1).opacity, 1);
    const pop = L.pose("pop", 0.09, 2);
    near(pop.scale, 0.85); near(pop.opacity, 1); near(L.pose("pop", 0.5, 2).scale, 1); near(L.pose("pop", 0, 2).scale, 0.7);
    near(L.pose("slide", 0, 2).dy, 70); near(L.pose("slide", 0.11, 2).dy, 35); near(L.pose("slide", 1, 2).dy, 0);
    near(L.pose(undefined, 1, 1).opacity, 1);
  },

  "neighbours from one clip get a video element each"() {
    assert.deepEqual(L.slots(plan([seg("c1", 0, 1), seg("c1", 3, 4), seg("c1", 6, 7), seg("c2", 0, 1), seg("c1", 0, 1)])), [0, 1, 0, 0, 0]);
    assert.deepEqual(L.slots(plan([])), []);
  },

  "layers that are on screen together, or right after one another, get a video element each"() {
    const lay = (at, start, end, clip_id) => ({ kind: "clip", clip_id: clip_id || "c2", start, end, at, speed: 1 });
    const pl = plan([seg("c1", 0, 9)], { layers: [lay(0, 0, 2), lay(2, 3, 4), lay(1, 0, 3), lay(6, 0, 1), { kind: "image", image: "a.png", start: 0, end: 9, at: 0 }, lay(0, 0, 2, "c1")] });
    // sorted by time: 0-2 gets the first, 1-4 the second, 2-3 a third (both are busy), 6-7 the first again
    assert.deepEqual(L.layerSlots(pl), [0, 2, 1, 0, , 0]);
    assert.deepEqual(L.layerSlots(plan([seg("c1", 0, 1)])), []);
  },

  "a layer is on screen for whole frames, and fades at both ends when asked to"() {
    const lay = { kind: "clip", clip_id: "c2", start: 1, end: 3, at: 0.51, speed: 1, fade: 0.5 };
    assert.deepEqual(L.layerSpan(lay, 10), { start: 15 / 30, end: 75 / 30 });          // 0.51s is frame 15
    assert.deepEqual(L.layerSpan(lay, 1), { start: 0.5, end: 1 });                       // the reel ends first
    assert.equal(L.layerSpan(lay, 0.5), null);
    near(L.layerAlpha(lay, 0), 0); near(L.layerAlpha(lay, 0.25), 0.5); near(L.layerAlpha(lay, 1), 1); near(L.layerAlpha(lay, 1.9), 0.2); near(L.layerAlpha(lay, 2.5), 0);
    near(L.layerAlpha(lay, 0.4, 0.5), 0.4);                                              // cut short by the end of the reel: the fades meet in the middle
    near(L.layerAlpha({ ...lay, fade: 0 }, 0), 1); near(L.layerAlpha({ ...lay, fade: 0 }, 1.99), 1);
    // footage in a window keeps the frame's shape; an image, and footage shown whole, keep their own
    assert.deepEqual(L.boxOf({ kind: "clip", size: 0.5, x: 0.5, y: 0.5 }, { w: 1280, h: 720 }), { x: 270, y: 480, w: 540, h: 960 });
    assert.deepEqual(L.boxOf({ kind: "clip", reframe: "fit", size: 1, x: 0.5, y: 0.5 }, { w: 1280, h: 720 }), { x: 0, y: 656, w: 1080, h: 608 });
    assert.deepEqual(L.boxOf({ kind: "image", size: 0.25, x: 1, y: 0 }, { w: 300, h: 300 }), { x: 810, y: 0, w: 270, h: 270 });   // kept inside the frame
    const s = L.layerSeg({ kind: "clip", clip_id: "c2", start: 1, end: 3, speed: 2, reframe: "fit", zoom: "punch", look: "bw" });
    assert.deepEqual([s.clip_id, s.start, s.end, s.speed, s.reframe, s.zoom, s.look], ["c2", 1, 3, 2, "center", "none", "bw"]);
  },
};

let failed = 0;
for (const [name, fn] of Object.entries(tests)) {
  try { fn(); console.log("ok   " + name); }
  catch (e) { failed++; console.log("FAIL " + name + "\n     " + String(e.message).split("\n").join("\n     ")); }
}
console.log(failed ? `${failed} failed` : `all ${Object.keys(tests).length} passed`);
process.exit(failed ? 1 : 0);
