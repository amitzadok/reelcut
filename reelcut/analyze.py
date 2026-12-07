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

    total = sum(c["duration"] for c in clips.values())
    step = max(1.5, total / MAX_FRAMES_TOTAL)
    index: dict = {"language": language, "clips": {}}

    for cid, c in clips.items():
        src = Path(c["path"])
        log(f"[{cid}] {src.name}: scenes & silences")
        cuts = media.detect_scenes(src)
        silences = media.detect_silences(src) if c["has_audio"] else []

        transcript: List[dict] = []
        if c["has_audio"]:
            log(f"[{cid}] transcribing ({language})")
            wav = work / f"{cid}.wav"
            media.extract_audio(src, wav)
            transcript = transcribe(wav, language, whisper_model)

        log(f"[{cid}] sampling frames")
        frames = []
        for t in _sample_times(c["duration"], cuts, step):
            fp = work / "frames" / f"{cid}_{t:08.2f}.jpg"
            if not fp.exists():
                media.extract_frame(src, t, fp, THUMB_W)
            img = cv2.imread(str(fp))
            if img is None:
                continue
            frames.append({"t": t, "path": str(fp), **_quality(img)})

        sheets = _contact_sheets(frames, cid, work / "sheets") if frames else []
        index["clips"][cid] = {
            **c,
            "scene_cuts": [round(x, 2) for x in cuts],
            "silences": [[round(a, 2), round(b, 2) if math.isfinite(b) else c["duration"]] for a, b in silences],
            "transcript": transcript,
            "frames": frames,
            "sheets": sheets,
        }

    (proj / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return index


def index_as_text(index: dict) -> str:
    """Compact, model-friendly description of the footage."""
    lines: List[str] = []
    for cid, c in index["clips"].items():
        w, h = c["display_w"], c["display_h"]
        orient = "vertical" if h > w else "horizontal" if w > h else "square"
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
