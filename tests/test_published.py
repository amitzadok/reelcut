"""The videos the creator already published (published.py): measured once on this computer, and the folder they
are in, through the HTTP API. On made-up videos (grey pictures with a tone for a voice); the transcription is a
stand-in that hears a word wherever the tone plays."""
import time

import pytest
from fastapi.testclient import TestClient

from reelcut import analyze, profile, published
from reelcut.web import server

from conftest import ff, needs_ffmpeg, talking_clip


@pytest.fixture
def heard(monkeypatch):
    """The transcription: the words of conftest.talking_clip (one every 0.8s), and how many times it was asked."""
    calls = []

    def fake(wav, language, model):
        calls.append(wav)
        return [{"start": 0.0, "end": 3.6, "text": "", "words": [
            {"start": round(0.8 * k, 2), "end": round(0.8 * k + 0.4, 2), "word": f"מילה{k}"} for k in range(5)]}]

    monkeypatch.setattr(analyze, "transcribe", fake)
    return calls


@needs_ffmpeg
def test_a_published_video_is_measured_once(home, tmp_path, heard):
    folder = tmp_path / "exports"
    folder.mkdir()
    talking_clip(folder / "first.mp4", 0.3, 0.01, 1)
    (folder / "notes.txt").write_text("not a video")
    data = published.refresh(folder, log=lambda m: None)
    (vid, v), = data["videos"].items()
    assert v["file"] == "first.mp4" and v["length_s"] == pytest.approx(4.0, abs=0.1) and v["cuts"] == 0
    assert v["avg_shot_s"] == v["length_s"] and v["first_cut_s"] is None
    assert v["speech_share"] == 0.9                       # 0-3.6s: words with short breaths between them are one stretch
    assert v["opening_words"] == "מילה0 מילה1 מילה2 מילה3" and v["first_word_s"] == 0.0
    assert published.strip_path(vid).is_file() and len(heard) == 1
    # a second look: only what is new is measured, and a video that is gone is forgotten
    ff("-f", "lavfi", "-i", "color=c=gray:s=180x320:d=3:r=30", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
       str(folder / "second.mp4"))                       # a video without sound
    data = published.refresh(folder, log=lambda m: None)
    assert len(data["videos"]) == 2 and len(heard) == 1   # nothing to hear in the second one, and the first is known
    second = next(v for v in data["videos"].values() if v["file"] == "second.mp4")
    assert second["speech_share"] == 0 and second["opening_words"] == ""
    (folder / "first.mp4").unlink()
    data = published.refresh(folder, log=lambda m: None)
    assert [v["file"] for v in data["videos"].values()] == ["second.mp4"] and not published.strip_path(vid).exists()
    assert [v["file"] for v in published.videos()] == ["second.mp4"]


@needs_ffmpeg
def test_a_silent_video_measured_first_has_somewhere_to_put_its_pictures(home, tmp_path, heard):
    folder = tmp_path / "exports"
    folder.mkdir()
    ff("-f", "lavfi", "-i", "color=c=gray:s=180x320:d=3:r=30", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
       str(folder / "silent.mp4"))
    assert not (home / "published").exists()
    data = published.refresh(folder, log=lambda m: None)
    (vid, v), = data["videos"].items()
    assert "error" not in v and v["length_s"] == pytest.approx(3.0, abs=0.1) and published.strip_path(vid).is_file()
    assert not heard                                      # nothing to hear


def test_the_folder_through_the_api(home, tmp_path, monkeypatch):
    server.JOBS.clear()
    client = TestClient(server.app, base_url="http://127.0.0.1:8765")
    folder = tmp_path / "exports"
    folder.mkdir()
    for n in ("a.mp4", "b.MOV"):
        (folder / n).write_bytes(b"x")
    measured, learned = [], []

    def fake_measure(src, vid, language="he", whisper_model=None):
        measured.append(src.name)
        if src.name == "b.MOV":
            raise RuntimeError("broken file")
        return {"file": src.name, "path": str(src), "length_s": 20.0, "cuts": 8, "avg_shot_s": 2.2, "first_cut_s": 1.0,
                "speech_share": 0.7, "words_per_min": 150, "opening_words": "שלום", "first_word_s": 0.1, "measured": 1.0}

    monkeypatch.setattr(published, "measure", fake_measure)
    monkeypatch.setattr(profile, "learn", lambda projects, p=None, force=False: learned.append(1) or {"updated": time.time()})
    monkeypatch.setattr(published, "pick_folder", lambda: str(folder))
    assert client.get("/api/published").json() == {"folder": None, "scanned": None, "videos": [], "job": None}
    assert client.post("/api/published/pick").json() == {"folder": str(folder)}
    assert client.post("/api/published", json={}).status_code == 400                         # no folder yet
    assert client.post("/api/published", json={"folder": str(tmp_path / "nowhere")}).status_code == 400
    empty = tmp_path / "empty"
    empty.mkdir()
    assert "אין בתיקייה" in client.post("/api/published", json={"folder": str(empty)}).json()["detail"]

    client.post("/api/published", json={"folder": f'"{folder}"'})                          # pasted with its quotes
    end = time.time() + 10
    while (job := client.get("/api/published").json()["job"])["status"] == "running" and time.time() < end:
        time.sleep(0.02)
    view = client.get("/api/published").json()
    assert job["status"] == "done" and view["folder"] == str(folder) and sorted(measured) == ["a.mp4", "b.MOV"]
    assert sorted((v["file"], "error" in v) for v in view["videos"]) == [("a.mp4", False), ("b.MOV", True)]
    assert learned == [1] and "התעדכן" in job["logs"][-1]
    # again, for new videos: nothing measured twice (the broken one is kept as it was)
    client.post("/api/published", json={})
    end = time.time() + 10
    while client.get("/api/published").json()["job"]["status"] == "running" and time.time() < end:
        time.sleep(0.02)
    assert sorted(measured) == ["a.mp4", "b.MOV"]
    assert client.get("/published/nothing.jpg").status_code == 404
    server.JOBS.clear()
