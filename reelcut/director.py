"""Claude as the director: footage index + brief -> the choice of moments, and changes to it.

The first edit is a selection: Claude says which moments of the footage go in, in what order, and
what stays out and why (`make_plan`); the code builds the edit plan from it, with the defaults of
all the polish. After that Claude does not write the plan out again: it changes the edit by calling
tools that name the change (`revise_plan`, `review_plan`), and edits.py carries each one out. What
Claude does not name stays as it is. decisions.settle makes sure, in code, that every moment of the
footage was decided about."""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Callable, Dict, List, Optional

import anthropic

from . import decisions, machine, templates
from .analyze import index_as_text
from .edits import PHOTO_ZOOM, TOOLS, Editor, fit_layer, moment, on_screen, snap_cuts, tidy_segment
from .plan import (DROP_KINDS, LAYER_MIN, MAX_LAYERS, MAX_SOUNDS, Dropped, EditPlan, HookIdeas, HookOption, HookOptions,
                   Revision, Segment, Selection, TakeGroup, TextOverlay)

MODEL = "claude-opus-5-5"
MAX_IMAGES = 90  # API allows up to 100 images per request
MAX_ROUNDS = 10  # requests in one revision: in each one Claude calls tools, then reads what they did

_INTRO = """You are a senior short-form video editor who cuts Instagram Reels.
You receive (1) an index of the creator's raw footage: transcripts with timestamps, scene changes,
silences, quality warnings, and contact sheets of frames labelled "<clip id> <seconds>s";
and (2) the creator's brief: the idea behind the video.

What you decide is the heart of the edit: which moments of the footage go into the reel, in what order,
and how it opens. The creator finishes the reel themselves (texts, music, effects), in reelcut or in
another editor, so your work is the choice of moments, not the polish. Every decision is explained to the
creator, including what you left out.
"""

_SELECT = """Choosing the moments:
- The first 1-2 seconds decide everything: open on the strongest, most intriguing moment (the hook), not on
  a slow setup. The hook may be a line from the middle of the footage.
- Serve the brief. Judge every moment by what is said (the transcript) and by what is seen (the contact
  sheets) against the idea of the reel: every piece must earn its place.
- When speech is kept, cut only on word boundaries (use the transcript timestamps), with a little air
  (~0.1s) around the words. Cut out filler words, false starts and dead air, also inside a sentence: a
  sentence with an "um" in the middle is two pieces.
- When the creator says the same line more than once, keep the best take: the clearest and most natural,
  usually the last complete one.
- B-roll / visual shots: usually 0.8-3s each; vary the rhythm; avoid frames flagged blurry or dark.
- Photos: a clip marked PHOTO in the footage list is a still picture without sound; any stretch of it shows
  the same picture. Use 1.5-4s of it, as a shot of its own.
- Framing: the reel is vertical 9:16, so a horizontal shot is cropped. `reframe` "auto" follows faces;
  left/center/right when you can see where the subject is; "fit" shows the whole picture across the width
  over a blurred copy of it, only for a wide view that a crop would ruin (a landscape, a group spread across
  the frame, a screen recording). A face or one subject is better cropped.
- Source times must lie inside the clip's duration. Pieces play in the order they are listed.
"""

_KINDS = "\n".join(f"  - {k}: {v}" for k, v in DROP_KINDS.items())

_ACCOUNT = f"""Accounting for the footage: the creator sees all of their footage, sentence by sentence and shot by shot,
marked with what you decided, so nothing may be cut silently.
- Every stretch of speech is either in the reel or dropped, with its `kind` and a short `reason`:
{_KINDS}
- `uncertain`: true on a dropped stretch that could have belonged in the reel (on topic, a judgment call),
  so the creator looks at it before it is gone. Never leave out a stretch like that without it.
- Footage without speech is accounted for scene by scene (the index lists where the picture changes): a scene
  has a piece in the reel or is dropped with a reason. A whole clip that does not fit is one dropped stretch.
- Pauses between words need no entry: reelcut marks them itself.
- A line the creator said more than once, all of it each time, is a group of takes: every time it is said,
  which one is in the reel, and why that one. The takes that are not in the reel are marked as repeats
  for you; drop one yourself only to give it another kind. A false start that is said again right after is
  no group: it is dropped as "retake".
"""

