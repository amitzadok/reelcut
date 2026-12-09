"""Thin wrappers around ffmpeg/ffprobe."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from functools import lru_cache
from typing import List, Optional, Tuple


class FFmpegError(RuntimeError):
    pass


def require_ffmpeg() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise FFmpegError(f"{tool} not found. Run the install line from GUIDE.md again, or install ffmpeg (e.g. `brew install ffmpeg`).")


def run(cmd: List[str], capture: bool = False, cwd: Optional[Path] = None) -> str:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise FFmpegError(f"Command failed: {' '.join(cmd[:6])} ...\n{tail}")
    return proc.stderr if capture else proc.stdout


@lru_cache(maxsize=None)
def has_filter(name: str) -> bool:
    out = run(["ffmpeg", "-hide_banner", "-filters"])
    return any(line.split()[1:2] == [name] for line in out.splitlines() if line.strip())


@lru_cache(maxsize=None)
def filter_has_option(name: str, option: str) -> bool:
    out = run(["ffmpeg", "-hide_banner", "-h", f"filter={name}"])
    return any(line.split()[:1] == [option] for line in out.splitlines())


@lru_cache(maxsize=None)
def perspective_first_frame() -> Optional[int]:
    """The number ffmpeg's `perspective` filter gives the first frame in its `in` variable, which
    a moving zoom window is timed by. It is 1 in ffmpeg 6, and nothing promises that, so it is
    measured: a picture whose brightness is its x position is shown through a window that starts
    16 pixels further right for every count. None when this ffmpeg cannot move a window per frame."""
    win = "x0='in*16':y0=0:x1='in*16+64':y1=0:x2='in*16':y2=16:x3='in*16+64':y3=16:eval=frame"
    try:
        out = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x16:r=30,format=gray,geq=lum='X'",
             "-vf", f"perspective={win}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0 or len(out.stdout) < 256 * 16:
        return None
    first = round(out.stdout[8 * 256] / 16)  # the first pixel of a row in the middle
    return first if 0 <= first <= 3 else None


HDR_TRANSFERS = ("arib-std-b67", "smpte2084")  # HLG (iPhone) and PQ


@dataclass
class ProbeInfo:
    duration: float
    width: int
    height: int
    fps: float
    rotation: int
    has_audio: bool
    transfer: str = ""
    space: str = ""     # the colour matrix the file names (bt709, smpte170m...), "" when it names none

    @property
    def hdr(self) -> bool:
        """HLG (iPhone, Dolby Vision 8.4) or PQ footage: needs tone mapping to look right as SDR."""
        return self.transfer in HDR_TRANSFERS

    @property
    def display_size(self) -> Tuple[int, int]:
        """Width/height as the viewer sees them (phone footage is often rotated)."""
        if self.rotation % 180 == 90:
            return self.height, self.width
        return self.width, self.height


def probe(path: Path) -> ProbeInfo:
    out = run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    ])
    data = json.loads(out)
    v = next((s for s in data["streams"] if s.get("codec_type") == "video"), None)
    if v is None:
        raise FFmpegError(f"{path} has no video stream")
    has_audio = any(s.get("codec_type") == "audio" for s in data["streams"])
    num, _, den = (v.get("avg_frame_rate") or "30/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    rotation = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rotation = int(sd["rotation"])
    rotation = rotation or int(v.get("tags", {}).get("rotate", 0))
    duration = float(data["format"].get("duration") or v.get("duration") or 0)
    return ProbeInfo(duration, int(v["width"]), int(v["height"]), fps or 30.0, abs(rotation), has_audio,
                     v.get("color_transfer") or "", v.get("color_space") or "")


# ---- photos: a photo in the raw footage becomes a clip of its own, a still picture without sound
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
PHOTO_SECONDS = 60.0   # how long that clip is: the longest a photo can stay on screen as one piece
PHOTO_LONG = 3840      # its long side at most, in pixels: room for a zoom on a detail
PHOTO_FPS = 10         # a picture that stands still needs few frames; whatever shows it brings it to its own pace
PHOTO_ROUND = 10       # seconds between its key frames: the picture is coded once, and that stretch is repeated
SRGB_PROFILE = Path("/System/Library/ColorSync/Profiles/sRGB Profile.icc")   # macOS


def is_photo(path) -> bool:
    return Path(path).suffix.lower() in PHOTO_EXT


def read_photo(src: Path):
    """The pixels of a photo (BGR, 8 bits), the right way up. HEIC, which OpenCV does not read,
    goes through macOS's `sips` first (and into sRGB, so an iPhone's wide colours come out as shot)."""
    import cv2
    import numpy as np

    def pixels(f: Path):
        try:
            return cv2.imdecode(np.fromfile(str(f), np.uint8), cv2.IMREAD_COLOR)   # turns the picture as the camera noted
        except (OSError, ValueError, cv2.error):
            return None

    img = pixels(src)
    if img is None and src.suffix.lower() in (".heic", ".heif") and shutil.which("sips"):
        with tempfile.TemporaryDirectory() as tmp:
            jpg = Path(tmp) / "photo.jpg"
            cmd = ["sips", "-s", "format", "jpeg", "-s", "formatOptions", "95"]
            cmd += ["--matchTo", str(SRGB_PROFILE)] if SRGB_PROFILE.is_file() else []
            try:
                subprocess.run(cmd + [str(src), "--out", str(jpg)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            except (OSError, subprocess.SubprocessError):
                pass
            img = pixels(jpg) if jpg.is_file() else None
    if img is None:
        heic = src.suffix.lower() in (".heic", ".heif") and not shutil.which("sips")
        raise FFmpegError(f"cannot read the photo {src.name}" + (" (HEIC photos are read on macOS only; export it as JPEG)" if heic else ""))
    return img


# the colour labels setparams knows, by the names ffprobe gives them
_LABELS = {
    "color_space": {"bt709", "fcc", "bt470bg", "smpte170m", "smpte240m", "ycgco", "bt2020nc", "bt2020c", "gbr"},
    "color_primaries": {"bt709", "bt470m", "bt470bg", "smpte170m", "smpte240m", "film", "bt2020", "smpte428",
                        "smpte431", "smpte432", "jedec-p22"},
    "color_transfer": {"bt709", "bt470m", "bt470bg", "smpte170m", "smpte240m", "linear", "iec61966-2-4", "bt1361e",
                       "iec61966-2-1", "bt2020-10", "bt2020-12", "smpte2084", "smpte428", "arib-std-b67"},
}


def colour_labels(path: Path) -> str:
    """setparams options that give frames the colour labels of this file's picture ("unknown" where it has none).
    Pictures that a filter puts together (joined, laid one over another) must say the same thing about their colours:
    from ffmpeg 7.1 on, the filter converts the colours of a picture whose labels differ, where older ones took the
    picture as it was."""
    try:
        out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                   "stream=color_space,color_primaries,color_transfer", "-of", "json", str(path)])
        s = (json.loads(out).get("streams") or [{}])[0]
    except (FFmpegError, ValueError):
        s = {}
    val = {k: (s.get(k) if s.get(k) in ok else "unknown") for k, ok in _LABELS.items()}
    return f"colorspace={val['color_space']}:color_primaries={val['color_primaries']}:color_trc={val['color_transfer']}"


def photo_clip(src: Path, dst: Path) -> None:
    """Make the clip a photo is edited as: the picture standing still for PHOTO_SECONDS, without
    sound, at the photo's own size (up to PHOTO_LONG on its long side). From there on it is footage
    like any other: framed, zoomed, shown live and rendered by the same code.
    The picture is coded once, as a stretch of PHOTO_ROUND seconds in which nothing changes (one
    key frame, and frames that say "the same"), and the clip is that stretch several times over,
    copied: a large photo takes a few seconds and a few megabytes, however long the clip is."""
    import cv2

    img = read_photo(src)
    h, w = img.shape[:2]
    f = min(1.0, PHOTO_LONG / max(h, w))
    nw, nh = max(2, int(w * f) // 2 * 2), max(2, int(h * f) // 2 * 2)
    if (nw, nh) != (w, h):
        img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
    dst.parent.mkdir(parents=True, exist_ok=True)
    png, one, part = dst.with_suffix(".png"), dst.with_name(dst.stem + ".round.mp4"), dst.with_name(dst.stem + ".part.mp4")
    try:
        if not cv2.imwrite(str(png), img, [cv2.IMWRITE_PNG_COMPRESSION, 1]):
            raise FFmpegError(f"cannot write {png}")
        # a photo's colours are full range RGB; video is bt709 in the narrow range, and says so. The frames carry it
        # (setparams) as well as the file: a newer ffmpeg (7 and on) writes what the frames say, and frames made from
        # a PNG say nothing about their primaries and transfer
        run(["ffmpeg", "-y", "-v", "error", "-framerate", str(PHOTO_FPS), "-i", str(png),
             "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
                    "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709,loop=loop=-1:size=1",
             "-t", str(PHOTO_ROUND),
             "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "16", "-g", str(PHOTO_FPS * PHOTO_ROUND), "-bf", "0",
             "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-an", str(one)])
        run(["ffmpeg", "-y", "-v", "error", "-stream_loop", str(round(PHOTO_SECONDS / PHOTO_ROUND) - 1), "-i", str(one),
             "-c", "copy", "-movflags", "+faststart", str(part)])
        part.replace(dst)
    finally:
        for f in (png, one, part):
            f.unlink(missing_ok=True)


def sound_length(path: Path) -> float:
    """Seconds of a sound file (or of a video's sound); 0 when it cannot be read."""
    try:
        out = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", str(path)])
        return float(json.loads(out)["format"].get("duration") or 0)
    except (FFmpegError, ValueError, KeyError):
        return 0.0


def extract_audio(src: Path, dst: Path) -> None:
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)])


