"""The editor in the browser must agree with the renderer about time.

reelcut/web/static/timing.js repeats the arithmetic of plan.py and captions.py (where every shot
starts, how long the reel is, when every spoken word is on screen). If the two drift apart, the
timeline shows one thing and the video another, so both are run on the same plans and compared.
"""
import json
import random
import subprocess

import pytest

from typing import get_args

from reelcut.captions import caption_events, clean_style, output_words, text_box, text_look
from reelcut.plan import EditPlan, Layer, Segment, Transition
from reelcut.render import BACK_H, BACK_W, BLUR, FPS, LOOK_ORDER, corner_mask, crop_window, fit_height, layer_frames, shows_whole, zoom_rect

from conftest import NODE, ROOT, make_index, needs_ffmpeg, needs_node, seg

TIMING = ROOT / "reelcut" / "web" / "static" / "timing.js"
LIVE = ROOT / "reelcut" / "web" / "static" / "live.js"
PROBES = [-0.2, 0.0, 0.13, 0.5, 0.77, 1.0, 1.3]   # moments of a shot (0 = its in-point, 1 = its out-point) where levels are compared
SOUND_LEN = {"a.m4a": 2.5, "b.m4a": 0}             # how long the project's sound files are (0: not known)
SOUND_PROBES = [0, 0.05, 0.3, 1.1, 2.7]            # seconds into a sound where its level is compared
SCRIPT = """
const RC = require(process.argv[1]), PROBES = %s, SOUND_LEN = %s, SOUND_PROBES = %s;
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(cases.map(({ plan, clips, styles }) => ({
  timeline: RC.timeline(plan).map((x) => [x.start, x.dur]),
  transitions: plan.segments.map((_, i) => RC.transAt(plan, i)),
  total: RC.totalDur(plan),
  words: RC.outputWords(plan, clips),
  captions: styles.map((st) => RC.captionEvents(plan, clips, st)),
  texts: plan.overlays.map((o) => [RC.textLook(o, "#12AB34"), RC.textBox(o)]),
  music: (() => { const p = JSON.parse(JSON.stringify(plan)); RC.tidyMusic(p, RC.totalDur(p));
    return [p.music_start, p.music_levels, [0, 0.4, 1.7, 3.3, 8, 30].map((t) => [RC.musicLevelAt(p, t), RC.musicAt(p, t, 7.3)])]; })(),
  sounds: (() => { const total = RC.totalDur(plan);
    return (plan.sounds || []).map((x) => { const s = RC.tidySound({ ...x }, SOUND_LEN[x.file]), ok = RC.fitSound(s, total);
      return [ok, s.at, s.start, s.end, s.volume, s.fade, SOUND_PROBES.map((t) => RC.soundLevelAt(s, t))]; }); })(),
  levels: plan.segments.map((s) => { const tidy = { ...s, levels: RC.tidyLevels(s) }; return [tidy.levels, PROBES.map((u) => RC.levelAt(tidy, s.start + u * (s.end - s.start)))]; }),
}))));
""" % (json.dumps(PROBES), json.dumps(SOUND_LEN), json.dumps(SOUND_PROBES))
# subtitle styles that lay the same words out differently: lines of one word and of many, big and small
# letters, at the bottom, at the top and in the middle of the frame
STYLES = [{}, {"max_words": 1, "size": 112, "punct": True, "lead": 0.12, "position": "top", "box": True},
          {"max_words": 5, "size": 61, "lead": 0, "position": "center"}]
TEXTS = ["עקבו", "כך עורכים רילז ב-30 שניות", "שורה ראשונה\nושורה שנייה ארוכה יותר מהראשונה", "Follow for more tips like this one, every single week"]
TRANSITIONS = ["cut", "cut", "cut", "fade", "dissolve", "slideleft", "zoomin"]


