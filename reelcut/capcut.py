"""The hand-off to CapCut: the rough cut and its subtitles.

Most reels are finished in CapCut, which has its own zoom, colour, transitions, music, texts and
captions. What it needs from here is the decisions: one vertical video with only the cuts, in
their order, framed for 9:16, HDR turned into normal colour and the sound at Instagram's level,
and an .srt of the speech that lands on that video exactly. Everything the creator did on the
polish tab is left out of it (and stays in the reel, for the finished video made here).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Callable, Optional

from . import media
from .captions import RLM, RTL_CHARS, _srt_ts, caption_lines, output_words
from .plan import EditPlan, Segment
from .render import FPS, FaceCache, Tracks, _join, _limiter, _loudness_gain, frame_layout, render_segment, voice_filters

FOLDER = "לקאפקאט"  # inside the reel's folder: what the creator drags into CapCut
SRT_WORDS, SRT_CHARS = 4, 28  # short lines, as on a reel; CapCut restyles them anyway
# what a shot has from the polish tab, back to how a new shot starts (the framing is not one of them:
# it says what is in the picture, and the creator's choice stays)
POLISH = ("transition", "transition_duration", "zoom", "zoom_amount", "zoom_x", "zoom_y", "zooms", "look", "volume", "levels")


def rough_plan(plan: EditPlan) -> EditPlan:
    """A copy of the edit with only the cuts: the same shots in the same order, at normal speed,
    with no zoom, colour look, transition, level points, music, effects, voice-over, layers,
    texts, burned subtitles or fades. The voice clean-up switches stay: they mend the raw sound."""
    p = plan.model_copy(deep=True)
    fields = Segment.model_fields
    for s in p.segments:
        if s.volume <= 0:  # a shot the creator silenced stays silent, rather than coming back at full level
            s.keep_audio = False
        for k in POLISH:
            setattr(s, k, fields[k].get_default(call_default_factory=True))
        s.speed = 1.0
    p.overlays, p.layers, p.sounds = [], [], []
    p.captions = p.fade_in = p.fade_out = False
    p.music_start, p.music_levels = 0.0, []
    return p


def rough_key(plan: EditPlan, index: dict, meta: dict) -> str:
    """Fingerprint of what the rough cut and its subtitles show. A change on the polish tab leaves it
    as it is; a change of the cuts, of a framing, of a subtitle word or of the voice switches does not."""
    r = rough_plan(plan)
    d = r.model_dump()
    segs = [{k: v for k, v in s.items() if k not in ("reason", "role", "part")} for s in d["segments"]]
    tracked = {s["clip_id"] for s in segs if s["reframe"] == "track"}
    payload = {
        "segments": segs,
        "words": [[w["word"], round(w["start"], 2)] for w in output_words(r, index)],
        "targets": {cid: t for cid, t in (meta.get("targets") or {}).items() if cid in tracked},
        "voice": [d["clean_voice"], d["even_voice"]] + ([meta["added"]] if d["even_voice"] and meta.get("added") else []),
    }
    return hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def srt_text(plan: EditPlan, index: dict, total: Optional[float] = None) -> str:
    """The speech of a rough cut as SubRip: numbered from 1, times with a comma, CRLF line ends, a
    blank line after every entry. A line with Hebrew in it starts and ends with a right-to-left
    mark (invisible), so it reads right to left with its punctuation in place whether the app
    takes the direction from the first letter (a line that opens with an English word) or not."""
    out = []
    for line in caption_lines(plan, index, SRT_WORDS, SRT_CHARS):
        start, end = line["start"], line["end"] if total is None else min(line["end"], total)
        text = " ".join(w["word"].strip() for w in line["words"] if w["word"].strip())
        if not text or _srt_ts(end) <= _srt_ts(start):
            continue
        if RTL_CHARS.search(text):
            text = RLM + text + RLM
        out.append(f"{len(out) + 1}\r\n{_srt_ts(start)} --> {_srt_ts(end)}\r\n{text}\r\n\r\n")
    return "".join(out)


def file_stem(title: str, fallback: str) -> str:
    """A file name from the reel's title: no characters a Mac or Windows file name cannot have."""
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title or "")
    s = re.sub(r"\s+", " ", s).strip(" .")[:60].strip()
    return s or fallback


def _free_stem(folder: Path, stem: str) -> str:
    """`stem`, or `stem 2`, `stem 3`…: a file the creator already took into CapCut is never written
    over, because a CapCut project points at the file, and new cuts under it would ruin that edit."""
    n, cur = 1, stem
    while (folder / f"{cur}.mp4").exists() or (folder / f"{cur}.srt").exists():
        n += 1
        cur = f"{stem} {n}"
    return cur


def make(plan: EditPlan, index: dict, proj: Path, title: str, log: Callable[[str], None] = print,
         targets: Optional[dict] = None) -> dict:
    """Render the rough cut of `plan` (already sanitized) and write its subtitles, into the reel's
    folder for CapCut. -> {"video": Path, "srt": Path or None (no speech), "lines": int}."""
    rough = rough_plan(plan)
    if not rough.segments:
        raise ValueError("The edit plan has no segments.")
    proj = proj.resolve()
    tmp = proj / "work" / "capcut"
    tmp.mkdir(parents=True, exist_ok=True)
    for old in list(tmp.glob("seg_*.mov")) + list(tmp.glob("body.*")) + list(tmp.glob("cut.*")):
        old.unlink()
    faces = FaceCache(proj / "work" / "faces.json")
    tracks = Tracks(proj / "work", targets)
    frames, tds = frame_layout(rough)  # no transitions: every join is a plain cut
    voice = voice_filters(rough, index, proj / "work", log)
    parts = []
    n = len(rough.segments)
    for i, seg in enumerate(rough.segments, 1):
        log(f"קטע {i} מתוך {n}")
        part = tmp / f"seg_{i:03d}.mov"
        render_segment(seg, index["clips"][seg.clip_id], part, tmp, False, faces, seg.clip_id, log, tracks,
                       frames=frames[i - 1], intermediate=True, voice=voice.get(seg.clip_id, ""))
        parts.append(part)
    faces.save()
    body = _join(rough, parts, tds, tmp, False)
    total = sum(frames) / FPS

    log("עוצמת הקול לאינסטגרם")
    inputs = ["-i", str(body)]
    gain = _loudness_gain(inputs, "[0:a]anull", total, tmp)
    cut = tmp / "cut.mp4"
    media.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", f"[0:a]volume={gain:.2f}dB,{_limiter()}[a]",
               "-map", "0:v", "-map", "[a]", "-t", f"{total:.3f}",
               "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high", "-pix_fmt", "yuv420p",
               "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(cut)])

    folder = proj / FOLDER
    folder.mkdir(exist_ok=True)
    stem = _free_stem(folder, file_stem(title, proj.name))
    video = folder / f"{stem}.mp4"
    os.replace(cut, video)
    text = srt_text(rough, index, total)
    srt = None
    if text:
        srt = folder / f"{stem}.srt"
        srt.write_bytes(text.encode("utf-8"))  # UTF-8 without a BOM, as CapCut asks
    return {"video": video, "srt": srt, "lines": text.count(" --> ")}
