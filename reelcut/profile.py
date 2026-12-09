"""The creator's style profile: what reelcut learned about how they decide their videos.

Only decisions are learned: which moments go in, their order, the opening, the length, the pace
and the structure. Never the polish (captions, text, colours, zooms, transitions, music): the
creator finishes that elsewhere, and the editor touches it only when asked.

Three sources of evidence, each a list of reels or videos with an id (lessons.py, published.py):
- corrections: the reels the creator finished in reelcut (sent to CapCut or exported), compared with
  Claude's own edit of them, with the reasons the creator gave for their changes;
- published: the videos the creator already published, measured on this computer;
- performance: Instagram numbers of reels: the skip rate (the opening) and the average watch time
  against the length (the pace). Views, likes and shares depend mostly on the topic: not used.

Every learning sends all of the evidence, so the rules are recounted from it each time: a rule says
in how many of the reels or videos it applies to the evidence agrees ("4 of 5"), and the counts come
from the ids Claude names, checked here against the evidence, never from a number Claude writes.
Rules from performance numbers stay hypotheses, shown to the creator only, until there are numbers
for PERF_MIN reels. Rules the creator wrote or edited ("source": "user") are never touched.

Stored in <REELCUT_HOME>/profile.json.
"""
from __future__ import annotations

import base64
import hashlib
import json
import statistics
import time
from collections import Counter
from typing import Dict, List, Literal, Optional, Tuple

import anthropic
from pydantic import BaseModel, Field

from . import lessons, machine, published
from .plan import EditPlan, write_text_atomic

MODEL = "claude-opus-5-5"
CATEGORIES = ("content", "order", "hook", "length", "pacing", "structure")
POLISH = {"text", "captions", "look", "transitions", "audio"}   # learned before stage 4: no longer learned
PERF_MIN = 15        # reels with numbers before what they suggest becomes a rule Claude follows
MAX_REELS = 30       # the newest reels the creator finished: enough to see a pattern, and it fits in one request
MAX_RULES, MAX_HYPOTHESES = 15, 6
SOURCES = {"corrections": "reels the creator edited", "published": "published videos", "performance": "reels with numbers"}


def _path():
    from .project import home

    return home() / "profile.json"


def _empty() -> dict:
    return {"enabled": True, "summary": "", "rules": [], "hypotheses": [], "learned": [], "updated": None, "brand": None}


def load() -> dict:
    p = _path()
    prof = {**_empty(), **json.loads(p.read_text(encoding="utf-8"))} if p.exists() else _empty()
    # Before stage 4 the learning also learned the polish, and wrote free-text insights from all the numbers.
    # Neither is about decisions: learned rules about the polish go, and so do the old insights. The creator's
    # own rules stay, whatever they are about.
    prof["rules"] = [r for r in prof.get("rules", []) if r.get("source") == "user" or r.get("category") not in POLISH]
    prof.pop("insights", None)
    prof.pop("learned_sigs", None)
    return prof


