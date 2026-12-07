"""On-disk project: project.json, index.json, plan.json and plan versions.

Shared by the CLI and the web app.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import List, Optional

from . import media
from .plan import EditPlan

NAME_RE = re.compile(r"^[\w\-]{1,60}$", re.UNICODE)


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
               target_len: Optional[float] = None) -> "Project":
        p = cls(name)
        p.dir.mkdir(parents=True, exist_ok=True)
        info = {}
        for i, c in enumerate(clips, 1):
            pi = media.probe(c)
            dw, dh = pi.display_size
            info[f"c{i}"] = {
                "path": str(Path(c).resolve()), "duration": round(pi.duration, 3),
                "display_w": dw, "display_h": dh, "fps": round(pi.fps, 3), "has_audio": pi.has_audio,
            }
        p.save_meta({"name": name, "brief": brief, "language": language, "target_len": target_len, "clips": info})
        return p

    # --- metadata ----------------------------------------------------------
    def meta(self) -> dict:
        return json.loads((self.dir / "project.json").read_text(encoding="utf-8"))

    def save_meta(self, data: dict) -> None:
        (self.dir / "project.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    # --- index ---------------------------------------------------------------
    @property
    def analyzed(self) -> bool:
        return (self.dir / "index.json").exists()

    def index(self) -> dict:
        return json.loads((self.dir / "index.json").read_text(encoding="utf-8"))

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
        msgs = self.chat()
        msg = {"role": role, "text": text, "ts": time.time(), **extra}
        msgs.append(msg)
        (self.dir / "chat.json").write_text(json.dumps(msgs, ensure_ascii=False, indent=1), encoding="utf-8")
        return msg

    # --- outputs ---------------------------------------------------------
    def output(self, preview: bool = False) -> Path:
        return self.dir / (f"{self.name}_preview.mp4" if preview else f"{self.name}.mp4")
