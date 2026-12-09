"""EditPlan -> Instagram-ready MP4 (1080x1920, 30fps, H.264/AAC)."""
from __future__ import annotations

import functools
import json
import math
import re
import statistics
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from . import audio, media
from .captions import build_ass
from .track import Tracks
from .plan import MUSIC_VOLUME, EditPlan, Layer, Segment, write_text_atomic

W, H, FPS = 1080, 1920, 30
_face = None


def _face_detector():
    global _face
    if _face is None:
        _face = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    return _face


GRID = 0.4  # seconds between face samples; a fixed grid on the clip so results can be cached


class FaceCache:
    """Face positions per clip and time, kept in <project>/work/faces.json between renders."""

    def __init__(self, path: Path):
        self.path = path
        self.dirty = False
        try:
            self.data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, ValueError):
            self.data = {}

    def get(self, cid: str, k: int):
        return self.data.get(cid, {}).get(str(k), "missing")

    def put(self, cid: str, k: int, x: Optional[float]) -> None:
        self.data.setdefault(cid, {})[str(k)] = x
        self.dirty = True

    def save(self) -> None:
        """The editor's live preview and a render can both be adding to the file: keep what the
        other one stored since this cache was read."""
        if not self.dirty:
            return
        try:
            disk = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        except (OSError, ValueError):
            disk = {}
        for cid, found in disk.items():
            self.data[cid] = {**found, **self.data.get(cid, {})}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(self.path, json.dumps(self.data))
        self.dirty = False


def _detect_x(img_path: Path) -> Optional[float]:
    img = cv2.imread(str(img_path))
    if img is None:
        return None
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    faces = _face_detector().detectMultiScale(gray, 1.1, 5, minSize=(40, 40))
    if not len(faces):
        return None
    x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
    return round(float((x + w / 2) / img.shape[1]), 4)


def _face_samples(src: Path, cid: str, seg: Segment, tmp: Path, cache: FaceCache, step: int = 1) -> List[Tuple[float, Optional[float]]]:
    """[(source time, face x 0..1 or None)] on the clip's sampling grid, inside the segment."""
    k0, k1 = math.ceil(seg.start / GRID), math.floor(seg.end / GRID)
    ks = list(range(k0, k1 + 1, step)) or [round((seg.start + seg.end) / 2 / GRID)]
    if len(ks) > 60:
        ks = ks[:: math.ceil(len(ks) / 60)]
    if any(cache.get(cid, k) == "missing" for k in ks):
        stride = (ks[1] - ks[0]) if len(ks) > 1 else 1
        for old in tmp.glob("ft_*.jpg"):
            old.unlink()
        try:
            media.extract_frames_every(src, ks[0] * GRID, (ks[-1] - ks[0]) * GRID + 0.05, stride * GRID, tmp / "ft_%04d.jpg")
        except media.FFmpegError:
            pass
        for n, k in enumerate(ks, 1):
            fp = tmp / f"ft_{n:04d}.jpg"
            cache.put(cid, k, _detect_x(fp) if fp.exists() else None)
    return [(k * GRID, cache.get(cid, k)) for k in ks]


def _smooth_track(samples: List[Tuple[float, Optional[float]]]) -> Optional[List[Tuple[float, float]]]:
    """Fill the gaps, drop one-off jumps, smooth. None when no face was found at all."""
    known = [(t, x) for t, x in samples if isinstance(x, (int, float))]
    if not known:
        return None
    ts = [t for t, _ in samples]
    xs = list(np.interp(ts, [t for t, _ in known], [x for _, x in known]))
    if len(xs) >= 3:  # median of 3 removes a single false detection
        xs = [xs[0]] + [sorted(xs[i - 1 : i + 2])[1] for i in range(1, len(xs) - 1)] + [xs[-1]]
        for _ in range(2):  # then a gentle moving average, twice
            xs = [xs[0]] + [(xs[i - 1] + xs[i] + xs[i + 1]) / 3 for i in range(1, len(xs) - 1)] + [xs[-1]]
    return list(zip(ts, [float(x) for x in xs]))


def smooth_item(samples) -> Optional[List[Tuple[float, float, float]]]:
    """[(time, (x, y) or None)] of a tracked item -> [(time, x, y)], gaps filled and smoothed like
    a face track. None when the item was not found at all."""
    xs = _smooth_track([(t, p[0] if p else None) for t, p in samples])
    ys = _smooth_track([(t, p[1] if p else None) for t, p in samples])
    return [(t, x, y) for (t, x), (_, y) in zip(xs, ys)] if xs and ys else None


def _piecewise(points: List[Tuple[float, float]], digits: int = 1, var: str = "t") -> str:
    """ffmpeg expression in `var`: linear between the points, held flat before and after.
    `digits`: decimals of the values (pixels need one, sound levels more)."""
    d = digits
    expr = f"{points[-1][1]:.{d}f}"
    for (t0, p0), (t1, p1) in reversed(list(zip(points, points[1:]))):
        if t1 - t0 < 1e-3:
            continue
        expr = f"if(lt({var},{t1:.3f}),{p0:.{d}f}+({p1 - p0:.{d}f})*({var}-{t0:.3f})/{t1 - t0:.3f},{expr})"
    return f"if(lt({var},{points[0][0]:.3f}),{points[0][1]:.{d}f},{expr})"


def needs_side_crop(dw: int, dh: int) -> bool:
    return dw / dh > W / H + 0.01


