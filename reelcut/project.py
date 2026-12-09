"""On-disk project: project.json, index.json, plan.json and plan versions.

Shared by the CLI and the web app.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import media
from .captions import clean_style, output_words
from .plan import MUSIC_VOLUME, EditPlan, write_text_atomic

NAME_RE = re.compile(r"^[\w\-]{1,60}$", re.UNICODE)

# Version labels the code relies on (the style profile compares the creator's final cut to these).
LABEL_FIRST = "עריכה ראשונה של Claude"
LABEL_REVIEW = "תיקונים אחרי בדיקה"

_index_cache: Dict[str, Tuple[float, dict]] = {}
_meta_lock = threading.RLock()  # the web app changes project.json from several threads
_add_lock = threading.Lock()   # new footage comes in one batch at a time: its clip ids are taken when the batch starts


def home() -> Path:
    return Path(os.environ.get("REELCUT_HOME", "projects")).resolve()


def valid_name(name: str) -> bool:
    return bool(NAME_RE.match(name)) and name not in (".", "..")


class Project:
    def __init__(self, name: str):
        if not valid_name(name):
            raise ValueError("Project names may use letters, digits, '-' and '_' only.")
        self.name = name
        self.dir = home() / name

    # --- existence -------------------------------------------------------
    @classmethod
    def all(cls) -> List["Project"]:
        h = home()
        if not h.exists():
            return []
        out = [cls(p.name) for p in h.iterdir() if (p / "project.json").exists() and valid_name(p.name)]
        return sorted(out, key=lambda p: (p.dir / "project.json").stat().st_mtime, reverse=True)

    @property
    def exists(self) -> bool:
        return (self.dir / "project.json").exists()

    @classmethod
    def create(cls, name: str, clips: List[Path], brief: str, language: str = "he",
               target_len: Optional[float] = None, video_type: Optional[dict] = None) -> "Project":
        """`video_type`: a copy of the creator's template for the kind of reel (templates.py), or None."""
        p = cls(name)
        p.dir.mkdir(parents=True, exist_ok=True)
        info = {f"c{i}": p.clip_info(f"c{i}", Path(c)) for i, c in enumerate(clips, 1)}
        from . import profile as style_profile

        meta = {"name": name, "brief": brief, "language": language, "target_len": target_len, "video_type": video_type,
                "clips": info}
        brand = style_profile.load().get("brand")
        if brand:  # the creator's saved look becomes the starting point of every new project
            meta["style"] = brand
            if brand.get("font"):
                meta["font"] = brand["font"]
        p.save_meta(meta)
        return p

    def clip_info(self, cid: str, src: Path) -> dict:
        """What the project keeps about one file of raw footage. A photo becomes a clip of its own
        first (a still picture, see media.photo_clip): `path` is that clip, `photo` the photo."""
        photo = media.is_photo(src)
        if photo:
            still = self.dir / "stills" / f"{cid}.mp4"
            media.photo_clip(src, still)
        pi = media.probe(still if photo else src)
        dw, dh = pi.display_size
        info = {
            "path": str((still if photo else Path(src)).resolve()), "duration": round(pi.duration, 3),
            "display_w": dw, "display_h": dh, "fps": round(pi.fps, 3), "has_audio": pi.has_audio,
            "transfer": pi.transfer,
        }
        if photo:
            info["photo"] = str(Path(src).resolve())
        return info

    def add_clips(self, files: List[Path], whisper_model: Optional[str] = None, log=lambda m: None) -> List[str]:
        """Footage added to a project that is already being edited: every file becomes a new clip, in
        the project's list and, once the footage was analyzed, in its index. A video is looked through
        and transcribed like the footage the project began with, which takes a while; the project's
        files are touched only at the end, and not at all when one of the new files fails.
        -> the new clip ids."""
        from .analyze import MAX_FRAMES_TOTAL, analyze_clip

        with _add_lock:
            m = self.meta()
            n = max([int(c[1:]) for c in m["clips"] if c[1:].isdigit()], default=0)
            new: Dict[str, dict] = {}
            done: Dict[str, dict] = {}
            try:
                for k, src in enumerate(files, 1):
                    new[f"c{n + k}"] = self.clip_info(f"c{n + k}", Path(src))
                if self.analyzed:
                    total = sum(c["duration"] for c in {**m["clips"], **new}.values() if not c.get("photo"))
                    for cid, c in new.items():
                        done[cid] = analyze_clip(self.dir / "work", cid, c, m.get("language", "he"), whisper_model,
                                                 max(1.5, total / MAX_FRAMES_TOTAL), log)
            except Exception:
                for cid in list(new) + [f"c{n + len(new) + 1}"]:   # the stills made so far, the one that failed too
                    (self.dir / "stills" / f"{cid}.mp4").unlink(missing_ok=True)
                raise
            with _meta_lock:
                if done:
                    idx = self.index()
                    self.save_index({**idx, "clips": {**idx["clips"], **done}})
                with self.edit_meta() as now:
                    now["clips"].update(new)
                    if any(c["has_audio"] for c in new.values()):
                        # new speech can move the one level the voice clean-up brings every clip to: see render_key
                        now["added"] = int(now.get("added") or 0) + 1
        return list(new)

    def add_photos(self, photos: List[Path], log=lambda m: None) -> List[str]:
        """Photos added to a project that is already being edited (see add_clips). -> the new clip ids."""
        for src in photos:
            if not media.is_photo(src):
                raise ValueError(f"{Path(src).name} is not a photo")
        return self.add_clips(photos, log=log)

    # --- metadata ----------------------------------------------------------
    def meta(self) -> dict:
        return json.loads((self.dir / "project.json").read_text(encoding="utf-8"))

    def save_meta(self, data: dict) -> None:
        write_text_atomic(self.dir / "project.json", json.dumps(data, ensure_ascii=False, indent=2))

    @contextmanager
    def edit_meta(self):
        """Read-change-write of project.json as one step: `with p.edit_meta() as m: m[...] = ...`"""
        with _meta_lock:
            m = self.meta()
            yield m
            self.save_meta(m)

    # --- index ---------------------------------------------------------------
    @property
    def analyzed(self) -> bool:
        return (self.dir / "index.json").exists()

    def index(self) -> dict:
        """The footage index. Cached in memory until the file changes (it can be several MB)."""
        f = self.dir / "index.json"
        mtime = f.stat().st_mtime
        hit = _index_cache.get(str(f))
        if hit and hit[0] == mtime:
            return hit[1]
        data = json.loads(f.read_text(encoding="utf-8"))
        _index_cache[str(f)] = (mtime, data)
        return data

    def save_index(self, index: dict) -> None:
        f = self.dir / "index.json"
        write_text_atomic(f, json.dumps(index, ensure_ascii=False, indent=1))
        _index_cache.pop(str(f), None)

    # --- look & render state -------------------------------------------------
    def style(self) -> dict:
        """Subtitle style of this project (font included), validated."""
        m = self.meta()
        return clean_style(m.get("style"), m.get("font") or "Arial")

    def music_volume(self) -> float:
        """Level of the music track, 0-1 (1 = as loud as the file)."""
        try:
            v = float(self.meta().get("music_volume", MUSIC_VOLUME))
        except (TypeError, ValueError):
            v = MUSIC_VOLUME
        return min(1.0, max(0.0, v))

    def render_key(self, plan: Optional[EditPlan] = None) -> str:
        """Fingerprint of everything that changes the picture or sound. A render is up to date
        exactly when the key stored with it equals the current key."""
        plan = plan or self.plan()
        if plan is None or not self.analyzed:
            return ""
        m = self.meta()
        d = plan.model_dump()
        # zoom points only where a shot has them, so the key of an edit without any stays what it was
        segs = [{k: v for k, v in s.items() if k not in ("reason", "role", "part") and not (k == "zooms" and not v)} for s in d["segments"]]
        words = [[w["word"], round(w["start"], 2)] for w in output_words(plan, self.index())] if plan.captions else []
        music = [Path(m["music"]).name, round(self.music_volume(), 2)] if m.get("music") and m.get("use_music", True) else None
        if music and (d["music_start"] or d["music_levels"]):  # only then, so the key of an edit that has neither stays what it was
            music += [d["music_start"], d["music_levels"]]
        tracked = {s["clip_id"] for s in segs if s["reframe"] == "track"}
        targets = {cid: t for cid, t in (m.get("targets") or {}).items() if cid in tracked}
        payload = {"segments": segs, "overlays": d["overlays"], "captions": d["captions"], "fade_in": d["fade_in"],
                   "fade_out": d["fade_out"], "words": words, "style": self.style(), "music": music, "targets": targets}
        if d["layers"]:  # only then, so the key of an edit without layers stays what it was
            payload["layers"] = [{k: v for k, v in x.items() if k not in ("over_clip", "over_time")} for x in d["layers"]]
        if d["sounds"]:  # the same: an edit without effects or voice-over keeps its key
            payload["sounds"] = [{k: v for k, v in x.items() if k not in ("over_clip", "over_time")} for x in d["sounds"]]
        if d["clean_voice"] or d["even_voice"]:  # and an edit without voice clean-up
            payload["voice"] = [d["clean_voice"], d["even_voice"]]
            if d["even_voice"] and m.get("added"):  # footage with sound that was added later: the one speech level may have moved
                payload["voice"].append(m["added"])
        return hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]

    def images(self) -> dict:
        """The images uploaded to this project (logos, stickers): {file name: {"w", "h"}}."""
        known = self.meta().get("images") or {}
        return {n: v for n, v in known.items() if (self.dir / "images" / n).is_file()}

    def add_image(self, path: Path, size: tuple) -> None:
        with self.edit_meta() as m:
            m.setdefault("images", {})[path.name] = {"w": int(size[0]), "h": int(size[1])}

    def sounds(self) -> dict:
        """The sounds of this project (effects, voice-over): {file name: {"duration": seconds}}."""
        known = self.meta().get("sounds") or {}
        return {n: v for n, v in known.items() if (self.dir / "sounds" / n).is_file()}

    def sound_lengths(self) -> Dict[str, float]:
        """{file name: seconds}: what the clean-up of a plan needs to know about the project's sounds."""
        return {n: float(v.get("duration") or 0) for n, v in self.sounds().items()}

    def add_sound(self, path: Path, duration: float) -> None:
        with self.edit_meta() as m:
            m.setdefault("sounds", {})[path.name] = {"duration": round(float(duration), 3)}

    def mark_rendered(self, kind: str, key: str) -> None:
        with self.edit_meta() as m:
            m.setdefault("renders", {})[kind] = key

    def baseline_version(self) -> Optional[Path]:
        """The edit Claude proposed on its own (after its own review), before the creator touched it."""
        vs = self.versions()
        base = None
        for i, v in enumerate(vs):
            if self.version_label(v.stem) == LABEL_FIRST:
                base = v
                if i + 1 < len(vs) and self.version_label(vs[i + 1].stem) == LABEL_REVIEW:
                    base = vs[i + 1]
        return base or (vs[0] if vs else None)

    # --- opening options -------------------------------------------------------
    def hooks(self) -> Optional[dict]:
        f = self.dir / "hooks.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    def save_hooks(self, data: Optional[dict]) -> None:
        f = self.dir / "hooks.json"
        if data is None:
            f.unlink(missing_ok=True)
        else:
            write_text_atomic(f, json.dumps(data, ensure_ascii=False, indent=1))

    # --- plan & versions -------------------------------------------------
    @property
    def plan_path(self) -> Path:
        return self.dir / "plan.json"

    def plan(self) -> Optional[EditPlan]:
        return EditPlan.load(self.plan_path) if self.plan_path.exists() else None

    def versions(self) -> List[Path]:
        d = self.dir / "plans"
        return sorted(d.glob("v*.json")) if d.exists() else []

    def store_plan(self, plan: EditPlan, label: str = "") -> str:
        """Save as the current plan and as a new version. Returns the version id."""
        d = self.dir / "plans"
        d.mkdir(exist_ok=True)
        existing = [int(p.stem[1:4]) for p in d.glob("v*") if p.stem[1:4].isdigit()]
        n = max(existing, default=0) + 1
        vid = f"v{n:03d}"
        plan.save(d / f"{vid}.json")
        if label:
            (d / f"{vid}.label").write_text(label, encoding="utf-8")
        plan.save(self.plan_path)
        return vid

    def version_label(self, vid: str) -> str:
        f = self.dir / "plans" / f"{vid}.label"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def restore(self, vid: str) -> EditPlan:
        f = self.dir / "plans" / f"{vid}.json"
        if not re.fullmatch(r"v\d{3}", vid) or not f.exists():
            raise FileNotFoundError(vid)
        plan = EditPlan.load(f)
        plan.save(self.plan_path)
        return plan

    def undo(self) -> Optional[str]:
        vs = self.versions()
        if len(vs) < 2:
            return None
        vs[-1].rename(vs[-1].with_suffix(".undone"))
        EditPlan.load(vs[-2]).save(self.plan_path)
        return vs[-2].stem

    def save_current(self, plan: EditPlan) -> None:
        """Autosave: update plan.json without creating a version."""
        plan.save(self.plan_path)

    # --- chat --------------------------------------------------------------
    def chat(self) -> List[dict]:
        f = self.dir / "chat.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

    def add_chat(self, role: str, text: str, **extra) -> dict:
        with _meta_lock:
            msgs = self.chat()
            msg = {"role": role, "text": text, "ts": time.time(), **extra}
            msgs.append(msg)
            write_text_atomic(self.dir / "chat.json", json.dumps(msgs, ensure_ascii=False, indent=1))
        return msg

    # --- outputs ---------------------------------------------------------
    def output(self, preview: bool = False) -> Path:
        return self.dir / (f"{self.name}_preview.mp4" if preview else f"{self.name}.mp4")