_WRITE_TALK = """Talking with the creator:
- Everything you write for the creator (`reply`, `title`, `concept`, `notes`, every `reason`) appears inside a
  compact editor, where long text gets in the way. Write in the creator's language, plainly, without headings,
  lists or timestamps.
- `reply`: one or two short sentences, about 30 words at most: the gist of the story you built. Mention weak or
  missing footage only if the creator has to do something about it.
- `title`: the reel's name, 2-5 words. `concept`: one sentence. Every `reason`: a few words.
- `notes` stays empty unless the creator has to act on something: a shot that is missing to tell the story,
  footage too weak to use. Then one short sentence.
- `ig_caption` and `hashtags` in the brief's language, natural, not spammy (5-10 hashtags).
"""

_CHANGE_JOB = """The reel already has an edit, and the creator may have changed it by hand. You are shown the edit as it
is now, with what is out of the reel and why, and you change it by calling tools.
You never write the plan out again.
"""

_CHANGE_HOW = """Changing the edit:
- Change what the creator's message asks for (in a review: what does not work on screen) and nothing else.
  Whatever you do not touch stays exactly as it is, so there is nothing to copy and nothing to give back.
- Every segment, text, layer and sound in the edit has an id (s3, t1, l2, a1), and so does every stretch that
  is out of the reel (d1) and every line said more than once (g1). The tools take those ids. The tools call
  an overlay a text. What you add gets its id in the tool's answer.
- Take a stretch out of the reel with `drop`, which says why it goes, and the creator sees that reason. Put a
  dropped stretch back with `bring_back`, and switch to another take of a line with `choose_take`. Speech that
  leaves the reel in any other way (a segment trimmed shorter) is shown to the creator
  as something you did not decide about.
- A segment's `start` and `end` are seconds of its source clip, and so are the stretches you drop. A text's
  `start` and `end`, the `at` of a layer or a sound, the music's level points and `cover_time` are
  seconds of the reel as it is when the tool runs.
- Texts, layers, sounds, the music's level points and the cover frame follow the picture under them by
  themselves when segments change, and what sat on a stretch that left the reel goes with it.
- The polish of the reel (texts, zoom, transitions, looks, layers, sounds, music, the voice clean-up,
  subtitles) is the creator's. Leave it exactly as it is, and use its tools only when the creator asks for that
  change in so many words; each of those tools says how to use it well. When a change to the segments also
  calls for retiming a text, change the segments first: after your tool calls you are shown the edit as it
  then is, with the time of every item on the reel.
- A cut you set on a segment whose sound is kept is moved out of the middle of a word for you. Cuts you do not
  touch stay exactly where the creator put them.
- Call as many tools at once as the change needs. When a tool answers that it could not do something, that call
  changed nothing: correct it, or tell the creator what could not be done.
- When the edit is as it should be, stop calling tools and write your message to the creator.

Talking with the creator:
- Everything you write for the creator (your message, `concept`, `notes`, every `reason`) appears inside a
  compact editor, where long text gets in the way. The creator sees the edit itself, so never walk through it
  shot by shot. Write in the creator's language, plainly, without headings, lists or timestamps,
  and without ids: the creator does not see them.
- Your message: one or two short sentences, about 30 words at most: the gist of what you did. Say what you could
  not do (e.g. the footage lacks a shot) only when there is something to say.
- `reason`: a few words on each segment you add and each stretch you drop. Rewrite `concept` only when the story
  the edit tells changed.
- When the creator only asks a question or gives feedback that needs no change, call no tool and answer in up to
  three short sentences.
"""

SYSTEM = "\n".join([_INTRO, "Your job: choose the moments for the best possible Reel for this brief, and account for "
                               "all of the footage.\n", _SELECT, _ACCOUNT, _WRITE_TALK])   # the first edit, and openings
SYSTEM_EDIT = "\n".join([_INTRO, _CHANGE_JOB, _SELECT, _ACCOUNT, _CHANGE_HOW])           # changes to an edit that exists


