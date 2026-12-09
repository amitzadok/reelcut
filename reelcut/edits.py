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

from . import decisions
from .plan import DROP_KINDS, LAYER_MIN, MAX_LAYERS, MAX_SOUNDS, Dropped, EditPlan, Layer, Segment, Sound, TextOverlay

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


def _place(plan: EditPlan, tl: list, a: dict, joined: Optional[dict] = None) -> Optional[Tuple[int, float]]:
    """Where the anchored picture is now: (index of the shot, second of the reel). None when its shot is gone."""
    i = next((k for k, s in enumerate(plan.segments) if s is a["seg"]), -1)
    if i < 0 and joined and id(a["seg"]) in joined:
        # the shot was joined to the piece next to it (the stretch between them came back): that piece shows it now
        s = joined[id(a["seg"])]
        i = next((k for k, x in enumerate(plan.segments) if x is s), -1)
        if i >= 0:
            return i, tl[i][0] + min(max((a["src"] - s.start) / (s.speed or 1.0), 0.0), tl[i][1])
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


def reattach(plan: EditPlan, an: dict, drop_orphans: bool = False, joined: Optional[dict] = None) -> dict:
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
        p = _place(plan, tl, a, joined) if a else None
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
        p = _place(plan, tl, a, joined) if a else None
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
        p = _place(plan, tl, a, joined) if a else None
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
            p = _place(plan, tl, a, joined)
            if p:
                pt.t = p[1]
    plan.tidy_music()

    c = _place(plan, tl, an["cover"], joined) if an.get("cover") else None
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
LISTS = ("segments", "overlays", "layers", "sounds", "dropped", "takes")   # each has tools of its own
REEL_FIELDS = [f for f in EditPlan.model_fields if f not in LISTS]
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
                 sounds: Optional[Dict[str, float]] = None, by: str = "claude", parts: Optional[List[str]] = None):
        self.plan = plan.model_copy(deep=True)
        # the parts of the reel's video type (templates.py), [] without one: a part that is not one of them (the
        # creator chose another type, or none) is forgotten
        self.parts = list(parts or [])
        for x in self.plan.segments + self.plan.dropped:
            if x.part is not None and x.part not in self.parts:
                x.part = None
        self.index = index
        self.clips: dict = index["clips"]
        self.images = images
        self.sounds = sounds
        self.by = by  # who the decisions are made by: Claude, or the creator on the decisions page
        self.done = 0  # how many operations were carried out
        self._items: Dict[str, BaseModel] = {}
        self._count = {k: 0 for k in KINDS}
        self._marks: Dict[str, BaseModel] = {}   # the dropped stretches (d1..) and the lines said more than once (g1..)
        self._mcount = {"d": 0, "g": 0}
        for kind in KINDS:
            for item in self._list(kind):
                self._name(kind, item)
        self.settle()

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

    def _mark(self, kind: str, item: BaseModel) -> str:
        """The id of a dropped stretch (d) or of a line said more than once (g); a new one gets the next free id."""
        for k, v in self._marks.items():
            if v is item:
                return k
        self._mcount[kind] += 1
        ident = f"{kind}{self._mcount[kind]}"
        self._marks[ident] = item
        return ident

    def _marked(self, ident, kind: str) -> BaseModel:
        ident = str(ident).strip().lower()
        pool = self.plan.dropped if kind == "d" else self.plan.takes
        item = self._marks.get(ident)
        if item is None or not any(x is item for x in pool):
            what = "dropped stretches" if kind == "d" else "lines said more than once"
            there = ", ".join(self._mark(kind, x) for x in pool)
            raise EditError(f"Nothing in the edit has the id '{ident}'. The {what}: {there or 'none'}.")
        return item

    def _name_new(self) -> None:
        """Ids for the segments a change made (a segment cut in two around a stretch that went)."""
        for seg in self.plan.segments:
            if not any(v is seg for v in self._items.values()):
                self._name("s", seg)

    def settle(self) -> None:
        """Make the decisions whole again (decisions.settle): what nobody decided about is marked."""
        decisions.settle(self.plan, self.index)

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
    def _reshape(self, change: Callable[[], None], drop_orphans: bool = False, joined: Optional[dict] = None) -> str:
        """Carry out a change to the segments; what sits on the timeline then follows its picture.
        Returns a sentence about what went with a removed segment ('' when nothing did)."""
        an, before = anchors(self.plan), _signature(self.plan)
        change()
        if _signature(self.plan) == before:
            return ""
        gone = reattach(self.plan, an, drop_orphans, joined)
        names = [f"{self._id(x)} (a {word})" for group, word in (("overlays", "text"), ("layers", "layer"), ("sounds", "sound"))
                 for x in gone[group]]
        return f" No longer in the reel, with the footage under it: {', '.join(names)}." if names else ""

    def _segment_line(self, seg: Segment) -> str:
        i = next(k for k, s in enumerate(self.plan.segments) if s is seg)
        st, d = self.plan.timeline()[i]
        return f"{self._id(seg)}: {seg.clip_id} {_sec(seg.start)}-{_sec(seg.end)}, on the reel {_sec(st)}-{_sec(st + d)}"

    def _part(self, part) -> None:
        if part is None:
            return
        if not self.parts:
            raise EditError("This reel has no video type: leave `part` out.")
        if part not in self.parts:
            raise EditError("`part` is one of the parts of the video type, exactly as written: " + ", ".join(self.parts) + ".")

    def _ready(self, seg: Segment, clip: dict, given: dict, was: Optional[Tuple[float, float]] = None) -> None:
        """Make a segment Claude wrote or changed fit its clip. Only the cuts Claude set are moved out of words."""
        if "part" in given:
            self._part(seg.part)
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

    # --- what goes in and what stays out ---------------------------------------
    def _stretch(self, args: dict) -> Tuple[str, float, float]:
        cid = args.get("clip_id")
        clip = self._clip(cid)
        a, b = args.get("start"), args.get("end")
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b)):
            raise EditError("`start` and `end` are seconds of the source clip.")
        a, b = max(0.0, float(a)), min(float(b), clip["duration"])
        if b - a < decisions.TINY:
            raise EditError(f"`start` ({args.get('start')}) must be before `end` ({args.get('end')}), inside {cid} (0-{clip['duration']:.2f}).")
        a, b = decisions.word_range(clip, a, b)
        return cid, a, b

    def _said(self, cid: str, a: float, b: float) -> str:
        text = decisions.said(self.clips[cid], a, b)
        return f" (said: \"{text}\")" if text else ""

    def op_drop(self, args: dict) -> str:
        cid, a, b = self._stretch(args)
        # a segment the stretch asked for covers whole goes whole, also when it begins or ends inside a word
        # (the edges of the words would leave a sliver of it behind)
        a1, b1 = float(args["start"]), float(args["end"])
        for s in self.plan.segments:
            if s.clip_id == cid and s.start >= a1 - 0.02 and s.end <= b1 + 0.02:
                a, b = min(a, s.start), max(b, s.end)
        kind = args.get("kind")
        if kind is not None and kind not in DROP_KINDS:
            raise EditError(f"`kind` is one of: {', '.join(DROP_KINDS)}.")
        if kind is None and self.by == "claude":
            raise EditError(f"Say why it goes: `kind` is one of: {', '.join(DROP_KINDS)}.")
        test = self.plan.model_copy(deep=True)
        decisions.cut_out(test, cid, a, b)
        if not test.segments:
            raise EditError("A reel needs at least one segment: this would take out all of it. Put something else in first.")
        # The decision is about what leaves the reel (with a sliver too short to stay on its own), and remembers
        # the part it had there, so that it comes back as it was. Around it, what was decided before stays.
        a0, b0 = decisions.cut_span(self.plan, cid, a, b)
        mine = [s for s in self.plan.segments if s.clip_id == cid and s.end > a0 + 1e-6 and s.start < b0 - 1e-6]
        most = max(mine, key=lambda s: min(s.end, b) - max(s.start, a)) if mine else None
        if mine:
            a0, b0 = max(a0, min(s.start for s in mine)), min(b0, max(s.end for s in mine))
        went = self._reshape(lambda: decisions.cut_out(self.plan, cid, a, b), drop_orphans=True)
        a, b = round(a0, 3), round(b0, 3)
        decisions.carve(self.plan.dropped, cid, a, b)   # this decision about the stretch replaces any before it
        d = Dropped(clip_id=cid, start=a, end=b, kind=kind, reason=str(args.get("reason") or "")[:200],
                    uncertain=bool(args.get("uncertain")), by=self.by, role=most.role if most else None,
                    part=most.part if most else None)
        self.plan.dropped.append(d)
        self._name_new()
        return f"Dropped {cid} {_sec(a)}-{_sec(b)}{self._said(cid, a, b)} as {self._mark('d', d)}." + went

    def op_bring_back(self, args: dict) -> str:
        ids = args.get("ids")
        if isinstance(ids, str):
            ids = [ids]
        if not isinstance(ids, list) or not ids:
            raise EditError("`ids` must be a list of ids of dropped stretches, e.g. [\"d2\"].")
        picked = []
        for ident in ids:
            d = self._marked(ident, "d")
            if not any(x is d for x in picked):
                picked.append(d)
        at = self._position(args["after"]) if args.get("after") is not None else None
        role = args.get("role")
        if role is not None and role not in Segment.model_fields["role"].annotation.__args__:
            raise EditError("`role` is one of: " + ", ".join(Segment.model_fields["role"].annotation.__args__) + ".")
        part = args.get("part")
        self._part(part)
        segs: List[Segment] = []

        def change() -> None:
            nonlocal at
            for d in sorted(picked, key=lambda d: (list(self.clips).index(d.clip_id), d.start)):
                seg = decisions.put_back(self.plan, self.index, d.clip_id, d.start, d.end, at=at, role=role or d.role,
                                         part=part or d.part, reason=str(args.get("reason") or "")[:200], joined=joined)
                segs.append(seg)
                if at is not None:   # the next one goes after this one
                    at = next(k for k, s in enumerate(self.plan.segments) if s is seg) + 1
            self.plan.dropped[:] = [x for x in self.plan.dropped if not any(x is d for d in picked)]

        joined: dict = {}
        went = self._reshape(change, joined=joined)
        self._name_new()
        once = [s for k, s in enumerate(segs) if not any(s is x for x in segs[:k])]   # two stretches may lengthen one segment
        return "Back in the reel. " + "; ".join(self._segment_line(s) for s in once) + "." + went

    def op_choose_take(self, args: dict) -> str:
        g = self._marked(args.get("id"), "g")
        n = args.get("take")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(g.takes):
            raise EditError(f"`take` is the number of the take, 1-{len(g.takes)}.")
        new, old = g.takes[n - 1], g.takes[g.chosen] if 0 <= g.chosen < len(g.takes) else None
        clip = self.clips[new.clip_id]
        if decisions.take_in_reel(self.plan, clip, new):
            g.chosen, g.by = n - 1, self.by
            g.reason = str(args.get("reason") or g.reason)[:200]
            return f"Take {n} is already the one in the reel."
        olds = [t for t in g.takes if t is not new and decisions.take_in_reel(self.plan, self.clips[t.clip_id], t)]
        test = self.plan.model_copy(deep=True)
        for t in olds:
            decisions.cut_out(test, t.clip_id, t.start, t.end)
        like = next((s for s in self.plan.segments if old is not None and s.clip_id == old.clip_id and s.start <= old.end and s.end >= old.start), None)
        like = like.model_copy(deep=True) if like is not None else None

        def change() -> None:
            at = None
            for t in olds:
                k = decisions.cut_out(self.plan, t.clip_id, t.start, t.end)
                at = k if at is None else at
            decisions.put_back(self.plan, self.index, new.clip_id, new.start, new.end, at=at,
                               role=like.role if like else None, part=like.part if like else None,
                               reason=like.reason if like else "", like=like, joined=joined)
            for t in olds:
                decisions.carve(self.plan.dropped, t.clip_id, t.start, t.end)
                self.plan.dropped.append(Dropped(clip_id=t.clip_id, start=t.start, end=t.end, kind="repeat", reason="", by=self.by))

        joined: dict = {}
        went = self._reshape(change, joined=joined)
        self._name_new()
        g.chosen, g.by = n - 1, self.by
        g.reason = str(args.get("reason") or "")[:200]
        seg = next(s for s in self.plan.segments if s.clip_id == new.clip_id and s.start <= new.start + 0.2 and s.end >= new.end - 0.2)
        return f"Take {n} is in the reel now. {self._segment_line(seg)}." + went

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
        if self.by == "claude":
            # a segment whose footage is in the reel only there goes with `drop`, which says why; a second copy of
            # footage that stays in the reel (a piece shown twice) can go, since nothing of the footage leaves
            rest = [s for s in self.plan.segments if not any(s is x for x in segs)]
            alone = [x for x in segs if decisions.subtract((x.start, x.end), [(s.start, s.end) for s in rest if s.clip_id == x.clip_id])]
            if alone:
                raise EditError(f"{', '.join(self._id(x) for x in alone)}: a segment is taken out with `drop`, which says why it goes "
                                "(its clip_id, start and end are in the edit). `remove` takes a segment only when the same footage "
                                "stays in the reel in another segment.")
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
        for i, s in enumerate(self.plan.segments):
            words = decisions.said(self.clips[s.clip_id], s.start, s.end) if s.keep_audio and s.clip_id in self.clips else ""
            lines.append(row("s", s, on_reel=[round(tl[i][0], 2), round(tl[i][0] + tl[i][1], 2)], **({"said": words} if words else {})))
        for kind, title in (("t", "texts"), ("l", "layers"), ("a", "sounds")):
            lines.append(f"{title}:" if self._list(kind) else f"{title}: none")
            lines += [row(kind, x) for x in self._list(kind)]
        lines.append("dropped, not in the reel (in the order filmed):" if self.plan.dropped else "dropped: none")
        for d in self.plan.dropped:
            data = {"id": self._mark("d", d), **d.model_dump(exclude={f for f in ("role", "part") if getattr(d, f) is None})}
            words = decisions.said(self.clips[d.clip_id], d.start, d.end) if d.clip_id in self.clips else ""
            lines.append(json.dumps({**data, **({"said": words} if words else {})}, ensure_ascii=False))
        lines.append("lines said more than once:" if self.plan.takes else "lines said more than once: none")
        for g in self.plan.takes:
            takes = [{"take": k + 1, "clip_id": t.clip_id, "start": t.start, "end": t.end,
                      "in_reel": decisions.take_in_reel(self.plan, self.clips[t.clip_id], t)} for k, t in enumerate(g.takes)]
            lines.append(json.dumps({"id": self._mark("g", g), "line": g.line, "takes": takes, "chosen": g.chosen + 1,
                                     "reason": g.reason, "by": g.by}, ensure_ascii=False))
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


