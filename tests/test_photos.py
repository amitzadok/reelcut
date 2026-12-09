"""Photos in the raw footage.

A photo becomes a clip of its own, a still picture without sound (media.photo_clip), and from there
on it is footage like any other. These tests make small photos, run ffmpeg on them, and follow
them through the project, the index, Claude's instructions, the render and the web app.
"""
import json
import os
import stat
import subprocess
import time

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from reelcut import media
from reelcut.analyze import analyze_clip, index_as_text
from reelcut.director import PHOTO_ZOOM, SYSTEM, apply_hook, sanitize
from reelcut.edits import TOOLS, Editor
from reelcut.plan import HookOption, Segment
from reelcut.project import Project
from reelcut.render import FPS, Framing, render_segment
from reelcut.web import server

from conftest import colour_xy, make_plan, needs_ffmpeg, seg

pytestmark = needs_ffmpeg

# what a camera writes into a JPEG it held on its side: "turn this picture a quarter to the right to see it upright"
ON_ITS_SIDE = (b"\xff\xe1\x00\x22" + b"Exif\x00\x00" + b"II*\x00\x08\x00\x00\x00" + b"\x01\x00"
               + b"\x12\x01\x03\x00\x01\x00\x00\x00\x06\x00\x00\x00" + b"\x00\x00\x00\x00" + b"\x00" * 6)
GREEN_AT = (0.7, 0.35)   # the middle of the green square, as parts of the photo


def photo(path, w=1600, h=1200, exif=b""):
    """A photo: four soft colours, one in every quarter, and a green square. -> its pixels (BGR)."""
    img = np.zeros((h, w, 3), np.uint8)
    img[:h // 2, :w // 2], img[:h // 2, w // 2:] = (60, 70, 200), (200, 160, 60)
    img[h // 2:, :w // 2], img[h // 2:, w // 2:] = (90, 90, 90), (190, 190, 230)
    s = min(w, h) // 12
    cx, cy = int(GREEN_AT[0] * w), int(GREEN_AT[1] * h)
    img[cy - s:cy + s, cx - s:cx + s] = (0, 255, 0)
    if path.suffix == ".png":
        cv2.imwrite(str(path), img)
    else:
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if exif:
        raw = path.read_bytes()
        path.write_bytes(raw[:2] + exif + raw[2:])
    return img


def stream(path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)["streams"]


def frame(path, n):
    cap = cv2.VideoCapture(str(path))
    cap.set(cv2.CAP_PROP_POS_FRAMES, n)
    ok, img = cap.read()
    assert ok
    return img


def quarters(img):
    h, w = img.shape[:2]
    return [img[int(y * h), int(x * w)].astype(int).tolist() for x, y in ((0.2, 0.2), (0.8, 0.12), (0.2, 0.8), (0.8, 0.8))]


def test_a_photo_becomes_a_clip_that_stands_still(tmp_path):
    src = photo(tmp_path / "beach.jpg")
    clip = tmp_path / "stills" / "c1.mp4"
    media.photo_clip(tmp_path / "beach.jpg", clip)
    streams = stream(clip)
    v = streams[0]
    assert [s["codec_type"] for s in streams] == ["video"]                       # no sound
    assert (v["width"], v["height"], v["pix_fmt"], v["avg_frame_rate"]) == (1600, 1200, "yuv420p", f"{media.PHOTO_FPS}/1")
    assert float(v["duration"]) == pytest.approx(media.PHOTO_SECONDS, abs=0.01)
    assert (v["color_space"], v["color_transfer"], v.get("color_primaries"), v["color_range"]) == ("bt709", "bt709", "bt709", "tv")
    # the photo's own colours, at its start, in its middle, where its stretches meet and at its end
    for n in (0, 50, 99, 100, 345, 599):
        assert np.abs(np.array(quarters(frame(clip, n))) - np.array(quarters(src))).max() <= 4, n
    assert sorted(f.name for f in clip.parent.iterdir()) == ["c1.mp4"]           # nothing left of the making
    info = media.probe(clip)
    assert info.display_size == (1600, 1200) and not info.has_audio and info.duration == pytest.approx(60.0, abs=0.01)
    # a frame every tenth of a second all the way, and a key frame every ten seconds: the picture is kept once per stretch
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", str(clip)],
                         capture_output=True, text=True, check=True).stdout.split()
    times = [float(x.split(",")[0]) for x in out]
    assert len(times) == 600 and max(abs(b - a - 0.1) for a, b in zip(times, times[1:])) < 0.002
    assert [round(float(x.split(",")[0])) for x in out if "K" in x.split(",")[1]] == [0, 10, 20, 30, 40, 50]
    assert clip.stat().st_size < 1_500_000

    # a photo larger than a zoom can use is brought down, an odd size is made even, and a PNG is read as well
    photo(tmp_path / "huge.png", 5000, 3001)
    media.photo_clip(tmp_path / "huge.png", tmp_path / "huge.mp4")
    assert media.probe(tmp_path / "huge.mp4").display_size == (3840, 2304)
    photo(tmp_path / "odd.png", 333, 501)
    media.photo_clip(tmp_path / "odd.png", tmp_path / "odd.mp4")
    assert media.probe(tmp_path / "odd.mp4").display_size == (332, 500)


def test_a_photo_taken_on_its_side_stands_upright(tmp_path):
    photo(tmp_path / "side.jpg", 1200, 800, exif=ON_ITS_SIDE)
    media.photo_clip(tmp_path / "side.jpg", tmp_path / "side.mp4")
    assert media.probe(tmp_path / "side.mp4").display_size == (800, 1200)
    img = frame(tmp_path / "side.mp4", 5)
    # turned a quarter to the right: what was the bottom left (grey) is now the top left
    assert np.abs(img[120, 100].astype(int) - (90, 90, 90)).max() <= 4 and np.abs(img[1100, 100].astype(int) - (190, 190, 230)).max() <= 4


def test_a_photo_that_cannot_be_read_says_so(tmp_path, monkeypatch):
    (tmp_path / "broken.jpg").write_bytes(b"not a picture at all")
    with pytest.raises(media.FFmpegError, match="cannot read the photo broken.jpg"):
        media.photo_clip(tmp_path / "broken.jpg", tmp_path / "out" / "c1.mp4")
    assert not list((tmp_path / "out").glob("*")) if (tmp_path / "out").exists() else True
    # an iPhone's HEIC: OpenCV does not read it. Without macOS's `sips` the message says what to do
    photo(tmp_path / "real.jpg", 640, 480)
    (tmp_path / "phone.heic").write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    with pytest.raises(media.FFmpegError, match="HEIC"):
        media.read_photo(tmp_path / "phone.heic")
    # with `sips` (here a stand-in that hands back a JPEG) the photo is read through it
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "sips").write_text(f'#!/bin/sh\nfor a; do last="$a"; done\ncp "{tmp_path / "real.jpg"}" "$last"\necho "$@" > "{tmp_path / "asked.txt"}"\n')
    (tools / "sips").chmod((tools / "sips").stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}/usr/bin{os.pathsep}/bin")
    assert media.read_photo(tmp_path / "phone.heic").shape == (480, 640, 3)
    asked = (tmp_path / "asked.txt").read_text()
    assert "-s format jpeg" in asked and str(tmp_path / "phone.heic") in asked and "--out" in asked


