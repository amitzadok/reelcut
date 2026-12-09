"""The edit plan: the single source of truth for a reel.

Claude writes it, the user can edit it (by hand or by chat), and the renderer
turns it into a video. Times in `Segment` are in the *source* clip; times in
`TextOverlay` are on the *output* timeline (seconds from the start of the reel).

A segment's `transition` joins it to the NEXT segment; the two overlap by the
transition's duration, so the reel gets shorter by that much.

A `Layer` is shown over the main picture while the segments (and their sound) go on underneath:
footage over speech, a picture inside the picture, a logo. Its `at` is on the output timeline.

A `Sound` is heard on top of the reel's own sound: an effect, or a voice-over the creator recorded.
Its `at` is on the output timeline as well.
"""
from __future__ import annotations

import json
import os
import re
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
Zoom = Literal["none", "punch", "in", "out", "keys"]
PlainZoom = Literal["none", "punch", "in", "out"]  # what is over the picture has no zoom points
Look = Literal["none", "warm", "cool", "bw", "vivid", "cinematic", "vintage"]
Animation = Literal["fade", "pop", "slide", "none"]

Reframe = Literal["auto", "center", "left", "right", "track", "fit"]
FRAME_W, FRAME_H = 1080, 1920  # the reel, in pixels

MUSIC_VOLUME = 0.35  # default level of the music track (1.0 = as loud as the file); it ducks under speech
ZOOM_MIN, ZOOM_MAX, ZOOM_DEFAULT = 1.05, 3.0, 1.15  # how close a zoom gets: 1.15 = 15% closer


class LevelPoint(BaseModel):
    t: float = Field(description="Second in the source clip (on a shot), or of the reel (on the music)")
    v: float = Field(description="Level of the sound at that moment, 1.0 = unchanged (0-2)")


MAX_LEVEL_POINTS = 60
LEVEL_GAP = 0.02  # two points are never closer than this, seconds
MAX_ZOOM_POINTS = 24


class ZoomPoint(BaseModel):
    t: float = Field(description="Second in the source clip")
    v: float = Field(description="How close the picture is at that moment: 1.0 = not zoomed, 1.25 = 25% closer (1-3)")


def _on_line(pts: List[LevelPoint], t: float) -> float:
    if t <= pts[0].t:
        return pts[0].v
    for a, b in zip(pts, pts[1:]):
        if t <= b.t:
            return a.v + (b.v - a.v) * (t - a.t) / (b.t - a.t) if b.t - a.t > 1e-9 else b.v
    return pts[-1].v


def _on_curve(pts: list, t: float) -> float:
    """The zoom at second `t` on the way through the zoom points `pts` (in order): between two points
    it moves at a steady pace to the eye (the amount grows as a power), before the first and after
    the last it stays. timing.js (zoomOnCurve) is the same arithmetic."""
    if t <= pts[0].t:
        return pts[0].v
    for a, b in zip(pts, pts[1:]):
        if t <= b.t:
            return a.v * (b.v / a.v) ** ((t - a.t) / (b.t - a.t)) if b.t - a.t > 1e-9 else b.v
    return pts[-1].v