def _client() -> anthropic.Anthropic:
    return machine.client()   # the key pasted in the app, or the environment's, or `ant auth login`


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


def _brief_text(brief: str, target_len: Optional[float], images: Optional[List[str]] = None,
                sounds: Optional[Dict[str, float]] = None, template: Optional[dict] = None) -> str:
    length = f"Target length: about {target_len:.0f} seconds." if target_len else (
        "Target length: whatever serves the idea best, usually 15-45 seconds."
    )
    pics = ("\n\nUploaded images (for `layers` of kind \"image\", only when the creator asks): " + ", ".join(images)) if images else ""
    heard = ("\n\nUploaded sounds (for `sounds`, only when the creator asks): "
             + ", ".join(f"{n} ({d:.1f}s)" for n, d in sounds.items())) if sounds else ""
    kind = ("\n\n" + templates.prompt_text(template)) if template else ""
    return f"# Creator's brief\n\n{brief}\n\n{length}{pics}{heard}{kind}"


def _system(profile_text: str, text: str = SYSTEM) -> List[dict]:
    blocks = [{"type": "text", "text": text}]
    if profile_text:
        blocks.append({"type": "text", "text": (
            "# This creator's editing style (learned from their past reels)\n\n" + profile_text +
            "\n\nFollow this style by default. The current brief and the creator's requests win when they conflict.")})
    return blocks


def _check(resp) -> None:
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request.")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("The answer was cut off (max_tokens). Try a shorter target length.")


def _call(content: List[dict], profile_text: str = "", fmt=Selection, effort: str = "high",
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
    _check(resp)
    if resp.parsed_output is None:
        raise RuntimeError("Claude did not return a valid answer.")
    return resp.parsed_output


def _edit(content: List[dict], editor: Editor, profile_text: str = "", effort: str = "high",
          progress: Optional[Callable[[str], None]] = None) -> str:
    """Claude changes the edit with tools: it calls them, is told what each one did and shown the
    edit as it then is, and goes on until it has nothing more to change. Returns its message to
    the creator. A question is answered in the first round, with no tool called.

    The tools' inputs are a few short fields, so they are not streamed eagerly: each one arrives
    whole, and the Editor checks it against the plan's own models before anything changes."""
    client = _client()
    messages: List[dict] = [{"role": "user", "content": content}]
    said, told = "", set()

    def tell(stage: str) -> None:
        if progress and stage not in told:
            told.add(stage)
            progress(stage)

    for _ in range(MAX_ROUNDS):
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            system=_system(profile_text, SYSTEM_EDIT),
            tools=TOOLS,
            output_config={"effort": effort},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=messages,
        ) as stream:
            for event in stream:
                if event.type == "content_block_delta" and event.delta.type == "text_delta":
                    tell("writing")
            resp = stream.get_final_message()
        _check(resp)  # before any tool runs: a reply that was cut off can end in half a tool call
        said = "".join(b.text for b in resp.content if b.type == "text").strip() or said
        calls = [b for b in resp.content if b.type == "tool_use"]
        if not calls:
            return said
        tell("editing")
        told.discard("writing")  # what it wrote before the tools was not its last word
        done = editor.done
        results: List[dict] = []
        for call in calls:
            text, failed = editor.run(call.name, call.input)
            results.append({"type": "tool_result", "tool_use_id": call.id, "content": text, **({"is_error": True} if failed else {})})
        if editor.done > done:
            editor.settle()   # what the round left undecided is marked, and shown as such
            results.append({"type": "text", "text": "# The edit as it is now\n\n" + editor.listing()})
        messages.append({"role": "assistant", "content": resp.content})
        messages.append({"role": "user", "content": results})
    raise RuntimeError(f"Claude did not finish the edit in {MAX_ROUNDS} rounds.")


