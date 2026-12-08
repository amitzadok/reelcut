"""Edit operations: how Claude changes an edit that already exists.

For a revision Claude does not send back a whole plan. It names the changes it wants (trim this
segment, move that text, put a layer over this sentence) by calling the tools in `TOOLS`, and an
`Editor` carries them out on a working copy of the plan. Whatever Claude does not name stays
exactly as the creator left it, so nothing has to be guessed afterwards.

What sits on the reel's timeline (texts, layers, sounds, the music's level points, the cover
frame) follows the picture under it when the segments change, as it does in the editor in the
browser: `anchors` and `reattach` are the arithmetic of timing.js (anchors, place, reattach).
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, ValidationError

from .plan import LAYER_MIN, MAX_LAYERS, MAX_SOUNDS, EditPlan, Layer, Segment, Sound, TextOverlay

PHOTO_ZOOM = 1.12  # how far the slow push-in of a photo goes when nobody said


def _r2(t: float) -> float:  # Math.round(t * 100) / 100, as the editor rounds
    return math.floor(t * 100 + 0.5) / 100


def _r3(t: float) -> float:
    return math.floor(t * 1000 + 0.5) / 1000


# ----------------------------------------------------------------------------- footage and the reel
def words(clip: dict) -> List[dict]:
    return [w for s in clip.get("transcript", []) for w in s["words"]]


def on_screen(plan: EditPlan, t: float):
    """What the main picture shows at output second `t`: (index of the shot, its clip, the second in that clip)."""
    tl = plan.timeline()
    i = max((k for k, (st, _) in enumerate(tl) if t >= st - 1e-6), default=0)
    s = plan.segments[i]
    return i, s.clip_id, s.start + (t - tl[i][0]) * (s.speed or 1.0)


def moment(plan: EditPlan, clip_id: str, src: float, near: Optional[int] = None) -> Optional[float]:
    """The output second at which second `src` of clip `clip_id` is on screen, or None when no shot
    shows it. When several shots do, the one closest to shot `near` (else the first)."""
    tl = plan.timeline()
    hits = [k for k, s in enumerate(plan.segments) if s.clip_id == clip_id and s.start - 0.01 <= src <= s.end + 0.01]
    if not hits:
        return None
    k = min(hits, key=lambda k: abs(k - near)) if near is not None else hits[0]
    s = plan.segments[k]
    return tl[k][0] + min(max((src - s.start) / (s.speed or 1.0), 0.0), tl[k][1])


def tidy_segment(seg: Segment, clip: dict) -> None:
    """A segment's values in range and inside its clip; a picture shown whole only on a wide clip, never zoomed."""
    seg.speed = min(2.0, max(0.5, seg.speed or 1.0))
    seg.start = max(0.0, min(seg.start, clip["duration"] - 0.1))
    seg.end = max(seg.start + 0.1, min(seg.end, clip["duration"]))
    seg.transition_duration = min(1.5, max(0.1, seg.transition_duration or 0.4))
    seg.volume = min(2.0, max(0.0, seg.volume if seg.volume is not None else 1.0))
    seg.tidy_levels()
    seg.tidy_zoom()
    if seg.reframe == "fit":
        if clip["display_w"] / clip["display_h"] <= 9 / 16 + 0.01:
            seg.reframe = "auto"
        else:
            seg.zoom, seg.zooms = "none", []


def snap_cuts(seg: Segment, clip: dict, start: bool = True, end: bool = True) -> None:
    """Move a cut that falls in the middle of a word to the edge of that word."""
    for w in words(clip):
        if start and w["start"] < seg.start < w["end"]:
            seg.start = max(0.0, w["start"] - 0.05)
        if end and w["start"] < seg.end < w["end"]:
            seg.end = min(clip["duration"], w["end"] + 0.08)


def fit_layer(layer: Layer, total: float) -> bool:
    """Keep a layer inside a reel of `total` seconds: it starts in it and ends with it at the
    latest. False when nothing of it is left to show. timing.js (fitLayer) does the same."""
    layer.at = _r3(max(0.0, layer.at))
    if layer.at > total - LAYER_MIN + 1e-6:
        return False
    if layer.at + layer.out_duration() > total + 1e-6:
        layer.end = _r3(layer.start + (total - layer.at) * (layer.speed or 1.0))
    return layer.out_duration() >= LAYER_MIN - 1e-6