def test_a_project_takes_photos_as_clips(home, footage, tmp_path):
    photo(tmp_path / "beach.jpg", 1200, 1600)
    p = Project.create("mix", [footage / "v.mp4", tmp_path / "beach.jpg"], "חופשה")
    clips = p.meta()["clips"]
    assert "photo" not in clips["c1"] and clips["c1"]["path"] == str((footage / "v.mp4").resolve())
    c2 = clips["c2"]
    assert c2["photo"] == str((tmp_path / "beach.jpg").resolve()) and c2["path"] == str((p.dir / "stills" / "c2.mp4").resolve())
    assert (c2["duration"], c2["display_w"], c2["display_h"], c2["has_audio"], c2["fps"]) == (60.0, 1200, 1600, False, 10.0)

    # the index: one frame of it, nothing to listen to or to look for, and Claude is told it is a photo
    logs = []
    entry = analyze_clip(p.dir / "work", "c2", c2, log=logs.append)
    assert len(entry["frames"]) == 1 and entry["transcript"] == [] and entry["scene_cuts"] == [] and len(entry["sheets"]) == 1
    assert logs == ["[c2] beach.jpg: a photo"]
    text = index_as_text({"language": "he", "clips": {"c2": entry}})
    assert "## Clip c2  (beach.jpg)" in text and "a PHOTO, 1200x1600 vertical" in text and "speech" not in text

    # photos added later: new clips after the last one; in the index too once the footage was analyzed
    photo(tmp_path / "food.png", 800, 600)
    assert p.add_photos([tmp_path / "food.png"]) == ["c3"] and not p.analyzed
    p.save_index({"language": "he", "clips": {"c2": entry}})
    photo(tmp_path / "view.jpg", 900, 600)
    assert p.add_photos([tmp_path / "view.jpg"]) == ["c4"]
    assert list(p.meta()["clips"]) == ["c1", "c2", "c3", "c4"] and (p.dir / "stills" / "c4.mp4").is_file()
    c4 = p.index()["clips"]["c4"]
    assert c4["photo"].endswith("view.jpg") and len(c4["frames"]) == 1 and (c4["display_w"], c4["display_h"]) == (900, 600)
    with pytest.raises(ValueError):
        p.add_photos([footage / "v.mp4"])
    assert list(p.meta()["clips"]) == ["c1", "c2", "c3", "c4"]


