"""The live preview of the editor.

The browser plays the edit straight from light copies of the footage (reelcut/proxy.py) and
borrows from the renderer whatever decides how the video looks: the colour looks, as a table,
and the place of the 9:16 window. These tests run ffmpeg on the small clips of conftest.py.
"""
import json
import os
import shutil
import subprocess
import time

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from reelcut import media, proxy
from reelcut.plan import Segment
from reelcut.project import LABEL_FIRST, Project
from reelcut.render import LOOK_ORDER, LUT_N, crop_path, crop_window, look_table, render_segment
from reelcut.web import server

from conftest import FH, FLEN, FW, ITEM, TARGET, ff, footage_clips, item_xy, make_plan, needs_ffmpeg, red_x, seg, square_x, talking_clip

pytestmark = needs_ffmpeg
API = "/api/projects/demo"


def video_stream(path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)["streams"][0]


def key_frame_times(path) -> list:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return [float(line.split(",")[0]) for line in out.stdout.splitlines() if "K" in line.split(",")[1]]


def frame_rgb(path, t: float, size: tuple) -> np.ndarray:
    """The picture at second t, with the colours a player shows (BT.709, as phones record)."""
    w, h = size
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
                          "-vf", f"scale={w}:{h}:in_color_matrix=bt709,format=rgb24", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


# ------------------------------------------------------------------ the light copies
def test_a_proxy_is_light_and_keeps_the_clock(footage, tmp_path):
    src = tmp_path / "talk.mp4"
    shutil.copy(footage / "h.mp4", src)
    clip = {**footage_clips(footage)["c1"], "path": str(src)}
    dst = proxy.proxy_path(tmp_path / "work", "c1")
    assert not proxy.is_ready(src, dst)
    seen = []
    proxy.build(clip, dst, seen.append)
    info, v = media.probe(dst), video_stream(dst)
    assert (info.width, info.height) == (FW, FH) and info.has_audio and info.fps == pytest.approx(30, abs=0.01)
    assert info.duration == pytest.approx(FLEN, abs=0.1)
    assert v["codec_name"] == "h264" and v["pix_fmt"] == "yuv420p" and int(v.get("has_b_frames", 0)) == 0
    # the browser lands on any moment after decoding half a second at most
    keys = key_frame_times(dst)
    assert keys[0] == pytest.approx(0, abs=0.01) and max(b - a for a, b in zip(keys, keys[1:])) <= 0.5 + 1e-3
    assert seen == sorted(seen) and seen[-1] == 1.0 and 0 < seen[0] < 1
    assert [f.name for f in dst.parent.iterdir()] == ["c1.mp4"]             # nothing half-made left behind
    # second t of the proxy shows second t of the clip: the cuts of the live view are the cuts of the video
    for t in (0.5, 2.0, 4.2):
        media.extract_frame(dst, t, tmp_path / "f.jpg", box=640)
        assert red_x(cv2.imread(str(tmp_path / "f.jpg"))) == pytest.approx(square_x(t), abs=0.02), t
    assert proxy.is_ready(src, dst)
    later = time.time() + 5
    os.utime(src, (later, later))                                          # the footage was replaced: the copy is stale
    assert not proxy.is_ready(src, dst)


@pytest.mark.parametrize("size, want", [((1920, 1080), (1280, 720)), ((1080, 1920), (720, 1280)), ((640, 360), (640, 360)),
                                        ((1000, 562), (1000, 562))])
def test_big_footage_is_made_small_and_small_footage_is_left_alone(tmp_path, size, want):
    src = tmp_path / "big.mp4"
    ff("-f", "lavfi", "-i", f"testsrc2=s={size[0]}x{size[1]}:d=0.5:r=25", "-c:v", "libx264", "-preset", "ultrafast",
       "-pix_fmt", "yuv420p", str(src))
    clip = {"path": str(src), "duration": 0.5, "display_w": size[0], "display_h": size[1], "has_audio": False, "transfer": "bt709"}
    info = media.probe(proxy.build(clip, tmp_path / "p.mp4"))
    assert (info.width, info.height) == want and not info.has_audio


