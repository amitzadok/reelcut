"""Take the edit to another editor.

The bundle holds:
  * timeline.xml  - the cut as Final Cut 7 XML, which Premiere Pro and DaVinci Resolve import:
                    the original files, in order, with the same in/out points (cuts only), and
                    the effects and voice-over on audio tracks of their own;
  * shots/        - every shot as its own vertical clip (cropped, with zoom and colour, no texts),
                    for apps without a timeline import, such as CapCut: drag the folder in;
  * sounds/       - the effects and voice-over of the reel, as files (when it has any);
  * captions.srt  - the subtitles as text.
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Callable, Dict, List, Optional
from urllib.parse import quote
from xml.etree import ElementTree as ET

from . import media
from .captions import build_srt
from .plan import EditPlan
from .render import FPS, H, W, FaceCache, render_segment, voice_filters
from .track import Tracks

README = """reelcut export

timeline.xml   Premiere Pro: File > Import.  DaVinci Resolve: File > Import > Timeline.
               The original clips in order with the same cut points. Cuts only: crop, zoom,
               colour, speed changes, transitions, texts, layers and music are not part of this file.
               Effects and voice-over lie on audio tracks of their own, each on the moment of the
               picture it was put on (without its level and fades).
shots/         Every shot as a finished vertical clip (crop, zoom, colour, speed applied; no texts).
               For CapCut or any app without timeline import: drag the whole folder in, in name order.
