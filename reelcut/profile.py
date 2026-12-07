"""The creator's editing-style profile: memory that grows with every reel.

After a final render, Claude compares its first edit of the project with the version the
creator approved, reads the chat, and folds what it learns into a short list of style rules.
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
    """The profile as text for the director's system prompt ('' when off or empty)."""
    profile = profile or load()
    if not profile.get("enabled", True) or not profile.get("rules"):
        return ""
    lines = []
    if profile.get("summary"):
        lines.append(profile["summary"])
    for r in profile["rules"]:
        lines.append(f"- {r['text']}" + (" (the creator wrote this)" if r.get("source") == "user" else ""))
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
    }


# ----------------------------------------------------------------------------- learning
class Rule(BaseModel):
    text: str = Field(description="One concrete, actionable style rule in the creator's language")
    category: Literal["pacing", "structure", "hook", "text", "captions", "look", "transitions", "audio", "length", "other"]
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


def _signature(plan: EditPlan, numbers: dict) -> str:
    d = plan.model_dump()
    payload = {"segments": d["segments"], "overlays": d["overlays"], "captions": d["captions"], "numbers": numbers}
    return hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def up_to_date(project) -> bool:
    """True when the profile already learned from this exact edit and these exact numbers."""
    final = project.plan()
    if final is None:
        return False
    sig = _signature(final, perf_numbers(project.meta()))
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
    sig = _signature(final, perf_numbers(meta))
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
        "ai_first_edit": {"stats": plan_stats(first), "segments": [s.model_dump() for s in first.segments]},
        "approved_edit": {"stats": plan_stats(final), "segments": [s.model_dump() for s in final.segments]},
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