def crop_window(dw: int, dh: int, seg: Segment, track: Optional[List[Tuple[float, float]]] = None) -> Optional[dict]:
    """The 9:16 window inside a dw x dh picture: {w, h, y, x}, in pixels; None when the picture
    is 9:16 already. `x` is [(seconds from the segment start, left edge)]: one point for a window
    that stands still, more when it follows the subject. `track` = [(seconds from the segment
    start, subject x 0..1)]: the face for reframe 'auto', the marked item for reframe 'track'.
    Reframe 'fit' shows the whole picture: its window is the middle one, the blurred background."""
    target = W / H
    if needs_side_crop(dw, dh):  # wider than 9:16: crop the sides
        cw = int(dh * target) // 2 * 2
        px = lambda fx: min(max(fx * dw - cw / 2, 0), dw - cw)  # noqa: E731
        fixed = {"left": 0.3, "right": 0.7, "center": 0.5, "fit": 0.5}.get(seg.reframe)
        if fixed is not None or not track:
            return {"w": cw, "h": dh, "y": 0, "x": [(0.0, float(int(px(fixed if fixed is not None else 0.5))))]}
        xs = [x for _, x in track]
        if max(xs) - min(xs) < 0.05:  # the subject barely moves: a steady frame looks better
            return {"w": cw, "h": dh, "y": 0, "x": [(0.0, float(int(px(statistics.median(xs)))))]}
        pts = [(max(0.0, t), px(x)) for t, x in track]
        if len(pts) > 60:
            pts = pts[:: math.ceil(len(pts) / 60)] + [pts[-1]]
        return {"w": cw, "h": dh, "y": 0, "x": pts}
    if dw / dh < target - 0.01:  # taller than 9:16: crop top/bottom
        ch = int(dw / target) // 2 * 2
        return {"w": dw, "h": ch, "y": (dh - ch) // 2, "x": [(0.0, 0.0)]}
    return None


# reframe 'fit': the whole wide picture across the width, and above and below it the middle 9:16 window of
# the same picture, reduced to BACK_W x BACK_H, blurred (5x5 binomial) and darkened. live.js draws the same.
BACK_W, BACK_H, BACK_DIM = 36, 64, 0.8
# The picture gets its mirrored edges (d c b | a b c d) before the blur and loses them after it: ffmpeg's convolution
# mirrors the edges itself, but before ffmpeg 7 it did it one way on the left and top and another on the right and
# bottom, and from 7 on the same way everywhere. With edges of its own the blur never reaches the picture's edge,
# and every ffmpeg gives the same background, the one live.js draws.
BLUR = ("pad=iw+4:ih+4:2:2,fillborders=left=2:right=2:top=2:bottom=2:mode=reflect,convolution="
        + ":".join(f"{p}m='1 4 6 4 1 4 16 24 16 4 6 24 36 24 6 4 16 24 16 4 1 4 6 4 1'" for p in range(3))
        + ":" + ":".join(f"{p}rdiv=1/256" for p in range(3)) + ",crop=iw-4:ih-4:2:2")


def shows_whole(dw: int, dh: int, seg: Segment) -> bool:
    """Is the shot a wide picture shown whole, over its own blurred picture (reframe 'fit')?"""
    return seg.reframe == "fit" and needs_side_crop(dw, dh)


def fit_height(dw: int, dh: int, w: int = W) -> int:
    """Height of a wide picture shown whole across a frame w wide, in even pixels."""
    return max(2, int(w * dh / dw / 2 + 0.5) * 2)


def _fit_head(dw: int, dh: int, seg: Segment, w: int, h: int, flags: str, tone: str) -> str:
    """The picture of a shot shown whole (reframe 'fit'), w x h. The colours are made SDR first, so
    the background and the picture over it are the same."""
    win, fh = crop_window(dw, dh, seg), fit_height(dw, dh, w)
    dim = f"lutyuv=y='16+(val-16)*{BACK_DIM}':u='128+(val-128)*{BACK_DIM}':v='128+(val-128)*{BACK_DIM}'"
    return (f"{tone[1:] + ',' if tone else ''}split[fit_a][fit_b];"
            f"[fit_a]scale={w}:{fh}:flags={flags},setsar=1[fit_fg];"
            f"[fit_b]crop={win['w']}:{win['h']}:{int(win['x'][0][1])}:{win['y']},format=yuv444p,scale={BACK_W}:{BACK_H}:flags=area,"
            f"{BLUR},scale={w}:{h}:flags=bilinear,{dim}[fit_bg];"
            f"[fit_bg][fit_fg]overlay=0:{(h - fh) // 2}:format=yuv420,setsar=1")


def _crop_filter(dw: int, dh: int, seg: Segment, track: Optional[List[Tuple[float, float]]] = None) -> str:
    win = crop_window(dw, dh, seg, track)
    if win is None:
        return ""
    if len(win["x"]) == 1:
        return f"crop={win['w']}:{win['h']}:{int(win['x'][0][1])}:{win['y']},"
    return f"crop={win['w']}:{win['h']}:x='{_piecewise(win['x'])}':y={win['y']},"


def subject_path(seg: Segment, clip: dict, tmp: Path, faces: Optional[FaceCache] = None,
                 tracks: Optional[Tracks] = None, cid: str = "", preview: bool = False,
                 log: Callable[[str], None] = lambda m: None):
    """Where the subject is during the shot -> (track, item).

    track: [(seconds from the segment start, x 0..1)], what the 9:16 window follows across a wide
    picture: the marked item for reframe 'track', faces otherwise. None when the window does not
    follow anything (a fixed reframe, a picture that needs no side crop, nothing found to follow).
    item: [(seconds from the segment start, x, y)], the marked item on a shot with reframe 'track':
    the point a zoom closes in on. None when no item is followed."""
    side = needs_side_crop(clip["display_w"], clip["display_h"])
    src = Path(clip["path"])
    cid = cid or seg.clip_id
    item = None
    if seg.reframe == "track" and tracks is not None and tracks.has(cid) and (side or seg.zoom != "none"):
        instead = ", following faces instead" if side else ""
        samples = None
        try:
            samples = tracks.samples(cid, src, seg.start, seg.end)
        except media.FFmpegError as e:
            log(f"item tracking failed{instead}: {e}")
        if samples and not any(pt is not None for _, pt in samples):
            log(f"{cid}: the marked item was not found in this shot{instead}")
            samples = None
        item = smooth_item(samples) if samples else None
    track = None
    if item and side:
        track = [(t - seg.start, x) for t, x, _ in item]
    elif side and seg.reframe in ("auto", "track"):  # 'auto', or 'track' without a usable item: follow the face
        cache = faces or FaceCache(tmp / "faces.json")
        smooth = _smooth_track(_face_samples(src, cid, seg, tmp, cache, step=2 if preview else 1))
        track = [(t - seg.start, x) for t, x in smooth] if smooth else None
    return track, ([(t - seg.start, x, y) for t, x, y in item] if item else None)


def zoom_rect(base, focus, amount: float, z: float):
    """`base` = (x, y, w, h), zoomed in `z` times on the way to `amount` times at the point `focus`
    = (x, y). At `amount` the focus is in the middle of the window, as far as the window can go
    without leaving `base`; on the way there the window closes in on one fixed point of the
    picture, the way a camera zooms. live.js (zoomRect) is the same arithmetic."""
    bx, by, bw, bh = base
    z = min(max(z, 1.0), max(amount, 1.0))
    if amount <= 1.0 or z <= 1.0:
        return (bx, by, bw, bh)
    k = (1 - 1 / z) / (1 - 1 / amount)
    hx, hy = bw / (2 * amount), bh / (2 * amount)
    cx = min(max(focus[0], bx + hx), bx + bw - hx)
    cy = min(max(focus[1], by + hy), by + bh - hy)
    mx, my = bx + bw / 2 + (cx - bx - bw / 2) * k, by + bh / 2 + (cy - by - bh / 2) * k
    return (mx - bw / z / 2, my - bh / z / 2, bw / z, bh / z)


STILL_ITEM = 0.03   # an item that moves less than this part of the frame's width gets a zoom that stands still
PATH_POINTS = 60    # a path keeps at most this many points


def _thin(pts: list) -> list:
    return pts if len(pts) <= PATH_POINTS else pts[:: math.ceil(len(pts) / PATH_POINTS)] + [pts[-1]]


class Framing:
    """What part of a dw x dh picture is on screen during a shot: the 9:16 window (see crop_window),
    and inside it the window of the zoom. Everything is in pixels of the picture; times are
    seconds of the source from the start of the shot."""

    def __init__(self, dw: int, dh: int, seg: Segment, track=None, item=None):
        self.seg = seg
        win = crop_window(dw, dh, seg, track) or {"w": dw, "h": dh, "y": 0, "x": [(0.0, 0.0)]}
        self.w, self.h, self.y, self.xs = win["w"], win["h"], win["y"], win["x"]
        self.item = None  # [(time, x, y)] of the followed item; one point when it barely moves
        if item:
            pts = [(max(0.0, t), x * dw, y * dh) for t, x, y in item]
            xs, ys = [q[1] for q in pts], [q[2] for q in pts]
            if max(max(xs) - min(xs), max(ys) - min(ys)) < STILL_ITEM * self.w:
                pts = [(0.0, statistics.median(xs), statistics.median(ys))]
            self.item = _thin(pts)

    @staticmethod
    def _along(pts, t: float, k: int) -> float:
        return pts[0][k] if len(pts) == 1 else float(np.interp(t, [q[0] for q in pts], [q[k] for q in pts]))

    def moves(self) -> bool:
        """Does the zoom window change while the shot plays?"""
        seg = self.seg
        keys = seg.zoom == "keys" and len({round(p.v, 3) for p in seg.zooms}) > 1
        return seg.zoom in ("in", "out") or keys or len(self.xs) > 1 or bool(self.item and len(self.item) > 1)

    def base(self, tau: float):
        return (self._along(self.xs, tau, 1), float(self.y), float(self.w), float(self.h))

    def window(self, tau: float, u: float, full: bool = False):
        """(x, y, w, h) of what fills the screen `tau` seconds into the shot, when `u` (0..1) of it
        has played. `full`: with the zoom all the way in, whatever the moment."""
        base = self.base(tau)
        seg = self.seg
        if seg.zoom == "none":
            return base
        if self.item:
            focus = (self._along(self.item, tau, 1), self._along(self.item, tau, 2))
        else:
            focus = (base[0] + seg.zoom_x * base[2], base[1] + seg.zoom_y * base[3])
        return zoom_rect(base, focus, seg.zoom_amount, seg.zoom_amount if full else seg.zoom_at(u, seg.start + tau))


def framing_path(seg: Segment, clip: dict, work: Path, targets: Optional[dict] = None) -> dict:
    """For the live preview in the editor: where the picture is framed during the shot, decided by
    the same code as the render.
    points: [[second of the source clip, left edge of the 9:16 window as a part of the picture's
    width]]; one point = the window stands still.
    focus: [[second of the clip, x, y]] (parts of the picture), the followed item a zoom closes in
    on; one point = it stands still; None when the shot follows no item."""
    dw, dh = clip["display_w"], clip["display_h"]
    tmp = work / "framing"
    tmp.mkdir(parents=True, exist_ok=True)
    faces = FaceCache(work / "faces.json")
    try:
        track, item = subject_path(seg, clip, tmp, faces, Tracks(work, targets))
    finally:
        for f in tmp.glob("ft_*.jpg"):  # the frames the face finder looked at
            f.unlink(missing_ok=True)
    faces.save()
    fr = Framing(dw, dh, seg, track, item)
    side = needs_side_crop(dw, dh)
    return {
        "points": [[round(seg.start + t, 3), round(x / dw, 5) if side else 0.0] for t, x in (fr.xs if side else fr.xs[:1])],
        "focus": [[round(seg.start + t, 3), round(x / dw, 5), round(y / dh, 5)] for t, x, y in fr.item] if fr.item else None,
    }


def crop_path(seg: Segment, clip: dict, work: Path, targets: Optional[dict] = None) -> List[List[float]]:
    """Where the 9:16 window is during the shot (the `points` of framing_path)."""
    return framing_path(seg, clip, work, targets)["points"]


# HDR (iPhone HLG / Dolby Vision, PQ) -> SDR. Without this the colours come out flat and grey.
TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
           "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
_transfer: dict = {}


def clip_is_hdr(clip: dict) -> bool:
    if "transfer" in clip:
        return clip["transfer"] in ("arib-std-b67", "smpte2084")
    path = clip["path"]
    if path not in _transfer:
        try:
            _transfer[path] = media.probe(Path(path)).hdr
        except media.FFmpegError:
            _transfer[path] = False
    return _transfer[path]


def _atempo(speed: float) -> str:
    """Audio filters for a speed change, ending with a comma ('' at normal speed).

    ffmpeg's atempo lets the sound out about 20 ms of source time early, even at tempo 1.0, so it
    is left out at normal speed and compensated with a short delay otherwise."""
    if abs(speed - 1.0) < 1e-3:
        return ""
    parts, s = [], speed
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    parts.append(f"atempo={s:.4f}")
    parts.append(f"adelay=delays={round(20 / speed)}:all=1")
    return ",".join(parts) + ","


def _level_filter(seg: Segment) -> str:
    """The shot's own level, ending with a comma. It sits before any speed change, so `t` counts
    seconds of the source from the in-point, which is how the level points are stored."""
    if not seg.levels:
        vol = seg.volume if seg.volume is not None else 1.0
        return f"volume={vol:.3f},"
    pts = [(p.t - seg.start, p.v) for p in seg.levels]
    # the level is worked out once per block of sound: short blocks, so a fade has no audible steps
    return f"asetnsamples=n=256:p=0,volume='{_piecewise(pts, 4)}':eval=frame,"


DENOISE = 12  # dB taken off the steady noise under speech


@functools.lru_cache(maxsize=None)
def denoise_delay() -> int:
    """How many samples (at 48 kHz) this ffmpeg's afftdn lets the sound out late. The filter does not
    say, and it is not the same in every version, so it is measured once: a click goes in, and where
    it comes out is the delay (25 ms in ffmpeg 6). Left as it is, every cut would open with that
    much silence and the voice would trail the lips."""
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc='if(eq(n\\,6000)\\,0.9\\,0)':s=48000:d=0.5",
                              "-af", "afftdn=nr=12:nf=-80", "-f", "s16le", "-ac", "1", "-"], capture_output=True, timeout=30).stdout
        y = np.abs(np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.int32))
        late = int(np.argmax(y)) - 6000 if len(y) and y.max() > 1000 else 0
        return late if 0 < late < 9600 else 0
    except (OSError, subprocess.SubprocessError):
        return 0


