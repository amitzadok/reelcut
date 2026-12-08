"""Claude as the director: footage index + brief -> EditPlan (and revisions)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Callable, Dict, List, Optional

import anthropic

from .analyze import index_as_text
from .plan import LAYER_MIN, MAX_LAYERS, MAX_SOUNDS, EditPlan, HookOption, HookOptions, Revision, TextOverlay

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
- Photos: a clip marked PHOTO in the footage list is a still picture without sound; any stretch of it shows
  the same picture. Use it like B-roll, 1.5-4s of it, as a shot of its own or as a layer over speech. A photo
  that stands still looks dead, so give it a slow move: zoom "in" or "out" with `zoom_amount` 1.08-1.2 and
  `zoom_x` / `zoom_y` on its subject; when photos follow each other, alternate "in" and "out". Leave a photo
  without a zoom only where the creator took its zoom away.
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
  "keys" is a zoom that changes during the shot, through the points in `zooms` (`t` = second of the source clip,
  `v` = how close, 1 = not zoomed): use it when the creator asks for a zoom on a word or on a moment, with a
  quick move in just before the word (about 0.12s), the same `v` at the word's start and end, and a move back out
  after it (about 0.2s); take the word's times from the transcript. Zoom points the creator placed in the editor
  come back exactly as they are, unless the creator asks to change the zoom of that shot; to take them away, say
  zoom "none" on the shot (a shot that comes back with no `zoom` at all keeps its points).
- `look`: one consistent look for the whole reel (or "none"); do not mix looks without a reason.
- `volume`: lower (e.g. 0.3) for ambient sound under speech or music; 1.0 otherwise.
- `levels`: points the creator drew on a shot's sound in the editor. Return them exactly as they are on
  every shot you keep, and leave the list empty on shots you add. Change them only when the creator asks
  for a change in that shot's sound.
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
  use that only when the brief or the creator asks for it. Layers already in the plan were placed by the creator
  or agreed with them: return them unchanged, `at` included, unless asked to change them; they follow the footage
  under them by themselves when you trim or reorder segments. `kind` "image" shows an uploaded image (a logo),
  only when the creator asks for it and only an image named in the list of uploaded images; its `end` is how many
  seconds it stays (`at` 0 with `end` 600 keeps it over the whole reel).
- Overlay `animation`: "pop" for punchy hooks, "fade" for calm text, "slide" for labels.
- An overlay normally sits where its `position` says and looks as its `style` does; leave `x`, `y`, `color`,
  `box` and `font` null and `size` 1. Set them only when the creator asks, or when the contact sheets show that
  the usual place would cover a face or the thing the shot is about: `x`, `y` put the middle of the text anywhere
  in the frame (0,0 = top-left, 1,1 = bottom-right; keep `y` between 0.12 and 0.75, the part Instagram leaves
  clear), `size` makes the letters smaller or larger (0.4-3), `color` and `box` take "#RRGGBB" (`box` "none" =
  letters with an outline and no box). Where the creator placed or styled a text by hand, return those values
  as they are.
- `fade_in` / `fade_out`: gentle start/end; use fade_out for calm endings.
- `music_start` and `music_levels` belong to the music track the creator added in the editor; you cannot hear it.
  Return both exactly as they are. Change them only when the creator asks: `music_start` is the second of the
  song that plays when the reel starts, and `music_levels` are points along the reel (`t` = second of the reel,
  `v` = 0-2 of the music's level, straight lines between them), e.g. two points that bring the music down before
  a part and two that bring it back after. The music already goes quieter by itself while someone speaks. The
  points follow the footage under them by themselves when you trim or reorder segments.
- `sounds`: sound effects and voice-over that are heard on top of the reel, from sound files the creator uploaded
  or recorded in the editor; you cannot hear them. Return every sound exactly as it is, `at` included: it follows
  the footage under it by itself when you trim or reorder segments. Add, move or remove a sound only when the
  creator asks, and use only a `file` named in the list of uploaded sounds. Say where a new sound starts with
  `over_clip` and `over_time`, as for a layer (a whoosh on the cut into a shot: that shot's clip and its in-point).
- `clean_voice` and `even_voice` are switches of the voice clean-up; you cannot hear the footage, so return both
  as they are. Turn one on or off only when the creator asks (noise, hiss or hum behind the voice: `clean_voice`;
  one clip quieter or louder than the others: `even_voice`).
  `kind` "voice" is narration the creator recorded: the music goes quieter under it, as it does under speech.

Talking with the creator:
- Everything you write for the creator (`reply`, `title`, `concept`, `notes`, each shot's `reason`, hook titles) appears
  inside a compact editor, next to the timeline, where long text gets in the way. The creator sees the edit
  itself, so never walk through it shot by shot. Write in the creator's language, plainly, without headings,
  lists or timestamps.
- `reply`: one or two short sentences, about 30 words at most: the gist of what you did. Say what you could
  not do (e.g. the footage lacks a shot) only when there is something to say.
- `title`: the reel's name, 2-5 words. `concept`: one sentence. `reason`: a few words per shot.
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


def _brief_text(brief: str, target_len: Optional[float], images: Optional[List[str]] = None,
                sounds: Optional[Dict[str, float]] = None) -> str:
    length = f"Target length: about {target_len:.0f} seconds." if target_len else (
        "Target length: whatever serves the idea best, usually 15-45 seconds."
    )
    pics = ("\n\nUploaded images (for `layers` of kind \"image\", only when the creator asks): " + ", ".join(images)) if images else ""
    heard = ("\n\nUploaded sounds (for `sounds`, only when the creator asks): "
             + ", ".join(f"{n} ({d:.1f}s)" for n, d in sounds.items())) if sounds else ""
    return f"# Creator's brief\n\n{brief}\n\n{length}{pics}{heard}"


def _system(profile_text: str) -> List[dict]:
    blocks = [{"type": "text", "text": SYSTEM}]
    if profile_text:
        blocks.append({"type": "text", "text": (
            "# This creator's editing style (learned from their past reels)\n\n" + profile_text +
            "\n\nFollow this style by default. The current brief and the creator's requests win when they conflict.\n"
            "Where the instructions above say to do something only when the creator asks (a sound, a layer or an image "
            "over the picture, a text placed or styled by hand, the music's points, the voice clean-up), a rule of this "
            "style counts as their asking, in what you make: the first edit and what you add to an edit. Use only "
            "files that are in this reel's lists. A rule is no reason to change what is already in an edit when the "
            "creator did not ask about it.")})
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


def revise_plan(index: dict, brief: str, plan: EditPlan, instruction: str, target_len: Optional[float] = None,
                chat: Optional[List[dict]] = None, profile_text: str = "",
                progress: Optional[Callable[[str], None]] = None, images: Optional[List[str]] = None,
                sounds: Optional[Dict[str, float]] = None) -> Revision:
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, images, sounds)},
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
    rev.plan = sanitize(rev.plan, index, keep=plan, images=images, sounds=sounds) if rev.changed else plan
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
- Layers: one that hides what matters, shows the wrong thing for the words under it, or is too short to read? Move,
  shorten or remove it.
- Shots: blurry, dark, or a weak opening frame? Trim or replace them using the footage index.
- Rhythm and story: does the first second hook, does anything drag, does the ending land?

Fix only real problems; do not redo an edit that works. If you change something, return the full revised plan with
`changed` true and say in `reply`, in one or two short sentences, what you fixed. If the edit is good as it is,
set `changed` false, return the plan unchanged, and say so in one short sentence."""