class Segment(BaseModel):
    clip_id: str = Field(description="Id of the source clip, e.g. 'c1'")
    start: float = Field(description="In-point in the source clip, seconds")
    end: float = Field(description="Out-point in the source clip, seconds")
    role: Literal["hook", "beat", "payoff", "cta", "broll"] = Field(description="What this shot does in the story")
    part: Optional[str] = Field(default=None, description=(
        "The part of the video type this shot serves: its name exactly as listed under # Video type. "
        "Null when the reel has no video type"))
    reframe: Reframe = Field(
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
        "out (slow pull-out that starts from it) | keys (the zoom changes during the shot, through the points in `zooms`)"))
    zoom_amount: float = Field(default=ZOOM_DEFAULT, description=(
        "How close the zoom gets: 1.15 = 15% closer, 2.0 = twice as close (1.05-3.0). 1.1-1.3 for emphasis; "
        "1.5-3.0 to show a detail, which shows a smaller part of the picture and softens footage that is not 4K"))
    zoom_x: float = Field(default=0.5, description=(
        "Where the zoom closes in, across the vertical frame: 0 = its left edge, 0.5 = the middle, 1 = its right edge"))
    zoom_y: float = Field(default=0.5, description="Where the zoom closes in, down the frame: 0 = top, 0.5 = the middle, 1 = bottom")
    zooms: List[ZoomPoint] = Field(default_factory=list, description=(
        "Only with zoom 'keys': zoom points along the shot, in order. The zoom moves smoothly from one point to the "
        "next and stays as it is before the first and after the last. A quick move in on a word that is said from "
        "12.40 to 12.90: (12.28, 1.0), (12.40, 1.25), (12.90, 1.25), (13.10, 1.0). Empty for every other zoom"))
    look: Look = Field(default="none", description="Colour look applied to this shot")
    volume: float = Field(default=1.0, description="Volume of the shot's own sound, 1.0 = unchanged (0-2)")
    levels: List[LevelPoint] = Field(default_factory=list, description=(
        "Level points on this shot's sound, as the creator draws them in the editor (a fade, a dip): the level runs "
        "in straight lines between them and replaces `volume`. Empty = one steady level, which is what a shot you add gets"))

    def out_duration(self) -> float:
        return max(0.0, self.end - self.start) / (self.speed or 1.0)

    def zoom_at(self, u: float, t: Optional[float] = None) -> float:
        """How far in the picture is when `u` (0..1) of the shot has played, which is second `t` of
        the source clip: 1 = not at all. A push-in and a pull-out move at a steady pace to the eye,
        which is why the amount grows as a power. With zoom points, `t` says where on their line."""
        u = min(1.0, max(0.0, u))
        if self.zoom == "keys":
            if not self.zooms:
                return 1.0
            return _on_curve(self.zooms, self.start + u * (self.end - self.start) if t is None else t)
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
        self.tidy_zooms()

    def tidy_zooms(self) -> None:
        """Keep the zoom points in order, in range and inside the shot, as tidy_levels does for level
        points: what fell outside the shot becomes one point on its edge, so the zoom that is seen
        inside it does not change. A shot whose points never zoom in has no zoom; with points,
        `zoom_amount` is the closest they get. timing.js (tidyZooms) does the same in the editor."""
        if self.zoom != "keys":
            self.zooms = []
            return
        pts = sorted((ZoomPoint(t=p.t, v=min(ZOOM_MAX, max(1.0, p.v))) for p in self.zooms if p.t == p.t and p.v == p.v),
                     key=lambda p: p.t)
        lo, hi = self.start, self.end
        out = [p for p in pts if lo <= p.t <= hi]
        if pts and pts[0].t < lo and not (out and out[0].t - lo < LEVEL_GAP):
            out.insert(0, ZoomPoint(t=lo, v=_on_curve(pts, lo)))
        if pts and pts[-1].t > hi and not (out and hi - out[-1].t < LEVEL_GAP):
            out.append(ZoomPoint(t=hi, v=_on_curve(pts, hi)))
        kept: List[ZoomPoint] = []
        for p in out:
            p.t, p.v = round(p.t, 3), round(p.v, 3)
            if kept and p.t - kept[-1].t < LEVEL_GAP:
                continue
            kept.append(p)
        kept = kept[:MAX_ZOOM_POINTS]
        if not kept or max(p.v for p in kept) < 1.005:
            self.zoom, self.zooms = "none", []
            return
        self.zooms = kept
        self.zoom_amount = round(max(p.v for p in kept), 3)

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


MAX_LAYERS = 40
LAYER_MIN = 0.2  # a layer is on screen for at least this long, seconds


