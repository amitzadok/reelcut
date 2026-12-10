"""Local web app for reelcut. Runs on 127.0.0.1 only.

Long steps (make / analyze / plan / revise / review / render / export) run as background jobs, one
per project; the browser polls /api/projects/{name}/job for progress. "make" is the way from fresh
footage to a first reel: the analysis, Claude's first edit and its review, one after the other.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional
from urllib.parse import quote, urlsplit

import anthropic
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import audio, decisions, lessons, machine, media, perfcsv, perfshot, proxy, published, templates
from .. import profile as style_profile
from ..captions import clean_style
from ..plan import EditPlan, HookOption, Segment
from ..project import LABEL_FIRST, LABEL_REVIEW, Project, home, valid_name
from ..track import Tracks, clean_target

STATIC = Path(__file__).parent / "static"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
SOUND_EXT = AUDIO_EXT | {".webm", ".mp4", ".mov", ".opus", ".aif", ".aiff", ".weba"}  # also what a browser records
MAX_SOUND = 600  # seconds: the longest effect or voice-over
CLAUDE_EDITS = ("make", "plan", "revise", "review")  # jobs that replace the plan when they finish

app = FastAPI(title="reelcut")


# --------------------------------------------------------------------------- this computer only
def _local(value: str) -> bool:
    try:
        host = urlsplit(value if "//" in value else "//" + value).hostname or ""
    except ValueError:
        return False
    extra = {h.strip() for h in os.environ.get("REELCUT_ALLOWED_HOSTS", "").split(",") if h.strip()}
    return host in {"127.0.0.1", "localhost", "::1"} | extra


@app.middleware("http")
async def this_computer_only(request: Request, call_next):
    """The app has no login: it trusts whoever can reach it, which should be this computer only.
    A page on another website can still make the browser send requests here, so anything whose
    Host or Origin is not this machine is refused (cross-site requests and DNS rebinding)."""
    origin = request.headers.get("origin")
    if not _local(request.headers.get("host", "")) or (origin is not None and not _local(origin)):
        return JSONResponse({"detail": "reelcut accepts requests only from this computer."}, status_code=403)
    return await call_next(request)


# --------------------------------------------------------------------------- jobs
# The library reports its progress in English (the CLI prints it as it is); here it is shown in Hebrew.
_PROGRESS = [(re.compile(a), b) for a, b in [
    (r"^\[\w+\] (.+): scenes & silences$", r"\1: מזהה חילופי תמונה והפסקות"),
    (r"^\[\w+\] transcribing .*$", "מתמלל את הדיבור…"),
    (r"^\[\w+\] sampling frames$", "דוגם תמונות מהחומר"),
    (r"^(?:shot|segment) (\d+)/(\d+).*$", r"קטע \1 מתוך \2"),
    (r"^transitions$", "מחבר את המעברים"),
    (r"^layer (\d+)/(\d+).*$", r"שכבה \1 מתוך \2"),
    (r"^layer \d+: the image '?(.+?)'? is missing, left out$", r"התמונה \1 חסרה בפרויקט, והסרטון נוצר בלעדיה"),
    (r"^sound (.+): the file is missing, left out$", r"הצליל \1 חסר בפרויקט, והסרטון נוצר בלעדיו"),
    (r"^voice clean-up$", "מודד ומנקה את הקול"),
    (r"^this ffmpeg has no afftdn filter.*$", "ב-ffmpeg הזה חסר הרכיב afftdn, ורעש הרקע נשאר כמו שהוא"),
    (r"^final mix:.*$", "שלב אחרון: כתוביות, עוצמה ומוזיקה"),
    (r"^item tracking failed, following faces instead: (.*)$", r"המעקב אחרי הפריט לא הצליח, והמסגור עוקב אחרי הפנים (\1)"),
    (r"^\w+: the marked item was not found in this shot.*$", "הפריט המסומן לא נמצא בקטע הזה, והמסגור עוקב אחרי הפנים"),
    (r"^HDR footage, but .*$", "החומר צולם ב-HDR, אבל ב-ffmpeg הזה חסר הרכיב zscale, והצבעים עלולים להיראות דהויים (התקינו ffmpeg-full)"),
]]


def progress_text(msg: str) -> str:
    for pat, he in _PROGRESS:
        if pat.match(msg):
            return pat.sub(he, msg)
    return msg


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
        self.stages: List[dict] = []      # the stages of a long job as they began: [{key, at}]
        self.detail: Optional[str] = None  # where the current stage is, in a few words (file 2 of 3)
        self.model_download = False        # listening to the footage downloads the speech model first (once only)

    def log(self, msg: str) -> None:
        self.logs.append(progress_text(msg))

    def stage(self, key: str) -> None:
        """A new stage of the job begins (listen, edit, review): the page shows the stages as steps."""
        self.stages.append({"key": key, "at": time.time()})
        self.detail = None

    def as_dict(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "status": self.status, "logs": self.logs[-200:],
            "error": self.error, "started": self.started, "finished": self.finished,
            "stages": self.stages, "detail": self.detail, "model_download": self.model_download, "now": time.time(),
        }


JOBS: Dict[str, Job] = {}
_jobs_lock = threading.Lock()
_learn_lock = threading.Lock()


def friendly_error(e: Exception) -> str:
    p = machine.problem(e)   # no key, a wrong one, no credit, a limit, Claude busy, no internet: in words, with what to do
    if p:
        return p[1]
    if isinstance(e, anthropic.APIStatusError):
        return f"שגיאה מ-Claude ({e.status_code}): {e.message}"
    if isinstance(e, anthropic.APIConnectionError):
        return "אין חיבור לאינטרנט, או שאין גישה ל-Claude."
    if isinstance(e, media.FFmpegError):
        return f"שגיאת ffmpeg: {e}"
    return str(e) or e.__class__.__name__


def start_job(project: str, kind: str, fn: Callable[[Job], None],
              prepare: Optional[Callable[[], None]] = None, after: Optional[Callable[[], None]] = None) -> Job:
    """Run `fn` in the background. `prepare` runs first, only once the job is certain to start
    (nothing is written when another job is already running). `after` runs when the job has
    finished successfully and no longer counts as running."""
    with _jobs_lock:
        cur = JOBS.get(project)
        if cur and cur.status == "running":
            raise HTTPException(409, "יש כבר פעולה שרצה בפרויקט הזה. נסו שוב כשהיא תסתיים.")
        if prepare:
            prepare()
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
        if after and job.status == "done":
            try:
                after()
            except Exception:
                traceback.print_exc()

    threading.Thread(target=runner, daemon=True).start()
    return job


CLAUDE_STAGES = {"writing": "Claude כותב את התשובה…", "editing": "Claude משנה את העריכה…"}


def _claude_progress(job: Job) -> Callable[[str], None]:
    return lambda stage: job.log(CLAUDE_STAGES.get(stage, CLAUDE_STAGES["writing"]))


def _no_claude_edit_running(name: str) -> None:
    job = JOBS.get(name)
    if job and job.status == "running" and job.kind in CLAUDE_EDITS:
        raise HTTPException(409, "Claude עורך כרגע. נסו שוב כשיסיים.")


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


def _export_zip(p: Project) -> Path:
    return p.dir / f"{p.name}_export.zip"


def _capcut_key(p: Project, plan: Optional[EditPlan] = None) -> str:
    """Fingerprint of what the files for CapCut show (see capcut.rough_key); '' before there is an edit."""
    from ..capcut import rough_key

    plan = plan or p.plan()
    if plan is None or not p.analyzed:
        return ""
    return rough_key(plan, p.index(), p.meta())


def _keys(p: Project, plan: Optional[EditPlan] = None) -> dict:
    """The render key and the key of the files for CapCut: what the editor compares its files with."""
    plan = plan or p.plan()
    return {"render_key": p.render_key(plan), "capcut_key": _capcut_key(p, plan)}


def _outputs(p: Project, meta: Optional[dict] = None) -> dict:
    """Files the project produced. `key` says which edit a render shows (see Project.render_key)."""
    meta = meta or p.meta()
    renders = meta.get("renders") or {}
    out = {}
    for kind, path in (("final", p.output(False)), ("preview", p.output(True)), ("export", _export_zip(p))):
        if path.exists():
            out[kind] = {"url": _rel_url(p, str(path)), "mtime": path.stat().st_mtime, "key": renders.get(kind)}
    final = p.output(False)
    for key, suffix in (("cover", "_cover.jpg"), ("post", "_post.txt")):
        f = final.with_name(final.stem + suffix)
        if f.exists():
            out[key] = {"url": _rel_url(p, str(f)), "mtime": f.stat().st_mtime}
    # the files for CapCut: the newest pair (older ones stay in the folder, see capcut._free_stem)
    cc = meta.get("capcut") or {}
    video = p.dir / cc.get("video", "") if cc.get("video") else None
    if video and video.is_file():
        out["capcut"] = {"url": _rel_url(p, str(video)), "name": video.name, "mtime": video.stat().st_mtime, "key": cc.get("key")}
        srt = p.dir / cc["srt"] if cc.get("srt") else None
        if srt and srt.is_file():
            out["capcut_srt"] = {"url": _rel_url(p, str(srt)), "name": srt.name}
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
        "name": p.name, "title": m.get("title") or p.name, "brief": m["brief"], "clips": len(m["clips"]), "analyzed": p.analyzed,
        "has_plan": p.plan_path.exists(), "outputs": _outputs(p, m), "thumb": thumb,
        "has_numbers": bool(style_profile.perf_numbers(m)), "job": job.as_dict() if job else None,
    }


def _music_file(meta: dict) -> Optional[Path]:
    return Path(meta["music"]) if meta.get("music") and Path(meta["music"]).exists() else None


# --------------------------------------------------------------------------- Claude: the creator's key
# The home page asks whether Claude can be reached, and takes a key pasted there. The key is checked before it is
# kept, kept only on this computer (machine.py), and never sent back whole: the page sees it masked.
class KeyIn(BaseModel):
    key: str


@app.get("/api/about")
def about():
    """What is running: `reelcut web` asks it before starting a second copy, and the home page whether to say that a
    newer reelcut is out."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        v = version("reelcut")
    except PackageNotFoundError:
        v = ""
    return {"app": "reelcut", "version": v, "installed": machine.installed(), "update": machine.update_available()}