def clean_filter(noise: float) -> str:
    """Less noise under a voice: what is below a voice is cut off (rumble, wind on the microphone),
    and the steady hiss is taken down from where it sits in this clip (`noise`, dB under full scale).
    The sound comes out on time: what the noise filter holds back is cut off the front."""
    late = denoise_delay()
    return (f"highpass=f=80,afftdn=nr={DENOISE}:nf={min(-20.0, max(-80.0, noise)):.1f}"
            + (f",atrim=start_sample={late},asetpts=PTS-STARTPTS" if late else ""))


def voice_filters(plan: EditPlan, index: dict, work: Path, log: Callable[[str], None] = lambda m: None) -> Dict[str, str]:
    """{clip id: the filters its sound goes through first}, for the voice clean-up the plan asks for.
    Only clips in which someone speaks have any: the sound of a shot of the sea is not noise."""
    if not (plan.clean_voice or plan.even_voice):
        return {}
    clean = plan.clean_voice
    if clean and not media.has_filter("afftdn"):
        log("this ffmpeg has no afftdn filter: the background noise is left as it is")
        clean = False
    levels = audio.voice_levels(work, index["clips"])
    gains = audio.voice_gains(levels) if plan.even_voice else {}
    out = {}
    for cid, v in levels.items():
        f = [clean_filter(v["noise"])] if clean else []
        if abs(gains.get(cid, 0.0)) >= 0.05:
            f.append(f"volume={gains[cid]:.1f}dB")
        if f:
            out[cid] = ",".join(f) + ","
    return out


