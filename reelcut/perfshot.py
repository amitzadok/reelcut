"""Read a reel's numbers from a screenshot of its Instagram insights, so nobody has to type them.

Claude reads what the screen shows, in whatever language the app is in. The page shows the numbers
before they are saved, so the creator checks them: a misread number is fixed there, not learned from.
"""
from __future__ import annotations

import base64
from typing import Optional

import anthropic
import cv2
import numpy as np
from pydantic import BaseModel, Field

from . import machine

MODEL = "claude-opus-5-5"
LONG_SIDE = 1568      # a phone screenshot is larger than the model needs; the numbers stay sharp at this size
MAX_BYTES = 15 * 1024 * 1024


class ScreenNumbers(BaseModel):
    insights: bool = Field(description="True when the picture is a screen of statistics of a post or reel")
    views: Optional[int] = Field(default=None, description="Views (plays)")
    reach: Optional[int] = Field(default=None, description="Accounts reached")
    likes: Optional[int] = None
    comments: Optional[int] = None
    saves: Optional[int] = None
    shares: Optional[int] = None
    follows: Optional[int] = Field(default=None, description="New follows from this reel")
    avg_watch_s: Optional[float] = Field(default=None, description="Average watch time, in seconds")
    skip_rate: Optional[float] = Field(default=None, description=(
        "Skip rate: the percent of viewers who swiped away in the first seconds, as a number from 0 to 100"))
    length_s: Optional[float] = Field(default=None, description="The length of the video, in seconds, if the screen shows it")


SYSTEM = """You read numbers off a screenshot of Instagram insights (statistics) of one post or reel. The app may be in
any language, Hebrew included. Give each number exactly as the screen shows it, as a plain number: "1.2K" or "1.2 אלף"
is 1200, "3:05" as a time is 185 seconds, "12.5%" is 12.5. A number the screen does not show is null: never guess and
never work one out from others. Skip rate ("שיעור דילוג") is the percent of views that swiped away in the first
seconds. If the picture is not a screen of statistics, set `insights` to false and leave every number null."""


def _client() -> anthropic.Anthropic:
    return machine.client()   # the key pasted in the app, or the environment's, or `ant auth login`


def picture(raw: bytes) -> bytes:
    """The screenshot as a JPEG no larger than the model needs. ValueError when it is not a picture."""
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a picture")
    h, w = img.shape[:2]
    k = min(1.0, LONG_SIDE / max(h, w))
    if k < 1:
        img = cv2.resize(img, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError("not a picture")
    return buf.tobytes()


def read(raw: bytes) -> dict:
    """{"insights": bool, "numbers": {field: number}} from a screenshot."""
    jpg = picture(raw)
    resp = _client().beta.messages.parse(
        model=MODEL,
        max_tokens=2000,
        system=SYSTEM,
        output_config={"effort": "low"},
        output_format=ScreenNumbers,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.standard_b64encode(jpg).decode()}},
            {"type": "text", "text": "The numbers on this screen."}]}],
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError("Claude could not read the screenshot.")
    got: ScreenNumbers = resp.parsed_output
    nums = {k: v for k, v in got.model_dump().items() if k != "insights" and isinstance(v, (int, float)) and v >= 0}
    if "skip_rate" in nums and not 0 <= nums["skip_rate"] <= 100:
        nums.pop("skip_rate")
    if "length_s" in nums:
        nums["published_len_s"] = nums.pop("length_s")
    return {"insights": got.insights and bool(nums), "numbers": nums}