@app.get("/api/claude")
def claude_status(fresh: bool = False):
    return machine.status(fresh)


@app.post("/api/claude/key")
def claude_key(body: KeyIn):
    key = machine.clean_key(body.key)
    if not key:
        raise HTTPException(400, "הדביקו את המפתח בתיבה.")
    if key.startswith("sk-ant-admin"):
        raise HTTPException(400, "זה מפתח ניהול (Admin key), ו-Claude לא עונה איתו. צריך מפתח רגיל: "
                                 "ב-Console, בעמוד API keys, לוחצים Create key.")
    if key.startswith("sk-ant-oat"):
        raise HTTPException(400, "זה קוד התחברות של מנוי Claude, לא מפתח API. צריך מפתח מ-Console: "
                                 "בעמוד API keys לוחצים Create key.")
    if not key.startswith("sk-ant-"):
        raise HTTPException(400, "זה לא נראה כמו מפתח של Claude: מפתח מתחיל ב-sk-ant-. העתיקו אותו שוב מ-Console.")
    ok, kind, msg = machine.check(key)
    # a key Claude knows is kept even when it cannot be used this minute (a limit, no credit): the message says why
    if not ok and kind not in ("limit", "no_credit", "spend_limit"):
        raise HTTPException(400, msg)
    machine.save_key(key)
    return machine.status(fresh=True)


@app.delete("/api/claude/key")
def claude_forget_key():
    machine.forget_key()
    return machine.status(fresh=True)


# --------------------------------------------------------------------------- projects
@app.get("/api/projects")
def list_projects():
    return [_summary(p) for p in Project.all()]


_name_lock = threading.Lock()


def _new_name() -> str:
    """A folder for a project nobody named: the date, and a number after it from the second one of
    the day on. The folder is made at once, so two uploads at the same moment never share one."""
    base = time.strftime("%Y-%m-%d")
    with _name_lock:
        k = 1
        while True:
            name = base if k == 1 else f"{base}-{k}"
            folder = home() / name
            if not folder.exists():
                folder.mkdir(parents=True)
                return name
            k += 1


def title_from_brief(brief: str) -> str:
    """What a new project is called on screen until Claude names the reel: the idea's first words."""
    first = re.split(r"[.,:;!?\n]|\s[-–—]\s", brief.strip(), maxsplit=1)[0].split()
    title = " ".join(first[:5])
    if len(title) > 40:
        title = title[:40].rsplit(" ", 1)[0]
    return title or "ריל חדש"


@app.post("/api/projects")
def create_project(
    brief: str = Form(...),
    files: List[UploadFile] = File(...),
    name: Optional[str] = Form(None),
    length: Optional[float] = Form(None),
    lang: str = Form("he"),
    start: bool = Form(False),
    video_type: Optional[str] = Form(None),
):
    """A new project. Without a name, its folder is named by the date and the screen shows a title
    taken from the idea (Claude's name for the reel replaces it after the first edit). With start, the
    reel starts being made at once (see run_make): the page may be closed while it is. `video_type`: the
    key of one of the creator's types; the project keeps a copy of its template."""
    if not brief.strip():
        raise HTTPException(400, "כתבו במשפט אחד על מה הריל")
    vtype = templates.find(video_type) if video_type else None
    if video_type and vtype is None:
        raise HTTPException(400, "סוג הסרטון לא נמצא")
    for up in files:
        if Path(up.filename or "").suffix.lower() not in VIDEO_EXT | media.PHOTO_EXT:
            raise HTTPException(400, f"הקובץ {up.filename} הוא לא סרטון או תמונה שאפשר לקרוא. אפשר להעלות MP4, MOV, JPEG, PNG או HEIC.")
    if name:
        if not valid_name(name):
            raise HTTPException(400, "שם הפרויקט: אותיות באנגלית, ספרות, מקף או קו תחתון")
        p = Project(name)
        if p.exists:
            raise HTTPException(409, "כבר יש פרויקט בשם הזה")
    else:
        p = Project(_new_name())
    try:
        saved = [_save_upload(up, p.dir / "media") for up in files]
        Project.create(p.name, saved, brief.strip(), lang, length or None, video_type=vtype)
        if not name:
            with p.edit_meta() as m:
                m["title"], m["title_auto"] = title_from_brief(brief), True
    except Exception as e:
        shutil.rmtree(p.dir, ignore_errors=True)
        if isinstance(e, media.FFmpegError):
            if "HEIC" in str(e):
                raise HTTPException(400, "תמונות HEIC נקראות רק ב-Mac. אפשר לייצא את התמונה כ-JPEG ולהעלות שוב.")
            raise HTTPException(400, f"לא הצלחתי לקרוא את אחד הקבצים: {e}")
        raise
    if start:
        run_make(p.name)
    return _summary(p)


@app.get("/api/projects/{name}")
def project_detail(name: str):
    p = get_project(name)
    m = p.meta()
    plan = p.plan()
    versions = [{"id": v.stem, "label": p.version_label(v.stem), "mtime": v.stat().st_mtime} for v in p.versions()]
    style = p.style()
    return {
        **_summary(p),
        "language": m.get("language", "he"),
        "target_len": m.get("target_len"),
        "video_type": m.get("video_type"),
        "music": Path(m["music"]).name if m.get("music") else None,
        "use_music": m.get("use_music", True),
        "music_volume": p.music_volume(),
        "review": m.get("review", True),
        "font": style["font"],
        "style": style,
        "clip_info": {cid: {k: c[k] for k in ("duration", "display_w", "display_h", "has_audio")}
                      | {"file": Path(c.get("photo") or c["path"]).name, "photo": bool(c.get("photo")),
                         "hdr": c.get("transfer") in media.HDR_TRANSFERS}
                      for cid, c in m["clips"].items()},
        "plan": plan.model_dump() if plan else None,
        **_keys(p, plan),
        "duration": plan.duration() if plan else 0,
        "versions": versions,
        "chat": p.chat(),
        "hooks": p.hooks(),
        "targets": m.get("targets") or {},
        "performance": m.get("performance") or {},
        "images": _images(p),
        "sounds": _sounds(p),
    }


def _images(p: Project) -> dict:
    """The project's uploaded images, as the editor needs them: {name: {w, h, url}}."""
    return {n: {**v, "url": f"/files/{p.name}/images/{quote(n)}"} for n, v in p.images().items()}


def _sounds(p: Project) -> dict:
    """The project's sounds (effects, voice-over), as the editor needs them: {name: {duration, url}}."""
    return {n: {**v, "url": f"/files/{p.name}/sounds/{quote(n)}"} for n, v in p.sounds().items()}


class SettingsIn(BaseModel):
    title: Optional[str] = None
    brief: Optional[str] = None
    target_len: Optional[float] = None
    font: Optional[str] = None
    use_music: Optional[bool] = None
    music_volume: Optional[float] = Field(default=None, ge=0, le=1)
    review: Optional[bool] = None
    style: Optional[dict] = None
    video_type: Optional[str] = None   # the key of one of the creator's types; "" or null: none


@app.put("/api/projects/{name}/settings")
def update_settings(name: str, body: SettingsIn):
    """Only the fields that were sent change."""
    p = get_project(name)
    sent = body.model_fields_set
    vtype = templates.find(body.video_type) if body.video_type else None
    if "video_type" in sent and body.video_type and vtype is None:
        raise HTTPException(400, "סוג הסרטון לא נמצא")
    with p.edit_meta() as m:
        if body.title and body.title.strip():
            m["title"], m["title_auto"] = body.title.strip()[:80], False   # named by the creator: Claude no longer names it
        if body.brief and body.brief.strip():
            m["brief"] = body.brief.strip()
        if "target_len" in sent:
            m["target_len"] = body.target_len or None
        if "video_type" in sent:   # a copy of the template as it is now; Claude's next changes follow it
            m["video_type"] = vtype
        if body.use_music is not None:
            m["use_music"] = body.use_music
        if body.music_volume is not None:
            m["music_volume"] = round(body.music_volume, 2)
        if body.review is not None:
            m["review"] = body.review
        if body.font and body.font.strip():
            m["font"] = body.font.strip()
            if m.get("style"):
                m["style"]["font"] = m["font"]
        if body.style is not None:
            st = clean_style(body.style, body.style.get("font") or m.get("font") or "Arial")
            m["style"], m["font"] = st, st["font"]
    return {"ok": True, "style": p.style(), **_keys(p), "video_type": p.meta().get("video_type")}


@app.post("/api/projects/{name}/photos")
def add_photos(name: str, files: List[UploadFile] = File(...)):
    """Photos added to the raw footage while the reel is being edited: each becomes a clip of its
    own (a still picture), ready to be put in the reel like any other footage."""
    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(409, "אפשר להוסיף תמונות אחרי שניתוח החומר מסתיים")
    job = JOBS.get(name)
    if job and job.status == "running":   # an analysis or an edit that is under way works from the list of clips it began with
        raise HTTPException(409, "יש פעולה שרצה בפרויקט הזה. נסו שוב כשהיא תסתיים.")
    for up in files:
        if Path(up.filename or "").suffix.lower() not in media.PHOTO_EXT:
            raise HTTPException(400, f"זה לא קובץ תמונה: {up.filename} (JPG, PNG, WebP או HEIC)")
    saved = [_save_upload(up, p.dir / "media") for up in files]
    try:
        added = p.add_photos(saved)
    except media.FFmpegError as e:
        for f in saved:
            f.unlink(missing_ok=True)
        heic = "HEIC" in str(e)
        raise HTTPException(400, "תמונות HEIC נקראות רק ב-Mac. אפשר לייצא את התמונה כ-JPEG ולהעלות שוב." if heic else "לא הצלחתי לקרוא את אחת התמונות")
    start_proxies(p)
    return {"clips": added}


