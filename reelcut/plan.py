"""The edit plan: the single source of truth for a reel.

Claude writes it, the user can edit it (by hand or by chat), and the renderer
turns it into a video. Times in `Segment` are in the *source* clip; times in
`TextOverlay` are on the *output* timeline (seconds from the start of the reel).

A segment's `transition` joins it to the NEXT segment; the two overlap by the
transition's duration, so the reel gets shorter by that much.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Literal, Optional, Tuple

from pydantic import BaseModel, Field



def write_text_atomic(path: Path, text: str) -> None:
    """Write through a temporary file, so a reader never sees a half-written file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


Transition = Literal[
    "cut", "fade", "dissolve", "fadeblack", "fadewhite", "slideleft", "slideright",
    "slideup", "slidedown", "wipeleft", "wiperight", "zoomin", "circleopen", "pixelize", "hblur",
]
Zoom = Literal["none", "punch", "in", "out"]
Look = Literal["none", "warm", "cool", "bw", "vivid", "cinematic", "vintage"]
Animation = Literal["fade", "pop", "slide", "none"]

MUSIC_VOLUME = 0.35  # default level of the music track (1.0 = as loud as the file); it ducks under speech
ZOOM_MIN, ZOOM_MAX, ZOOM_DEFAULT = 1.05, 3.0, 1.15  # how close a zoom gets: 1.15 = 15% closer


class LevelPoint(BaseModel):
    t: float = Field(description="Second in the source clip")
    v: float = Field(description="Level of the shot's own sound at that moment, 1.0 = unchanged (0-2)")


MAX_LEVEL_POINTS = 60
LEVEL_GAP = 0.02  # two points are never closer than this, seconds


def _on_line(pts: List[LevelPoint], t: float) -> float:
    if t <= pts[0].t:
        return pts[0].v
    for a, b in zip(pts, pts[1:]):
        if t <= b.t:
            return a.v + (b.v - a.v) * (t - a.t) / (b.t - a.t) if b.t - a.t > 1e-9 else b.v
    return pts[-1].v


class Segment(BaseModel):
    clip_id: str = Field(description="Id of the source clip, e.g. 'c1'")
    start: float = Field(description="In-point in the source clip, seconds")
    end: float = Field(description="Out-point in the source clip, seconds")
    role: Literal["hook", "beat", "payoff", "cta", "broll"] = Field(description="What this shot does in the story")
    reframe: Literal["auto", "center", "left", "right", "track", "fit"] = Field(
        description=("How to crop a horizontal shot to 9:16. 'auto' follows faces. 'track' follows an item the creator "
                     "marked on that clip in the editor: keep it where it is already set, never choose it yourself. "
                     "'fit' does not crop: the whole horizontal picture across the width, with the same picture enlarged "
                     "and blurred above and below it; only for a wide view that a crop would ruin. No zoom on a 'fit' shot"))
    keep_audio: bool = Field(description="Keep the clip's own sound (speech etc.)")
    speed: float = Field(description="Playback speed, 1.0 = normal (0.5-2.0)")
    reason: str = Field(description="Why this shot, here: at most 8 words, in the creator's language")
    transition: Transition = Field(
        default="cut", description="How this shot joins the NEXT one. 'cut' = hard cut (the default, use most of the time)")
    transition_duration: float = Field(default=0.4, description="Transition length in seconds (0.2-1.0)")
    zoom: Zoom = Field(default="none", description=(
        "none | punch (closer by `zoom_amount` for the whole shot) | in (slow push-in that ends at `zoom_amount`) | "
        "out (slow pull-out that starts from it)"))
    zoom_amount: float = Field(default=ZOOM_DEFAULT, description=(
        "How close the zoom gets: 1.15 = 15% closer, 2.0 = twice as close (1.05-3.0). 1.1-1.3 for emphasis; "
        "1.5-3.0 to show a detail, which shows a smaller part of the picture and softens footage that is not 4K"))
    zoom_x: float = Field(default=0.5, description=(
        "Where the zoom closes in, across the vertical frame: 0 = its left edge, 0.5 = the middle, 1 = its right edge"))
    zoom_y: float = Field(default=0.5, description="Where the zoom closes in, down the frame: 0 = top, 0.5 = the middle, 1 = bottom")
    look: Look = Field(default="none", description="Colour look applied to this shot")
    volume: float = Field(default=1.0, description="Volume of the shot's own sound, 1.0 = unchanged (0-2)")
    levels: List[LevelPoint] = Field(default_factory=list, description=(
        "Level points the creator placed on this shot's sound in the editor (a fade, a dip): the level runs in "
        "straight lines between them and replaces `volume`. Copy them unchanged; leave empty for shots you add"))

    def out_duration(self) -> float:
        return max(0.0, self.end - self.start) / (self.speed or 1.0)

    def zoom_at(self, u: float) -> float:
        """How far in the picture is when `u` (0..1) of the shot has played: 1 = not at all. A push-in
        and a pull-out move at a steady pace to the eye, which is why the amount grows as a power."""
        u = min(1.0, max(0.0, u))
        if self.zoom == "punch":
            return self.zoom_amount
        if self.zoom == "in":
            return self.zoom_amount ** u
        if self.zoom == "out":
            return self.zoom_amount ** (1.0 - u)
        return 1.0

    def tidy_zoom(self) -> None:
        ok = lambda v, d: v if isinstance(v, (int, float)) and v == v else d  # noqa: E731
        self.zoom_amount = round(min(ZOOM_MAX, max(ZOOM_MIN, ok(self.zoom_amount, ZOOM_DEFAULT))), 3)
        self.zoom_x = round(min(1.0, max(0.0, ok(self.zoom_x, 0.5))), 4)
        self.zoom_y = round(min(1.0, max(0.0, ok(self.zoom_y, 0.5))), 4)

    def level_at(self, t: float) -> float:
        """Level of the shot's own sound at second `t` of the source clip: `volume`, or the line
        through the level points (flat before the first one and after the last)."""
        return _on_line(self.levels, t) if self.levels else self.volume

    def tidy_levels(self) -> None:
        """Keep the level points in order, in range and inside the shot. Points that fell outside it
        (the shot was trimmed or cut in two) become one point on the edge, so the line that is
        heard inside the shot does not change. timing.js (tidyLevels) does the same in the editor."""
        pts = sorted((LevelPoint(t=p.t, v=min(2.0, max(0.0, p.v))) for p in self.levels if p.t == p.t and p.v == p.v),
                     key=lambda p: p.t)
        if not pts:
            self.levels = []
            return
        lo, hi = self.start, self.end
        out = [p for p in pts if lo <= p.t <= hi]
        if pts[0].t < lo and not (out and out[0].t - lo < LEVEL_GAP):
            out.insert(0, LevelPoint(t=lo, v=_on_line(pts, lo)))
        if pts[-1].t > hi and not (out and hi - out[-1].t < LEVEL_GAP):
            out.append(LevelPoint(t=hi, v=_on_line(pts, hi)))
        kept: List[LevelPoint] = []
        for p in out:
            p.t, p.v = round(p.t, 3), round(p.v, 3)
            if kept and p.t - kept[-1].t < LEVEL_GAP:
                continue
            kept.append(p)
        self.levels = kept[:MAX_LEVEL_POINTS]


