"""EditPlan -> Instagram-ready MP4 (1080x1920, 30fps, H.264/AAC)."""
from __future__ import annotations

import statistics
from pathlib import Path
from typing import Callable, Optional

import cv2

from . import media
from .captions import build_ass
from .plan import EditPlan, Segment

W, H, FPS = 1080, 1920, 30
_face = None


def _face_detector():
    global _face
    if _face is None:
        _face = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    return _face


def _auto_focus_x(src: Path, seg: Segment, tmp: Path) -> float:
    """Horizontal position (0..1) of the faces in this segment; 0.5 if none are found."""
    xs = []
    for k in range(5):
        t = seg.start + (seg.end - seg.start) * (k + 0.5) / 5
        fp = tmp / f"face_{k}.jpg"
        try:
            media.extract_frame(src, t, fp, box=640)
        except media.FFmpegError:
            continue
        img = cv2.imread(str(fp))
        if img is None:
            continue
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        faces = _face_detector().detectMultiScale(gray, 1.1, 5, minSize=(40, 40))
        if len(faces):
            x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
            xs.append((x + w / 2) / img.shape[1])
    return statistics.median(xs) if xs else 0.5


def _crop_filter(dw: int, dh: int, seg: Segment, focus_x: float) -> str:
    target = W / H
    if dw / dh > target + 0.01:  # wider than 9:16: crop the sides
        cw = int(dh * target) // 2 * 2
        if seg.reframe == "left":
            focus_x = 0.3
        elif seg.reframe == "right":
            focus_x = 0.7
        elif seg.reframe == "center":
            focus_x = 0.5
        x = int(min(max(focus_x * dw - cw / 2, 0), dw - cw))
        return f"crop={cw}:{dh}:{x}:0,"
    if dw / dh < target - 0.01:  # taller than 9:16: crop top/bottom
        ch = int(dw / target) // 2 * 2
        return f"crop={dw}:{ch}:0:{(dh - ch) // 2},"
    return ""


def _atempo(speed: float) -> str:
    parts, s = [], speed
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    parts.append(f"atempo={s:.4f}")
    return ",".join(parts)


def render_segment(seg: Segment, clip: dict, out: Path, tmp: Path, preview: bool = False) -> None:
    src = Path(clip["path"])
    focus = _auto_focus_x(src, seg, tmp) if seg.reframe == "auto" else 0.5
    speed = seg.speed or 1.0
    dur = (seg.end - seg.start) / speed
    w, h = (W // 2, H // 2) if preview else (W, H)
    vf = (
        _crop_filter(clip["display_w"], clip["display_h"], seg, focus)
        + f"scale={w}:{h}:flags={'bilinear' if preview else 'lanczos'},setsar=1,fps={FPS},setpts=(PTS-STARTPTS)/{speed:.4f}"
    )
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{seg.start:.3f}", "-t", f"{seg.end - seg.start:.3f}", "-i", str(src)]
    if seg.keep_audio and clip["has_audio"]:
        af = f"asetpts=PTS-STARTPTS,{_atempo(speed)},aresample=48000,aformat=channel_layouts=stereo"
        cmd += ["-vf", vf, "-af", af]
    else:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
                "-vf", vf, "-map", "0:v:0", "-map", "1:a:0"]
    cmd += ["-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "ultrafast" if preview else "veryfast",
            "-crf", "26" if preview else "17", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(out)]
    media.run(cmd)


def render(
    plan: EditPlan,
    index: dict,
    proj: Path,
    out_path: Path,
    music: Optional[Path] = None,
    font: str = "Arial",
    log: Callable[[str], None] = print,
    preview: bool = False,
) -> Path:
    """preview=True: half resolution, fastest encoder settings, no cover/post files."""
    if not media.has_filter("ass"):
        raise media.FFmpegError(
            "This ffmpeg was built without subtitle support (libass). "
            "On a Mac: `brew install ffmpeg-full`, then put it first on PATH "
            "(brew prints how), or reinstall ffmpeg with libass."
        )
    proj = proj.resolve()
    out_path = out_path.resolve()
    music = music.resolve() if music else None
    tmp = proj / "work" / ("render_preview" if preview else "render")
    tmp.mkdir(parents=True, exist_ok=True)
    if not plan.segments:
        raise ValueError("The edit plan has no segments.")

    parts = []
    for i, seg in enumerate(plan.segments, 1):
        log(f"segment {i}/{len(plan.segments)}: {seg.clip_id} {seg.start:.2f}-{seg.end:.2f} ({seg.role})")
        p = tmp / f"seg_{i:03d}.mp4"
        render_segment(seg, index["clips"][seg.clip_id], p, tmp, preview)
        parts.append(p)

    concat_list = tmp / "concat.txt"
    concat_list.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    body = tmp / "body.mp4"
    media.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(body)])

    # The subtitle file is passed by a plain relative name, with ffmpeg run inside `tmp`:
    # no path quoting/escaping, which differs between ffmpeg versions and platforms.
    ass = tmp / "captions.ass"
    build_ass(plan, index, ass, font=font)
    sub = "ass=filename=captions.ass"

    log("final mix: subtitles, loudness, music")
    total = plan.duration()
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(body)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        fc = (
            f"[0:v]{sub}[v];"
            "[0:a]asplit=2[voice][key];"
            f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.35,afade=t=out:st={max(0, total - 1.5):.2f}:d=1.5[m];"
            "[m][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck];"
            "[voice][duck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]"
        )
    else:
        fc = f"[0:v]{sub}[v];[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[a]"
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