def photo_index(tmp_path) -> dict:
    base = {"scene_cuts": [], "silences": [], "frames": [], "sheets": [], "transcript": [], "has_audio": False, "transfer": "bt709"}
    return {"language": "he", "clips": {
        "c1": {**base, "path": str(tmp_path / "a.mp4"), "duration": 8.0, "display_w": 720, "display_h": 1280, "fps": 30.0},
        "c2": {**base, "path": str(tmp_path / "stills" / "c2.mp4"), "photo": str(tmp_path / "p.jpg"), "duration": 60.0,
               "display_w": 1200, "display_h": 1600, "fps": 10.0},
    }}


def test_claude_moves_a_photo_slowly(tmp_path):
    index = photo_index(tmp_path)
    zoom = lambda s: (s.zoom, s.zoom_amount, s.zoom_x, s.zoom_y)  # noqa: E731
    # a first edit that says nothing about the zoom of a photo: a slow push-in; other footage stays as it is
    first = sanitize(make_plan([seg("c1", 0, 2, keep_audio=False), seg("c2", 0, 3, keep_audio=False)], []), index)
    assert zoom(first.segments[0])[0] == "none" and zoom(first.segments[1]) == ("in", PHOTO_ZOOM, 0.5, 0.5)
    # what Claude does say is what counts: its own move, or none at all
    said = sanitize(make_plan([seg("c2", 0, 3, zoom="out", zoom_amount=1.2, zoom_x=0.3), seg("c2", 4, 6, zoom="none"),
                               seg("c2", 6, 8, zoom_amount=1.3)], []), index)
    assert zoom(said.segments[0]) == ("out", 1.2, 0.3, 0.5) and said.segments[1].zoom == "none" and zoom(said.segments[2]) == ("in", 1.3, 0.5, 0.5)
    # a change to the edit names what it changes: a photo keeps the move it had, also when the creator took it away
    mine = make_plan([seg("c2", 0, 3, zoom="out", zoom_amount=1.4, zoom_x=0.2, zoom_y=0.7), seg("c2", 4, 7)], [])
    ed = Editor(mine, index)
    assert ed.run("edit_segments", {"ids": ["all"], "end": 9.5, "look": "warm"})[1] is False
    assert zoom(ed.plan.segments[0]) == ("out", 1.4, 0.2, 0.7) and ed.plan.segments[1].zoom == "none"
    # a photo Claude adds to an edit moves in slowly, like one in a first edit
    assert ed.run("add_segment", {**seg("c2", 0, 2.5, keep_audio=False), "after": "end"})[1] is False
    assert zoom(ed.plan.segments[2]) == ("in", PHOTO_ZOOM, 0.5, 0.5)
    # a new opening leaves the photos after it as they are
    opening = HookOption.model_validate({"title": "פתיחה", "why": "חזק", "segments": [seg("c1", 0, 1.5, role="hook", keep_audio=False)], "overlay": None})
    swapped = apply_hook(make_plan([seg("c1", 2, 4, role="hook", keep_audio=False), seg("c2", 0, 3)], []), opening, index)
    assert [(x.clip_id, x.zoom) for x in swapped.segments] == [("c1", "none"), ("c2", "none")]
    # and an edit saved by hand is never given a zoom it does not have
    hand = sanitize(make_plan([seg("c2", 0, 3)], []), index, snap=False)
    assert hand.segments[0].zoom == "none"
    assert "PHOTO" in SYSTEM and "stands still" in " ".join(t["description"] for t in TOOLS)