def _revision(reply: str, editor: Editor, plan: EditPlan, index: dict, images: Optional[List[str]],
              sounds: Optional[Dict[str, float]]) -> Revision:
    """What Claude's operations came to: its message, and the new plan when there is one. The
    clean-up is the one a save from the editor gets: no cut is moved here (the cuts Claude set
    were moved out of words as it set them)."""
    if not editor.done:
        return Revision(reply=reply or "לא שיניתי את העריכה.", changed=False, plan=plan)
    new = decisions.settle(sanitize(editor.plan, index, snap=False, images=images, sounds=sounds), index)
    changed = new.model_dump() != decisions.settle(plan.model_copy(deep=True), index).model_dump()
    return Revision(reply=reply or ("העריכה עודכנה." if changed else "לא שיניתי את העריכה."), changed=changed,
                    plan=new if changed else plan)


def plan_from(sel: Selection, index: dict, images: Optional[List[str]] = None,
              sounds: Optional[Dict[str, float]] = None, template: Optional[dict] = None) -> EditPlan:
    """The edit plan of Claude's choice of moments: its pieces in order, with every polish field at its
    default (cuts, no texts, no music points, no subtitles: most reels are finished in CapCut, which makes
    its own; they are one switch away in the polish), and the cover frame in the middle of the opening.
    Then the decisions are made whole. A part of the video type is kept only when it is one of `template`'s."""
    clips = index["clips"]
    parts = templates.part_names(template)
    segs = [Segment(clip_id=k.clip_id, start=k.start, end=k.end, role=k.role, part=templates.known(k.part, parts),
                    reframe=k.reframe, keep_audio=k.keep_audio and bool(clips.get(k.clip_id, {}).get("has_audio", True)),
                    speed=1.0, reason=k.reason) for k in sel.keep]
    dropped = [Dropped(clip_id=d.clip_id, start=d.start, end=d.end, kind=d.kind, reason=d.reason, uncertain=d.uncertain, by="claude")
               for d in sel.dropped]
    takes = [TakeGroup(line=t.line, takes=t.takes, chosen=t.chosen, reason=t.reason) for t in sel.takes]
    plan = EditPlan(title=sel.title, concept=sel.concept, segments=segs, overlays=[], captions=False, music_mood=None,
                    ig_caption=sel.ig_caption, hashtags=sel.hashtags, cover_time=0.0, notes=sel.notes,
                    dropped=dropped, takes=takes)
    plan = sanitize(plan, index, images=images, sounds=sounds)
    if plan.segments:
        plan.cover_time = round(min(plan.timeline()[0][1] / 2, max(0.0, plan.duration() - 0.1)), 2)
    return decisions.settle(plan, index)


def make_plan(index: dict, brief: str, target_len: Optional[float] = None, profile_text: str = "",
              progress: Optional[Callable[[str], None]] = None, images: Optional[List[str]] = None,
              sounds: Optional[Dict[str, float]] = None, template: Optional[dict] = None) -> Revision:
    """The first edit. `template`: the reel's video type (templates.py), or None."""
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, images, sounds, template)},
        {"type": "text", "text": (
            "Choose the moments: what goes into the reel, in order, and what of the footage stays out and why. In `reply`, "
            "tell the creator in one or two short sentences what story you built; mention weak or missing footage only if "
            "they need to do something about it.")},
    ]
    sel: Selection = _call(content, profile_text, fmt=Selection, progress=progress)
    plan = plan_from(sel, index, images=images, sounds=sounds, template=template)
    if not plan.segments:
        raise RuntimeError("Claude did not choose any moment of the footage that exists.")
    return Revision(reply=sel.reply, changed=True, plan=plan)


def _chat_text(chat: List[dict]) -> str:
    lines = []
    for m in chat[-16:]:
        who = "Creator" if m.get("role") == "user" else "You (editor)"
        lines.append(f"{who}: {m.get('text', '')}")
    return "\n".join(lines)


EDIT_HEADING = "# The edit as it is now"