def review_plan(index: dict, brief: str, plan: EditPlan, sheets: List[str], target_len: Optional[float] = None,
                profile_text: str = "", progress: Optional[Callable[[str], None]] = None,
                images: Optional[List[str]] = None,
                sounds: Optional[Dict[str, float]] = None) -> Revision:
    """Claude looks at frames of the rendered preview and fixes what does not work on screen."""
    content = _footage_blocks(index) + [
        {"type": "text", "text": _brief_text(brief, target_len, images, sounds)},
        {"type": "text", "text": "# Current edit plan\n\n" + json.dumps(plan.model_dump(), ensure_ascii=False, indent=1)},
        {"type": "text", "text": "# Frames of the rendered preview"},
    ]
    for sheet in sheets[:10]:
        content.append(_image_block(sheet))
    content.append({"type": "text", "text": REVIEW_BRIEF})
    rev = _call(content, profile_text, progress=progress)
    rev.plan = sanitize(rev.plan, index, keep=plan, images=images, sounds=sounds) if rev.changed else plan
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
        said = seg.model_fields_set
        olds = [o for o in keep.segments if o.clip_id == seg.clip_id and o.zoom != "none" and o.start < seg.end and seg.start < o.end]
        if not olds:
            continue
        old = max(olds, key=lambda o: min(o.end, seg.end) - max(o.start, seg.start))
        if "zoom" not in said and old.zoom == "keys":  # zoom points are the creator's own work: silence about the zoom keeps them
            seg.zoom = "keys"
        if seg.zoom == "none":
            continue
        for field in ("zoom_amount", "zoom_x", "zoom_y"):
            if field not in said:
                setattr(seg, field, getattr(old, field))
        if seg.zoom == "keys" and "zooms" not in said:
            seg.zooms = [p.model_copy() for o in olds if o.zoom == "keys" for p in o.zooms]