@app.post("/api/projects/{name}/footage")
def add_footage(name: str, files: List[UploadFile] = File(...)):
    """Videos added to the raw footage while the reel is being edited. They are looked through and
    transcribed like the footage the project began with, and that takes a while: a job. The edit
    goes on meanwhile; the new clips are in the footage when the job is done."""
    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(409, "אפשר להוסיף חומר גלם אחרי שניתוח החומר מסתיים")
    job = JOBS.get(name)
    if job and job.status == "running":
        raise HTTPException(409, "יש פעולה שרצה בפרויקט הזה. נסו שוב כשהיא תסתיים.")
    for up in files:
        if Path(up.filename or "").suffix.lower() not in VIDEO_EXT:
            raise HTTPException(400, f"זה לא קובץ וידאו: {up.filename}")
    saved = [_save_upload(up, p.dir / "media") for up in files]

    def forget():
        for f in saved:
            f.unlink(missing_ok=True)

    try:  # a file that cannot be read is refused now, and not minutes into the work
        for f in saved:
            media.probe(f)
    except Exception:
        forget()
        raise HTTPException(400, "לא הצלחתי לקרוא את אחד הקבצים")
    model = os.environ.get("REELCUT_WHISPER_MODEL") or None

    def work(job: Job):
        job.log("מנתח את החומר החדש" if len(saved) == 1 else f"מנתח את החומר החדש ({len(saved)} קבצים)")
        try:
            p.add_clips(saved, model, log=job.log)
        except Exception:
            forget()
            raise
        job.log("החומר החדש נוסף לחומר הגלם")

    try:
        return start_job(name, "footage", work, after=lambda: start_proxies(p)).as_dict()
    except HTTPException:
        forget()
        raise


@app.get("/api/projects/{name}/index")
def project_index(name: str):
    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(404, "החומר עוד לא נותח")
    idx = p.index()
    clips = {}
    for cid, c in idx["clips"].items():
        clips[cid] = {
            "file": Path(c.get("photo") or c["path"]).name, "photo": bool(c.get("photo")), "duration": c["duration"],
            "display_w": c["display_w"], "display_h": c["display_h"], "has_audio": c["has_audio"],
            "src": f"/clip/{p.name}/{cid}",
            "frames": [{"t": f["t"], "url": _rel_url(p, f["path"]), "weak": f["sharpness"] < 40 or f["brightness"] < 35}
                       for f in c["frames"]],
            "words": [w for s in c["transcript"] for w in s["words"]],
            "lines": [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in c["transcript"]],
            "scene_cuts": c["scene_cuts"],
        }
    return {"clips": clips}


class WordEdit(BaseModel):
    start: float
    word: str


class WordsIn(BaseModel):
    clip_id: str
    edits: List[WordEdit]


@app.put("/api/projects/{name}/words")
def edit_words(name: str, body: WordsIn):
    """Fix what the transcription got wrong. An empty word hides it from the subtitles.
    The first transcription of a changed word is kept in `orig`. A word that was added by hand
    (see add_word) has no first transcription: emptied, it goes, and its time goes back to the
    word it was taken from."""
    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(400, "החומר עוד לא נותח")
    idx = p.index()
    clip = idx["clips"].get(body.clip_id)
    if clip is None:
        raise HTTPException(404, "הקובץ לא נמצא")
    changed = 0
    for e in body.edits:
        new = " ".join(e.word.split())[:60]
        for line in clip["transcript"]:
            hit = [w for w in line["words"] if abs(w["start"] - e.start) < 0.006]
            for w in hit:
                if new == w["word"]:
                    continue
                changed += 1
                if w.get("added"):
                    if new:
                        w["word"] = new
                        continue
                    k = line["words"].index(w)
                    if k > 0 and abs(line["words"][k - 1]["end"] - w["start"]) < 0.006:
                        line["words"][k - 1]["end"] = w["end"]
                    del line["words"][k]
                    continue
                w.setdefault("orig", w["word"])
                w["word"] = new
                if w["orig"] == new:
                    del w["orig"]
            if hit:  # Claude reads the line text, so corrections reach it too
                line["text"] = " ".join(w["word"] for w in line["words"] if w["word"])
    if changed:
        p.save_index(idx)
    return {"changed": changed, **_keys(p)}


class WordAdd(BaseModel):
    clip_id: str
    after: float   # the start of the word the new one comes after
    word: str


@app.post("/api/projects/{name}/words/add")
def add_word(name: str, body: WordAdd):
    """A word the transcription missed, said right after a word it heard: the new word takes the second
    half of that word's time, so it is always in the same piece of the reel and in the same subtitle line."""
    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(400, "החומר עוד לא נותח")
    idx = p.index()
    clip = idx["clips"].get(body.clip_id)
    if clip is None:
        raise HTTPException(404, "הקובץ לא נמצא")
    new = " ".join(body.word.split())[:60]
    if not new:
        raise HTTPException(400, "אין מילה להוסיף")
    for line in clip["transcript"]:
        for k, w in enumerate(line["words"]):
            if abs(w["start"] - body.after) >= 0.006:
                continue
            mid = round((w["start"] + w["end"]) / 2, 3)
            if mid - w["start"] < 0.02:
                raise HTTPException(400, "המילה קצרה מדי כדי להוסיף אחריה עוד אחת")
            added = {"start": mid, "end": w["end"], "word": new, "added": True}
            w["end"] = mid
            line["words"].insert(k + 1, added)
            line["text"] = " ".join(x["word"] for x in line["words"] if x["word"])
            p.save_index(idx)
            return {"word": added, **_keys(p)}
    raise HTTPException(404, "המילה לא נמצאה")


@app.put("/api/projects/{name}/plan")
def save_plan(name: str, plan: EditPlan, snapshot: bool = False):
    """Autosave (snapshot=False) only updates plan.json; snapshot=True also stores a version.

    The editor changes the cut, not the decisions: what is out of the reel and why is kept from the
    saved edit, and what the creator took out of the reel by hand is marked as theirs."""
    from ..director import sanitize

    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(400, "החומר עוד לא נותח")
    _no_claude_edit_running(name)  # its result would silently replace this save
    idx = p.index()
    plan = sanitize(plan, idx, snap=False, images=list(p.images()), sounds=p.sound_lengths())
    before = p.plan()
    if before is not None:
        decisions.settle(before, idx)
        plan.dropped, plan.takes = before.dropped, before.takes
    decisions.settle(plan, idx, before=before, who="creator")
    vid = p.store_plan(plan, "עריכה ידנית") if snapshot else None
    if not snapshot:
        p.save_current(plan)
    return {"version": vid, "duration": plan.duration(), **_keys(p, plan)}


@app.get("/api/projects/{name}/decisions")
def decisions_view(name: str):
    """The decisions page: all of the footage in the order it was filmed, marked with what is in the reel,
    what is out and why, and what nobody decided about."""
    p = get_project(name)
    plan = p.plan()
    if plan is None or not p.analyzed:
        raise HTTPException(400, "עוד אין עריכה")
    return decisions.pieces(plan, p.index())


class DecideIn(BaseModel):
    op: str = Field(description="out: take the stretch out of the reel · in: bring it back · take: put another take in · "
                                "keep: a stretch Claude was not sure about stays out, as the creator's decision")
    clip_id: Optional[str] = None
    start: Optional[float] = None
    end: Optional[float] = None
    group: Optional[int] = None
    take: Optional[int] = None   # from 1


DECIDE_FAILED = {"A reel needs at least one segment": "אי אפשר להוציא את כל מה שבריל: צריך להשאיר לפחות קטע אחד."}