# How to use the polish well. It is told to Claude here, with the tools, and not in its instructions: the
# polish is the creator's, and Claude touches it only when the creator asks for it in so many words.
ASKED = "Polish: only when the creator asks for this change in so many words; otherwise leave it exactly as it is. "

FRAMING = (
    "Framing (`reframe`) is part of the cut, and yours to fix when the subject is out of frame: the reel is vertical 9:16, "
    "so a horizontal shot is cropped. \"auto\" follows faces; left/right/center when you can see where the subject is; "
    "\"track\" is set by the creator in the editor to follow an item they marked: keep it on shots that have it, never add it "
    "yourself. \"fit\" does not crop: the whole horizontal picture runs across the width, with the same picture enlarged and "
    "blurred above and below it. Choose it only for a wide view that a crop would ruin (a landscape, a group spread across "
    "the frame, a screen recording); a face or one subject is better cropped. A \"fit\" shot has no zoom. ")

SEGMENT_POLISH = (
    ASKED +
    "`transition` joins a shot to the next one: hard cuts (\"cut\") should be the large majority; \"fade\"/\"dissolve\" for a "
    "change of time or place, \"fadeblack\" for a strong pause, energetic ones (slide*, wipe*, zoomin, hblur) only when the "
    "tone is playful; `transition_duration` 0.2-0.5s. `zoom`: \"punch\" to emphasise a key line, \"in\" for a slow push on "
    "an emotional or reveal moment, \"out\" for an ending; `zoom_amount` 1.1-1.3 for emphasis, 1.5-3.0 to show a detail "
    "(sharp on 4K footage, soft on smaller footage); aim `zoom_x` / `zoom_y` at the subject in the contact sheets. \"keys\" "
    "is a zoom on a word or a moment, through the points in `zooms` (`t` = second of the source clip, `v` = how close): a "
    "quick move in about 0.12s before the word, the same `v` at the word's start and end, and back out about 0.2s after it. "
    "Zoom points, `levels` and zooms the creator set are theirs. `look`: one consistent look for the whole reel. "
    "`volume`: lower (e.g. 0.3) for ambient sound under speech or music. A photo that stands still looks dead: a photo "
    "gets a slow zoom \"in\" or \"out\" (1.08-1.2) unless the creator took it away.")

