"""Local web app for reelcut. Runs on 127.0.0.1 only.

Long steps (analyze / plan / revise / render) run as background jobs, one per project;
the browser polls /api/projects/{name}/job for progress.
"""
from __future__ import annotations

import os
import shutil
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional

import anthropic
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import media
from .. import profile as style_profile
from ..plan import EditPlan
from ..project import Project, valid_name

STATIC = Path(__file__).parent / "static"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac"}

app = FastAPI(title="reelcut")


# --------------------------------------------------------------------------- jobs
class Job:
    def __init__(self, project: str, kind: str):
        self.id = uuid.uuid4().hex[:8]
        self.project = project
        self.kind = kind
        self.status = "running"
        self.logs: List[str] = []
        self.error: Optional[str] = None
        self.started = time.time()
        self.finished: Optional[float] = None

    def log(self, msg: str) -> None:
        self.logs.append(msg)

    def as_dict(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "status": self.status, "logs": self.logs[-200:],
            "error": self.error, "started": self.started, "finished": self.finished,
        }


JOBS: Dict[str, Job] = {}
_jobs_lock = threading.Lock()


def friendly_error(e: Exception) -> str:
    if isinstance(e, anthropic.AuthenticationError):
        return "אין חיבור ל-Claude. הריצו `ant auth login` או הגדירו ANTHROPIC_API_KEY, ואז הפעילו מחדש את השרת."
    if isinstance(e, anthropic.RateLimitError):
        return "Claude עמוס כרגע (rate limit). נסו שוב בעוד דקה."
    if isinstance(e, anthropic.APIStatusError):
        return f"שגיאה מ-Claude ({e.status_code}): {e.message}"
    if isinstance(e, anthropic.APIConnectionError):
        return "אין חיבור לאינטרנט / ל-Claude."
    if isinstance(e, media.FFmpegError):
        return f"שגיאת ffmpeg: {e}"
    return str(e) or e.__class__.__name__


def start_job(project: str, kind: str, fn: Callable[[Job], None]) -> Job:
    with _jobs_lock:
        cur = JOBS.get(project)
        if cur and cur.status == "running":
            raise HTTPException(409, f"כבר רץ תהליך בפרויקט הזה ({cur.kind}).")
        job = Job(project, kind)
        JOBS[project] = job

    def runner():
        try:
            fn(job)
            job.status = "done"
        except Exception as e:  # report every failure to the UI
            traceback.print_exc()
            job.error = friendly_error(e)
            job.status = "error"
        finally:
            job.finished = time.time()

    threading.Thread(target=runner, daemon=True).start()
    return job


# --------------------------------------------------------------------------- helpers
def get_project(name: str) -> Project:
    if not valid_name(name):
        raise HTTPException(400, "שם פרויקט לא תקין")
    p = Project(name)
    if not p.exists:
        raise HTTPException(404, "הפרויקט לא נמצא")
    return p


def _rel_url(p: Project, path: str) -> str:
    return f"/files/{p.name}/" + Path(path).resolve().relative_to(p.dir.resolve()).as_posix()


