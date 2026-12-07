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

  "zoom: a punch-in is steady, in and out move through the piece"() {
    near(L.zoomAt("none", 0.5), 1); near(L.zoomAt("punch", 0), 1.15); near(L.zoomAt("punch", 1), 1.15);
    near(L.zoomAt("in", 0), 1); near(L.zoomAt("in", 1), 1.12); near(L.zoomAt("out", 0), 1.12); near(L.zoomAt("out", 1), 1);
    near(L.zoomAt("in", 7), 1.12);
    // zooming keeps the middle of the window where it was
    const r = L.zoomed({ x: 0.2, y: 0, w: 0.4, h: 1 }, 2);
    near(r.x + r.w / 2, 0.4); near(r.y + r.h / 2, 0.5); near(r.w, 0.2); near(r.h, 0.5);
    assert.deepEqual(L.zoomed({ x: 0.2, y: 0, w: 0.4, h: 1 }, 1), { x: 0.2, y: 0, w: 0.4, h: 1 });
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
};

let failed = 0;
for (const [name, fn] of Object.entries(tests)) {
  try { fn(); console.log("ok   " + name); }
  catch (e) { failed++; console.log("FAIL " + name + "\n     " + String(e.message).split("\n").join("\n     ")); }
}
console.log(failed ? `${failed} failed` : `all ${Object.keys(tests).length} passed`);
process.exit(failed ? 1 : 0);