TEXT_POLISH = (
    ASKED +
    "Keep texts short (at most ~6 words), in the language of the brief, and do not repeat what the subtitles already say. "
    "`animation`: \"pop\" for punchy hooks, \"fade\" for calm text, \"slide\" for labels. A text normally sits where its "
    "`position` says and looks as its `style` does: leave `x`, `y`, `color`, `box` and `font` null and `size` 1, unless the "
    "creator asks or the usual place would cover a face (`x`, `y`: the middle of the text, 0,0 = top-left, 1,1 = "
    "bottom-right; keep `y` between 0.12 and 0.75). Where the creator placed or styled a text by hand, keep their values.")

LAYER_POLISH = (
    ASKED +
    "A layer is footage shown OVER the main picture while the segments underneath, and their sound, keep playing: B-roll "
    "over speech, so the creator keeps talking while the viewer sees what they talk about. 1.5-4s each, starting on the "
    "words they illustrate. `keep_audio` false unless the layer's own sound matters. Say where a new one appears with "
    "`over_clip` and `over_time` (the clip and the source second of the MAIN footage on screen then). `size` 1.0 covers "
    "the frame; a smaller `size` is a window with its middle at `x`, `y`. `kind` \"image\" shows an uploaded image (a logo), "
    "only one named in the list of uploaded images; its `end` is how many seconds it stays (`at` 0 with `end` 600 = the "
    "whole reel).")