def _save_upload(up: UploadFile, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    safe = Path(up.filename or "upload").name.replace(" ", "_")
    target = dest / safe
    stem, suf, n = target.stem, target.suffix, 1
    while target.exists():
        target = dest / f"{stem}_{n}{suf}"
        n += 1
    with target.open("wb") as f:
        shutil.copyfileobj(up.file, f, length=4 * 1024 * 1024)
    return target


def _outputs(p: Project) -> dict:
    out = {}
    for kind, path in (("final", p.output(False)), ("preview", p.output(True))):
        if path.exists():
            out[kind] = {"url": _rel_url(p, str(path)), "mtime": path.stat().st_mtime}
    final = p.output(False)
    for key, suffix in (("cover", "_cover.jpg"), ("post", "_post.txt")):
        f = final.with_name(final.stem + suffix)
        if f.exists():
            out[key] = {"url": _rel_url(p, str(f)), "mtime": f.stat().st_mtime}
    return out


def _summary(p: Project) -> dict:
    m = p.meta()
    thumb = None
    if p.analyzed:
        for c in p.index()["clips"].values():
            if c["frames"]:
                thumb = _rel_url(p, c["frames"][len(c["frames"]) // 2]["path"])
                break
    job = JOBS.get(p.name)
    return {
        "name": p.name, "brief": m["brief"], "clips": len(m["clips"]), "analyzed": p.analyzed,
        "has_plan": p.plan_path.exists(), "outputs": _outputs(p), "thumb": thumb,
        "job": job.as_dict() if job else None,
    }


# --------------------------------------------------------------------------- projects
@app.get("/api/projects")
def list_projects():
    return [_summary(p) for p in Project.all()]


@app.post("/api/projects")
def create_project(
    name: str = Form(...),
    brief: str = Form(...),
    length: Optional[float] = Form(None),
    lang: str = Form("he"),
    files: List[UploadFile] = File(...),
):
    if not valid_name(name):
        raise HTTPException(400, "בשם הפרויקט מותר להשתמש רק באותיות, ספרות, '-' ו-'_'")
    p = Project(name)
    if p.exists:
        raise HTTPException(409, "כבר יש פרויקט בשם הזה")
    if not brief.strip():
        raise HTTPException(400, "חסר תיאור הרעיון")
    for up in files:
        if Path(up.filename or "").suffix.lower() not in VIDEO_EXT:
            raise HTTPException(400, f"קובץ לא נתמך: {up.filename}")
    try:
        saved = [_save_upload(up, p.dir / "media") for up in files]
        Project.create(name, saved, brief.strip(), lang, length or None)
    except Exception as e:
        shutil.rmtree(p.dir, ignore_errors=True)
        if isinstance(e, media.FFmpegError):
            raise HTTPException(400, f"לא הצלחתי לקרוא את אחד הקבצים: {e}")
        raise
    return _summary(p)


@app.get("/api/projects/{name}")
def project_detail(name: str):
    p = get_project(name)
    m = p.meta()
    plan = p.plan()
    versions = [{"id": v.stem, "label": p.version_label(v.stem), "mtime": v.stat().st_mtime} for v in p.versions()]
    return {
        **_summary(p),
        "language": m.get("language", "he"),
        "target_len": m.get("target_len"),
        "music": Path(m["music"]).name if m.get("music") else None,
        "font": m.get("font", "Arial"),
        "clip_info": {cid: {k: c[k] for k in ("duration", "display_w", "display_h", "has_audio")} | {"file": Path(c["path"]).name}
                      for cid, c in m["clips"].items()},
        "plan": plan.model_dump() if plan else None,
        "plan_mtime": p.plan_path.stat().st_mtime if p.plan_path.exists() else None,
        "duration": plan.duration() if plan else 0,
        "versions": versions,
        "chat": p.chat(),
        "performance": m.get("performance") or {},
    }


class BriefIn(BaseModel):
    brief: str
    target_len: Optional[float] = None
    font: Optional[str] = None


@app.put("/api/projects/{name}/settings")
def update_settings(name: str, body: BriefIn):
    p = get_project(name)
    m = p.meta()
    m["brief"] = body.brief.strip() or m["brief"]
    m["target_len"] = body.target_len or None
    if body.font:
        m["font"] = body.font.strip()
    p.save_meta(m)
    return {"ok": True}


@app.get("/api/projects/{name}/index")
def project_index(name: str):
    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(404, "החומר עוד לא נותח")
    idx = p.index()
    clips = {}
    for cid, c in idx["clips"].items():
        clips[cid] = {
            "file": Path(c["path"]).name, "duration": c["duration"],
            "display_w": c["display_w"], "display_h": c["display_h"], "has_audio": c["has_audio"],
            "src": f"/clip/{p.name}/{cid}",
            "frames": [{"t": f["t"], "url": _rel_url(p, f["path"]), "weak": f["sharpness"] < 40 or f["brightness"] < 35}
                       for f in c["frames"]],
            "words": [w for s in c["transcript"] for w in s["words"]],
            "lines": [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in c["transcript"]],
            "scene_cuts": c["scene_cuts"],
        }
    return {"clips": clips}


@app.put("/api/projects/{name}/plan")
def save_plan(name: str, plan: EditPlan, snapshot: bool = False):
    """Autosave (snapshot=False) only updates plan.json; snapshot=True also stores a version."""
    from ..director import sanitize

    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(400, "החומר עוד לא נותח")
    plan = sanitize(plan, p.index(), snap=False)
    vid = p.store_plan(plan, "עריכה ידנית") if snapshot else None
    if not snapshot:
        p.save_current(plan)
    return {"version": vid, "duration": plan.duration(), "plan_mtime": p.plan_path.stat().st_mtime}


@app.post("/api/projects/{name}/restore/{vid}")
def restore(name: str, vid: str):
    p = get_project(name)
    try:
        plan = p.restore(vid)
    except FileNotFoundError:
        raise HTTPException(404, "גרסה לא נמצאה")
    vid2 = p.store_plan(plan, f"שחזור {vid}")
    return {"version": vid2}


@app.post("/api/projects/{name}/music")
def upload_music(name: str, file: UploadFile = File(...)):
    p = get_project(name)
    if Path(file.filename or "").suffix.lower() not in AUDIO_EXT:
        raise HTTPException(400, "קובץ מוזיקה לא נתמך")
    f = _save_upload(file, p.dir / "media" / "music")
    m = p.meta()
    m["music"] = str(f.resolve())
    p.save_meta(m)
    return {"music": f.name}


@app.delete("/api/projects/{name}/music")
def remove_music(name: str):
    p = get_project(name)
    m = p.meta()
    m.pop("music", None)
    p.save_meta(m)
    return {"ok": True}


# --------------------------------------------------------------------------- jobs API
@app.get("/api/projects/{name}/job")
def job_status(name: str):
    get_project(name)
    job = JOBS.get(name)
    return job.as_dict() if job else None


@app.post("/api/projects/{name}/analyze")
def run_analyze(name: str):
    from ..analyze import analyze_project

    p = get_project(name)
    m = p.meta()
    model = os.environ.get("REELCUT_WHISPER_MODEL") or None

    def work(job: Job):
        job.log("מנתח את החומר (בפעם הראשונה יורד מודל התמלול, זה לוקח כמה דקות)")
        analyze_project(p.dir, m["clips"], m.get("language", "he"), model, log=job.log)
        job.log("החומר נותח")

    return start_job(name, "analyze", work).as_dict()


@app.post("/api/projects/{name}/plan")
def run_plan(name: str):
    from ..director import make_plan

    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(400, "צריך לנתח את החומר קודם")
    m = p.meta()

    def work(job: Job):
        job.log("Claude צופה בחומר ומתכנן את העריכה…")
        try:
            rev = make_plan(p.index(), m["brief"], m.get("target_len"), style_profile.prompt_text())
        except Exception as e:
            p.add_chat("assistant", "לא הצלחתי לבנות עריכה: " + friendly_error(e), error=True)
            raise
        vid = p.store_plan(rev.plan, "עריכה ראשונה של Claude")
        p.add_chat("assistant", rev.reply, version=vid)
        job.log(f"התוכנית מוכנה ({vid})")

    return start_job(name, "plan", work).as_dict()


class ReviseIn(BaseModel):
    instruction: str


@app.post("/api/projects/{name}/revise")
def run_revise(name: str, body: ReviseIn):
    from ..director import revise_plan

    p = get_project(name)
    current = p.plan()
    if current is None:
        raise HTTPException(400, "אין עדיין תוכנית עריכה")
    instruction = body.instruction.strip()
    if not instruction:
        raise HTTPException(400, "ההוראה ריקה")
    m = p.meta()
    history = p.chat()
    p.add_chat("user", instruction)

    def work(job: Job):
        job.log("Claude קורא ועורך…")
        try:
            rev = revise_plan(p.index(), m["brief"], current, instruction, m.get("target_len"),
                              chat=history, profile_text=style_profile.prompt_text())
        except Exception as e:
            p.add_chat("assistant", "נתקלתי בבעיה ולא שיניתי כלום: " + friendly_error(e), error=True)
            raise
        vid = p.store_plan(rev.plan, instruction) if rev.changed else None
        p.add_chat("assistant", rev.reply, version=vid, changed=rev.changed)
        job.log(f"העריכה עודכנה ({vid})" if vid else "לא היה צורך בשינוי")

    return start_job(name, "revise", work).as_dict()


class RenderIn(BaseModel):
    preview: bool = True
    use_music: bool = True


@app.post("/api/projects/{name}/render")
def run_render(name: str, body: RenderIn):
    from ..director import sanitize
    from ..render import render

    p = get_project(name)
    plan = p.plan()
    if plan is None:
        raise HTTPException(400, "אין עדיין תוכנית עריכה")
    m = p.meta()
    music = Path(m["music"]) if body.use_music and m.get("music") and Path(m["music"]).exists() else None

    def work(job: Job):
        idx = p.index()
        pl = sanitize(plan, idx, snap=False)  # keep manual trims exactly where the user put them
        job.log("מרנדר תצוגה מקדימה…" if body.preview else "מרנדר גרסה סופית…")
        render(pl, idx, p.dir, p.output(body.preview), music=music, font=m.get("font", "Arial"),
               log=job.log, preview=body.preview)
        job.log("הסרטון מוכן")
        if not body.preview and style_profile.load().get("enabled", True):
            job.log("לומד מהעריכה הזו לפרופיל הסגנון שלך…")
            try:
                style_profile.learn(p, Project.all())
                job.log("פרופיל הסגנון עודכן")
            except Exception as e:  # learning is a bonus: never fail the render for it
                job.log("לא הצלחתי לעדכן את פרופיל הסגנון: " + friendly_error(e))

    return start_job(name, "preview" if body.preview else "render", work).as_dict()


# --------------------------------------------------------------------------- performance & style profile
class PerformanceIn(BaseModel):
    views: Optional[int] = None
    reach: Optional[int] = None
    likes: Optional[int] = None
    comments: Optional[int] = None
    saves: Optional[int] = None
    shares: Optional[int] = None
    follows: Optional[int] = None
    avg_watch_s: Optional[float] = None
    url: Optional[str] = None


@app.put("/api/projects/{name}/performance")
def save_performance(name: str, body: PerformanceIn):
    p = get_project(name)
    m = p.meta()
    m["performance"] = {k: v for k, v in body.model_dump().items() if v not in (None, "")}
    m["performance"]["updated"] = time.time()
    p.save_meta(m)
    return m["performance"]


@app.get("/api/profile")
def get_profile():
    return style_profile.load()


class RuleIn(BaseModel):
    text: str
    category: str = "other"
    confidence: int = 3
    source: str = "user"


class ProfileIn(BaseModel):
    enabled: bool = True
    summary: str = ""
    rules: List[RuleIn] = []


@app.put("/api/profile")
def put_profile(body: ProfileIn):
    prof = style_profile.load()
    prof["enabled"] = body.enabled
    prof["summary"] = body.summary
    prof["rules"] = [r.model_dump() for r in body.rules if r.text.strip()]
    style_profile.save(prof)
    return prof


@app.post("/api/projects/{name}/learn")
def run_learn(name: str):
    p = get_project(name)

    def work(job: Job):
        job.log("לומד מהפרויקט ומהביצועים…")
        style_profile.learn(p, Project.all())
        job.log("פרופיל הסגנון עודכן")

    return start_job(name, "learn", work).as_dict()


# --------------------------------------------------------------------------- files
@app.get("/files/{name}/{path:path}")
def project_file(name: str, path: str):
    p = get_project(name)
    f = (p.dir / path).resolve()
    if not f.is_relative_to(p.dir.resolve()) or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


@app.get("/clip/{name}/{cid}")
def source_clip(name: str, cid: str):
    p = get_project(name)
    c = p.meta()["clips"].get(cid)
    if not c or not Path(c["path"]).is_file():
        raise HTTPException(404)
    return FileResponse(c["path"])


@app.get("/")
def index_page():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