def random_plan(rng: random.Random, index: dict) -> EditPlan:
    segs = []
    for _ in range(rng.randint(1, 8)):
        cid = rng.choice(["c1", "c1", "c2"])
        dur = index["clips"][cid]["duration"]
        start = round(rng.uniform(0, dur - 0.5), 2)
        end = round(min(dur, start + rng.uniform(0.15, 4.0)), 2)
        # level points as the editor leaves them, and as a careless revision might: out of order, outside the shot
        levels = [{"t": round(rng.uniform(start - 1, end + 1), 2), "v": round(rng.uniform(-0.2, 2.3), 2)}
                  for _ in range(rng.choice([0, 0, 1, 2, 4, 7]))]
        segs.append(seg(cid, start, end, keep_audio=rng.random() < 0.8, speed=rng.choice([0.5, 0.75, 1, 1, 1, 1.25, 1.5, 2]),
                        transition=rng.choice(TRANSITIONS), transition_duration=round(rng.uniform(0.05, 1.8), 2),
                        volume=round(rng.uniform(0, 2), 2), levels=levels))
    texts = []
    for _ in range(rng.choice([0, 1, 2, 3])):
        at = round(rng.uniform(0, 8), 2)
        texts.append({"text": rng.choice(TEXTS), "start": at, "end": round(at + rng.uniform(0.4, 4), 2),
                      "position": rng.choice(["top", "center", "bottom"]), "style": rng.choice(["hook", "label", "cta"])})
        if rng.random() < 0.5:   # a text the creator placed and styled by hand
            texts[-1].update(x=round(rng.uniform(0.02, 0.98), 3), y=round(rng.uniform(0.02, 0.98), 3))
            texts[-1].update(size=rng.choice([1, 0.4, 0.55, 0.73, 1.35, 2.05, 3]), color=rng.choice([None, "#101010", "#F0E000", "#7A7A7A"]),
                             box=rng.choice([None, "none", "#102030"]))
    # the music: where the song starts, and level points as the editor leaves them or as a careless revision might
    music = [{"t": round(rng.uniform(-1, 14), 2), "v": round(rng.uniform(-0.2, 2.3), 2)} for _ in range(rng.choice([0, 0, 2, 3, 6]))]
    # effects and voice-over, as the editor leaves them or as a careless revision might
    sounds = [{"file": rng.choice(list(SOUND_LEN)), "kind": rng.choice(["effect", "voice"]), "at": round(rng.uniform(-1, 12), 2),
               "start": round(rng.uniform(-0.5, 3), 2), "end": round(rng.uniform(0, 9), 2), "volume": round(rng.uniform(-0.3, 2.5), 2),
               "fade": round(rng.uniform(-0.5, 4), 2)} for _ in range(rng.choice([0, 0, 1, 3]))]
    return EditPlan.model_validate({"title": "", "concept": "", "segments": segs, "overlays": texts, "captions": True,
                                    "music_mood": None, "ig_caption": "", "hashtags": [], "cover_time": 0, "notes": "",
                                    "music_start": rng.choice([0, 0, 3.25, 11.4, -2]), "music_levels": music, "sounds": sounds})