def revise_plan(index: dict, brief: str, plan: EditPlan, instruction: str, target_len: Optional[float] = None,
                chat: Optional[List[dict]] = None, profile_text: str = "",
                progress: Optional[Callable[[str], None]] = None, images: Optional[List[str]] = None,
                sounds: Optional[Dict[str, float]] = None, template: Optional[dict] = None) -> Revision:
    """Claude answers the creator's message: with operations on the edit when it asks for a change
    (only what they name changes), with words alone when it is a question."""
    editor = Editor(plan, index, images, sounds, parts=templates.part_names(template))
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, images, sounds, template)},
    ]
    if chat:
        content.append({"type": "text", "text": "# Conversation so far\n\n" + _chat_text(chat)})
    content += [
        {"type": "text", "text": EDIT_HEADING + " (it may include manual edits the creator made in the editor)\n\n" + editor.listing()},
        {"type": "text", "text": (
            "# The creator's new message\n\n" + instruction +
            "\n\nIf it asks for changes, make them with the tools, changing only what is needed. "
            "If it is only a question, answer it and call no tool.")},
    ]
    reply = _edit(content, editor, profile_text, progress=progress)
    return _revision(reply, editor, plan, index, images, sounds)


REVIEW_BRIEF = """# Review of the rendered preview

Above are frames from the RENDERED preview of the edit: exactly what a viewer sees, after the 9:16 crop. Each frame
is labelled with its output time and shot number; shot number 3 is the segment with the id s3.

Check the choice of moments like a senior editor before it goes to the creator:
- The opening: does the first second hook? If a stronger moment is in the footage, also among what was dropped,
  open on it.
- The story: does anything drag, repeat or stray from the idea? Does the ending land? Is a moment the story needs
  among the dropped stretches?
- Takes: is the take in the reel the best one of each line said more than once?
- The video type, when there is one: does each piece serve its part, in the template's order? A required part with
  nothing in it that the footage (also what was dropped) could fill?
- Shots: blurry, dark, or a weak frame? Trim, drop or replace them using the footage index.
- Framing: is the subject cut off or off-centre after the crop? Fix with `reframe` (left/center/right/auto), or "fit"
  when what matters is wider than the vertical frame.
- The polish (texts, zoom, transitions, layers, music, sounds) is the creator's: leave it as it is.

Fix only real problems, with the tools; do not redo an edit that works. If you changed something, say in one or two
short sentences what you fixed. If the edit is good as it is, call no tool and say so in one short sentence."""


def review_plan(index: dict, brief: str, plan: EditPlan, sheets: List[str], target_len: Optional[float] = None,
                profile_text: str = "", progress: Optional[Callable[[str], None]] = None,
                images: Optional[List[str]] = None,
                sounds: Optional[Dict[str, float]] = None, template: Optional[dict] = None) -> Revision:
    """Claude looks at frames of the rendered preview and fixes what does not work on screen."""
    editor = Editor(plan, index, images, sounds, parts=templates.part_names(template))
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, images, sounds, template)},
        {"type": "text", "text": EDIT_HEADING + "\n\n" + editor.listing()},
        {"type": "text", "text": "# Frames of the rendered preview"},
    ]
    for sheet in sheets[:10]:
        content.append(_image_block(sheet))
    content.append({"type": "text", "text": REVIEW_BRIEF})
    reply = _edit(content, editor, profile_text, progress=progress)
    return _revision(reply, editor, plan, index, images, sounds)


HOOKS_BRIEF = """# Three alternative openings

Propose exactly 3 clearly different openings for this reel, for the creator to choose from. Each replaces the
current opening (the leading 'hook' segments) and nothing else; the rest of the edit stays as it is.
- Each option: 1-2 pieces of the footage (together at most ~3 seconds), cut on word boundaries when speech is kept,
  and a short hook text shown over them (`text`, at most ~6 words; an empty string when the shot speaks for itself).
- Make them different in kind, e.g. the strongest spoken line, the most striking visual, a teaser of the payoff,
  a question on screen. An opening may reuse a moment that also appears later in the reel (a teaser), or one that
  was dropped.
- `title` (2-4 words) and `why` (at most 10 words) in the creator's language."""


