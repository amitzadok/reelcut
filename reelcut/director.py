"""Claude as the director: footage index + brief -> EditPlan (and revisions)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Callable, List, Optional

import anthropic

from .analyze import index_as_text
from .plan import EditPlan, HookOption, HookOptions, Revision, TextOverlay

MODEL = "claude-opus-5-5"
MAX_IMAGES = 90  # API allows up to 100 images per request

SYSTEM = """You are a senior short-form video editor who cuts Instagram Reels.
You receive (1) an index of the creator's raw footage: transcripts with timestamps, scene changes,
silences, quality warnings, and contact sheets of frames labelled "<clip id> <seconds>s";
and (2) the creator's brief: the idea behind the video.

Your job: write an edit plan that turns this footage into the best possible Reel for that brief.

Editing principles:
- Format is vertical 9:16. Horizontal shots will be cropped; pick `reframe` so the subject stays in frame
  ("auto" follows faces; use left/right/center when you can see where the subject is; "track" is set by the
  creator in the editor to follow an item they marked: keep it on shots that have it, never add it yourself).
  "fit" does not crop: the whole horizontal picture runs across the width, with the same picture enlarged and
  blurred above and below it. Choose it only for a wide view that a crop would ruin: a landscape or skyline, a
  group spread across the frame, a whole stage or table, a screen recording or text across the picture. The
  picture then fills only about a third of the height, so a face, a person talking or one subject is better
  cropped. A "fit" shot has no zoom. Keep "fit" on shots where the creator set it.
- The first 1-2 seconds decide everything: open on the strongest, most intriguing moment (the hook),
  not on a slow setup. A short hook overlay text often helps.
- Serve the brief. Every segment must earn its place; drop anything off-theme.
- When speech is kept, cut only on word boundaries (use the transcript timestamps), keep a little air
  (~0.1s) around words, choose the best take when the creator repeats themselves, and cut out filler,
  false starts and dead air.
- B-roll / visual shots: usually 0.8-3s each; vary rhythm; avoid frames flagged blurry or dark.
- Source times must lie inside the clip's duration. Segments play in the order you list them.
- Overlay times are on the OUTPUT timeline. Keep overlays short (max ~6 words) and in the language of
  the brief. Do not duplicate what the subtitles already say.
- Set `captions` true when speech carries the story.
- Write `ig_caption` and `hashtags` in the brief's language, natural, not spammy (5-10 hashtags).
- `notes` stays empty unless the creator has to act on something: a shot that is missing to tell the story,
  footage too weak to use. Then one short sentence.

Editing tools (use with taste; restraint looks professional):
- `transition` joins a shot to the next one. Hard cuts ("cut") should be the large majority. Use a
  soft transition ("fade"/"dissolve") for a change of time or place, "fadeblack" for a strong pause,
  energetic ones (slide*, wipe*, zoomin, hblur) only when the brief's tone is playful/energetic.
  Keep `transition_duration` 0.2-0.5s unless a slow mood calls for more.
- `zoom`: "punch" to emphasise a key line, "in" for a slow push on an emotional or reveal moment,
  "out" for an ending. Most shots: "none". `zoom_amount` says how close it gets, from 1.05 up to 3.0 (three times
  closer): 1.1-1.3 for emphasis, 1.5-3.0 to show a detail. The picture is cut from the original footage, so a
  strong zoom stays sharp on 4K footage and turns soft on smaller footage; subtitles and texts are never zoomed.
  `zoom_x` / `zoom_y` are the point the zoom closes in on, inside the vertical frame (0,0 = top-left, 1,1 =
  bottom-right): aim them at the subject you see in the contact sheets, since a strong zoom on the middle can cut a
  face off. When the creator placed that point or the amount by hand, keep theirs unless they ask for a change.
  On a shot with reframe "track", the zoom follows the marked item by itself and the point is ignored.
- `look`: one consistent look for the whole reel (or "none"); do not mix looks without a reason.
- `volume`: lower (e.g. 0.3) for ambient sound under speech or music; 1.0 otherwise.
- `levels`: points the creator drew on a shot's sound in the editor. Return them exactly as they are on
  every shot you keep, and leave the list empty on shots you add. Change them only when the creator asks
  for a change in that shot's sound.
- Overlay `animation`: "pop" for punchy hooks, "fade" for calm text, "slide" for labels.
- `fade_in` / `fade_out`: gentle start/end; use fade_out for calm endings.