def layer_box(size: float, x: float, y: float, aw: float, ah: float, fw: int = FRAME_W, fh: int = FRAME_H) -> Tuple[int, int, int, int]:
    """Where a layer's window sits in a frame of fw x fh: (left, top, width, height) in pixels, even
    sizes. `size`: its width as a part of the frame's width; `x`, `y`: its middle; aw:ah: its shape.
    The window never leaves the frame. live.js (layerBox) does the same."""
    w = min(fw, max(2, int(size * fw / 2 + 0.5) * 2))
    h = max(2, int(w * ah / aw / 2 + 0.5) * 2)
    if h > fh:  # a tall picture: as high as the frame, at most
        h = fh
        w = min(fw, max(2, int(h * aw / ah / 2 + 0.5) * 2))
    left = int(min(max(x * fw - w / 2, 0), fw - w) + 0.5)
    top = int(min(max(y * fh - h / 2, 0), fh - h) + 0.5)
    return left, top, w, h


class Layer(BaseModel):
    kind: Literal["clip", "image"] = Field(default="clip", description=(
        "clip: footage from the raw clips (B-roll over speech, a picture inside the picture). "
        "image: an uploaded image such as a logo, only when the creator asks for it"))
    clip_id: str = Field(default="", description="kind 'clip': id of the source clip the picture comes from")
    image: str = Field(default="", description="kind 'image': file name of the uploaded image")
    start: float = Field(default=0.0, description="In-point in the source clip, seconds (an image: 0)")
    end: float = Field(default=0.0, description=(
        "Out-point in the source clip, seconds. The layer stays on screen for (end - start) / speed; "
        "for an image, `end` is simply how many seconds it stays"))
    at: float = Field(default=0.0, description=(
        "Output-timeline second at which the layer appears. `over_clip` with `over_time` is the better way to say it"))
    over_clip: Optional[str] = Field(default=None, description=(
        "The clip id of the MAIN footage (a segment's clip) that is on screen when the layer appears. "
        "Together with `over_time` it replaces `at`, which is then worked out for you"))
    over_time: Optional[float] = Field(default=None, description=(
        "The second in `over_clip` (source time, from the transcript) at which the layer appears"))
    speed: float = Field(default=1.0, description="Playback speed, 1.0 = normal (0.5-2.0)")
    reframe: Reframe = Field(default="auto", description=(
        "How the layer's picture is framed: as for a segment (a 9:16 window: auto / center / left / right), "
        "or 'fit': the whole picture in its own shape, which suits a small window of a horizontal shot"))
    zoom: PlainZoom = Field(default="none", description="none | punch | in | out, as for a segment (a layer has no zoom points); most layers: none")
    zoom_amount: float = Field(default=ZOOM_DEFAULT, description="As for a segment (1.05-3.0)")
    zoom_x: float = Field(default=0.5, description="As for a segment")
    zoom_y: float = Field(default=0.5, description="As for a segment")
    look: Look = Field(default="none", description="Colour look, the same as the segments around it")
    keep_audio: bool = Field(default=False, description=(
        "Play the layer's own sound on top of the sound underneath. Usually false: the speech underneath is the point"))
    volume: float = Field(default=1.0, description="Volume of the layer's own sound when it is kept (0-2)")
    size: float = Field(default=1.0, description=(
        "Width of the layer as a part of the frame's width: 1.0 covers the whole frame (B-roll), "
        "0.3-0.5 is a window inside the picture, 0.15-0.3 a logo"))
    x: float = Field(default=0.5, description="Where the middle of a window sits across the frame: 0 = left edge, 1 = right edge")
    y: float = Field(default=0.5, description="Where the middle of a window sits down the frame: 0 = top, 1 = bottom")
    corner: float = Field(default=0.0, description="Rounded corners of a window: 0 = square, 0.5 = a circle's curve (0-0.5)")
    fade: float = Field(default=0.0, description="Seconds the layer takes to fade in and to fade out; 0 = it cuts in and out (0-1)")

    def out_duration(self) -> float:
        return max(0.0, self.end - self.start) / (self.speed or 1.0)

    def whole(self) -> bool:
        """Is the whole picture shown, in its own shape (never cropped, never zoomed)?"""
        return self.kind == "image" or self.reframe == "fit"

    def as_segment(self) -> Segment:
        """The layer's picture and sound as a shot, for everything that frames, zooms and renders shots."""
        return Segment(clip_id=self.clip_id, start=self.start, end=self.end, role="broll",
                       reframe="center" if self.whole() else self.reframe, keep_audio=self.keep_audio, speed=self.speed,
                       reason="", zoom="none" if self.whole() else self.zoom, zoom_amount=self.zoom_amount, zoom_x=self.zoom_x,
                       zoom_y=self.zoom_y, look=self.look, volume=self.volume)

    def box(self, pic_w: float, pic_h: float, fw: int = FRAME_W, fh: int = FRAME_H) -> Tuple[int, int, int, int]:
        """(left, top, width, height) of the layer in a frame of fw x fh; pic_w x pic_h: its picture."""
        aw, ah = (pic_w, pic_h) if self.whole() else (FRAME_W, FRAME_H)
        return layer_box(self.size, self.x, self.y, aw, ah, fw, fh)

    def alpha_at(self, t: float) -> float:
        """How solid the layer is `t` seconds after it appeared: 1, or less inside its fades."""
        d, f = self.out_duration(), min(self.fade, self.out_duration() / 2)
        if t < 0 or t >= d:
            return 0.0
        return 1.0 if f <= 1e-6 else max(0.0, min(1.0, t / f, (d - t) / f))

    def tidy(self) -> None:
        ok = lambda v, d: v if isinstance(v, (int, float)) and v == v else d  # noqa: E731
        self.speed = 1.0 if self.kind == "image" else min(2.0, max(0.5, ok(self.speed, 1.0) or 1.0))
        self.volume = round(min(2.0, max(0.0, ok(self.volume, 1.0))), 3)
        self.size = round(min(1.0, max(0.08, ok(self.size, 1.0))), 4)
        self.x = round(min(1.0, max(0.0, ok(self.x, 0.5))), 4)
        self.y = round(min(1.0, max(0.0, ok(self.y, 0.5))), 4)
        self.corner = round(min(0.5, max(0.0, ok(self.corner, 0.0))), 3)
        self.fade = round(min(1.0, max(0.0, ok(self.fade, 0.0))), 2)
        self.zoom_amount = round(min(ZOOM_MAX, max(ZOOM_MIN, ok(self.zoom_amount, ZOOM_DEFAULT))), 3)
        self.zoom_x = round(min(1.0, max(0.0, ok(self.zoom_x, 0.5))), 4)
        self.zoom_y = round(min(1.0, max(0.0, ok(self.zoom_y, 0.5))), 4)
        if self.whole():
            self.zoom = "none"
        if self.kind == "image":
            self.keep_audio, self.start, self.look = False, 0.0, "none"