def _carry_text_look(plan: EditPlan, keep: EditPlan) -> None:
    """A revision that says nothing about where a text sits or how it looks keeps what the creator
    gave that text by hand. Texts are matched by their words; a text whose `position` the revision
    changed has been moved, so it lets go of the place it was dragged to."""
    left = list(keep.overlays)
    for o in plan.overlays:
        old = next((k for k in left if k.text.strip() == o.text.strip()), None)
        if old is None:
            continue
        left.remove(old)
        said = o.model_fields_set
        if "x" not in said and "y" not in said and o.position == old.position:
            o.x, o.y = old.x, old.y
        for field in ("size", "color", "box", "font"):
            if field not in said:
                setattr(o, field, getattr(old, field))


def _on_screen(plan: EditPlan, t: float):
    """What the main picture shows at output second `t`: (index of the shot, its clip, the second in that clip)."""
    tl = plan.timeline()
    i = max((k for k, (st, _) in enumerate(tl) if t >= st - 1e-6), default=0)
    s = plan.segments[i]
    return i, s.clip_id, s.start + (t - tl[i][0]) * (s.speed or 1.0)


def _moment(plan: EditPlan, clip_id: str, src: float, near: Optional[int] = None) -> Optional[float]:
    """The output second at which second `src` of clip `clip_id` is on screen, or None when no shot
    shows it. When several shots do, the one closest to shot `near` (else the first)."""
    tl = plan.timeline()
    hits = [k for k, s in enumerate(plan.segments) if s.clip_id == clip_id and s.start - 0.01 <= src <= s.end + 0.01]
    if not hits:
        return None
    k = min(hits, key=lambda k: abs(k - near)) if near is not None else hits[0]
    s = plan.segments[k]
    return tl[k][0] + min(max((src - s.start) / (s.speed or 1.0), 0.0), tl[k][1])


def _place_layers(plan: EditPlan, clips: dict, keep: Optional[EditPlan], images: Optional[List[str]]) -> None:
    """Layers that can be shown, each on its moment of the reel.
    A layer that names the footage it goes over (`over_clip`, `over_time`: how Claude places a new one)
    gets its `at` from there. A layer that a revision returned as it was stays on the picture that was
    under it, wherever the revision moved that picture. Everything is kept inside the reel."""
    total = plan.duration()
    if not plan.segments or total <= 0:
        plan.layers = []
        return
    before = {(o.kind, o.clip_id, o.image, round(o.start, 2), round(o.at, 2)) for o in keep.layers} if keep and keep.segments else set()
    # images that lay over the whole reel (a logo): they go on doing so, however long the reel becomes
    always = {o.image for o in keep.layers if o.kind == "image" and o.at <= 0.05
              and o.at + o.out_duration() >= keep.duration() - 0.05} if keep and keep.segments else set()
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
        same = (layer.kind, layer.clip_id, layer.image, round(layer.start, 2), round(layer.at, 2)) in before
        if layer.over_clip and layer.over_time is not None:
            t = _moment(plan, layer.over_clip, layer.over_time)
            layer.at = t if t is not None else layer.at
        elif same and layer.kind == "image" and layer.image in always and layer.at <= 0.05:
            layer.at, layer.end = 0.0, max(layer.end, total)
        elif same:
            i, cid, src = _on_screen(keep, layer.at)
            t = _moment(plan, cid, src, near=i)
            layer.at = t if t is not None else layer.at
        layer.over_clip = layer.over_time = None
        layer.at = round(max(0.0, layer.at), 3)
        if layer.at > total - LAYER_MIN + 1e-6:  # it would begin as the reel ends
            continue
        if layer.at + layer.out_duration() > total + 1e-6:  # it ends with the reel
            layer.end = round(layer.start + (total - layer.at) * layer.speed, 3)
        if layer.out_duration() < LAYER_MIN - 1e-6:
            continue
        good.append(layer)
    plan.layers = good[:MAX_LAYERS]


def _place_sounds(plan: EditPlan, keep: Optional[EditPlan], sounds: Optional[Dict[str, float]]) -> None:
    """Sounds that can be heard, each on its moment of the reel. As with layers: a new sound that
    names the footage it starts over (`over_clip`, `over_time`) gets its `at` from there, and one that
    a revision returned as it was stays on the picture that was under it. A revision that says
    nothing about the sounds keeps the creator's. Everything is kept inside the reel."""
    if keep and "sounds" not in plan.model_fields_set:
        plan.sounds = [s.model_copy() for s in keep.sounds]
    total = plan.duration()
    if not plan.segments or total <= 0:
        plan.sounds = []
        return
    before = {(o.file, round(o.start, 2), round(o.at, 2)) for o in keep.sounds} if keep and keep.segments else set()
    good = []
    for s in plan.sounds:
        s.file = Path(s.file or "").name
        if not s.file or (sounds is not None and s.file not in sounds):
            continue
        s.tidy(sounds.get(s.file) if sounds else None)
        same = (s.file, round(s.start, 2), round(s.at, 2)) in before
        if s.over_clip and s.over_time is not None:
            t = _moment(plan, s.over_clip, s.over_time)
            s.at = t if t is not None else s.at
        elif same:
            i, cid, src = _on_screen(keep, s.at)
            t = _moment(plan, cid, src, near=i)
            s.at = t if t is not None else s.at
        s.over_clip = s.over_time = None
        s.at = round(max(0.0, s.at), 3)
        if s.fit(total):
            good.append(s)
    plan.sounds = good[:MAX_SOUNDS]


