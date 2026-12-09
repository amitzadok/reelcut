"""Tests that run ffmpeg for real, on small synthetic footage (skipped when ffmpeg is not installed).

The horizontal clip has a red square that glides from side to side: something to follow, and a
way to tell what the 9:16 crop is looking at. The upright clip z.mp4 is for the zoom: its red
square also moves down the picture, a green square stands still, and a patch of fine stripes
tells whether the zoom was cut from the picture at full size.
"""
import math
import subprocess
import zipfile

import cv2
import numpy as np
import pytest

from reelcut import audio, media, proxy
from reelcut.export import export_bundle
from reelcut.plan import Layer, Segment, layer_box
from reelcut.captions import output_words
from reelcut.render import (BACK_DIM, BACK_H, BACK_W, FPS, Framing, corner_mask, crop_window, fit_height, frame_layout,
                            clean_filter, layer_frames, render, render_segment, voice_filters, zoom_rect)
from reelcut.track import STEP, Tracks, clean_target, track

from conftest import (FH, FLEN, FW, GREEN, ITEM, SPEECH, STRIPES, TARGET, ZH, ZW, colour_xy, ff, footage_clips, item_xy,
                      make_plan, needs_ffmpeg, red_x, seg, square_x, talking_clip)

pytestmark = needs_ffmpeg

W, H, LEN = FW, FH, FLEN


@pytest.fixture
def index(footage):
    words = [{"start": a, "end": b, "word": w} for a, b, w in SPEECH if b < LEN]
    base = {"scene_cuts": [], "silences": [], "frames": [], "sheets": []}
    clips = footage_clips(footage)
    return {"language": "he", "clips": {
        "c1": {**base, **clips["c1"], "transcript": [{"start": 0.5, "end": 3.6, "text": "", "words": words}]},
        "c2": {**base, **clips["c2"], "transcript": []},
        "c3": {**base, **clips["c3"], "transcript": []},
    }}


def test_probe(footage):
    info = media.probe(footage / "h.mp4")
    assert info.display_size == (W, H) and info.has_audio and not info.hdr
    assert info.duration == pytest.approx(LEN, abs=0.1) and info.fps == pytest.approx(30, abs=0.01)
    assert not media.probe(footage / "v.mp4").has_audio
    with pytest.raises(media.FFmpegError):
        media.probe(footage / "missing.mp4")


def test_sampled_frames_show_the_moment_they_are_named_for(footage, tmp_path):
    # frame n must be the picture at start + (n-1)*step: a late frame makes every tracker lag behind
    media.extract_frames_every(footage / "h.mp4", 1.0, 2.05, 0.5, tmp_path / "f_%03d.jpg", width=640)
    files = sorted(tmp_path.glob("f_*.jpg"))
    assert len(files) == 5
    for n, f in enumerate(files):
        x = red_x(cv2.imread(str(f)))
        assert x == pytest.approx(square_x(1.0 + n * 0.5), abs=0.02), (n, x)


def test_the_tracker_follows_the_marked_item(footage, tmp_path):
    k0, pts = track(footage / "h.mp4", TARGET, 0.0, 4.8, tmp_path / "tk")
    assert k0 == 0 and len(pts) >= 24
    found = [(k * STEP, pt) for k, pt in enumerate(pts) if pt is not None and k * STEP <= 4.8]
    assert len(found) >= 0.95 * 24
    errors = [abs(pt[0] - square_x(t)) for t, pt in found]
    assert sum(errors) / len(errors) < 0.015 and max(errors) < 0.05, (sum(errors) / len(errors), max(errors))
    assert all(abs(pt[1] - 345 / FH) < 0.03 for _, pt in found)   # the square stays at one height
    assert not list((tmp_path / "tk").glob("*.jpg"))            # no frames left behind


def test_the_tracker_follows_an_item_up_and_down_too(footage, tmp_path):
    k0, pts = track(footage / "z.mp4", ITEM, 0.0, 2.8, tmp_path / "tk")
    found = [(k * STEP, pt) for k, pt in enumerate(pts) if pt is not None and k * STEP <= 2.8]
    assert k0 == 0 and len(found) >= 13
    errors = [max(abs(pt[0] - item_xy(t)[0]), abs(pt[1] - item_xy(t)[1])) for t, pt in found]
    assert sum(errors) / len(errors) < 0.012 and max(errors) < 0.04, (sum(errors) / len(errors), max(errors))


def test_tracks_are_cached_and_widened(footage, tmp_path):
    tr = Tracks(tmp_path, {"c1": TARGET})
    assert tr.has("c1") and not tr.has("c2") and tr.samples("c2", footage / "v.mp4", 0, 1) is None
    a = tr.samples("c1", footage / "h.mp4", 1.0, 2.0)
    assert [round(t, 1) for t, _ in a] == [1.0, 1.2, 1.4, 1.6, 1.8, 2.0] and all(pt is not None and len(pt) == 2 for _, pt in a)
    cache = tmp_path / "track_c1.json"
    stamp = cache.stat().st_mtime_ns
    assert tr.samples("c1", footage / "h.mp4", 1.2, 1.8) == a[1:5] and cache.stat().st_mtime_ns == stamp   # from the cache
    b = tr.samples("c1", footage / "h.mp4", 3.0, 4.0)          # outside what was tracked: tracked on demand
    assert all(x is not None for _, x in b)
    assert tr.samples("c1", footage / "h.mp4", 1.0, 2.0) == a  # and the earlier part is still there
    cache.write_text('{"key": "%s", "k0": 0, "xs": [0.5, 0.5]}' % __import__("json").loads(cache.read_text())["key"])
    assert tr.samples("c1", footage / "h.mp4", 1.0, 2.0) == a  # a file from before the height was kept is made again
    moved = Tracks(tmp_path, {"c1": {**TARGET, "x": 0.5}})     # another item: the old track is not reused
    assert moved.samples("c1", footage / "h.mp4", 1.0, 2.0) != a
    assert clean_target({"t": -1, "x": 2, "y": 0.5, "w": 0, "h": 9}) == {"t": 0.0, "x": 0.98, "y": 0.5, "w": 0.02, "h": 0.5}


def test_the_crop_follows_the_item(footage, index, tmp_path):
    # at 0.5s the square is far left: outside a centred 9:16 crop, in the middle of a crop that follows it
    out = {}
    for mode in ("track", "center"):
        s = Segment.model_validate(seg("c1", 0.4, 1.4, reframe=mode))
        f = tmp_path / f"{mode}.mp4"
        render_segment(s, index["clips"]["c1"], f, tmp_path, preview=True, tracks=Tracks(tmp_path, {"c1": TARGET}))
        media.extract_frame(f, 0.1, tmp_path / f"{mode}.jpg", box=640)
        out[mode] = red_x(cv2.imread(str(tmp_path / f"{mode}.jpg")))
    assert out["center"] is None
    assert out["track"] == pytest.approx(0.5, abs=0.12)