captions.srt   The subtitles, for the editor's own caption tool or for Instagram.
"""
SOUNDS_README = """sounds/        The effects and voice-over of the reel. Where each starts in the reel:
"""


def _rate(parent: ET.Element, fps: float) -> None:
    r = ET.SubElement(parent, "rate")
    ntsc = abs(fps - round(fps)) > 0.01  # 29.97, 23.976, 59.94
    ET.SubElement(r, "timebase").text = str(int(round(fps)))
    ET.SubElement(r, "ntsc").text = "TRUE" if ntsc else "FALSE"


def _file(parent: ET.Element, fid: str, clip: dict, seen: set) -> None:
    f = ET.SubElement(parent, "file", id=fid)
    if fid in seen:  # a file is described once; later uses only refer to its id
        return
    seen.add(fid)
    fps = clip.get("fps") or 30.0
    path = Path(clip["path"])
    ET.SubElement(f, "name").text = path.name
    ET.SubElement(f, "pathurl").text = "file://localhost" + quote(path.as_posix())
    _rate(f, fps)
    ET.SubElement(f, "duration").text = str(int(round(clip["duration"] * fps)))
    m = ET.SubElement(f, "media")
    v = ET.SubElement(ET.SubElement(m, "video"), "samplecharacteristics")
    ET.SubElement(v, "width").text = str(clip["display_w"])
    ET.SubElement(v, "height").text = str(clip["display_h"])
    if clip.get("has_audio"):
        a = ET.SubElement(m, "audio")
        sc = ET.SubElement(a, "samplecharacteristics")
        ET.SubElement(sc, "samplerate").text = "48000"
        ET.SubElement(sc, "depth").text = "16"
        ET.SubElement(a, "channelcount").text = "2"


def _sound_file(parent: ET.Element, fid: str, path: Path, seconds: float, seen: set) -> None:
    f = ET.SubElement(parent, "file", id=fid)
    if fid in seen:
        return
    seen.add(fid)
    ET.SubElement(f, "name").text = path.name
    ET.SubElement(f, "pathurl").text = "file://localhost" + quote(path.as_posix())
    _rate(f, FPS)
    ET.SubElement(f, "duration").text = str(max(1, int(round(seconds * FPS))))
    a = ET.SubElement(ET.SubElement(f, "media"), "audio")
    sc = ET.SubElement(a, "samplecharacteristics")
    ET.SubElement(sc, "samplerate").text = "48000"
    ET.SubElement(sc, "depth").text = "16"
    ET.SubElement(a, "channelcount").text = "2"


def fcp7_xml(plan: EditPlan, index: dict, name: str, sounds: Optional[Dict[str, dict]] = None) -> str:
    """The cut as Final Cut Pro 7 XML (xmeml). Cuts only, at the plan's in/out points.
    sounds: {file name: {"path", "duration"}} of the project's effects and voice-over; those of the
    plan are laid on audio tracks of their own (as many as it takes for none to lie on another)."""
    root = ET.Element("xmeml", version="5")
    seq = ET.SubElement(root, "sequence", id="sequence-1")
    ET.SubElement(seq, "name").text = name
    seq_dur = ET.SubElement(seq, "duration")
    _rate(seq, FPS)
    media = ET.SubElement(seq, "media")
    video = ET.SubElement(media, "video")
    fmt = ET.SubElement(ET.SubElement(video, "format"), "samplecharacteristics")
    _rate(fmt, FPS)
    ET.SubElement(fmt, "width").text = str(W)
    ET.SubElement(fmt, "height").text = str(H)
    ET.SubElement(fmt, "pixelaspectratio").text = "square"
    vtrack = ET.SubElement(video, "track")
    audio = ET.SubElement(media, "audio")
    atrack = ET.SubElement(audio, "track")

    seen: set = set()
    cursor = 0  # sequence frames
    starts: List[int] = []  # where every shot begins in the sequence
    for n, seg in enumerate(plan.segments, 1):
        starts.append(cursor)
        clip = index["clips"][seg.clip_id]
        fps = clip.get("fps") or 30.0
        length = max(1, int(round((seg.end - seg.start) * FPS)))  # speed changes are not exported
        src_in = int(round(seg.start * fps))
        src_out = src_in + max(1, int(round((seg.end - seg.start) * fps)))
        for track, kind in ((vtrack, "video"), (atrack, "audio")):
            if kind == "audio" and not (seg.keep_audio and clip.get("has_audio")):
                continue
            ci = ET.SubElement(track, "clipitem", id=f"clipitem-{kind[0]}{n}")
            ET.SubElement(ci, "name").text = f"{n:02d} {seg.role} {Path(clip.get('photo') or clip['path']).name}"
            ET.SubElement(ci, "enabled").text = "TRUE"
            ET.SubElement(ci, "duration").text = str(int(round(clip["duration"] * fps)))
            _rate(ci, fps)
            ET.SubElement(ci, "start").text = str(cursor)
            ET.SubElement(ci, "end").text = str(cursor + length)
            ET.SubElement(ci, "in").text = str(src_in)
            ET.SubElement(ci, "out").text = str(src_out)
            _file(ci, f"file-{seg.clip_id}", clip, seen)
            if kind == "audio":
                st = ET.SubElement(ci, "sourcetrack")
                ET.SubElement(st, "mediatype").text = "audio"
                ET.SubElement(st, "trackindex").text = "1"
        cursor += length
    # Effects and voice-over. The sequence is not the reel second for second (it knows no speed changes
    # and no transitions), so a sound goes where the picture it starts on is: as far into that shot.
    tl = plan.timeline()
    ends: List[int] = []  # the last frame taken on every sound track
    tracks: List[ET.Element] = []
    for n, snd in enumerate(sorted(plan.sounds, key=lambda x: x.at), 1):
        info = (sounds or {}).get(snd.file)
        left = float(info["duration"]) - snd.start if info else 0.0
        if left <= 0 or not plan.segments:
            continue
        i = max((k for k, (st, _) in enumerate(tl) if snd.at >= st - 1e-6), default=0)
        seg = plan.segments[i]
        into = min(max((snd.at - tl[i][0]) * (seg.speed or 1.0), 0.0), max(0.0, seg.end - seg.start))
        start = starts[i] + int(round(into * FPS))
        length = max(1, int(round(min(snd.out_duration(), left) * FPS)))
        k = next((k for k, e in enumerate(ends) if e <= start), len(ends))
        if k == len(ends):
            ends.append(0)
            tracks.append(ET.SubElement(audio, "track"))
        ends[k] = start + length
        ci = ET.SubElement(tracks[k], "clipitem", id=f"clipitem-s{n}")
        ET.SubElement(ci, "name").text = f"{'voice-over' if snd.kind == 'voice' else 'effect'} {Path(snd.file).stem}"
        ET.SubElement(ci, "enabled").text = "TRUE"
        ET.SubElement(ci, "duration").text = str(max(1, int(round(float(info["duration"]) * FPS))))
        _rate(ci, FPS)
        ET.SubElement(ci, "start").text = str(start)
        ET.SubElement(ci, "end").text = str(start + length)
        ET.SubElement(ci, "in").text = str(int(round(snd.start * FPS)))
        ET.SubElement(ci, "out").text = str(int(round(snd.start * FPS)) + length)
        _sound_file(ci, f"file-sound-{sorted(sounds).index(snd.file) + 1}", Path(info["path"]), float(info["duration"]), seen)
        st = ET.SubElement(ci, "sourcetrack")
        ET.SubElement(st, "mediatype").text = "audio"
        ET.SubElement(st, "trackindex").text = "1"
    seq_dur.text = str(max([cursor] + ends))
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="unicode") + "\n"


def export_bundle(plan: EditPlan, index: dict, proj: Path, out_zip: Path, name: str,
                  log: Callable[[str], None] = print, style: Optional[dict] = None,
                  targets: Optional[dict] = None) -> Path:
    work = proj / "work" / "export"
    shots = work / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    for old in shots.glob("*.mp4"):
        old.unlink()
    # the effects and voice-over the plan uses: the files of the project, as long as each really is
    sounds: Dict[str, dict] = {}
    for snd in plan.sounds:
        f = proj / "sounds" / Path(snd.file).name
        if snd.file not in sounds and f.is_file():
            length = media.sound_length(f)
            if length > 0:
                sounds[snd.file] = {"path": f.resolve(), "duration": length}
    (work / "timeline.xml").write_text(fcp7_xml(plan, index, name, sounds), encoding="utf-8")
    build_srt(plan, index, work / "captions.srt", max_words=(style or {}).get("max_words", 5) + 2)
    readme = README
    if sounds:
        clock = lambda t: f"{int(t // 60)}:{t % 60:04.1f}"  # noqa: E731
        readme += SOUNDS_README + "".join(
            f"               {clock(x.at)}  {x.file}  ({'voice-over' if x.kind == 'voice' else 'effect'})\n"
            for x in sorted(plan.sounds, key=lambda x: x.at) if x.file in sounds)
    (work / "README.txt").write_text(readme, encoding="utf-8")
    faces = FaceCache(proj / "work" / "faces.json")
    tracks = Tracks(proj / "work", targets)
    voice = voice_filters(plan, index, proj / "work")
    files = []
    for n, seg in enumerate(plan.segments, 1):
        log(f"shot {n}/{len(plan.segments)}")
        f = shots / f"{n:02d}_{seg.role}.mp4"
        render_segment(seg, index["clips"][seg.clip_id], f, work, False, faces, seg.clip_id, log, tracks,
                       voice=voice.get(seg.clip_id, ""))
        files.append(f)
    faces.save()
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_STORED) as z:
        for f in ("timeline.xml", "captions.srt", "README.txt"):
            z.write(work / f, f)
        for f in files:
            z.write(f, f"shots/{f.name}")
        for n, info in sorted(sounds.items()):
            z.write(info["path"], f"sounds/{Path(n).name}")
    return out_zip
