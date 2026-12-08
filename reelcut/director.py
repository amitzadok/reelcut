"""Claude as the director: footage index + brief -> EditPlan, and changes to an edit that exists.

The first edit comes back as a whole plan (`make_plan`). After that Claude does not write the
plan out again: it changes the edit by calling tools that name the change (`revise_plan`,
`review_plan`), and edits.py carries each one out. What Claude does not name stays as it is."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Callable, Dict, List, Optional

import anthropic

from .analyze import index_as_text
from .edits import PHOTO_ZOOM, TOOLS, Editor, fit_layer, moment, on_screen, snap_cuts, tidy_segment
from .plan import LAYER_MIN, MAX_LAYERS, MAX_SOUNDS, EditPlan, HookOption, HookOptions, Revision, TextOverlay

MODEL = "claude-opus-5-5"
MAX_IMAGES = 90  # API allows up to 100 images per request
MAX_ROUNDS = 10  # requests in one revision: in each one Claude calls tools, then reads what they did

_INTRO = """You are a senior short-form video editor who cuts Instagram Reels.
You receive (1) an index of the creator's raw footage: transcripts with timestamps, scene changes,
silences, quality warnings, and contact sheets of frames labelled "<clip id> <seconds>s";
and (2) the creator's brief: the idea behind the video.
"""

_CRAFT = """Editing principles:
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
- Photos: a clip marked PHOTO in the footage list is a still picture without sound; any stretch of it shows
  the same picture. Use it like B-roll, 1.5-4s of it, as a shot of its own or as a layer over speech. A photo
  that stands still looks dead, so give it a slow move: zoom "in" or "out" with `zoom_amount` 1.08-1.2 and
  `zoom_x` / `zoom_y` on its subject; when photos follow each other, alternate "in" and "out". Leave a photo
  without a zoom only where the creator took its zoom away.
- Source times must lie inside the clip's duration. Segments play in the order they are listed.
- Overlay times are on the OUTPUT timeline. Keep overlays short (max ~6 words) and in the language of
  the brief. Do not duplicate what the subtitles already say.
- Set `captions` true when speech carries the story.
- Write `ig_caption` and `hashtags` in the brief's language, natural, not spammy (5-10 hashtags).
- `notes` stays empty unless the creator has to act on something: a shot that is missing to tell the story,
  footage too weak to use. Then one short sentence.

The means of an edit (use with taste; restraint looks professional):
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
  "keys" is a zoom that changes during the shot, through the points in `zooms` (`t` = second of the source clip,
  `v` = how close, 1 = not zoomed): use it when the creator asks for a zoom on a word or on a moment, with a
  quick move in just before the word (about 0.12s), the same `v` at the word's start and end, and a move back out
  after it (about 0.2s); take the word's times from the transcript. Zoom points the creator placed in the editor
  are theirs: leave them alone unless the creator asks to change the zoom of that shot; zoom "none" takes them away.
- `look`: one consistent look for the whole reel (or "none"); do not mix looks without a reason.
- `volume`: lower (e.g. 0.3) for ambient sound under speech or music; 1.0 otherwise.
- `levels`: points the creator draws on a shot's sound in the editor (a fade, a dip). Leave them alone, and leave
  the list empty on shots you add. Change them only when the creator asks for a change in that shot's sound.
- `layers`: footage shown OVER the main picture while the segments underneath, and their sound, keep playing.
  This is how B-roll goes over speech: the creator keeps talking and the viewer sees what they are talking about.
  When the footage has shots that show what is being said, cover parts of a long talking shot with them: 1.5-4s
  each, starting on the words they illustrate, from footage that is not used as a segment at that moment. Leave
  the speaker on screen for the hook's first second, for the emotional moments and for most of a talking reel;
  a reel with no fitting footage has no layers. A layer takes its picture from `clip_id` `start`-`end`; its own
  sound stays off (`keep_audio` false) unless that sound matters. Say where a new layer appears with `over_clip`
  and `over_time`: the clip id and the second (source time, from the transcript) of the MAIN footage that is on
  screen at that moment; `at` is then worked out for you. `size` 1.0 covers the frame. A smaller `size` makes a
  window inside the picture, with its middle at `x`, `y` (e.g. the speaker in a corner over a screen recording);
  use that only when the brief or the creator asks for it. Layers already in the edit were placed by the creator
  or agreed with them: leave them alone unless asked to change them; they follow the footage under them by
  themselves when segments are trimmed or reordered. `kind` "image" shows an uploaded image (a logo),
  only when the creator asks for it and only an image named in the list of uploaded images; its `end` is how many
  seconds it stays (`at` 0 with `end` 600 keeps it over the whole reel).