def test_a_broken_file_leaves_no_proxy(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    dst = tmp_path / "work" / "proxy" / "c1.mp4"
    with pytest.raises(media.FFmpegError):
        proxy.build({"path": str(bad), "duration": 1.0, "has_audio": False, "transfer": "bt709"}, dst)
    assert not dst.exists() and not list(dst.parent.glob("*"))


def test_the_music_gets_a_copy_every_browser_plays(footage, tmp_path):
    work = tmp_path / "work"
    dst = proxy.build_music(footage / "h.mp4", proxy.music_path(work, footage / "h.mp4"))
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,codec_type:format=duration",
                          "-of", "json", str(dst)], capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)
    assert [(s["codec_type"], s["codec_name"]) for s in data["streams"]] == [("audio", "aac")]
    assert float(data["format"]["duration"]) == pytest.approx(FLEN, abs=0.1)
    # another track never plays from the copy of the one before it
    assert proxy.music_path(work, footage / "v.mp4") != dst and dst.suffix == ".m4a"


# ------------------------------------------------------------------ colours
def table_colour(table: np.ndarray, row: int, rgb) -> np.ndarray:
    """What the live view's shader reads from the table for one colour (0..255 per channel)."""
    n = LUT_N
    strip = table[row * n:(row + 1) * n].astype(float)                     # [green, blue * n + red]
    r, g, b = (float(c) / 255 * (n - 1) for c in rgb)
    r0, g0, b0 = int(r), int(g), int(b)
    r1, g1, b1 = min(r0 + 1, n - 1), min(g0 + 1, n - 1), min(b0 + 1, n - 1)
    at = lambda gi, bi, ri: strip[gi, bi * n + ri]  # noqa: E731
    plane = lambda bi: ((at(g0, bi, r0) * (1 - (r - r0)) + at(g0, bi, r1) * (r - r0)) * (1 - (g - g0))  # noqa: E731
                        + (at(g1, bi, r0) * (1 - (r - r0)) + at(g1, bi, r1) * (r - r0)) * (g - g0))
    return plane(b0) * (1 - (b - b0)) + plane(b1) * (b - b0)


