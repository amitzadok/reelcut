"""What one reel teaches about the creator's decisions: the corrections they made to Claude's edit.

Claude's own edit (after its own review, `Project.baseline_version`) is compared with the reel as
the creator left it, word by word (and scene by scene where nothing is said). What came back into
the reel, what went out of it, which take of a line replaced Claude's, the opening, the length and
the order: that is the evidence of taste. Changes made in the chat or in the polish tab count too,
since the comparison is of the edits themselves, not of the clicks.

Each click on the decisions page that changes one of Claude's decisions is also written down in
the project (`corrections` in project.json), with what Claude had decided, so that the creator can
be asked why. The reason they give is the most precise evidence there is; it is matched to the
stretches the comparison finds. A record whose change was undone later matches nothing, and is not
evidence of anything.
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .decisions import TINY, said, scenes, settle, shown, spoken
from .plan import EditPlan, TakeGroup

MAX_STRETCHES = 30    # per reel and direction: enough to see a pattern, short enough to send for many reels
MAX_OUTLINE = 20      # segments of an outline
SAID_MAX = 160        # characters of what was said, per stretch
WHY_MAX = 200


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _short(text: str, n: int = SAID_MAX) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def group_key(g: TakeGroup) -> str:
    """A line said more than once is known by where its first take is: its place in the list can change."""
    t = g.takes[0]
    return f"{t.clip_id}@{t.start:.2f}"


# ----------------------------------------------------------------------------- the record of clicks
def record(meta: dict, entry: dict) -> dict:
    """Write down a click that changed one of Claude's decisions. -> the entry, with its id."""
    entry = {"id": uuid.uuid4().hex[:8], "why": "", "at": time.time(), **entry}
    meta.setdefault("corrections", []).append(entry)
    return entry


def mine(meta: dict, op: str, cid: str, a: float, b: float) -> List[dict]:
    """The creator's own earlier clicks of kind `op` on about the same stretch as seconds a-b of clip `cid`
    (a click on much more, or much less, is a decision of its own)."""
    out = []
    for e in meta.get("corrections") or []:
        if e.get("op") != op or e.get("clip_id") != cid:
            continue
        ov = _overlap(a, b, e["start"], e["end"])
        if ov > 0 and ov >= 0.5 * max(b - a, e["end"] - e["start"]):
            out.append(e)
    return out


def forget(meta: dict, entries: List[dict]) -> None:
    ids = {e["id"] for e in entries}
    meta["corrections"] = [e for e in meta.get("corrections") or [] if e.get("id") not in ids]


def take_record(meta: dict, key: str) -> Optional[dict]:
    return next((e for e in meta.get("corrections") or [] if e.get("op") == "take" and e.get("group") == key), None)


# ----------------------------------------------------------------------------- comparing two edits
def _units(clip: dict) -> List[Tuple[float, float, str]]:
    """The pieces of a clip a change is measured in: its words, or its scenes when nothing is said."""
    ws = spoken(clip)
    if ws:
        return [(w["start"], w["end"], str(w["word"])) for w in ws]
    return [(a, b, "") for a, b in scenes(clip)]


def _in(spans: List[Tuple[float, float]], a: float, b: float, word: bool) -> bool:
    if word:
        m = (a + b) / 2
        return any(x - 1e-6 <= m <= y + 1e-6 for x, y in spans)
    # a scene is in when a good part of it is shown (a scene brought back comes with ~3s of its middle)
    return sum(_overlap(a, b, x, y) for x, y in spans) >= min(0.5, (b - a) / 2)


def _segment_at(plan: EditPlan, cid: str, t: float):
    return next((s for s in plan.segments if s.clip_id == cid and s.start - 1e-6 <= t <= s.end + 1e-6), None)


def _dropped_at(plan: EditPlan, cid: str, t: float):
    return next((d for d in plan.dropped if d.clip_id == cid and d.start - 1e-6 <= t <= d.end + 1e-6), None)


def _said_in(plan: EditPlan, index: dict, k: int, n: int = 60) -> str:
    s = plan.segments[k]
    clip = index["clips"].get(s.clip_id) or {}
    return _short(said(clip, s.start, s.end), n) if s.keep_audio else ""


def outline(plan: EditPlan, index: dict) -> List[dict]:
    """The reel in short: each segment's part and what is said in it."""
    out = []
    for k, s in enumerate(plan.segments[:MAX_OUTLINE]):
        out.append({"part": s.part or s.role, "seconds": round(s.out_duration(), 1),
                    "says": _said_in(plan, index, k) or "(a shot without speech)"})
    if len(plan.segments) > MAX_OUTLINE:
        out.append({"part": "…", "seconds": round(sum(s.out_duration() for s in plan.segments[MAX_OUTLINE:]), 1),
                    "says": f"{len(plan.segments) - MAX_OUTLINE} more segments"})
    return out


def _order(plan: EditPlan) -> List[Tuple[str, int]]:
    """The order of what is in the reel, as (clip, second): to see whether the creator moved things around."""
    return [(s.clip_id, int(s.start)) for s in plan.segments]