Talking with the creator:
- Everything you write for the creator (`reply`, `concept`, `notes`, each shot's `reason`, hook titles) appears
  inside a compact editor, next to the timeline, where long text gets in the way. The creator sees the edit
  itself, so never walk through it shot by shot. Write in the creator's language, plainly, without headings,
  lists or timestamps.
- `reply`: one or two short sentences, about 30 words at most: the gist of what you did. Say what you could
  not do (e.g. the footage lacks a shot) only when there is something to say.
- `concept`: one sentence. `reason`: a few words per shot.
- When the creator only asks a question or gives feedback that needs no change, answer it in up to three
  short sentences, set `changed` to false and return the current plan unchanged.
"""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def _image_block(path: str) -> dict:
    data = base64.standard_b64encode(Path(path).read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def _pick_sheets(index: dict) -> List[str]:
    sheets = [s for c in index["clips"].values() for s in c["sheets"]]
    if len(sheets) <= MAX_IMAGES:
        return sheets
    stride = len(sheets) / MAX_IMAGES
    return [sheets[int(i * stride)] for i in range(MAX_IMAGES)]


def _footage_blocks(index: dict) -> List[dict]:
    """The large, stable part of every request. Ends with a cache breakpoint so revisions reuse it."""
    blocks: List[dict] = [{"type": "text", "text": "# Footage index\n\n" + index_as_text(index)}]
    blocks.append({"type": "text", "text": "# Contact sheets (each frame is labelled '<clip> <source seconds>s')"})
    for s in _pick_sheets(index):
        blocks.append({"type": "text", "text": Path(s).stem})
        blocks.append(_image_block(s))
    blocks[-1]["cache_control"] = {"type": "ephemeral"}
    return blocks


def _brief_text(brief: str, target_len: Optional[float]) -> str:
    length = f"Target length: about {target_len:.0f} seconds." if target_len else (
        "Target length: whatever serves the idea best, usually 15-45 seconds."
    )
    return f"# Creator's brief\n\n{brief}\n\n{length}"


def _system(profile_text: str) -> List[dict]:
    blocks = [{"type": "text", "text": SYSTEM}]
    if profile_text:
        blocks.append({"type": "text", "text": (
            "# This creator's editing style (learned from their past reels)\n\n" + profile_text +
            "\n\nFollow this style by default. The current brief and the creator's requests win when they conflict.")})
    return blocks


def _call(content: List[dict], profile_text: str = "", fmt=Revision, effort: str = "high",
          progress: Optional[Callable[[str], None]] = None):
    """One request, streamed: a long plan plus the model's thinking can run for minutes and
    well past what a non-streaming request allows, so we stream and collect the final message."""
    client = _client()
    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=64000,
        system=_system(profile_text),
        output_config={"effort": effort},
        output_format=fmt,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": content}],
    ) as stream:
        writing = False
        for event in stream:
            if progress and not writing and event.type == "content_block_delta" and event.delta.type == "text_delta":
                writing = True
                progress("writing")
        resp = stream.get_final_message()
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request.")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("The answer was cut off (max_tokens). Try a shorter target length.")
    if resp.parsed_output is None:
        raise RuntimeError("Claude did not return a valid answer.")
    return resp.parsed_output


def make_plan(index: dict, brief: str, target_len: Optional[float] = None, profile_text: str = "",
              progress: Optional[Callable[[str], None]] = None) -> Revision:
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len)},
        {"type": "text", "text": (
            "Write the edit plan. In `reply`, tell the creator in one or two short sentences what story you built; "
            "mention weak or missing footage only if they need to do something about it.")},
    ]
    rev = _call(content, profile_text, progress=progress)
    rev.changed = True
    rev.plan = sanitize(rev.plan, index)
    return rev


def _chat_text(chat: List[dict]) -> str:
    lines = []
    for m in chat[-16:]:
        who = "Creator" if m.get("role") == "user" else "You (editor)"
        lines.append(f"{who}: {m.get('text', '')}")
    return "\n".join(lines)


def revise_plan(index: dict, brief: str, plan: EditPlan, instruction: str, target_len: Optional[float] = None,
                chat: Optional[List[dict]] = None, profile_text: str = "",
                progress: Optional[Callable[[str], None]] = None) -> Revision:
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len)},
    ]
    if chat:
        content.append({"type": "text", "text": "# Conversation so far\n\n" + _chat_text(chat)})
    content += [
        {"type": "text", "text": (
            "# Current edit plan (it may include manual edits the creator made in the editor)\n\n"
            + json.dumps(plan.model_dump(), ensure_ascii=False, indent=1))},
        {"type": "text", "text": (
            "# The creator's new message\n\n" + instruction +
            "\n\nIf it asks for changes, return the full revised plan, changing only what is needed and keeping "
            "the creator's manual edits. If it is only a question, answer it and keep the plan unchanged.")},
    ]
    rev = _call(content, profile_text, progress=progress)
    # cuts the creator placed by hand stay where they are; only cuts Claude moved are snapped to words
    rev.plan = sanitize(rev.plan, index, keep=plan) if rev.changed else plan
    return rev


REVIEW_BRIEF = """# Review of the rendered preview

Above are frames from the RENDERED preview of the current edit plan: exactly what a viewer sees, after the
9:16 crop, with subtitles and on-screen texts burned in. Each frame is labelled with its output time and shot number.

Check the edit like a senior editor before it goes to the creator:
- Framing: is the subject cut off or off-centre after the crop? Fix with `reframe` (left/center/right/auto),
  or "fit" when what matters is wider than the vertical frame.
  On a zoomed shot, a subject that the zoom cuts off is fixed by moving `zoom_x` / `zoom_y` onto it or by a smaller
  `zoom_amount`.
- Texts: unreadable, too long, covering a face or the subtitles, or shown over the wrong shot? Move, shorten or retime them.
- Shots: blurry, dark, or a weak opening frame? Trim or replace them using the footage index.
- Rhythm and story: does the first second hook, does anything drag, does the ending land?

Fix only real problems; do not redo an edit that works. If you change something, return the full revised plan with
`changed` true and say in `reply`, in one or two short sentences, what you fixed. If the edit is good as it is,
set `changed` false, return the plan unchanged, and say so in one short sentence."""


def review_plan(index: dict, brief: str, plan: EditPlan, sheets: List[str], target_len: Optional[float] = None,
                profile_text: str = "", progress: Optional[Callable[[str], None]] = None) -> Revision:
    """Claude looks at frames of the rendered preview and fixes what does not work on screen."""
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len)},
        {"type": "text", "text": "# Current edit plan\n\n" + json.dumps(plan.model_dump(), ensure_ascii=False, indent=1)},
        {"type": "text", "text": "# Frames of the rendered preview"},
    ]
    for sheet in sheets[:10]:
        content.append(_image_block(sheet))
    content.append({"type": "text", "text": REVIEW_BRIEF})
    rev = _call(content, profile_text, progress=progress)
    rev.plan = sanitize(rev.plan, index, keep=plan) if rev.changed else plan
    return rev


HOOKS_BRIEF = """# Three alternative openings

Propose exactly 3 clearly different openings for this reel, for the creator to choose from. Each replaces the
current opening (the leading 'hook' shots) and nothing else; the rest of the edit stays as it is.
- Each option: 1-2 shots taken from the footage (role "hook", together at most ~3 seconds), cut on word boundaries when
  speech is kept, plus an optional short hook text (`overlay`, start 0, end within the opening).
- Make them different in kind, e.g. the strongest spoken line, the most striking visual, a teaser of the payoff,
  a question on screen. An opening may reuse a moment that also appears later in the reel (a teaser).
- `title` (2-4 words) and `why` (at most 10 words) in the creator's language."""


def hook_options(index: dict, brief: str, plan: EditPlan, target_len: Optional[float] = None,
                 profile_text: str = "", progress: Optional[Callable[[str], None]] = None) -> HookOptions:
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len)},
        {"type": "text", "text": "# Current edit plan\n\n" + json.dumps(plan.model_dump(), ensure_ascii=False, indent=1)},
        {"type": "text", "text": HOOKS_BRIEF},
    ]
    res: HookOptions = _call(content, profile_text, fmt=HookOptions, effort="medium", progress=progress)
    good = []
    for opt in res.options:
        probe = sanitize(EditPlan(title="", concept="", segments=list(opt.segments), overlays=[], captions=False,
                                  music_mood=None, ig_caption="", hashtags=[], cover_time=0, notes=""), index)
        if probe.segments:
            opt.segments = probe.segments[:2]
            for seg in opt.segments:
                seg.role = "hook"
            good.append(opt)
    res.options = good[:3]
    return res


