"""The hand-off to CapCut (capcut.py): the rough cut with only the cuts, and an .srt that lands on it.

Nobody here has CapCut to try the files in, so the tests stand in for it: the .srt is read by a
strict SubRip reader, and its lines are measured against the sound of the rendered rough cut.
"""
import re
import subprocess
import time
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from reelcut import capcut, media
from reelcut.capcut import FOLDER, file_stem, make, rough_key, rough_plan, srt_text
from reelcut.captions import RLM, output_words
from reelcut.render import FPS
from reelcut.web import server

from conftest import ff, footage_clips, make_plan, needs_ffmpeg, red_x, seg

API = "/api/projects/demo"
POLISHED = dict(transition="fade", transition_duration=0.5, zoom="punch", zoom_amount=1.6, look="bw", volume=0.5,
                levels=[{"t": 0.5, "v": 0.3}, {"t": 1.5, "v": 1.0}])


def polished_plan():
    """The demo edit with everything the polish tab can add to it."""
    return make_plan([seg("c1", 0.4, 2.05, role="hook", reframe="left", speed=1.5, **POLISHED),
                      seg("c2", 1.0, 3.0, role="broll", keep_audio=False, look="warm"),
                      seg("c1", 4.7, 6.4, role="payoff", volume=0.0)],
                     captions=True, fade_in=True, fade_out=True, music_start=3.0,
                     music_levels=[{"t": 1.0, "v": 0.5}],
                     sounds=[{"file": "ding.m4a", "at": 1.0}],
                     layers=[{"kind": "image", "image": "logo.png", "end": 1.0}])


# ----------------------------------------------------------------------------- the edit with only the cuts
def test_the_rough_cut_keeps_the_cuts_and_nothing_of_the_polish():
    plan = polished_plan()
    before = plan.model_dump()
    r = rough_plan(plan)
    assert plan.model_dump() == before                                     # the reel itself is left as it was
    assert [(s.clip_id, s.start, s.end, s.role) for s in r.segments] == [(s.clip_id, s.start, s.end, s.role) for s in plan.segments]
    assert [s.reframe for s in r.segments] == ["left", "auto", "auto"]     # the framing the creator chose stays
    for s in r.segments:
        assert (s.speed, s.transition, s.zoom, s.zoom_amount, s.zooms, s.look, s.volume, s.levels) == (
            1.0, "cut", "none", 1.15, [], "none", 1.0, [])
    assert [s.keep_audio for s in r.segments] == [True, False, False]      # a shot silenced by hand stays silent
    assert (r.overlays, r.layers, r.sounds, r.captions, r.fade_in, r.fade_out, r.music_start, r.music_levels) == (
        [], [], [], False, False, False, 0.0, [])
    assert r.duration() == pytest.approx(1.65 + 2.0 + 1.7)                 # every shot at normal speed, cut to cut
    # the voice switches mend the raw sound, so they stay
    plan.clean_voice = plan.even_voice = True
    assert rough_plan(plan).clean_voice and rough_plan(plan).even_voice


def test_its_key_changes_with_the_cuts_and_not_with_the_polish(index):
    plain = make_plan([seg("c1", 0.4, 2.05), seg("c2", 1.0, 3.0, keep_audio=False), seg("c1", 4.7, 6.4)], [], captions=False)
    key = rough_key(plain, index, {})
    polished = plain.model_copy(deep=True)
    for s in polished.segments:
        for k, v in POLISHED.items():
            if k != "volume":
                setattr(s, k, v)
    polished.captions, polished.fade_in = True, True
    polished.overlays = make_plan().overlays
    assert rough_key(polished, index, {}) == key
    assert rough_key(plain, index, {"music": "song.mp3", "font": "Assistant"}) == key

    def changed(fn, meta=None, idx=None):
        p = plain.model_copy(deep=True)
        fn(p)
        return rough_key(p, idx or index, meta or {}) != key

    assert changed(lambda p: setattr(p.segments[0], "end", 1.9))                  # a trim
    assert changed(lambda p: p.segments.reverse())                                # the order
    assert changed(lambda p: setattr(p.segments[0], "reframe", "right"))          # a framing
    assert changed(lambda p: setattr(p, "clean_voice", True))                     # the voice switches
    assert changed(lambda p: setattr(p.segments[0], "volume", 0.0))               # a shot silenced
    fixed = {**index, "clips": {**index["clips"], "c1": {**index["clips"]["c1"], "transcript": [
        {**ln, "words": [{**w, "word": "שלום!" if w["word"] == "שלום" else w["word"]} for w in ln["words"]]}
        for ln in index["clips"]["c1"]["transcript"]]}}}
    assert changed(lambda p: None, idx=fixed)                                     # a subtitle word fixed by hand
    # the item a tracked shot follows, and only for a shot that follows one
    assert not changed(lambda p: None, meta={"targets": {"c1": {"x": 0.5}}})
    tracked = plain.model_copy(deep=True)
    tracked.segments[0].reframe = "track"
    assert rough_key(tracked, index, {"targets": {"c1": {"x": 0.5}}}) != rough_key(tracked, index, {"targets": {"c1": {"x": 0.6}}})


