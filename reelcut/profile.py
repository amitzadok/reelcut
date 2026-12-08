"""The creator's editing-style profile: memory that grows with every reel.

After a final render, Claude compares its first edit of the project with the version the
creator approved, reads the chat, and folds what it learns into a short list of style rules.
It sees the shots, and what lies on top of them: texts with their place and look, layers over
the picture, effects and voice-over, the music, each with the shot under it.
When the creator adds performance numbers (views, saves, ...), the same step looks for what
the better-performing reels have in common and turns it into suggestions.

Stored in <REELCUT_HOME>/profile.json. Rules the creator wrote or edited are never removed by
learning ("source": "user").
"""
from __future__ import annotations

import hashlib
import json
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import List, Literal, Optional

import anthropic
from pydantic import BaseModel, Field

from .plan import EditPlan, write_text_atomic

MODEL = "claude-opus-5-5"


def _path() -> Path:
    from .project import home

    return home() / "profile.json"


def load() -> dict:
    p = _path()
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"enabled": True, "summary": "", "rules": [], "insights": [], "learned": [], "updated": None, "brand": None}


def save(profile: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(p, json.dumps(profile, ensure_ascii=False, indent=2))


def prompt_text(profile: Optional[dict] = None) -> str:
    """The profile as text for the director's system prompt ('' when off or empty). A learned rule
    with little evidence behind it says so, so that one reel's effect is not put on every reel."""
    profile = profile or load()
    if not profile.get("enabled", True) or not profile.get("rules"):
        return ""
    lines = []
    if profile.get("summary"):
        lines.append(profile["summary"])
    for r in profile["rules"]:
        if r.get("source") == "user":
            note = " (the creator wrote this)"
        elif isinstance(r.get("confidence"), int) and r["confidence"] <= 2:
            note = " (seen in few reels: a weak preference)"
        else:
            note = ""
        lines.append(f"- {r['text']}{note}")
    return "\n".join(lines)


# ----------------------------------------------------------------------------- stats
def plan_stats(plan: EditPlan) -> dict:
    segs = plan.segments
    durs = [s.out_duration() for s in segs]
    return {
        "length_s": round(plan.duration(), 1),
        "shots": len(segs),
        "avg_shot_s": round(statistics.mean(durs), 2) if durs else 0,
        "first_shot_s": round(durs[0], 2) if durs else 0,
        "speech_shots": sum(1 for s in segs if s.keep_audio),
        "transitions": dict(Counter(s.transition for s in segs[:-1])),
        "zooms": dict(Counter(s.zoom for s in segs)),
        "looks": dict(Counter(s.look for s in segs)),
        "speed_changes": sum(1 for s in segs if abs((s.speed or 1) - 1) > 0.01),
        "captions": plan.captions,
        "overlays": [{"text": o.text, "style": o.style, "at": round(o.start, 1), "anim": o.animation} for o in plan.overlays],
        "hook_overlay_in_first_2s": any(o.start < 2 for o in plan.overlays),
        "fade_in": plan.fade_in,
        "fade_out": plan.fade_out,
        "texts_placed_by_hand": sum(1 for o in plan.overlays if o.free()),
        "layers": len(plan.layers),
        "sounds": len(plan.sounds),
        "music_level_points": len(plan.music_levels),
    }


def _r(t: float) -> float:
    return round(float(t), 2)


def on_top(plan: EditPlan) -> dict:
    """What lies on top of the shots, as evidence of taste: on-screen texts with their place and
    look, layers over the picture, effects and voice-over, the music's level points and the voice
    clean-up. Each item says when it is on the reel, which shot is under it and whether that shot
    speaks; a sound also says how far it starts from the nearest cut. Only values that differ
    from the default are given, so what the creator chose stands out."""
    tl = plan.timeline()
    cuts = [st for st, _ in tl]
    total = plan.duration()

    def under(t: float) -> dict:
        if not plan.segments:
            return {}
        i = max((k for k, st in enumerate(cuts) if t >= st - 1e-6), default=0)
        s = plan.segments[i]
        return {"over_shot": i + 1, "shot_role": s.role, "shot_speaks": s.keep_audio}

    texts = []
    for o in plan.overlays:
        t = {"text": o.text, "style": o.style, "animation": o.animation, "at": _r(o.start), "seconds": _r(o.end - o.start)}
        if o.free():
            t.update(placed_by_hand=True, x=_r(o.x), y=_r(o.y))
        else:
            t["position"] = o.position
        t.update({k: v for k, v in (("size", o.size), ("color", o.color), ("box", o.box), ("font", o.font))
                  if v is not None and not (k == "size" and abs(v - 1.0) < 1e-6)})
        texts.append({**t, **under(o.start)})

    layers = []
    for x in plan.layers:
        seconds = x.out_duration()
        item = {"kind": x.kind, "shows": x.image if x.kind == "image" else x.clip_id, "at": _r(x.at), "seconds": _r(seconds)}
        if x.at <= 0.05 and x.at + seconds >= total - 0.05:
            item["over_the_whole_reel"] = True
        if x.size < 0.99:
            item.update(window_size=_r(x.size), x=_r(x.x), y=_r(x.y), corner=_r(x.corner))
        else:
            item["covers_the_frame"] = True
        for k, default in (("fade", 0.0), ("speed", 1.0), ("zoom", "none"), ("look", "none"), ("reframe", "auto")):
            if getattr(x, k) != default:
                item[k] = getattr(x, k)
        if x.keep_audio:
            item["own_sound"] = _r(x.volume)
        layers.append({**item, **under(x.at)})

    sounds = []
    for x in plan.sounds:
        item = {"file": x.file, "kind": x.kind, "at": _r(x.at), "seconds": _r(x.out_duration()), "volume": _r(x.volume)}
        if x.fade:
            item["fade"] = _r(x.fade)
        if x.start:
            item["from_second_of_file"] = _r(x.start)
        if cuts:
            near = min(cuts, key=lambda c: abs(x.at - c))
            item["from_nearest_cut"] = _r(x.at - near)   # 0 = on a cut, negative = just before one
        sounds.append({**item, **under(x.at)})

    music = {"song_starts_at_second": _r(plan.music_start)} if plan.music_start else {}
    if plan.music_levels:
        music["level_points"] = [{"t": _r(q.t), "level": _r(q.v), **under(q.t)} for q in plan.music_levels]
    return {"texts": texts, "layers": layers, "sounds": sounds, "music": music,
            "voice_clean_up": {"less_background_noise": plan.clean_voice, "even_speech_level": plan.even_voice}}


def music_track(meta: dict, volume: float) -> Optional[dict]:
    """The song the creator put under the reel, and how loud (None when the reel has none)."""
    if not meta.get("music") or not meta.get("use_music", True):
        return None
    return {"song": Path(meta["music"]).name, "volume": round(volume, 2)}


# ----------------------------------------------------------------------------- learning
CATEGORIES = ("pacing", "structure", "hook", "text", "captions", "look", "transitions", "audio", "layers", "sounds",
              "music", "length", "other")


class Rule(BaseModel):
    text: str = Field(description="One concrete, actionable style rule in the creator's language")
    category: Literal[CATEGORIES] = Field(description=(
        "audio: the shots' own sound; layers: what is shown over the picture; sounds: effects and voice-over; "
        "music: the song under the reel"))
    confidence: int = Field(description="1-5: how strongly the evidence supports it")


class ProfileUpdate(BaseModel):
    summary: str = Field(description="2-3 sentences describing this creator's editing fingerprint, in their language")
    rules: List[Rule] = Field(description="The full, updated list of learned rules (max ~15), merged and de-duplicated")
    insights: List[str] = Field(description=(
        "Suggestions grounded in performance numbers, in the creator's language (empty if there is too little data). "
        "Each one names the evidence, e.g. which reels and which numbers."))


LEARN_SYSTEM = """You maintain a short "editing fingerprint" for a short-form video creator.
You get their current profile, then evidence from one project: the first edit the AI editor proposed,
the version the creator finally approved, the stats of both, and the chat in which they asked for changes.
What the creator changed and asked for is the strongest evidence of taste; what they kept is weak evidence.

Each edit comes with `on_top`: what lies on top of its shots. On-screen texts with their place and look (a text the
creator dragged has `placed_by_hand` with x, y from the top-left; size, colour, box and font appear only when they
differ from the style's own), layers over the picture (B-roll over speech, a window, a logo), effects and voice-over
(each with how far it starts from the nearest cut), the music's level points and the voice clean-up. Every item says
which shot is under it and whether that shot speaks. `music_track` is the song the creator put under the reel and how
loud they set it. The AI's first edit rarely has layers, effects or music: the creator adds them in the editor, so
what they add, where and how is their taste, and it is learned like the cuts are. Rules about them are as concrete as
the others: "a whoosh on the cut into every B-roll shot", "B-roll over speech covers the whole frame for 2-3s",
"logo.png small in the top corner for the whole reel", "texts smaller and higher than the default", "the music dips
to 0.3 under the punchline". Nobody hears the music or the sounds here: a rule says where and how they are used, never
how they sound. A rule may name a file the creator uses again and again (logo.png, whoosh.m4a).

Update the rules:
- Keep rules concrete and testable ("first shot under 1.5s", "no transitions except a fade before the CTA"),
  not generic advice.
- Merge with existing rules; raise confidence when new evidence agrees, lower or drop a rule it contradicts.
- Never contradict or drop the rules marked (the creator wrote this); you may add rules alongside them.
- One project is thin evidence: prefer confidence 1-2 for single observations.

- If the evidence says `already_learned_from_this_project` is true, this is the SAME reel seen again (a re-render
  or new numbers), not a new observation: adjust rules to its final state, but do not raise confidence just
  because it appears again.

Performance: if reels have numbers, compare what the stronger reels share (relative to the creator's own
average, not absolute numbers) and give at most 5 careful insights; say when the sample is too small.
Write everything in the creator's language."""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


PERF_KEYS = ("views", "reach", "likes", "comments", "saves", "shares", "follows", "avg_watch_s")


def perf_numbers(meta: dict) -> dict:
    """Only real numbers the creator entered (no timestamps, no empty fields)."""
    perf = meta.get("performance") or {}
    return {k: perf[k] for k in PERF_KEYS if isinstance(perf.get(k), (int, float)) and perf[k] > 0}


def _signature(plan: EditPlan, numbers: dict, music: Optional[dict] = None) -> str:
    """What learning looked at. Layers, sounds, the music and its points are in it only when the
    reel has them, so a reel learned from before they were looked at is not learned from again."""
    d = plan.model_dump()
    payload = {"segments": d["segments"], "overlays": d["overlays"], "captions": d["captions"], "numbers": numbers}
    payload.update({k: d[k] for k in ("layers", "sounds", "music_start", "music_levels") if d[k]})
    if music:
        payload["music"] = music
    return hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _track(project) -> Optional[dict]:
    return music_track(project.meta(), project.music_volume())


def up_to_date(project) -> bool:
    """True when the profile already learned from this exact edit and these exact numbers."""
    final = project.plan()
    if final is None:
        return False
    sig = _signature(final, perf_numbers(project.meta()), _track(project))
    return load().get("learned_sigs", {}).get(project.name) == sig


def learn(project, all_projects: List, force: bool = False) -> dict:
    """Update the profile from `project` (and performance data across `all_projects`).

    Learning from the same, unchanged reel twice would only inflate confidence, so it is skipped
    unless `force` is set; a reel that changed since last time is flagged as already seen.
    """
    profile = load()
    final = project.plan()
    base = project.baseline_version()
    if final is None or base is None:
        raise RuntimeError("Nothing to learn from yet: the project has no edit.")
    first = EditPlan.load(base)
    meta = project.meta()
    track = _track(project)
    sig = _signature(final, perf_numbers(meta), track)
    seen = profile.get("learned_sigs", {})
    already = project.name in profile.get("learned", [])
    if seen.get(project.name) == sig and not force:
        return profile

    perf_rows = []
    for p in all_projects:
        m = p.meta()
        nums = perf_numbers(m)
        pl = p.plan()
        if pl is not None and nums:
            perf_rows.append({"project": p.name, "brief": m.get("brief", "")[:200], "numbers": nums, "stats": plan_stats(pl)})

    user_rules = [r for r in profile.get("rules", []) if r.get("source") == "user"]
    current = {
        "summary": profile.get("summary", ""),
        "rules": [{"text": r["text"], "category": r.get("category", "other"), "confidence": r.get("confidence", 1),
                   **({"written_by_creator": True} if r.get("source") == "user" else {})} for r in profile.get("rules", [])],
    }
    evidence = {
        "project": project.name,
        "already_learned_from_this_project": already,
        "brief": meta.get("brief", ""),
        "ai_first_edit": {"stats": plan_stats(first), "segments": [s.model_dump() for s in first.segments], "on_top": on_top(first)},
        "approved_edit": {"stats": plan_stats(final), "segments": [s.model_dump() for s in final.segments], "on_top": on_top(final)},
        "music_track": track,
        "chat": [{"role": m["role"], "text": m["text"]} for m in project.chat()][-30:],
        "reels_with_performance_numbers": perf_rows,
    }
    msg = (
        "# Current profile\n\n" + json.dumps(current, ensure_ascii=False, indent=1) +
        "\n\n# New evidence\n\n" + json.dumps(evidence, ensure_ascii=False, indent=1) +
        "\n\nReturn the updated profile."
    )
    resp = _client().beta.messages.parse(
        model=MODEL,
        max_tokens=16000,  # a short list of rules: small output, non-streaming is fine
        system=LEARN_SYSTEM,
        output_config={"effort": "medium"},
        output_format=ProfileUpdate,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": msg}],
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError("Claude could not update the style profile this time.")
    upd: ProfileUpdate = resp.parsed_output

    user_texts = {r["text"] for r in user_rules}
    learned = [{"text": r.text, "category": r.category, "confidence": max(1, min(5, r.confidence)), "source": "learned"}
               for r in upd.rules if r.text not in user_texts]
    profile.update({
        "summary": upd.summary,
        "rules": user_rules + learned,
        "insights": upd.insights,
        "updated": time.time(),
        "learned": sorted(set(profile.get("learned", [])) | {project.name}),
        "learned_sigs": {**seen, project.name: sig},
    })
    save(profile)
    return profile