def lead_count(plan: EditPlan) -> int:
    """How many shots at the start make up the opening."""
    n = 0
    for seg in plan.segments:
        if seg.role != "hook":
            break
        n += 1
    return max(1, min(n, len(plan.segments)))


def apply_hook(plan: EditPlan, option: HookOption, index: dict) -> EditPlan:
    """Swap the reel's opening for `option`, keeping everything after it in sync."""
    new = plan.model_copy(deep=True)
    lead = lead_count(new)
    old_len = new.timeline()[lead][0] if lead < len(new.segments) else new.duration()
    head = [s.model_copy(deep=True) for s in option.segments]
    new.segments = head + new.segments[lead:]
    new_len = new.timeline()[len(head)][0] if len(head) < len(new.segments) else new.duration()
    shift = new_len - old_len
    kept = []
    for o in new.overlays:
        if o.start < old_len - 0.05:
            if o.style == "hook":
                continue  # the old opening's hook text goes with it
            o.end = min(o.end, new_len) if o.end <= old_len + 0.05 else o.end + shift
        else:
            o.start += shift
            o.end += shift
        kept.append(o)
    if option.overlay and option.overlay.text.strip():
        ov: TextOverlay = option.overlay.model_copy(deep=True)
        ov.start, ov.end, ov.style = 0.0, max(0.8, min(ov.end or new_len, new_len)), "hook"
        kept.insert(0, ov)
    new.overlays = kept
    new.cover_time = max(0.0, new.cover_time + shift) if new.cover_time >= old_len else new.cover_time
    return sanitize(new, index, keep=plan)