# ----------------------------------------------------------------------------- what follows its picture
def _anchor_at(plan: EditPlan, tl: list, t: float) -> Optional[dict]:
    """Which shot second `t` of the reel belongs to, and which second of the source clip it shows."""
    if not tl:
        return None
    i = max((k for k, (st, _d) in enumerate(tl) if t >= st - 1e-6), default=0)
    s = plan.segments[i]
    return {"seg": s, "clip": s.clip_id, "src": s.start + (t - tl[i][0]) * (s.speed or 1.0), "i": i}


def anchors(plan: EditPlan) -> dict:
    """Remember the picture under every text, layer, sound, music level point and the cover frame,
    before the segments change. `reattach` puts them back on it afterwards."""
    tl, total = plan.timeline(), plan.duration()

    def held(item, t: float, length: float) -> Optional[dict]:
        a = _anchor_at(plan, tl, t)
        if a is None:
            return None
        shot_end = tl[a["i"]][0] + tl[a["i"]][1]
        a.update(item=item, len=length, inside=min(t + length, shot_end) - t >= 0.6 * length)  # mostly on this one shot
        return a

    layers = []
    for layer in plan.layers:
        a = held(layer, layer.at, layer.out_duration())
        if a:  # an image over the whole reel (a logo) goes on lying over all of it
            a["always"] = layer.kind == "image" and layer.at <= 0.05 and layer.at + a["len"] >= total - 0.05
        layers.append(a)
    music = []
    for p in plan.music_levels:  # a point on the reel's last moment stays on its last moment
        music.append({"last": True, "item": p} if p.t >= total - 0.05 else {**(_anchor_at(plan, tl, p.t) or {}), "item": p})
    return {
        "overlays": [held(o, o.start, o.end - o.start) for o in plan.overlays],
        "layers": layers,
        "sounds": [held(s, s.at, s.out_duration()) for s in plan.sounds],
        "music": music,
        "cover": _anchor_at(plan, tl, plan.cover_time or 0.0),
    }


def _place(plan: EditPlan, tl: list, a: dict) -> Optional[Tuple[int, float]]:
    """Where the anchored picture is now: (index of the shot, second of the reel). None when its shot is gone."""
    i = next((k for k, s in enumerate(plan.segments) if s is a["seg"]), -1)
    if i < 0:
        return None
    s = a["seg"]
    if a["src"] < s.start - 0.01 or a["src"] > s.end + 0.01:
        # the shot was cut in pieces: the moment may now be in another piece of the same clip
        best = -1
        for k, x in enumerate(plan.segments):
            if x.clip_id == a["clip"] and x.start - 0.01 <= a["src"] <= x.end + 0.01 and (best < 0 or abs(k - i) < abs(best - i)):
                best = k
        if best >= 0:
            i, s = best, plan.segments[best]
    return i, tl[i][0] + min(max((a["src"] - s.start) / (s.speed or 1.0), 0.0), tl[i][1])


def reattach(plan: EditPlan, an: dict, drop_orphans: bool = False) -> dict:
    """Put every text, layer, sound, music level point and the cover frame back on its picture,
    after the segments changed. With `drop_orphans`, what lived on a shot that was removed goes
    with it. Returns what went: {"overlays": [...], "layers": [...], "sounds": [...]}."""
    tl, total = plan.timeline(), plan.duration()
    gone: dict = {"overlays": [], "layers": [], "sounds": []}

    def anchor(group: str, item) -> Optional[dict]:
        return next((a for a in an[group] if a and a.get("item") is item), None)

    def within(i: int, t: float, length: float) -> float:  # what lived on one shot stays on that shot
        return max(tl[i][0], min(t, tl[i][0] + tl[i][1] - min(length, tl[i][1])))

    texts = []
    for o in plan.overlays:
        a = anchor("overlays", o)
        p = _place(plan, tl, a) if a else None
        if a and not p and drop_orphans and a["inside"]:
            gone["overlays"].append(o)
            continue
        if p:
            st = within(p[0], p[1], a["len"]) if a["inside"] else p[1]
            o.start, o.end = _r2(st), _r2(st + a["len"])
        o.end = _r2(min(o.end, total))
        o.start = _r2(min(max(o.start, 0.0), max(0.0, o.end - 0.2)))
        texts.append(o)
    plan.overlays = texts

    layers = []
    for layer in plan.layers:
        a = anchor("layers", layer)
        p = _place(plan, tl, a) if a else None
        if a and a.get("always"):
            layer.at, layer.start, layer.end = 0.0, 0.0, _r3(total)
            layers.append(layer)
            continue
        if a and not p and drop_orphans and a["inside"]:
            gone["layers"].append(layer)
            continue
        if p:
            layer.at = _r3(within(p[0], p[1], a["len"]) if a["inside"] else p[1])
        if fit_layer(layer, total):
            layers.append(layer)
        else:
            gone["layers"].append(layer)
    plan.layers = layers

    sounds = []
    for s in plan.sounds:
        a = anchor("sounds", s)
        p = _place(plan, tl, a) if a else None
        if a and not p and drop_orphans and a["inside"]:
            gone["sounds"].append(s)
            continue
        if p:
            s.at = _r3(p[1])
        if s.fit(total):
            sounds.append(s)
        else:
            gone["sounds"].append(s)
    plan.sounds = sounds

    for pt in plan.music_levels:
        a = next((x for x in an["music"] if x.get("item") is pt), None)
        if a and a.get("last"):
            pt.t = total
        elif a and a.get("seg") is not None:
            p = _place(plan, tl, a)
            if p:
                pt.t = p[1]
    plan.tidy_music()

    c = _place(plan, tl, an["cover"]) if an.get("cover") else None
    if c:
        plan.cover_time = _r2(c[1])
    plan.cover_time = min(max(plan.cover_time or 0.0, 0.0), max(0.0, total - 0.1))
    return gone