def test_a_photo_in_the_reel_moves_as_the_plan_says(tmp_path):
    photo(tmp_path / "p.jpg", 1080, 1920)
    clip = tmp_path / "stills" / "c1.mp4"
    media.photo_clip(tmp_path / "p.jpg", clip)
    c = {"path": str(clip), "photo": str(tmp_path / "p.jpg"), "duration": 60.0, "display_w": 1080, "display_h": 1920, "fps": 10.0,
         "has_audio": False, "transfer": "bt709"}
    s = Segment.model_validate(seg("c1", 0, 2, keep_audio=False, zoom="in", zoom_amount=1.5, zoom_x=GREEN_AT[0], zoom_y=GREEN_AT[1]))
    logs = []
    render_segment(s, c, tmp_path / "shot.mp4", tmp_path, preview=True, log=logs.append)
    assert not logs, logs
    cap, frames = cv2.VideoCapture(str(tmp_path / "shot.mp4")), []
    while True:
        ok, img = cap.read()
        if not ok:
            break
        frames.append(img)
    assert len(frames) == 2 * FPS            # a picture of 10 frames a second plays at the reel's own pace
    # the whole photo at first; then the green square heads for where the zoom window puts it, a little every frame
    assert colour_xy(frames[0], "green") == pytest.approx(GREEN_AT, abs=0.006)
    xs = []
    for n in (0, 15, 30, 45, 59):
        x, y, w, h = Framing(1080, 1920, s).window(n / FPS, n / (len(frames) - 1))
        want = ((GREEN_AT[0] * 1080 - x) / w, (GREEN_AT[1] * 1920 - y) / h)
        got = colour_xy(frames[n], "green")
        assert got == pytest.approx(want, abs=0.006), (n, got, want)
        xs.append(got[0])
    assert xs == sorted(xs, reverse=True) and xs[0] - xs[-1] > 0.05