# ----------------------------------------------------------------------------- the subtitles
SRT_BLOCK = re.compile(r"(\d+)\r\n(\d\d):(\d\d):(\d\d),(\d\d\d) --> (\d\d):(\d\d):(\d\d),(\d\d\d)\r\n([^\r\n]+)\r\n")


def read_srt(text: str):
    """A strict SubRip reader: what an app that is fussy about the format would accept, or an error."""
    assert not text.startswith("﻿") and "\n" not in text.replace("\r\n", "")   # no BOM, every line ends in CRLF
    blocks = text.split("\r\n\r\n")
    assert blocks[-1] == "", "the file ends with a blank line"
    out = []
    for n, b in enumerate(blocks[:-1], 1):
        m = SRT_BLOCK.fullmatch(b + "\r\n")
        assert m, repr(b)
        g = m.groups()
        assert int(g[0]) == n                                                     # numbered 1, 2, 3…
        t = lambda h, mi, s, ms: int(h) * 3600 + int(mi) * 60 + int(s) + int(ms) / 1000   # noqa: E731
        out.append((t(*g[1:5]), t(*g[5:9]), g[9]))
    for (a, b, _), (c, _, _) in zip(out, out[1:]):
        assert a < b <= c                                                         # in order, never two at once
    return out


def test_the_subtitles_are_strict_subrip_and_read_right_to_left(index):
    plan = rough_plan(make_plan())
    text = srt_text(plan, index, plan.duration())
    text.encode("utf-8")
    lines = read_srt(text)
    assert lines[-1][1] <= plan.duration() + 1e-9
    words = [w["word"] for w in output_words(plan, index)]
    assert " ".join(t.strip(RLM) for _, _, t in lines).split() == words          # every word once, in order
    assert all(t.startswith(RLM) and t.endswith(RLM) and t.count(RLM) == 2 for _, _, t in lines)
    assert all(len(t.strip(RLM).split()) <= capcut.SRT_WORDS for _, _, t in lines)
    starts = [w["start"] for w in output_words(plan, index)]
    assert all(min(abs(a - s) for s in starts) < 0.0006 for a, _, _ in lines)    # a line starts with its first word
    # a line in English needs no marks; no speech, no subtitles
    eng = {**index, "clips": {**index["clips"], "c1": {**index["clips"]["c1"], "transcript": [
        {"start": 0.5, "end": 0.9, "text": "", "words": [{"start": 0.5, "end": 0.9, "word": "Hello"}]}]}}}
    assert read_srt(srt_text(plan, eng))[0][2] == "Hello"
    assert srt_text(rough_plan(make_plan([seg("c2", 0, 2, keep_audio=False)], [])), index) == ""


def test_file_names_come_from_the_title():
    assert file_stem("סקירה: אוזניות / 2026?", "demo") == "סקירה אוזניות 2026"
    assert file_stem("  ...  ", "demo") == "demo" and len(file_stem("א" * 200, "demo")) == 60