def _signature(plan: EditPlan) -> list:
    """Everything that decides when each shot is on the reel."""
    return [(id(s), s.clip_id, s.start, s.end, s.speed, s.transition, s.transition_duration) for s in plan.segments]


# ----------------------------------------------------------------------------- the editor
class EditError(ValueError):
    """An operation that cannot be carried out. Its text is what Claude is told."""


KINDS = {"s": ("segment", Segment), "t": ("text", TextOverlay), "l": ("layer", Layer), "a": ("sound", Sound)}
REEL_FIELDS = [f for f in EditPlan.model_fields if f not in ("segments", "overlays", "layers", "sounds")]
ALWAYS_SHOWN = {"l": ("kind", "at", "start", "end"), "a": ("file", "kind", "at", "start", "end")}  # listed even at their defaults


def _why(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in err['loc']) or 'input'}: {err['msg']}" for err in e.errors()[:6])


def _sec(t: float) -> str:
    return f"{t:.2f}"


class Editor:
    """A working copy of an edit plan, and the operations Claude can carry out on it.

    Every segment, text, layer and sound gets an id (s1, t1, l1, a1) that stays with it while the
    edit changes around it. `run` carries out one operation by its tool name; `listing` is the
    edit as Claude is shown it."""

    def __init__(self, plan: EditPlan, index: dict, images: Optional[List[str]] = None,
                 sounds: Optional[Dict[str, float]] = None):
        self.plan = plan.model_copy(deep=True)
        self.clips: dict = index["clips"]
        self.images = images
        self.sounds = sounds
        self.done = 0  # how many operations were carried out
        self._items: Dict[str, BaseModel] = {}
        self._count = {k: 0 for k in KINDS}
        for kind in KINDS:
            for item in self._list(kind):
                self._name(kind, item)

    # --- ids ----------------------------------------------------------------
    def _list(self, kind: str) -> list:
        return {"s": self.plan.segments, "t": self.plan.overlays, "l": self.plan.layers, "a": self.plan.sounds}[kind]

    def _name(self, kind: str, item: BaseModel) -> str:
        self._count[kind] += 1
        ident = f"{kind}{self._count[kind]}"
        self._items[ident] = item
        return ident

    def _id(self, item: BaseModel) -> str:
        return next(k for k, v in self._items.items() if v is item)

    def _ids(self, kind: str) -> List[str]:
        return [self._id(x) for x in self._list(kind)]

    def _get(self, ident, kind: Optional[str] = None) -> Tuple[str, BaseModel]:
        """(kind, the item) of an id that is in the edit now."""
        ident = str(ident).strip().lower()
        item = self._items.get(ident)
        k = ident[:1]
        if kind and k != kind:
            raise EditError(f"'{ident}' is not a {KINDS[kind][0]} id. The {KINDS[kind][0]}s of the edit: {', '.join(self._ids(kind)) or 'none'}.")
        if item is None or not any(x is item for x in self._list(k)):
            there = ", ".join(self._ids(k)) if k in KINDS else ""
            raise EditError(f"Nothing in the edit has the id '{ident}'." + (f" The {KINDS[k][0]}s of the edit: {there or 'none'}." if k in KINDS else ""))
        return k, item

    def _pick(self, ids, kind: Optional[str] = None) -> List[Tuple[str, BaseModel]]:
        if isinstance(ids, str):
            ids = [ids]
        if not isinstance(ids, list) or not ids:
            raise EditError("`ids` must be a list of ids, e.g. [\"s2\"].")
        if kind and [str(x).strip().lower() for x in ids] == ["all"]:
            return [(kind, x) for x in self._list(kind)]
        out: List[Tuple[str, BaseModel]] = []
        for ident in ids:
            k, item = self._get(ident, kind)
            if not any(x is item for _k, x in out):
                out.append((k, item))
        return out

    def _position(self, after) -> int:
        """Where in the list of segments 'after <after>' is."""
        if after is None:
            raise EditError("Say where it goes: `after` is a segment id, \"start\" (it becomes the first) or \"end\".")
        word = str(after).strip().lower()
        if word == "start":
            return 0
        if word == "end":
            return len(self.plan.segments)
        _k, seg = self._get(after, "s")
        return next(i for i, s in enumerate(self.plan.segments) if s is seg) + 1

    # --- values -------------------------------------------------------------
    def _fields(self, kind: str, args: dict, skip: Tuple[str, ...] = ()) -> None:
        name, model = KINDS[kind]
        unknown = [f for f in args if f not in model.model_fields or f in skip]
        if unknown:
            raise EditError(f"A {name} has no field {', '.join(repr(f) for f in unknown)} that this tool can set.")

    def _new(self, kind: str, args: dict) -> BaseModel:
        self._fields(kind, args)
        try:
            return KINDS[kind][1].model_validate(args)
        except ValidationError as e:
            raise EditError(_why(e))

    def _changed(self, kind: str, item: BaseModel, args: dict, skip: Tuple[str, ...] = ()) -> BaseModel:
        """A copy of `item` with the fields in `args` changed, checked."""
        if not args:
            raise EditError("Give at least one field to change.")
        self._fields(kind, args, skip)
        try:
            return KINDS[kind][1].model_validate({**item.model_dump(), **args})
        except ValidationError as e:
            raise EditError(_why(e))

    @staticmethod
    def _take(item: BaseModel, new: BaseModel) -> None:
        for f in type(item).model_fields:
            setattr(item, f, getattr(new, f))

    def _clip(self, clip_id) -> dict:
        clip = self.clips.get(clip_id)
        if clip is None:
            raise EditError(f"There is no clip '{clip_id}'. The clips: {', '.join(self.clips)}.")
        return clip

    def _moment(self, over_clip: str, over_time: float) -> float:
        t = moment(self.plan, over_clip, over_time)
        if t is None:
            shown = [f"{self._id(s)} ({_sec(s.start)}-{_sec(s.end)})" for s in self.plan.segments if s.clip_id == over_clip]
            raise EditError(f"No segment of the reel shows second {over_time} of {over_clip}. "
                            + (f"Segments that show {over_clip}: {', '.join(shown)}." if shown else f"No segment shows {over_clip} at all."))
        return t

    # --- the segments, and what follows them ---------------------------------
    def _reshape(self, change: Callable[[], None], drop_orphans: bool = False) -> str:
        """Carry out a change to the segments; what sits on the timeline then follows its picture.
        Returns a sentence about what went with a removed segment ('' when nothing did)."""
        an, before = anchors(self.plan), _signature(self.plan)
        change()
        if _signature(self.plan) == before:
            return ""
        gone = reattach(self.plan, an, drop_orphans)
        names = [f"{self._id(x)} (a {word})" for group, word in (("overlays", "text"), ("layers", "layer"), ("sounds", "sound"))
                 for x in gone[group]]
        return f" No longer in the reel, with the footage under it: {', '.join(names)}." if names else ""

    def _segment_line(self, seg: Segment) -> str:
        i = next(k for k, s in enumerate(self.plan.segments) if s is seg)
        st, d = self.plan.timeline()[i]
        return f"{self._id(seg)}: {seg.clip_id} {_sec(seg.start)}-{_sec(seg.end)}, on the reel {_sec(st)}-{_sec(st + d)}"

    def _ready(self, seg: Segment, clip: dict, given: dict, was: Optional[Tuple[float, float]] = None) -> None:
        """Make a segment Claude wrote or changed fit its clip. Only the cuts Claude set are moved out of words."""
        if seg.start >= seg.end:
            raise EditError(f"`start` ({seg.start}) must be before `end` ({seg.end}); both are seconds of {seg.clip_id}.")
        if seg.start >= clip["duration"]:
            raise EditError(f"{seg.clip_id} is {clip['duration']:.2f}s long, so nothing starts at {seg.start}.")
        if "zooms" in given and "zoom" not in given and seg.zooms:
            seg.zoom = "keys"
        tidy_segment(seg, clip)
        if seg.keep_audio:
            snap_cuts(seg, clip,
                      start="start" in given and (was is None or abs(seg.start - was[0]) > 1e-6),
                      end="end" in given and (was is None or abs(seg.end - was[1]) > 1e-6))

    def op_edit_segments(self, args: dict) -> str:
        picked = [s for _k, s in self._pick(args.pop("ids", None), "s")]
        news = []
        for seg in picked:  # everything is checked before anything changes
            new = self._changed("s", seg, args, skip=("clip_id",))
            self._ready(new, self._clip(seg.clip_id), args, was=(seg.start, seg.end))
            news.append(new)

        def change() -> None:
            for seg, new in zip(picked, news):
                self._take(seg, new)

        went = self._reshape(change)
        return "Changed. " + "; ".join(self._segment_line(s) for s in picked) + "." + went

    def op_add_segment(self, args: dict) -> str:
        pos = self._position(args.pop("after", None))
        seg = self._new("s", args)
        clip = self._clip(seg.clip_id)
        if clip.get("photo") and "zoom" not in args and "zooms" not in args:
            # a photo that stands still looks dead: one that comes without a word about its zoom moves in slowly
            seg.zoom = "in"
            if "zoom_amount" not in args:
                seg.zoom_amount = PHOTO_ZOOM
        self._ready(seg, clip, args)
        went = self._reshape(lambda: self.plan.segments.insert(pos, seg))
        self._name("s", seg)
        return "Added. " + self._segment_line(seg) + "." + went

    def op_split_segment(self, args: dict) -> str:
        _k, seg = self._get(args.get("id"), "s")
        at = args.get("at")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            raise EditError("`at` is the second of the source clip where the segment is cut in two.")
        if at - seg.start < 0.15 or seg.end - at < 0.15:
            raise EditError(f"`at` must be inside the segment, between {_sec(seg.start + 0.15)} and {_sec(seg.end - 0.15)} of {seg.clip_id}.")
        rest = seg.model_copy(deep=True)

        def change() -> None:
            seg.end, rest.start = _r2(at), _r2(at)
            seg.transition = "cut"  # the two halves play on as one; the transition stays after the second
            i = next(k for k, s in enumerate(self.plan.segments) if s is seg)
            self.plan.segments.insert(i + 1, rest)
            for half in (seg, rest):  # level and zoom points go to the half they are in
                half.tidy_levels()
                half.tidy_zoom()

        went = self._reshape(change)
        self._name("s", rest)
        return f"Cut in two. {self._segment_line(seg)}; {self._segment_line(rest)}." + went

    def op_move_segment(self, args: dict) -> str:
        _k, seg = self._get(args.get("id"), "s")
        after = args.get("after")
        if str(after).strip().lower() == self._id(seg):
            raise EditError("A segment cannot go after itself.")
        self._position(after)  # checked before anything moves

        def change() -> None:
            self.plan.segments[:] = [s for s in self.plan.segments if s is not seg]
            self.plan.segments.insert(self._position(after), seg)

        went = self._reshape(change)
        return "Moved. " + self._segment_line(seg) + "." + went

    # --- texts ----------------------------------------------------------------
    def _text_ready(self, o: TextOverlay) -> None:
        total = self.plan.duration()
        o.start, o.end = max(0.0, o.start), min(o.end, total)
        o.tidy()
        if not (o.start < total and o.end > o.start):
            raise EditError(f"The text would never be on screen: the reel is {_sec(total)}s long, and `start` must be before `end`.")

    def op_add_text(self, args: dict) -> str:
        o = self._new("t", args)
        self._text_ready(o)
        self.plan.overlays.append(o)
        return f"Added as {self._name('t', o)}, on the reel {_sec(o.start)}-{_sec(o.end)}."

    def op_edit_texts(self, args: dict) -> str:
        picked = [o for _k, o in self._pick(args.pop("ids", None), "t")]
        news = []
        for o in picked:
            new = self._changed("t", o, args)
            if "position" in args and "x" not in args and "y" not in args:
                new.x = new.y = None  # a text sent to a fixed place lets go of the place it was dragged to
            self._text_ready(new)
            news.append(new)
        for o, new in zip(picked, news):
            self._take(o, new)
        return "Changed. " + "; ".join(f"{self._id(o)} on the reel {_sec(o.start)}-{_sec(o.end)}" for o in picked) + "."

    # --- layers ---------------------------------------------------------------
    def _layer_ready(self, layer: Layer, given: dict, new: bool) -> None:
        if layer.kind == "image":
            layer.image = Path(layer.image or "").name
            if not layer.image or (self.images is not None and layer.image not in self.images):
                raise EditError(f"There is no uploaded image '{layer.image}'. Uploaded images: {', '.join(self.images or []) or 'none'}.")
            layer.clip_id, layer.start, layer.end = "", 0.0, min(600.0, max(LAYER_MIN, layer.end - layer.start))
        else:
            clip = self._clip(layer.clip_id)
            if layer.start >= layer.end:
                raise EditError(f"`start` ({layer.start}) must be before `end` ({layer.end}); both are seconds of {layer.clip_id}.")
            layer.image = ""
            layer.start = max(0.0, min(layer.start, clip["duration"] - 0.1))
            layer.end = max(layer.start + 0.1, min(layer.end, clip["duration"]))
            if layer.reframe == "track":
                layer.reframe = "auto"
        layer.tidy()
        if layer.over_clip and layer.over_time is not None:
            layer.at = self._moment(layer.over_clip, layer.over_time)
        elif new and "at" not in given:
            raise EditError("Say when the layer appears: `over_clip` with `over_time`, or `at`.")
        layer.over_clip = layer.over_time = None
        total = self.plan.duration()
        if not fit_layer(layer, total):
            raise EditError(f"The layer would not be seen: it would appear at {_sec(layer.at)} and the reel is {_sec(total)}s long.")

    def op_add_layer(self, args: dict) -> str:
        if len(self.plan.layers) >= MAX_LAYERS:
            raise EditError(f"The reel already has {MAX_LAYERS} layers, which is the most it can have.")
        layer = self._new("l", args)
        self._layer_ready(layer, args, new=True)
        self.plan.layers.append(layer)
        return f"Added as {self._name('l', layer)}, on the reel {_sec(layer.at)}-{_sec(layer.at + layer.out_duration())}."

    def op_edit_layers(self, args: dict) -> str:
        picked = [x for _k, x in self._pick(args.pop("ids", None), "l")]
        news = []
        for layer in picked:
            new = self._changed("l", layer, args, skip=("kind",))
            self._layer_ready(new, args, new=False)
            news.append(new)
        for layer, new in zip(picked, news):
            self._take(layer, new)
        return "Changed. " + "; ".join(f"{self._id(x)} on the reel {_sec(x.at)}-{_sec(x.at + x.out_duration())}" for x in picked) + "."

    # --- sounds ---------------------------------------------------------------
    def _sound_ready(self, s: Sound, given: dict, new: bool) -> None:
        s.file = Path(s.file or "").name
        if not s.file or (self.sounds is not None and s.file not in self.sounds):
            raise EditError(f"There is no uploaded sound '{s.file}'. Uploaded sounds: {', '.join(self.sounds or {}) or 'none'}.")
        s.tidy(self.sounds.get(s.file) if self.sounds else None)
        if s.over_clip and s.over_time is not None:
            s.at = self._moment(s.over_clip, s.over_time)
        elif new and "at" not in given:
            raise EditError("Say when the sound starts: `over_clip` with `over_time`, or `at`.")
        s.over_clip = s.over_time = None
        s.at = round(max(0.0, s.at), 3)
        total = self.plan.duration()
        if not s.fit(total):
            raise EditError(f"The sound would not be heard: it would start at {_sec(s.at)} and the reel is {_sec(total)}s long.")

    def op_add_sound(self, args: dict) -> str:
        if len(self.plan.sounds) >= MAX_SOUNDS:
            raise EditError(f"The reel already has {MAX_SOUNDS} sounds, which is the most it can have.")
        s = self._new("a", args)
        self._sound_ready(s, args, new=True)
        self.plan.sounds.append(s)
        return f"Added as {self._name('a', s)}, on the reel {_sec(s.at)}-{_sec(s.at + s.out_duration())}."

    def op_edit_sounds(self, args: dict) -> str:
        picked = [x for _k, x in self._pick(args.pop("ids", None), "a")]
        news = []
        for s in picked:
            new = self._changed("a", s, args)
            self._sound_ready(new, args, new=False)
            news.append(new)
        for s, new in zip(picked, news):
            self._take(s, new)
        return "Changed. " + "; ".join(f"{self._id(x)} on the reel {_sec(x.at)}-{_sec(x.at + x.out_duration())}" for x in picked) + "."

    # --- the reel itself ------------------------------------------------------
    def op_edit_reel(self, args: dict) -> str:
        if not args:
            raise EditError("Give at least one field to change.")
        unknown = [f for f in args if f not in REEL_FIELDS]
        if unknown:
            raise EditError(f"The reel has no field {', '.join(repr(f) for f in unknown)} that this tool can set. "
                            "Segments, texts, layers and sounds have tools of their own.")
        try:
            new = EditPlan.model_validate({**self.plan.model_dump(include=set(REEL_FIELDS)), **args, "segments": [], "overlays": []})
        except ValidationError as e:
            raise EditError(_why(e))
        for f in args:
            setattr(self.plan, f, getattr(new, f))
        self.plan.tidy_music()
        self.plan.cover_time = min(max(0.0, self.plan.cover_time), max(0.0, self.plan.duration() - 0.1))
        return "Changed: " + ", ".join(args) + "."

    # --- removing -------------------------------------------------------------
    def op_remove(self, args: dict) -> str:
        picked = self._pick(args.get("ids"))
        segs = [x for k, x in picked if k == "s"]
        if segs and len(segs) >= len(self.plan.segments):
            raise EditError("A reel needs at least one segment. Add the new segments first, then remove these.")
        names = [self._id(x) for _k, x in picked]
        for k, x in picked:
            if k != "s":
                self._list(k)[:] = [y for y in self._list(k) if y is not x]

        def change() -> None:
            self.plan.segments[:] = [s for s in self.plan.segments if not any(s is x for x in segs)]

        # as Delete does in the editor: what sat on a removed segment goes with it
        went = self._reshape(change, drop_orphans=True) if segs else ""
        return f"Removed {', '.join(names)}." + went

    # --- for Claude -----------------------------------------------------------
    def run(self, name: str, args) -> Tuple[str, bool]:
        """Carry out the operation of tool `name`. Returns what Claude is told, and whether it failed.
        An operation that fails changes nothing."""
        op = getattr(self, "op_" + str(name), None)
        if op is None:
            return f"There is no tool '{name}'.", True
        if not isinstance(args, dict):
            return "The tool's input must be a JSON object.", True
        try:
            text = op(dict(args))
        except EditError as e:
            return str(e), True
        self.done += 1
        return text, False

    def listing(self) -> str:
        """The edit as Claude is shown it: one line per item, with the id the tools take and when
        the item is on the reel. A field that is not listed has its default value."""
        tl = self.plan.timeline()

        def row(kind: str, item: BaseModel, **first) -> str:
            data = item.model_dump(exclude_defaults=True)
            for f in ALWAYS_SHOWN.get(kind, ()):
                data.setdefault(f, getattr(item, f))
            return json.dumps({"id": self._id(item), **first, **data}, ensure_ascii=False)

        reel = {"duration": round(self.plan.duration(), 2), **self.plan.model_dump(include=set(REEL_FIELDS))}
        lines = ["reel: " + json.dumps(reel, ensure_ascii=False), "segments, in the order they play:"]
        lines += [row("s", s, on_reel=[round(tl[i][0], 2), round(tl[i][0] + tl[i][1], 2)]) for i, s in enumerate(self.plan.segments)]
        for kind, title in (("t", "texts"), ("l", "layers"), ("a", "sounds")):
            lines.append(f"{title}:" if self._list(kind) else f"{title}: none")
            lines += [row(kind, x) for x in self._list(kind)]
        return "\n".join(lines)


