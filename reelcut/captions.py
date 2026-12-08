"""Subtitles and on-screen text as an ASS file (rendered by libass, which handles Hebrew RTL)."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import List, Optional

from .plan import EditPlan

W, H = 1080, 1920
PUNCT = re.compile(r"[.,!?;:…]$")
SOFT_PUNCT = re.compile(r"[.,;:…]+$")  # dropped from subtitles unless the creator wants punctuation; ? and ! stay
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
RTL_CHARS = re.compile(r"[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]")  # Hebrew, Arabic and their presentation forms
RLM = "\u200f"  # right-to-left mark: invisible, tells the text engine which way the line runs

# Where things sit in the 1080x1920 frame. Instagram covers roughly the lowest 400 px with the
# account name, the post's caption and its buttons, so "bottom" means just above that.
TEXT_Y = {"top": 330, "center": 960, "bottom": 1520}  # a text's top edge, its middle, its bottom edge
TEXT_SIZE = {"hook": 86, "label": 64, "cta": 70}
TEXT_PAD = {"hook": 18, "label": 5, "cta": 18}        # the box or outline around the letters
CAPTION_MARGIN = {"bottom": 560, "top": 420}          # subtitles: distance from that edge of the frame
CLEAR = 12                                            # the least space between a subtitle and a text

# What the creator can change about the subtitles. Stored per project, and as a "brand kit" default.
DEFAULT_STYLE = {
    "font": "",            # "" = the project's font
    "size": 84,            # 48-130
    "color": "#FFFFFF",
    "highlight": "#FFE500",  # the word being spoken; also the CTA text box
    "position": "bottom",  # bottom | center | top
    "box": False,          # dark box behind the words instead of an outline
    "max_words": 3,        # words on screen at once (1-6)
    "lead": 0.06,          # seconds the subtitles run ahead of the sound (-0.3..0.3); a touch early reads as "in sync"
    "punct": False,        # keep commas and full stops (question and exclamation marks always stay)
}


def clean_style(style: Optional[dict], font: str = "Arial") -> dict:
    """Defaults + validation, so a bad value can never break the render."""
    s = {**DEFAULT_STYLE, **{k: v for k, v in (style or {}).items() if k in DEFAULT_STYLE}}
    s["font"] = str(s["font"] or font or "Arial").replace(",", " ").strip() or "Arial"
    try:
        s["size"] = int(min(130, max(48, float(s["size"]))))
    except (TypeError, ValueError):
        s["size"] = DEFAULT_STYLE["size"]
    for k in ("color", "highlight"):
        if not isinstance(s[k], str) or not HEX.match(s[k]):
            s[k] = DEFAULT_STYLE[k]
    if s["position"] not in ("bottom", "center", "top"):
        s["position"] = "bottom"
    s["box"] = bool(s["box"])
    try:
        s["max_words"] = int(min(6, max(1, int(s["max_words"]))))
    except (TypeError, ValueError):
        s["max_words"] = 3
    try:
        s["lead"] = round(min(0.3, max(-0.3, float(s["lead"]))), 2)
    except (TypeError, ValueError):
        s["lead"] = DEFAULT_STYLE["lead"]
    s["punct"] = bool(s["punct"])
    return s


def _mark(text: str) -> str:
    """The right-to-left mark for a line with Hebrew or Arabic in it, '' for any other line."""
    return RLM if RTL_CHARS.search(text) else ""


def _ass_color(hex_rgb: str, alpha: str = "00") -> str:
    """#RRGGBB -> &HAABBGGRR"""
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H{alpha}{b}{g}{r}".upper()


