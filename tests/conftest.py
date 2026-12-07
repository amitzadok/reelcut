"""Shared fixtures: a small made-up project (no ffmpeg, no Claude, no transcription needed)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from reelcut.plan import EditPlan
from reelcut.project import LABEL_FIRST, Project

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))

needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is not installed")
needs_node = pytest.mark.skipif(not NODE, reason="node is not installed")

# (start, end, word) of the speech in clip c1: a filler word ("אה") and a 1.2s pause before "איך"
SPEECH = [
    (0.5, 0.9, "שלום"), (1.05, 1.5, "לכולם,"), (1.6, 2.0, "היום"), (2.1, 2.3, "אה"), (2.4, 2.7, "אני"),
    (2.8, 3.2, "מראה"), (3.3, 3.6, "לכם"), (4.8, 5.1, "איך"), (5.2, 5.7, "עורכים"), (5.8, 6.3, "רילז"),
]


def make_index(folder: Path) -> dict:
    words = [{"start": a, "end": b, "word": w} for a, b, w in SPEECH]
    lines = [words[:7], words[7:]]
    return {"language": "he", "clips": {
        "c1": {"path": str(folder / "talk.mp4"), "duration": 10.0, "display_w": 1280, "display_h": 720, "fps": 30.0,
               "has_audio": True, "transfer": "bt709", "scene_cuts": [], "silences": [], "frames": [], "sheets": [],
               "transcript": [{"start": ln[0]["start"], "end": ln[-1]["end"], "text": " ".join(w["word"] for w in ln),
                               "words": ln} for ln in lines]},
        "c2": {"path": str(folder / "sea.mp4"), "duration": 6.0, "display_w": 720, "display_h": 1280, "fps": 29.97,
               "has_audio": False, "transfer": "bt709", "scene_cuts": [], "silences": [], "frames": [], "sheets": [],
               "transcript": []},
    }}


def seg(clip_id="c1", start=0.0, end=1.0, **kw) -> dict:
    return {"clip_id": clip_id, "start": start, "end": end, "role": "beat", "reframe": "auto", "keep_audio": True,
            "speed": 1.0, "reason": "", **kw}


def make_plan(segments=None, overlays=None, **kw) -> EditPlan:
    if segments is None:
        segments = [
            seg("c1", 0.4, 2.05, role="hook"),
            seg("c2", 1.0, 3.0, role="broll", keep_audio=False, transition="fade", transition_duration=0.4),
            seg("c1", 4.7, 6.4, role="payoff"),
        ]
    if overlays is None:
        overlays = [
            {"text": "פתיחה", "start": 0.0, "end": 1.5, "position": "top", "style": "hook"},
            {"text": "עקבו", "start": 4.0, "end": 4.9, "position": "bottom", "style": "cta"},
        ]
    data = {"title": "t", "concept": "c", "segments": segments, "overlays": overlays, "captions": True,
            "music_mood": None, "ig_caption": "", "hashtags": [], "cover_time": 0.5, "notes": "", **kw}
    return EditPlan.model_validate(data)


@pytest.fixture
def index(tmp_path) -> dict:
    return make_index(tmp_path)


@pytest.fixture
def plan() -> EditPlan:
    return make_plan()


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    h = tmp_path / "projects"
    h.mkdir()
    monkeypatch.setenv("REELCUT_HOME", str(h))
    return h


@pytest.fixture
def project(home, tmp_path) -> Project:
    """An analyzed project with a first edit, built by hand."""
    idx = make_index(tmp_path)
    for c in idx["clips"].values():
        Path(c["path"]).write_bytes(b"")  # the files only have to exist
    p = Project("demo")
    p.dir.mkdir()
    keys = ("path", "duration", "display_w", "display_h", "fps", "has_audio", "transfer")
    p.save_meta({"name": "demo", "brief": "רילז קצר", "language": "he", "target_len": None,
                 "clips": {cid: {k: c[k] for k in keys} for cid, c in idx["clips"].items()}})
    p.save_index(idx)
    p.store_plan(make_plan(), LABEL_FIRST)
    return p


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