def _keep_music(plan: EditPlan, keep: EditPlan) -> None:
    """A revision that says nothing about the music keeps where the song starts and the level points
    the creator drew. Points that came back as they were stay on the picture that was under them,
    wherever the revision moved that picture (a quiet stretch under a talking shot stays under it)."""
    said = plan.model_fields_set
    if "music_start" not in said:
        plan.music_start = keep.music_start
    if "music_levels" not in said:
        plan.music_levels = [p.model_copy() for p in keep.music_levels]
    was = [(round(p.t, 2), round(p.v, 2)) for p in keep.music_levels]
    if not was or not keep.segments or not plan.segments or [(round(p.t, 2), round(p.v, 2)) for p in plan.music_levels] != was:
        return
    end = keep.duration()
    for p in plan.music_levels:
        if p.t >= end - 0.05:   # a point on the reel's last moment stays on its last moment
            p.t = plan.duration()
            continue
        i, cid, src = _on_screen(keep, p.t)
        t = _moment(plan, cid, src, near=i)
        if t is None:  # that moment was trimmed away: the nearest edge of the footage that is left of it
            tl = plan.timeline()
            edges = [(s.start - src if src < s.start else src - s.end, tl[k][0] + (0.0 if src < s.start else tl[k][1]))
                     for k, s in enumerate(plan.segments) if s.clip_id == cid]
            t = min(edges)[1] if edges else None
        p.t = t if t is not None else p.t


PHOTO_ZOOM = 1.12  # how far the slow push-in of a photo goes when nobody said


def sanitize(plan: EditPlan, index: dict, snap: bool = True, keep: Optional[EditPlan] = None,
             images: Optional[List[str]] = None, sounds: Optional[Dict[str, float]] = None) -> EditPlan:
    """Fix what can be slightly wrong: unknown clips, out-of-range values, and (snap=True, for
    Claude's plans) cuts that fall in the middle of a word. Manual edits use snap=False.

    `keep`: the plan this one was derived from. In- and out-points that already exist there are
    left exactly as they are, so a revision never moves a cut the creator placed by hand.
    `images`: the names of the uploaded images; a layer that shows any other image is dropped
    (None: not checked).
    `sounds`: {file name: seconds} of the project's sounds; a sound from any other file is dropped
    (None: not checked)."""
    clips = index["clips"]
    if keep:
        _carry_levels(plan, keep)
        _carry_zoom(plan, keep)
        _carry_text_look(plan, keep)
    kept_in = {(s.clip_id, round(s.start, 2)) for s in keep.segments} if keep else set()
    kept_out = {(s.clip_id, round(s.end, 2)) for s in keep.segments} if keep else set()
    good = []
    for seg in plan.segments:
        c = clips.get(seg.clip_id)
        if c is None:
            continue
        if c.get("photo") and snap and seg.zoom == "none" and "zoom" not in seg.model_fields_set:
            # a photo Claude placed without a word about its zoom: it moves as it did in the edit before,
            # and one that is new to the edit gets a slow push-in, so that it does not stand still
            old = next((o for o in keep.segments if o.clip_id == seg.clip_id), None) if keep else None
            if old is None:
                seg.zoom = "in"
                if "zoom_amount" not in seg.model_fields_set:
                    seg.zoom_amount = PHOTO_ZOOM
            elif old.zoom in ("punch", "in", "out"):
                seg.zoom, seg.zoom_amount, seg.zoom_x, seg.zoom_y = old.zoom, old.zoom_amount, old.zoom_x, old.zoom_y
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
                seg.zoom, seg.zooms = "none", []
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
        o.tidy()
    plan.overlays = [o for o in plan.overlays if o.start < total and o.end > o.start]
    _place_layers(plan, clips, keep, images)
    _place_sounds(plan, keep, sounds)
    if keep:
        _keep_music(plan, keep)
        for f in ("clean_voice", "even_voice"):  # a revision that does not mention a switch leaves it as the creator set it
            if f not in plan.model_fields_set:
                setattr(plan, f, getattr(keep, f))
    plan.tidy_music()
    plan.cover_time = min(max(0.0, plan.cover_time), max(0.0, total - 0.1))
    return plan