def _ts(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _esc(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def _own_style(name: str, o, st: dict) -> str:
    """The style line of a text the creator restyled (its letters, colours, box or font)."""
    look = text_look(o, st["highlight"])
    font = str(getattr(o, "font", None) or st["font"]).replace(",", " ").strip() or st["font"]
    fg = _ass_color(look["fg"])
    if look["bg"]:
        bg = _ass_color(look["bg"])
        return f"Style: {name},{font},{look['size']},{fg},{fg},{bg},{bg},1,0,0,0,100,100,0,0,3,{look['pad']},0,5,90,90,0,-1"
    return f"Style: {name},{font},{look['size']},{fg},{fg},{_ass_color(look['line'])},&H96000000,1,0,0,0,100,100,0,0,1,{look['pad']},2,5,90,90,0,-1"


def _header(st: dict, own: Optional[List[str]] = None) -> str:
    font, accent = st["font"], _ass_color(st["highlight"])
    more = "".join(line + "\n" for line in own or [])
    align, margin = {"bottom": (2, CAPTION_MARGIN["bottom"]), "center": (5, 0), "top": (8, CAPTION_MARGIN["top"])}[st["position"]]
    if st["box"]:
        cap = f"{_ass_color(st['color'])},{_ass_color(st['color'])},&H78000000,&H78000000,1,0,0,0,100,100,0,0,3,14,0"
    else:
        cap = f"{_ass_color(st['color'])},{_ass_color(st['color'])},&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,6,2"
    # The last field of every style (Encoding) is -1: the direction of a line follows its own
    # letters. Any other value forces left-to-right, which puts Hebrew punctuation and numbers on
    # the wrong side and, worse, lays out the parts around the highlighted word left to right.
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{st['size']},{cap},{align},90,90,{margin},-1
Style: Hook,{font},{TEXT_SIZE['hook']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,{TEXT_PAD['hook']},0,8,90,90,{TEXT_Y['top']},-1
Style: Label,{font},{TEXT_SIZE['label']},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,0,0,1,{TEXT_PAD['label']},2,8,90,90,{TEXT_Y['top']},-1
Style: CTA,{font},{TEXT_SIZE['cta']},&H00000000,&H00000000,{accent},{accent},1,0,0,0,100,100,0,0,3,{TEXT_PAD['cta']},0,2,90,90,{H - TEXT_Y['bottom']},-1
{more}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def output_words(plan: EditPlan, index: dict) -> List[dict]:
    """Words of the kept speech, re-timed onto the output timeline.

    Where two shots overlap in a transition, words are split at the middle of the overlap
    so captions never show two shots' words at once: a word spoken across that middle is shown
    from it (or up to it), not dropped. Words the creator blanked are skipped.
    """
    words = []
    tl = plan.timeline()
    for i, seg in enumerate(plan.segments):
        if not seg.keep_audio:
            continue
        speed = seg.speed or 1.0
        offset, dur = tl[i]
        lo = offset + (plan.transition_at(i - 1) / 2 if i > 0 else 0.0)
        hi = offset + dur - plan.transition_at(i) / 2
        clip = index["clips"][seg.clip_id]
        for s in clip.get("transcript", []):
            for w in s["words"]:
                if not w["word"].strip():
                    continue
                if w["start"] >= seg.start - 0.02 and w["end"] <= seg.end + 0.05:
                    ws = offset + (w["start"] - seg.start) / speed
                    we = offset + (min(w["end"], seg.end) - seg.start) / speed
                    if ws < hi and (ws >= lo - 0.01 or we > lo + 0.08):
                        words.append({"word": w["word"], "start": max(ws, lo), "end": min(we, hi)})
    return words


def _phrases(words: List[dict], max_gap: float = 0.6) -> List[List[dict]]:
    """Runs of words that belong together: no pause inside, ending at punctuation."""
    out: List[List[dict]] = []
    cur: List[dict] = []
    for w in words:
        if cur and (w["start"] - cur[-1]["end"] > max_gap or PUNCT.search(cur[-1]["word"])):
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def _chunks(words: List[dict], max_words: int = 3, max_chars: int = 19) -> List[List[dict]]:
    """Split the speech into subtitle lines. A phrase is divided into lines of about the same
    size (4 words at 3 per line become 2 + 2, not 3 and a lonely word), and a line that would be
    too wide for the frame is divided further, so a line never wraps."""
    out: List[List[dict]] = []
    for ph in _phrases(words):
        n = len(ph)
        k = max(1, math.ceil(n / max(1, max_words)))
        while True:
            parts, i = [], 0
            for j in range(k):
                size = n // k + (1 if j < n % k else 0)
                parts.append(ph[i:i + size])
                i += size
            if k >= n or all(len(p) == 1 or len(" ".join(w["word"] for w in p)) <= max_chars for p in parts):
                break
            k += 1
        out.extend(parts)
    return out


def max_chars_for(size: int) -> int:
    """About how many letters fit on one line of the frame at this font size (bold)."""
    return max(8, int((W - 180) / (0.55 * size)))


def caption_lines(plan: EditPlan, index: dict, max_words: int = 3, max_chars: int = 19, hold: float = 0.4) -> List[dict]:
    """Subtitle lines [{start, end, words}] that never overlap in time.

    A line stays up to `hold` seconds after its last word, so the text does not blink off in
    every short breath, but never past the start of the next line: two lines on screen at once
    make libass stack them, and the subtitle jumps.
    """
    chunks = _chunks(output_words(plan, index), max_words, max_chars)
    lines = []
    for n, chunk in enumerate(chunks):
        end = chunk[-1]["end"] + hold
        if n + 1 < len(chunks):
            end = min(end, chunks[n + 1][0]["start"])
        end = max(end, chunk[0]["start"] + 0.05)
        lines.append({"start": chunk[0]["start"], "end": end, "words": chunk})
    return lines


def _shown(word: str, punct: bool) -> str:
    """The word as it appears in a subtitle."""
    return word if punct else (SOFT_PUNCT.sub("", word) or word)


def _free(o) -> bool:
    """The text was placed by hand (x, y), not by `position`."""
    return getattr(o, "x", None) is not None and getattr(o, "y", None) is not None


def _dark(hex_rgb: str) -> bool:
    r, g, b = (int(hex_rgb[i:i + 2], 16) for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b < 115


def text_look(o, highlight: str = DEFAULT_STYLE["highlight"]) -> dict:
    """How one on-screen text is drawn. `size`: its letters, in pixels of the 1080x1920 frame;
    `fg`: their colour; `bg`: the colour of the box behind them, None for letters with an outline;
    `pad`: how far the box (or the outline) reaches around the letters; `line`: the colour of the
    outline, picked to stand out from the letters. A text the creator did not restyle gets exactly
    what its style always had. timing.js (textLook) does the same for the live view."""
    k = min(3.0, max(0.4, getattr(o, "size", None) or 1.0))
    box = getattr(o, "box", None)
    if box == "none":
        bg = None
    else:
        bg = box or {"hook": "#000000", "cta": highlight}.get(o.style)
    fg = getattr(o, "color", None) or ("#000000" if o.style == "cta" else "#FFFFFF")
    base = TEXT_PAD["label"] if bg is None else TEXT_PAD["hook" if o.style == "label" else o.style]
    return {"size": max(20, int(TEXT_SIZE[o.style] * k + 0.5)), "pad": max(2, int(base * k + 0.5)),
            "fg": fg, "bg": bg, "line": "#FFFFFF" if _dark(fg) else "#000000"}


def restyled(o) -> bool:
    """The creator (or Claude) changed how this text looks, so it needs a style of its own."""
    return bool(abs((getattr(o, "size", None) or 1.0) - 1.0) > 1e-6 or getattr(o, "color", None)
                or getattr(o, "box", None) or getattr(o, "font", None))


def text_box(o) -> tuple:
    """About where an on-screen text sits in the frame: (top, bottom), in pixels. An estimate:
    where a long text wraps depends on the font, so the count of rows leans to the high side."""
    look = text_look(o)
    size, pad = look["size"], look["pad"]
    per_row = max(6, int((W - 180) / (0.55 * size)))
    rows = sum(max(1, math.ceil(len(row) / per_row)) for row in o.text.split("\n"))
    hgt = rows * size + 2 * pad
    if _free(o):
        return o.y * H - hgt / 2, o.y * H + hgt / 2
    y = TEXT_Y[o.position]
    if o.position == "top":
        return y - pad, y - pad + hgt
    if o.position == "bottom":
        return y + pad - hgt, y + pad
    return y - hgt / 2, y + hgt / 2


def caption_shift(plan: EditPlan, st: dict, start: float, end: float) -> int:
    """How far (pixels) a subtitle line shown from `start` to `end` moves out of its usual place,
    so it stays clear of the on-screen texts that are up at the same time in the same part of the
    frame: up for subtitles at the bottom, down for subtitles at the top or in the middle."""
    pos, shift = st["position"], 0.0
    pad = 14 if st["box"] else 6
    # where the subtitles usually are (top, bottom), and how far they can move before they leave
    # the part of the frame that Instagram shows
    if pos == "bottom":
        band, room = (H - CAPTION_MARGIN["bottom"] - st["size"] - pad, H - CAPTION_MARGIN["bottom"] + pad), H - CAPTION_MARGIN["bottom"] - st["size"] - 150
    elif pos == "top":
        band, room = (CAPTION_MARGIN["top"] - pad, CAPTION_MARGIN["top"] + st["size"] + pad), H - 400 - CAPTION_MARGIN["top"] - st["size"]
    else:
        band, room = (H / 2 - st["size"] / 2 - pad, H / 2 + st["size"] / 2 + pad), H / 2 - 400 - st["size"] / 2
    for o in plan.overlays:
        if not o.text.strip() or o.end <= start + 0.05 or o.start >= end - 0.05:
            continue
        free = _free(o)
        if not free and o.position != pos:
            continue
        top, bottom = text_box(o)
        # a text placed by hand is in the way only when it covers the place of the subtitles
        if free and not (top < band[1] + CLEAR and bottom > band[0] - CLEAR):
            continue
        if pos == "bottom":
            need = (H - CAPTION_MARGIN["bottom"] + pad + CLEAR) - top
        elif pos == "top":
            need = bottom - (CAPTION_MARGIN["top"] - pad - CLEAR)
        else:
            need = bottom + CLEAR + pad + st["size"] / 2 - H / 2
        if free and need > room:  # no room left on that side: the subtitle stays where it is
            continue
        shift = max(shift, need)
    return int(round(shift))


def caption_events(plan: EditPlan, index: dict, st: dict) -> List[dict]:
    """What the subtitles show, moment by moment: [{start, end, words, hi, shift}], one entry for
    every spoken word: the words of its line as they appear on screen, which of them (`hi`) is
    highlighted from `start` to `end`, and how far the line is moved to stay clear of an on-screen
    text (`shift`, the same for the whole line, so it never jumps in the middle). `st` is a
    cleaned style. The editor's live preview computes the same list in the browser (timing.js)."""
    out = []
    early = lambda t: max(0.0, t - st["lead"])  # noqa: E731
    for line in caption_lines(plan, index, st["max_words"], max_chars_for(st["size"])):
        chunk = line["words"]
        shown = [_shown(x["word"], st["punct"]) for x in chunk]
        shift = caption_shift(plan, st, early(line["start"]), early(line["end"]))
        for i, w in enumerate(chunk):
            start = early(w["start"])
            end = early(chunk[i + 1]["start"] if i + 1 < len(chunk) else line["end"])
            if end > start:
                out.append({"start": start, "end": end, "words": shown, "hi": i, "shift": shift})
    return out


def build_ass(plan: EditPlan, index: dict, path: Path, font: str = "Arial", style: Optional[dict] = None) -> None:
    st = clean_style(style, font)
    hi, base = _ass_color(st["highlight"]), _ass_color(st["color"])
    # a text the creator restyled gets a style of its own; texts that look alike share one
    own, named = [], {}
    for o in plan.overlays:
        if o.text.strip() and restyled(o):
            line = _own_style("T", o, st)
            if line not in named:
                named[line] = f"T{len(named) + 1}"
                own.append(line.replace("Style: T,", f"Style: {named[line]},", 1))
    lines = [_header(st, own)]
    if plan.captions:
        for ev in caption_events(plan, index, st):
            shown = [_esc(x) for x in ev["words"]]
            # libass lays out every piece between style changes on its own. The mark at the start of
            # each piece makes all of them right-to-left, so a Hebrew line keeps its word order while
            # the highlight moves through it.
            m = _mark(" ".join(shown))
            parts = [(f"{{\\c{hi}&}}{m}{x}{{\\c{base}&}}{m}" if j == ev["hi"] else x) for j, x in enumerate(shown)]
            # a line that has to stay clear of an on-screen text gets its own distance from the edge
            margin, place = 0, ""
            if ev["shift"] and st["position"] in CAPTION_MARGIN:
                margin = CAPTION_MARGIN[st["position"]] + ev["shift"]
            elif ev["shift"]:
                place = f"{{\\an5\\pos({W // 2},{H // 2 + ev['shift']})}}"
            lines.append(f"Dialogue: 0,{_ts(ev['start'])},{_ts(ev['end'])},Caption,,0,0,{margin},,{place}{m}{' '.join(parts)}")
    style_for = {"hook": "Hook", "label": "Label", "cta": "CTA"}
    anchor = {"top": (8, TEXT_Y["top"]), "center": (5, TEXT_Y["center"]), "bottom": (2, TEXT_Y["bottom"])}
    for o in plan.overlays:
        if not o.text.strip():
            continue
        name = named[_own_style("T", o, st)] if restyled(o) else style_for[o.style]
        x, (an, y) = W // 2, anchor[o.position]
        if _free(o):  # placed by hand: its middle sits on that point
            x, an, y = int(o.x * W + 0.5), 5, int(o.y * H + 0.5)
        anim = getattr(o, "animation", "fade")
        if anim == "pop":
            tags = f"\\an{an}\\pos({x},{y})\\fad(60,120)\\fscx70\\fscy70\\t(0,180,\\fscx100\\fscy100)"
        elif anim == "slide":
            tags = f"\\an{an}\\move({x},{y + 70},{x},{y},0,220)\\fad(120,120)"
        elif anim == "none":
            tags = f"\\an{an}\\pos({x},{y})"
        else:
            tags = f"\\an{an}\\pos({x},{y})\\fad(150,150)"
        text = "\\N".join(_mark(row) + _esc(row) for row in o.text.split("\n"))  # every row gets its own direction
        lines.append(f"Dialogue: 1,{_ts(o.start)},{_ts(o.end)},{name},,0,0,0,,{{{tags}}}{text}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _srt_ts(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(plan: EditPlan, index: dict, path: Path, max_words: int = 5) -> int:
    """Plain .srt of the speech, for editing apps and for Instagram's own captions. Returns the line count."""
    out = []
    lines = caption_lines(plan, index, max_words, max_chars=42)
    for n, line in enumerate(lines, 1):
        out.append(f"{n}\n{_srt_ts(line['start'])} --> {_srt_ts(line['end'])}\n{' '.join(w['word'] for w in line['words'])}\n")
    path.write_text("\n".join(out), encoding="utf-8")
    return len(lines)
