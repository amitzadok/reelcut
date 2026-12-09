"""Video types: the kinds of reel a creator makes (a review, tips, a story, an unboxing), each with a
short template of its parts, in the order they play.

The creator picks a type for a new reel (or none). Claude is given its template with the idea of the
reel, judges every moment of the footage against both, and says which part each piece of the reel
serves (`Segment.part`). The decisions page shows the parts in order, with how much of the reel each
one has, and the required ones the reel has nothing for.

Every creator starts from the four types below. Their own templates (edited, added) are kept with the
style profile, in <REELCUT_HOME>/profile.json under "templates". A project keeps a copy of the template
it is edited with (meta "video_type"), so a change to a template later does not change a reel being edited.
"""
from __future__ import annotations

import copy
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class Part(BaseModel):
    name: str = Field(min_length=1, max_length=40, description="What the part is called, e.g. 'מה טוב'")
    about: str = Field(default="", max_length=200, description="What goes in it, in a few words")
    required: bool = Field(default=True, description="False: a reel may do without it")

    @field_validator("name", "about")
    @classmethod
    def _strip(cls, v: str) -> str:
        return " ".join(v.split())


class Template(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9_-]{1,40}$")
    name: str = Field(min_length=1, max_length=40)
    parts: List[Part] = Field(min_length=1, max_length=12)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return " ".join(v.split())

    @model_validator(mode="after")
    def _distinct(self) -> "Template":
        names = [p.name for p in self.parts]
        if any(not n for n in names) or len(set(names)) != len(names):
            raise ValueError("every part needs a name of its own")
        return self


def _t(key: str, name: str, *parts) -> dict:
    return {"key": key, "name": name, "parts": [{"name": n, "about": a, "required": r} for n, a, r in parts]}


DEFAULTS: List[dict] = [
    _t("review", "סקירה",
       ("פתיחה", "המסקנה או הרגע הכי מעניין", True),
       ("מה זה", "המוצר או המקום, בקצרה", True),
       ("מה טוב", "", True),
       ("מה פחות טוב", "", False),
       ("שורה תחתונה", "למי זה מתאים ואם שווה", True)),
    _t("tips", "טיפים",
       ("פתיחה", "מה תרוויחו מהסרטון", True),
       ("הטיפים", "אחד אחרי השני, כל אחד קצר", True),
       ("סיכום", "סיכום או קריאה לפעולה", False)),
    _t("story", "סיפור",
       ("פתיחה", "רגע השיא או שאלה", True),
       ("רקע", "בקצרה", True),
       ("מה קרה", "", True),
       ("התפנית", "", True),
       ("הסוף", "והמסר", True)),
    _t("unboxing", "פתיחת קופסה",
       ("פתיחה", "המוצר עצמו או הרגע המרשים", True),
       ("הקופסה", "", True),
       ("מה יש בפנים", "פותחים ומוציאים", True),
       ("המוצר מקרוב", "", True),
       ("רושם ראשון", "", True)),
]


def defaults() -> List[dict]:
    return copy.deepcopy(DEFAULTS)


def default(key: str) -> Optional[dict]:
    """The type as every creator starts with it (None for a type the creator added)."""
    return next((copy.deepcopy(t) for t in DEFAULTS if t["key"] == key), None)


def all_templates() -> List[dict]:
    """The creator's types: their own list once they saved one, else the four to start from."""
    from . import profile

    mine = profile.load().get("templates")
    return copy.deepcopy(mine) if mine else defaults()


def clean(items: List[dict]) -> List[dict]:
    """A list of types as the creator saved it, checked: every type and part named, the keys distinct.
    Raises ValueError when something is wrong."""
    out = [Template.model_validate(t).model_dump() for t in items]
    if not out:
        raise ValueError("no types")
    keys, names = [t["key"] for t in out], [t["name"] for t in out]
    if len(set(keys)) != len(keys):
        raise ValueError("two types have the same key")
    if len(set(names)) != len(names):
        raise ValueError("two types have the same name")
    return out


def save_all(items: List[dict]) -> List[dict]:
    from . import profile

    out = clean(items)
    prof = profile.load()
    prof["templates"] = out
    profile.save(prof)
    return out


def find(key: Optional[str]) -> Optional[dict]:
    """The creator's type by its key (or by its name), as a project keeps it; None for none."""
    if not key:
        return None
    return next((t for t in all_templates() if t["key"] == key or t["name"] == key), None)


def part_names(template: Optional[dict]) -> List[str]:
    return [p["name"] for p in template["parts"]] if template else []


def known(name: Optional[str], parts: List[str]) -> Optional[str]:
    """`name` when it is one of `parts` (as Claude wrote it, give or take spaces), else None."""
    name = " ".join(str(name).split()) if name else ""
    return name if name in parts else None


def prompt_text(template: Optional[dict]) -> str:
    """The template as Claude reads it, with how to use it ('' without one)."""
    if not template:
        return ""
    lines = [f"# Video type: {template['name']}", "",
             "The creator chose this type for the reel. Its template: the parts of the reel, in the order they play."]
    for k, p in enumerate(template["parts"], 1):
        lines.append(f"{k}. {p['name']}" + (f": {p['about']}" if p["about"] else "") + ("" if p["required"] else " (optional)"))
    lines += ["", """How to use it:
- Judge every moment of the footage against the idea and against this template. Every piece in the reel serves one
  part: give it that part's name in `part`, exactly as written above. A part may have several pieces (several
  tips, several good points).
- The first part is the opening: the strongest moment of the footage that fits it, wherever it was filmed. After
  it, the parts play in the template's order. Break that order only when the idea calls for it, and then say why
  (in `notes`, or in your message when you change an edit).
- A required part the footage has nothing for stays empty: never force a weak or off-topic moment into it. Say
  what is missing (in `notes`, or in your message), so the creator can film it. An optional part with nothing
  for it is left out.
- A moment that serves no part and not the idea is dropped as off_topic; `uncertain` when it could have served
  a part."""]
    return "\n".join(lines)