def extract_frame(src: Path, t: float, dst: Path, box: int = 384) -> None:
    """Grab one frame, scaled to fit inside a box x box square."""
    vf = f"scale='if(gt(iw,ih),{box},-2)':'if(gt(iw,ih),-2,{box})'"
    run([
        "ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(src),
        "-frames:v", "1", "-vf", vf, "-q:v", "4", str(dst),
    ])


def extract_frames_every(src: Path, start: float, length: float, step: float, pattern: Path, width: int = 640) -> None:
    """One frame every `step` seconds from `start`, written to `pattern` (e.g. dir/f_%04d.jpg).

    round=up makes frame n the picture shown at exactly start + (n-1)*step; the fps filter's
    default rounding would hand back a picture from up to half a step later."""
    run([
        "ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src),
        "-vf", f"fps=1/{step}:start_time=0:round=up,scale={width}:-2", "-q:v", "5", str(pattern),
    ])


def detect_scenes(src: Path, threshold: float = 0.3) -> List[float]:
    """Times (s) where the picture changes sharply. Uses ffmpeg's scene score on a small proxy."""
    err = run([
        "ffmpeg", "-v", "info", "-i", str(src), "-an",
        "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-",
    ], capture=True)
    return [float(m) for m in re.findall(r"pts_time:([\d.]+)", err)]


def detect_silences(src: Path, noise_db: int = -35, min_len: float = 0.6) -> List[Tuple[float, float]]:
    err = run([
        "ffmpeg", "-v", "info", "-i", str(src), "-vn",
        "-af", f"silencedetect=noise={noise_db}dB:d={min_len}", "-f", "null", "-",
    ], capture=True)
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return list(zip(starts, ends + [float("inf")] * (len(starts) - len(ends))))