MAX_SOUNDS = 40
SOUND_MIN = 0.1   # a sound is heard for at least this long, seconds
SOUND_FADE = 3.0  # the longest fade in or out of a sound, seconds


class Sound(BaseModel):
    file: str = Field(description="Name of a sound of this project, from the list of uploaded sounds")
    kind: Literal["effect", "voice"] = Field(default="effect", description=(
        "effect: a short sound on a moment (a whoosh on a cut, a click, a ding). "
        "voice: a voice-over the creator recorded; the music goes quieter under it, as it does under speech"))
    at: float = Field(default=0.0, description=(
        "Output-timeline second at which the sound starts. `over_clip` with `over_time` is the better way to say it"))
    over_clip: Optional[str] = Field(default=None, description=(
        "The clip id of the footage (a segment's clip) that is on screen when the sound starts. "
        "Together with `over_time` it replaces `at`, which is then worked out for you"))
    over_time: Optional[float] = Field(default=None, description=(
        "The second in `over_clip` (source time, from the transcript) at which the sound starts"))
    start: float = Field(default=0.0, description="In-point in the sound file, seconds (0 = from its beginning)")
    end: float = Field(default=600.0, description=(
        "Out-point in the sound file, seconds. Larger than the file's length = to its end"))
    volume: float = Field(default=1.0, description="How loud it is, 1.0 = as loud as the file (0-2)")
    fade: float = Field(default=0.0, description="Seconds it takes to fade in and to fade out; 0 = it starts and stops at once (0-3)")

    def out_duration(self) -> float:
        return max(0.0, self.end - self.start)

    def level_at(self, t: float) -> float:
        """How loud the sound is `t` seconds after it started: its volume, less inside its fades."""
        d, f = self.out_duration(), min(self.fade, self.out_duration() / 2)
        if t < 0 or t >= d:
            return 0.0
        return self.volume * (1.0 if f <= 1e-6 else max(0.0, min(1.0, t / f, (d - t) / f)))

    def tidy(self, length: Optional[float] = None) -> None:
        """Values in range; `length`: how long the file is, when known. timing.js (tidySound) does the same."""
        ok = lambda v, d: v if isinstance(v, (int, float)) and v == v else d  # noqa: E731
        top = length if length and length > 0 else 3600.0
        self.start = round(min(max(0.0, ok(self.start, 0.0)), max(0.0, top - SOUND_MIN)), 3)
        self.end = round(min(max(self.start + SOUND_MIN, ok(self.end, top)), max(top, self.start + SOUND_MIN)), 3)
        self.at = round(max(0.0, ok(self.at, 0.0)), 3)
        self.volume = round(min(2.0, max(0.0, ok(self.volume, 1.0))), 3)
        self.fade = round(min(SOUND_FADE, max(0.0, ok(self.fade, 0.0))), 2)

    def fit(self, total: float) -> bool:
        """Keep the sound inside a reel of `total` seconds: it starts in it and stops with it at the
        latest. False when nothing of it is left to hear. timing.js (fitSound) does the same."""
        if self.at > total - SOUND_MIN + 1e-6:
            return False
        if self.at + self.out_duration() > total + 1e-6:
            self.end = round(self.start + (total - self.at), 3)
        return self.out_duration() >= SOUND_MIN - 1e-6


