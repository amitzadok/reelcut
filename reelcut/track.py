"""Follow an item the creator marked on a clip, so the 9:16 crop and a zoom can stay on it.

The creator draws a box around the item on one frame of the source clip. From that moment we
walk forwards and backwards through the clip in small steps, each time looking for the item
near where it was last seen (template matching at a few sizes). The template adapts slowly, so
gradual changes of angle, size and light are followed. When the item is lost we look for it in
the whole frame; until it is found again its position is unknown and the crop holds still.

This is classic computer vision, not a neural tracker: it works well for an item with a look of
its own, and can lose an item that turns around, is hidden for long, or looks like its surroundings.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from . import media

STEP = 0.2          # seconds between tracked frames (a fixed grid on the clip, so results can be cached)
MAX_FRAMES = 1500   # 5 minutes of footage per tracking run
SCALES = (0.93, 1.0, 1.07)
ACCEPT, REFIND, LEARN = 0.5, 0.62, 0.65


def _floor(t: float) -> int:
    """Grid step at or before t (1.2 / 0.2 is 5.999..., which must still be step 6)."""
    return math.floor(t / STEP + 1e-6)


def _ceil(t: float) -> int:
    return math.ceil(t / STEP - 1e-6)


def clean_target(t: dict) -> dict:
    """{t, x, y, w, h}: a moment in the clip and a box in the frame (0..1, from the top-left corner)."""
    x, y = min(0.98, max(0.0, float(t["x"]))), min(0.98, max(0.0, float(t["y"])))
    w, h = min(1.0 - x, max(0.02, float(t["w"]))), min(1.0 - y, max(0.02, float(t["h"])))
    return {"t": round(max(0.0, float(t["t"])), 3), "x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)}


def _key(target: dict) -> str:
    return hashlib.sha1(json.dumps(clean_target(target), sort_keys=True).encode()).hexdigest()[:12]


def _find(frame: np.ndarray, tmpl: np.ndarray, region: Optional[Tuple[int, int, int, int]], scales=SCALES):
    """Best match of `tmpl` in `frame` (inside `region` = x0, y0, x1, y1). -> (score, x, y, w, h)"""
    fh, fw = frame.shape[:2]
    x0, y0, x1, y1 = region or (0, 0, fw, fh)
    area = frame[y0:y1, x0:x1]
    best = (-1.0, 0, 0, 0, 0)
    for s in scales:
        tw, th = max(6, round(tmpl.shape[1] * s)), max(6, round(tmpl.shape[0] * s))
        if tw > area.shape[1] or th > area.shape[0]:
            continue
        t = tmpl if s == 1.0 else cv2.resize(tmpl, (tw, th), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        res = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED)
        _lo, score, _p, loc = cv2.minMaxLoc(res)
        score = float(score) - (0.0 if s == 1.0 else 0.015)  # prefer "same size" unless another size is clearly better
        if np.isfinite(score) and score > best[0]:
            best = (score, x0 + loc[0], y0 + loc[1], tw, th)
    return best


Point = Tuple[float, float]  # the item's centre: (x, y)


def _walk(frames: List[Optional[np.ndarray]], order: List[int], tmpl0: np.ndarray, box0: Tuple[int, int, int, int]) -> Dict[int, Optional[Point]]:
    """Track through `frames` in the given order of indexes. -> {index: the item's centre in pixels, or None when lost}"""
    out: Dict[int, Optional[Point]] = {}
    tmpl, (bx, by, bw, bh) = tmpl0.copy(), box0
    misses, vx, vy = 0, 0, 0
    for n in order:
        frame = frames[n]
        if frame is None:
            out[n] = None
            vx = vy = 0
            continue
        fh, fw = frame.shape[:2]
        grow = 1.0 + min(misses, 4) * 0.5  # look further away the longer the item has been missing
        mx, my = int(bw * grow) + 8, int(bh * grow) + 8
        # and further the way it is heading, as far as it went in the last step: an item that moves more than its
        # own size in a step is otherwise half outside where we look, and something else that looks like it wins
        region = (max(0, bx + min(vx, 0) - mx), max(0, by + min(vy, 0) - my),
                  min(fw, bx + max(vx, 0) + bw + mx), min(fh, by + max(vy, 0) + bh + my))
        score, x, y, w, h = _find(frame, tmpl, region)
        if score < ACCEPT:  # not where we expected: search the whole frame, with the original look and the current one
            cands = [_find(frame, tmpl0, None, (1.0,)), _find(frame, tmpl, None, (1.0,))]
            score, x, y, w, h = max(cands, key=lambda c: c[0])
            if score < REFIND:
                out[n] = None
                misses += 1
                vx = vy = 0
                continue
        vx, vy = (x - bx, y - by) if misses == 0 else (0, 0)
        misses = 0
        bx, by, bw, bh = x, y, w, h
        out[n] = (bx + bw / 2, by + bh / 2)
        if score >= LEARN:  # adapt slowly; a fast-changing template drifts off the item
            crop = cv2.resize(frame[by:by + bh, bx:bx + bw], (tmpl.shape[1], tmpl.shape[0]))
            tmpl = cv2.addWeighted(tmpl, 0.9, crop, 0.1, 0)
    return out


def track(src: Path, target: dict, start: float, end: float, tmp: Path) -> Tuple[int, List[Optional[List[float]]]]:
    """Track the item over [start, end] of the clip (and from the marked moment to that range).

    -> (k0, pts): pts[i] is the item's centre [x, y] (0..1, from the top-left corner of the picture)
    at clip time (k0 + i) * STEP, None where it was lost."""
    target = clean_target(target)
    k0 = max(0, _floor(min(start, target["t"])))
    k1 = max(k0 + 1, _ceil(max(end, target["t"])))
    if k1 - k0 > MAX_FRAMES:  # keep the part around the requested range
        k0, k1 = (max(k0, k1 - MAX_FRAMES), k1) if target["t"] > end else (k0, k0 + MAX_FRAMES)
    tmp.mkdir(parents=True, exist_ok=True)
    for old in tmp.glob("tk_*.jpg"):
        old.unlink()
    # small frames are enough and fast; a small item gets a larger frame so its template has detail
    width = int(min(960, max(320, 28 / max(target["w"], 0.02))) // 2 * 2)
    media.extract_frames_every(src, k0 * STEP, (k1 - k0) * STEP + 0.05, STEP, tmp / "tk_%05d.jpg", width=width)
    files = [tmp / f"tk_{n:05d}.jpg" for n in range(1, k1 - k0 + 2)]
    frames = [cv2.imread(str(f)) if f.exists() else None for f in files]
    ref_path = tmp / "tk_ref.jpg"
    media.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{target['t']:.3f}", "-i", str(src), "-frames:v", "1",
               "-vf", f"scale={width}:-2", "-q:v", "3", str(ref_path)])
    ref = cv2.imread(str(ref_path))
    for f in tmp.glob("tk_*.jpg"):
        f.unlink()
    n_ref = min(len(frames) - 1, max(0, round(target["t"] / STEP) - k0))
    if ref is None:
        ref = frames[n_ref]
    if ref is None:
        return k0, [None] * len(frames)
    fh, fw = ref.shape[:2]
    bx, by = int(target["x"] * fw), int(target["y"] * fh)
    bw, bh = max(8, int(target["w"] * fw)), max(8, int(target["h"] * fh))
    bx, by = min(bx, fw - bw), min(by, fh - bh)
    tmpl = ref[by:by + bh, bx:bx + bw].copy()
    found = _walk(frames, list(range(n_ref, len(frames))), tmpl, (bx, by, bw, bh))
    found.update(_walk(frames, list(range(n_ref - 1, -1, -1)), tmpl, (bx, by, bw, bh)))
    return k0, [None if found.get(n) is None else [round(found[n][0] / fw, 4), round(found[n][1] / fh, 4)] for n in range(len(frames))]


