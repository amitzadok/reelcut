"""Tests that run ffmpeg for real, on small synthetic footage (skipped when ffmpeg is not installed).

The horizontal clip has a red square that glides from side to side: something to follow, and a
way to tell what the 9:16 crop is looking at.
"""
import math
import subprocess
import zipfile

import cv2
import numpy as np
import pytest

from reelcut import media
from reelcut.export import export_bundle
from reelcut.plan import Segment
from reelcut.render import render, render_segment
from reelcut.track import STEP, Tracks, clean_target, track

from conftest import SPEECH, make_plan, needs_ffmpeg, seg

pytestmark = needs_ffmpeg

W, H, BOX, LEN = 1280, 720, 90, 5.0


def square_x(t: float) -> float:
    """Centre of the square at clip time t, 0..1 of the width."""
    return (100 + 900 * (0.5 - 0.5 * math.cos(1.5 * t)) + BOX / 2) / W


def ff(*args) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def red_x(img) -> float:
    """Where the red square is in a picture (0..1 of its width), or None when it is not in it."""
    b, g, r = (img[:, :, k].astype(int) for k in range(3))
    xs = np.where((r > 205) & (g < 70) & (b < 70))[1]   # the background's reds are washed out, the square is pure
    return float(xs.mean() / img.shape[1]) if len(xs) > 40 else None


@pytest.fixture(scope="module")
def footage(tmp_path_factory):
    d = tmp_path_factory.mktemp("footage")
    ff("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:d={LEN}:r=30", "-f", "lavfi", "-i", f"color=c=red:s={BOX}x{BOX}:d={LEN}:r=30",
       "-f", "lavfi", "-i", f"sine=frequency=330:duration={LEN}",
       "-filter_complex", "[0]boxblur=6,eq=saturation=0.5[bg];[bg][1]overlay=x='100+900*(0.5-0.5*cos(t*1.5))':y=300[v]",
       "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac",
       "-t", str(LEN), str(d / "h.mp4"))
    ff("-f", "lavfi", "-i", "testsrc=s=720x1280:d=3:r=30", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
       "-an", str(d / "v.mp4"))
    return d


@pytest.fixture
def index(footage):
    words = [{"start": a, "end": b, "word": w} for a, b, w in SPEECH if b < LEN]
    base = {"scene_cuts": [], "silences": [], "frames": [], "sheets": [], "transfer": "bt709"}
    return {"language": "he", "clips": {
        "c1": {**base, "path": str(footage / "h.mp4"), "duration": LEN, "display_w": W, "display_h": H, "fps": 30.0,
               "has_audio": True, "transcript": [{"start": 0.5, "end": 3.6, "text": "", "words": words}]},
        "c2": {**base, "path": str(footage / "v.mp4"), "duration": 3.0, "display_w": 720, "display_h": 1280, "fps": 30.0,
               "has_audio": False, "transcript": []},
    }}


TARGET = {"t": 0.4, "x": square_x(0.4) - BOX / 2 / W, "y": 300 / H, "w": BOX / W, "h": BOX / H}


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
    k0, xs = track(footage / "h.mp4", TARGET, 0.0, 4.8, tmp_path / "tk")
    assert k0 == 0 and len(xs) >= 24
    found = [(k * STEP, x) for k, x in enumerate(xs) if x is not None and k * STEP <= 4.8]
    assert len(found) >= 0.95 * 24
    errors = [abs(x - square_x(t)) for t, x in found]
    assert sum(errors) / len(errors) < 0.015 and max(errors) < 0.05, (sum(errors) / len(errors), max(errors))
    assert not list((tmp_path / "tk").glob("*.jpg"))            # no frames left behind


def test_tracks_are_cached_and_widened(footage, tmp_path):
    tr = Tracks(tmp_path, {"c1": TARGET})
    assert tr.has("c1") and not tr.has("c2") and tr.samples("c2", footage / "v.mp4", 0, 1) is None
    a = tr.samples("c1", footage / "h.mp4", 1.0, 2.0)
    assert [round(t, 1) for t, _ in a] == [1.0, 1.2, 1.4, 1.6, 1.8, 2.0] and all(x is not None for _, x in a)
    cache = tmp_path / "track_c1.json"
    stamp = cache.stat().st_mtime_ns
    assert tr.samples("c1", footage / "h.mp4", 1.2, 1.8) == a[1:5] and cache.stat().st_mtime_ns == stamp   # from the cache
    b = tr.samples("c1", footage / "h.mp4", 3.0, 4.0)          # outside what was tracked: tracked on demand
    assert all(x is not None for _, x in b)
    assert tr.samples("c1", footage / "h.mp4", 1.0, 2.0) == a  # and the earlier part is still there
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


def test_export_bundle(footage, index, tmp_path):
    plan = make_plan([seg("c1", 0.4, 1.2, role="hook"), seg("c2", 0, 0.8, role="broll", keep_audio=False)], [])
    z = export_bundle(plan, index, tmp_path, tmp_path / "out.zip", "demo", log=lambda m: None)
    with zipfile.ZipFile(z) as zf:
        names = sorted(zf.namelist())
        assert names == ["README.txt", "captions.srt", "shots/01_hook.mp4", "shots/02_broll.mp4", "timeline.xml"]
        assert "שלום" in zf.read("captions.srt").decode("utf-8") and b"<xmeml" in zf.read("timeline.xml")
        zf.extract("shots/01_hook.mp4", tmp_path / "x")
    info = media.probe(tmp_path / "x" / "shots" / "01_hook.mp4")
    assert (info.width, info.height) == (1080, 1920) and info.duration == pytest.approx(0.8, abs=0.1)


def test_hdr_footage_comes_out_as_normal_video(tmp_path):
    """An HLG clip like an iPhone records (10-bit, BT.2020) is recognised and tone-mapped to BT.709."""
    if not media.has_filter("zscale"):
        pytest.skip("this ffmpeg has no zscale filter")
    src = tmp_path / "hlg.mp4"
    made = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=1:r=30", "-c:v", "libx265",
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