def wait_job(client, name, timeout=60.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/projects/{name}/job").json()
        if job and job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the job did not finish")


def test_photos_come_in_through_the_app(home, footage, tmp_path):
    server.JOBS.clear()
    server.PROXY.clear()
    client = TestClient(server.app, base_url="http://127.0.0.1:8765")
    photo(tmp_path / "beach.jpg", 1200, 1600)
    photo(tmp_path / "food.png", 800, 600)
    up = lambda f, kind: ("files", (f.name, f.read_bytes(), kind))  # noqa: E731
    # a new project from a video and a photo
    r = client.post("/api/projects", data={"name": "trip", "brief": "חופשה בים"}, files=[up(footage / "v.mp4", "video/mp4"), up(tmp_path / "beach.jpg", "image/jpeg")])
    assert r.status_code == 200, r.text
    info = client.get("/api/projects/trip").json()["clip_info"]
    assert (info["c1"]["file"], info["c1"]["photo"]) == ("v.mp4", False)
    assert (info["c2"]["file"], info["c2"]["photo"], info["c2"]["duration"], info["c2"]["has_audio"]) == ("beach.jpg", True, 60.0, False)
    # photos are added to footage that was analyzed, and not while something is running
    assert client.post("/api/projects/trip/photos", files=[up(tmp_path / "food.png", "image/png")]).status_code == 409
    assert client.post("/api/projects/trip/analyze").status_code == 200
    assert wait_job(client, "trip")["status"] == "done"
    idx = client.get("/api/projects/trip/index").json()["clips"]
    assert (idx["c2"]["file"], idx["c2"]["photo"], len(idx["c2"]["frames"]), idx["c2"]["lines"]) == ("beach.jpg", True, 1, [])
    assert idx["c1"]["photo"] is False and len(idx["c1"]["frames"]) > 1
    server.JOBS["trip"] = server.Job("trip", "revise")
    assert client.post("/api/projects/trip/photos", files=[up(tmp_path / "food.png", "image/png")]).status_code == 409
    server.JOBS.clear()
    r = client.post("/api/projects/trip/photos", files=[up(tmp_path / "food.png", "image/png"), up(tmp_path / "beach.jpg", "image/jpeg")])
    assert r.status_code == 200 and r.json() == {"clips": ["c3", "c4"]}, r.text
    idx = client.get("/api/projects/trip/index").json()["clips"]
    assert [idx[c]["file"] for c in ("c3", "c4")] == ["food.png", "beach_1.jpg"] and (idx["c3"]["display_w"], idx["c3"]["display_h"]) == (800, 600)
    assert client.get(idx["c3"]["frames"][0]["url"]).status_code == 200
    assert client.get("/clip/trip/c3").status_code == 200                      # its clip is served like any footage
    # what is not a photo is refused, and so is a photo that cannot be read; the footage stays as it was
    bad = client.post("/api/projects/trip/photos", files=[up(footage / "v.mp4", "video/mp4")])
    assert bad.status_code == 400 and "תמונה" in bad.json()["detail"]
    (tmp_path / "broken.jpg").write_bytes(b"nothing")
    bad = client.post("/api/projects/trip/photos", files=[up(tmp_path / "broken.jpg", "image/jpeg")])
    assert bad.status_code == 400 and "לא הצלחתי לקרוא" in bad.json()["detail"]
    assert list(client.get("/api/projects/trip").json()["clip_info"]) == ["c1", "c2", "c3", "c4"]
    # the live view gets a light copy of a photo's clip as of any other
    end = time.time() + 60
    while time.time() < end:
        live = client.get("/api/projects/trip/live").json()
        if all(c["ready"] or c["error"] for c in live["clips"].values()):
            break
        time.sleep(0.1)
    assert live["clips"]["c3"]["ready"] and not live["clips"]["c3"]["error"]
    server.JOBS.clear()
    server.PROXY.clear()


def test_a_photo_after_a_clip_keeps_its_colours_through_a_dissolve(tmp_path):
    """A photo's clip says what its colours are (bt709), a phone's file often says nothing. From ffmpeg 7.1 on, the
    filter that dissolves one shot into the next converted the photo because the two disagreed, and it came out
    paler than the same photo standing alone. The join gives every shot the same labels, and the pictures go
    through as they are."""
    from reelcut import render
    ff = ["ffmpeg", "-y", "-v", "error"]
    subprocess.run(ff + ["-f", "lavfi", "-i", "testsrc2=s=1080x1920:d=3:r=30", "-c:v", "libx264", "-preset", "ultrafast",
                         "-pix_fmt", "yuv420p", "-an", str(tmp_path / "phone.mp4")], check=True)
    assert media.colour_labels(tmp_path / "phone.mp4") == "colorspace=unknown:color_primaries=unknown:color_trc=unknown"
    photo(tmp_path / "p.jpg", 1080, 1920)
    media.photo_clip(tmp_path / "p.jpg", tmp_path / "stills" / "c2.mp4")
    assert "color_primaries=bt709" in media.colour_labels(tmp_path / "stills" / "c2.mp4")
    clips = {"c1": {"path": str(tmp_path / "phone.mp4"), "duration": 3.0, "display_w": 1080, "display_h": 1920, "fps": 30.0,
                    "has_audio": False, "transfer": "bt709"},
             "c2": {"path": str(tmp_path / "stills" / "c2.mp4"), "photo": str(tmp_path / "p.jpg"), "duration": 60.0,
                    "display_w": 1080, "display_h": 1920, "fps": 10.0, "has_audio": False, "transfer": "bt709"}}
    plan = make_plan([seg("c1", 0, 2, keep_audio=False, transition="fade", transition_duration=0.4),
                      seg("c2", 0, 2, keep_audio=False)], [])
    parts = []
    for k, s in enumerate(plan.segments):
        parts.append(tmp_path / f"s{k}.mov")
        render_segment(s, clips[s.clip_id], parts[-1], tmp_path, preview=True, intermediate=True)
    body = render._join(plan, parts, [12, 0], tmp_path, preview=True)
    # the stored values (Y, U, V), not a decoder's RGB: a decoder reads the same values by what the file says they are
    alone, joined = yuv(parts[1], 50), yuv(body, 60 - 12 + 50)
    for a, j in zip(quarters(alone), quarters(joined)):
        assert np.abs(np.array(a) - np.array(j)).max() <= 3, (a, j)


def yuv(path, n):
    """Frame n as it is stored: (h, w, 3) of Y, U and V, U and V at full size."""
    w, h = stream(path)[0]["width"], stream(path)[0]["height"]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"select=eq(n\\,{n})", "-fps_mode", "passthrough",
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"], capture_output=True, check=True).stdout
    y = np.frombuffer(raw[:w * h], np.uint8).reshape(h, w)
    u = np.frombuffer(raw[w * h:w * h * 5 // 4], np.uint8).reshape(h // 2, w // 2).repeat(2, 0).repeat(2, 1)
    v = np.frombuffer(raw[w * h * 5 // 4:w * h * 3 // 2], np.uint8).reshape(h // 2, w // 2).repeat(2, 0).repeat(2, 1)
    return np.dstack([y, u, v])