class Tracks:
    """Tracked positions per clip, cached in <project>/work/track_<clip>.json until the target changes."""

    def __init__(self, work: Path, targets: Optional[dict]):
        self.work = work
        self.targets = targets or {}

    def has(self, cid: str) -> bool:
        return cid in self.targets

    def samples(self, cid: str, src: Path, start: float, end: float) -> Optional[List[Tuple[float, Optional[Point]]]]:
        """[(clip time, (x, y) 0..1 or None)] covering [start, end]; None when the clip has no marked item."""
        target = self.targets.get(cid)
        if not target:
            return None
        cache = self.work / f"track_{cid}.json"
        key = _key(target)
        ka, kb = _floor(start), _ceil(end)
        data = None
        if cache.exists():
            try:
                data = json.loads(cache.read_text(encoding="utf-8"))
            except ValueError:
                data = None
        if not isinstance(data, dict) or data.get("key") != key or not isinstance(data.get("pts"), list):
            data = None  # another item, or a file from before the item's height was kept
        if not data or data["k0"] > ka or data["k0"] + len(data["pts"]) - 1 < kb:
            lo, hi = start, end
            if data:  # widen what we already have instead of forgetting it
                lo, hi = min(lo, data["k0"] * STEP), max(hi, (data["k0"] + len(data["pts"]) - 1) * STEP)
            k0, pts = track(src, target, lo, hi, self.work / "track_tmp")
            data = {"key": key, "k0": k0, "pts": pts}
            self.work.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(data), encoding="utf-8")
        out = []
        for k in range(ka, kb + 1):
            i = k - data["k0"]
            pt = data["pts"][i] if 0 <= i < len(data["pts"]) else None
            out.append((k * STEP, (pt[0], pt[1]) if pt else None))
        return out