# ----------------------------------------------------------------------------- the video (needs ffmpeg)
def beeping_clip(folder, length=24.0, step=0.4):
    """A dark clip that beeps (and says a word, ending a sentence) every `step` seconds, as in test_media."""
    sr = 48000
    starts = np.arange(0.2, length - 0.5, step)
    x = np.zeros(int(sr * length), dtype=np.float32)
    n = int(0.06 * sr)
    for t in starts:
        i = int(round(t * sr))
        x[i:i + n] += 0.6 * np.sin(2 * np.pi * 1000 * np.arange(n) / sr)
    with wave.open(str(folder / "a.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    src = folder / "src.mp4"
    ff("-f", "lavfi", "-i", f"color=c=0x101418:s=640x360:d={length}:r=30", "-i", str(folder / "a.wav"),
       "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(src))
    words = [{"start": round(float(t), 3), "end": round(float(t) + 0.3, 3), "word": f"מילה{k}."} for k, t in enumerate(starts)]
    return {"language": "he", "clips": {"c1": {
        "path": str(src), "duration": length, "display_w": 640, "display_h": 360, "fps": 30.0, "has_audio": True,
        "transfer": "bt709", "transcript": [{"start": 0.2, "end": length, "text": "", "words": words}]}}}


def beeps_in(path, sr=48000):
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    env = np.convolve(np.abs(np.frombuffer(pcm, dtype="<i2") / 32768.0), np.ones(96) / 96, mode="same")
    on = np.where((env[1:] > 0.25 * env.max()) & (env[:-1] <= 0.25 * env.max()))[0] / sr
    return on[np.insert(np.diff(on) > 0.15, 0, True)]


def lufs(path) -> float:
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(err.rsplit("I:", 1)[1].split("LUFS")[0])


@needs_ffmpeg
def test_the_subtitles_land_on_the_words_of_the_rough_cut(tmp_path):
    """Ten shots that start and end between frames, with every kind of polish on them: in the rough
    cut each subtitle line starts on the beep of its word, at the end as much as at the start."""
    index = beeping_clip(tmp_path)
    shots = [seg("c1", 0.137 + 2.1 * k, 0.137 + 2.1 * k + 1.73, speed=1.25 if k % 2 else 1.0,
                 transition="fade" if k % 4 == 1 else "cut", zoom="punch" if k % 3 == 0 else "none") for k in range(10)]
    plan = make_plan(shots, captions=True, fade_in=True)
    res = make(plan, index, tmp_path / "p", "בדיקה", log=lambda m: None)
    video, srt = res["video"], res["srt"]
    assert (video.name, srt.name, video.parent.name) == ("בדיקה.mp4", "בדיקה.srt", FOLDER)
    info = media.probe(video)
    rough = rough_plan(plan)
    assert (info.width, info.height, info.fps) == (1080, 1920, FPS) and info.has_audio
    assert round(info.duration * FPS) == round(rough.duration() * FPS) == round(10 * 1.73 * FPS)   # every shot whole, cut to cut
    lines = read_srt(srt.read_bytes().decode("utf-8"))
    assert len(lines) > 30 and res["lines"] == len(lines) and lines[-1][1] <= info.duration + 1e-3
    beeps = beeps_in(video)
    off = np.array([beeps[np.abs(beeps - a).argmin()] - a for a, _, _ in lines])
    assert np.abs(off).max() < 0.03, off.round(3)                                  # on the word, within a frame or so
    assert abs(off[-5:].mean() - off[:5].mean()) < 0.012                           # and nothing adds up along the reel
    # the picture is the footage, with no text or subtitles drawn on it: the dark frame stays dark everywhere
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", "select=not(mod(n\\,15)),scale=108:192",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 192 * 108)
    assert frames.max() < 60 and frames[0].mean() > 10                            # nothing bright, and no fade from black
    assert lufs(video) == pytest.approx(-14, abs=1.0)                              # Instagram's level

    # once made, the files are kept: the next pair gets a new name, so a CapCut project that uses them is safe
    res2 = make(make_plan(shots[:2], []), index, tmp_path / "p", "בדיקה", log=lambda m: None)
    assert res2["video"].name == "בדיקה 2.mp4" and video.is_file() and srt.is_file()


@needs_ffmpeg
def test_the_rough_cut_has_no_zoom_and_no_colour_look(footage, tmp_path):
    clips = footage_clips(footage)
    base = {"scene_cuts": [], "silences": [], "frames": [], "sheets": [], "transcript": []}
    index = {"language": "he", "clips": {cid: {**base, **c} for cid, c in clips.items()}}

    def square(plan):
        res = make(plan, index, tmp_path / "p", "x", log=lambda m: None)
        assert res["srt"] is None                                                   # no speech, no subtitle file
        img = subprocess.run(["ffmpeg", "-v", "error", "-i", str(res["video"]), "-vf", "select=eq(n\\,15)", "-fps_mode", "passthrough",
                              "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, check=True).stdout
        import cv2
        frame = cv2.imdecode(np.frombuffer(img, np.uint8), cv2.IMREAD_COLOR)
        red = (frame[:, :, 2] > 150) & (frame[:, :, 1] < 80) & (frame[:, :, 0] < 80)
        return red.sum(), red_x(frame)

    plain_area, plain_x = square(make_plan([seg("c1", 0.4, 1.6, keep_audio=False)], []))
    area, x = square(make_plan([seg("c1", 0.4, 1.6, keep_audio=False, zoom="punch", zoom_amount=2.0, look="bw")], []))
    assert plain_area > 1000 and area == pytest.approx(plain_area, rel=0.05) and x == pytest.approx(plain_x, abs=0.01)


# ----------------------------------------------------------------------------- through the HTTP API
def wait_job(client, timeout=30.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(API + "/job").json()
        if job and job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the job did not finish")


@pytest.fixture
def client(project, monkeypatch):
    """The demo project, with the rendering itself left out: `make` writes small stand-in files."""
    made = []

    def fake_make(plan, index, proj, title, log=print, targets=None):
        made.append((plan, title))
        folder = proj.resolve() / FOLDER
        folder.mkdir(exist_ok=True)
        stem = capcut._free_stem(folder, file_stem(title, proj.name))
        (folder / f"{stem}.mp4").write_bytes(b"video")
        (folder / f"{stem}.srt").write_bytes(srt_text(rough_plan(plan), index).encode("utf-8"))
        return {"video": folder / f"{stem}.mp4", "srt": folder / f"{stem}.srt", "lines": 1}

    monkeypatch.setattr(capcut, "make", fake_make)
    server.JOBS.clear()
    c = TestClient(server.app, base_url="http://127.0.0.1:8765")
    c.made = made
    yield c
    server.JOBS.clear()


def test_the_files_for_capcut_through_the_api(client, project):
    d = client.get(API).json()
    assert "capcut" not in d["outputs"] and d["capcut_key"]
    assert client.post(API + "/capcut/open").status_code == 404                     # nothing to open yet
    client.put(API + "/settings", json={"title": "סקירה: אוזניות"})
    client.post(API + "/capcut")
    assert wait_job(client)["status"] == "done"
    d = client.get(API).json()
    out, srt = d["outputs"]["capcut"], d["outputs"]["capcut_srt"]
    assert out["name"] == "סקירה אוזניות.mp4" and srt["name"] == "סקירה אוזניות.srt"
    assert out["key"] == d["capcut_key"]                                            # up to date
    assert client.get(out["url"]).content == b"video" and "שלום" in client.get(srt["url"]).content.decode("utf-8")
    assert client.made[0][1] == "סקירה: אוזניות"
    # a change on the polish tab leaves the files up to date; a decision does not
    plan = project.plan().model_dump()
    plan["segments"][0]["look"], plan["captions"] = "warm", True
    r = client.put(API + "/plan", json=plan).json()
    assert r["capcut_key"] == out["key"] and r["render_key"] != d["render_key"]
    r = client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 1.6, "end": 2.0}).json()
    assert r["capcut_key"] != out["key"] and r["capcut_key"] == client.get(API).json()["capcut_key"]
    # made again: a new pair beside the old one, which stays for a CapCut project that uses it
    client.post(API + "/capcut")
    wait_job(client)
    d = client.get(API).json()
    assert d["outputs"]["capcut"]["name"] == "סקירה אוזניות 2.mp4" and d["outputs"]["capcut"]["key"] == d["capcut_key"]
    assert (project.dir / FOLDER / "סקירה אוזניות.mp4").is_file()


def test_the_folder_opens_in_the_file_manager(client, project, monkeypatch):
    client.post(API + "/capcut")
    wait_job(client)
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: calls.append(cmd))
    video = (project.dir / FOLDER / "demo.mp4").resolve()
    for platform, cmd in (("darwin", ["open", "-R", str(video)]), ("win32", ["explorer", f"/select,{video}"]),
                          ("linux", ["xdg-open", str(video.parent)])):
        monkeypatch.setattr(server, "_platform", lambda: platform)
        r = client.post(API + "/capcut/open").json()
        assert r == {"opened": True, "folder": str(video.parent)} and calls[-1] == cmd

    def missing(cmd, **kw):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(subprocess, "Popen", missing)
    assert client.post(API + "/capcut/open").json()["opened"] is False             # the page then says where the files are


# ----------------------------------------------------------------------------- the command line
def test_the_command_line_makes_the_files_for_capcut(project, monkeypatch):
    from typer.testing import CliRunner

    from reelcut import cli

    calls = []

    def fake_make(plan, index, proj, title, log=print, targets=None):
        calls.append(title)
        folder = proj.resolve() / FOLDER
        folder.mkdir(exist_ok=True)
        (folder / "demo.mp4").write_bytes(b"v")
        return {"video": folder / "demo.mp4", "srt": None, "lines": 0}

    monkeypatch.setattr(capcut, "make", fake_make)
    r = CliRunner().invoke(cli.app, ["capcut", "demo"])
    assert r.exit_code == 0, r.output
    assert "Rough cut for CapCut" in r.output and "No speech" in r.output and calls == ["demo"]
    assert project.meta()["capcut"]["video"] == f"{FOLDER}/demo.mp4"
    r = CliRunner().invoke(cli.app, ["capcut", "demo"])
    assert "Up to date" in r.output and calls == ["demo"]                          # nothing changed: nothing made again


def test_a_reel_sent_to_capcut_is_learned_from(client, project, monkeypatch):
    """What the creator decided in a reel counts once it leaves reelcut, also when it goes on in CapCut."""
    from reelcut import profile

    calls = []
    monkeypatch.setattr(profile, "learn", lambda projects, p=None, force=False: calls.append(p.name))
    client.post(API + "/capcut")
    wait_job(client)
    end = time.time() + 5
    while not calls and time.time() < end:   # it runs after the job, in the background
        time.sleep(0.02)
    assert calls == ["demo"]
    profile.save({**profile.load(), "enabled": False})   # learning switched off on the style page
    client.post(API + "/capcut")
    wait_job(client)
    time.sleep(0.3)
    assert calls == ["demo"]