TEXT_SCALE = (0.4, 3.0)   # how far a text's letters can be made smaller or larger than its style's
TEXT_EDGE = (0.02, 0.98)  # the middle of a text placed by hand stays inside the frame
HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


class TextOverlay(BaseModel):
    text: str = Field(description="On-screen text, short, in the reel's language")
    start: float = Field(description="Output timeline start, seconds")
    end: float = Field(description="Output timeline end, seconds")
    position: Literal["top", "center", "bottom"] = Field(description="Where in the frame the text sits")
    style: Literal["hook", "label", "cta"] = Field(description=(
        "Its look. hook: large white letters on a black box, for the opening line. label: smaller white letters "
        "with an outline, for a word on a shot. cta: black letters on the reel's highlight colour, for the call to action"))
    animation: Animation = Field(default="fade", description="How the text appears")
    x: Optional[float] = Field(default=None, description=(
        "Free placement: the middle of the text across the frame, 0 = left edge, 1 = right edge. "
        "null = the text sits where `position` says"))
    y: Optional[float] = Field(default=None, description=(
        "Free placement: the middle of the text down the frame, 0 = top, 1 = bottom. Set together with `x`"))
    size: float = Field(default=1.0, description="Letter size, as a multiple of the style's own size (0.4-3)")
    color: Optional[str] = Field(default=None, description='Colour of the letters, "#RRGGBB". null = the style\'s colour')
    box: Optional[str] = Field(default=None, description=(
        'What is behind the letters: "#RRGGBB" for a box of that colour, "none" for letters with an outline '
        "and no box. null = as the style has it"))
    font: Optional[str] = Field(default=None, description="Name of a font for this text alone. null = the reel's font")

    def free(self) -> bool:
        """Placed by hand (x, y) and not by `position`."""
        return self.x is not None and self.y is not None

    def tidy(self) -> None:
        num = lambda v: isinstance(v, (int, float)) and v == v  # noqa: E731
        if num(self.x) and num(self.y):
            self.x = round(min(TEXT_EDGE[1], max(TEXT_EDGE[0], self.x)), 4)
            self.y = round(min(TEXT_EDGE[1], max(TEXT_EDGE[0], self.y)), 4)
        else:
            self.x = self.y = None
        self.size = round(min(TEXT_SCALE[1], max(TEXT_SCALE[0], self.size if num(self.size) and self.size > 0 else 1.0)), 3)
        self.color = self.color if isinstance(self.color, str) and HEX_COLOUR.match(self.color) else None
        if not (isinstance(self.box, str) and (self.box == "none" or HEX_COLOUR.match(self.box))):
            self.box = None
        self.font = (str(self.font).replace(",", " ").strip()[:60] or None) if self.font else None