def hook_options(index: dict, brief: str, plan: EditPlan, target_len: Optional[float] = None,
                 profile_text: str = "", progress: Optional[Callable[[str], None]] = None,
                 template: Optional[dict] = None) -> HookOptions:
    """Three other openings, for the creator to choose from. Claude names the pieces; the code makes
    them opening shots (with the polish at its defaults) and the hook text. With a video type, they
    are its first part."""
    parts = templates.part_names(template)
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, template=template)},
        {"type": "text", "text": EDIT_HEADING + "\n\n" + Editor(plan, index, parts=parts).listing()},
        {"type": "text", "text": HOOKS_BRIEF},
    ]
    res: HookIdeas = _call(content, profile_text, fmt=HookIdeas, effort="medium", progress=progress)
    good = []
    for idea in res.options:
        segs = [Segment(clip_id=x.clip_id, start=x.start, end=x.end, role="hook", reframe="auto", keep_audio=x.keep_audio,
                        speed=1.0, reason=idea.title) for x in idea.pieces]
        probe = sanitize(EditPlan(title="", concept="", segments=segs, overlays=[], captions=False,
                                  music_mood=None, ig_caption="", hashtags=[], cover_time=0, notes=""), index)
        if not probe.segments:
            continue
        head = probe.segments[:2]
        for seg in head:
            seg.role = "hook"
            seg.part = parts[0] if parts else None
        text = " ".join(idea.text.split())
        length = sum(seg.out_duration() for seg in head)
        overlay = TextOverlay(text=text, start=0.0, end=round(max(0.8, min(2.5, length)), 2), position="top",
                              style="hook", animation="pop") if text else None
        good.append(HookOption(title=idea.title, why=idea.why, segments=head, overlay=overlay))
    return HookOptions(reply=res.reply, options=good[:3])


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
    over = []
    was = plan.duration()
    for layer in new.layers:  # what was over the old opening goes with it; the rest stays on its footage
        if layer.kind == "image" and layer.at <= 0.05 and layer.at + layer.out_duration() >= was - 0.05:
            layer.at, layer.end = 0.0, layer.end + shift  # an image over the whole reel stays over the whole reel
            over.append(layer)
        elif layer.at >= old_len - 0.05:
            layer.at += shift
            over.append(layer)
    new.layers = over
    heard = []
    for snd in new.sounds:  # an effect of the old opening goes with it; what is heard past it stays, the rest moves along
        if snd.at >= old_len - 0.05:
            snd.at += shift
        elif snd.at + snd.out_duration() <= old_len + 0.05:
            continue
        heard.append(snd)
    new.sounds = heard
    new.cover_time = max(0.0, new.cover_time + shift) if new.cover_time >= old_len else new.cover_time
    # the creator chose this opening: what the old one said is out by their choice
    return decisions.settle(sanitize(new, index, keep=plan), index, before=plan, who="creator")


def _place_layers(plan: EditPlan, clips: dict, images: Optional[List[str]]) -> None:
    """Layers that can be shown, each on its moment of the reel. A layer that names the footage it
    goes over (`over_clip`, `over_time`: how Claude places one) gets its `at` from there. Everything
    is kept inside the reel."""
    total = plan.duration()
    if not plan.segments or total <= 0:
        plan.layers = []
        return
    good = []
    for layer in plan.layers:
        if layer.kind == "image":
            layer.image = Path(layer.image or "").name
            if not layer.image or (images is not None and layer.image not in images):
                continue
            layer.clip_id, layer.start, layer.end = "", 0.0, min(600.0, max(LAYER_MIN, layer.end - layer.start))
        else:
            c = clips.get(layer.clip_id)
            if c is None:
                continue
            layer.image = ""
            layer.start = max(0.0, min(layer.start, c["duration"] - 0.1))
            layer.end = max(layer.start + 0.1, min(layer.end, c["duration"]))
            if layer.reframe == "track":
                layer.reframe = "auto"
        layer.tidy()
        if layer.over_clip and layer.over_time is not None:
            t = moment(plan, layer.over_clip, layer.over_time)
            layer.at = t if t is not None else layer.at
        layer.over_clip = layer.over_time = None
        if fit_layer(layer, total):
            good.append(layer)
    plan.layers = good[:MAX_LAYERS]