@app.post("/api/projects/{name}/decide")
def decide(name: str, body: DecideIn):
    """A click on the decisions page: a stretch of the footage out of the reel or back in, or another take
    of a line. The cut changes as it would by hand in the editor, and what sits over it follows its picture."""
    from ..director import sanitize
    from ..edits import Editor

    p = get_project(name)
    plan = p.plan()
    if plan is None or not p.analyzed:
        raise HTTPException(400, "עוד אין עריכה")
    _no_claude_edit_running(name)
    idx = p.index()
    ed = Editor(plan, idx, list(p.images()), p.sound_lengths(), by="creator",
                parts=templates.part_names(p.meta().get("video_type")))
    if body.op in ("out", "in", "keep") and (body.clip_id not in idx["clips"] or body.start is None or body.end is None):
        raise HTTPException(400, "חסר איזה קטע")
    meta = p.meta()
    # What the click changes of Claude's own decision is written down, with what Claude had decided, and the
    # creator is asked why (lessons.py). A click that takes back the creator's own earlier one is not a new
    # correction: the record of the earlier one goes.
    change: Optional[dict] = None
    undone: List[dict] = []
    if body.op == "out":
        undone = lessons.mine(meta, "in", body.clip_id, body.start, body.end)
        clip = idx["clips"][body.clip_id]
        if not undone and (decisions.said(clip, body.start, body.end) or not decisions.spoken(clip)):   # not for a pause
            s = next((s for s in plan.segments if s.clip_id == body.clip_id
                      and s.start - 1e-6 <= (body.start + body.end) / 2 <= s.end + 1e-6), None)
            change = {"op": "out", "clip_id": body.clip_id, "start": body.start, "end": body.end,
                      "claude": {"part": (s.part or s.role) if s else None, "reason": s.reason if s else ""}}
        a, b = body.start, body.end
        if decisions.spoken(clip) and not decisions.said(clip, a, b):   # a pause: the words around it keep their air
            a, b = decisions.pause_range(clip, a, b)
        text, failed = ed.run("drop", {"clip_id": body.clip_id, "start": a, "end": b})
    elif body.op == "in":
        mid = (body.start + body.end) / 2
        hit = [d for d in ed.plan.dropped if d.clip_id == body.clip_id and d.start - 0.01 <= mid <= d.end + 0.01]
        if not hit:
            raise HTTPException(404, "הקטע הזה כבר לא מחוץ לריל")
        # only the piece that was clicked comes back (its words, with a little air): the rest of the stretch
        # that was taken out with it stays out, with its reason. What would be left on either side with no
        # words, too short to be a pause of its own on the page, comes back with it.
        d, clip = hit[0], idx["clips"][body.clip_id]
        if d.by == "creator":
            undone = lessons.mine(meta, "out", body.clip_id, body.start, body.end)
        elif decisions.said(clip, body.start, body.end) or not decisions.spoken(clip):   # not for a pause
            change = {"op": "in", "clip_id": body.clip_id, "start": body.start, "end": body.end,
                      "claude": {"kind": d.kind, "reason": d.reason, "unsure": d.uncertain, "by": d.by}}
        a, b = decisions.clicked(clip, d, body.start, body.end)
        if b - a >= decisions.TINY and (a > d.start + 1e-6 or b < d.end - 1e-6):
            piece = d.model_copy()
            piece.start, piece.end = a, b
            decisions.carve(ed.plan.dropped, d.clip_id, a, b)
            ed.plan.dropped.append(piece)
            d = piece
        text, failed = ed.run("bring_back", {"ids": [ed._mark("d", d)]})
    elif body.op == "keep":
        if not decisions.keep_out(ed.plan, idx["clips"][body.clip_id], body.clip_id, body.start, body.end):
            raise HTTPException(404, "הקטע הזה כבר לא מסומן ״לא בטוח״")
        text, failed = "", False
    elif body.op == "take":
        if body.group is None or not 0 <= body.group < len(ed.plan.takes) or body.take is None:
            raise HTTPException(404, "הטייק לא נמצא")
        g = ed.plan.takes[body.group]
        key, rec = lessons.group_key(g), lessons.take_record(meta, lessons.group_key(g))
        if rec is not None and rec["claude_take"] == body.take:
            undone = [rec]   # back to Claude's take
        elif rec is not None or g.by == "claude":
            undone = [rec] if rec is not None else []
            change = {"op": "take", "group": key, "line": g.line, "clip_id": g.takes[body.take - 1].clip_id if 0 < body.take <= len(g.takes) else None,
                      "claude_take": rec["claude_take"] if rec else g.chosen + 1, "creator_take": body.take,
                      "claude": {"reason": rec["claude"]["reason"] if rec else g.reason}}
        text, failed = ed.run("choose_take", {"id": ed._mark("g", g), "take": body.take})
        if not failed:
            g.reason = ""   # Claude's reason was for its own take; the creator's comes when they give it
    else:
        raise HTTPException(400, "פעולה לא מוכרת")
    if failed:
        raise HTTPException(400, next((v for k, v in DECIDE_FAILED.items() if k in text), "הפעולה לא הצליחה"))
    new = decisions.settle(sanitize(ed.plan, idx, snap=False, images=list(p.images()), sounds=p.sound_lengths()), idx)
    for rec in undone:   # the creator took back their own change: the decision is Claude's again, as Claude had it
        c, m = rec.get("claude") or {}, (rec.get("start", 0) + rec.get("end", 0)) / 2
        if rec["op"] == "out":
            for s in new.segments:
                if s.clip_id == rec["clip_id"] and s.start - 1e-6 <= m <= s.end + 1e-6 and not s.reason:
                    s.reason = c.get("reason") or ""
        elif rec["op"] == "in":
            for d in new.dropped:
                if d.by == "creator" and d.clip_id == rec["clip_id"] and d.start - 1e-6 <= m <= d.end + 1e-6:
                    d.kind, d.reason, d.uncertain = c.get("kind"), c.get("reason") or "", bool(c.get("unsure"))
                    d.by = "auto" if c.get("by") == "auto" else "claude"
        elif rec["claude_take"] == body.take:
            for g in new.takes:
                if lessons.group_key(g) == rec["group"]:
                    g.by, g.reason = "claude", c.get("reason") or ""
    p.save_current(new)
    ask = None
    if change is not None or undone:
        with p.edit_meta() as m:
            lessons.forget(m, undone)
            if change is not None:
                rec = lessons.record(m, change)
                said = (decisions.said(idx["clips"][change["clip_id"]], change["start"], change["end"]) if change["op"] != "take"
                        else change["line"])
                ask = {"id": rec["id"], "op": change["op"], "said": said}
    return {"plan": new.model_dump(), "decisions": decisions.pieces(new, idx), "duration": new.duration(),
            "ask": ask, **_keys(p, new)}


class WhyIn(BaseModel):
    id: str
    why: str = ""


@app.post("/api/projects/{name}/why")
def why(name: str, body: WhyIn):
    """The creator's reason for a change they made to one of Claude's decisions (asked right after the click).
    It is kept for the learning, and shown with the decision on the page."""
    p = get_project(name)
    text = " ".join(body.why.split())[:lessons.WHY_MAX]
    with p.edit_meta() as m:
        rec = next((e for e in m.get("corrections") or [] if e.get("id") == body.id), None)
        if rec is None:
            raise HTTPException(404, "השינוי הזה כבר לא קיים")
        rec["why"] = text
    plan = p.plan()
    if plan is not None and text:
        # shown on the page with the decision itself: the stretch the creator took out, the one they brought back
        # (when it is a segment of its own), or the take they chose
        if rec["op"] == "out":
            for d in plan.dropped:
                if d.by == "creator" and d.clip_id == rec["clip_id"] and d.start - 0.05 <= (rec["start"] + rec["end"]) / 2 <= d.end + 0.05:
                    d.reason = text
        elif rec["op"] == "in":
            for s in plan.segments:
                if s.clip_id == rec["clip_id"] and not s.reason and s.start - 0.05 <= (rec["start"] + rec["end"]) / 2 <= s.end + 0.05:
                    s.reason = text
        else:
            for g in plan.takes:
                if lessons.group_key(g) == rec["group"] and g.by == "creator":
                    g.reason = text
        p.save_current(plan)
    return {"id": body.id, "why": text, "decisions": decisions.pieces(plan, p.index()) if plan is not None else None}


@app.post("/api/projects/{name}/restore/{vid}")
def restore(name: str, vid: str):
    p = get_project(name)
    _no_claude_edit_running(name)
    try:
        plan = p.restore(vid)
    except FileNotFoundError:
        raise HTTPException(404, "הגרסה לא נמצאה")
    vid2 = p.store_plan(plan, f"שחזור של {vid}")
    return {"version": vid2}


@app.post("/api/projects/{name}/music")
def upload_music(name: str, file: UploadFile = File(...)):
    p = get_project(name)
    if Path(file.filename or "").suffix.lower() not in AUDIO_EXT:
        raise HTTPException(400, "קובץ מוזיקה לא נתמך")
    f = _save_upload(file, p.dir / "media" / "music")
    with p.edit_meta() as m:
        m["music"] = str(f.resolve())
        m["use_music"] = True
    return {"music": f.name, **_keys(p)}


# ---- images shown over the picture (a logo, a sticker). The brand kit keeps the ones to use again.
def _brand_dir() -> Path:
    return home() / ".brand"


def _brand_images() -> list:
    d = _brand_dir()
    files = sorted((f for f in d.iterdir() if f.suffix.lower() in IMAGE_EXT), key=lambda f: f.stat().st_mtime) if d.is_dir() else []
    return [{"name": f.name, "url": f"/brand/{quote(f.name)}?v={int(f.stat().st_mtime)}"} for f in files]


@app.get("/api/brand/images")
def brand_images():
    return {"images": _brand_images()}


@app.get("/brand/{file}")
def brand_image(file: str):
    f = _brand_dir() / Path(file).name
    if f.suffix.lower() not in IMAGE_EXT or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f)


def _take_image(p: Project, f: Path) -> str:
    from ..render import image_size

    size = image_size(f)
    if size is None:
        f.unlink(missing_ok=True)
        raise HTTPException(400, "לא הצלחתי לקרוא את התמונה")
    p.add_image(f, size)
    return f.name


@app.post("/api/projects/{name}/images")
def upload_image(name: str, file: UploadFile = File(...), keep: bool = Form(False)):
    """An image for this project; keep=True also puts it in the brand kit, for the next projects."""
    p = get_project(name)
    if Path(file.filename or "").suffix.lower() not in IMAGE_EXT:
        raise HTTPException(400, "קובץ תמונה לא נתמך (PNG, JPG או WebP)")
    saved = _take_image(p, _save_upload(file, p.dir / "images"))
    if keep:
        _brand_dir().mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p.dir / "images" / saved, _brand_dir() / saved)
    return {"name": saved, "images": _images(p), "brand": _brand_images()}


class BrandImageIn(BaseModel):
    file: str


@app.post("/api/projects/{name}/images/brand")
def use_brand_image(name: str, body: BrandImageIn):
    """Bring an image of the brand kit into this project (a copy: the project stays whole on its own)."""
    p = get_project(name)
    src = _brand_dir() / Path(body.file).name
    if src.suffix.lower() not in IMAGE_EXT or not src.is_file():
        raise HTTPException(404, "התמונה לא נמצאה בערכת המותג")
    dst = p.dir / "images" / src.name
    if not (dst.is_file() and dst.stat().st_size == src.stat().st_size):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    return {"name": _take_image(p, dst), "images": _images(p)}