SOUND_POLISH = (
    ASKED +
    "Sound effects and voice-over from the sound files the creator uploaded or recorded; you cannot hear them. Use only a "
    "`file` named in the list of uploaded sounds. Say where a new one starts with `over_clip` and `over_time`, as for a "
    "layer (a whoosh on the cut into a shot: that shot's clip and its in-point). `kind` \"voice\" is narration the creator "
    "recorded: the music goes quieter under it, as it does under speech.")

REEL_POLISH = (
    "`title`, `concept`, `notes`, `ig_caption` and `hashtags` are yours to keep true to the edit: rewrite `concept` only when "
    "the story changed; `ig_caption` and `hashtags` (5-10) in the brief's language, natural, not spammy. " + ASKED +
    "the rest: `captions` (subtitles), `fade_in` / `fade_out`, `cover_time`; `music_start` (the second of the song heard "
    "when the reel starts) and `music_levels` (points along the reel: `t` = second of the reel, `v` = 0-2 of the music's "
    "level; the music already goes quieter by itself under speech); `clean_voice` (noise, hiss or hum behind the voice) "
    "and `even_voice` (one clip quieter or louder than the others): you cannot hear the footage.")


def _tools() -> List[dict]:
    seg, seg_req = _properties(Segment)
    text, text_req = _properties(TextOverlay)
    layer, _ = _properties(Layer)
    sound, sound_req = _properties(Sound)
    reel, _ = _properties(EditPlan, skip=LISTS)
    after = {"type": "string", "description": "Where the segment goes: the id of the segment it comes after, \"start\" to make it the first, or \"end\""}
    same = "Only the fields you give change; every other field stays as it is. The same change is made to every id you list."
    stretch = {
        "clip_id": {"type": "string", "description": "Id of the source clip"},
        "start": {"type": "number", "description": "Start of the stretch, seconds of the source clip"},
        "end": {"type": "number", "description": "End of the stretch, seconds of the source clip"},
    }
    kinds = "; ".join(f"{k} = {v}" for k, v in DROP_KINDS.items())
    return [
        _tool("drop",
              "Take a stretch of the footage out of the reel, and say why: a sentence, a filler word or a false start inside a "
              "segment, a whole segment, or a shot. The cuts move to the edges of the words in it, with a little air. What is "
              "in the reel around it stays; what sat on the reel over it goes with it. Also for footage that is already out, "
              "to give it a reason. Every stretch of speech you take out goes through this tool.",
              {**stretch,
               "kind": {"type": "string", "enum": list(DROP_KINDS), "description": "Why it goes: " + kinds},
               "reason": {"type": "string", "description": "Why, in a few words, in the creator's language"},
               "uncertain": {"type": "boolean", "description": "True when it could have belonged in the reel: the creator should look at it"}},
              ["clip_id", "start", "end", "kind", "reason", "uncertain"]),
        _tool("bring_back",
              "Put dropped stretches back into the reel (their ids are in the list of what is dropped). Without `after`, each "
              "goes where it was in the footage, next to what is around it; a stretch that goes on right where a segment ends "
              "lengthens that segment. A long shot without speech comes back with about 3 seconds of its middle.",
              {"ids": {"type": "array", "items": {"type": "string"}, "description": "Ids of dropped stretches, e.g. [\"d2\"]"},
               "after": {**after, "description": after["description"] + ". Leave it out to put it where it was in the footage"},
               "role": seg["role"], "part": seg["part"],
               "reason": {"type": "string", "description": "Why it is back: a few words, in the creator's language"}},
              ["ids"]),
        _tool("choose_take",
              "Put another take of a line said more than once into the reel, in place of the take that is there now. The take "
              "that leaves is marked as a repeat.",
              {"id": {"type": "string", "description": "Id of the line said more than once, e.g. \"g1\""},
               "take": {"type": "integer", "description": "The number of the take, as listed (from 1)"},
               "reason": {"type": "string", "description": "Why this take, in a few words, in the creator's language"}},
              ["id", "take", "reason"]),
        _tool("edit_segments",
              "Change segments that are in the edit: trim (`start`, `end`), framing, and when asked the rest. " + same +
              " A cut you set on a segment whose sound is kept is moved out of the middle of a word for you. "
              "What sits on the reel over a segment follows its picture when the segment gets shorter or longer. "
              "To take a stretch out of the reel, use `drop`. " + FRAMING + SEGMENT_POLISH,
              {"ids": _ids("segments", "s2"), **{k: v for k, v in seg.items() if k != "clip_id"}}, ["ids"]),
        _tool("add_segment",
              "Put a new segment into the reel: a stretch of a source clip. Everything after it moves later by itself. "
              "The answer gives its id. A stretch that is in the list of what is dropped comes back with `bring_back`. " + FRAMING,
              {**seg, "after": after}, seg_req + ["after"]),
        _tool("split_segment",
              "Cut one segment in two at a second of its source clip, with nothing taken out. The first half keeps the id, the "
              "second gets a new one; level and zoom points go to the half they are in. To take a stretch out of the middle "
              "of a segment (a filler word, a pause), use `drop` instead.",
              {"id": {"type": "string", "description": "Id of the segment"},
               "at": {"type": "number", "description": "Second of the source clip where the cut goes, inside the segment"}}, ["id", "at"]),
        _tool("move_segment", "Move one segment to another place in the order. What sits on the reel over it moves with it.",
              {"id": {"type": "string", "description": "Id of the segment"}, "after": after}, ["id", "after"]),
        _tool("add_text",
              "Put a new on-screen text on the reel. `start` and `end` are seconds of the reel as it is now. The answer gives its id. " + TEXT_POLISH,
              text, text_req),
        _tool("edit_texts",
              "Change on-screen texts that are in the edit: wording, time on the reel, place, look. " + same +
              " Setting `position` puts a text that was placed by hand back in that fixed place. " + TEXT_POLISH,
              {"ids": _ids("texts", "t1"), **text}, ["ids"]),
        _tool("add_layer",
              "Put footage or an uploaded image over the main picture (B-roll over speech, a window, a logo). Say when it "
              "appears with `over_clip` and `over_time`, or with `at`. The answer gives its id. " + LAYER_POLISH,
              layer, []),
        _tool("edit_layers", "Change layers that are in the edit. " + same + " To move one, give `over_clip` with `over_time`, or `at`. " + LAYER_POLISH,
              {"ids": _ids("layers", "l1"), **{k: v for k, v in layer.items() if k != "kind"}}, ["ids"]),
        _tool("add_sound",
              "Put an uploaded sound on the reel: an effect or a voice-over. Say when it starts with `over_clip` and "
              "`over_time`, or with `at`. The answer gives its id. " + SOUND_POLISH,
              sound, sound_req),
        _tool("edit_sounds", "Change sounds that are in the edit. " + same + " To move one, give `over_clip` with `over_time`, or `at`. " + SOUND_POLISH,
              {"ids": _ids("sounds", "a1"), **sound}, ["ids"]),
        _tool("edit_reel",
              "Change what belongs to the reel as a whole: title, concept, notes, the post's caption and hashtags, and when asked "
              "subtitles on or off, the cover frame, fades at the start and the end, the music's start and level points, the "
              "voice clean-up. Only the fields you give change. " + REEL_POLISH,
              reel, []),
        _tool("remove",
              "Take texts, layers or sounds out of the edit, or a segment that shows the same footage as another one that stays "
              "(a piece shown twice). (Any other segment goes with `drop`, which says why.)",
              {"ids": {"type": "array", "items": {"type": "string"},
                       "description": "Ids of what to remove, e.g. [\"t1\", \"l2\"]"}}, ["ids"]),
    ]


TOOLS = _tools()
