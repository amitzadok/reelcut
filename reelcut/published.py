"""Videos the creator already published: their editing fingerprint, measured on this computer.

The creator picks a folder (CapCut's export folder, say). Every video in it is measured once:
its length, its cuts and the average shot, when the first cut comes, how much of it is speech,
what is said in its first seconds, and three pictures of its first seconds (an opening is decided
there). The measurements are kept in <REELCUT_HOME>/published/published.json, by the file's path,
size and time, so a video is measured again only when it changed, and only new videos take time.
The videos are read where they are and never copied.

What the learning makes of them (profile.py) is about decisions only: length, pace, opening,
speech against shots without speech. Nothing about their look, music or captions.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

import cv2
import numpy as np

from . import analyze, media
from .plan import write_text_atomic

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
MAX_VIDEOS = 40       # the newest ones: a creator's style changes, and the evidence has to fit in one request
OPEN_S = 3.0          # "the opening": the seconds in which a viewer stays or swipes away
FRAME_W = 200         # each of the three pictures of the opening, in pixels across
GAP = 0.5             # words closer than this (a breath) are one stretch of speech


def _dir() -> Path:
    """Where the measurements and the pictures of the openings are kept; made at first use, so the first video
    measured (one without sound included, which needs no folder for its sound) has somewhere to put its pictures."""
    from .project import home

    d = home() / "published"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load() -> dict:
    f = _dir() / "published.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return {"folder": None, "videos": {}, "scanned": None}


def save(data: dict) -> None:
    _dir().mkdir(parents=True, exist_ok=True)
    write_text_atomic(_dir() / "published.json", json.dumps(data, ensure_ascii=False, indent=1))


def video_id(path: Path) -> str:
    st = path.stat()
    return hashlib.sha1(f"{path.resolve()}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:12]


def scan(folder: Path) -> List[Path]:
    """The videos in the folder itself (not in folders inside it), newest first."""
    files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXT and not f.name.startswith(".")]
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)[:MAX_VIDEOS]


def _speech(words: List[dict]) -> float:
    """Seconds of speech: the stretches the words cover, with the short breaths between them."""
    total, run = 0.0, None
    for w in sorted(words, key=lambda w: w["start"]):
        if run and w["start"] - run[1] <= GAP:
            run[1] = max(run[1], w["end"])
            continue
        if run:
            total += run[1] - run[0]
        run = [w["start"], w["end"]]
    return total + (run[1] - run[0] if run else 0.0)


def _strip(src: Path, length: float, out: Path) -> None:
    """Three pictures of the opening side by side, for Claude to see how the video begins."""
    tmp = out.with_suffix(".f.jpg")
    imgs = []
    for t in (0.2, OPEN_S / 2, OPEN_S - 0.3):
        media.extract_frame(src, min(t, max(0.0, length - 0.1)), tmp, FRAME_W * 2)
        img = cv2.imread(str(tmp))
        if img is not None:
            imgs.append(cv2.resize(img, (FRAME_W, int(img.shape[0] * FRAME_W / img.shape[1]))))
    tmp.unlink(missing_ok=True)
    if imgs:
        hh = max(i.shape[0] for i in imgs)
        imgs = [cv2.copyMakeBorder(i, 0, hh - i.shape[0], 0, 4, cv2.BORDER_CONSTANT) for i in imgs]
        cv2.imwrite(str(out), np.hstack(imgs), [cv2.IMWRITE_JPEG_QUALITY, 75])


def measure(src: Path, vid: str, language: str = "he", whisper_model: Optional[str] = None) -> dict:
    """The fingerprint of one published video."""
    pi = media.probe(src)
    length = round(pi.duration, 2)
    cuts = [c for c in media.detect_scenes(src) if 0.1 < c < length - 0.1]
    edges = [0.0] + cuts + [length]
    shots = [b - a for a, b in zip(edges, edges[1:]) if b - a > 0.05]
    words: List[dict] = []
    if pi.has_audio:
        work = _dir() / "work"
        work.mkdir(parents=True, exist_ok=True)
        wav = work / f"{vid}.wav"
        try:
            media.extract_audio(src, wav)
            words = [w for s in analyze.transcribe(wav, language, whisper_model) for w in s.get("words", [])]
        finally:
            wav.unlink(missing_ok=True)
    speech = _speech(words)
    _strip(src, length, _dir() / f"{vid}.jpg")
    w, h = pi.display_size
    return {
        "file": src.name, "path": str(src.resolve()), "length_s": length, "vertical": h > w,
        "cuts": len(cuts), "avg_shot_s": round(sum(shots) / len(shots), 2) if shots else length,
        "first_cut_s": round(cuts[0], 2) if cuts else None,
        "speech_share": round(min(1.0, speech / length), 2) if length else 0,
        "words_per_min": round(len(words) / (speech / 60)) if speech > 1 else 0,
        "opening_words": " ".join(str(x["word"]) for x in words if x["start"] < OPEN_S),
        "first_word_s": round(words[0]["start"], 2) if words else None,
        "measured": time.time(),
    }


def refresh(folder: Path, log: Callable[[str], None] = print, language: str = "he",
            whisper_model: Optional[str] = None) -> dict:
    """Measure the videos of `folder` that were not measured yet; forget the ones no longer there."""
    if not folder.is_dir():
        raise FileNotFoundError(f"No folder at {folder}")
    data = load()
    if data.get("folder") != str(folder):
        data = {"folder": str(folder), "videos": {}, "scanned": None}
    old: Dict[str, dict] = data.get("videos") or {}
    files = scan(folder)
    new: Dict[str, dict] = {}
    todo = [(f, video_id(f)) for f in files]
    fresh = [(f, v) for f, v in todo if v not in old]
    for n, (f, vid) in enumerate(fresh, 1):
        log(f"published {n}/{len(fresh)}: {f.name}")
        try:
            new[vid] = measure(f, vid, language, whisper_model)
        except Exception as e:   # one broken file does not stop the rest
            new[vid] = {"file": f.name, "path": str(f.resolve()), "error": str(e)[:200], "measured": time.time()}
    data["videos"] = {vid: (old.get(vid) or new[vid]) for _f, vid in todo}
    for vid in set(old) - set(data["videos"]):
        (_dir() / f"{vid}.jpg").unlink(missing_ok=True)
    data["scanned"] = time.time()
    save(data)
    return data


def strip_path(vid: str) -> Path:
    return _dir() / f"{vid}.jpg"


def videos(data: Optional[dict] = None) -> List[dict]:
    """The measured videos, newest first, each with its id."""
    data = data or load()
    vs = [{"id": vid, **v} for vid, v in (data.get("videos") or {}).items()]
    return sorted(vs, key=lambda v: Path(v["path"]).stat().st_mtime if Path(v["path"]).exists() else 0, reverse=True)


def set_look(descriptions: Dict[str, str]) -> None:
    """Keep what Claude saw in the opening pictures, so they are sent once only."""
    if not descriptions:
        return
    data = load()
    for vid, text in descriptions.items():
        if vid in data.get("videos", {}):
            data["videos"][vid]["opening_look"] = " ".join(str(text).split())[:240]
    save(data)


# ----------------------------------------------------------------------------- picking the folder
def pick_folder() -> Optional[str]:
    """Ask the creator for a folder in the computer's own dialog. None when cancelled or not possible
    (then the page asks for the path to be pasted)."""
    prompt = "בחרו את התיקייה של הסרטונים שפרסמתם"
    if sys.platform == "darwin":
        cmd = ["osascript", "-e", f'POSIX path of (choose folder with prompt "{prompt}")']
    elif sys.platform.startswith("win"):
        cmd = ["powershell", "-NoProfile", "-STA", "-Command",
               "Add-Type -AssemblyName System.Windows.Forms; $f = New-Object System.Windows.Forms.FolderBrowserDialog; "
               f"$f.Description = '{prompt}'; if ($f.ShowDialog() -eq 'OK') {{ $f.SelectedPath }}"]
    else:
        cmd = ["zenity", "--file-selection", "--directory", f"--title={prompt}"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None
    path = res.stdout.strip()
    if res.returncode != 0 or not path:
        return None
    return path.rstrip("/\\") or path