DropKind = Literal["repeat", "retake", "off_topic", "silence", "filler", "weak"]
DROP_KINDS = {
    "repeat": "said again elsewhere in the footage, and the other time is the one in the reel",
    "retake": "a mistake or a false start, said again right after",
    "off_topic": "does not serve the idea of this reel",
    "silence": "a pause, or nothing happening",
    "filler": "filler words: um, uh, like, so",
    "weak": "on topic, but weaker than what is in the reel, or not needed for the story",
}


Role = Literal["hook", "beat", "payoff", "cta", "broll"]


class Dropped(BaseModel):
    """A stretch of the raw footage that is not in the reel, and why. Every word that was said is
    either in the reel or in the list of these (decisions.settle makes sure of it)."""
    clip_id: str = Field(description="Id of the source clip")
    start: float = Field(description="Start in the source clip, seconds")
    end: float = Field(description="End in the source clip, seconds")
    kind: Optional[DropKind] = Field(default=None, description=(
        "Why it is out: " + "; ".join(f"{k} = {v}" for k, v in DROP_KINDS.items()) +
        ". Null when nobody gave a reason: the creator took it out, or nobody decided about it"))
    reason: str = Field(default="", description="Why, in a few words, in the creator's language")
    uncertain: bool = Field(default=False, description=(
        "True when it could have belonged in the reel: the creator should look at it before it is gone"))
    by: Literal["claude", "auto", "creator"] = Field(default="claude", description=(
        "Who decided: Claude, reelcut itself (a pause, a take that was not chosen, or a moment nobody decided about), or the creator"))
    role: Optional[Role] = Field(default=None, description=(
        "The part it had in the reel when it was taken out of it, so that it comes back as it was; null when it was never in"))
    part: Optional[str] = Field(default=None, description=(
        "The part of the video type it served when it was taken out of the reel, so that it comes back as it was"))


class Take(BaseModel):
    clip_id: str = Field(description="Id of the source clip")
    start: float = Field(description="Start in the source clip, seconds")
    end: float = Field(description="End in the source clip, seconds")


class TakeGroup(BaseModel):
    """One line that the creator said more than once, and which of the times is in the reel."""
    line: str = Field(description="What is said, in a few words, in the creator's language")
    takes: List[Take] = Field(description="Every time it is said, in the order they were filmed")
    chosen: int = Field(default=0, description="Which take is in the reel: its place in `takes`, from 0")
    reason: str = Field(default="", description="Why that take, in a few words, in the creator's language")
    by: Literal["claude", "creator"] = Field(default="claude", description="Who chose the take")


