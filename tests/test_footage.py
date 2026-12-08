"""Raw footage that comes in while the reel is already being edited: videos added to a project
(photos are in test_photos.py). The transcription is replaced by fixed words."""
import time

import pytest
from fastapi.testclient import TestClient

from reelcut import analyze
from reelcut.analyze import index_as_text
from reelcut.project import Project
from reelcut.web import server

from conftest import make_plan, needs_ffmpeg, seg

pytestmark = needs_ffmpeg

SAID = [{"start": 0.5, "end": 1.5, "text": "שלום לכולם", "words": [
    {"word": "שלום", "start": 0.5, "end": 0.9, "prob": 0.9}, {"word": "לכולם", "start": 1.0, "end": 1.5, "prob": 0.9}]}]


@pytest.fixture
def heard(monkeypatch):
    """Every clip with sound "says" the same two words."""
    monkeypatch.setattr(analyze, "transcribe", lambda wav, language, model=None: [dict(s) for s in SAID])


def wait_job(client, name, timeout=60.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/projects/{name}/job").json()
        if job and job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the job did not finish")


def test_a_project_takes_more_footage(home, footage, heard):
    p = Project.create("trip", [footage / "v.mp4"], "חופשה")
    # before the footage was analyzed the new clip is only listed
    assert p.add_clips([footage / "z.mp4"]) == ["c2"] and not p.analyzed
    analyze.analyze_project(p.dir, p.meta()["clips"], log=lambda m: None)
    key = p.render_key(make_plan([seg("c1", 0, 2)]))
    logs = []
    assert p.add_clips([footage / "h.mp4", footage / "v.mp4"], log=logs.append) == ["c3", "c4"]
    m, idx = p.meta(), p.index()
    assert list(m["clips"]) == list(idx["clips"]) == ["c1", "c2", "c3", "c4"]
    c3 = idx["clips"]["c3"]
    assert c3["path"] == str((footage / "h.mp4").resolve()) and c3["has_audio"] and len(c3["frames"]) > 1 and c3["sheets"]
    assert [w["word"] for w in c3["transcript"][0]["words"]] == ["שלום", "לכולם"]
    assert idx["clips"]["c4"]["transcript"] == [] and len(idx["clips"]["c1"]["frames"]) > 1      # what was there stays
    assert any("transcribing" in line for line in logs) and any(line.startswith("[c4]") for line in logs)
    assert "## Clip c3  (h.mp4)" in index_as_text(idx) and "שלום" in index_as_text(idx)        # Claude is told about it
    # an edit made before keeps its fingerprint; one that brings every voice to one level does not, since
    # the new speech can move that level
    assert p.render_key(make_plan([seg("c1", 0, 2)])) == key and m["added"] == 1
    even = make_plan([seg("c1", 0, 2)], even_voice=True)
    was = p.render_key(even)
    assert p.add_clips([footage / "z.mp4"]) == ["c5"] and p.meta()["added"] == 1 and p.render_key(even) == was   # no sound in it
    assert p.add_clips([footage / "h.mp4"]) == ["c6"] and p.meta()["added"] == 2 and p.render_key(even) != was
    assert p.render_key(make_plan([seg("c1", 0, 2)])) == key


def test_new_footage_that_fails_leaves_the_project_as_it_was(home, footage, tmp_path, heard, monkeypatch):
    p = Project.create("trip", [footage / "v.mp4"], "חופשה")
    analyze.analyze_project(p.dir, p.meta()["clips"], log=lambda m: None)
    before = (p.meta(), p.index())
    (tmp_path / "broken.mp4").write_bytes(b"not a video")
    with pytest.raises(Exception):
        p.add_clips([footage / "z.mp4", tmp_path / "broken.mp4"])
    monkeypatch.setattr(analyze, "transcribe", lambda *a, **k: 1 / 0)     # the transcription breaks down half way
    with pytest.raises(ZeroDivisionError):
        p.add_clips([footage / "z.mp4", footage / "h.mp4"])
    assert (p.meta(), p.index()) == before
    monkeypatch.setattr(analyze, "transcribe", lambda *a, **k: [])
    assert p.add_clips([footage / "h.mp4"]) == ["c2"]                      # and the next try takes the same place


def test_videos_come_in_through_the_app(home, footage, tmp_path, heard):
    server.JOBS.clear()
    server.PROXY.clear()
    client = TestClient(server.app, base_url="http://127.0.0.1:8765")
    up = lambda f, kind="video/mp4": ("files", (f.name, f.read_bytes(), kind))  # noqa: E731
    assert client.post("/api/projects", data={"name": "trip", "brief": "חופשה בים"}, files=[up(footage / "v.mp4")]).status_code == 200
    add = "/api/projects/trip/footage"
    # only to footage that was analyzed, and not while something else is running
    assert client.post(add, files=[up(footage / "h.mp4")]).status_code == 409
    assert client.post("/api/projects/trip/analyze").status_code == 200
    assert wait_job(client, "trip")["status"] == "done"
    server.JOBS["trip"] = server.Job("trip", "render")
    assert client.post(add, files=[up(footage / "h.mp4")]).status_code == 409
    server.JOBS.clear()
    media = sorted(f.name for f in (home / "trip" / "media").iterdir())
    # what is not a video is refused before any work, and nothing of it is kept
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / "broken.mp4").write_bytes(b"not a video")
    bad = client.post(add, files=[up(tmp_path / "notes.txt", "text/plain")])
    assert bad.status_code == 400 and "וידאו" in bad.json()["detail"]
    bad = client.post(add, files=[up(footage / "z.mp4"), up(tmp_path / "broken.mp4")])
    assert bad.status_code == 400 and "לא הצלחתי לקרוא" in bad.json()["detail"]
    assert sorted(f.name for f in (home / "trip" / "media").iterdir()) == media and client.get("/api/projects/trip/job").json() is None
    # the work is a job: it reports what it does, and the clips are there when it is done
    r = client.post(add, files=[up(footage / "h.mp4"), up(footage / "v.mp4")])
    assert r.status_code == 200 and r.json()["kind"] == "footage", r.text
    job = wait_job(client, "trip")
    assert job["status"] == "done" and job["logs"][0] == "מנתח את החומר החדש (2 קבצים)" and job["logs"][-1] == "החומר החדש נוסף לחומר הגלם"
    assert "מתמלל את הדיבור…" in job["logs"]
    info = client.get("/api/projects/trip").json()["clip_info"]
    assert [(c, info[c]["file"], info[c]["has_audio"]) for c in info] == [("c1", "v.mp4", False), ("c2", "h.mp4", True), ("c3", "v_1.mp4", False)]
    idx = client.get("/api/projects/trip/index").json()["clips"]
    assert [w["word"] for w in idx["c2"]["words"]] == ["שלום", "לכולם"] and len(idx["c2"]["frames"]) > 1 and idx["c2"]["photo"] is False
    assert client.get(idx["c2"]["frames"][0]["url"]).status_code == 200 and client.get("/clip/trip/c2").status_code == 200
    # and the live view gets its light copy
    end = time.time() + 60
    while time.time() < end:
        live = client.get("/api/projects/trip/live").json()
        if all(c["ready"] or c["error"] for c in live["clips"].values()):
            break
        time.sleep(0.1)
    assert live["clips"]["c2"]["ready"] and not live["clips"]["c2"]["error"]
    server.JOBS.clear()
    server.PROXY.clear()