def _music_from(plan: EditPlan, music: Path) -> str:
    """The song from the second the creator chose, ending with a comma. The file is played in a
    loop, so after its end the song goes on from its beginning. The cut is made on the decoded
    sound: seeking inside an MP3 lands only near the asked moment, and the beat would drift."""
    length = media.sound_length(music)
    begin = plan.music_start % length if length > 0.5 else 0.0
    return f"atrim=start={begin:.3f},asetpts=PTS-STARTPTS," if begin > 0.005 else ""


def _music_line(plan: EditPlan) -> str:
    """The level points the creator drew on the music, ending with a comma: `t` counts seconds of the reel."""
    if not plan.music_levels:
        return ""
    return f"asetnsamples=n=256:p=0,volume='{_piecewise([(p.t, p.v) for p in plan.music_levels], 4)}':eval=frame,"


LOOKS = {
    "warm": "colorbalance=rs=0.07:gs=0.02:bs=-0.07:rm=0.05:bm=-0.05,eq=saturation=1.08",
    "cool": "colorbalance=rs=-0.06:bs=0.08:rm=-0.04:bm=0.06,eq=saturation=0.95",
    "bw": "hue=s=0,eq=contrast=1.12",
    "vivid": "eq=saturation=1.35:contrast=1.08",
    "cinematic": "eq=contrast=1.12:saturation=0.85,colorbalance=rs=-0.05:bs=0.06:rh=0.06:bh=-0.05",
    "vintage": "curves=preset=vintage,eq=saturation=0.9",
}


LUT_N = 16  # steps per colour channel in the table below
LOOK_ORDER = ("none",) + tuple(LOOKS)