class EditPlan(BaseModel):
    title: str = Field(description="The reel's name, 2-5 words in the creator's language: the project is called by it on screen")
    concept: str = Field(description="The story this edit tells: one sentence, at most 15 words, in the creator's language")
    segments: List[Segment]
    overlays: List[TextOverlay]
    layers: List[Layer] = Field(default_factory=list, description=(
        "What is shown OVER the main picture while the segments and their sound go on underneath: "
        "B-roll over speech, a picture inside the picture, a logo. Empty for a reel that needs none"))
    sounds: List[Sound] = Field(default_factory=list, description=(
        "Sounds heard on top of the reel's own sound: effects and voice-over, from the sound files the creator "
        "uploaded or recorded in the editor. Empty for a reel that has none"))
    captions: bool = Field(description="Burn word-by-word subtitles of the speech")
    music_mood: Optional[str] = Field(
        description="Suggested music mood, or null if the reel should rely on its own sound")
    ig_caption: str = Field(description="Post caption for Instagram, in the reel's language")
    hashtags: List[str] = Field(description="Hashtags for the post")
    cover_time: float = Field(description="Output-timeline second that makes the best cover frame")
    notes: str = Field(description=(
        "Empty string unless the creator has to act on something (a missing shot, footage too weak to use). "
        "Then one sentence, at most 20 words, in the creator's language"))
    fade_in: bool = Field(default=False, description="Fade in from black at the very start")
    fade_out: bool = Field(default=False, description="Fade out to black at the very end")
    music_start: float = Field(default=0.0, description=(
        "Second of the music file that is heard when the reel starts (0 = the song from its beginning)"))
    music_levels: List[LevelPoint] = Field(default_factory=list, description=(
        "Level points on the music along the reel: `t` = second of the reel, `v` = how loud the music is there, "
        "1.0 = the level the creator set for the music, 0 = silent (0-2). Straight lines between the points. Empty = one steady level"))
    clean_voice: bool = Field(default=False, description=(
        "Voice clean-up: take the steady background noise (hiss, hum, an air conditioner) down under the speech of every clip"))
    even_voice: bool = Field(default=False, description=(
        "Voice clean-up: bring the speech of all the clips to one level, so a clip recorded quieter is not quieter in the reel"))
    dropped: List[Dropped] = Field(default_factory=list, description=(
        "What of the raw footage is not in the reel, and why. Not part of the picture or the sound"))
    takes: List[TakeGroup] = Field(default_factory=list, description=(
        "Lines said more than once, and which time is in the reel. Not part of the picture or the sound"))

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

    # --- music ------------------------------------------------------------
    def music_level_at(self, t: float) -> float:
        """How loud the music is at second `t` of the reel, as a part of its own level: the line
        through the music's level points (flat before the first one and after the last)."""
        return _on_line(self.music_levels, t) if self.music_levels else 1.0

    def tidy_music(self) -> None:
        """Keep the music's start point and its level points in order and in range. Points past the
        end of the reel (it got shorter) become one point on its last moment, so what is heard
        until then does not change. timing.js (tidyMusic) does the same in the editor."""
        ms = self.music_start
        self.music_start = round(min(3600.0, max(0.0, ms)), 2) if isinstance(ms, (int, float)) and ms == ms else 0.0
        pts = sorted((LevelPoint(t=max(0.0, p.t), v=min(2.0, max(0.0, p.v))) for p in self.music_levels if p.t == p.t and p.v == p.v),
                     key=lambda p: p.t)
        total = self.duration()
        out = [p for p in pts if p.t <= total]
        if pts and pts[-1].t > total and not (out and total - out[-1].t < LEVEL_GAP):
            out.append(LevelPoint(t=total, v=_on_line(pts, total)))
        kept: List[LevelPoint] = []
        for p in out:
            p.t, p.v = round(p.t, 3), round(p.v, 3)
            if kept and p.t - kept[-1].t < LEVEL_GAP:
                continue
            kept.append(p)
        self.music_levels = kept[:MAX_LEVEL_POINTS]

    # --- io ---------------------------------------------------------------
    def save(self, path: Path) -> None:
        write_text_atomic(path, json.dumps(self.model_dump(), ensure_ascii=False, indent=2))

    @classmethod
    def load(cls, path: Path) -> "EditPlan":
        return cls.model_validate_json(path.read_text(encoding="utf-8"))


class Revision(BaseModel):
    """Claude's message to the creator, and the edit it goes with. The first edit comes from Claude in
    this shape; after a change it holds the plan that Claude's operations (edits.py) came to."""
    reply: str = Field(description=(
        "Your message to the creator, in their language: one or two short sentences, about 30 words at most. "
        "The gist of what you did, plus anything you could not do. No lists, no timestamps, no shot-by-shot "
        "walkthrough. If they asked a question, answer it in up to three short sentences."))
    changed: bool = Field(description="True when `plan` is a new edit; false when it is the edit as it was")
    plan: EditPlan