def _place_sounds(plan: EditPlan, sounds: Optional[Dict[str, float]]) -> None:
    """Sounds that can be heard, each on its moment of the reel. As with layers: a sound that names
    the footage it starts over (`over_clip`, `over_time`) gets its `at` from there. Everything is
    kept inside the reel."""
    total = plan.duration()
    if not plan.segments or total <= 0:
        plan.sounds = []
        return
    good = []
    for s in plan.sounds:
        s.file = Path(s.file or "").name
        if not s.file or (sounds is not None and s.file not in sounds):
            continue
        s.tidy(sounds.get(s.file) if sounds else None)
        if s.over_clip and s.over_time is not None:
            t = moment(plan, s.over_clip, s.over_time)
            s.at = t if t is not None else s.at
        s.over_clip = s.over_time = None
        s.at = round(max(0.0, s.at), 3)
        if s.fit(total):
            good.append(s)
    plan.sounds = good[:MAX_SOUNDS]


def _follow_music(plan: EditPlan, keep: EditPlan) -> None:
    """The music's level points stay on the picture that was under them in `keep`, wherever that
    picture is now (a quiet stretch under a talking shot stays under it)."""
    if not plan.music_levels or not keep.segments or not plan.segments:
        return
    end = keep.duration()
    for p in plan.music_levels:
        if p.t >= end - 0.05:   # a point on the reel's last moment stays on its last moment
            p.t = plan.duration()
            continue
        i, cid, src = on_screen(keep, p.t)
        t = moment(plan, cid, src, near=i)
        if t is None:  # that moment was trimmed away: the nearest edge of the footage that is left of it
            tl = plan.timeline()
            edges = [(s.start - src if src < s.start else src - s.end, tl[k][0] + (0.0 if src < s.start else tl[k][1]))
                     for k, s in enumerate(plan.segments) if s.clip_id == cid]
            t = min(edges)[1] if edges else None
        p.t = t if t is not None else p.t


def sanitize(plan: EditPlan, index: dict, snap: bool = True, keep: Optional[EditPlan] = None,
             images: Optional[List[str]] = None, sounds: Optional[Dict[str, float]] = None) -> EditPlan:
    """Fix what can be slightly wrong: unknown clips, out-of-range values, and (snap=True, for
    a plan Claude wrote) cuts that fall in the middle of a word. Manual edits use snap=False.

    `keep`: the plan this one was made from by swapping some of its shots (a new opening). In- and
    out-points that already exist there are left exactly as they are, and the music's level points
    stay on the picture that was under them.
    `images`: the names of the uploaded images; a layer that shows any other image is dropped
    (None: not checked).
    `sounds`: {file name: seconds} of the project's sounds; a sound from any other file is dropped
    (None: not checked)."""
    clips = index["clips"]
    kept_in = {(s.clip_id, round(s.start, 2)) for s in keep.segments} if keep else set()
    kept_out = {(s.clip_id, round(s.end, 2)) for s in keep.segments} if keep else set()
    good = []
    for seg in plan.segments:
        c = clips.get(seg.clip_id)
        if c is None:
            continue
        if c.get("photo") and snap and keep is None and seg.zoom == "none" and "zoom" not in seg.model_fields_set:
            # a photo Claude placed without a word about its zoom gets a slow push-in, so that it does not stand still
            seg.zoom = "in"
            if "zoom_amount" not in seg.model_fields_set:
                seg.zoom_amount = PHOTO_ZOOM
        tidy_segment(seg, c)
        if snap and seg.keep_audio:
            snap_cuts(seg, c, start=(seg.clip_id, round(seg.start, 2)) not in kept_in,
                      end=(seg.clip_id, round(seg.end, 2)) not in kept_out)
        good.append(seg)
    plan.segments = good
    total = plan.duration()
    for o in plan.overlays:
        o.start = max(0.0, o.start)
        o.end = min(o.end, total)
        o.tidy()
    plan.overlays = [o for o in plan.overlays if o.start < total and o.end > o.start]
    _place_layers(plan, clips, images)
    _place_sounds(plan, sounds)
    if keep:
        _follow_music(plan, keep)
    plan.tidy_music()
    plan.cover_time = min(max(0.0, plan.cover_time), max(0.0, total - 0.1))
    return plan
