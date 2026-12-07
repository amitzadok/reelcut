"""The edit plan: the single source of truth for a reel.

Claude writes it, the user can edit it (by hand or by chat), and the renderer
turns it into a video. Times in `Segment` are in the *source* clip; times in
`TextOverlay` are on the *output* timeline (seconds from the start of the reel).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class Segment(BaseModel):
    clip_id: str = Field(description="Id of the source clip, e.g. 'c1'")
    start: float = Field(description="In-point in the source clip, seconds")
    end: float = Field(description="Out-point in the source clip, seconds")
    role: Literal["hook", "beat", "payoff", "cta", "broll"] = Field(
        description="What this shot does in the story"
    )
    reframe: Literal["auto", "center", "left", "right"] = Field(
        description="How to crop a horizontal shot to 9:16. 'auto' follows faces"
    )
    keep_audio: bool = Field(description="Keep the clip's own sound (speech etc.)")
    speed: float = Field(description="Playback speed, 1.0 = normal (0.5-2.0)")
    reason: str = Field(description="One short line: why this shot, here")


class TextOverlay(BaseModel):
    text: str = Field(description="On-screen text, short, in the reel's language")
    start: float = Field(description="Output timeline start, seconds")
    end: float = Field(description="Output timeline end, seconds")
    position: Literal["top", "center", "bottom"]
    style: Literal["hook", "label", "cta"]


class EditPlan(BaseModel):
    title: str
    concept: str = Field(description="One or two sentences: the story this edit tells")
    segments: List[Segment]
    overlays: List[TextOverlay]
    captions: bool = Field(description="Burn word-by-word subtitles of the speech")
    music_mood: Optional[str] = Field(
        description="Suggested music mood, or null if the reel should rely on its own sound"
    )
    ig_caption: str = Field(description="Post caption for Instagram, in the reel's language")
    hashtags: List[str]
    cover_time: float = Field(description="Output-timeline second that makes the best cover frame")
    notes: str = Field(description="Anything the creator should know: missing shots, weak spots")

    # --- helpers -------------------------------------------------------
    def duration(self) -> float:
        return sum(max(0.0, s.end - s.start) / (s.speed or 1.0) for s in self.segments)

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "EditPlan":
        return cls.model_validate_json(path.read_text(encoding="utf-8"))