def save(profile: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(p, json.dumps(profile, ensure_ascii=False, indent=2))


def count_text(r: dict) -> str:
    """'seen in 4 of 5 reels the creator edited': for Claude, next to a learned rule."""
    if not r.get("of"):
        return ""
    return f" (seen in {r['support']} of {r['of']} {SOURCES.get(r.get('evidence'), 'reels')})"


def prompt_text(profile: Optional[dict] = None) -> str:
    """The profile as text for the director's system prompt ('' when off or empty). Hypotheses are not in it."""
    profile = profile or load()
    if not profile.get("enabled", True) or not profile.get("rules"):
        return ""
    lines = []
    if profile.get("summary"):
        lines.append(profile["summary"])
    for r in profile["rules"]:
        lines.append(f"- {r['text']}" + (" (the creator wrote this)" if r.get("source") == "user" else count_text(r)))
    return "\n".join(lines)


# ----------------------------------------------------------------------------- performance
PERF_KEYS = ("views", "reach", "likes", "comments", "saves", "shares", "follows", "avg_watch_s", "skip_rate", "published_len_s")


def perf_numbers(meta: dict) -> dict:
    """Only real numbers the creator entered (no timestamps, no empty fields)."""
    perf = meta.get("performance") or {}
    return {k: perf[k] for k in PERF_KEYS if isinstance(perf.get(k), (int, float)) and not isinstance(perf.get(k), bool) and perf[k] > 0}


def plan_stats(plan: EditPlan) -> dict:
    """The decisions of an edit in numbers: length, shots, pace."""
    durs = [s.out_duration() for s in plan.segments]
    return {
        "length_s": round(plan.duration(), 1),
        "shots": len(durs),
        "avg_shot_s": round(statistics.mean(durs), 2) if durs else 0,
        "first_shot_s": round(durs[0], 2) if durs else 0,
        "speech_shots": sum(1 for s in plan.segments if s.keep_audio),
        "parts": dict(Counter(s.part or s.role for s in plan.segments)),
    }


def perf_row(project, ident: str) -> Optional[dict]:
    """A reel's numbers that say something about its editing: how many swiped away at the start, and how much of
    it people watched. None without them."""
    nums, plan = perf_numbers(project.meta()), project.plan()
    if plan is None or not ({"skip_rate", "avg_watch_s"} & set(nums)):
        return None
    length = nums.get("published_len_s") or plan.duration()
    row = {"id": ident, "skip_rate_pct": nums.get("skip_rate"),
           "watched_share": round(min(1.5, nums["avg_watch_s"] / length), 2) if nums.get("avg_watch_s") and length else None,
           "avg_watch_s": nums.get("avg_watch_s"), "published_length_s": round(length, 1),
           **{k: v for k, v in plan_stats(plan).items() if k != "length_s"}}
    if project.analyzed and plan.segments:
        row["opening"] = lessons._said_in(plan, project.index(), 0, 120) or "(a shot without speech)"
        row["opening_part"] = plan.segments[0].part or plan.segments[0].role
    return {k: v for k, v in row.items() if v is not None}


# ----------------------------------------------------------------------------- the evidence
def evidence(projects: List, learned: List[str]) -> Tuple[dict, List[Tuple[str, str]], Dict[str, dict]]:
    """All of the evidence, the pictures to send with it, and what each id stands for.

    -> (evidence, [(id, path of a picture)], {id: {"source", "title"}})"""
    names = set(learned)
    finished = [p for p in projects if p.name in names][:MAX_REELS]
    ids: Dict[str, dict] = {}
    reel_id: Dict[str, str] = {}

    def rid(p) -> str:
        if p.name not in reel_id:
            reel_id[p.name] = f"R{len(reel_id) + 1}"
            ids[reel_id[p.name]] = {"title": p.meta().get("title") or p.name, "reel": p.name}
        return reel_id[p.name]

    reels = []
    for p in finished:
        try:
            r = lessons.reel(p, f"R{len(reel_id) + 1}")
        except Exception:   # a project that cannot be read teaches nothing; the rest still count
            r = None
        if r is not None:
            r["id"] = rid(p)
            reels.append(r)
    perf = []
    for p in projects:
        try:
            row = perf_row(p, "")
        except Exception:
            row = None
        if row is not None:
            row["id"] = rid(p)
            perf.append(row)
        if len(perf) >= MAX_REELS:
            break

    pub, pics = [], []
    for n, v in enumerate([v for v in published.videos() if not v.get("error")], 1):
        pid = f"P{n}"
        ids[pid] = {"title": v["file"], "video": v["id"]}
        pub.append({"id": pid, **{k: v[k] for k in ("length_s", "cuts", "avg_shot_s", "first_cut_s", "speech_share",
                                                      "words_per_min", "opening_words", "first_word_s", "opening_look") if k in v}})
        if not v.get("opening_look") and published.strip_path(v["id"]).exists():
            pics.append((pid, str(published.strip_path(v["id"]))))

    ev: dict = {}
    if reels:
        ev["corrections"] = reels
    if pub:
        ev["published"] = pub
    if perf:
        skips = [r["skip_rate_pct"] for r in perf if "skip_rate_pct" in r]
        shares = [r["watched_share"] for r in perf if "watched_share" in r]
        ev["performance"] = {
            "reels": perf, "reels_with_numbers": len(perf), "enough_for_rules": len(perf) >= PERF_MIN,
            "creator_average": {**({"skip_rate_pct": round(statistics.mean(skips), 1)} if skips else {}),
                                **({"watched_share": round(statistics.mean(shares), 2)} if shares else {})},
        }
    return ev, pics, ids


def _sig(ev: dict, profile: dict) -> str:
    mine = [r["text"] for r in profile.get("rules", []) if r.get("source") == "user"]
    return hashlib.sha1(json.dumps({"ev": ev, "mine": mine}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def up_to_date(projects: List, project=None) -> bool:
    """True when the profile already learned from exactly this evidence (with `project` among the finished reels)."""
    prof = load()
    learned = sorted(set(prof.get("learned", [])) | ({project.name} if project is not None else set()))
    ev, _pics, _ids = evidence(projects, learned)
    return not ev or prof.get("evidence_sig") == _sig(ev, prof)


# ----------------------------------------------------------------------------- learning
class Lesson(BaseModel):
    text: str = Field(description="One concrete, checkable rule about how the creator decides their videos, in their language")
    category: Literal["content", "order", "hook", "length", "pacing", "structure"] = Field(description=(
        "content = which moments go in or stay out; order; hook = the opening; length; pacing = shot length and rhythm; "
        "structure = the parts of the video and how much of it each takes"))
    source: Literal["corrections", "published", "performance"] = Field(description="The one source of evidence it comes from")
    applies: List[str] = Field(description="Ids of every reel or video of that source where the rule could be checked")
    support: List[str] = Field(description="Ids among `applies` where the evidence agrees with the rule")


class Opening(BaseModel):
    id: str = Field(description="Id of a published video whose opening pictures were sent")
    look: str = Field(description="What its first seconds show, in a few words, in the creator's language")


class ProfileUpdate(BaseModel):
    summary: str = Field(description="2-3 sentences on how this creator decides their videos, in their language")
    rules: List[Lesson] = Field(description="The full, updated list of learned rules")
    openings: List[Opening] = Field(default_factory=list, description="One for every published video whose opening pictures were sent")


LEARN_SYSTEM = f"""You keep a short list of rules about how one short-form video creator DECIDES their videos: which
moments go in and which stay out, their order, how the video opens, how long it is, its pace and its structure.
An AI editor follows these rules when it picks the moments of the creator's next reel.

Only decisions. Never learn anything about the look or the polish: captions, on-screen text, fonts, colours, zooms,
transitions, music, sound effects. The creator finishes those elsewhere.

The evidence has three sources, each a list of reels or videos with ids:
1. corrections (ids R1, R2, ...): reels the AI editor cut and the creator then finished. For each, what the editor
   decided and what the creator changed: what they brought back and what they took out (with the editor's reason for
   its own decision), which take of a line they chose instead, the opening, the length, the order; often with the
   creator's own reason (`why`), the most precise evidence there is; and what they asked for in the chat. A reel the
   creator left as it was is weak evidence that the editor's choices suited them.
2. published (ids P1, P2, ...): videos the creator already published, measured: length, cuts, average shot, when the
   first cut comes, the share of speech, what is said in the first 3 seconds. Pictures of the first seconds are sent
   for some of them: describe each of those openings in `openings`; next time they come as your words.
3. performance (the ids of reels): Instagram numbers. The skip rate (percent of viewers who swiped away in the first
   seconds) measures the opening, lower is better. The share of the video watched on average measures the pace,
   higher is better. Compare with the creator's own average, never with absolute numbers. Views, likes and shares
   depend on the topic and are not given. Rules from this source are hypotheses until there are numbers for
   {PERF_MIN} reels; still write them, carefully.

Each rule:
- concrete and checkable ("opens with the result, not with the introduction", "under 30 seconds", "a personal story
  stays in even when it strays from the topic"), never generic advice;
- `applies`: the ids of every reel or video of its source where it could be checked (where it was relevant: a rule
  about stories applies to the reels that had a story); `support`: the ids among them where the evidence agrees.
  Only ids from the evidence. Count honestly: keep a rule only when most of what it applies to supports it;
- in the creator's language.

Rules marked (the creator wrote this) stay as they are: never contradict them, never repeat them.
The learned rules are your previous answer. All of the evidence is here every time: recount every rule from it, and
keep, change or drop it. At most {MAX_RULES} rules from corrections and published videos, at most {MAX_HYPOTHESES}
from performance. The summary and the rules are in the creator's language."""


def _client() -> anthropic.Anthropic:
    return machine.client()   # the key pasted in the app, or the environment's, or `ant auth login`


def _picture(path: str) -> dict:
    data = base64.standard_b64encode(open(path, "rb").read()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def learn(projects: List, project=None, force: bool = False) -> dict:
    """Recount the profile from all of the evidence; `project` (a reel the creator just finished) joins it.

    Asking again about the same evidence would only cost: unless `force`, nothing happens then."""
    profile = load()
    if project is not None and project.plan() is not None:
        profile["learned"] = sorted(set(profile.get("learned", [])) | {project.name})
    ev, pics, ids = evidence(projects, profile["learned"])
    if not ev:
        save(profile)
        raise RuntimeError("Nothing to learn from yet: no finished reel and no published video.")
    sig = _sig(ev, profile)
    if profile.get("evidence_sig") == sig and not force:
        save(profile)
        return profile

    current = {"summary": profile.get("summary", ""), "rules": [
        {"text": r["text"], "category": r.get("category", "other"),
         **({"written_by_creator": True} if r.get("source") == "user" else
            {"source": r.get("evidence"), "seen": f"{r['support']} of {r['of']}" if r.get("of") else None})}
        for r in profile.get("rules", []) + profile.get("hypotheses", [])]}
    content: List[dict] = [{"type": "text", "text": (
        "# Current profile\n\n" + json.dumps(current, ensure_ascii=False, indent=1) +
        "\n\n# Evidence\n\n" + json.dumps(ev, ensure_ascii=False, indent=1))}]
    if pics:
        content.append({"type": "text", "text": "\n\n# The first seconds of published videos (three pictures each, in order)"})
        for pid, path in pics:
            content += [{"type": "text", "text": pid}, _picture(path)]
    content.append({"type": "text", "text": "\n\nReturn the updated profile."})
    resp = _client().beta.messages.parse(
        model=MODEL,
        max_tokens=16000,  # a short list of rules: small output, non-streaming is fine
        system=LEARN_SYSTEM,
        output_config={"effort": "medium"},
        output_format=ProfileUpdate,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": content}],
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError("Claude could not update the style profile this time.")
    upd: ProfileUpdate = resp.parsed_output

    pools = {"published": {i for i, v in ids.items() if "video" in v},
             "corrections": {r["id"] for r in ev.get("corrections", [])},
             "performance": {r["id"] for r in ev.get("performance", {}).get("reels", [])}}
    enough = len(pools["performance"]) >= PERF_MIN
    user_rules = [r for r in profile.get("rules", []) if r.get("source") == "user"]
    mine = {r["text"].strip() for r in user_rules}
    rules, hypotheses = [], []
    for r in upd.rules:
        pool = pools[r.source]
        support = [i for i in dict.fromkeys(r.support) if i in pool]
        applies = [i for i in dict.fromkeys(r.applies + support) if i in pool]
        if not support or r.text.strip() in mine or r.category not in CATEGORIES:
            continue
        item = {"text": r.text.strip(), "category": r.category, "source": "learned", "evidence": r.source,
                "support": len(support), "of": len(applies), "seen_in": [ids[i]["title"] for i in support]}
        (hypotheses if r.source == "performance" and not enough else rules).append(item)
    published.set_look({ids[o.id]["video"]: o.look for o in upd.openings if o.id in ids and "video" in ids[o.id]})
    ev2, _p, _i = evidence(projects, profile["learned"])   # the openings Claude described are part of the evidence now
    profile.update({
        "summary": upd.summary,
        "rules": user_rules + rules[:MAX_RULES],
        "hypotheses": hypotheses[:MAX_HYPOTHESES],
        "updated": time.time(),
        "perf_reels": len(pools["performance"]),
        "evidence_count": {"corrections": len(pools["corrections"]), "published": len(ev.get("published", [])),
                           "performance": len(pools["performance"])},
        "evidence_sig": _sig(ev2, profile),
    })
    save(profile)
    return profile


def adopt(i: int) -> dict:
    """A hypothesis the creator agrees with becomes their own rule."""
    profile = load()
    hyp = profile.get("hypotheses", [])
    if not 0 <= i < len(hyp):
        raise IndexError(i)
    h = hyp.pop(i)
    profile["rules"].append({"text": h["text"], "category": h.get("category", "other"), "source": "user"})
    save(profile)
    return profile