# ----------------------------------------------------------------------------- the tools
def _properties(model, skip: Tuple[str, ...] = ()) -> Tuple[dict, List[str]]:
    """(properties, required) of a plan model for a tool's input schema: the same fields with the
    same descriptions, so a field added to the plan is one Claude can set."""
    full = model.model_json_schema()
    defs = full.get("$defs", {})

    def clean(node):
        if isinstance(node, list):
            return [clean(x) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            node = {**defs[node["$ref"].rsplit("/", 1)[1]], **{k: v for k, v in node.items() if k != "$ref"}}
        out = {}
        for k, v in node.items():
            if k == "title":
                continue
            out[k] = {name: clean(sub) for name, sub in v.items()} if k == "properties" else clean(v)
        return out

    props = {k: clean(v) for k, v in full["properties"].items() if k not in skip}
    return props, [k for k in full.get("required", []) if k not in skip]


def _tool(name: str, description: str, properties: dict, required: List[str]) -> dict:
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": properties, "required": required}}


def _ids(what: str, example: str) -> dict:
    return {"type": "array", "items": {"type": "string"},
            "description": f"Ids of the {what} to change, as listed in the edit, e.g. [\"{example}\"]; [\"all\"] for every one of them"}


def _tools() -> List[dict]:
    seg, seg_req = _properties(Segment)
    text, text_req = _properties(TextOverlay)
    layer, _ = _properties(Layer)
    sound, sound_req = _properties(Sound)
    reel, _ = _properties(EditPlan, skip=("segments", "overlays", "layers", "sounds"))
    after = {"type": "string", "description": "Where the segment goes: the id of the segment it comes after, \"start\" to make it the first, or \"end\""}
    same = "Only the fields you give change; every other field stays as it is. The same change is made to every id you list."
    return [
        _tool("edit_segments",
              "Change segments that are in the edit: trim (`start`, `end`), speed, framing, zoom, look, transition, sound. " + same +
              " A cut you set on a segment whose sound is kept is moved out of the middle of a word for you. "
              "What sits on the reel over a segment follows its picture when the segment gets shorter or longer.",
              {"ids": _ids("segments", "s2"), **{k: v for k, v in seg.items() if k != "clip_id"}}, ["ids"]),
        _tool("add_segment",
              "Put a new segment into the reel: a stretch of a source clip. Everything after it moves later by itself. "
              "The answer gives its id.",
              {**seg, "after": after}, seg_req + ["after"]),
        _tool("split_segment",
              "Cut one segment in two at a second of its source clip, with nothing taken out. The first half keeps the id, the "
              "second gets a new one; level and zoom points go to the half they are in. To take a stretch out of the middle "
              "of a segment (a filler word, a pause), split it and then trim the second half's `start`.",
              {"id": {"type": "string", "description": "Id of the segment"},
               "at": {"type": "number", "description": "Second of the source clip where the cut goes, inside the segment"}}, ["id", "at"]),
        _tool("move_segment", "Move one segment to another place in the order. What sits on the reel over it moves with it.",
              {"id": {"type": "string", "description": "Id of the segment"}, "after": after}, ["id", "after"]),
        _tool("add_text",
              "Put a new on-screen text on the reel. `start` and `end` are seconds of the reel as it is now. The answer gives its id.",
              text, text_req),
        _tool("edit_texts",
              "Change on-screen texts that are in the edit: wording, time on the reel, place, look. " + same +
              " Setting `position` puts a text that was placed by hand back in that fixed place.",
              {"ids": _ids("texts", "t1"), **text}, ["ids"]),
        _tool("add_layer",
              "Put footage or an uploaded image over the main picture (B-roll over speech, a window, a logo). Say when it "
              "appears with `over_clip` and `over_time`, or with `at`. The answer gives its id.",
              layer, []),
        _tool("edit_layers", "Change layers that are in the edit. " + same + " To move one, give `over_clip` with `over_time`, or `at`.",
              {"ids": _ids("layers", "l1"), **{k: v for k, v in layer.items() if k != "kind"}}, ["ids"]),
        _tool("add_sound",
              "Put an uploaded sound on the reel: an effect or a voice-over. Say when it starts with `over_clip` and "
              "`over_time`, or with `at`. The answer gives its id.",
              sound, sound_req),
        _tool("edit_sounds", "Change sounds that are in the edit. " + same + " To move one, give `over_clip` with `over_time`, or `at`.",
              {"ids": _ids("sounds", "a1"), **sound}, ["ids"]),
        _tool("edit_reel",
              "Change what belongs to the reel as a whole: subtitles on or off, the post's caption and hashtags, the cover frame, "
              "fades at the start and the end, the music's start and level points, the voice clean-up, title, concept, notes. "
              "Only the fields you give change.",
              reel, []),
        _tool("remove",
              "Take segments, texts, layers or sounds out of the edit. What sat on the reel over a removed segment (a text, "
              "a layer, an effect) goes with it, and everything after it moves earlier by itself.",
              {"ids": {"type": "array", "items": {"type": "string"},
                       "description": "Ids of what to remove, of any kind, e.g. [\"s3\", \"t1\"]"}}, ["ids"]),
    ]


TOOLS = _tools()