# ------------------------------------------------------------------ zoom
def shot(index, tmp_path, name, cid="c3", tracks=None, preview=True, **kw):
    """Render one shot and return its frames (BGR)."""
    s = Segment.model_validate(seg(cid, kw.pop("start", 0.3), kw.pop("end", 1.8), keep_audio=False, **kw))
    f = tmp_path / f"{name}.mp4"
    logs = []
    render_segment(s, index["clips"][cid], f, tmp_path, preview=preview, tracks=tracks, log=logs.append)
    assert not logs, logs
    cap, frames = cv2.VideoCapture(str(f)), []
    while True:
        ok, img = cap.read()
        if not ok:
            break
        frames.append(img)
    return s, frames


def stripes_contrast(img) -> float:
    """How well the fine stripes can be told apart in a frame that shows them at their own size:
    the spread of the columns' brightness in the middle of the patch (0 = one grey, ~120 = crisp)."""
    h, w = img.shape[:2]
    patch = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[h // 2 - 60:h // 2 + 60, w // 2 - 60:w // 2 + 60].astype(float)
    return float(patch.mean(axis=0).std())


def test_zoom_window_closes_in_on_the_focus():
    base = (100.0, 0.0, 400.0, 720.0)
    assert zoom_rect(base, (300, 360), 2.0, 1.0) == base                              # not zoomed yet: the whole window
    assert zoom_rect(base, (300, 360), 2.0, 2.0) == pytest.approx((200, 180, 200, 360))   # all the way in: the focus in the middle
    assert zoom_rect(base, (100, 0), 2.0, 2.0) == pytest.approx((100, 0, 200, 360))       # a focus in the corner: the corner, not beyond it
    assert zoom_rect(base, (999, 999), 3.0, 3.0) == pytest.approx((100 + 400 * 2 / 3, 480, 400 / 3, 240))
    # on the way in, the window closes in on one point of the picture: that point keeps its place on the screen
    for focus in ((180.0, 600.0), (300.0, 360.0), (480.0, 90.0)):
        full = zoom_rect(base, focus, 2.5, 2.5)
        ax = (full[0] - base[0]) / (base[2] - full[2]) if base[2] != full[2] else 0.5   # the still point, as a part of the window
        for z in (1.2, 1.7, 2.2):
            x, y, w, h = zoom_rect(base, focus, 2.5, z)
            assert w == pytest.approx(400 / z) and h == pytest.approx(720 / z)
            assert x >= base[0] - 1e-9 and x + w <= base[0] + base[2] + 1e-9 and y >= -1e-9 and y + h <= 720 + 1e-9
            assert x + ax * w == pytest.approx(base[0] + ax * base[2])
    s = Segment.model_validate(seg("c1", 0, 2, zoom="in", zoom_amount=3.0))
    assert [round(s.zoom_at(u), 3) for u in (0, 0.5, 1, 7)] == [1.0, 1.732, 3.0, 3.0]
    s.zoom = "out"
    assert [round(s.zoom_at(u), 3) for u in (0, 0.5, 1)] == [3.0, 1.732, 1.0]
    s.zoom = "punch"
    assert s.zoom_at(0.3) == 3.0
    s.zoom = "none"
    assert s.zoom_at(0.3) == 1.0


def test_a_zoom_is_cut_from_the_footage_at_full_size(footage, index, tmp_path):
    # twice as close on the stripes: in the half-size preview that is one pixel of footage per pixel of
    # video, so stripes two pixels wide stay stripes. Enlarging a picture that was already reduced
    # to the video's size (the way the zoom used to work) turns them into grey.
    sx, sy, sw, sh = STRIPES
    at = {"zoom_x": (sx + sw / 2) / ZW, "zoom_y": (sy + sh / 2) / ZH}
    _, plain = shot(index, tmp_path, "plain")
    _, punch = shot(index, tmp_path, "punch", zoom="punch", zoom_amount=2.0, **at)
    assert len(punch) == len(plain) == 45 and punch[0].shape == (960, 540, 3)
    assert stripes_contrast(punch[20]) > 90, stripes_contrast(punch[20])
    px, py = round((sx + sw / 2) / ZW * 540), round((sy + sh / 2) / ZH * 960)     # the patch in the picture that is not zoomed
    old_way = cv2.resize(plain[20], (1080, 1920), interpolation=cv2.INTER_CUBIC)[py * 2 - 480:py * 2 + 480, px * 2 - 270:px * 2 + 270]
    assert stripes_contrast(old_way) < 10, stripes_contrast(old_way)
    # a slow push-in ends just as close, and is as sharp when it gets there
    _, push = shot(index, tmp_path, "push", zoom="in", zoom_amount=2.0, **at)
    assert stripes_contrast(push[-1]) > 45, stripes_contrast(push[-1])


def test_a_zoom_shows_what_the_plan_says(footage, index, tmp_path):
    gx, gy, _ = GREEN

    def expected(s, n, frames):   # where the green square should be on the screen in frame n
        x, y, w, h = Framing(ZW, ZH, s).window(n / FPS * s.speed, n / (frames - 1))
        return ((gx - x) / w, (gy - y) / h)

    for name, kw in {
        "punch": dict(zoom="punch", zoom_amount=1.6, zoom_x=0.8, zoom_y=0.55),
        "in": dict(zoom="in", zoom_amount=2.0, zoom_x=0.74, zoom_y=0.62),
        "out": dict(zoom="out", zoom_amount=2.4, zoom_x=0.9, zoom_y=0.7, speed=1.5),
    }.items():
        s, frames = shot(index, tmp_path, name, **kw)
        for n in (0, len(frames) // 3, len(frames) // 2, len(frames) - 1):
            want, got = expected(s, n, len(frames)), colour_xy(frames[n], "green")
            assert got == pytest.approx(want, abs=0.006), (name, n, got, want)
    # the push-in starts on the whole picture and ends twice as close; the pull-out does the opposite
    s, frames = shot(index, tmp_path, "in2", zoom="in", zoom_amount=2.0, zoom_x=0.74, zoom_y=0.62)
    assert colour_xy(frames[0], "green") == pytest.approx((gx / ZW, gy / ZH), abs=0.006)
    assert colour_xy(frames[-1], "green") == pytest.approx((0.5, 0.5), abs=0.006)


def test_zoom_points_move_the_picture_when_the_plan_says(footage, index, tmp_path):
    gx, gy, _ = GREEN
    plain = (gx / ZW, gy / ZH)        # where the green square is in the picture that is not zoomed
    # a zoom on a "word" said from 0.75 to 1.2 of the clip: a quick move in before it, held for the word, and back out
    pts = [{"t": 0.63, "v": 1.0}, {"t": 0.75, "v": 1.6}, {"t": 1.2, "v": 1.6}, {"t": 1.4, "v": 1.0}]
    for name, speed, before, held, moving, after in (
            ("word", 1.0, (0, 5, 9), (14, 20, 27), (11, 12, 30), (34, 44)),      # frame n shows second 0.3 + n/30 of the clip
            ("fast", 1.5, (0, 4, 6), (10, 14, 18), (8, 20), (23, 29))):          # at this speed, second 0.3 + n/20
        s, frames = shot(index, tmp_path, name, zoom="keys", zooms=pts, zoom_amount=1.6, zoom_x=0.74, zoom_y=0.62, speed=speed)
        assert len(frames) == round(1.5 / speed * FPS)

        def expected(n):
            x, y, w, h = Framing(ZW, ZH, s).window(n / FPS * s.speed, n / (len(frames) - 1))
            return ((gx - x) / w, (gy - y) / h)

        for n in before + after:      # the whole picture until the move in begins, and again once it is back out
            assert colour_xy(frames[n], "green") == pytest.approx(plain, abs=0.006), (name, n)
        close = expected(held[1])     # all the way in, from the word's first frame to its last
        assert math.dist(close, plain) > 0.1
        for n in held:
            assert expected(n) == pytest.approx(close, abs=1e-6)
            assert colour_xy(frames[n], "green") == pytest.approx(close, abs=0.006), (name, n)
        for n in moving:              # and on the way there, where the line between the points says
            want = expected(n)
            assert math.dist(want, plain) > 0.015 and math.dist(want, close) > 0.015, (name, n)
            assert colour_xy(frames[n], "green") == pytest.approx(want, abs=0.012), (name, n, want)


def test_a_zoom_follows_the_marked_item_across_and_down(footage, index, tmp_path):
    tracks = Tracks(tmp_path, {"c3": ITEM})
    # without following, a zoom on the middle loses the square; with it, the square stays in the middle
    _, still = shot(index, tmp_path, "still", start=0.8, end=2.6, zoom="punch", zoom_amount=2.0)
    assert colour_xy(still[0], "red") is None or abs(colour_xy(still[0], "red")[0] - 0.5) > 0.2
    for name, kw in {"punch": dict(zoom="punch"), "in": dict(zoom="in")}.items():
        s, frames = shot(index, tmp_path, name, start=0.8, end=2.6, tracks=tracks, reframe="track", zoom_amount=2.0, **kw)
        last = len(frames) - 1
        for n in (last // 2, last * 3 // 4, last):
            got = colour_xy(frames[n], "red")
            if kw["zoom"] == "in":   # on the way in the square heads for the middle: where it is in the picture, seen through the window
                x, y, w, h = zoom_rect((0, 0, ZW, ZH), (item_xy(0.8 + n / FPS)[0] * ZW, item_xy(0.8 + n / FPS)[1] * ZH), 2.0, s.zoom_at(n / last))
                want = ((item_xy(0.8 + n / FPS)[0] * ZW - x) / w, (item_xy(0.8 + n / FPS)[1] * ZH - y) / h)
            else:
                want = (0.5, 0.5)
            assert got == pytest.approx(want, abs=0.04), (name, n, got, want)
    # a shot that follows the item but is not zoomed is the plain picture: an upright clip has nothing to follow with
    _, plain = shot(index, tmp_path, "plain", start=0.8, end=1.4, tracks=tracks, reframe="track")
    assert colour_xy(plain[0], "red") == pytest.approx(item_xy(0.8), abs=0.01)


def binomial_blur(img):
    """ffmpeg's 5x5 binomial convolution (render.BLUR) with its edges mirrored without repeating the edge
    (d c b | a b c d), as render.BLUR gives the picture before the convolution."""
    k = np.array([1, 4, 6, 4, 1], float)
    h, w = img.shape[:2]

    def at(n):
        i = np.abs(np.arange(-2, n + 2))
        return np.where(i >= n, 2 * n - 2 - i, i)

    p = img.astype(float)[at(h)][:, at(w)]
    return np.floor(sum(k[j] * k[i] * p[j:j + h, i:i + w] for j in range(5) for i in range(5)) / 256 + 0.5)


def source_frame(path, n):
    cap = cv2.VideoCapture(str(path))
    cap.set(cv2.CAP_PROP_POS_FRAMES, n)
    ok, img = cap.read()
    assert ok
    return img


def test_a_wide_shot_shown_whole(footage, index, tmp_path):
    """reframe 'fit': the whole horizontal picture across the width, and above and below it the middle
    9:16 window of the same picture, reduced, blurred and darkened. A zoom does not apply to it."""
    s, frames = shot(index, tmp_path, "fit", cid="c1", reframe="fit", start=1.0, end=2.0)
    _, zoomed = shot(index, tmp_path, "fitzoom", cid="c1", reframe="fit", zoom="punch", zoom_amount=2.0, start=1.0, end=2.0)
    fh = fit_height(W, H, 540)
    top = (960 - fh) // 2
    assert len(frames) == 30 and frames[0].shape == (960, 540, 3) and (fh, top) == (304, 328)
    assert fit_height(W, H) == 608 and fit_height(3840, 2160) == 608 and fit_height(1440, 1080) == 810
    for n in (0, 15, 29):
        src, img = source_frame(footage / "h.mp4", 30 + n).astype(float), frames[n].astype(float)
        # the band: the whole picture, the red square where it is across the whole width of the footage
        band = frames[n][top:top + fh]
        assert red_x(band) == pytest.approx(square_x(1.0 + n / FPS), abs=0.01), n
        assert np.abs(img[top:top + fh] - cv2.resize(src, (540, fh), interpolation=cv2.INTER_AREA)).mean() < 3
        # above and below: the middle window, BACK_W x BACK_H, blurred, darkened, enlarged
        win = crop_window(W, H, s)
        x0 = int(win["x"][0][1])
        small = cv2.resize(src[:, x0:x0 + win["w"]], (BACK_W, BACK_H), interpolation=cv2.INTER_AREA)
        back = cv2.resize(binomial_blur(small) * BACK_DIM, (540, 960), interpolation=cv2.INTER_LINEAR)
        for rows in (slice(0, top - 2), slice(top + fh + 2, 960)):
            assert np.abs(img[rows] - back[rows]).mean() < 3, (n, np.abs(img[rows] - back[rows]).mean())
        assert red_x(frames[n][:top]) is None and red_x(frames[n][top + fh:]) is None   # the square is only sharp in the band
        # no zoom on a picture shown whole
        assert np.abs(zoomed[n].astype(float) - img).mean() < 1
    # an upright clip has nothing to show whole: it fills the frame as before
    _, up = shot(index, tmp_path, "upfit", cid="c3", reframe="fit")
    _, plain = shot(index, tmp_path, "upplain", cid="c3")
    assert np.abs(up[10].astype(float) - plain[10]).mean() < 1


def test_a_small_reel_renders(footage, index, tmp_path):
    plan = make_plan(
        [seg("c1", 0.4, 2.05, role="hook", reframe="track", zoom="in", look="warm"),
         seg("c2", 0.5, 2.0, role="broll", keep_audio=False, transition="fade", speed=1.5),
         seg("c1", 2.3, 3.7, role="payoff", reframe="left", volume=0.5)],
        [{"text": "פתיחה", "start": 0.0, "end": 1.2, "position": "top", "style": "hook", "animation": "pop"}],
        fade_in=True, fade_out=True, hashtags=["reels", "#ים"], ig_caption="בוקר טוב")
    proj = tmp_path / "proj"
    logs = []
    out = render(plan, index, proj, proj / "reel_preview.mp4", log=logs.append, preview=True,
                 style={"size": 100, "box": True, "max_words": 2}, targets={"c1": TARGET})
    info = media.probe(out)
    assert (info.width, info.height) == (540, 960) and info.has_audio
    assert info.duration == pytest.approx(plan.duration(), abs=0.15)
    ass = (proj / "work" / "render_preview" / "captions.ass").read_text(encoding="utf-8")
    assert "שלום" in ass and "פתיחה" in ass and "Style: Caption,Arial,100," in ass
    assert not any("failed" in line for line in logs)
    assert not (proj / "reel_preview_cover.jpg").exists()       # previews make no cover or post files

    # the full-quality path, with music under it, on one short shot
    short = make_plan([seg("c1", 0.4, 1.4)], [], hashtags=["reels", "#ים"], ig_caption="בוקר טוב")
    final = render(short, index, proj, proj / "reel.mp4", music=footage / "h.mp4", log=logs.append)
    info = media.probe(final)
    assert (info.width, info.height) == (1080, 1920) and info.duration == pytest.approx(1.0, abs=0.1)
    assert (proj / "reel_cover.jpg").exists()
    assert (proj / "reel_post.txt").read_text(encoding="utf-8") == "בוקר טוב\n\n#reels #ים\n"


def test_a_text_is_drawn_where_the_creator_put_it(footage, index, tmp_path):
    proj = tmp_path / "proj"
    main = seg("c3", 0.0, 1.0, keep_audio=False)
    text = {"text": "ABCDEFG", "start": 0.0, "end": 1.0, "position": "top", "style": "hook", "animation": "none", "box": "#0000AA"}
    plain = frames_of(render(make_plan([main], []), index, proj, proj / "plain.mp4", log=lambda m: None, preview=True))[15].astype(int)

    def box_of(o):
        """The blue box behind the text: (its middle across, its middle down, its height), in pixels of the 540x960 preview."""
        img = frames_of(render(make_plan([main], [o]), index, proj, proj / "text.mp4", log=lambda m: None, preview=True))[15].astype(int)
        blue = (img[:, :, 0] > 120) & (img[:, :, 1] < 70) & (img[:, :, 2] < 70) & (np.abs(img - plain).max(axis=2) > 40)   # BGR
        ys, xs = np.nonzero(blue)
        assert len(xs) > 800, len(xs)
        return (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2, ys.max() - ys.min()

    x, y, hgt = box_of(text)                                        # in its usual place: across the middle, its top edge at 330 - 18
    assert abs(x - 270) < 4 and abs((y - hgt / 2) - 156) < 6 and 45 < hgt < 75
    x, y, _ = box_of({**text, "x": 0.3, "y": 0.6})                  # placed by hand: its middle on that point
    assert abs(x - 162) < 4 and abs(y - 576) < 6, (x, y)
    x, y, big = box_of({**text, "x": 0.5, "y": 0.4, "size": 2})     # letters twice as large
    assert abs(x - 270) < 4 and abs(y - 384) < 8 and big > 1.7 * hgt, (x, y, big)


# ------------------------------------------------------------------ layers over the picture
def frames_of(path):
    cap, out = cv2.VideoCapture(str(path)), []
    while True:
        ok, img = cap.read()
        if not ok:
            return out
        out.append(img)


def apart(a, b) -> float:
    """How far two pictures are from each other: the mean difference of their levels, after a light blur."""
    return float(np.abs(cv2.blur(a, (5, 5)).astype(int) - cv2.blur(b, (5, 5)).astype(int)).mean())


def test_layers_are_shown_over_the_picture_and_heard_with_it(footage, index, tmp_path):
    proj = tmp_path / "proj"
    (proj / "images").mkdir(parents=True)
    logo = np.zeros((100, 200, 4), np.uint8)
    logo[:, :, :] = (200, 40, 220, 255)       # BGRA: a flat purple...
    logo[:, 150:, 3] = 0                      # ...whose right quarter is see-through
    cv2.imwrite(str(proj / "images" / "logo.png"), logo)
    main = seg("c3", 0.0, 2.4, keep_audio=False)
    cover = {"kind": "clip", "clip_id": "c2", "start": 0.5, "end": 1.3, "at": 0.5}                    # over the whole frame
    window = {"kind": "clip", "clip_id": "c1", "start": 1.0, "end": 1.8, "at": 1.4, "reframe": "fit", "size": 0.5, "x": 0.7, "y": 0.25,
              "corner": 0.12, "keep_audio": True}                                                     # a window, with its sound
    image = {"kind": "image", "image": "logo.png", "end": 1.0, "at": 0.2, "size": 0.4, "x": 0.3, "y": 0.8, "fade": 0.3}
    plain = render(make_plan([main], []), index, proj, proj / "plain.mp4", log=lambda m: None, preview=True)
    out = render(make_plan([main], [], layers=[cover, window, image]), index, proj, proj / "layers.mp4", log=lambda m: None, preview=True)
    a, b = frames_of(plain), frames_of(out)
    assert len(a) == len(b) == 72

    # the cover: exactly its frames show the other footage, the frames around it the main picture
    alone = proj / "alone.mp4"
    render_segment(Segment.model_validate(seg("c2", 0.5, 1.3, keep_audio=False, reframe="center")), index["clips"]["c2"], alone, tmp_path, preview=True)
    c = frames_of(alone)
    top = slice(0, 700)                       # the part of the frame the image is not on
    assert layer_frames(Layer.model_validate(cover), 72) == (15, 24)
    assert apart(b[14][top], a[14][top]) < 2 and apart(b[39][top], a[39][top]) < 2
    for n in (15, 27, 38):
        assert apart(b[n][top], c[n - 15][top]) < 4 and apart(b[n][top], a[n][top]) > 25

    # the window: the whole wide picture in its own shape, where the plan puts it, with round corners
    left, tp, w, h = layer_box(0.5, 0.7, 0.25, 1280, 720, 540, 960)
    assert (left, tp, w, h) == (243, 164, 270, 152)
    n = 50
    src = frames_of(footage / "h.mp4")[30 + (n - 42)]
    inside = b[n][tp + 20:tp + h - 20, left + 20:left + w - 20]
    assert apart(inside, cv2.resize(src, (w, h), interpolation=cv2.INTER_AREA)[20:-20, 20:-20]) < 6
    corner = (slice(tp, tp + 6), slice(left, left + 6))
    assert apart(b[n][corner], a[n][corner]) < 4 and apart(b[n][tp:tp + 6, left + 100:left + 106], a[n][tp:tp + 6, left + 100:left + 106]) > 8
    assert apart(b[41][tp:tp + h, left:left + w], a[41][tp:tp + h, left:left + w]) < 2          # one frame before it appears
    assert corner_mask(270, 152, 0.12)[0, 0] == 0 and corner_mask(270, 152, 0.12)[76, 135] == 255 and corner_mask(270, 152, 0)[0, 0] == 255

    # the image: its own colour where it is solid, the picture where it is see-through, fading in and out
    left, tp, w, h = layer_box(0.4, 0.3, 0.8, 200, 100, 540, 960)
    mid, clear = (tp + h // 2, left + w // 4), (tp + h // 2, left + w - 12)
    solid = b[20][mid].astype(int)            # 0.47s after it appeared: past its fade
    assert np.abs(solid - (200, 40, 220)).max() < 14, solid
    assert np.abs(b[20][clear].astype(int) - c[5][clear].astype(int)).max() < 12    # under it: the cover, which is on by now
    half = b[10][mid].astype(int)             # 0.13s in: less than half way through the fade
    assert np.abs(half - a[10][mid]).max() > 15 and np.abs(half - solid).max() > 15
    assert np.abs(b[5][mid].astype(int) - a[5][mid].astype(int)).max() < 8 and np.abs(b[37][mid].astype(int) - c[22][mid].astype(int)).max() < 12

    # the sound: the main piece is silent, so the tone of the window is heard exactly while it is on
    rms = loudness_over_time(out)[0]
    assert max(rms(t) for t in (0.3, 0.8, 1.2)) < 0.002 and min(rms(t) for t in (1.5, 1.8, 2.0)) > 0.05 and rms(2.3) < 0.002
    assert media.probe(plain).has_audio


def tone_ratio(path, music_hz=1000.0, voice_hz=330.0) -> float:
    """How loud the music's tone is next to the clip's own tone, in a finished video."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "48000", "-"],
                         check=True, capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(float)
    spec, freqs = np.abs(np.fft.rfft(x * np.hanning(len(x)))), np.fft.rfftfreq(len(x), 1 / 48000)
    peak = lambda hz: spec[(freqs > hz - 15) & (freqs < hz + 15)].max()
    return peak(music_hz) / peak(voice_hz)


def test_the_music_is_as_loud_as_the_creator_set_it(footage, index, tmp_path):
    music = tmp_path / "music.wav"
    ff("-f", "lavfi", "-i", "sine=frequency=1000:duration=4", str(music))
    plan = make_plan([seg("c1", 0.4, 2.4)], [])
    ratio = {}
    for level in (0.1, 1.0, 0.0):
        out = render(plan, index, tmp_path / "proj", tmp_path / f"music_{level}.mp4", music=music, preview=True,
                     log=lambda line: None, music_volume=level)
        ratio[level] = tone_ratio(out)
    assert ratio[1.0] > 5 * ratio[0.1] > 0      # ten times the level: clearly louder next to the voice
    assert ratio[0.0] < ratio[0.1] / 20         # at zero the music is not in the video at all


def tone_over_time(path, hz, win=0.1):
    """How strong the tone `hz` is in every `win` seconds of a finished video's sound."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "48000", "-"],
                         check=True, capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(float) / 32768
    n = int(48000 * win)
    wave = np.exp(-2j * np.pi * hz * np.arange(n) / 48000)
    parts = x[: len(x) // n * n].reshape(-1, n)
    return lambda t: float(np.abs(parts[int(round(t / win))] @ wave) * 2 / n)


def test_the_song_starts_where_the_creator_chose_and_follows_its_level_points(footage, index, tmp_path):
    """The song: 2 seconds of a 1000 Hz tone, then 2 seconds of a 2500 Hz tone. The piece has no sound of its own."""
    music = tmp_path / "song.wav"
    ff("-f", "lavfi", "-i", "sine=frequency=1000:duration=2", "-f", "lavfi", "-i", "sine=frequency=2500:duration=2",
       "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1", str(music))
    piece = [seg("c2", 0.0, 3.0, keep_audio=False)]
    go = lambda name, **kw: render(make_plan(piece, [], captions=False, **kw), index, tmp_path / "proj", tmp_path / f"{name}.mp4",  # noqa: E731
                                   music=music, preview=True, log=lambda line: None, music_volume=0.5)
    low, high = tone_over_time(go("plain"), 1000), tone_over_time(go("plain"), 2500)
    assert low(0.5) > 20 * high(0.5) and high(2.5) > 20 * low(2.5)          # from its beginning: the low tone, then the high one
    out = go("later", music_start=1.5)
    low, high = tone_over_time(out, 1000), tone_over_time(out, 2500)
    assert low(0.2) > 20 * high(0.2) and high(0.8) > 20 * low(0.8)          # the change of tone is half a second in
    assert high(2.2) > 20 * low(2.2) and low(2.8) > 20 * high(2.8)          # the song ended at 2.5 and went on from its beginning
    # level points: full until 1.0, down to a quarter by 1.5, and silent in the reel's last moments
    pts = [{"t": 1.0, "v": 1.0}, {"t": 1.5, "v": 0.25}, {"t": 2.2, "v": 0.25}, {"t": 2.4, "v": 0.0}]
    drawn, flat = tone_over_time(go("drawn", music_levels=pts), 1000), tone_over_time(go("plain"), 1000)
    assert drawn(0.5) == pytest.approx(flat(0.5), rel=0.08)
    assert drawn(1.8) / flat(1.8) == pytest.approx(0.25, abs=0.04) and drawn(1.2) / flat(1.2) == pytest.approx(0.7, abs=0.12)
    high_drawn = tone_over_time(tmp_path / "drawn.mp4", 2500)
    assert high_drawn(2.6) < 0.02 * high(0.8)


def test_effects_and_voice_over_are_heard_where_the_plan_puts_them(footage, index, tmp_path):
    """A silent piece of 5 seconds. The effect is a 2500 Hz tone, the voice-over a 600 Hz one, the music a 1000 Hz one."""
    proj = tmp_path / "proj"
    (proj / "sounds").mkdir(parents=True)
    ff("-f", "lavfi", "-i", "sine=frequency=2500:duration=1", str(proj / "sounds" / "ding.wav"))
    ff("-f", "lavfi", "-i", "sine=frequency=600:duration=3", str(proj / "sounds" / "voice.wav"))
    music = tmp_path / "music.wav"
    ff("-f", "lavfi", "-i", "sine=frequency=1000:duration=6", str(music))
    sounds = [{"file": "ding.wav", "at": 0.5, "start": 0.2, "end": 0.6},                        # 0.4 seconds of it, from 0.5
              {"file": "ding.wav", "at": 2.8, "end": 0.4, "volume": 0.25},
              {"file": "voice.wav", "kind": "voice", "at": 1.2, "end": 1.0, "fade": 0.4},
              {"file": "ding.wav", "at": 3.2, "end": 9.0},                                      # longer than its file: to the file's end
              {"file": "gone.wav", "at": 0.1, "end": 1.0}]                                      # the file is missing: left out
    plan = make_plan([seg("c1", 0.0, 5.0, keep_audio=False)], [], captions=False, sounds=sounds)
    lines = []
    out = render(plan, index, proj, tmp_path / "sounds.mp4", preview=True, log=lines.append)
    assert any("gone.wav" in line for line in lines)
    ding, voice = tone_over_time(out, 2500), tone_over_time(out, 600)
    assert ding(0.6) > 30 * ding(0.3) and ding(0.7) > 30 * ding(1.0)                           # from 0.5 to 0.9, and only then
    assert ding(2.9) / ding(0.6) == pytest.approx(0.25, abs=0.03)                               # a quarter as loud
    assert ding(3.9) == pytest.approx(ding(0.6), rel=0.05) and ding(4.4) < ding(0.6) / 30      # one second of it: all the file has
    # the voice comes up over 0.4 seconds, is all there in the middle, and is gone after its second
    assert voice(1.7) > 30 * voice(0.9) and voice(2.4) < voice(1.7) / 30
    assert voice(1.2) / voice(1.7) == pytest.approx(0.125, abs=0.06) and voice(2.1) / voice(1.7) == pytest.approx(0.125, abs=0.06)
    # with music: it goes quieter under the voice, as under speech, and stays as it is under an effect
    out = render(plan, index, proj, tmp_path / "sounds_music.mp4", music=music, preview=True, log=lambda line: None, music_volume=0.5)
    song = tone_over_time(out, 1000)
    assert song(1.8) < 0.6 * song(1.0) and song(0.7) == pytest.approx(song(0.3), rel=0.08)
    assert tone_over_time(out, 2500)(0.6) > 30 * tone_over_time(out, 2500)(0.3)


def rms_over_time(path, win=0.1):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "48000", "-"],
                         check=True, capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(float) / 32768
    n = int(48000 * win)
    rms = np.sqrt((x[: len(x) // n * n].reshape(-1, n) ** 2).mean(axis=1))
    return lambda *ts: float(np.mean([rms[int(round(t / win))] for t in ts]))


def test_the_voice_clean_up(tmp_path):
    """Two clips with a voice over a hiss, one of them recorded much quieter, and a clip of hiss alone."""
    index = {"language": "he", "clips": {
        "c1": talking_clip(tmp_path / "near.mp4", 0.3, 0.006, 1),
        "c2": talking_clip(tmp_path / "far.mp4", 0.1, 0.003, 2),
        "c3": talking_clip(tmp_path / "sea.mp4", 0.0, 0.02, 3, said=False)}}
    proj = tmp_path / "proj"
    work = proj / "work"
    # what is measured: the level of the voice and of the hiss under it; a clip without words is not measured
    levels = audio.voice_levels(work, index["clips"])
    assert set(levels) == {"c1", "c2"} and audio.voice_levels(work, index["clips"], measure=False) == levels
    assert levels["c1"]["speech"] == pytest.approx(20 * np.log10(0.3 / np.sqrt(2)), abs=1.0)
    assert levels["c1"]["noise"] == pytest.approx(20 * np.log10(0.006), abs=1.5)
    assert levels["c2"]["speech"] == pytest.approx(20 * np.log10(0.1 / np.sqrt(2)), abs=1.0) and levels["c1"]["spoken"] == pytest.approx(2.0, abs=0.2)
    # the two talk as long as each other: the quiet one comes up to the loud one
    assert audio.voice_gains(levels) == {"c1": 0.0, "c2": pytest.approx(9.5, abs=0.5)}
    assert voice_filters(make_plan([seg("c1", 0, 1)], []), index, work) == {}
    said, gap = (0.15, 0.25, 0.95, 1.05), (0.55, 0.65, 1.35, 1.45)     # inside the words of a piece, and between them

    def reel(name, **kw):   # the last piece opens in the middle of a word
        plan = make_plan([seg("c1", 0.0, 1.6), seg("c2", 0.0, 1.6), seg("c3", 0.0, 1.0), seg("c1", 0.9, 1.5)], [], captions=False, **kw)
        out = render(plan, index, proj, tmp_path / f"{name}.mp4", preview=True, log=lambda line: None)
        return rms_over_time(out), rms_over_time(out, 0.005)

    (plain, _), (clean, fine), (even, _) = reel("plain"), reel("clean", clean_voice=True), reel("even", even_voice=True)
    hiss = lambda r: r(*gap) / r(*said)
    # a clean voice: the hiss between the words is at most a third of what it was next to the voice, the voice is as it was
    # next to the sound of the clip nobody speaks in, which is left alone
    assert hiss(clean) < 0.36 * hiss(plain)
    assert clean(*said) / clean(3.5, 3.9) == pytest.approx(plain(*said) / plain(3.5, 3.9), rel=0.06)
    # and it is on time: a word starts where it started (the noise filter holds the sound back, and that is made up
    # for), and a piece that opens inside a word is heard from its first moment
    assert fine(0.8025) > 0.6 * fine(0.9) and fine(0.7925) < 0.15 * fine(0.9)
    assert fine(4.2025) > 0.6 * fine(4.3)
    # an even voice: the second clip is as loud as the first, where it was a third of it; the hiss comes up with it
    far = tuple(t + 1.6 for t in said)
    assert plain(*far) / plain(*said) == pytest.approx(1 / 3, rel=0.08) and even(*far) / even(*said) == pytest.approx(1.0, abs=0.08)
    assert even(*said) / even(3.5, 3.9) == pytest.approx(plain(*said) / plain(3.5, 3.9), rel=0.06)
    # the copy the live view plays: the same picture, and the same cleaning as the video got
    light = proxy.build(index["clips"]["c1"], proxy.proxy_path(work, "c1"))
    af = clean_filter(levels["c1"]["noise"])
    copy = proxy.build_clean(light, proxy.clean_path(work, "c1", af), af, 4.0)
    assert copy != proxy.clean_path(work, "c1", clean_filter(-33.0)) and proxy.is_ready(light, copy)
    a, b = media.probe(light), media.probe(copy)
    assert (b.width, b.height) == (a.width, a.height) and b.duration == pytest.approx(a.duration, abs=0.03)
    before, after, fine = rms_over_time(light), rms_over_time(copy), rms_over_time(copy, 0.005)
    assert after(*said) == pytest.approx(before(*said), rel=0.03)
    assert fine(0.8025) > 0.6 * fine(0.9) and fine(0.7925) < 0.15 * fine(0.9)
    assert hiss(after) / hiss(before) == pytest.approx(hiss(clean) / hiss(plain), rel=0.25)


def loudness_over_time(path, win=0.1):
    """RMS of a finished video's sound in windows of `win` seconds, and its loudness in LUFS."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "48000", "-"],
                         check=True, capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(float) / 32768
    n = int(48000 * win)
    rms = np.sqrt((x[: len(x) // n * n].reshape(-1, n) ** 2).mean(axis=1))
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    lufs = float(err.rsplit("I:", 1)[1].split("LUFS")[0])
    return (lambda t: float(rms[int(round(t / win))])), lufs, float(np.abs(x).max())


def test_level_points_shape_the_sound_and_the_export_keeps_them(footage, index, tmp_path):
    """A dip drawn on a shot's sound is in the finished video as drawn: the export brings the whole
    reel to one loudness with a single steady gain, it does not ride the level back up."""
    dip = [{"t": 1.2, "v": 1.0}, {"t": 1.7, "v": 0.2}, {"t": 3.0, "v": 0.2}, {"t": 3.5, "v": 1.0}]
    plan = make_plan([seg("c1", 0.2, 4.8, levels=dip)], [], captions=False)
    out = render(plan, index, tmp_path / "p", tmp_path / "dip.mp4", log=lambda m: None, preview=True)
    at, lufs, peak = loudness_over_time(out)
    full = at(0.5)                                      # reel time = source time - 0.2
    assert at(2.0) / full == pytest.approx(0.2, abs=0.03) and at(2.6) / full == pytest.approx(0.2, abs=0.03)
    assert at(1.25) / full == pytest.approx(0.6, abs=0.08)          # half way down the slope
    assert at(4.0) / full == pytest.approx(1.0, abs=0.05)           # and back up to where it was
    assert lufs == pytest.approx(-14, abs=1.5) and peak <= 10 ** (-1.4 / 20)

    # at double speed the same moments of the footage are lowered; a lowered shot stays lower than its neighbour
    plan = make_plan([seg("c1", 0.2, 4.8, levels=dip, speed=2.0), seg("c1", 0.5, 2.5, volume=0.5)], [], captions=False)
    out = render(plan, index, tmp_path / "p", tmp_path / "fast.mp4", log=lambda m: None, preview=True)
    at, lufs, _ = loudness_over_time(out)
    full = at(0.2)
    assert at(1.0) / full == pytest.approx(0.2, abs=0.04) and at(2.0) / full == pytest.approx(1.0, abs=0.06)
    assert at(3.3) / full == pytest.approx(0.5, abs=0.05)
    assert lufs == pytest.approx(-14, abs=1.5)

    # a reel without sound stays silent instead of being "brought up"
    plan = make_plan([seg("c2", 0.2, 1.4, keep_audio=False)], [], captions=False)
    out = render(plan, index, tmp_path / "p", tmp_path / "quiet.mp4", log=lambda m: None, preview=True)
    assert loudness_over_time(out)[2] < 0.001


def test_sound_picture_and_plan_stay_together_through_many_cuts(tmp_path):
    """A clip that beeps and flashes at known moments, cut into many shots. In the finished video
    every beep and every flash must be where the plan says, at the end as much as at the start:
    joins used to add a few milliseconds each, and by the end the subtitles were off the words."""
    sr, length, step = 48000, 24.0, 0.4
    starts = np.arange(0.2, length - 0.5, step)
    x = np.zeros(int(sr * length), dtype=np.float32)
    n = int(0.06 * sr)
    for t in starts:
        i = int(round(t * sr))
        x[i:i + n] += 0.6 * np.sin(2 * np.pi * 1000 * np.arange(n) / sr)
    import wave
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    src = tmp_path / "src.mp4"
    ff("-f", "lavfi", "-i", f"color=c=0x101418:s=640x360:d={length}:r=30", "-i", str(tmp_path / "a.wav"),
       "-vf", f"drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='gte(t,0.199)*lt(mod(t-0.2+0.001,{step}),0.06)'",
       "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(src))
    words = [{"start": round(float(t), 3), "end": round(float(t) + 0.3, 3), "word": "מילה"} for t in starts]
    index = {"language": "he", "clips": {"c1": {
        "path": str(src), "duration": length, "display_w": 640, "display_h": 360, "fps": 30.0, "has_audio": True,
        "transfer": "bt709", "transcript": [{"start": 0.2, "end": length, "text": "", "words": words}]}}}

    def measure(segments):
        plan = make_plan(segments, [], captions=False)
        out = render(plan, index, tmp_path / "p", tmp_path / "p" / "o.mp4", log=lambda m: None, preview=True)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=32:32", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, check=True).stdout
        bright = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 32 * 32).mean(axis=1)
        flashes = np.array([k / FPS for k in range(1, len(bright)) if bright[k] > 120 >= bright[k - 1]])
        pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        env = np.convolve(np.abs(np.frombuffer(pcm, dtype="<i2") / 32768.0), np.ones(96) / 96, mode="same")
        on = np.where((env[1:] > 0.25 * env.max()) & (env[:-1] <= 0.25 * env.max()))[0] / sr
        beeps = on[np.insert(np.diff(on) > 0.15, 0, True)]
        expected = np.array([w["start"] for w in output_words(plan, index)])
        assert len(expected) > 30 and info_frames(out) == round(plan.duration() * FPS)
        a = np.array([beeps[np.abs(beeps - t).argmin()] - t for t in expected])
        v = np.array([flashes[np.abs(flashes - t).argmin()] - t for t in expected])
        return a, v

    def info_frames(path):
        return round(media.probe(path).duration * FPS)

    # 10 shots that neither start nor end on a frame boundary, cuts only
    cuts = [seg("c1", 0.137 + 2.1 * k, 0.137 + 2.1 * k + 1.73) for k in range(10)]
    a, v = measure(cuts)
    assert np.abs(a).max() < 0.03 and np.abs(v).max() <= 1.2 / FPS, (a.round(3), v.round(3))
    assert abs(a[-5:].mean() - a[:5].mean()) < 0.012            # the end is as tight as the start: nothing adds up

    # the same with speed changes and with transitions (beeps inside a crossfade are not measured)
    mixed = [seg("c1", 0.137 + 2.1 * k, 0.137 + 2.1 * k + 1.73, speed=1.25 if k % 2 else 1.0,
                 transition="fade" if k % 4 == 1 else "cut") for k in range(10)]
    a, v = measure(mixed)
    assert np.median(np.abs(a)) < 0.03 and abs(np.median(a[-6:]) - np.median(a[:6])) < 0.02, a.round(3)
    assert abs(np.median(v[-6:]) - np.median(v[:6])) <= 1.0 / FPS, v.round(3)


def test_shot_lengths_follow_the_plan_without_adding_up():
    import random
    rng = random.Random(3)
    for _ in range(200):
        segs = []
        for _ in range(rng.randint(1, 25)):
            a = round(rng.uniform(0, 8), 2)
            segs.append(seg("c1", a, round(a + rng.uniform(0.1, 3.0), 2), speed=rng.choice([0.5, 1, 1, 1.25, 2]),
                            transition=rng.choice(["cut", "cut", "fade"]), transition_duration=round(rng.uniform(0.1, 1.2), 2)))
        plan = make_plan(segs, [])
        frames, tds = frame_layout(plan)
        assert all(f >= 1 for f in frames) and tds[-1] == 0
        start = 0
        for i, (s, _) in enumerate(plan.timeline()):
            assert abs(start / FPS - s) <= 1.0 / FPS + 1e-9, (i, start / FPS, s)   # every shot starts where the plan says
            assert tds[i] < frames[i] or tds[i] == 0
            start += frames[i] - tds[i]
        assert abs(start / FPS - plan.duration()) <= 1.0 / FPS + 1e-9


def test_export_bundle(footage, index, tmp_path):
    plan = make_plan([seg("c1", 0.4, 1.2, role="hook", reframe="fit"), seg("c2", 0, 0.8, role="broll", keep_audio=False)], [])
    z = export_bundle(plan, index, tmp_path, tmp_path / "out.zip", "demo", log=lambda m: None)
    with zipfile.ZipFile(z) as zf:
        names = sorted(zf.namelist())
        assert names == ["README.txt", "captions.srt", "shots/01_hook.mp4", "shots/02_broll.mp4", "timeline.xml"]
        assert "שלום" in zf.read("captions.srt").decode("utf-8") and b"<xmeml" in zf.read("timeline.xml")
        assert b"sounds/" not in zf.read("README.txt")
        zf.extract("shots/01_hook.mp4", tmp_path / "x")
    info = media.probe(tmp_path / "x" / "shots" / "01_hook.mp4")
    assert (info.width, info.height) == (1080, 1920) and info.duration == pytest.approx(0.8, abs=0.1)
    # the first shot shows the whole picture: the square sharp in the band across the middle, only blur above and below
    img = source_frame(tmp_path / "x" / "shots" / "01_hook.mp4", 12)
    assert red_x(img[656:656 + 608]) == pytest.approx(square_x(0.4 + 12 / FPS), abs=0.01)
    assert red_x(img[:650]) is None and red_x(img[1270:]) is None

    # the effects and voice-over of the reel come along: as files, in the timeline, and listed with their moments
    (tmp_path / "sounds").mkdir()
    ff("-f", "lavfi", "-i", "sine=frequency=880:duration=0.5", "-c:a", "aac", str(tmp_path / "sounds" / "ding.m4a"))
    plan.sounds = make_plan([seg()], [], sounds=[{"file": "ding.m4a", "at": 1.0, "end": 60}, {"file": "gone.m4a", "at": 0.2},
                                                {"file": "ding.m4a", "kind": "voice", "at": 0.3, "end": 60}]).sounds
    z = export_bundle(plan, index, tmp_path, tmp_path / "out2.zip", "demo", log=lambda m: None)
    with zipfile.ZipFile(z) as zf:
        assert sorted(zf.namelist()) == ["README.txt", "captions.srt", "shots/01_hook.mp4", "shots/02_broll.mp4", "sounds/ding.m4a", "timeline.xml"]
        xml, readme = zf.read("timeline.xml").decode("utf-8"), zf.read("README.txt").decode("utf-8")
    assert xml.count("<name>effect ding</name>") == 1 and xml.count("<name>voice-over ding</name>") == 1 and "gone" not in xml
    assert xml.count("/sounds/ding.m4a</pathurl>") == 1
    lines = [ln.strip() for ln in readme.split("sounds/")[1].splitlines()[1:]]
    assert lines == ["0:00.3  ding.m4a  (voice-over)", "0:01.0  ding.m4a  (effect)"]


def test_hdr_footage_comes_out_as_normal_video(tmp_path):
    """An HLG clip like an iPhone records (10-bit, BT.2020) is recognised and tone-mapped to BT.709."""
    if not media.has_filter("zscale"):
        pytest.skip("this ffmpeg has no zscale filter")
    src = tmp_path / "hlg.mp4"
    made = subprocess.run(
        # the labels on the frames too: from ffmpeg 7 on the encoder writes what the frames say, over these options
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=1:r=30", "-vf",
         "setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc", "-c:v", "libx265",
         "-x265-params", "log-level=error", "-pix_fmt", "yuv420p10le", "-color_primaries", "bt2020",
         "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", "-tag:v", "hvc1", str(src)], capture_output=True)
    if made.returncode != 0:
        pytest.skip("this ffmpeg cannot write a 10-bit HEVC test clip")
    info = media.probe(src)
    assert info.hdr and info.transfer == "arib-std-b67"
    clip = {"path": str(src), "duration": 1.0, "display_w": 1280, "display_h": 720, "has_audio": False,
            "transfer": info.transfer}
    out = tmp_path / "sdr.mp4"
    logs = []
    render_segment(Segment.model_validate(seg("c1", 0, 1, reframe="center", keep_audio=False)), clip, out, tmp_path,
                   preview=True, log=logs.append)
    res = media.probe(out)
    assert not res.hdr and res.transfer == "bt709" and logs == []
    media.extract_frame(out, 0.5, tmp_path / "f.jpg", box=320)
    img = cv2.imread(str(tmp_path / "f.jpg"))
    assert img.std() > 30                                       # a real picture with contrast, not a grey wash
    # zoomed shots take another road through ffmpeg (a window that stands still, a window that moves):
    # the same colours come out of it. A zoom on the middle shows the middle of the plain picture.
    small = lambda im: cv2.resize(im, (18, 32), interpolation=cv2.INTER_AREA).astype(float)  # noqa: E731
    # the whole picture over its blurred picture: tone-mapped before it is split, so both have the colours of
    # the plain picture. The middle of the band is the window the plain picture shows.
    f = tmp_path / "fit.mp4"
    render_segment(Segment.model_validate(seg("c1", 0, 1, reframe="fit", keep_audio=False)), clip, f, tmp_path, preview=True, log=logs.append)
    res = media.probe(f)
    assert not res.hdr and res.transfer == "bt709" and logs == []
    media.extract_frame(f, 0.5, tmp_path / "fit.jpg", box=960)
    whole = cv2.imread(str(tmp_path / "fit.jpg"))
    bh, bw = whole.shape[:2]
    band = whole[round(bh * 328 / 960):round(bh * 632 / 960), round(bw * 0.3422):round(bw * 0.6578)]
    small = lambda im: cv2.resize(im, (18, 32), interpolation=cv2.INTER_AREA).astype(float)  # noqa: E731
    assert np.abs(small(band) - small(img)).mean() < 9, np.abs(small(band) - small(img)).mean()
    for zoom, z in (("punch", 1.5), ("in", 1.5 ** (15 / 29))):   # how far in the frame at half a second is
        f = tmp_path / f"{zoom}.mp4"
        render_segment(Segment.model_validate(seg("c1", 0, 1, reframe="center", keep_audio=False, zoom=zoom, zoom_amount=1.5)),
                       clip, f, tmp_path, preview=True, log=logs.append)
        res = media.probe(f)
        assert not res.hdr and res.transfer == "bt709" and logs == []
        media.extract_frame(f, 0.5, tmp_path / f"{zoom}.jpg", box=320)
        h, w = img.shape[:2]
        ch, cw = round(h / z / 2), round(w / z / 2)
        part = img[h // 2 - ch:h // 2 + ch, w // 2 - cw:w // 2 + cw]
        diff = np.abs(small(cv2.imread(str(tmp_path / f"{zoom}.jpg"))) - small(part)).mean()
        assert diff < 9, (zoom, diff)