def look_table() -> bytes:
    """The looks as a colour table, for the live preview in the editor: a PNG with one strip per
    look (in LOOK_ORDER), each LUT_N slices of LUT_N x LUT_N: red runs across a slice, green
    down it, blue from slice to slice. Every strip is the neutral table put through the very
    filters the renderer uses, so the preview shows the colours the video will have."""
    n = LUT_N
    ident = np.zeros((n, n * n, 3), np.uint8)
    ramp = np.round(np.arange(n) * 255 / (n - 1)).astype(np.uint8)
    for b in range(n):
        ident[:, b * n:(b + 1) * n, 0] = ramp[None, :]  # red
        ident[:, b * n:(b + 1) * n, 1] = ramp[:, None]  # green
        ident[:, b * n:(b + 1) * n, 2] = ramp[b]        # blue
    strips = [ident]
    for name in LOOK_ORDER[1:]:
        # 4:4:4 keeps every colour of the table apart (4:2:0 would blend neighbours); the rest is
        # the renderer's own route: video colours in, the look, video colours out
        vf = (f"scale=out_color_matrix=bt709,format=yuv444p,setparams=colorspace=bt709,{LOOKS[name]},"
              "format=yuv444p,scale=in_color_matrix=bt709,format=rgb24")
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{n * n}x{n}", "-i", "pipe:0",
             "-vf", vf, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
            input=ident.tobytes(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0 or len(proc.stdout) != ident.size:
            raise media.FFmpegError(f"look table for {name}: {proc.stderr.decode(errors='replace')[-400:]}")
        strips.append(np.frombuffer(proc.stdout, np.uint8).reshape(ident.shape))
    ok, png = cv2.imencode(".png", cv2.cvtColor(np.vstack(strips), cv2.COLOR_RGB2BGR))
    if not ok:
        raise RuntimeError("could not encode the look table")
    return png.tobytes()


ZOOM_KEYS = 60               # a zoom window that moves is drawn as up to this many straight moves
MAX_CANVAS = 3840 * 2160     # the largest picture a moving zoom window is cut from, in pixels


def _even(v: float) -> int:
    return int(round(v / 2)) * 2


def _zoom_head(fr: Framing, dw: int, dh: int, frames: int, speed: float, w: int, h: int, flags: str, tone: str,
               log: Callable[[str], None] = lambda m: None) -> str:
    """Start of the filter chain of a zoomed shot: the zoom window, cut from the source picture
    itself (so a zoom uses every pixel the footage has), brought to w x h at the output's pace.

    A window that stands still is one crop. A window that moves (a push-in, a pull-out, a zoom on
    a subject that is followed) is taken from the part of the picture it passes over with ffmpeg's
    `perspective` filter, which places it to a fraction of a pixel on every frame; whole-pixel
    steps would show as a tremble in a slow zoom."""
    pace = f"setpts=PTS/{speed:.4f},fps={FPS}:start_time=0,tpad=stop_mode=clone:stop_duration=2"
    last = max(frames - 1, 1)
    first = media.perspective_first_frame() if fr.moves() else None
    if fr.moves() and first is None:
        log("this ffmpeg cannot move a zoom window (its 'perspective' filter is missing): the zoom stands still")
    if first is None:
        x, y, rw, rh = fr.window(last / 2 / FPS * speed, 0.5, full=fr.moves())
        cw, ch = min(dw // 2 * 2, max(2, _even(rw))), min(dh // 2 * 2, max(2, _even(rh)))
        x, y = min(max(0, int(round(x))), dw - cw), min(max(0, int(round(y))), dh - ch)
        return f"crop={cw}:{ch}:{x}:{y},scale={w}:{h}:flags={flags},setsar=1{tone},{pace}"
    n_keys = min(last, ZOOM_KEYS)
    at = [last * k / n_keys for k in range(n_keys + 1)]
    # a zoom point is a corner of the move: the window is placed on it exactly, or a quick move in
    # on a word would be rounded off into a slow one
    seg = fr.seg
    corners = [(p.t - seg.start) / speed * FPS for p in seg.zooms] if seg.zoom == "keys" else []
    at = sorted(set(at) | {round(min(float(last), max(0.0, n)), 3) for n in corners})
    at = [n for k, n in enumerate(at) if k == 0 or n - at[k - 1] > 1e-3]
    keys = [(n, fr.window(n / FPS * speed, n / last)) for n in at]
    # the part of the picture the window passes over, and how large it has to be kept: large
    # enough that the tightest window still has a source pixel for every pixel of the output
    x0 = max(0, math.floor(min(r[0] for _, r in keys) / 2) * 2)
    y0 = max(0, math.floor(min(r[1] for _, r in keys) / 2) * 2)
    x1 = min(dw // 2 * 2, math.ceil(max(r[0] + r[2] for _, r in keys) / 2) * 2)
    y1 = min(dh // 2 * 2, math.ceil(max(r[1] + r[3] for _, r in keys) / 2) * 2)
    uw, uh = max(2, x1 - x0), max(2, y1 - y0)
    tight = min(r[2] for _, r in keys)
    f = min(1.0, w / tight, math.sqrt(MAX_CANVAS / (uw * uh)))
    cw, ch = (uw, uh) if f > 0.999 else (max(2, _even(uw * f)), max(2, _even(uh * f)))
    sx, sy = cw / uw, ch / uh
    # the filter maps the centre of its first pixel to the corner it is given, hence the half pixels
    left = [(n + first, (r[0] - x0) * sx + 0.5 * r[2] * sx / cw - 0.5) for n, r in keys]
    top = [(n + first, (r[1] - y0) * sy + 0.5 * r[3] * sy / ch - 0.5) for n, r in keys]
    right = [(n, v + r[2] * sx) for (n, v), (_, r) in zip(left, keys)]
    bottom = [(n, v + r[3] * sy) for (n, v), (_, r) in zip(top, keys)]
    xa, xb, ya, yb = (_piecewise(pts, 3, "in") for pts in (left, right, top, bottom))
    smooth = "cubic" if tight * sx < w - 1 else "linear"  # cubic when the picture is being enlarged: it keeps more detail
    return (f"crop={uw}:{uh}:{x0}:{y0},{pace}," + (f"scale={cw}:{ch}:flags={flags}," if (cw, ch) != (uw, uh) else "")
            + f"setsar=1{tone},perspective=x0='{xa}':y0='{ya}':x1='{xb}':y1='{ya}':x2='{xa}':y2='{yb}':x3='{xb}':y3='{yb}'"
            + f":interpolation={smooth}:sense=source:eval=frame,scale={w}:{h}:flags={flags}")


SAMPLES_PER_FRAME = 48000 // FPS  # 1600: at 48 kHz every video frame is a whole number of audio samples


def frame_layout(plan: EditPlan) -> Tuple[List[int], List[int]]:
    """-> (frames of every rendered shot, frames of every transition into the next shot).

    Video is made of whole frames, and the plan's times are not. If every shot were simply
    rounded to frames, the rounding would add up along the reel and the subtitles (timed from
    the plan) would slide off the words. So the lengths are chosen such that every shot starts
    within half a frame of where the plan's timeline puts it, however long the reel is."""
    tl = plan.timeline()
    n = len(plan.segments)
    starts = []
    for s, _ in tl:
        f = round(s * FPS)
        starts.append(f if not starts else max(starts[-1] + 1, f))
    starts.append(max(starts[-1] + 1, round(plan.duration() * FPS)))
    tds = []
    for i in range(n):
        td = plan.transition_at(i)
        tds.append(min(max(2, round(td * FPS)), starts[i + 1] - starts[i]) if td else 0)
    frames = [starts[i + 1] - starts[i] + tds[i] for i in range(n)]
    for i in range(n - 1):  # a transition is never longer than the shot it leads into
        tds[i] = max(0, min(tds[i], frames[i + 1] - 1))
        frames[i] = starts[i + 1] - starts[i] + tds[i]
    return frames, tds


def render_segment(seg: Segment, clip: dict, out: Path, tmp: Path, preview: bool = False,
                   faces: Optional[FaceCache] = None, cid: str = "", log: Callable[[str], None] = lambda m: None,
                   tracks: Optional[Tracks] = None, frames: Optional[int] = None, intermediate: bool = False,
                   size: Optional[Tuple[int, int]] = None, whole: bool = False, voice: str = "") -> None:
    """Render one shot as a vertical clip of exactly `frames` frames, with sound of exactly the same
    length (to the sample). `intermediate`: uncompressed sound, for files that are joined later
    (AAC adds a few milliseconds at the start of every file, which would add up at every cut).
    `size`: the picture's size when it is not the frame's (a layer's window); `whole`: the whole
    picture is scaled to that size, nothing is cropped (a layer that shows its picture in its own shape).
    `voice`: the clean-up filters of this clip's sound (voice_filters), ahead of the shot's own level."""
    src = Path(clip["path"])
    cid = cid or seg.clip_id
    track, item = subject_path(seg, clip, tmp, faces, tracks, cid, preview, log)
    speed = seg.speed or 1.0
    if frames is None:
        frames = max(1, round((seg.end - seg.start) / speed * FPS))
    dur = frames / FPS
    w, h = size or ((W // 2, H // 2) if preview else (W, H))
    hdr = clip_is_hdr(clip)
    if hdr and not media.has_filter("zscale"):
        log("HDR footage, but this ffmpeg has no zscale filter: colours may look flat (install ffmpeg-full)")
        hdr = False
    dw, dh = clip["display_w"], clip["display_h"]
    flags, tone = "bilinear" if preview else "lanczos", f",{TONEMAP}" if hdr else ""
    if whole:
        head = f"scale={w}:{h}:flags={flags},setsar=1{tone},setpts=PTS/{speed:.4f},fps={FPS}:start_time=0,tpad=stop_mode=clone:stop_duration=2"
    elif shows_whole(dw, dh, seg):  # no zoom on a picture shown whole (see director.sanitize)
        head = _fit_head(dw, dh, seg, w, h, flags, tone) + f",setpts=PTS/{speed:.4f},fps={FPS}:start_time=0,tpad=stop_mode=clone:stop_duration=2"
    elif seg.zoom == "none":
        head = (_crop_filter(dw, dh, seg, track) + f"scale={w}:{h}:flags={flags},setsar=1{tone}"
                + f",setpts=PTS/{speed:.4f},fps={FPS}:start_time=0,tpad=stop_mode=clone:stop_duration=2")
    else:
        head = _zoom_head(Framing(dw, dh, seg, track, item), dw, dh, frames, speed, w, h, flags, tone, log)
    vf = head + (f",{LOOKS[seg.look]}" if seg.look in LOOKS else "") + ",setsar=1,format=yuv420p"
    # the picture and the sound are both cut to the same exact length; the source is read a little
    # past the out-point, because whole frames can need a fraction more than the plan's time
    exact = f"aformat=sample_fmts=s16:channel_layouts=stereo,apad,atrim=end_sample={frames * SAMPLES_PER_FRAME}"
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{seg.start:.3f}", "-t", f"{dur * speed + 0.25:.3f}", "-i", str(src)]
    if seg.keep_audio and clip["has_audio"]:
        # async + first_pts: the sound starts at the in-point even when the file's audio track starts late
        af = f"aresample=48000:async=1:first_pts=0,{voice}{_level_filter(seg)}{_atempo(speed)}{exact}"
        cmd += ["-vf", vf, "-af", af]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-vf", vf, "-af", exact, "-map", "0:v:0", "-map", "1:a:0"]
    cmd += ["-frames:v", str(frames), "-c:v", "libx264", "-preset", "ultrafast" if preview else "veryfast",
            "-crf", "26" if preview else "17", "-pix_fmt", "yuv420p"]
    if hdr:
        cmd += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    cmd += (["-c:a", "pcm_s16le"] if intermediate else ["-c:a", "aac", "-b:a", "192k"]) + ["-ar", "48000", str(out)]
    media.run(cmd)


def _join(plan: EditPlan, parts: list, tds: List[int], tmp: Path, preview: bool) -> Path:
    """Join the rendered shots: a plain copy when every join is a cut, else an xfade/acrossfade chain.
    `tds`: frames of the transition after every shot (see frame_layout). The shots are exact to the
    frame and to the audio sample, so nothing drifts however many joins there are."""
    body = tmp / "body.mov"
    n = len(parts)
    if not any(tds[: n - 1]):
        concat_list = tmp / "concat.txt"
        concat_list.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
        media.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(body)])
        return body

    cmd = ["ffmpeg", "-y", "-v", "error"]
    for p in parts:
        cmd += ["-i", str(p)]
    fc = []
    # every shot with the labels of the first: shots from different footage say different things about their colours
    # (a photo bt709, a file that says nothing), and from ffmpeg 7.1 on a filter that joins them converts the ones that
    # differ. The pictures are joined as they are, as the plain copy above does
    labels = media.colour_labels(parts[0])
    for k in range(n):
        fc.append(f"[{k}:v]setparams={labels},settb=AVTB,setpts=PTS-STARTPTS[v{k}];"
                  f"[{k}:a]asettb=AVTB,asetpts=PTS-STARTPTS[a{k}]")
    lens = [round(media.probe(p).duration * FPS) for p in parts]  # frames
    cur_v, cur_a, acc = "v0", "a0", lens[0]
    for k in range(1, n):
        td = tds[k - 1]
        vo, ao = f"vj{k}", f"aj{k}"
        if td > 0:
            kind = plan.segments[k - 1].transition
            fc.append(f"[{cur_v}][v{k}]xfade=transition={kind}:duration={td / FPS:.5f}:offset={(acc - td) / FPS:.5f},settb=AVTB[{vo}]")
            fc.append(f"[{cur_a}][a{k}]acrossfade=ns={td * SAMPLES_PER_FRAME}[{ao}]")
            acc += lens[k] - td
        else:
            fc.append(f"[{cur_v}][v{k}]concat=n=2:v=1:a=0,settb=AVTB[{vo}]")
            fc.append(f"[{cur_a}][a{k}]concat=n=2:v=0:a=1[{ao}]")
            acc += lens[k]
        cur_v, cur_a = vo, ao
    cmd += ["-filter_complex", ";".join(fc), "-map", f"[{cur_v}]", "-map", f"[{cur_a}]", "-frames:v", str(acc),
            "-c:v", "libx264", "-preset", "ultrafast" if preview else "veryfast", "-crf", "26" if preview else "16",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "pcm_s16le", "-ar", "48000", str(body)]
    media.run(cmd)
    return body


# ---------------------------------------------------------------------------- layers over the picture
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


def read_image(path: Path) -> Optional[np.ndarray]:
    """An uploaded image as BGRA, 8 bits; None when it cannot be read. A photo is turned the way its
    camera says (EXIF), as a browser shows it."""
    flat = path.suffix.lower() in (".jpg", ".jpeg")
    img = cv2.imread(str(path), cv2.IMREAD_COLOR if flat else cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    if img.dtype != np.uint8:
        img = (img / 257).astype(np.uint8) if img.dtype == np.uint16 else img.astype(np.uint8)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    return img


def image_size(path: Path) -> Optional[Tuple[int, int]]:
    img = read_image(path)
    return None if img is None else (img.shape[1], img.shape[0])


def corner_mask(w: int, h: int, corner: float) -> np.ndarray:
    """How solid every pixel of a w x h window with rounded corners is, 0-255. `corner`: the radius as
    a part of the window's width. live.js draws the same shape (the shader's `round`)."""
    r = min(corner * w, w / 2, h / 2)
    k = 4  # drawn four times as large and reduced: soft edges
    big = np.zeros((h * k, w * k), np.uint8)
    R = int(round(r * k))
    cv2.rectangle(big, (R, 0), (w * k - 1 - R, h * k - 1), 255, -1)
    cv2.rectangle(big, (0, R), (w * k - 1, h * k - 1 - R), 255, -1)
    for cx in (R, w * k - 1 - R):
        for cy in (R, h * k - 1 - R):
            cv2.circle(big, (cx, cy), R, 255, -1)
    return cv2.resize(big, (w, h), interpolation=cv2.INTER_AREA)


def layer_frames(layer: Layer, total_frames: int) -> Tuple[int, int]:
    """(first frame, number of frames) of a layer in a reel of `total_frames`; no frames when it
    starts after the end. timing.js (layerFrames) counts the same."""
    f0 = max(0, int(math.floor(layer.at * FPS + 0.5)))
    n = max(1, int(math.floor(layer.out_duration() * FPS + 0.5)))
    return f0, max(0, min(n, total_frames - f0))


def _render_layers(plan: EditPlan, index: dict, proj: Path, tmp: Path, preview: bool, faces: FaceCache, tracks: Tracks,
                   total_frames: int, log: Callable[[str], None], voice: Optional[Dict[str, str]] = None) -> List[dict]:
    """Make every layer ready for the final pass: its picture at the size of its window (footage: a
    file with picture and sound; an image: a PNG), and a mask when its corners are round.
    Returns [{layer, file, mask, left, top, w, h, f0, frames, sound}] in the plan's order."""
    fw, fh = (W // 2, H // 2) if preview else (W, H)
    out = []
    for k, layer in enumerate(plan.layers, 1):
        f0, frames = layer_frames(layer, total_frames)
        if frames < 1:
            continue
        item = {"layer": layer, "f0": f0, "frames": frames, "mask": None, "sound": False}
        if layer.kind == "image":
            src = proj / "images" / Path(layer.image).name
            img = read_image(src) if src.is_file() else None
            if img is None:
                log(f"layer {k}: the image {layer.image!r} is missing, left out")
                continue
            left, top, w, h = layer.box(img.shape[1], img.shape[0], fw, fh)
            small = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA if w < img.shape[1] else cv2.INTER_CUBIC)
            if layer.corner > 0:
                small[:, :, 3] = (small[:, :, 3].astype(np.uint16) * corner_mask(w, h, layer.corner) // 255).astype(np.uint8)
            f = tmp / f"lay_{k:03d}.png"
            cv2.imwrite(str(f), small)
        else:
            clip = index["clips"].get(layer.clip_id)
            if clip is None:
                continue
            log(f"layer {k}/{len(plan.layers)}: {layer.clip_id} {layer.start:.2f}-{layer.end:.2f}")
            left, top, w, h = layer.box(clip["display_w"], clip["display_h"], fw, fh)
            f = tmp / f"lay_{k:03d}.mov"
            render_segment(layer.as_segment(), clip, f, tmp, preview, faces, layer.clip_id, log, tracks,
                           frames=frames, intermediate=True, size=(w, h), whole=layer.whole(),
                           voice=(voice or {}).get(layer.clip_id, ""))
            item["sound"] = bool(layer.keep_audio and clip["has_audio"] and layer.volume > 0)
            if layer.corner > 0:
                item["mask"] = tmp / f"lay_{k:03d}_mask.png"
                cv2.imwrite(str(item["mask"]), corner_mask(w, h, layer.corner))
        out.append({**item, "file": f, "left": left, "top": top, "w": w, "h": h})
    return out


def _layer_graph(layers: List[dict], first_input: int, matrix: str = "bt709",
                 labels: str = "colorspace=unknown:color_primaries=unknown:color_trc=unknown") -> Tuple[List[str], str, str, List[str]]:
    """The final pass with layers. Returns (inputs, picture graph, sound graph, sound labels):
    the picture graph takes [0:v] and leaves [pic]; every layer with sound leaves one label.
    `matrix`: the colour matrix of the footage under the layers. `labels`: its colour labels (media.colour_labels),
    which every layer is given, so that overlay takes it as it is (ffmpeg 7.1 on converts one that says otherwise)."""
    inputs, vf, af, heard = [], [], [], []
    cur, n = "0:v", first_input
    for k, it in enumerate(layers):
        layer, dur, t0 = it["layer"], it["frames"] / FPS, it["f0"] / FPS
        still = it["file"].suffix == ".png"
        inputs += (["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.5f}"] if still else []) + ["-i", str(it["file"])]
        vi = n
        n += 1
        # an image is RGB: it is turned into video with the colour matrix of the footage, or its colours would shift
        chain = f"[{vi}:v]" + (f"scale=out_color_matrix={matrix}:out_range=tv," if still else "") + f"format=yuva420p,setparams={labels}"
        if it["mask"] is not None:
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.5f}", "-i", str(it["mask"])]
            vf.append(f"{chain}[ly{k}c];[{n}:v]format=gray[ly{k}m]")
            chain = f"[ly{k}c][ly{k}m]alphamerge"
            n += 1
        fade = min(layer.fade, dur / 2)
        if fade > 1e-3:
            chain += f",fade=t=in:st=0:d={fade:.3f}:alpha=1,fade=t=out:st={dur - fade:.3f}:d={fade:.3f}:alpha=1"
        vf.append(f"{chain},setpts=PTS-STARTPTS+{t0:.5f}/TB[ly{k}]")
        half = 0.5 / FPS
        vf.append(f"[{cur}][ly{k}]overlay={it['left']}:{it['top']}:eof_action=pass:format=yuv420:"
                  f"enable='between(t,{t0 - half:.5f},{t0 + dur - half:.5f})'[ly{k}o]")
        cur = f"ly{k}o"
        if it["sound"]:
            a = f"[{vi}:a]"
            if fade > 1e-3:
                a += f"afade=t=in:st=0:d={fade:.3f},afade=t=out:st={dur - fade:.3f}:d={fade:.3f},"
            af.append(f"{a}adelay=delays={it['f0'] * SAMPLES_PER_FRAME}S:all=1[lya{k}]")
            heard.append(f"lya{k}")
    vf.append(f"[{cur}]null[pic]")
    return inputs, ";".join(vf), ";".join(af), heard


def _sound_graph(plan: EditPlan, proj: Path, first_input: int, total: float,
                 log: Callable[[str], None] = print) -> Tuple[List[str], str, List[str], List[str]]:
    """The effects and voice-over of the plan, for the final mix. Returns (inputs, graph, voice labels,
    effect labels): every sound is cut from its file, set to its level and its fades (plan.Sound.level_at)
    and delayed to its moment. A voice joins the speech, so the music goes quieter under it; an effect
    is mixed in after that, and the music stays as it is under it."""
    inputs, af, voices, effects = [], [], [], []
    n = first_input
    for k, s in enumerate(plan.sounds):
        f = proj / "sounds" / Path(s.file).name
        if not f.is_file():
            log(f"sound {s.file}: the file is missing, left out")
            continue
        d = min(s.out_duration(), total - s.at, media.sound_length(f) - s.start)
        if d < 0.02 or s.volume <= 0:
            continue
        inputs += ["-i", str(f)]
        chain = (f"[{n}:a]atrim=start={s.start:.3f}:end={s.start + d:.3f},asetpts=PTS-STARTPTS,aresample=48000,"
                 f"aformat=channel_layouts=stereo,volume={s.volume:.3f}")
        fade = min(s.fade, d / 2)
        if fade > 1e-3:
            chain += f",afade=t=in:st=0:d={fade:.3f},afade=t=out:st={d - fade:.3f}:d={fade:.3f}"
        af.append(f"{chain},adelay=delays={int(round(s.at * 48000))}S:all=1[snd{k}]")
        (voices if s.kind == "voice" else effects).append(f"snd{k}")
        n += 1
    return inputs, ";".join(af), voices, effects


LOUDNESS = -14.0  # LUFS: how loud the finished reel is, the level Instagram plays at
CEILING = -1.5    # dBFS: no peak goes above this


def _loudness_gain(inputs: List[str], mix: str, total: float, cwd: Path) -> float:
    """dB to add to the mixed sound so the reel lands on LOUDNESS. It is one steady gain for the
    whole reel, so what was made quiet on purpose (a fade, a lowered piece, music under speech)
    stays quiet. ffmpeg's one-pass loudnorm rides the level instead, which undoes such changes."""
    err = media.run(["ffmpeg", "-hide_banner", "-nostats", "-v", "info", *inputs, "-filter_complex",
                     f"{mix},loudnorm=I={LOUDNESS}:TP={CEILING}:LRA=11:print_format=json[a]",
                     "-map", "[a]", "-t", f"{total:.3f}", "-f", "null", "-"], capture=True, cwd=cwd)
    found = re.findall(r'"input_i"\s*:\s*"([^"]+)"', err)
    try:
        measured = float(found[-1])
    except (IndexError, ValueError):
        return 0.0
    if not math.isfinite(measured) or measured < -65:  # silence: nothing to bring up
        return 0.0
    return min(20.0, max(-20.0, LOUDNESS - measured))


def _limiter() -> str:
    """Catches the peaks the gain pushed over the ceiling, without touching anything below it."""
    f = f"alimiter=limit={10 ** (CEILING / 20):.4f}:attack=5:release=60:level=0"
    # `latency`: the limiter looks 5 ms ahead; with it the sound stays in place instead of arriving 5 ms late
    return f + (":latency=1" if media.filter_has_option("alimiter", "latency") else "")


def render(
    plan: EditPlan,
    index: dict,
    proj: Path,
    out_path: Path,
    music: Optional[Path] = None,
    font: str = "Arial",
    log: Callable[[str], None] = print,
    preview: bool = False,
    style: Optional[dict] = None,
    targets: Optional[dict] = None,
    music_volume: float = MUSIC_VOLUME,
) -> Path:
    """preview=True: half resolution, fastest encoder settings, no cover/post files.
    targets: {clip id: item the creator marked for tracking}, used by shots with reframe 'track'.
    music_volume: level of the music track, 1.0 = as loud as the file (it still ducks under speech)."""
    if not media.has_filter("ass"):
        raise media.FFmpegError(
            "This ffmpeg was built without subtitle support (libass). "
            "On a Mac: `brew install ffmpeg-full`, then put it first on PATH "
            "(brew prints how), or reinstall ffmpeg with libass."
        )
    proj = proj.resolve()
    out_path = out_path.resolve()
    music_volume = min(1.0, max(0.0, float(music_volume)))
    music = music.resolve() if music and music_volume > 0 else None
    tmp = proj / "work" / ("render_preview" if preview else "render")
    tmp.mkdir(parents=True, exist_ok=True)
    if not plan.segments:
        raise ValueError("The edit plan has no segments.")

    faces = FaceCache(proj / "work" / "faces.json")
    tracks = Tracks(proj / "work", targets)
    for old in list(tmp.glob("seg_*.mp4")) + list(tmp.glob("seg_*.mov")) + list(tmp.glob("body.*")) + list(tmp.glob("lay_*")):
        old.unlink()
    frames, tds = frame_layout(plan)
    voice = voice_filters(plan, index, proj / "work", log)
    if voice:
        log("voice clean-up")
    parts = []
    for i, seg in enumerate(plan.segments, 1):
        log(f"segment {i}/{len(plan.segments)}: {seg.clip_id} {seg.start:.2f}-{seg.end:.2f} ({seg.role})")
        p = tmp / f"seg_{i:03d}.mov"
        render_segment(seg, index["clips"][seg.clip_id], p, tmp, preview, faces, seg.clip_id, log, tracks,
                       frames=frames[i - 1], intermediate=True, voice=voice.get(seg.clip_id, ""))
        parts.append(p)
    total_frames = sum(frames) - sum(tds[: len(parts) - 1])
    layers = _render_layers(plan, index, proj, tmp, preview, faces, tracks, total_frames, log, voice)
    faces.save()

    if any(tds[: len(parts) - 1]):
        log("transitions")
    body = _join(plan, parts, tds, tmp, preview)
    total = total_frames / FPS

    # The subtitle file is passed by a plain relative name, with ffmpeg run inside `tmp`:
    # no path quoting/escaping, which differs between ffmpeg versions and platforms.
    ass = tmp / "captions.ass"
    build_ass(plan, index, ass, font=font, style=style)
    vchain = "ass=filename=captions.ass"
    achain = ""
    if plan.fade_in:
        vchain += ",fade=t=in:st=0:d=0.5"
        achain += ",afade=t=in:st=0:d=0.4"
    if plan.fade_out:
        vchain += f",fade=t=out:st={max(0, total - 0.7):.3f}:d=0.7"
        achain += f",afade=t=out:st={max(0, total - 0.8):.3f}:d=0.8"

    log("final mix: subtitles, loudness, music")
    inputs = ["-i", str(body)]
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
    # what is over the picture: drawn under the subtitles and texts, its sound mixed with the pieces' own
    matrix = "bt709" if any(it["file"].suffix == ".png" for it in layers) and media.probe(body).space == "bt709" else "bt601"
    lay_in, lay_v, lay_a, heard = _layer_graph(layers, 2 if music else 1, matrix, media.colour_labels(body) if layers else "")
    inputs += lay_in
    # effects and voice-over: a voice is part of what is said (the music ducks under it), an effect is not
    snd_in, snd_a, voices, effects = _sound_graph(plan, proj, (2 if music else 1) + lay_in.count("-i"), total, log)
    inputs += snd_in
    labels = lambda names: "".join(f"[{x}]" for x in names)  # noqa: E731
    head = [g for g in (lay_a, snd_a) if g]
    spoken = "[0:a]"
    if heard or voices:
        spoken = "[said]"
        head.append(f"[0:a]{labels(heard + voices)}amix=inputs={len(heard) + len(voices) + 1}:duration=first:normalize=0[said]")
    head = "".join(g + ";" for g in head)
    if music:
        mix = (
            f"{head}{spoken}asplit=2[voice][key];"
            f"[1:a]{_music_from(plan, music)}aresample=48000,aformat=channel_layouts=stereo,volume={music_volume:.3f},{_music_line(plan)}afade=t=out:st={max(0, total - 1.5):.2f}:d=1.5[m];"
            "[m][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck];"
            f"[voice][duck]{labels(effects)}amix=inputs={2 + len(effects)}:duration=first:normalize=0{achain}"
        )
    elif effects:
        mix = f"{head}{spoken}{labels(effects)}amix=inputs={1 + len(effects)}:duration=first:normalize=0{achain}"
    else:
        mix = f"{head}{spoken}anull{achain}"
    gain = _loudness_gain(inputs, mix, total, tmp)
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs]
    fc = f"{lay_v};[pic]{vchain}[v];{mix},volume={gain:.2f}dB,{_limiter()}[a]"
    cmd += [
        "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", "ultrafast" if preview else "medium", "-crf", "26" if preview else "18",
        "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out_path),
    ]
    media.run(cmd, cwd=tmp)
    if preview:
        return out_path

    media.extract_frame(out_path, plan.cover_time, out_path.with_name(out_path.stem + "_cover.jpg"), box=1920)
    tags = " ".join(h if h.startswith("#") else f"#{h}" for h in plan.hashtags)
    out_path.with_name(out_path.stem + "_post.txt").write_text(f"{plan.ig_caption}\n\n{tags}\n", encoding="utf-8")
    return out_path
