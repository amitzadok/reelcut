"""Build the footage index: what is in every clip, and where.

For each clip we collect:
  * a transcript with word timestamps,
  * scene changes and silences,
  * sampled frames with simple quality scores (blur / darkness),
  * contact sheets: grids of labelled frames that Claude looks at.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable, Dict, List, Optional

import cv2
import numpy as np

from . import media
from .transcribe import transcribe

THUMB_W = 384
GRID_COLS, GRID_ROWS = 4, 3
MAX_FRAMES_TOTAL = 240


def _sample_times(duration: float, cuts: List[float], step: float) -> List[float]:
    times = [min(duration - 0.05, t) for t in np.arange(0.2, max(duration, 0.3), step)]
    times += [min(duration - 0.05, c + 0.3) for c in cuts]
    times.sort()
    out: List[float] = []
    for t in times:
        if t >= 0 and (not out or t - out[-1] >= step * 0.5):
            out.append(round(float(t), 2))
    return out


def _quality(img: np.ndarray) -> Dict[str, float]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return {
        "sharpness": round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1),
        "brightness": round(float(gray.mean()), 1),
    }


def _label(img: np.ndarray, text: str) -> np.ndarray:
    img = img.copy()
    cv2.rectangle(img, (0, 0), (int(13 * len(text)) + 12, 30), (0, 0, 0), -1)
    cv2.putText(img, text, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2, cv2.LINE_AA)
    return img


def _contact_sheets(frames: List[dict], clip_id: str, out_dir: Path) -> List[str]:
    sheets = []
    per = GRID_COLS * GRID_ROWS
    for n in range(0, len(frames), per):
        chunk = frames[n : n + per]
        imgs = [_label(cv2.imread(f["path"]), f"{clip_id} {f['t']:.1f}s") for f in chunk]
        h = max(i.shape[0] for i in imgs)
        imgs = [cv2.copyMakeBorder(i, 0, h - i.shape[0], 0, 0, cv2.BORDER_CONSTANT) for i in imgs]
        blank = np.zeros_like(imgs[0])
        n_rows = math.ceil(len(imgs) / GRID_COLS)
        while len(imgs) < n_rows * GRID_COLS:
            imgs.append(blank)
        rows = [np.hstack(imgs[r * GRID_COLS : (r + 1) * GRID_COLS]) for r in range(n_rows)]
        sheet = np.vstack(rows)
        path = out_dir / f"{clip_id}_{n // per + 1:02d}.jpg"
        cv2.imwrite(str(path), sheet, [cv2.IMWRITE_JPEG_QUALITY, 80])
        sheets.append(str(path))
    return sheets


def preview_sheets(video: Path, plan, out_dir: Path, max_frames: int = 48) -> List[str]:
    """Contact sheets of a RENDERED preview, for Claude's review of its own edit.

    Frames are taken at the start and middle of every shot and in the middle of every on-screen
    text, and labelled '<output seconds>s #<shot number>'."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()
    tl = plan.timeline()
    total = plan.duration()
    marks = []
    for i, (start, dur) in enumerate(tl, 1):
        marks.append((start + min(0.15, dur / 2), i))
        if dur > 1.2:
            marks.append((start + dur / 2, i))
        if dur > 3.5:
            marks.append((start + dur - 0.3, i))
    for o in plan.overlays:
        t = (o.start + min(o.end, total)) / 2
        marks.append((t, max([i for i, (start, _d) in enumerate(tl, 1) if start <= t], default=1)))
    marks.sort()
    picked: List[tuple] = []
    for t, shot in marks:
        t = min(max(0.0, t), max(0.0, total - 0.08))
        if not picked or t - picked[-1][0] >= 0.25:
            picked.append((t, shot))
    if len(picked) > max_frames:
        stride = len(picked) / max_frames
        picked = [picked[int(k * stride)] for k in range(max_frames)]

    cols, rows = 6, 2
    imgs = []
    for n, (t, shot) in enumerate(picked):
        fp = out_dir / f"f_{n:03d}.jpg"
        media.extract_frame(video, t, fp, 456)
        img = cv2.imread(str(fp))
        fp.unlink(missing_ok=True)
        if img is not None:
            imgs.append(_label(img, f"{t:.1f}s #{shot}"))
    sheets = []
    for n in range(0, len(imgs), cols * rows):
        chunk = imgs[n : n + cols * rows]
        h, w = max(i.shape[0] for i in chunk), max(i.shape[1] for i in chunk)
        chunk = [cv2.copyMakeBorder(i, 0, h - i.shape[0], 0, w - i.shape[1], cv2.BORDER_CONSTANT) for i in chunk]
        n_rows = math.ceil(len(chunk) / cols)
        chunk += [np.zeros_like(chunk[0])] * (n_rows * cols - len(chunk))
        sheet = np.vstack([np.hstack(chunk[r * cols : (r + 1) * cols]) for r in range(n_rows)])
        path = out_dir / f"review_{n // (cols * rows) + 1:02d}.jpg"
        cv2.imwrite(str(path), sheet, [cv2.IMWRITE_JPEG_QUALITY, 80])
        sheets.append(str(path))
    return sheets