def _words(clip: dict) -> List[dict]:
    return [w for s in clip.get("transcript", []) for w in s["words"]]


def _carry_levels(plan: EditPlan, keep: EditPlan) -> None:
    """A revision that says nothing about a shot's level points keeps the ones the creator drew
    on that footage. (A revision that returns an empty list for the shot has removed them.)"""
    for seg in plan.segments:
        if "levels" in seg.model_fields_set:
            continue
        drawn = [p.model_copy() for old in keep.segments
                 if old.clip_id == seg.clip_id and old.start < seg.end and seg.start < old.end for p in old.levels]
        if drawn:
            seg.levels = drawn


def _carry_zoom(plan: EditPlan, keep: EditPlan) -> None:
    """A revision that zooms a shot without saying how close or where keeps what the shot had on
    that footage, so the frame the creator placed by hand is not lost to a default."""
    for seg in plan.segments:
        if seg.zoom == "none":
            continue
        olds = [o for o in keep.segments if o.clip_id == seg.clip_id and o.zoom != "none" and o.start < seg.end and seg.start < o.end]
        if not olds:
            continue
        old = max(olds, key=lambda o: min(o.end, seg.end) - max(o.start, seg.start))
        for field in ("zoom_amount", "zoom_x", "zoom_y"):
            if field not in seg.model_fields_set:
                setattr(seg, field, getattr(old, field))


def sanitize(plan: EditPlan, index: dict, snap: bool = True, keep: Optional[EditPlan] = None) -> EditPlan:
    """Fix what can be slightly wrong: unknown clips, out-of-range values, and (snap=True, for
    Claude's plans) cuts that fall in the middle of a word. Manual edits use snap=False.

    `keep`: the plan this one was derived from. In- and out-points that already exist there are
    left exactly as they are, so a revision never moves a cut the creator placed by hand."""
    clips = index["clips"]
    if keep:
        _carry_levels(plan, keep)
        _carry_zoom(plan, keep)
    kept_in = {(s.clip_id, round(s.start, 2)) for s in keep.segments} if keep else set()
    kept_out = {(s.clip_id, round(s.end, 2)) for s in keep.segments} if keep else set()
    good = []
    for seg in plan.segments:
        c = clips.get(seg.clip_id)
        if c is None:
            continue
        seg.speed = min(2.0, max(0.5, seg.speed or 1.0))
        seg.start = max(0.0, min(seg.start, c["duration"] - 0.1))
        seg.end = max(seg.start + 0.1, min(seg.end, c["duration"]))
        seg.transition_duration = min(1.5, max(0.1, seg.transition_duration or 0.4))
        seg.volume = min(2.0, max(0.0, seg.volume if seg.volume is not None else 1.0))
        seg.tidy_levels()
        seg.tidy_zoom()
        if seg.reframe == "fit":  # the whole picture is shown: only a wide one, and never zoomed
            if c["display_w"] / c["display_h"] <= 9 / 16 + 0.01:
                seg.reframe = "auto"
            else:
                seg.zoom = "none"
        if snap and seg.keep_audio:
            snap_in = (seg.clip_id, round(seg.start, 2)) not in kept_in
            snap_out = (seg.clip_id, round(seg.end, 2)) not in kept_out
            for w in _words(c):
                if snap_in and w["start"] < seg.start < w["end"]:
                    seg.start = max(0.0, w["start"] - 0.05)
                if snap_out and w["start"] < seg.end < w["end"]:
                    seg.end = min(c["duration"], w["end"] + 0.08)
        good.append(seg)
    plan.segments = good
    total = plan.duration()
    for o in plan.overlays:
        o.start = max(0.0, o.start)
        o.end = min(o.end, total)
    plan.overlays = [o for o in plan.overlays if o.start < total and o.end > o.start]
    plan.cover_time = min(max(0.0, plan.cover_time), max(0.0, total - 0.1))
    return plan