- Overlay `animation`: "pop" for punchy hooks, "fade" for calm text, "slide" for labels.
- An overlay normally sits where its `position` says and looks as its `style` does; leave `x`, `y`, `color`,
  `box` and `font` null and `size` 1. Set them only when the creator asks, or when the contact sheets show that
  the usual place would cover a face or the thing the shot is about: `x`, `y` put the middle of the text anywhere
  in the frame (0,0 = top-left, 1,1 = bottom-right; keep `y` between 0.12 and 0.75, the part Instagram leaves
  clear), `size` makes the letters smaller or larger (0.4-3), `color` and `box` take "#RRGGBB" (`box` "none" =
  letters with an outline and no box). Where the creator placed or styled a text by hand, keep their values.
- `fade_in` / `fade_out`: gentle start/end; use fade_out for calm endings.
- `music_start` and `music_levels` belong to the music track the creator added in the editor; you cannot hear it.
  Leave both as they are. Change them only when the creator asks: `music_start` is the second of the
  song that plays when the reel starts, and `music_levels` are points along the reel (`t` = second of the reel,
  `v` = 0-2 of the music's level, straight lines between them), e.g. two points that bring the music down before
  a part and two that bring it back after. The music already goes quieter by itself while someone speaks. The
  points follow the footage under them by themselves when segments are trimmed or reordered.
- `sounds`: sound effects and voice-over that are heard on top of the reel, from sound files the creator uploaded
  or recorded in the editor; you cannot hear them. Leave every sound as it is: it follows the footage under it by
  itself when segments are trimmed or reordered. Add, move or remove a sound only when the
  creator asks, and use only a `file` named in the list of uploaded sounds. Say where a new sound starts with
  `over_clip` and `over_time`, as for a layer (a whoosh on the cut into a shot: that shot's clip and its in-point).
  `kind` "voice" is narration the creator recorded: the music goes quieter under it, as it does under speech.
- `clean_voice` and `even_voice` are switches of the voice clean-up; you cannot hear the footage, so leave both
  as they are. Turn one on or off only when the creator asks (noise, hiss or hum behind the voice: `clean_voice`;
  one clip quieter or louder than the others: `even_voice`).
"""

_WRITE_JOB = """Your job: write an edit plan that turns this footage into the best possible Reel for that brief.
"""

_WRITE_TALK = """Talking with the creator:
- Everything you write for the creator (`reply`, `title`, `concept`, `notes`, each shot's `reason`, hook titles) appears
  inside a compact editor, next to the timeline, where long text gets in the way. The creator sees the edit
  itself, so never walk through it shot by shot. Write in the creator's language, plainly, without headings,
  lists or timestamps.
- `reply`: one or two short sentences, about 30 words at most: the gist of what you did. Say what you could
  not do (e.g. the footage lacks a shot) only when there is something to say.
- `title`: the reel's name, 2-5 words. `concept`: one sentence. `reason`: a few words per shot.
"""

_CHANGE_JOB = """The reel already has an edit, and the creator may have changed it by hand in the editor. You are shown
the edit as it is now, and you change it by calling tools. You never write the plan out again.
"""

_CHANGE_HOW = """Changing the edit:
- Change what the creator's message asks for (in a review: what does not work on screen) and nothing else.
  Whatever you do not touch stays exactly as it is, so there is nothing to copy and nothing to give back.
- Every segment, text, layer and sound in the edit has an id (s3, t1, l2, a1), and the tools take those ids.
  The tools call an overlay a text. What you add gets its id in the tool's answer.
- A segment's `start` and `end`, and its zoom and level points, are seconds of its source clip. A text's `start`
  and `end`, the `at` of a layer or a sound, the music's level points and `cover_time` are seconds of the reel as
  it is when the tool runs.
- Texts, layers, sounds, the music's level points and the cover frame follow the picture under them by themselves
  when segments are trimmed, moved, added or removed, and what sat on a removed segment goes with it. So when a
  change to the segments also calls for placing or retiming texts, change the segments first: after your tool
  calls you are shown the edit as it then is, with the time of every item on the reel, and you set the texts from
  that. A layer or a sound you add is best placed with `over_clip` and `over_time`, which name the footage under it.
- A cut you set on a segment whose sound is kept is moved out of the middle of a word for you. Cuts you do not
  touch stay exactly where the creator put them.
- Call as many tools at once as the change needs. When a tool answers that it could not do something, that call
  changed nothing: correct it, or tell the creator what could not be done.
- When the edit is as it should be, stop calling tools and write your message to the creator.

Talking with the creator:
- Everything you write for the creator (your message, `concept`, `notes`, each segment's `reason`) appears inside
  a compact editor, next to the timeline, where long text gets in the way. The creator sees the edit itself, so
  never walk through it shot by shot. Write in the creator's language, plainly, without headings, lists or
  timestamps, and without ids: the creator does not see them.
- Your message: one or two short sentences, about 30 words at most: the gist of what you did. Say what you could
  not do (e.g. the footage lacks a shot) only when there is something to say.
- `reason`: a few words on each segment you add. Rewrite `concept` only when the story the edit tells changed.
- When the creator only asks a question or gives feedback that needs no change, call no tool and answer in up to
  three short sentences.
"""

SYSTEM = "\n".join([_INTRO, _WRITE_JOB, _CRAFT, _WRITE_TALK])        # the first edit, and openings to choose from
SYSTEM_EDIT = "\n".join([_INTRO, _CHANGE_JOB, _CRAFT, _CHANGE_HOW])   # changes to an edit that exists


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


def _brief_text(brief: str, target_len: Optional[float], images: Optional[List[str]] = None,
                sounds: Optional[Dict[str, float]] = None) -> str:
    length = f"Target length: about {target_len:.0f} seconds." if target_len else (
        "Target length: whatever serves the idea best, usually 15-45 seconds."
    )
    pics = ("\n\nUploaded images (for `layers` of kind \"image\", only when the creator asks): " + ", ".join(images)) if images else ""
    heard = ("\n\nUploaded sounds (for `sounds`, only when the creator asks): "
             + ", ".join(f"{n} ({d:.1f}s)" for n, d in sounds.items())) if sounds else ""
    return f"# Creator's brief\n\n{brief}\n\n{length}{pics}{heard}"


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
            results.append({"type": "text", "text": "# The edit as it is now\n\n" + editor.listing()})
        messages.append({"role": "assistant", "content": resp.content})
        messages.append({"role": "user", "content": results})
    raise RuntimeError(f"Claude did not finish the edit in {MAX_ROUNDS} rounds.")


def _revision(reply: str, editor: Editor, plan: EditPlan, index: dict, images: Optional[List[str]],
              sounds: Optional[Dict[str, float]]) -> Revision:
    """What Claude's operations came to: its message, and the new plan when there is one. The
    clean-up is the one a save from the editor gets: no cut is moved here (the cuts Claude set
    were moved out of words as it set them)."""
    new = sanitize(editor.plan, index, snap=False, images=images, sounds=sounds) if editor.done else plan
    changed = editor.done > 0 and new.model_dump() != plan.model_dump()
    return Revision(reply=reply or ("העריכה עודכנה." if changed else "לא שיניתי את העריכה."), changed=changed,
                    plan=new if changed else plan)


def make_plan(index: dict, brief: str, target_len: Optional[float] = None, profile_text: str = "",
              progress: Optional[Callable[[str], None]] = None, images: Optional[List[str]] = None,
              sounds: Optional[Dict[str, float]] = None) -> Revision:
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, images, sounds)},
        {"type": "text", "text": (
            "Write the edit plan. In `reply`, tell the creator in one or two short sentences what story you built; "
            "mention weak or missing footage only if they need to do something about it.")},
    ]
    rev = _call(content, profile_text, progress=progress)
    rev.changed = True
    rev.plan = sanitize(rev.plan, index, images=images, sounds=sounds)
    return rev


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
                sounds: Optional[Dict[str, float]] = None) -> Revision:
    """Claude answers the creator's message: with operations on the edit when it asks for a change
    (only what they name changes), with words alone when it is a question."""
    editor = Editor(plan, index, images, sounds)
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, images, sounds)},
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

Above are frames from the RENDERED preview of the edit: exactly what a viewer sees, after the 9:16 crop, with
subtitles and on-screen texts burned in. Each frame is labelled with its output time and shot number; shot
number 3 is the segment with the id s3.

Check the edit like a senior editor before it goes to the creator:
- Framing: is the subject cut off or off-centre after the crop? Fix with `reframe` (left/center/right/auto),
  or "fit" when what matters is wider than the vertical frame.
  On a zoomed shot, a subject that the zoom cuts off is fixed by moving `zoom_x` / `zoom_y` onto it or by a smaller
  `zoom_amount`.
- Texts: unreadable, too long, covering a face or the subtitles, or shown over the wrong shot? Move, shorten or retime them.
- Layers: one that hides what matters, shows the wrong thing for the words under it, or is too short to read? Move,
  shorten or remove it.
- Shots: blurry, dark, or a weak opening frame? Trim or replace them using the footage index.
- Rhythm and story: does the first second hook, does anything drag, does the ending land?

Fix only real problems, with the tools; do not redo an edit that works. If you changed something, say in one or two
short sentences what you fixed. If the edit is good as it is, call no tool and say so in one short sentence."""


def review_plan(index: dict, brief: str, plan: EditPlan, sheets: List[str], target_len: Optional[float] = None,
                profile_text: str = "", progress: Optional[Callable[[str], None]] = None,
                images: Optional[List[str]] = None,
                sounds: Optional[Dict[str, float]] = None) -> Revision:
    """Claude looks at frames of the rendered preview and fixes what does not work on screen."""
    editor = Editor(plan, index, images, sounds)
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, images, sounds)},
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
    return sanitize(new, index, keep=plan)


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