# ---- sounds heard on top of the reel: effects, and voice-over recorded in the editor.
# Like the images, the ones to use again are kept in the brand kit.
_kit_lengths: Dict[str, tuple] = {}   # {path: (mtime, seconds)}: a kept sound is measured once


def _brand_sounds() -> list:
    d = _brand_dir() / "sounds"
    out = []
    for f in sorted((f for f in d.iterdir() if f.suffix.lower() == ".m4a"), key=lambda f: f.stat().st_mtime) if d.is_dir() else []:
        mtime = f.stat().st_mtime
        hit = _kit_lengths.get(str(f))
        if not hit or hit[0] != mtime:
            hit = _kit_lengths[str(f)] = (mtime, media.sound_length(f))
        if hit[1] >= 0.05:
            out.append({"name": f.name, "duration": round(hit[1], 3)})
    return out


@app.get("/api/brand/sounds")
def brand_sounds():
    return {"sounds": _brand_sounds()}


class BrandSoundIn(BaseModel):
    file: str


@app.post("/api/projects/{name}/sounds/brand")
def use_brand_sound(name: str, body: BrandSoundIn):
    """Bring a sound of the brand kit into this project (a copy: the project stays whole on its own)."""
    p = get_project(name)
    src = _brand_dir() / "sounds" / Path(body.file).name
    if src.suffix.lower() != ".m4a" or not src.is_file():
        raise HTTPException(404, "הצליל לא נמצא בין הצלילים השמורים")
    length = media.sound_length(src)
    if length < 0.05:
        raise HTTPException(400, "לא הצלחתי לקרוא את הצליל")
    dst, n = p.dir / "sounds" / src.name, 1
    while dst.exists() and dst.stat().st_size != src.stat().st_size:   # another sound of the project has this name: it stays
        dst = p.dir / "sounds" / f"{src.stem}_{n}.m4a"
        n += 1
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    p.add_sound(dst, length)
    return {"name": dst.name, "sounds": _sounds(p)}


@app.post("/api/projects/{name}/sounds")
def upload_sound(name: str, file: UploadFile = File(...), keep: bool = Form(False)):
    """A sound for this project; keep=True also puts it in the brand kit, for the next projects.
    It is kept as AAC in an MP4 file, whatever came in (an MP3, a WAV, what the browser's recorder
    makes): every browser plays that and finds any moment of it exactly."""
    p = get_project(name)
    if Path(file.filename or "").suffix.lower() not in SOUND_EXT:
        raise HTTPException(400, "קובץ צליל לא נתמך")
    raw = _save_upload(file, p.dir / "work" / "incoming")
    stem = re.sub(r"[^\w\-]+", "_", raw.stem, flags=re.UNICODE).strip("_")[:40] or "sound"
    dst, n = p.dir / "sounds" / f"{stem}.m4a", 1
    while dst.exists():
        dst = p.dir / "sounds" / f"{stem}_{n}.m4a"
        n += 1
    try:
        proxy.build_music(raw, dst)
        length = media.sound_length(dst)
    except media.FFmpegError:
        length = 0.0
    finally:
        raw.unlink(missing_ok=True)
    if length < 0.05 or length > MAX_SOUND:
        dst.unlink(missing_ok=True)
        raise HTTPException(400, "הצליל ארוך מדי (עד 10 דקות)" if length > MAX_SOUND else "לא הצלחתי לקרוא את הצליל")
    p.add_sound(dst, length)
    if keep:
        kit = _brand_dir() / "sounds"
        kit.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(dst, kit / dst.name)
    return {"name": dst.name, "sounds": _sounds(p), "brand": _brand_sounds()}


@app.get("/api/projects/{name}/sound-peaks/{file}")
def sound_waveform(name: str, file: str):
    p = get_project(name)
    f = p.dir / "sounds" / Path(file).name
    if f.name not in p.sounds():
        raise HTTPException(404)
    return audio.clip_peaks(p.dir / "work", "snd_" + f.stem, f)


@app.delete("/api/projects/{name}/music")
def remove_music(name: str):
    p = get_project(name)
    with p.edit_meta() as m:
        m.pop("music", None)
    return {"ok": True, **_keys(p)}


@app.get("/api/projects/{name}/music-analysis")
def music_info(name: str):
    """Waveform and beats of the music track (computed once, then cached)."""
    p = get_project(name)
    music = _music_file(p.meta())
    if music is None:
        raise HTTPException(404, "אין מוזיקה בפרויקט")
    data = audio.music_analysis(music, p.dir / "work")
    return {k: data[k] for k in ("duration", "per_sec", "peaks", "bpm", "beats")}


@app.get("/api/projects/{name}/peaks/{cid}")
def clip_waveform(name: str, cid: str):
    p = get_project(name)
    c = p.meta()["clips"].get(cid)
    if not c:
        raise HTTPException(404)
    if not c["has_audio"] or not Path(c["path"]).is_file():
        return {"per_sec": audio.PEAKS_PER_SEC, "peaks": []}
    return audio.clip_peaks(p.dir / "work", cid, Path(c["path"]))


# --------------------------------------------------------------------------- item tracking
class TargetIn(BaseModel):
    t: float
    x: float
    y: float
    w: float
    h: float


def _clip_meta(p: Project, cid: str) -> dict:
    c = p.meta()["clips"].get(cid)
    if not c or not Path(c["path"]).is_file():
        raise HTTPException(404, "הקובץ לא נמצא")
    return c


@app.put("/api/projects/{name}/targets/{cid}")
def set_target(name: str, cid: str, body: TargetIn):
    """The item to follow in this clip: a box the creator drew on the frame at second `t`."""
    p = get_project(name)
    c = _clip_meta(p, cid)
    target = clean_target({**body.model_dump(), "t": min(body.t, max(0.0, c["duration"] - 0.05))})
    with p.edit_meta() as m:
        m.setdefault("targets", {})[cid] = target
    return {"target": target, **_keys(p)}


@app.delete("/api/projects/{name}/targets/{cid}")
def remove_target(name: str, cid: str):
    p = get_project(name)
    with p.edit_meta() as m:
        (m.get("targets") or {}).pop(cid, None)
    return {"ok": True, **_keys(p)}


@app.get("/api/projects/{name}/track/{cid}")
def item_track(name: str, cid: str, start: float, end: float):
    """Where the marked item is between `start` and `end` of the clip, so the editor can show
    the frame following it before anything is rendered.
    points: [[second of the clip, x, y]], the item's centre as parts of the picture."""
    from ..render import smooth_item

    p = get_project(name)
    c = _clip_meta(p, cid)
    targets = p.meta().get("targets") or {}
    if cid not in targets:
        raise HTTPException(404, "לא סומן פריט בקובץ הזה")
    start, end = max(0.0, start), min(c["duration"], max(end, start + 0.2))
    try:
        samples = Tracks(p.dir / "work", targets).samples(cid, Path(c["path"]), start, end)
    except media.FFmpegError as e:
        raise HTTPException(500, f"שגיאת ffmpeg: {e}")
    known = sum(1 for _, pt in samples if pt is not None)
    smooth = smooth_item(samples) or []
    return {"found": round(known / max(1, len(samples)), 3),
            "points": [[round(t, 3), round(x, 4), round(y, 4)] for t, x, y in smooth]}


# --------------------------------------------------------------------------- live preview
# The editor plays the edit straight from light copies of the footage (see proxy.py). They are
# made in the background, one file at a time, and are not a job: editing never waits for them.
PROXY: Dict[str, dict] = {}            # project -> {"running": bool, "clips": {cid: {"progress", "error"}}, "clean": the same}
_proxy_lock = threading.Lock()
_proxy_gate = threading.Semaphore(1)   # one ffmpeg at a time, whatever the number of open projects
_framing_locks: Dict[str, threading.Lock] = {}
_look_table: Optional[bytes] = None


def _spoken(index: Optional[dict]) -> set:
    """The clips in which words are heard: the ones the voice clean-up works on."""
    return {cid for cid, c in ((index or {}).get("clips") or {}).items()
            if c.get("has_audio") and any(s.get("words") for s in c.get("transcript") or [])}


def _clean_filter(levels: dict, cid: str) -> str:
    from ..render import clean_filter

    return clean_filter(levels[cid]["noise"])


def _clean_copy(work: Path, cid: str, levels: dict) -> Path:
    return proxy.clean_path(work, cid, _clean_filter(levels, cid))