# ----------------------------------------------------------------------------- what Claude answers with
# The first edit is a selection: which moments go in, in what order, and what stays out and why. Every
# field is required and there is no polish in it, so the shape stays small; the code builds the edit
# plan from it with the defaults of every polish field (director.plan_from).



class Keep(BaseModel):
    clip_id: str = Field(description="Id of the source clip, e.g. 'c1'")
    start: float = Field(description="In-point in the source clip, seconds")
    end: float = Field(description="Out-point in the source clip, seconds")
    role: Role = Field(description="What this piece does in the story")
    part: Optional[str] = Field(description=(
        "The part of the video type this piece serves: its name exactly as listed under # Video type. "
        "Null when there is no video type"))
    reframe: Literal["auto", "center", "left", "right", "fit"] = Field(description=(
        "How a horizontal shot is cropped to 9:16: 'auto' follows faces; left/center/right where the subject is; "
        "'fit' shows the whole picture across the width over a blurred copy of it, only for a wide view a crop would ruin"))
    keep_audio: bool = Field(description="Keep the clip's own sound (speech etc.)")
    reason: str = Field(description="Why this piece, here: at most 8 words, in the creator's language")


class Drop(BaseModel):
    clip_id: str = Field(description="Id of the source clip")
    start: float = Field(description="Start in the source clip, seconds")
    end: float = Field(description="End in the source clip, seconds")
    kind: DropKind = Field(description="Why it is out: " + "; ".join(f"{k} = {v}" for k, v in DROP_KINDS.items()))
    reason: str = Field(description="Why, in a few words, in the creator's language")
    uncertain: bool = Field(description="True when it could have belonged in the reel: the creator should look at it")


class TakeChoice(BaseModel):
    line: str = Field(description="What is said, in a few words, in the creator's language")
    takes: List[Take] = Field(description="Every time the line is said, in the order filmed")
    chosen: int = Field(description="Which take is in the reel: its place in `takes`, from 0")
    reason: str = Field(description="Why that take, in a few words, in the creator's language")


class Selection(BaseModel):
    """The first edit, as Claude writes it."""
    reply: str = Field(description=(
        "Your message to the creator, in their language: one or two short sentences, about 30 words at most: the gist "
        "of the story you built. No lists, no timestamps."))
    title: str = Field(description="The reel's name, 2-5 words in the creator's language: the project is called by it on screen")
    concept: str = Field(description="The story this edit tells: one sentence, at most 15 words, in the creator's language")
    keep: List[Keep] = Field(description="The pieces that go into the reel, in the order they play")
    dropped: List[Drop] = Field(description="What of the footage stays out, and why")
    takes: List[TakeChoice] = Field(description="Every line said more than once, and which time is in the reel")
    notes: str = Field(description=(
        "Empty string unless the creator has to act on something (a missing shot, footage too weak to use). "
        "Then one sentence, at most 20 words, in the creator's language"))
    ig_caption: str = Field(description="Post caption for Instagram, in the reel's language")
    hashtags: List[str] = Field(description="Hashtags for the post")


class HookPiece(BaseModel):
    clip_id: str = Field(description="Id of the source clip")
    start: float = Field(description="In-point in the source clip, seconds")
    end: float = Field(description="Out-point in the source clip, seconds")
    keep_audio: bool = Field(description="Keep the clip's own sound (speech etc.)")


class HookIdea(BaseModel):
    title: str = Field(description="2-4 words naming this opening, in the creator's language")
    why: str = Field(description="Why this opening would stop the scroll: at most 10 words")
    pieces: List[HookPiece] = Field(description="The 1-2 opening pieces that replace the current opening")
    text: str = Field(description="A short hook text shown over the opening, or an empty string if the shot speaks for itself")


class HookIdeas(BaseModel):
    """Alternative openings, as Claude writes them; the code makes HookOptions of them."""
    reply: str = Field(description="One short sentence introducing the options, in the creator's language")
    options: List[HookIdea] = Field(description="Exactly 3 clearly different openings")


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
