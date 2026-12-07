"""Tests that run ffmpeg for real, on small synthetic footage (skipped when ffmpeg is not installed).

The horizontal clip has a red square that glides from side to side: something to follow, and a
way to tell what the 9:16 crop is looking at.
"""
import subprocess
import zipfile

import cv2
import numpy as np
import pytest

from reelcut import media
from reelcut.export import export_bundle
from reelcut.plan import Segment
from reelcut.captions import output_words
from reelcut.render import FPS, frame_layout, render, render_segment
from reelcut.track import STEP, Tracks, clean_target, track

from conftest import FH, FLEN, FW, SPEECH, TARGET, ff, footage_clips, make_plan, needs_ffmpeg, red_x, seg, square_x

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