def start_proxies(p: Project, voice: bool = False, clean: bool = False) -> None:
    """Make the proxies this project still lacks. Does nothing when they exist or are being made.
    voice: also measure the speech of every clip, for the voice clean-up. clean: and make the copies
    with a cleaned voice, which the live preview plays while the edit asks for one."""
    m = p.meta()
    work = p.dir / "work"
    music = _music_file(m)
    index = p.index() if (voice or clean) and p.analyzed else None
    with _proxy_lock:
        st = PROXY.setdefault(p.name, {"running": False, "clips": {}})
        st.setdefault("clean", {})
        todo = [cid for cid, c in m["clips"].items()
                if not proxy.is_ready(Path(c["path"]), proxy.proxy_path(work, cid)) and not st["clips"].get(cid, {}).get("error")]
        try:
            plan = p.plan()
        except Exception:  # a plan that cannot be read is no reason to leave the footage without copies
            plan = None
        if plan is not None:  # the files the edit uses first: they are what the viewer is waiting for
            used = {s.clip_id for s in plan.segments}
            todo.sort(key=lambda cid: cid not in used)
        need_music = music is not None and not proxy.is_ready(music, proxy.music_path(work, music)) and not st.get("music_error")
        levels = audio.voice_levels(work, index["clips"], measure=False) if index and not st.get("voice_error") else {}
        need_voice = levels is None
        need_clean = bool(index) and clean and (need_voice or bool(todo) or any(
            not proxy.is_ready(proxy.proxy_path(work, cid), _clean_copy(work, cid, levels)) and not st["clean"].get(cid, {}).get("error")
            for cid in levels if cid in m["clips"]))
        if st["running"] or not (todo or need_music or need_voice or need_clean):
            return
        st["running"] = True
        for cid in todo:
            st["clips"][cid] = {"progress": 0.0, "error": None}

    def worker():
        try:
            if need_music:  # seconds of work, and the music is heard from the first moment
                try:
                    proxy.build_music(music, proxy.music_path(work, music))
                except Exception as e:
                    traceback.print_exc()
                    st["music_error"] = friendly_error(e)
            for cid in todo:
                info = st["clips"][cid]
                try:
                    with _proxy_gate:
                        proxy.build(m["clips"][cid], proxy.proxy_path(work, cid), lambda f: info.__setitem__("progress", f))
                except Exception as e:
                    traceback.print_exc()
                    info["error"] = friendly_error(e)
            if need_voice or need_clean:
                try:
                    known = audio.voice_levels(work, index["clips"])
                except Exception as e:
                    traceback.print_exc()
                    st["voice_error"] = friendly_error(e)
                    known = {}
                for cid in (known if need_clean else []):
                    c, src = m["clips"].get(cid), proxy.proxy_path(work, cid)
                    if not c or not proxy.is_ready(Path(c["path"]), src) or st["clean"].get(cid, {}).get("error"):
                        continue
                    af = _clean_filter(known, cid)
                    dst = proxy.clean_path(work, cid, af)
                    if proxy.is_ready(src, dst):
                        continue
                    info = st["clean"][cid] = {"progress": 0.0, "error": None}
                    try:
                        with _proxy_gate:
                            proxy.build_clean(src, dst, af, float(c.get("duration") or 0), lambda f: info.__setitem__("progress", f))
                    except Exception as e:
                        traceback.print_exc()
                        info["error"] = friendly_error(e)
        finally:
            with _proxy_lock:
                st["running"] = False

    threading.Thread(target=worker, daemon=True).start()


@app.get("/api/projects/{name}/live")
def live_sources(name: str, clean: bool = False, even: bool = False):
    """What the live preview plays from: the proxy of every clip (or how far it is), and the music.
    clean / even: the edit asks for the voice clean-up. With `clean`, a clip with speech is played
    from its cleaned copy, and is not ready before that copy is. With `even`, `voice` says by how
    many dB the sound of each clip is raised or lowered (None while the clips are being measured)."""
    p = get_project(name)
    start_proxies(p, voice=clean or even, clean=clean)
    m = p.meta()
    work = p.dir / "work"
    st = PROXY.get(name) or {}
    index = p.index() if (clean or even) and p.analyzed else None
    levels = {} if not index or st.get("voice_error") else audio.voice_levels(work, index["clips"], measure=False)
    spoken = _spoken(index) if clean and levels is None else set()
    clips = {}
    for cid, c in m["clips"].items():
        path = proxy.proxy_path(work, cid)
        ready = proxy.is_ready(Path(c["path"]), path)
        info = (st.get("clips") or {}).get(cid) or {}
        clips[cid] = {
            "ready": ready, "progress": 1.0 if ready else round(info.get("progress") or 0.0, 3),
            "error": None if ready else info.get("error"),
            "src": f"/proxy/{name}/{cid}?v={int(path.stat().st_mtime)}" if ready else None,
        }
        if not (clean and ready):
            continue
        if cid in spoken:  # its voice is still being measured
            clips[cid].update(ready=False, progress=0.0, src=None, cleaning=True)
        elif levels and cid in levels:
            copy, made = _clean_copy(work, cid, levels), (st.get("clean") or {}).get(cid) or {}
            if proxy.is_ready(path, copy):
                clips[cid]["src"] = f"/proxy/{name}/{cid}?clean={copy.stem.rsplit('_', 1)[1]}&v={int(copy.stat().st_mtime)}"
            elif made.get("error"):  # the plain copy is played, and the editor says so
                clips[cid]["clean_error"] = made["error"]
            else:
                clips[cid].update(ready=False, progress=round(made.get("progress") or 0.0, 3), src=None, cleaning=True)
    music = _music_file(m)
    mp = proxy.music_path(work, music) if music else None
    return {"clips": clips,
            "music": {"src": f"/music/{name}?v={int(mp.stat().st_mtime)}"} if mp and proxy.is_ready(music, mp) else None,
            "music_error": st.get("music_error"),
            "voice": audio.voice_gains(levels) if even and levels is not None else None,
            "voice_error": st.get("voice_error")}


@app.get("/proxy/{name}/{cid}")
def proxy_clip(name: str, cid: str, clean: str = ""):
    p = get_project(name)
    c = p.meta()["clips"].get(cid)
    path = proxy.proxy_path(p.dir / "work", cid)
    if clean:  # the copy with a cleaned voice, by the mark of its filters
        if not re.fullmatch(r"[0-9a-f]{8}", clean):
            raise HTTPException(404)
        path = path.with_name(f"{cid}_clean_{clean}.mp4")
    if not c or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="video/mp4")


@app.get("/music/{name}")
def proxy_music(name: str):
    p = get_project(name)
    music = _music_file(p.meta())
    path = proxy.music_path(p.dir / "work", music) if music else None
    if not path or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="audio/mp4")


@app.get("/api/projects/{name}/framing/{cid}")
def framing(name: str, cid: str, start: float, end: float, reframe: str = "auto"):
    """How this part of the clip is framed while it plays, decided by the renderer's own code
    (faces for 'auto', the marked item for 'track'), so the live preview frames a shot the way
    the video will. points: [[second of the clip, left edge of the 9:16 window, 0..1 of the
    width]]. focus: [[second of the clip, x, y]], the followed item a zoom closes in on, or null."""
    from ..render import framing_path

    p = get_project(name)
    c = _clip_meta(p, cid)
    if reframe not in ("auto", "center", "left", "right", "track", "fit"):
        raise HTTPException(400, "מסגור לא מוכר")
    start = min(max(0.0, start), max(0.0, c["duration"] - 0.1))
    end = min(c["duration"], max(end, start + 0.1))
    # zoomed, so that the item is looked for in an upright clip too (there only a zoom follows it)
    seg = Segment(clip_id=cid, start=start, end=end, role="beat", reframe=reframe, keep_audio=False, speed=1.0, reason="",
                  zoom="punch" if reframe == "track" else "none")
    with _proxy_lock:
        lock = _framing_locks.setdefault(name, threading.Lock())
    try:
        with lock:  # the face finder keeps its frames in one work folder
            path = framing_path(seg, c, p.dir / "work", p.meta().get("targets"))
    except media.FFmpegError as e:
        raise HTTPException(500, f"שגיאת ffmpeg: {e}")
    return path


@app.get("/api/looks.png")
def looks_png():
    """The colour looks as a table the live preview applies (see render.look_table)."""
    global _look_table
    if _look_table is None:
        from ..render import look_table

        try:
            _look_table = look_table()
        except media.FFmpegError as e:
            raise HTTPException(500, f"שגיאת ffmpeg: {e}")
    return Response(_look_table, media_type="image/png", headers={"Cache-Control": "max-age=3600"})


# --------------------------------------------------------------------------- jobs API
@app.get("/api/projects/{name}/job")
def job_status(name: str):
    get_project(name)
    job = JOBS.get(name)
    return job.as_dict() if job else None


def _analyze(p: Project, job: Job) -> None:
    """Transcribe and look through the footage (on this computer)."""
    from .. import transcribe
    from ..analyze import analyze_project

    m = p.meta()
    model = os.environ.get("REELCUT_WHISPER_MODEL") or None
    order = list(m["clips"])
    lang = m.get("language", "he")

    def log(msg: str) -> None:
        at = re.match(r"^\[(\w+)\]", msg)
        if at and at.group(1) in order and len(order) > 1:
            job.detail = f"קובץ {order.index(at.group(1)) + 1} מתוך {len(order)}"
        job.log(msg)

    job.stage("listen")
    # the page says the model is coming down only when it is: the files with sound are transcribed, and it is not here
    talks = any(c.get("has_audio") and not c.get("photo") for c in m["clips"].values())
    job.model_download = talks and not transcribe.model_ready(lang, model)
    job.log("מנתח את החומר" + (" (הפעם יורד גם מודל התמלול, רק בפעם הראשונה: זה לוקח כמה דקות)" if job.model_download else ""))
    analyze_project(p.dir, m["clips"], lang, model, log=log)
    job.detail = None
    job.log("הניתוח הסתיים")


@app.post("/api/projects/{name}/analyze")
def run_analyze(name: str):
    p = get_project(name)
    return start_job(name, "analyze", lambda job: _analyze(p, job), after=lambda: start_proxies(p)).as_dict()


def _render(p: Project, job: Job, plan: EditPlan, preview: bool) -> None:
    from ..director import sanitize
    from ..render import render

    m = p.meta()
    idx = p.index()
    pl = sanitize(plan.model_copy(deep=True), idx, snap=False)  # manual trims stay exactly where they are
    key = p.render_key(pl)
    music = _music_file(m) if m.get("use_music", True) else None
    render(pl, idx, p.dir, p.output(preview), music=music, font=m.get("font") or "Arial",
           log=job.log, preview=preview, style=p.style(), targets=m.get("targets"), music_volume=p.music_volume())
    p.mark_rendered("preview" if preview else "final", key)


