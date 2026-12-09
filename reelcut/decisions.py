"""What was decided about every moment of the raw footage.

Everything the creator said is either in the reel (inside a segment) or in the plan's `dropped`
list, with the kind of reason and the reason itself, and the same goes for every scene of the
footage without speech. Claude is asked to account for all of it, but nothing rests on that:
`settle` makes sure of it in code, after every answer of Claude's and every change the creator
makes. Speech that nobody decided about becomes "not sure", so nothing is ever cut silently.

The pieces of the footage:
- a clip with speech: its words, and the pauses between them that are long enough to notice;
- a clip without speech (B-roll, a photo): its scenes, cut where the picture changes.

`pieces` is what the decisions page shows: the whole footage in the order it was filmed, in
pieces of one decision each, and the lines that were said more than once, together.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .plan import Dropped, EditPlan, Segment, Take, TakeGroup

SILENCE_MIN = 0.6     # a pause at least this long between words is a piece of the footage of its own
TINY = 0.05           # a stretch shorter than this is nothing
MIN_PIECE = 0.15      # what is left of a segment after a stretch is taken out of it: shorter is not kept
AIR_IN, AIR_OUT = 0.05, 0.08   # the air left before and after a word at a cut (as edits.snap_cuts leaves)
VISUAL_MAX = 3.0      # a scene without speech that is brought back comes in with at most this much of it
RANK = {"creator": 0, "claude": 1}   # when two decisions cover the same moment, the creator's wins

Span = Tuple[float, float]


# ----------------------------------------------------------------------------- the footage
def spoken(clip: dict) -> List[dict]:
    """The words of a clip, in order. A word emptied in the editor (a transcription mistake) is not one."""
    return [w for s in clip.get("transcript", []) for w in s["words"] if str(w.get("word", "")).strip()]


def scenes(clip: dict) -> List[Span]:
    """The scenes of a clip: from one change of the picture to the next. A photo is one scene."""
    dur = clip["duration"]
    cuts = sorted(t for t in clip.get("scene_cuts", []) if 0.1 < t < dur - 0.1) if not clip.get("photo") else []
    edges = [0.0] + cuts + [dur]
    return [(a, b) for a, b in zip(edges, edges[1:]) if b - a >= 0.1]


def _mid(w: dict) -> float:
    return (w["start"] + w["end"]) / 2


def _inside(t: float, spans: List[Span]) -> bool:
    return any(a - 1e-6 <= t <= b + 1e-6 for a, b in spans)


def _overlap(a: Span, spans: List[Span]) -> float:
    return sum(max(0.0, min(a[1], b) - max(a[0], x)) for x, b in spans)


def subtract(span: Span, cuts: List[Span]) -> List[Span]:
    """What is left of `span` once every one of `cuts` is taken out of it."""
    left = [span]
    for c0, c1 in cuts:
        nxt = []
        for a, b in left:
            if c1 <= a or c0 >= b:
                nxt.append((a, b))
                continue
            if c0 > a:
                nxt.append((a, c0))
            if c1 < b:
                nxt.append((c1, b))
        left = nxt
    return [(a, b) for a, b in left if b - a >= TINY]


def shown(plan: EditPlan, cid: str, layers: bool = False) -> List[Span]:
    """The stretches of clip `cid` that the reel shows: its segments (and, with `layers`, what is over the picture)."""
    spans = [(s.start, s.end) for s in plan.segments if s.clip_id == cid]
    if layers:
        spans += [(x.start, x.end) for x in plan.layers if x.kind == "clip" and x.clip_id == cid]
    return spans


def said(clip: dict, a: float, b: float) -> str:
    """What is said between seconds a and b of a clip."""
    return " ".join(w["word"] for w in spoken(clip) if a - 1e-6 <= _mid(w) <= b + 1e-6)


def word_range(clip: dict, a: float, b: float) -> Span:
    """The stretch from `a` to `b`, moved to the edges of the words in it: a word is in it when its
    middle is, and it gets a little air on each side, but never into the word next to it.
    Unchanged when no word is in it (a pause, a clip without speech)."""
    ws = spoken(clip)
    idx = [k for k, w in enumerate(ws) if a - 1e-6 <= _mid(w) <= b + 1e-6]
    if not idx:
        return a, b
    first, last = ws[idx[0]], ws[idx[-1]]
    prev = ws[idx[0] - 1] if idx[0] > 0 else None
    nxt = ws[idx[-1] + 1] if idx[-1] + 1 < len(ws) else None
    lo = max(first["start"] - AIR_IN, (prev["end"] + first["start"]) / 2 if prev else 0.0)
    hi = min(last["end"] + AIR_OUT, (last["end"] + nxt["start"]) / 2 if nxt else clip["duration"])
    # a stretch given by hand may reach further, into a pause next to the words: it keeps that much
    lo = min(lo, max(a, prev["end"] + AIR_OUT if prev else 0.0))
    hi = max(hi, min(b, nxt["start"] - AIR_IN if nxt else clip["duration"]))
    return round(lo, 3), round(hi, 3)


def pause_range(clip: dict, a: float, b: float) -> Span:
    """A pause from `a` to `b`, less the air the words on either side keep at a cut (as word_range leaves
    it): a pause taken out does not clip the start or the end of a word."""
    ws = spoken(clip)
    prev = [w for w in ws if _mid(w) < a]
    nxt = [w for w in ws if _mid(w) > b]
    lo = max(a, prev[-1]["end"] + AIR_OUT) if prev else a
    hi = min(b, nxt[0]["start"] - AIR_IN) if nxt else b
    return (round(lo, 3), round(hi, 3)) if hi - lo >= TINY else (a, b)


# ----------------------------------------------------------------------------- changing the reel
def role_at(plan: Optional[EditPlan], cid: str, t: float) -> Tuple[Optional[str], Optional[str]]:
    """(role, part of the video type) of the segment that shows second t of clip `cid`; (None, None) without one."""
    if plan is None:
        return None, None
    s = next((s for s in plan.segments if s.clip_id == cid and s.start - 1e-6 <= t <= s.end + 1e-6), None)
    return (s.role, s.part) if s is not None else (None, None)


def cut_span(plan: EditPlan, cid: str, a: float, b: float) -> Span:
    """What cut_out(a, b) takes out of the reel: a-b, and the sliver of a segment too short to stay that it
    leaves on either side (so that what was taken out comes back whole)."""
    for s in plan.segments:
        if s.clip_id == cid and s.end > a + 1e-6 and s.start < b - 1e-6:
            if 0 < a - s.start < MIN_PIECE:
                a = s.start
            if 0 < s.end - b < MIN_PIECE:
                b = s.end
    return a, b


def cut_out(plan: EditPlan, cid: str, a: float, b: float) -> Optional[int]:
    """Take seconds a-b of clip `cid` out of every segment that shows them: a segment is trimmed,
    cut in two around them, or goes. Returns where in the reel the stretch was (the place a
    segment put there would take), or None when no segment showed it."""
    out: List[Segment] = []
    at: Optional[int] = None
    for s in plan.segments:
        if s.clip_id != cid or s.end <= a + 1e-6 or s.start >= b - 1e-6:
            out.append(s)
            continue
        left, right = a - s.start >= MIN_PIECE, s.end - b >= MIN_PIECE
        if left and right:
            rest = s.model_copy(deep=True)
            s.end, rest.start = round(a, 3), round(b, 3)
            s.transition = "cut"   # the two pieces are a jump cut; a transition stays after the second
            out.append(s)
            at = len(out) if at is None else at
            out.append(rest)
            pieces = [s, rest]
        elif left:
            s.end = round(a, 3)
            out.append(s)
            at = len(out) if at is None else at
            pieces = [s]
        elif right:
            s.start = round(b, 3)
            at = len(out) if at is None else at
            out.append(s)
            pieces = [s]
        else:
            at = len(out) if at is None else at
            pieces = []
        for x in pieces:   # level and zoom points go with the piece they are in
            x.tidy_levels()
            x.tidy_zoom()
    plan.segments[:] = out
    return at


def carve(items: List[Dropped], cid: str, a: float, b: float) -> None:
    """Take seconds a-b of clip `cid` out of the dropped stretches: a newer decision about them is coming."""
    out: List[Dropped] = []
    for d in items:
        if d.clip_id != cid or d.end <= a or d.start >= b:
            out.append(d)
            continue
        for k, (x, y) in enumerate(subtract((d.start, d.end), [(a, b)])):
            piece = d if k == 0 else d.model_copy()
            piece.start, piece.end = round(x, 3), round(y, 3)
            out.append(piece)
    items[:] = out


def _order(index: dict, cid: str, t: float) -> Tuple[int, float]:
    return list(index["clips"]).index(cid), t


def source_place(plan: EditPlan, index: dict, cid: str, a: float, b: float) -> int:
    """Where in the reel a stretch of the footage goes back: after the segment that comes right
    before it in the footage (an opening taken from later on is not counted), else before the one
    that comes right after it, else at the end."""
    key = _order(index, cid, a)
    segs = [(k, s) for k, s in enumerate(plan.segments) if s.clip_id in index["clips"]]
    for pool in ([x for x in segs if x[1].role != "hook"], segs):
        before = [(k, s) for k, s in pool if _order(index, s.clip_id, s.end) <= (key[0], key[1] + 0.01)]
        if before:
            return max(before, key=lambda x: _order(index, x[1].clip_id, x[1].end))[0] + 1
        after = [(k, s) for k, s in pool if _order(index, s.clip_id, s.start) >= (key[0], b - 0.01)]
        if after:
            return min(after, key=lambda x: _order(index, x[1].clip_id, x[1].start))[0]
    return len(plan.segments)


def _joinable(a: Segment, b: Segment) -> bool:
    """Can two pieces of the same clip that touch be one again: the same framing, look, sound and zoom."""
    return (a.clip_id == b.clip_id and a.speed == b.speed == 1.0 and abs(a.end - b.start) <= MIN_PIECE
            and (a.reframe, a.look, a.keep_audio, a.volume, a.zoom, a.zoom_amount, a.zoom_x, a.zoom_y)
            == (b.reframe, b.look, b.keep_audio, b.volume, b.zoom, b.zoom_amount, b.zoom_x, b.zoom_y))


def _lengthen(plan: EditPlan, seg: Segment, a: float, b: float, joined: Optional[dict] = None) -> Segment:
    """`seg` takes in seconds a-b of its clip, next to it; and when it then touches the piece that plays
    after it in the reel (a stretch taken out of the middle came back), the two are one piece again."""
    seg.start, seg.end = round(min(seg.start, a), 3), round(max(seg.end, b), 3)
    k = next(i for i, s in enumerate(plan.segments) if s is seg)
    after = plan.segments[k + 1] if k + 1 < len(plan.segments) else None
    if after is not None and _joinable(seg, after):
        seg.end = after.end
        seg.transition, seg.transition_duration = after.transition, after.transition_duration
        seg.levels = sorted(seg.levels + after.levels, key=lambda p: p.t)
        seg.zooms = sorted(seg.zooms + after.zooms, key=lambda p: p.t)
        del plan.segments[k + 1]
        if joined is not None:
            joined[id(after)] = seg
    before = plan.segments[k - 1] if k > 0 else None
    if before is not None and _joinable(before, seg):
        before.end = seg.end
        before.transition, before.transition_duration = seg.transition, seg.transition_duration
        before.levels = sorted(before.levels + seg.levels, key=lambda p: p.t)
        before.zooms = sorted(before.zooms + seg.zooms, key=lambda p: p.t)
        del plan.segments[k]
        if joined is not None:
            joined[id(seg)] = before
        seg = before
    seg.tidy_levels()
    seg.tidy_zoom()
    return seg


def put_back(plan: EditPlan, index: dict, cid: str, a: float, b: float, at: Optional[int] = None,
             role: Optional[str] = None, reason: str = "", like: Optional[Segment] = None,
             joined: Optional[dict] = None, part: Optional[str] = None) -> Segment:
    """Put seconds a-b of clip `cid` into the reel: at place `at`, or else where it was in the footage (an
    opening, `role` "hook", at the start). A stretch that goes on right where a segment ends (or begins)
    lengthens that segment. A long stretch without speech comes in with its middle part only. `part`: the part
    of the video type it serves. Returns the segment that shows it."""
    clip = index["clips"][cid]
    if not said(clip, a, b) and b - a > VISUAL_MAX + 1.0:
        mid = (a + b) / 2
        a, b = round(mid - VISUAL_MAX / 2, 3), round(mid + VISUAL_MAX / 2, 3)
    # a stretch that continues a piece of the reel, or leads into one, makes it longer; when it comes back with a
    # part of its own (the one it had), only a piece with that part
    same = lambda s: (s.clip_id == cid and s.speed == 1.0 and (role is None or s.role == role)
                      and (part is None or s.part == part))
    if at is None:
        for s in plan.segments:
            if same(s) and abs(s.end - a) <= MIN_PIECE:
                return _lengthen(plan, s, a, b, joined)
        for s in plan.segments:
            if same(s) and abs(s.start - b) <= MIN_PIECE:
                return _lengthen(plan, s, a, b, joined)
        pos = 0 if role == "hook" else source_place(plan, index, cid, a, b)   # an opening goes back to the start
    else:
        pos = max(0, min(at, len(plan.segments)))
        for s in plan.segments[max(0, pos - 1):pos + 1]:
            if same(s) and (abs(s.end - a) <= MIN_PIECE or abs(s.start - b) <= MIN_PIECE):
                return _lengthen(plan, s, a, b, joined)
    prev = plan.segments[pos - 1] if pos > 0 else None
    nxt = plan.segments[pos] if pos < len(plan.segments) else None
    talk = bool(spoken(clip))   # a pause of a talking clip keeps its sound too
    model = like or prev or nxt
    seg = Segment(clip_id=cid, start=round(a, 3), end=round(b, 3),
                  role=role or ("beat" if said(clip, a, b) else "broll"), part=part,
                  reframe=model.reframe if model is not None and model.clip_id == cid and model.reframe != "fit" else "auto",
                  keep_audio=(talk or bool(like and like.keep_audio)) and clip.get("has_audio", True), speed=1.0, reason=reason,
                  look=model.look if model is not None else "none")
    if clip.get("photo"):
        seg.keep_audio = False
    plan.segments.insert(pos, seg)
    return seg


# ----------------------------------------------------------------------------- the guard
def take_in_reel(plan: EditPlan, clip: dict, t: Take) -> bool:
    """Is this take in the reel: most of its words (or of its length, without words) inside a segment."""
    spans = shown(plan, t.clip_id)
    ws = [w for w in spoken(clip) if t.start - 1e-6 <= _mid(w) <= t.end + 1e-6]
    if ws:
        return sum(1 for w in ws if _inside(_mid(w), spans)) * 2 >= len(ws)
    return _overlap((t.start, t.end), spans) * 2 >= t.end - t.start


def _tidy_takes(plan: EditPlan, clips: dict, who: Optional[str]) -> List[TakeGroup]:
    groups = []
    for g in plan.takes:
        takes = []
        for t in g.takes:
            c = clips.get(t.clip_id)
            if c is None:
                continue
            t.start, t.end = max(0.0, t.start), min(t.end, c["duration"])
            if t.end - t.start >= TINY:
                takes.append(t)
        if len(takes) < 2:
            continue
        chosen = g.takes[g.chosen] if 0 <= g.chosen < len(g.takes) else None
        g.takes = takes
        g.chosen = next((k for k, t in enumerate(takes) if t is chosen), 0)
        inside = [take_in_reel(plan, clips[t.clip_id], t) for t in takes]
        if not inside[g.chosen] and any(inside):   # another take went into the reel: that is the chosen one now
            g.chosen = inside.index(True)
            g.reason = ""
            if who == "creator":
                g.by = "creator"
        groups.append(g)
    return groups


def settle(plan: EditPlan, index: dict, before: Optional[EditPlan] = None, who: Optional[str] = None) -> EditPlan:
    """Make the decisions whole, in place (and return the plan):
    - what is in the reel is not also out of it: a dropped stretch loses what a segment shows;
    - two decisions about the same moment: the creator's wins, then the one that came later in the list;
    - a line said more than once has one chosen take, the one in the reel, and the other takes are
      "repeat" when nobody said otherwise;
    - speech and scenes nobody decided about are "not sure"; long pauses nobody decided about are "silence".

    `before` and `who`: a change someone made by hand (who="creator"): what was in the reel in `before`
    and is not now was taken out by them, and says so."""
    clips = index["clips"]
    order = list(clips)
    known = {(d.clip_id, round(d.start, 2), round(d.end, 2), d.kind, d.uncertain): d for d in plan.dropped if d.by == "auto"}

    # 1. the decisions someone made, in range
    items: List[Dropped] = []
    for d in plan.dropped:
        c = clips.get(d.clip_id)
        if c is None or d.by == "auto":
            continue
        d.start, d.end = round(max(0.0, d.start), 3), round(min(d.end, c["duration"]), 3)
        if d.end - d.start >= TINY:
            items.append(d)
    groups = _tidy_takes(plan, clips, who)

    # 2. what is in the reel wins, then the creator, then the later decision
    kept: List[Dropped] = []
    taken: Dict[str, List[Span]] = {}
    for d in sorted(reversed(items), key=lambda d: RANK.get(d.by, 1)):
        c = clips[d.clip_id]
        cuts = shown(plan, d.clip_id, layers=not spoken(c)) + taken.get(d.clip_id, [])
        for k, (a, b) in enumerate(subtract((d.start, d.end), cuts)):
            piece = d if k == 0 else d.model_copy()
            piece.start, piece.end = round(a, 3), round(b, 3)
            kept.append(piece)
            taken.setdefault(d.clip_id, []).append((a, b))

    def add(cid: str, a: float, b: float, kind: Optional[str], uncertain: bool, by: str,
            was_in: Tuple[Optional[str], Optional[str]] = (None, None)) -> None:
        for x, y in subtract((a, b), shown(plan, cid) + taken.get(cid, [])):
            k = (cid, round(x, 2), round(y, 2), kind, uncertain)
            d = known.get(k) if by == "auto" else None
            if d is None:
                by_hand = by == "creator"   # what the creator took out of the reel remembers its place there
                d = Dropped(clip_id=cid, start=round(x, 3), end=round(y, 3), kind=kind, reason="", uncertain=uncertain, by=by,
                            role=was_in[0] if by_hand else None, part=was_in[1] if by_hand else None)
            kept.append(d)
            taken.setdefault(cid, []).append((x, y))

    # 3. the moments nobody decided about
    for cid, c in clips.items():
        ws = spoken(c)
        spans = shown(plan, cid)
        was = shown(before, cid, layers=not ws) if before is not None and who else []
        if ws:
            other = [t for g in groups for k, t in enumerate(g.takes) if k != g.chosen and t.clip_id == cid]
            label = []
            for w in ws:
                m = _mid(w)
                if _inside(m, spans) or _inside(m, taken.get(cid, [])):
                    label.append(None)
                elif _inside(m, was):
                    label.append(("creator", None, False, role_at(before, cid, m)))
                elif any(t.start - 1e-6 <= m <= t.end + 1e-6 for t in other):
                    label.append(("auto", "repeat", False, (None, None)))
                else:
                    label.append(("auto", None, True, (None, None)))
            k = 0
            while k < len(ws):
                if label[k] is None:
                    k += 1
                    continue
                j = k
                while j + 1 < len(ws) and label[j + 1] == label[k]:
                    j += 1
                by, kind, unsure, was_in = label[k]
                a, b = word_range(c, ws[k]["start"], ws[j]["end"])
                add(cid, a, b, kind, unsure, who if by == "creator" else "auto", was_in)
                k = j + 1
            # pauses: before the first word, between words, after the last
            edges = [0.0] + [x for w in ws for x in (w["start"], w["end"])] + [c["duration"]]
            for a, b in zip(edges[::2], edges[1::2]):
                if b - a < SILENCE_MIN:
                    continue
                for x, y in subtract((a, b), shown(plan, cid) + taken.get(cid, [])):
                    if y - x < SILENCE_MIN:
                        continue
                    mine = _overlap((x, y), was) * 2 >= y - x
                    add(cid, x, y, "silence", False, who if mine else "auto", role_at(before, cid, (x + y) / 2) if mine else (None, None))
        else:
            seen = shown(plan, cid, layers=True)
            for a, b in scenes(c):
                if _overlap((a, b), seen + taken.get(cid, [])) >= min(0.3, 0.5 * (b - a)):
                    continue
                mine = _overlap((a, b), was) >= min(0.3, 0.5 * (b - a))
                s = next((s for s in before.segments if s.clip_id == cid and s.end > a and s.start < b), None) if mine else None
                add(cid, a, b, None, not mine, who if mine else "auto", (s.role, s.part) if s is not None else (None, None))

    kept.sort(key=lambda d: (order.index(d.clip_id), d.start))
    plan.dropped = kept
    plan.takes = groups
    return plan


# ----------------------------------------------------------------------------- the decisions page
def _every_segment_listed(plan: EditPlan, clip: dict, cid: str, items: List[dict], piece) -> None:
    """Whatever plays in the reel has a row on the page, where the creator can find it and take it out. The
    rows above cover the usual cases; a piece that none of them shows (two pieces from one scene, a piece of
    a talking clip with no words and too short to be a pause) gets a row of its own, in the order filmed."""
    listed = {it["seg"] for it in items if it["type"] == "piece" and it.get("seg") is not None}
    for g in (plan.takes[it["group"]] for it in items if it["type"] == "takes"):
        for t in g.takes:
            if t.clip_id == cid:
                m = (t.start + t.end) / 2
                listed |= {k for k, s in enumerate(plan.segments) if s.clip_id == cid and s.start - 1e-6 <= m <= s.end + 1e-6}
    ws = spoken(clip)

    def start_of(it: dict) -> float:
        if it["type"] == "piece":
            return it["start"]
        return min((t.start for t in plan.takes[it["group"]].takes if t.clip_id == cid), default=0.0)

    for k, s in enumerate(plan.segments):
        if s.clip_id != cid or k in listed:
            continue
        text = said(clip, s.start, s.end)
        row = {**piece(cid, s.start, s.end, ("in", k), text, "speech" if text else "pause" if ws else "scene"), "own": not text}
        at = next((i for i, it in enumerate(items) if start_of(it) > s.start + 1e-6), len(items))
        items.insert(at, row)


def keep_out(plan: EditPlan, clip: dict, cid: str, a: float, b: float) -> bool:
    """The creator looked at a stretch Claude was not sure about (or did not decide about) and it stays out:
    the piece clicked is no longer "not sure". It stays Claude's decision, with Claude's kind and reason, so
    that bringing it back later is still a change to what Claude decided (and is asked about, and learned
    from); what nobody decided about becomes the creator's. False when nothing out of the reel there is
    "not sure"."""
    m = (a + b) / 2
    hit = [d for d in plan.dropped if d.clip_id == cid and d.uncertain and d.start - 0.01 <= m <= d.end + 0.01]
    if not hit:
        return False
    d = hit[0]
    a, b = clicked(clip, d, a, b)
    mine = d.model_copy()
    mine.start, mine.end, mine.uncertain = a, b, False
    if mine.by == "auto":
        mine.by = "creator"
    carve(plan.dropped, cid, a, b)
    plan.dropped.append(mine)
    return True


def clicked(clip: dict, d: Dropped, a: float, b: float) -> Span:
    """The piece of the stretch `d` that a click on the row a-b is about: its words, with a little air. What
    would be left of `d` on either side with no words, too short to be a pause of its own on the page, goes
    with it."""
    a, b = word_range(clip, a, b)
    a, b = max(a, d.start), min(b, d.end)
    if a - d.start < SILENCE_MIN and not said(clip, d.start, a):
        a = d.start
    if d.end - b < SILENCE_MIN and not said(clip, b, d.end):
        b = d.end
    return round(a, 3), round(b, 3)


def pieces(plan: EditPlan, index: dict) -> dict:
    """What the decisions page shows. The plan is settled first (on a copy), so an edit made before
    there were decisions shows them too.

    {"clips": [{"clip_id", "photo", "speech", "items": [...]}], "counts": {...}}, where an item is
    {"type": "piece", ...} or {"type": "takes", ...}, in the order filmed. A piece:
      status "in" (with `seg`, the place of its segment in the reel, and `role`/`part`/`reason`),
      "out" (with `drop`, the place of its decision in `dropped`, and `kind`/`reason`/`by`) or
      "unsure" (out, and someone should look at it); `text` is what is said ("" without speech)."""
    plan = settle(plan.model_copy(deep=True), index)
    clips = index["clips"]
    out_clips, counts = [], {"in": 0, "out": 0, "unsure": 0, "takes": len(plan.takes)}

    def decision(cid: str, t: float, layers: bool):
        for k, s in enumerate(plan.segments):
            if s.clip_id == cid and s.start - 1e-6 <= t <= s.end + 1e-6:
                return ("in", k)
        if layers:
            for k, x in enumerate(plan.layers):
                if x.kind == "clip" and x.clip_id == cid and x.start - 1e-6 <= t <= x.end + 1e-6:
                    return ("over", k)
        for k, d in enumerate(plan.dropped):
            if d.clip_id == cid and d.start - 1e-6 <= t <= d.end + 1e-6:
                return ("out", k)
        return None

    def piece(cid: str, a: float, b: float, key, text: str, kind: str) -> dict:
        item = {"type": "piece", "clip_id": cid, "start": round(a, 3), "end": round(b, 3), "text": text, "unit": kind}
        if key is None:
            item.update(status="unsure", kind=None, reason="", by="auto")
        elif key[0] == "in":
            s = plan.segments[key[1]]
            item.update(status="in", seg=key[1], role=s.role, part=s.part, reason=s.reason)
        elif key[0] == "over":
            item.update(status="in", layer=key[1], role="broll", reason="")
        else:
            d = plan.dropped[key[1]]
            item.update(status="unsure" if d.uncertain else "out", drop=key[1], kind=d.kind, reason=d.reason, by=d.by)
        return item

    for cid, c in clips.items():
        ws = spoken(c)
        items: List[dict] = []
        in_take = {}   # word number -> group number
        for gi, g in enumerate(plan.takes):
            for t in g.takes:
                if t.clip_id == cid:
                    for k, w in enumerate(ws):
                        if t.start - 1e-6 <= _mid(w) <= t.end + 1e-6:
                            in_take.setdefault(k, gi)
        if ws:
            lines = [(x["start"], x["end"]) for x in c.get("transcript", [])]
            run: List[dict] = []
            run_key = None
            groups_shown = set()

            def line_of(w: dict) -> int:
                m = _mid(w)
                return next((k for k, (x, y) in enumerate(lines) if x - 1e-6 <= m <= y + 1e-6), -1)

            def flush() -> None:
                if run:
                    items.append(piece(cid, run[0]["start"], run[-1]["end"], run_key[0], " ".join(w["word"] for w in run), "speech"))
                run.clear()

            def pause(x: float, y: float) -> None:
                """A pause between words, cut where a piece of the reel begins or ends inside it. A part of it is
                listed when it is a piece of the reel of its own (no words in it: it would be nowhere else on the
                page), when it is in the reel at the start or the end of a piece with words and long enough to
                notice (a pause brought back that joined the piece next to it: its row is where it is found and
                taken out again), or when it is out of the reel by a decision about the pause itself. A pause
                between the words of one stretch, in the reel or out of it, goes with those words."""
                if y - x < TINY:
                    return
                edges = sorted({x, y} | {t for s in plan.segments if s.clip_id == cid for t in (s.start, s.end) if x < t < y})
                for a, b in zip(edges, edges[1:]):
                    if b - a < TINY:
                        continue
                    key = decision(cid, (a + b) / 2, False)
                    own = False
                    if key is not None and key[0] == "in":
                        s = plan.segments[key[1]]
                        own = not said(c, s.start, s.end)
                        edge = not said(c, s.start, a) or not said(c, b, s.end)
                        if not own and (b - a < SILENCE_MIN or not edge):
                            continue
                    else:
                        if key is None or b - a < SILENCE_MIN:   # a sliver at the edge of a piece: nothing to decide
                            continue
                        d = plan.dropped[key[1]]
                        if (d.start < a - 0.01 or d.end > b + 0.01) and said(c, d.start, d.end):
                            continue
                    flush()
                    items.append({**piece(cid, a, b, key, "", "pause"), "own": own})

            pause(0.0, ws[0]["start"])
            for k, w in enumerate(ws):
                if k > 0:
                    pause(ws[k - 1]["end"], w["start"])
                if k in in_take:
                    flush()
                    if in_take[k] not in groups_shown:
                        groups_shown.add(in_take[k])
                        items.append({"type": "takes", "group": in_take[k]})
                    continue
                key = (decision(cid, _mid(w), False), line_of(w))
                if run and key != run_key:
                    flush()
                if not run:
                    run_key = key
                run.append(w)
            flush()
            pause(ws[-1]["end"], c["duration"])
        else:
            for a, b in scenes(c):
                mid = (a + b) / 2
                seen = [(s.start, s.end) for s in plan.segments if s.clip_id == cid] + \
                       [(x.start, x.end) for x in plan.layers if x.kind == "clip" and x.clip_id == cid]
                hit = [sp for sp in seen if sp[1] > a and sp[0] < b]
                t = (max(a, hit[0][0]) + min(b, hit[0][1])) / 2 if hit else mid
                items.append(piece(cid, a, b, decision(cid, t, True), "", "scene"))
        _every_segment_listed(plan, c, cid, items, piece)
        for it in items:
            if it["type"] == "piece" and (it["unit"] != "pause" or it.get("own")):   # a pause counts as a piece of its own
                counts[it["status"]] += 1
        out_clips.append({"clip_id": cid, "photo": bool(c.get("photo")), "speech": bool(ws), "items": items})

    groups = []
    for g in plan.takes:
        groups.append({"line": g.line, "chosen": g.chosen, "reason": g.reason, "by": g.by,
                       "takes": [{"clip_id": t.clip_id, "start": t.start, "end": t.end, "text": said(clips[t.clip_id], t.start, t.end),
                                  "in_reel": take_in_reel(plan, clips[t.clip_id], t)} for t in g.takes]})
    return {"clips": out_clips, "takes": groups, "counts": counts, "dropped": [d.model_dump() for d in plan.dropped]}