def analyze_clip(work: Path, cid: str, c: dict, language: str = "he", whisper_model: Optional[str] = None,
                 step: float = 1.5, log: Callable[[str], None] = print) -> dict:
    """What the index says about one clip: its scene changes, silences, speech, sampled frames and
    contact sheets. A photo is one picture: nothing to listen to or to look for, and one frame."""
    (work / "frames").mkdir(parents=True, exist_ok=True)
    (work / "sheets").mkdir(parents=True, exist_ok=True)
    src = Path(c["path"])
    photo = bool(c.get("photo"))
    cuts: List[float] = []
    silences: list = []
    transcript: List[dict] = []
    if photo:
        log(f"[{cid}] {Path(c['photo']).name}: a photo")
    else:
        log(f"[{cid}] {src.name}: scenes & silences")
        cuts = media.detect_scenes(src)
        silences = media.detect_silences(src) if c["has_audio"] else []
        if c["has_audio"]:
            log(f"[{cid}] transcribing ({language})")
            wav = work / f"{cid}.wav"
            media.extract_audio(src, wav)
            transcript = transcribe(wav, language, whisper_model)
        log(f"[{cid}] sampling frames")
    frames = []
    for t in ([round(min(1.0, c["duration"] / 2), 2)] if photo else _sample_times(c["duration"], cuts, step)):
        fp = work / "frames" / f"{cid}_{t:08.2f}.jpg"
        if not fp.exists():
            media.extract_frame(src, t, fp, THUMB_W)
        img = cv2.imread(str(fp))
        if img is None:
            continue
        frames.append({"t": t, "path": str(fp), **_quality(img)})

    sheets = _contact_sheets(frames, cid, work / "sheets") if frames else []
    return {
        **c,
        "scene_cuts": [round(x, 2) for x in cuts],
        "silences": [[round(a, 2), round(b, 2) if math.isfinite(b) else c["duration"]] for a, b in silences],
        "transcript": transcript,
        "frames": frames,
        "sheets": sheets,
    }


def analyze_project(
    proj: Path,
    clips: Dict[str, dict],
    language: str = "he",
    whisper_model: Optional[str] = None,
    log: Callable[[str], None] = print,
) -> dict:
    work = proj / "work"
    (work / "frames").mkdir(parents=True, exist_ok=True)
    (work / "sheets").mkdir(parents=True, exist_ok=True)

    total = sum(c["duration"] for c in clips.values() if not c.get("photo"))
    step = max(1.5, total / MAX_FRAMES_TOTAL)
    index: dict = {"language": language, "clips": {}}

    for cid, c in clips.items():
        index["clips"][cid] = analyze_clip(work, cid, c, language, whisper_model, step, log)

    tmp = proj / "index.json.tmp"
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(proj / "index.json")
    return index


def index_as_text(index: dict) -> str:
    """Compact, model-friendly description of the footage."""
    lines: List[str] = []
    for cid, c in index["clips"].items():
        w, h = c["display_w"], c["display_h"]
        orient = "vertical" if h > w else "horizontal" if w > h else "square"
        if c.get("photo"):  # a still picture: nothing happens in it, and any stretch of it is the same
            lines.append(f"## Clip {cid}  ({Path(c['photo']).name})")
            lines.append(f"a PHOTO, {w}x{h} {orient}: a still picture without sound. Any stretch of its "
                         f"{c['duration']:.0f}s shows the same picture; see `Photos` in your instructions")
            lines.append("")
            continue
        lines.append(f"## Clip {cid}  ({Path(c['path']).name})")
        lines.append(f"duration {c['duration']:.1f}s, {w}x{h} {orient}, audio: {'yes' if c['has_audio'] else 'no'}")
        if c["scene_cuts"]:
            lines.append("scene changes at: " + ", ".join(f"{t:.1f}" for t in c["scene_cuts"]))
        if c["silences"]:
            lines.append("silent stretches: " + ", ".join(f"{a:.1f}-{b:.1f}" for a, b in c["silences"]))
        weak = [f for f in c["frames"] if f["sharpness"] < 40 or f["brightness"] < 35]
        if weak:
            lines.append("possibly blurry/dark frames at: " + ", ".join(f"{f['t']:.1f}" for f in weak))
        if c["transcript"]:
            lines.append("speech:")
            for s in c["transcript"]:
                lines.append(f"  [{s['start']:.2f}-{s['end']:.2f}] {s['text']}")
        else:
            lines.append("speech: none")
        lines.append("")
    return "\n".join(lines)