def _review(p: Project, job: Job, auto: bool) -> None:
    """Claude checks its edit the way a viewer sees it: frames of the rendered preview."""
    from ..analyze import preview_sheets
    from ..director import review_plan

    m = p.meta()
    plan = p.plan()
    if not p.output(True).exists() or (m.get("renders") or {}).get("preview") != p.render_key(plan):
        job.log("מכין תצוגה מקדימה לבדיקה…")
        _render(p, job, plan, True)
    job.log("Claude צופה בתצוגה המקדימה ובודק את העריכה…")
    sheets = preview_sheets(p.output(True), plan, p.dir / "work" / "review")
    rev = review_plan(p.index(), m["brief"], plan, sheets, m.get("target_len"),
                      style_profile.prompt_text(), progress=_claude_progress(job), images=list(p.images()), sounds=p.sound_lengths(),
                      template=m.get("video_type"))
    if not rev.changed:
        p.add_chat("assistant", rev.reply, changed=False, review=True)
        job.log("הבדיקה לא מצאה מה לתקן")
        return
    vid = p.store_plan(rev.plan, LABEL_REVIEW if auto else "בדיקה של Claude")
    p.add_chat("assistant", rev.reply, version=vid, changed=True, review=True)
    job.log(f"Claude תיקן ({vid}). מכין שוב תצוגה מקדימה…")
    _render(p, job, rev.plan, True)


def _first_edit(p: Project, job: Job) -> None:
    """Claude builds the reel from the footage and the idea, then (unless switched off) watches it
    once and fixes what does not work."""
    from ..director import make_plan

    m = p.meta()
    job.stage("edit")
    job.log("Claude צופה בחומר ומתכנן את העריכה…")
    try:
        rev = make_plan(p.index(), m["brief"], m.get("target_len"), style_profile.prompt_text(),
                        progress=_claude_progress(job), images=list(p.images()), sounds=p.sound_lengths(),
                        template=m.get("video_type"))
    except Exception as e:
        p.add_chat("assistant", "לא הצלחתי לבנות עריכה: " + friendly_error(e), error=True)
        raise
    vid = p.store_plan(rev.plan, LABEL_FIRST)
    p.save_hooks(None)  # opening options belonged to the previous edit
    p.add_chat("assistant", rev.reply, version=vid)
    with p.edit_meta() as now:
        if now.get("title_auto") and rev.plan.title.strip():   # Claude names the reel once; a name the creator gave stays
            now["title"], now["title_auto"] = rev.plan.title.strip()[:80], False
    job.log(f"העריכה מוכנה ({vid})")
    if m.get("review", True):
        job.stage("review")
        try:
            _review(p, job, auto=True)
        except Exception as e:  # the edit itself is ready; the second look is a bonus
            traceback.print_exc()
            job.log("הבדיקה האוטומטית לא הושלמה: " + friendly_error(e))


@app.post("/api/projects/{name}/plan")
def run_plan(name: str):
    p = get_project(name)
    if not p.analyzed:
        raise HTTPException(400, "צריך לנתח את החומר קודם")
    return start_job(name, "plan", lambda job: _first_edit(p, job)).as_dict()


@app.post("/api/projects/{name}/make")
def run_make(name: str):
    """From fresh footage to a first reel in one go: the analysis (skipped when it was done), the
    first edit and its review. The copies the live view plays start being made as soon as the
    analysis is over, while Claude edits."""
    p = get_project(name)

    def work(job: Job):
        if not p.analyzed:
            _analyze(p, job)
            start_proxies(p)
        _first_edit(p, job)

    return start_job(name, "make", work).as_dict()


class ReviseIn(BaseModel):
    instruction: str


@app.post("/api/projects/{name}/revise")
def run_revise(name: str, body: ReviseIn):
    from ..director import revise_plan

    p = get_project(name)
    current = p.plan()
    if current is None:
        raise HTTPException(400, "עוד אין עריכה")
    instruction = body.instruction.strip()
    if not instruction:
        raise HTTPException(400, "ההודעה ריקה")
    m = p.meta()
    history = p.chat()

    def work(job: Job):
        job.log("Claude קורא ועורך…")
        try:
            rev = revise_plan(p.index(), m["brief"], current, instruction, m.get("target_len"),
                              chat=history, profile_text=style_profile.prompt_text(), progress=_claude_progress(job),
                              images=list(p.images()), sounds=p.sound_lengths(), template=m.get("video_type"))
        except Exception as e:
            p.add_chat("assistant", "נתקלתי בבעיה ולא שיניתי כלום: " + friendly_error(e), error=True)
            raise
        vid = p.store_plan(rev.plan, instruction) if rev.changed else None
        p.add_chat("assistant", rev.reply, version=vid, changed=rev.changed)
        job.log(f"העריכה עודכנה ({vid})" if vid else "לא היה צורך בשינוי")

    # the creator's message is stored only once the job is certain to start
    return start_job(name, "revise", work, prepare=lambda: p.add_chat("user", instruction)).as_dict()


@app.post("/api/projects/{name}/review")
def run_review(name: str):
    p = get_project(name)
    if p.plan() is None:
        raise HTTPException(400, "עוד אין עריכה")

    def work(job: Job):
        try:
            _review(p, job, auto=False)
        except Exception as e:
            p.add_chat("assistant", "הבדיקה לא הושלמה: " + friendly_error(e), error=True)
            raise

    return start_job(name, "review", work).as_dict()


@app.post("/api/projects/{name}/hooks")
def run_hooks(name: str):
    from ..director import hook_options

    p = get_project(name)
    plan = p.plan()
    if plan is None:
        raise HTTPException(400, "עוד אין עריכה")
    m = p.meta()

    def work(job: Job):
        job.log("Claude מחפש בחומר שלוש פתיחות אחרות…")
        try:
            res = hook_options(p.index(), m["brief"], plan, m.get("target_len"), style_profile.prompt_text(),
                               progress=_claude_progress(job), template=m.get("video_type"))
            if not res.options:
                raise RuntimeError("לא מצאתי בחומר פתיחות חלופיות טובות.")
        except Exception as e:
            p.add_chat("assistant", "לא הצלחתי להציע פתיחות: " + friendly_error(e), error=True)
            raise
        ts = time.time()
        p.save_hooks({"ts": ts, "reply": res.reply, "options": [o.model_dump() for o in res.options]})
        p.add_chat("assistant", res.reply, changed=False, hooks=ts)
        job.log(f"{len(res.options)} פתיחות מוכנות לבחירה")

    return start_job(name, "hooks", work).as_dict()


class HookPick(BaseModel):
    option: int


@app.post("/api/projects/{name}/hooks/apply")
def apply_hook_option(name: str, body: HookPick):
    from ..director import apply_hook

    p = get_project(name)
    _no_claude_edit_running(name)
    data = p.hooks()
    plan = p.plan()
    if not data or plan is None or not 0 <= body.option < len(data["options"]):
        raise HTTPException(404, "הפתיחה לא נמצאה")
    opt = HookOption.model_validate(data["options"][body.option])
    new = apply_hook(plan, opt, p.index())
    vid = p.store_plan(new, f"פתיחה: {opt.title}")
    data["applied"] = body.option
    p.save_hooks(data)
    return {"version": vid}


class RenderIn(BaseModel):
    preview: bool = True
    use_music: Optional[bool] = None


@app.post("/api/projects/{name}/render")
def run_render(name: str, body: RenderIn):
    p = get_project(name)
    plan = p.plan()
    if plan is None:
        raise HTTPException(400, "עוד אין עריכה")
    if body.use_music is not None:
        with p.edit_meta() as m:
            m["use_music"] = body.use_music

    def work(job: Job):
        job.log("מכין תצוגה מדויקת…" if body.preview else "מייצא את הסרטון…")
        _render(p, job, plan, body.preview)
        job.log("הסרטון מוכן")

    return start_job(name, "preview" if body.preview else "render", work,
                     after=None if body.preview else _learn_from(p)).as_dict()


def _learn_from(p: Project) -> Callable[[], None]:
    """When a reel leaves reelcut (to CapCut, or as a finished video), what the creator decided in it joins
    what the style profile learns from. In the background, after the files are ready, so nobody waits."""
    def run() -> None:
        if style_profile.load().get("enabled", True):
            with _learn_lock:
                style_profile.learn(Project.all(), p)
    return run


@app.post("/api/projects/{name}/export")
def run_export(name: str):
    from ..director import sanitize
    from ..export import export_bundle

    p = get_project(name)
    plan = p.plan()
    if plan is None:
        raise HTTPException(400, "עוד אין עריכה")

    def work(job: Job):
        idx = p.index()
        pl = sanitize(plan.model_copy(deep=True), idx, snap=False)
        job.log("מכין חבילת עריכה: ציר זמן, קטעים וכתוביות…")
        export_bundle(pl, idx, p.dir, _export_zip(p), p.name, job.log, p.style(), p.meta().get("targets"))
        p.mark_rendered("export", p.render_key(pl))
        job.log("חבילת העריכה מוכנה")

    return start_job(name, "export", work).as_dict()


@app.post("/api/projects/{name}/capcut")
def run_capcut(name: str):
    """The rough cut and its subtitles, into the reel's folder for CapCut (see capcut.py)."""
    from .. import capcut
    from ..director import sanitize

    p = get_project(name)
    plan = p.plan()
    if plan is None or not p.analyzed:
        raise HTTPException(400, "עוד אין עריכה")

    def work(job: Job):
        idx = p.index()
        m = p.meta()
        pl = sanitize(plan.model_copy(deep=True), idx, snap=False)
        job.log("מכין את הקבצים לקאפקאט: חיתוך גס וכתוביות…")
        res = capcut.make(pl, idx, p.dir, m.get("title") or p.name, job.log, m.get("targets"))
        with p.edit_meta() as mm:
            mm["capcut"] = {"video": res["video"].relative_to(p.dir.resolve()).as_posix(),
                            "srt": res["srt"].relative_to(p.dir.resolve()).as_posix() if res["srt"] else None,
                            "key": capcut.rough_key(pl, idx, m)}
        job.log("הקבצים לקאפקאט מוכנים")

    return start_job(name, "capcut", work, after=_learn_from(p)).as_dict()