def corrections(base: EditPlan, final: EditPlan, index: dict, records: List[dict]) -> dict:
    """What the creator changed in Claude's edit, with what Claude had decided and the creator's reason.

    {"brought_back": [...], "taken_out": [...], "takes": [...]}: a stretch is what was said (or a shot),
    where (file and second), Claude's decision about it, and `why` when the creator gave a reason."""
    clips = index["clips"]
    takes, skip = [], []
    by_key = {group_key(g): g for g in base.takes}
    for g in final.takes:
        bg = by_key.get(group_key(g))
        if bg is None or bg.chosen == g.chosen or len(bg.takes) != len(g.takes):
            continue
        rec = next((e for e in records if e.get("op") == "take" and e.get("group") == group_key(g)), None)
        takes.append({"line": _short(g.line, 100), "takes": len(g.takes), "claude_chose": bg.chosen + 1,
                      "claude_reason": bg.reason, "creator_chose": g.chosen + 1,
                      **({"why": rec["why"]} if rec and rec.get("why") else {})})
        skip += [(t.clip_id, t.start, t.end) for t in g.takes]

    found: Dict[str, List[dict]] = {"in": [], "out": []}
    for cid, clip in clips.items():
        units = _units(clip)
        if not units:
            continue
        word = bool(units[0][2])
        bspans, fspans = shown(base, cid), shown(final, cid)
        run: Optional[dict] = None

        def close():
            nonlocal run
            if run is not None and run["end"] - run["start"] >= TINY:
                found[run["op"]].append(run)
            run = None

        for a, b, w in units:
            if any(c == cid and x - 1e-6 <= (a + b) / 2 <= y + 1e-6 for c, x, y in skip):
                close()
                continue
            ib, inf = _in(bspans, a, b, word), _in(fspans, a, b, word)
            op = None if ib == inf else ("in" if inf else "out")
            if run is not None and (op != run["op"] or not word):
                close()
            if op is None:
                continue
            if run is None:
                run = {"op": op, "clip_id": cid, "start": a, "end": b, "words": []}
            run["end"] = b
            if w:
                run["words"].append(w)
        close()

    def describe(r: dict) -> dict:
        cid, a, b = r["clip_id"], r["start"], r["end"]
        clip, m = clips[cid], (a + b) / 2
        item = {"file": Path(clip.get("photo") or clip.get("path") or cid).name, "at_s": round(a, 1),
                "says": _short(" ".join(r["words"])) if r["words"] else f"(a shot without speech, {b - a:.1f}s)"}
        if r["op"] == "in":
            d = _dropped_at(base, cid, m)
            if d is not None and d.by != "creator":
                item["claude"] = ({"left_it_out_because": d.kind, "reason": d.reason} if d.kind
                                  else {"did_not_decide": True})
                if d.uncertain:
                    item["claude"]["marked_unsure"] = True
        else:
            s = _segment_at(base, cid, m)
            if s is not None:
                item["claude"] = {"put_it_in_as": s.part or s.role, "reason": s.reason}
        why = [e["why"] for e in records if e.get("op") == r["op"] and e.get("clip_id") == cid and e.get("why")
               and _overlap(a, b, e["start"], e["end"]) > 0]
        if why:
            item["why"] = "; ".join(dict.fromkeys(why))
        return item

    return {
        "brought_back": [describe(r) for r in found["in"][:MAX_STRETCHES]],
        "taken_out": [describe(r) for r in found["out"][:MAX_STRETCHES]],
        "takes": takes,
        **({"more_not_listed": len(found["in"]) + len(found["out"]) - 2 * MAX_STRETCHES}
           if len(found["in"]) > MAX_STRETCHES or len(found["out"]) > MAX_STRETCHES else {}),
    }


def reel(project, ident: str) -> Optional[dict]:
    """Everything one reel teaches about the creator's decisions, under the id `ident`; None without an edit."""
    final, base_path = project.plan(), project.baseline_version()
    if final is None or base_path is None or not project.analyzed:
        return None
    meta, index = project.meta(), project.index()
    base = settle(EditPlan.load(base_path), index)   # an edit from before there were decisions shows them too
    vt = meta.get("video_type") or None
    moved = [x for x in _order(base) if x in set(_order(final))] != [x for x in _order(final) if x in set(_order(base))]
    out = {
        "id": ident,
        "idea": _short(meta.get("brief", ""), 300),
        "video_type": vt["name"] if isinstance(vt, dict) and vt.get("name") else None,
        "target_length_s": meta.get("target_len"),
        "length_s": {"claude": round(base.duration(), 1), "creator": round(final.duration(), 1)},
        "segments": {"claude": len(base.segments), "creator": len(final.segments)},
        "opening": {"claude": _said_in(base, index, 0, 120) or "(a shot without speech)",
                    "creator": _said_in(final, index, 0, 120) or "(a shot without speech)"},
        "order_changed": moved,
        "creator_outline": outline(final, index),
        **({"claude_outline": outline(base, index)} if moved else {}),
        **corrections(base, final, index, meta.get("corrections") or []),
        "chat_requests": [_short(m["text"], 300) for m in project.chat() if m.get("role") == "user"][-15:],
    }
    return out
