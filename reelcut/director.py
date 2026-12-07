"""Claude as the director: footage index + brief -> EditPlan (and revisions)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import List, Optional

import anthropic

from .analyze import index_as_text
from .plan import EditPlan

MODEL = "claude-opus-5-5"
MAX_IMAGES = 90  # API allows up to 100 images per request

SYSTEM = """You are a senior short-form video editor who cuts Instagram Reels.
You receive (1) an index of the creator's raw footage: transcripts with timestamps, scene changes,
silences, quality warnings, and contact sheets of frames labelled "<clip id> <seconds>s";
and (2) the creator's brief: the idea behind the video.

Your job: write an edit plan that turns this footage into the best possible Reel for that brief.

Editing principles:
- Format is vertical 9:16. Horizontal shots will be cropped; pick `reframe` so the subject stays in frame
  ("auto" follows faces; use left/right/center when you can see where the subject is).
- The first 1-2 seconds decide everything: open on the strongest, most intriguing moment (the hook),
  not on a slow setup. A short hook overlay text often helps.
- Serve the brief. Every segment must earn its place; drop anything off-theme.
- When speech is kept, cut only on word boundaries (use the transcript timestamps), keep a little air
  (~0.1s) around words, choose the best take when the creator repeats themselves, and cut out filler,
  false starts and dead air.
- B-roll / visual shots: usually 0.8-3s each; vary rhythm; avoid frames flagged blurry or dark.
- Source times must lie inside the clip's duration. Segments play in the order you list them.
- Overlay times are on the OUTPUT timeline. Keep overlays short (max ~6 words) and in the language of
  the brief. Do not duplicate what the subtitles already say.
- Set `captions` true when speech carries the story.
- Write `ig_caption` and `hashtags` in the brief's language, natural, not spammy (5-10 hashtags).
- Be honest in `notes` about weak spots or shots that are missing to tell the story well.
"""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def _image_block(path: str) -> dict:
    data = base64.standard_b64encode(Path(path).read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def _pick_sheets(index: dict) -> List[str]:
    sheets = [s for c in index["clips"].values() for s in c["sheets"]]
    if len(sheets) <= MAX_IMAGES:
        return sheets
    stride = len(sheets) / MAX_IMAGES
    return [sheets[int(i * stride)] for i in range(MAX_IMAGES)]


def _footage_blocks(index: dict) -> List[dict]:
    """The large, stable part of every request. Ends with a cache breakpoint so revisions reuse it."""
    blocks: List[dict] = [{"type": "text", "text": "# Footage index\n\n" + index_as_text(index)}]
    blocks.append({"type": "text", "text": "# Contact sheets (each frame is labelled '<clip> <source seconds>s')"})
    for s in _pick_sheets(index):
        blocks.append({"type": "text", "text": Path(s).stem})
        blocks.append(_image_block(s))
    blocks[-1]["cache_control"] = {"type": "ephemeral"}
    return blocks


def _brief_text(brief: str, target_len: Optional[float]) -> str:
    length = f"Target length: about {target_len:.0f} seconds." if target_len else (
        "Target length: whatever serves the idea best, usually 15-45 seconds."
    )
    return f"# Creator's brief\n\n{brief}\n\n{length}"


def _call(content: List[dict]) -> EditPlan:
    client = _client()
    resp = client.beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": "high"},
        output_format=EditPlan,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": content}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request.")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("The plan was cut off (max_tokens). Try a shorter target length.")
    if resp.parsed_output is None:
        raise RuntimeError("Claude did not return a valid edit plan.")
    return resp.parsed_output


def make_plan(index: dict, brief: str, target_len: Optional[float] = None) -> EditPlan:
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len)},
        {"type": "text", "text": "Write the edit plan."},
    ]
    return sanitize(_call(content), index)


def revise_plan(index: dict, brief: str, plan: EditPlan, instruction: str, target_len: Optional[float] = None) -> EditPlan:
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len)},
        {"type": "text", "text": "# Current edit plan\n\n" + json.dumps(plan.model_dump(), ensure_ascii=False, indent=1)},
        {"type": "text", "text": (
            "# Requested change\n\n" + instruction +
            "\n\nReturn the full revised edit plan. Change only what the request needs; keep the rest as it is."
        )},
    ]
    return sanitize(_call(content), index)


def _words(clip: dict) -> List[dict]:
    return [w for s in clip.get("transcript", []) for w in s["words"]]


def sanitize(plan: EditPlan, index: dict) -> EditPlan:
    """Fix what the model can get slightly wrong: unknown clips, out-of-range times, mid-word cuts."""
    clips = index["clips"]
    good = []
    for seg in plan.segments:
        c = clips.get(seg.clip_id)
        if c is None:
            continue
        seg.speed = min(2.0, max(0.5, seg.speed or 1.0))
        seg.start = max(0.0, min(seg.start, c["duration"] - 0.1))
        seg.end = max(seg.start + 0.1, min(seg.end, c["duration"]))
        if seg.keep_audio:
            for w in _words(c):
                if w["start"] < seg.start < w["end"]:
                    seg.start = max(0.0, w["start"] - 0.05)
                if w["start"] < seg.end < w["end"]:
                    seg.end = min(c["duration"], w["end"] + 0.08)
        good.append(seg)
    plan.segments = good
    total = plan.duration()
    plan.overlays = [o for o in plan.overlays if o.start < total and o.end > o.start]
    for o in plan.overlays:
        o.end = min(o.end, total)
    plan.cover_time = min(max(0.0, plan.cover_time), max(0.0, total - 0.1))
    return plan