def _platform() -> str:
    return sys.platform


def _open_folder(video: Path) -> bool:
    """Show the file in the computer's file manager, selected (Finder on a Mac, Explorer on Windows)."""
    if _platform() == "darwin":
        cmd = ["open", "-R", str(video)]
    elif _platform().startswith("win"):
        cmd = ["explorer", f"/select,{video}"]
    else:
        cmd = ["xdg-open", str(video.parent)]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


@app.post("/api/projects/{name}/capcut/open")
def open_capcut_folder(name: str):
    """Open the folder of the files for CapCut on this computer (the server only answers this computer)."""
    p = get_project(name)
    out = _outputs(p).get("capcut")
    if not out:
        raise HTTPException(404, "עוד אין קבצים לקאפקאט")
    video = p.dir / (p.meta().get("capcut") or {})["video"]
    return {"opened": _open_folder(video.resolve()), "folder": str(video.parent.resolve())}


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
    skip_rate: Optional[float] = Field(default=None, ge=0, le=100)
    published_len_s: Optional[float] = Field(default=None, ge=0)
    url: Optional[str] = None


@app.put("/api/projects/{name}/performance")
def save_performance(name: str, body: PerformanceIn):
    p = get_project(name)
    perf = {k: v for k, v in body.model_dump().items() if v not in (None, "")}
    if perf:  # an empty form is "no data", not data from now
        perf["updated"] = time.time()
    with p.edit_meta() as m:
        m["performance"] = perf
    return perf


@app.post("/api/projects/{name}/performance/import")
def import_performance(name: str, file: UploadFile = File(...)):
    """Read a spreadsheet export and return its rows; the creator picks the row of this reel."""
    get_project(name)
    if Path(file.filename or "").suffix.lower() in (".xlsx", ".xls", ".numbers"):
        raise HTTPException(400, "זה קובץ גיליון. שמרו אותו כ-CSV (קובץ ‹ ייצוא ‹ CSV) והעלו שוב.")
    raw = file.file.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(400, "הקובץ גדול מדי")
    res = perfcsv.parse(raw)
    if not res["rows"]:
        raise HTTPException(400, "לא מצאתי בקובץ עמודות של צפיות, לייקים, שמירות וכדומה.")
    res["rows"] = res["rows"][:300]
    return res


@app.post("/api/projects/{name}/performance/screenshot")
def read_screenshot(name: str, file: UploadFile = File(...)):
    """Claude reads the numbers off a screenshot of the reel's insights; the page shows them to be checked first."""
    get_project(name)
    raw = file.file.read(perfshot.MAX_BYTES + 1)
    if len(raw) > perfshot.MAX_BYTES:
        raise HTTPException(400, "התמונה גדולה מדי")
    try:
        res = perfshot.read(raw)
    except ValueError:
        raise HTTPException(400, "זו לא תמונה שאפשר לקרוא. צלמו מסך ושמרו אותו כ-PNG או JPEG.")
    if not res["insights"]:
        raise HTTPException(400, "לא מצאתי בתמונה מספרים של ריל. צריך צילום מסך של ״תובנות״ (Insights) של הריל באינסטגרם.")
    return res


@app.get("/api/profile")
def get_profile():
    return {**style_profile.load(), "perf_min": style_profile.PERF_MIN}


class RuleIn(BaseModel):
    text: str
    category: str = "other"
    confidence: Optional[int] = None
    source: str = "user"
    evidence: Optional[str] = None   # a learned rule keeps what it was learned from, and how much agrees with it
    support: Optional[int] = None
    of: Optional[int] = None
    seen_in: Optional[List[str]] = None


class ProfileIn(BaseModel):
    enabled: bool = True
    summary: str = ""
    rules: List[RuleIn] = []


@app.put("/api/profile")
def put_profile(body: ProfileIn):
    with _learn_lock:
        prof = style_profile.load()
        prof["enabled"] = body.enabled
        prof["summary"] = body.summary
        prof["rules"] = [r.model_dump(exclude_none=True) for r in body.rules if r.text.strip()]
        style_profile.save(prof)
    return {**prof, "perf_min": style_profile.PERF_MIN}


@app.post("/api/profile/hypotheses/{i}/adopt")
def adopt_hypothesis(i: int):
    """The creator agrees with what the numbers suggest: it becomes their own rule, and Claude follows it."""
    with _learn_lock:
        try:
            prof = style_profile.adopt(i)
        except IndexError:
            raise HTTPException(404, "ההשערה כבר לא ברשימה")
    return {**prof, "perf_min": style_profile.PERF_MIN}


class TemplatesIn(BaseModel):
    templates: List[dict]


@app.get("/api/templates")
def get_templates():
    """The creator's video types, and the four every creator starts from (to go back to one)."""
    return {"templates": templates.all_templates(), "defaults": templates.defaults()}


@app.put("/api/templates")
def put_templates(body: TemplatesIn):
    with _learn_lock:
        try:
            saved = templates.save_all(body.templates)
        except ValueError as e:   # pydantic's ValidationError is one
            why = str(e)
            raise HTTPException(400, "לשני סוגים יש אותו מזהה" if "same key" in why else "לשני סוגים יש אותו שם" if "same name" in why
                                else "צריך לפחות סוג אחד" if "no types" in why
                                else "לכל סוג ולכל חלק צריך שם משלו, ולכל סוג לפחות חלק אחד") from e
    return {"templates": saved, "defaults": templates.defaults()}


class BrandIn(BaseModel):
    style: Optional[dict] = None


@app.put("/api/profile/brand")
def put_brand(body: BrandIn):
    """The creator's saved subtitle look; new projects start from it. null removes it."""
    with _learn_lock:
        prof = style_profile.load()
        prof["brand"] = clean_style(body.style, body.style.get("font") or "Arial") if body.style else None
        style_profile.save(prof)
    return prof


@app.post("/api/projects/{name}/learn")
def run_learn(name: str):
    p = get_project(name)
    if p.plan() is None:
        raise HTTPException(400, "עוד אין עריכה ללמוד ממנה")

    def work(job: Job):
        job.log("לומד מההחלטות שלך ומהביצועים…")
        with _learn_lock:
            before = style_profile.load().get("updated")
            prof = style_profile.learn(Project.all(), p)
        job.log("״הסגנון שלי״ התעדכן" if prof.get("updated") != before else "כבר למדתי מכל זה, אין מה לעדכן")

    return start_job(name, "learn", work).as_dict()


# --------------------------------------------------------------------------- videos the creator already published
PUBLISHED_JOB = "~published"   # the job of the style page: not a project ("~" is not in a project's name)


def _published_view() -> dict:
    data = published.load()
    job = JOBS.get(PUBLISHED_JOB)
    return {"folder": data.get("folder"), "scanned": data.get("scanned"),
            "videos": [{k: v[k] for k in ("id", "file", "length_s", "cuts", "avg_shot_s", "first_cut_s", "speech_share",
                                          "opening_words", "opening_look", "error") if k in v}
                       | ({"strip": f"/published/{v['id']}.jpg"} if published.strip_path(v["id"]).exists() else {})
                       for v in published.videos(data)],
            "job": job.as_dict() if job else None}


@app.get("/api/published")
def get_published():
    return _published_view()


@app.post("/api/published/pick")
def pick_published():
    """The computer's own folder dialog (the server runs on the creator's computer). null: cancelled, or no dialog."""
    return {"folder": published.pick_folder()}


class FolderIn(BaseModel):
    folder: Optional[str] = None   # leave out: the folder chosen before, looked at again for new videos


@app.post("/api/published")
def run_published(body: FolderIn):
    """Measure the videos of the folder that were not measured yet, then learn from all of the evidence."""
    raw = (body.folder or published.load().get("folder") or "").strip().strip('"').strip("'")
    if not raw:
        raise HTTPException(400, "עוד לא נבחרה תיקייה")
    folder = Path(raw).expanduser()
    if not folder.is_dir():
        raise HTTPException(400, "לא מצאתי תיקייה בכתובת הזאת")
    if not published.scan(folder):
        raise HTTPException(400, "אין בתיקייה הזאת סרטונים (MP4 או MOV)")

    def work(job: Job):
        model = os.environ.get("REELCUT_WHISPER_MODEL") or None

        def log(msg: str) -> None:
            m = re.match(r"^published (\d+)/(\d+): (.+)$", msg)
            job.detail = f"סרטון {m.group(1)} מתוך {m.group(2)}" if m else None
            job.log(f"מודד את ״{m.group(3)}״ (סרטון {m.group(1)} מתוך {m.group(2)})" if m else msg)

        data = published.refresh(folder.resolve(), log, whisper_model=model)
        ok = sum(1 for v in data["videos"].values() if not v.get("error"))
        job.log(f"נמדדו {ok} סרטונים")
        if ok and style_profile.load().get("enabled", True):
            job.log("לומד מהם…")
            with _learn_lock:
                before = style_profile.load().get("updated")
                prof = style_profile.learn(Project.all())
            job.log("״הסגנון שלי״ התעדכן" if prof.get("updated") != before else "אין סרטונים חדשים ללמוד מהם")

    start_job(PUBLISHED_JOB, "published", work)
    return _published_view()


@app.get("/published/{vid}.jpg")
def published_strip(vid: str):
    f = published.strip_path(vid)
    if not re.fullmatch(r"[0-9a-f]{12}", vid) or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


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
    # the scripts carry a version, so the browser never mixes an old app.js with a new server
    version = str(int(max(f.stat().st_mtime for f in STATIC.iterdir())))
    html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__V__", version)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
