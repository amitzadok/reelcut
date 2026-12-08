"""Light copies of the raw footage, for the live preview in the editor.

The live preview plays the edit straight from the footage: at every cut the browser jumps to
another moment of another file. Phone footage is heavy for that (4K, HEVC, HDR, a key frame only
once a second or less), and some of it no browser plays at all. A proxy is the same clip with the
same timing, made easy: H.264, 720 pixels on the short side, 30 frames a second, a key frame
twice a second, and HDR already brought down to normal colours by the conversion the renderer
uses. The video itself is always rendered from the original files; a proxy is only looked at.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Callable

from . import media

SHORT_SIDE = 720
FPS = 30
GOP = 15  # frames between key frames: the browser lands on any moment within half a second of decoding


def proxy_path(work: Path, cid: str) -> Path:
    return work / "proxy" / f"{cid}.mp4"


def clean_path(work: Path, cid: str, af: str) -> Path:
    """The proxy of a clip with its voice cleaned by the filters `af`: one file per clip and filter,
    so a copy made with other settings is never played for these."""
    return work / "proxy" / f"{cid}_clean_{hashlib.sha1(af.encode()).hexdigest()[:8]}.mp4"


def music_path(work: Path, music: Path) -> Path:
    """One file per music track, so a replaced track never plays from the old copy."""
    return work / "proxy" / f"music_{hashlib.sha1(str(music).encode()).hexdigest()[:10]}.m4a"


def is_ready(src: Path, dst: Path) -> bool:
    try:
        st = dst.stat()
        return st.st_size > 0 and st.st_mtime >= src.stat().st_mtime
    except OSError:
        return False


def _run(cmd: list, duration: float, progress: Callable[[float], None]) -> None:
    """Run ffmpeg, reporting how far it is (0..1) from its -progress lines."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for line in proc.stdout:
        key, _, value = line.strip().partition("=")
        if key in ("out_time_us", "out_time_ms") and value.lstrip("-").isdigit() and duration > 0:
            progress(min(0.99, max(0.0, int(value) / 1e6 / duration)))  # both keys count microseconds
    err = proc.stderr.read()
    if proc.wait() != 0:
        tail = "\n".join(err.strip().splitlines()[-15:])
        raise media.FFmpegError(f"Command failed: {' '.join(cmd[:6])} ...\n{tail}")


def build(clip: dict, dst: Path, progress: Callable[[float], None] = lambda f: None) -> Path:
    """Make the proxy of one raw clip (an entry of the project's clip list)."""
    from .render import TONEMAP, clip_is_hdr

    src = Path(clip["path"])
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.stem + ".part.mp4")
    hdr = clip_is_hdr(clip) and media.has_filter("zscale")
    side = f"trunc(min({SHORT_SIDE}\\,min(iw\\,ih))/2)*2"
    vf = (f"scale=w='if(gt(iw,ih),-2,{side})':h='if(gt(iw,ih),{side},-2)':flags=bilinear,setsar=1"
          + (f",{TONEMAP}" if hdr else "")
          + f",fps={FPS}:start_time=0,format=yuv420p")
    cmd = ["ffmpeg", "-y", "-v", "error", "-nostats", "-progress", "pipe:1", "-i", str(src), "-map", "0:v:0", "-vf", vf,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-bf", "0", "-g", str(GOP), "-keyint_min", str(GOP),
           "-sc_threshold", "0", "-pix_fmt", "yuv420p"]
    if hdr:
        cmd += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    if clip.get("has_audio"):
        # async + first_pts: the sound keeps its place against the picture even when its track starts late
        cmd += ["-map", "0:a:0", "-af", "aresample=48000:async=1:first_pts=0", "-c:a", "aac", "-b:a", "128k", "-ac", "2"]
    cmd += ["-movflags", "+faststart", str(part)]
    try:
        _run(cmd, float(clip.get("duration") or 0), progress)
        os.replace(part, dst)
    finally:
        part.unlink(missing_ok=True)
    progress(1.0)
    return dst


def build_clean(src: Path, dst: Path, af: str, duration: float = 0, progress: Callable[[float], None] = lambda f: None) -> Path:
    """A proxy with its sound cleaned: the same picture, not encoded again, and the sound through the
    filters the renderer puts on this clip (render.clean_filter). The live preview plays this copy
    while the edit asks for a clean voice, so what is heard there is what the video will have."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.stem + ".part.mp4")
    cmd = ["ffmpeg", "-y", "-v", "error", "-nostats", "-progress", "pipe:1", "-i", str(src), "-map", "0:v:0", "-c:v", "copy",
           "-map", "0:a:0", "-af", af, "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", str(part)]
    try:
        _run(cmd, duration, progress)
        os.replace(part, dst)
    finally:
        part.unlink(missing_ok=True)
    progress(1.0)
    return dst


def build_music(src: Path, dst: Path) -> Path:
    """The music as AAC in an MP4 file: every browser plays it and finds any moment of it exactly
    (an MP3 with a variable bit rate is only guessed at, and the beat would drift from the cuts)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.stem + ".part.m4a")
    try:
        media.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "2", "-ar", "48000",
                   "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(part)])
        os.replace(part, dst)
    finally:
        part.unlink(missing_ok=True)
    return dst