class TextOverlay(BaseModel):
    text: str = Field(description="On-screen text, short, in the reel's language")
    start: float = Field(description="Output timeline start, seconds")
    end: float = Field(description="Output timeline end, seconds")
    position: Literal["top", "center", "bottom"]
    style: Literal["hook", "label", "cta"]
    animation: Animation = Field(default="fade", description="How the text appears")


class EditPlan(BaseModel):
    title: str
    concept: str = Field(description="The story this edit tells: one sentence, at most 15 words, in the creator's language")
    segments: List[Segment]
    overlays: List[TextOverlay]
    captions: bool = Field(description="Burn word-by-word subtitles of the speech")
    music_mood: Optional[str] = Field(
        description="Suggested music mood, or null if the reel should rely on its own sound")
    ig_caption: str = Field(description="Post caption for Instagram, in the reel's language")
    hashtags: List[str]
    cover_time: float = Field(description="Output-timeline second that makes the best cover frame")
    notes: str = Field(description=(
        "Empty string unless the creator has to act on something (a missing shot, footage too weak to use). "
        "Then one sentence, at most 20 words, in the creator's language"))
    fade_in: bool = Field(default=False, description="Fade in from black at the very start")
    fade_out: bool = Field(default=False, description="Fade out to black at the very end")

    # --- timing ---------------------------------------------------------
    def transition_at(self, i: int) -> float:
        """Overlap (seconds) between segment i and i+1; 0 for a cut or for the last segment."""
        if i >= len(self.segments) - 1:
            return 0.0
        a, b = self.segments[i], self.segments[i + 1]
        if a.transition == "cut":
            return 0.0
        td = min(max(a.transition_duration, 0.1), 1.5, 0.45 * a.out_duration(), 0.45 * b.out_duration())
        return td if td >= 0.05 else 0.0

    def timeline(self) -> List[Tuple[float, float]]:
        """(output start, output duration) of every segment."""
        out, t = [], 0.0
        for i, s in enumerate(self.segments):
            d = s.out_duration()
            out.append((t, d))
            t += d - self.transition_at(i)
        return out

    def duration(self) -> float:
        if not self.segments:
            return 0.0
        start, d = self.timeline()[-1]
        return start + d

    # --- io ---------------------------------------------------------------
    def save(self, path: Path) -> None:
        write_text_atomic(path, json.dumps(self.model_dump(), ensure_ascii=False, indent=2))

    @classmethod
    def load(cls, path: Path) -> "EditPlan":
        return cls.model_validate_json(path.read_text(encoding="utf-8"))


class Revision(BaseModel):
    """What Claude returns: a short reply to the creator plus the (possibly unchanged) plan."""
    reply: str = Field(description=(
        "Your message to the creator, in their language: one or two short sentences, about 30 words at most. "
        "The gist of what you did, plus anything you could not do. No lists, no timestamps, no shot-by-shot "
        "walkthrough. If they asked a question, answer it in up to three short sentences."))
    changed: bool = Field(description="False when the plan is returned unchanged (e.g. the creator only asked a question)")
    plan: EditPlan


class HookOption(BaseModel):
    title: str = Field(description="2-4 words naming this opening, in the creator's language")
    why: str = Field(description="Why this opening would stop the scroll: at most 10 words")
    segments: List[Segment] = Field(description="The 1-2 opening shots (role 'hook') that replace the current opening")
    overlay: Optional[TextOverlay] = Field(
        description="Hook text shown over the opening (start 0), or null if the shot speaks for itself")


class HookOptions(BaseModel):
    """Alternative openings for the reel, for the creator to pick from."""
    reply: str = Field(description="One short sentence introducing the options, in the creator's language")
    options: List[HookOption] = Field(description="Exactly 3 clearly different openings")
