"""Subtitles and on-screen text as an ASS file (rendered by libass, which handles Hebrew RTL)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import List

from .plan import EditPlan

W, H = 1080, 1920
PUNCT = re.compile(r"[.,!?;:…]$")


def _ts(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _esc(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def _header(font: str, accent: str) -> str:
    # ASS colours are &HAABBGGRR
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,6,2,2,90,90,560,1
Style: Hook,{font},86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,18,0,8,90,90,330,1
Style: Label,{font},64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,0,0,1,5,2,8,90,90,330,1
Style: CTA,{font},70,&H00000000,&H00000000,{accent},{accent},1,0,0,0,100,100,0,0,3,18,0,2,90,90,780,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def output_words(plan: EditPlan, index: dict) -> List[dict]:
    """Words of the kept speech, re-timed onto the output timeline.

    Where two shots overlap in a transition, words are split at the middle of the overlap
    so captions never show two shots' words at once.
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
                if w["start"] >= seg.start - 0.02 and w["end"] <= seg.end + 0.05:
                    ws = offset + (w["start"] - seg.start) / speed
                    we = offset + (min(w["end"], seg.end) - seg.start) / speed
                    if ws >= lo - 0.01 and ws < hi:
                        words.append({"word": w["word"], "start": ws, "end": min(we, hi)})
    return words


def _chunks(words: List[dict], max_words: int = 3, max_gap: float = 0.6) -> List[List[dict]]:
    chunks: List[List[dict]] = []
    cur: List[dict] = []
    for w in words:
        if cur and (len(cur) >= max_words or w["start"] - cur[-1]["end"] > max_gap or PUNCT.search(cur[-1]["word"])):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def build_ass(plan: EditPlan, index: dict, path: Path, font: str = "Arial", highlight: str = "&H0000E5FF") -> None:
    """highlight: ASS colour (&H00BBGGRR) of the word being spoken. Default: warm yellow."""
    lines = [_header(font, highlight)]
    if plan.captions:
        for chunk in _chunks(output_words(plan, index)):
            for i, w in enumerate(chunk):
                start = w["start"]
                end = chunk[i + 1]["start"] if i + 1 < len(chunk) else w["end"] + 0.15
                parts = [
                    (f"{{\\c{highlight}&}}{_esc(x['word'])}{{\\c&H00FFFFFF&}}" if j == i else _esc(x["word"]))
                    for j, x in enumerate(chunk)
                ]
                lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Caption,,0,0,0,,{' '.join(parts)}")
    style_for = {"hook": "Hook", "label": "Label", "cta": "CTA"}
    anchor = {"top": (8, 330), "center": (5, 960), "bottom": (2, 1140)}
    for o in plan.overlays:
        style = style_for[o.style]
        an, y = anchor[o.position]
        anim = getattr(o, "animation", "fade")
        if anim == "pop":
            tags = f"\\an{an}\\pos({W // 2},{y})\\fad(60,120)\\fscx70\\fscy70\\t(0,180,\\fscx100\\fscy100)"
        elif anim == "slide":
            tags = f"\\an{an}\\move({W // 2},{y + 70},{W // 2},{y},0,220)\\fad(120,120)"
        elif anim == "none":
            tags = f"\\an{an}\\pos({W // 2},{y})"
        else:
            tags = f"\\an{an}\\pos({W // 2},{y})\\fad(150,150)"
        lines.append(f"Dialogue: 1,{_ts(o.start)},{_ts(o.end)},{style},,0,0,0,,{{{tags}}}{_esc(o.text)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