def test_the_look_table_gives_the_colours_of_the_render(tmp_path):
    table = cv2.cvtColor(cv2.imdecode(np.frombuffer(look_table(), np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    assert table.shape == (LUT_N * len(LOOK_ORDER), LUT_N * LUT_N, 3) and LOOK_ORDER[0] == "none"
    for rgb in ([0, 0, 0], [255, 255, 255], [200, 30, 90], [17, 180, 240]):
        assert table_colour(table, 0, rgb) == pytest.approx(rgb, abs=0.6)   # the first strip changes nothing

    # a 9:16 clip of 48 flat colours, in the colours of phone video; rendered once with every look
    rng = np.random.default_rng(3)
    cols = rng.integers(40, 216, (8, 6, 3))
    img = np.repeat(np.repeat(cols, 160, axis=0), 120, axis=1).astype(np.uint8)      # 1280 high, 720 wide
    cv2.imwrite(str(tmp_path / "card.png"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    src = tmp_path / "card.mp4"
    ff("-loop", "1", "-i", str(tmp_path / "card.png"), "-t", "0.6", "-r", "30",
       "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10",
       "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(src))
    clip = {"path": str(src), "duration": 0.6, "display_w": 720, "display_h": 1280, "has_audio": False, "transfer": "bt709"}

    def patches(look: str) -> np.ndarray:
        out = tmp_path / f"{look}.mp4"
        render_segment(Segment.model_validate(seg("c1", 0, 0.6, reframe="center", keep_audio=False, look=look)),
                       clip, out, tmp_path, preview=True)
        pic = frame_rgb(out, 0.3, (360, 640)).astype(float)
        return np.array([[pic[r * 80 + 25:r * 80 + 55, c * 60 + 20:c * 60 + 40].mean(axis=(0, 1)) for c in range(6)] for r in range(8)])

    plain = patches("none")
    assert np.abs(plain - cols).mean() < 3                                  # the route itself keeps the colours
    for row, look in enumerate(LOOK_ORDER[1:], 1):
        got = patches(look)
        want = np.array([[table_colour(table, row, plain[r, c]) for c in range(6)] for r in range(8)])
        err = np.abs(got - want)
        assert err.mean() < 2.5 and err.max() < 9, (look, err.mean(), err.max())
        assert np.abs(got - plain).mean() > 3, look                         # and the look does change the picture


# ------------------------------------------------------------------ the 9:16 window
def test_the_window_of_the_live_view_is_the_crop_of_the_render(footage, tmp_path):
    clip = footage_clips(footage)["c1"]
    work = tmp_path / "work"
    width = crop_window(FW, FH, Segment.model_validate(seg("c1", 0, 1, reframe="center")))["w"] / FW
    assert width == pytest.approx(9 / 16 * FH / FW, abs=0.002)
    # a window that stands still: one point
    for mode, centre in (("left", 0.3), ("center", 0.5), ("right", 0.7)):
        pts = crop_path(Segment.model_validate(seg("c1", 0.4, 3.4, reframe=mode)), clip, work)
        assert len(pts) == 1 and pts[0][0] == 0.4 and pts[0][1] + width / 2 == pytest.approx(centre, abs=0.002)
    # a window that follows the marked item: it is where the square is, as far as the picture's edges allow
    pts = crop_path(Segment.model_validate(seg("c1", 0.4, 3.4, reframe="track")), clip, work, {"c1": TARGET})
    assert len(pts) > 5 and pts[0][0] == pytest.approx(0.4, abs=0.21) and pts[-1][0] == pytest.approx(3.4, abs=0.21)
    for t, x in pts:
        centre = min(max(square_x(t), width / 2), 1 - width / 2)
        assert x + width / 2 == pytest.approx(centre, abs=0.05), t
    assert not list((work / "framing").glob("*.jpg"))                       # no frames left behind
    # a picture that is 9:16 already has nothing to move
    upright = footage_clips(footage)["c2"]
    assert crop_path(Segment.model_validate(seg("c2", 0.5, 2.0)), upright, work) == [[0.5, 0.0]]


# ------------------------------------------------------------------ through the web app
@pytest.fixture
def client(home, footage):
    """A project with the real clips, and the app to ask about it."""
    p = Project("demo")
    p.dir.mkdir()
    p.save_meta({"name": "demo", "brief": "רילז קצר", "language": "he", "target_len": None, "clips": footage_clips(footage)})
    base = {"scene_cuts": [], "silences": [], "frames": [], "sheets": [], "transcript": []}
    p.save_index({"language": "he", "clips": {cid: {**base, **c} for cid, c in footage_clips(footage).items()}})
    p.store_plan(make_plan([seg("c1", 0.4, 2.4), seg("c2", 0.5, 2.0, keep_audio=False)], []), LABEL_FIRST)
    server.JOBS.clear()
    server.PROXY.clear()
    yield TestClient(server.app, base_url="http://127.0.0.1:8765")
    server.JOBS.clear()
    server.PROXY.clear()


def live_when_done(client, timeout=60.0, query="") -> dict:
    end = time.time() + timeout
    while time.time() < end:
        d = client.get(API + "/live" + query).json()
        if all(c["ready"] or c["error"] for c in d["clips"].values()) and not server.PROXY["demo"]["running"]:
            return client.get(API + "/live" + query).json()
        time.sleep(0.05)
    raise AssertionError("the proxies were not made")


def test_the_editor_is_given_its_light_copies(client, footage):
    first = client.get(API + "/live").json()                                # asking for them starts the work
    assert set(first["clips"]) == {"c1", "c2", "c3"} and first["music"] is None
    d = live_when_done(client)
    assert all(c["ready"] and c["progress"] == 1.0 and c["error"] is None for c in d["clips"].values())
    src = d["clips"]["c1"]["src"]
    assert src.startswith("/proxy/demo/c1?v=")
    whole = client.get(src)
    assert whole.status_code == 200 and whole.headers["content-type"] == "video/mp4" and len(whole.content) > 10_000
    part = client.get(src, headers={"Range": "bytes=100-299"})                # a player asks for the part it needs
    assert part.status_code == 206 and part.content == whole.content[100:300]
    assert client.get("/proxy/demo/c9").status_code == 404 and client.get("/music/demo").status_code == 404

    # music: copied once, and again when the track is replaced
    with open(footage / "h.mp4", "rb") as f:
        assert client.post(API + "/music", files={"file": ("song.m4a", f, "audio/mp4")}).status_code == 200
    d = live_when_done(client)
    assert d["music"]["src"].startswith("/music/demo?v=") and d["music_error"] is None
    song = client.get(d["music"]["src"])
    assert song.status_code == 200 and song.headers["content-type"] == "audio/mp4" and len(song.content) > 5_000
    made = sorted(f.name for f in (Project("demo").dir / "work" / "proxy").iterdir())
    assert len(made) == 4 and made[:3] == ["c1.mp4", "c2.mp4", "c3.mp4"] and made[3].startswith("music_")
    stamp = {f.name: f.stat().st_mtime_ns for f in (Project("demo").dir / "work" / "proxy").iterdir()}
    live_when_done(client)                                                  # asking again makes nothing again
    assert {f.name: f.stat().st_mtime_ns for f in (Project("demo").dir / "work" / "proxy").iterdir()} == stamp


def test_the_live_view_is_given_the_cleaned_voice(home, tmp_path):
    """Two clips with a voice over a hiss, one of them much quieter, and a clip nobody speaks in."""
    clips = {"c1": talking_clip(tmp_path / "near.mp4", 0.3, 0.006, 1), "c2": talking_clip(tmp_path / "far.mp4", 0.1, 0.003, 2),
             "c3": talking_clip(tmp_path / "sea.mp4", 0.0, 0.02, 3, said=False)}
    p = Project("demo")
    p.dir.mkdir()
    keys = ("path", "duration", "display_w", "display_h", "fps", "has_audio", "transfer")
    p.save_meta({"name": "demo", "brief": "רילז קצר", "language": "he", "target_len": None,
                 "clips": {cid: {k: c[k] for k in keys} for cid, c in clips.items()}})
    p.save_index({"language": "he", "clips": clips})
    p.store_plan(make_plan([seg("c1", 0.0, 1.6), seg("c2", 0.0, 1.6), seg("c3", 0.0, 1.0)], [], captions=False), LABEL_FIRST)
    server.JOBS.clear()
    server.PROXY.clear()
    client = TestClient(server.app, base_url="http://127.0.0.1:8765")
    try:
        plain = live_when_done(client)
        assert plain["voice"] is None and all("clean=" not in c["src"] for c in plain["clips"].values())
        # a clean voice is asked for: the clips with speech are not ready before their cleaned copies are
        first = client.get(API + "/live?clean=1").json()
        assert not first["clips"]["c1"]["ready"] and first["clips"]["c1"]["cleaning"] and first["clips"]["c1"]["src"] is None
        assert first["clips"]["c3"]["ready"] and first["clips"]["c3"]["src"] == plain["clips"]["c3"]["src"]
        d = live_when_done(client, query="?clean=1&even=1")
        assert "clean=" in d["clips"]["c1"]["src"] and "clean=" in d["clips"]["c2"]["src"]
        assert d["clips"]["c3"]["src"] == plain["clips"]["c3"]["src"]                # nobody speaks in it: it is left alone
        assert d["voice"] == {"c1": 0.0, "c2": pytest.approx(9.5, abs=0.5)} and d["voice_error"] is None
        copy = client.get(d["clips"]["c1"]["src"])
        assert copy.status_code == 200 and copy.headers["content-type"] == "video/mp4" and len(copy.content) > 5_000
        assert copy.content != client.get(plain["clips"]["c1"]["src"]).content
        assert client.get("/proxy/demo/c1?clean=00000000").status_code == 404 and client.get("/proxy/demo/c1?clean=..%2Fc2").status_code == 404
        # an even voice alone: the plain copies, and by how much each clip is raised
        even = client.get(API + "/live?even=1").json()
        assert even["clips"]["c1"]["src"] == plain["clips"]["c1"]["src"] and even["voice"] == d["voice"]
        assert client.get(API + "/live").json() == plain
        stamp = {f.name: f.stat().st_mtime_ns for f in (p.dir / "work" / "proxy").iterdir()}
        assert len(stamp) == 5
        live_when_done(client, query="?clean=1&even=1")                             # asking again makes nothing again
        assert {f.name: f.stat().st_mtime_ns for f in (p.dir / "work" / "proxy").iterdir()} == stamp
        # the switches are part of the edit: saved with it, and a render made without them is no longer up to date
        key = client.get(API).json()["render_key"]
        pl = p.plan().model_dump()
        pl["clean_voice"] = True
        assert client.put(API + "/plan", json=pl).json()["render_key"] != key and client.get(API).json()["plan"]["clean_voice"] is True
        pl["clean_voice"] = False
        assert client.put(API + "/plan", json=pl).json()["render_key"] == key
    finally:
        server.JOBS.clear()
        server.PROXY.clear()


def test_the_files_of_the_edit_are_copied_first(client, monkeypatch):
    order = []

    def fake(clip, dst, progress=lambda f: None):
        order.append(dst.stem)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"x")

    monkeypatch.setattr(proxy, "build", fake)
    Project("demo").store_plan(make_plan([seg("c2", 0.5, 2.0, keep_audio=False)], []), "only the upright clip")
    live_when_done(client)
    assert order == ["c2", "c1", "c3"]


def test_footage_that_cannot_be_read_is_reported_once(client, tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with Project("demo").edit_meta() as m:
        m["clips"]["c2"]["path"] = str(bad)
    d = live_when_done(client)
    assert d["clips"]["c1"]["ready"] and not d["clips"]["c2"]["ready"]
    assert d["clips"]["c2"]["error"] and d["clips"]["c2"]["src"] is None
    again = live_when_done(client)                                          # not tried over and over
    assert again["clips"]["c2"]["error"] == d["clips"]["c2"]["error"]


def test_the_editor_is_told_where_the_window_is(client):
    width = 9 / 16 * FH / FW
    r = client.get(API + "/framing/c1", params={"start": 0.4, "end": 2.4, "reframe": "right"})
    assert r.status_code == 200
    (t, x), = r.json()["points"]
    assert t == 0.4 and x + width / 2 == pytest.approx(0.7, abs=0.003)
    # the whole picture: its window is the middle one, the blurred background behind it
    (t, x), = client.get(API + "/framing/c1", params={"start": 0.4, "end": 2.4, "reframe": "fit"}).json()["points"]
    assert x + width / 2 == pytest.approx(0.5, abs=0.003)
    assert client.put(API + "/targets/c1", json=TARGET).status_code == 200
    assert r.json()["focus"] is None                                        # no item is followed: a zoom goes where the plan says
    path = client.get(API + "/framing/c1", params={"start": 0.4, "end": 2.4, "reframe": "track"}).json()
    pts = path["points"]
    assert len(pts) > 4
    for t, x in pts:
        assert x + width / 2 == pytest.approx(min(max(square_x(t), width / 2), 1 - width / 2), abs=0.05), t
    # and the item itself, for a zoom that closes in on it: across the picture and down it
    assert len(path["focus"]) > 4
    for t, x, y in path["focus"]:
        assert x == pytest.approx(square_x(t), abs=0.05) and y == pytest.approx(345 / FH, abs=0.03), t
    # an upright clip has no window to move, but a zoom still has the item to follow
    assert client.put(API + "/targets/c3", json=ITEM).status_code == 200
    path = client.get(API + "/framing/c3", params={"start": 0.8, "end": 2.6, "reframe": "track"}).json()
    assert path["points"] == [[0.8, 0.0]] and len(path["focus"]) > 4
    for t, x, y in path["focus"]:
        assert (x, y) == pytest.approx(item_xy(t), abs=0.04), t
    trk = client.get(API + "/track/c3", params={"start": 0.8, "end": 2.6}).json()
    assert trk["found"] > 0.9 and all(len(q) == 3 for q in trk["points"])
    assert trk["points"][3][1:] == pytest.approx(item_xy(trk["points"][3][0]), abs=0.04)
    assert client.get(API + "/framing/c1", params={"start": 0, "end": 1, "reframe": "sideways"}).status_code == 400
    assert client.get(API + "/framing/c9", params={"start": 0, "end": 1}).status_code == 404


def test_the_looks_are_served_as_a_picture(client):
    r = client.get("/api/looks.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape == (LUT_N * len(LOOK_ORDER), LUT_N * LUT_N, 3)
    assert client.get("/api/looks.png").content == r.content