@needs_node
def test_python_and_javascript_agree_on_timing(tmp_path):
    rng = random.Random(7)
    index = make_index(tmp_path)
    index["clips"]["c1"]["transcript"][0]["words"][2]["word"] = ""       # a word the creator hid
    clips = {cid: {"duration": c["duration"], "words": [w for line in c["transcript"] for w in line["words"]]}
             for cid, c in index["clips"].items()}
    plans = [random_plan(rng, index) for _ in range(300)]
    plans.append(EditPlan.model_validate({**plans[0].model_dump(), "segments": []}))
    styles = [clean_style(s) for s in STYLES]
    out = subprocess.run([NODE, "-e", SCRIPT, str(TIMING)], input=json.dumps(
        [{"plan": p.model_dump(), "clips": clips, "styles": styles} for p in plans]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    results = json.loads(out.stdout)
    assert len(results) == len(plans)
    spoken = shown = moved = drawn = placed = tuned = heard = 0
    for p, js in zip(plans, results):
        # an on-screen text looks the same in both, and takes the same room in the frame
        for o, (js_look, js_box) in zip(p.overlays, js["texts"]):
            assert js_look == text_look(o, "#12AB34")
            assert js_box == pytest.approx(list(text_box(o)), abs=1e-9)
            placed += o.free()
        # the music: the same points after tidying, the same level along the reel, the same second of the song
        q = p.model_copy(deep=True)
        q.tidy_music()
        js_start, js_points, js_probes = js["music"]
        assert js_start == q.music_start
        assert [v for x in js_points for v in (x["t"], x["v"])] == pytest.approx([v for x in q.music_levels for v in (x.t, x.v)], abs=1.5e-3)
        assert all(0 <= x.t <= q.duration() + 6e-4 and 0 <= x.v <= 2 for x in q.music_levels)   # a time is kept to the millisecond
        assert [a for a, _ in js_probes] == pytest.approx([q.music_level_at(t) for t in (0, 0.4, 1.7, 3.3, 8, 30)], abs=3e-3)
        assert [b for _, b in js_probes] == pytest.approx([(t + q.music_start) % 7.3 for t in (0, 0.4, 1.7, 3.3, 8, 30)], abs=1e-9)
        tuned += len(q.music_levels)
        # effects and voice-over: the same values after tidying, the same part of each left inside the reel, the same level along it
        assert len(js["sounds"]) == len(p.sounds)
        for x, (js_ok, *js_values, js_levels) in zip(p.sounds, js["sounds"]):
            x = x.model_copy()
            x.tidy(SOUND_LEN[x.file] or None)
            ok = x.fit(p.duration())
            assert js_ok == ok
            assert js_values == pytest.approx([x.at, x.start, x.end, x.volume, x.fade], abs=1.5e-3)
            assert js_levels == pytest.approx([x.level_at(t) for t in SOUND_PROBES], abs=3e-3)
            assert not ok or (0 <= x.at and x.at + x.out_duration() <= p.duration() + 6e-4 and 0 <= x.volume <= 2)
            heard += ok
        assert [v for row in js["timeline"] for v in row] == pytest.approx([v for row in p.timeline() for v in row], abs=1e-9)
        assert js["transitions"] == pytest.approx([p.transition_at(i) for i in range(len(p.segments))], abs=1e-9)
        assert js["total"] == pytest.approx(p.duration(), abs=1e-9)
        py_words = output_words(p, index)
        assert [w["word"] for w in js["words"]] == [w["word"] for w in py_words]
        assert [w["start"] for w in js["words"]] == pytest.approx([w["start"] for w in py_words], abs=1e-9)
        assert [w["end"] for w in js["words"]] == pytest.approx([w["end"] for w in py_words], abs=1e-9)
        spoken += len(py_words)
        # the subtitles of the live view are the subtitles of the video: same lines, same highlighted word, same moments
        for st, js_events in zip(styles, js["captions"]):
            py_events = caption_events(p, index, st)
            assert [(e["words"], e["hi"]) for e in js_events] == [(e["words"], e["hi"]) for e in py_events]
            assert [e["start"] for e in js_events] == pytest.approx([e["start"] for e in py_events], abs=1e-9)
            assert [e["end"] for e in js_events] == pytest.approx([e["end"] for e in py_events], abs=1e-9)
            # and a line that moves out of the way of an on-screen text moves just as far in both
            assert [e["shift"] for e in js_events] == [e["shift"] for e in py_events]
            shown += len(py_events)
            moved += sum(1 for e in py_events if e["shift"])
        # the level line of every shot: the same points after tidying, the same level at the same moments
        for s, (js_points, js_levels) in zip(p.segments, js["levels"]):
            s = s.model_copy(deep=True)
            s.tidy_levels()
            assert all(s.start <= q.t <= s.end and 0 <= q.v <= 2 for q in s.levels)
            assert [v for q in js_points for v in (q["t"], q["v"])] == pytest.approx([v for q in s.levels for v in (q.t, q.v)], abs=1.5e-3)
            assert js_levels == pytest.approx([s.level_at(s.start + u * (s.end - s.start)) for u in PROBES], abs=3e-3)
            drawn += len(s.levels)
    assert spoken > 300      # the comparison really covered words, not only empty lists
    assert shown > 900 and moved > 100 and drawn > 300 and placed > 100 and tuned > 200 and heard > 100


@needs_node
def test_editing_helpers():
    """Texts that follow their shots, silence removal, cutting on the beat (tests/js/timing.test.js)."""
    out = subprocess.run([NODE, str(ROOT / "tests" / "js" / "timing.test.js")], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr


LIVE_SCRIPT = """
const L = require(process.argv[1]).math, RC = require(process.argv[2]);
const { sizes, plans, zooms } = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify({
  looks: L.LOOKS, kinds: L.KINDS,
  zooms: zooms.map(({ seg, base, focus, us }) => {
    RC.tidyZooms(seg);   // what the editor does to the zoom points of a piece after every change
    return { kind: seg.zoom, amount: seg.zoom_amount, points: seg.zooms.map((p) => [p.t, p.v]), at: us.map((u) => {
      const b = { x: base[0], y: base[1], w: base[2], h: base[3] }, z = L.zoomAt(seg, u), t = seg.start + u * (seg.end - seg.start);
      return [z, L.zoomRect(b, L.zoomFocus(seg, b, focus && { x: focus[0], y: focus[1] }), seg.zoom_amount, z), L.zoomAt(seg, 0.37, t)];
    }) };
  }),
  windows: sizes.map(([w, h, reframe]) => L.cropWindow(w, h, reframe)),
  follows: sizes.map(([w, h, reframe]) => L.followsSubject(w, h, reframe)),
  whole: sizes.map(([w, h, reframe]) => [L.showsWhole(w, h, reframe), L.fitHeight(w, h, 1080), L.fitHeight(w, h, 540)]),
  layouts: plans.map(({ plan, times }) => { const tl = RC.timeline(plan); return times.map((t) => L.layout(plan, tl, t)); }),
  slots: plans.map(({ plan }) => L.slots(plan)),
}));
"""


@needs_node
def test_the_live_view_frames_and_cuts_like_the_renderer(tmp_path):
    """reelcut/web/static/live.js draws the edit in the browser. Where it repeats decisions of the
    renderer (the 9:16 window, which pieces are on screen at a moment), both are compared."""
    rng = random.Random(11)
    index = make_index(tmp_path)
    sizes = [(w, h, r) for w, h in [(1280, 720), (1920, 1080), (3840, 2160), (720, 1280), (1080, 1920), (1080, 1350),
                                    (1440, 1080), (1000, 1000), (608, 1080), (1081, 1920), (640, 480)]
             for r in ("auto", "center", "left", "right", "track", "fit")]
    plans = []
    for _ in range(80):
        p = random_plan(rng, index)
        plans.append({"plan": p.model_dump(), "times": [round(rng.uniform(0, p.duration()), 3) for _ in range(12)] + [0, p.duration()]})
    # zooms: how far in, and on what part of the window, at moments along the shot
    zooms = []
    for _ in range(300):
        base = [round(rng.uniform(0, 0.6), 4), round(rng.uniform(0, 0.3), 4), round(rng.uniform(0.2, 0.4), 4), round(rng.uniform(0.4, 0.7), 4)]
        kind = rng.choice(["none", "punch", "in", "out", "keys", "keys"])
        # zoom points as they can arrive: out of order, too close together, outside the shot, closer than a zoom gets
        points = [{"t": round(rng.uniform(0.2, 3.2), rng.choice([2, 3])), "v": round(rng.choice([1, 1, rng.uniform(0.6, 3.4), rng.uniform(1, 2)]), 3)}
                  for _ in range(rng.choice([0, 1, 2, 4, 7, 30]))] if kind == "keys" or rng.random() < 0.1 else []
        zooms.append({
            "seg": seg("c1", 1, 3, zoom=kind, zoom_amount=round(rng.uniform(1.05, 3.0), 3), zooms=points,
                       zoom_x=round(rng.choice([0, 1, 0.5, rng.random(), rng.random()]), 4), zoom_y=round(rng.choice([0, 1, 0.5, rng.random()]), 4)),
            "base": base, "us": [0, 1] + [round(rng.random(), 3) for _ in range(4)],
            # an item that is followed can be anywhere in the picture, also outside the 9:16 window
            "focus": rng.choice([None, [round(rng.uniform(-0.1, 1.1), 4), round(rng.uniform(-0.1, 1.1), 4)]]),
        })
    out = subprocess.run([NODE, "-e", LIVE_SCRIPT, str(LIVE), str(TIMING)], input=json.dumps({"sizes": sizes, "plans": plans, "zooms": zooms}),
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    js = json.loads(out.stdout)

    # the looks are rows of the renderer's colour table, in its order; every transition of a plan can be drawn
    assert js["looks"] == list(LOOK_ORDER)
    assert set(js["kinds"]) == set(get_args(Transition)) - {"cut"} and len(set(js["kinds"].values())) == len(js["kinds"])

    for (w, h, reframe), win, follows, whole in zip(sizes, js["windows"], js["follows"], js["whole"]):
        s = Segment.model_validate(seg("c1", 0, 1, reframe=reframe))
        # a wide picture shown whole: the same decision, the same band, in the video and in its half-size preview
        assert whole == [shows_whole(w, h, s), fit_height(w, h, 1080), fit_height(w, h, 540)], (w, h, reframe)
        py = crop_window(w, h, s)
        want = {"x": 0, "y": 0, "w": 1, "h": 1} if py is None else {"x": py["x"][0][1] / w, "y": py["y"] / h, "w": py["w"] / w, "h": py["h"] / h}
        assert win == pytest.approx(want, abs=1e-9), (w, h, reframe)
        # a window that follows a face or an item is asked from the server; the others are worked out in the browser
        moving = crop_window(w, h, s, [(0.0, 0.2), (1.0, 0.8)])
        assert follows == (moving is not None and len(moving["x"]) > 1), (w, h, reframe)

    moved = drawn = 0
    for case, got in zip(zooms, js["zooms"]):
        s = Segment.model_validate(case["seg"])
        s.tidy_zoom()
        # the zoom points are tidied the same way on both sides: the same kind of zoom is left, the same points, the same closest one
        assert (got["kind"], got["points"]) == (s.zoom, [[p.t, p.v] for p in s.zooms]), case
        assert got["amount"] == pytest.approx(s.zoom_amount, abs=1e-9)
        drawn += s.zoom == "keys"
        bx, by, bw, bh = case["base"]
        focus = case["focus"] or (bx + s.zoom_x * bw, by + s.zoom_y * bh)
        for u, (z, r, zt) in zip(case["us"], got["at"]):
            assert z == pytest.approx(s.zoom_at(u), abs=1e-9)
            # with zoom points, the second of the footage says how close; without them it changes nothing
            assert zt == pytest.approx(s.zoom_at(0.37, s.start + u * (s.end - s.start)), abs=1e-9)
            assert zt == pytest.approx(z if s.zoom == "keys" else s.zoom_at(0.37), abs=1e-9)
            want = zoom_rect((bx, by, bw, bh), focus, s.zoom_amount, s.zoom_at(u))
            assert [r["x"], r["y"], r["w"], r["h"]] == pytest.approx(list(want), abs=1e-9), case
            assert r["x"] >= bx - 1e-9 and r["y"] >= by - 1e-9 and r["x"] + r["w"] <= bx + bw + 1e-9 and r["y"] + r["h"] <= by + bh + 1e-9
            moved += r["w"] < bw - 1e-6
    assert moved > 600 and drawn > 60

    for case, layouts, slots in zip(plans, js["layouts"], js["slots"]):
        p = EditPlan.model_validate(case["plan"])
        tl = p.timeline()
        for t, lay in zip(case["times"], layouts):
            on = [i for i, (start, dur) in enumerate(tl) if start <= t < start + dur] or [len(tl) - 1]
            if lay["b"] >= 0:      # two pieces: one leaving, one coming in, part of the way through
                assert [lay["a"], lay["b"]] == on[-2:], (t, tl)
                td = tl[lay["a"]][0] + tl[lay["a"]][1] - tl[lay["b"]][0]
                assert lay["p"] == pytest.approx((t - tl[lay["b"]][0]) / td, abs=1e-6) and 0 <= lay["p"] <= 1
            else:
                assert lay["a"] == on[-1], (t, tl)
        # two pieces next to each other never share a video element, even when they come from one clip
        ids = [f"{s.clip_id}#{k}" for s, k in zip(p.segments, slots)]
        assert all(a != b for a, b in zip(ids, ids[1:]))


BLUR_SCRIPT = """
const L = require(process.argv[1]).math;
const { w, h, px, big } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const rgba = new Uint8ClampedArray(big.length / 3 * 4);
for (let k = 0; k < big.length / 3; k++) { rgba.set(big.slice(k * 3, k * 3 + 3), k * 4); rgba[k * 4 + 3] = 255; }
console.log(JSON.stringify({ blur: Array.from(L.blur5(px, w, h, 3)), back: Array.from(L.backdrop(rgba, 4)), size: [L.BACK_W, L.BACK_H] }));
"""


@needs_node
@needs_ffmpeg
def test_the_live_background_is_blurred_like_the_render(tmp_path):
    """The background of a picture shown whole is blurred by ffmpeg in the video and by live.js in the
    editor: the same convolution, the same edges, the same reduction to BACK_W x BACK_H."""
    import numpy as np

    rng = np.random.default_rng(5)
    w, h = BACK_W, BACK_H
    # a picture with sharp edges, flat parts and noise, so that every part of the kernel shows
    px = (rng.random((h, w, 3)) * 255).astype(np.uint8)
    px[10:30, 5:20] = (250, 20, 30)
    px[:, -3:] = 0
    big = np.repeat(np.repeat((rng.random((h, w, 3)) * 255).astype(np.uint8), 4, axis=0), 4, axis=1)
    big[::2, ::3] = 255 - big[::2, ::3]           # detail inside each 4 x 4, for the reduction to average

    def ffmpeg(img, vf):
        out = subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{img.shape[1]}x{img.shape[0]}", "-i", "-",
                              "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], input=img.tobytes(), capture_output=True, timeout=60)
        assert out.returncode == 0, out.stderr
        return np.frombuffer(out.stdout, np.uint8).reshape(h, w, 3).astype(int)

    js = subprocess.run([NODE, "-e", BLUR_SCRIPT, str(LIVE)], capture_output=True, text=True, timeout=60,
                        input=json.dumps({"w": w, "h": h, "px": px.flatten().tolist(), "big": big.flatten().tolist()}))
    assert js.returncode == 0, js.stderr
    got = json.loads(js.stdout)
    assert got["size"] == [BACK_W, BACK_H]
    blur = np.array(got["blur"]).reshape(h, w, 3)
    want = ffmpeg(px, f"format=gbrp,{BLUR}")
    assert np.abs(blur - want).max() <= 1, np.abs(blur - want).max()
    # the whole background: each 4 x 4 averaged (ffmpeg's area scale), blurred, darkened by a fifth
    back = np.array(got["back"]).reshape(h, w, 4)
    assert (back[:, :, 3] == 255).all()
    want = ffmpeg(big, f"format=gbrp,scale={w}:{h}:flags=area,{BLUR}") * 0.8
    assert np.abs(back[:, :, :3] - want).max() <= 2, np.abs(back[:, :, :3] - want).max()


LAYER_SCRIPT = """
const L = require(process.argv[1]).math;
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify({
  fps: L.FPS,
  layers: cases.layers.map(({ layer, pic, total, ts }) => ({
    box: L.boxOf(layer, { w: pic[0], h: pic[1] }), half: L.layerBox(layer.size, layer.x, layer.y, ...(L.boxOf(layer, { w: pic[0], h: pic[1] }) && (layer.kind === "image" || layer.reframe === "fit") ? pic : [1080, 1920]), 540, 960),
    span: L.layerSpan(layer, total), alpha: ts.map((t) => L.layerAlpha(layer, t)), seg: L.layerSeg(layer),
  })),
  masks: cases.masks.map(([w, h, corner]) => { const r = L.cornerRadius(corner, w, h), out = []; for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) out.push(L.cornerAlpha(x + 0.5, y + 0.5, w, h, r)); return out; }),
}));
"""


@needs_node
def test_layers_are_measured_alike_in_the_browser_and_in_the_renderer():
    """A layer over the picture: where its window is, when it is on screen, how solid it is and the shape
    of its corners are worked out twice (plan.py / render.py and live.js), and have to come out the same."""
    import numpy as np

    rng = random.Random(23)
    pics = [(1280, 720), (720, 1280), (1080, 1920), (1000, 1000), (300, 120), (641, 479), (4000, 3000)]
    cases = []
    for _ in range(400):
        kind = rng.choice(["clip", "clip", "image"])
        start = round(rng.uniform(0, 3), 2)
        layer = {"kind": kind, "clip_id": "c1" if kind == "clip" else "", "image": "a.png" if kind == "image" else "",
                 "start": 0.0 if kind == "image" else start, "end": round(start + rng.uniform(0.2, 5), 2), "at": round(rng.uniform(0, 9), 3),
                 "speed": 1.0 if kind == "image" else rng.choice([0.5, 0.75, 1, 1, 1.25, 1.5, 2]), "reframe": rng.choice(["auto", "center", "left", "right", "fit"]),
                 "zoom": rng.choice(["none", "punch", "in", "out"]), "zoom_amount": round(rng.uniform(1.05, 3), 2), "look": rng.choice(list(LOOK_ORDER)),
                 "size": round(rng.choice([1, 1, 0.08, rng.uniform(0.08, 1)]), 3), "x": round(rng.choice([0, 0.5, 1, rng.random()]), 3), "y": round(rng.choice([0, 0.5, 1, rng.random()]), 3),
                 "corner": round(rng.choice([0, 0.5, rng.uniform(0, 0.5)]), 3), "fade": round(rng.choice([0, 0, 1, rng.uniform(0, 1)]), 2)}
        made = Layer.model_validate(layer)
        made.tidy()
        cases.append({"layer": made.model_dump(), "pic": list(rng.choice(pics)), "total": round(rng.uniform(1, 12), 2),
                      "ts": [-0.1, 0.0] + [round(rng.uniform(0, 6), 3) for _ in range(6)]})
    masks = [(270, 152, 0.12), (432, 768, 0.08), (100, 100, 0.5), (64, 200, 0.5), (200, 64, 0.3), (50, 50, 0.01)]
    out = subprocess.run([NODE, "-e", LAYER_SCRIPT, str(LIVE)], input=json.dumps({"layers": cases, "masks": masks}), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    js = json.loads(out.stdout)
    assert js["fps"] == FPS
    windows = clipped = faded = 0
    for case, got in zip(cases, js["layers"]):
        layer, (pw, ph) = Layer.model_validate(case["layer"]), case["pic"]
        left, top, w, h = layer.box(pw, ph)
        assert got["box"] == {"x": left, "y": top, "w": w, "h": h}, case
        assert [got["half"][k] for k in "xywh"] == list(layer.box(pw, ph, 540, 960)), case      # the quick preview is half the size
        assert w % 2 == 0 and h % 2 == 0 and 0 <= left <= 1080 - w and 0 <= top <= 1920 - h
        windows += w < 1080
        total_frames = int(case["total"] * FPS + 0.5)
        f0, n = layer_frames(layer, total_frames)
        assert got["span"] == (None if n < 1 else pytest.approx({"start": f0 / FPS, "end": (f0 + n) / FPS})), case
        clipped += 0 < n < int(layer.out_duration() * FPS + 0.5)
        assert got["alpha"] == pytest.approx([layer.alpha_at(t) for t in case["ts"]], abs=1e-9), case
        faded += any(0 < a < 1 for a in got["alpha"])
        s = layer.as_segment()
        assert [got["seg"][k] for k in ("clip_id", "start", "end", "speed", "reframe", "zoom", "zoom_amount", "zoom_x", "zoom_y", "look")] == \
            [s.clip_id, s.start, s.end, s.speed, s.reframe, s.zoom, s.zoom_amount, s.zoom_x, s.zoom_y, s.look], case
    assert windows > 150 and clipped > 20 and faded > 80
    # the rounded corners: the renderer's mask and the shader's edge are the same shape, to within the softness of the edge
    for (w, h, corner), got in zip(masks, js["masks"]):
        want = corner_mask(w, h, corner).astype(float) / 255
        diff = np.abs(np.array(got).reshape(h, w) - want)
        assert diff.max() < 0.35 and diff.mean() < 0.01, (w, h, corner, diff.max(), diff.mean())   # a radius one pixel off would be a whole level apart
        assert want[h // 2, w // 2] == 1 and want[0, 0] < 1


@needs_node
def test_live_view_helpers():
    """Zoom, fades, text animation and the lowering of the music (tests/js/live.test.js)."""
    out = subprocess.run([NODE, str(ROOT / "tests" / "js" / "live.test.js")], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr


FOLLOW = """
const RC = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(cases.map(({ plan, op }) => {
  const an = RC.anchors(plan), segs = plan.segments;
  if (op.op === "set") Object.assign(segs[op.i], op.set);
  else if (op.op === "delete") plan.segments = segs.filter((_, k) => !op.i.includes(k));
  else if (op.op === "move") { const [s] = segs.splice(op.i, 1); segs.splice(op.to, 0, s); }
  else if (op.op === "insert") segs.splice(op.to, 0, op.seg);
  else if (op.op === "split") { const a = segs[op.i], b = { ...a }; a.end = op.at; b.start = op.at; a.transition = "cut"; segs.splice(op.i + 1, 0, b); }
  RC.reattach(plan, an, { dropOrphans: op.op === "delete" });
  return { texts: plan.overlays.map((o) => [o.tag, o.start, o.end]), layers: plan.layers.map((L) => [L.tag, L.at, L.start, L.end]),
    sounds: plan.sounds.map((x) => [x.tag, x.at, x.start, x.end]), music: plan.music_levels.map((p) => [p.t, p.v]), cover: plan.cover_time };
})));
"""


@needs_node
def test_what_claude_changes_follows_its_picture_as_in_the_editor(tmp_path):
    """When Claude trims, moves, adds, splits or removes segments (edits.py), the texts, layers, sounds, music
    points and cover frame land where the editor in the browser (timing.js: anchors, reattach) puts them after
    the same change made by hand: 400 random edits, each changed once in both."""
    from reelcut.director import sanitize
    from reelcut.edits import anchors, reattach

    rng = random.Random(11)
    index = make_index(tmp_path)
    cases = []
    while len(cases) < 400:
        plan = random_plan(rng, index)
        total = plan.duration()
        for _ in range(rng.choice([0, 1, 2, 3])):
            at = round(rng.uniform(0, total), 2)
            plan.layers.append(Layer(kind="clip", clip_id="c2", start=round(rng.uniform(0, 3), 2), end=round(rng.uniform(3.2, 6), 2),
                                     at=at, speed=rng.choice([1, 1, 0.5, 2])))
        if rng.random() < 0.3:
            plan.layers.append(Layer(kind="image", image="logo.png", at=0, end=600))    # a logo over the whole reel
        plan.cover_time = round(rng.uniform(0, total), 2)
        plan = sanitize(plan, index, snap=False, images=["logo.png"], sounds={k: v or 4.0 for k, v in SOUND_LEN.items()})   # as the editor holds it
        n = len(plan.segments)
        i = rng.randrange(n)
        s = plan.segments[i]
        dur = index["clips"][s.clip_id]["duration"]
        kind = rng.choice(["set", "set", "delete", "move", "insert", "split"])
        if kind == "set":       # a trim at either end, another speed, another transition
            start = round(rng.uniform(0, dur - 0.5), 2) if rng.random() < 0.6 else s.start
            end = round(min(dur, max(start + 0.15, s.end + rng.uniform(-1.5, 1.5))), 2)
            op = {"op": "set", "i": i, "set": {"start": start, "end": end, "speed": rng.choice([s.speed, 0.5, 1, 2]),
                                               "transition": rng.choice(TRANSITIONS)}}
        elif kind == "delete":
            if n < 2:
                continue
            op = {"op": "delete", "i": sorted(rng.sample(range(n), rng.randint(1, min(2, n - 1))))}
        elif kind == "move":
            op = {"op": "move", "i": i, "to": rng.randrange(n)}
        elif kind == "insert":
            op = {"op": "insert", "to": rng.randint(0, n), "seg": seg("c2", 0.5, round(rng.uniform(1.0, 4.0), 2), keep_audio=False,
                                                                     transition=rng.choice(TRANSITIONS))}
        else:
            if s.end - s.start < 0.4:
                continue
            op = {"op": "split", "i": i, "at": round(rng.uniform(s.start + 0.15, s.end - 0.15), 2)}
        cases.append((plan, op))

    def tagged(plan: EditPlan) -> dict:
        d = plan.model_dump()
        for group in ("overlays", "layers", "sounds"):
            for k, item in enumerate(d[group]):
                item["tag"] = k
        return d

    out = subprocess.run([NODE, "-e", FOLLOW, str(TIMING)], input=json.dumps([{"plan": tagged(p), "op": op} for p, op in cases]),
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    results = json.loads(out.stdout)
    assert len(results) == len(cases)
    moved = dropped = 0
    for (plan, op), js in zip(cases, results):
        tag = {id(x): k for group in (plan.overlays, plan.layers, plan.sounds) for k, x in enumerate(group)}
        before = ([(o.start, o.end) for o in plan.overlays], [x.at for x in plan.layers], [x.at for x in plan.sounds])
        an, segs = anchors(plan), plan.segments
        if op["op"] == "set":
            for f, v in op["set"].items():
                setattr(segs[op["i"]], f, v)
        elif op["op"] == "delete":
            plan.segments = [s for k, s in enumerate(segs) if k not in op["i"]]
        elif op["op"] == "move":
            segs.insert(op["to"], segs.pop(op["i"]))
        elif op["op"] == "insert":
            segs.insert(op["to"], Segment.model_validate(op["seg"]))
        else:
            a = segs[op["i"]]
            b = a.model_copy(deep=True)
            a.end, b.start, a.transition = op["at"], op["at"], "cut"
            segs.insert(op["i"] + 1, b)
        gone = reattach(plan, an, drop_orphans=op["op"] == "delete")
        flat = lambda rows: [v for row in rows for v in row]  # noqa: E731
        assert flat(js["texts"]) == pytest.approx(flat([tag[id(o)], o.start, o.end] for o in plan.overlays), abs=1e-6), op
        assert flat(js["layers"]) == pytest.approx(flat([tag[id(x)], x.at, x.start, x.end] for x in plan.layers), abs=1.5e-3), op
        assert flat(js["sounds"]) == pytest.approx(flat([tag[id(x)], x.at, x.start, x.end] for x in plan.sounds), abs=1.5e-3), op
        assert flat(js["music"]) == pytest.approx(flat([q.t, q.v] for q in plan.music_levels), abs=1.5e-3), op
        assert js["cover"] == pytest.approx(plan.cover_time, abs=1e-6), op
        dropped += sum(len(v) for v in gone.values())
        moved += before != ([(o.start, o.end) for o in plan.overlays], [x.at for x in plan.layers], [x.at for x in plan.sounds])
    assert moved > 150 and dropped > 20      # the comparison really covered things that moved and things that left
