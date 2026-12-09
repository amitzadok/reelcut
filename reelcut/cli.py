"""reelcut command line.

  reelcut make my-reel clip1.mp4 clip2.mov --brief "..."   # everything in one go
  reelcut revise my-reel "make the opening faster"         # change by chat, re-render
  reelcut show my-reel                                     # see the plan
  reelcut render my-reel                                   # re-render after editing plan.json by hand
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional

import anthropic
import typer
from rich.console import Console
from rich.table import Table

from . import machine, media
from .plan import MUSIC_VOLUME, EditPlan

app = typer.Typer(add_completion=False, help="AI editor: raw footage + your idea -> Instagram Reel.")
console = Console()


@app.callback()
def _start() -> None:
    """AI editor: raw footage + your idea -> Instagram Reel."""
    machine.prepare_env()   # an installed reelcut: its own ffmpeg and fonts, and the reels in Movies


def _home() -> Path:
    return Path(os.environ.get("REELCUT_HOME") or machine.default_home())


def _proj(name: str) -> Path:
    from .project import valid_name

    os.environ["REELCUT_HOME"] = str(_home().resolve())
    p = _home() / name
    if not valid_name(name) or not (p / "project.json").exists():
        console.print(f"[red]No project '{name}' in {_home().resolve()}[/red]")
        raise typer.Exit(1)
    return p


def _load(p: Path) -> dict:
    return json.loads((p / "project.json").read_text(encoding="utf-8"))


def _index(p: Path) -> dict:
    f = p / "index.json"
    if not f.exists():
        console.print("[red]Footage not analyzed yet. Run `reelcut analyze` first.[/red]")
        raise typer.Exit(1)
    return json.loads(f.read_text(encoding="utf-8"))


def _plan(p: Path) -> EditPlan:
    f = p / "plan.json"
    if not f.exists():
        console.print(f"[red]No edit plan yet. Run `reelcut plan {p.name}` first.[/red]")
        raise typer.Exit(1)
    return EditPlan.load(f)


def _store_plan(p: Path, plan: EditPlan, label: str = "") -> Path:
    from .project import Project

    vid = Project(p.name).store_plan(plan, label)
    return p / "plans" / f"{vid}.json"


def _log(msg: str) -> None:
    console.print(f"[dim]• {msg}[/dim]")


def _api_guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (anthropic.APIError, TypeError) as e:
        p = machine.problem(e)   # the same words the app shows: no key, a wrong one, no credit, a limit, no internet
        if p:
            console.print(f"[red]Claude: {p[1]}[/red]")
        elif isinstance(e, anthropic.APIStatusError):
            console.print(f"[red]Claude API error {e.status_code}: {e.message}[/red]")
        else:
            raise
    except RuntimeError as e:
        console.print(f"[red]{e}[/red]")
    raise typer.Exit(1)


@app.command()
def new(
    name: str,
    clips: List[Path] = typer.Argument(..., exists=True, dir_okay=False, help="Raw footage files"),
    brief: Optional[str] = typer.Option(None, "--brief", "-b", help="The idea behind the video"),
    brief_file: Optional[Path] = typer.Option(None, "--brief-file", exists=True, help="Read the brief from a text file"),
    length: Optional[float] = typer.Option(None, "--length", "-l", help="Target length in seconds"),
    lang: str = typer.Option("he", "--lang", help="Spoken language (he, en, ...)"),
    video_type: Optional[str] = typer.Option(None, "--type", "-t", help="The kind of reel: one of your video types, "
                                             "by key or name (review, tips, story, unboxing, ...)"),
):
    """Create a project from raw clips and a brief."""
    media.require_ffmpeg()
    text = brief_file.read_text(encoding="utf-8") if brief_file else brief
    if not text:
        console.print("[red]Give a brief with --brief or --brief-file.[/red]")
        raise typer.Exit(1)
    from . import templates
    from .project import Project, valid_name

    os.environ["REELCUT_HOME"] = str(_home().resolve())
    vtype = templates.find(video_type) if video_type else None
    if video_type and vtype is None:
        names = ", ".join(f"{t['key']} ({t['name']})" for t in templates.all_templates())
        console.print(f"[red]No video type '{video_type}'. Yours: {names}.[/red]")
        raise typer.Exit(1)

    if not valid_name(name):
        console.print("[red]Project names may use letters, digits, '-' and '_' only (no spaces or dots).[/red]")
        raise typer.Exit(1)
    if Project(name).exists:
        console.print(f"[red]A project named '{name}' already exists.[/red]")
        raise typer.Exit(1)
    proj = Project.create(name, [c.resolve() for c in clips], text, lang, length, video_type=vtype)
    p = proj.dir
    for cid, c in proj.meta()["clips"].items():
        console.print(f"  {cid}: {Path(c.get('photo') or c['path']).name}  {c['duration']:.1f}s  {c['display_w']}x{c['display_h']}"
                      f"{'' if c['has_audio'] else '  (no audio)'}")
    console.print(f"[green]Project ready:[/green] {p}")


@app.command()
def analyze(
    name: str,
    whisper_model: Optional[str] = typer.Option(None, help="faster-whisper model name or path (default: ivrit.ai for Hebrew)"),
):
    """Transcribe and index the footage (runs locally)."""
    from .analyze import analyze_project

    p = _proj(name)
    d = _load(p)
    analyze_project(p, d["clips"], d["language"], whisper_model, log=_log)
    console.print("[green]Footage indexed.[/green]")


@app.command()
def add(
    name: str,
    clips: List[Path] = typer.Argument(..., exists=True, dir_okay=False, help="Videos and photos to add to the footage"),
    whisper_model: Optional[str] = typer.Option(None, help="faster-whisper model name or path (default: ivrit.ai for Hebrew)"),
):
    """Add raw footage (videos, photos) to a project that already exists."""
    media.require_ffmpeg()
    from .project import Project

    _proj(name)
    os.environ["REELCUT_HOME"] = str(_home().resolve())
    proj = Project(name)
    new = proj.add_clips([c.resolve() for c in clips], whisper_model, _log)
    meta = proj.meta()["clips"]
    for cid in new:
        c = meta[cid]
        console.print(f"  {cid}: {Path(c.get('photo') or c['path']).name}  {c['duration']:.1f}s  {c['display_w']}x{c['display_h']}"
                      f"{'' if c['has_audio'] else '  (no audio)'}")
    console.print("[green]Added to the footage.[/green]" + ("" if proj.analyzed else " Run `reelcut analyze` to index it."))


@app.command()
def plan(name: str):
    """Ask Claude for an edit plan."""
    from .director import make_plan

    p = _proj(name)
    d = _load(p)
    console.print("Claude is watching the footage and planning the edit…")
    from . import profile as style_profile
    from .project import LABEL_FIRST, Project

    rev = _api_guard(make_plan, _index(p), d["brief"], d.get("target_len"), style_profile.prompt_text(),
                     template=d.get("video_type"))
    result = rev.plan
    v = _store_plan(p, result, LABEL_FIRST)
    Project(name).add_chat("assistant", rev.reply, version=v.stem)
    console.print(f"\n[bold]Claude:[/bold] {rev.reply}")
    console.print(f"[green]Plan saved[/green] ({v.name}).")
    _print_plan(result)


@app.command()
def render(
    name: str,
    music: Optional[Path] = typer.Option(None, "--music", "-m", exists=True, help="Background music file"),
    font: Optional[str] = typer.Option(None, help="Font for subtitles and text (must support Hebrew)"),
    out: Optional[Path] = typer.Option(None, "--out", "-o"),
    music_volume: Optional[float] = typer.Option(None, "--music-volume", min=0, max=1, help="Music level, 0-1 (default 0.35)"),
):
    """Render plan.json to an Instagram-ready MP4."""
    from .captions import clean_style
    from .director import sanitize
    from .render import render as do_render

    p = _proj(name)
    d = _load(p)
    pl = sanitize(_plan(p), _index(p), snap=False)
    target = out or (p / f"{name}.mp4")
    style = clean_style(d.get("style"), font or d.get("font") or "Arial")  # the look saved in the web editor
    if font:
        style["font"] = font
    if music_volume is None:
        music_volume = d.get("music_volume", MUSIC_VOLUME)
    do_render(pl, _index(p), p, target, music=music, font=style["font"], log=_log, style=style, targets=d.get("targets"),
              music_volume=music_volume)
    console.print(f"[green]Done:[/green] {target}  ({pl.duration():.1f}s)")
    console.print(f"  cover: {target.with_name(target.stem + '_cover.jpg')}")
    console.print(f"  post text: {target.with_name(target.stem + '_post.txt')}")


@app.command()
def revise(
    name: str,
    instruction: str = typer.Argument(..., help='What to change, e.g. "תקצר את הפתיחה"'),
    no_render: bool = typer.Option(False, "--no-render", help="Only update the plan"),
    music: Optional[Path] = typer.Option(None, "--music", "-m", exists=True),
    font: Optional[str] = typer.Option(None),
):
    """Change the edit in plain words, then re-render."""
    from .director import revise_plan

    p = _proj(name)
    d = _load(p)
    current = _plan(p)
    console.print("Claude is revising the edit…")
    from . import profile as style_profile
    from .project import Project

    proj = Project(name)
    history = proj.chat()
    index = _index(p)
    proj.add_chat("user", instruction)
    rev = _api_guard(revise_plan, index, d["brief"], current, instruction, d.get("target_len"),
                     history, style_profile.prompt_text(), template=d.get("video_type"))
    console.print(f"\n[bold]Claude:[/bold] {rev.reply}")
    if not rev.changed:
        proj.add_chat("assistant", rev.reply, changed=False)
        return
    result = rev.plan
    v = _store_plan(p, result, instruction)
    proj.add_chat("assistant", rev.reply, version=v.stem, changed=True)
    console.print(f"[green]Plan updated[/green] ({v.name}).")
    _print_plan(result)
    if not no_render:
        render(name, music=music, font=font, out=None, music_volume=None)


@app.command()
def undo(name: str):
    """Go back to the previous plan version."""
    from .project import Project

    _proj(name)
    vid = Project(name).undo()
    if vid is None:
        console.print("Nothing to undo.")
        raise typer.Exit(1)
    console.print(f"Back to {vid}. Run `reelcut render {name}` to re-render.")


@app.command()
def setup(skip_model: bool = typer.Option(False, "--skip-model", help="Leave the speech model for its first use")):
    """Check that this computer is ready for reelcut, and download the speech model (the installer runs this)."""
    from .transcribe import DEFAULT_MODELS

    bad = 0
    for what, ok, why in machine.checks():
        console.print(f"  {'[green]✓[/green]' if ok else '[red]✗[/red]'} {what}  [dim]{why}[/dim]")
        bad += not ok
    if bad:
        console.print("[red]חסר משהו ש-reelcut צריך (מסומן ב-✗). הריצו שוב את שורת ההתקנה מהמדריך.[/red]")
        raise typer.Exit(1)
    if not skip_model:
        console.print("  מוריד את מודל התמלול (בערך 1.6 GB, רק בפעם הראשונה)…")
        try:
            machine.download_speech_model(DEFAULT_MODELS["he"])
        except Exception as e:  # noqa: BLE001 - the model also comes down by itself the first time it is used
            console.print(f"[yellow]  מודל התמלול לא ירד עכשיו ({e.__class__.__name__}). "
                          "הוא יירד לבד בפעם הראשונה שמתמללים, או בהרצה הבאה של שורת ההתקנה.[/yellow]")
        else:
            console.print("  [green]✓[/green] מודל התמלול")
    console.print("[green]הכול מוכן.[/green]")


@app.command()
def web(
    port: int = typer.Option(8765, help="Port for the local web app"),
    no_browser: bool = typer.Option(False, "--no-browser", help="Don't open the browser"),
):
    """Open the web editor (runs only on this computer)."""
    import threading
    import webbrowser

    import uvicorn

    url = f"http://127.0.0.1:{port}"
    running = _running_at(port)
    if running:
        # the app in the Dock was opened again while reelcut runs: show it, don't start a second one
        console.print(f"reelcut כבר פועל: {url}")
        if not no_browser:
            webbrowser.open(url)
        return
    if running is None:
        console.print(f"[red]הפורט {port} תפוס על ידי תוכנה אחרת. סגרו אותה, או הריצו `reelcut web --port 8766`.[/red]")
        raise typer.Exit(1)
    try:
        media.require_ffmpeg()
    except media.FFmpegError:
        console.print("[red]חסר ffmpeg, ובלעדיו reelcut לא יכול לעבוד עם וידאו. "
                      "הריצו שוב את שורת ההתקנה מהמדריך (GUIDE.md), והיא תביא אותו.[/red]")
        raise typer.Exit(1)
    _home().mkdir(parents=True, exist_ok=True)
    os.environ["REELCUT_HOME"] = str(_home().resolve())
    console.print(f"reelcut is running at [bold]{url}[/bold]  (projects: {_home().resolve()})  Ctrl+C to stop")
    if not no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run("reelcut.web.server:app", host="127.0.0.1", port=port, log_level="warning")


def _running_at(port: int) -> Optional[bool]:
    """False: the port is free. True: reelcut answers there. None: something else holds it."""
    import socket
    import urllib.request

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        if sock.connect_ex(("127.0.0.1", port)) != 0:
            return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/about", timeout=2) as r:
            return json.loads(r.read().decode()).get("app") == "reelcut"
    except Exception:
        return None


@app.command()
def show(name: str):
    """Print the current edit plan."""
    _print_plan(_plan(_proj(name)))


@app.command()
def export(name: str):
    """Bundle the edit for another editor: timeline XML (Premiere/DaVinci), finished shots (CapCut), subtitles."""
    from .captions import clean_style
    from .director import sanitize
    from .export import export_bundle

    p = _proj(name)
    d = _load(p)
    pl = sanitize(_plan(p), _index(p), snap=False)
    out = export_bundle(pl, _index(p), p, p / f"{name}_export.zip", name, _log,
                        clean_style(d.get("style"), d.get("font") or "Arial"), d.get("targets"))
    console.print(f"[green]Export ready:[/green] {out}")


@app.command()
def capcut(name: str):
    """The files for CapCut: the rough cut (only the cuts, framed, normal colour, Instagram loudness) and its .srt."""
    from . import capcut as cc
    from .director import sanitize
    from .project import Project

    p = _proj(name)
    d = _load(p)
    idx = _index(p)
    pl = sanitize(_plan(p), idx, snap=False)
    key = cc.rough_key(pl, idx, d)
    proj = Project(name)
    done = d.get("capcut") or {}
    if done.get("key") == key and done.get("video") and (p / done["video"]).is_file():
        console.print(f"[green]Up to date:[/green] {p / done['video']}")
        if done.get("srt"):
            console.print(f"[green]Subtitles:[/green] {p / done['srt']}")
        return
    res = cc.make(pl, idx, p, d.get("title") or name, _log, d.get("targets"))
    base = p.resolve()
    with proj.edit_meta() as m:
        m["capcut"] = {"video": res["video"].relative_to(base).as_posix(),
                       "srt": res["srt"].relative_to(base).as_posix() if res["srt"] else None, "key": key}
    console.print(f"[green]Rough cut for CapCut:[/green] {res['video']}")
    console.print(f"[green]Subtitles:[/green] {res['srt']} ({res['lines']} lines)" if res["srt"] else "[yellow]No speech, so no subtitles.[/yellow]")


@app.command()
def make(
    name: str,
    clips: List[Path] = typer.Argument(..., exists=True, dir_okay=False),
    brief: Optional[str] = typer.Option(None, "--brief", "-b"),
    brief_file: Optional[Path] = typer.Option(None, "--brief-file", exists=True),
    length: Optional[float] = typer.Option(None, "--length", "-l"),
    lang: str = typer.Option("he", "--lang"),
    music: Optional[Path] = typer.Option(None, "--music", "-m", exists=True),
    font: Optional[str] = typer.Option(None),
    whisper_model: Optional[str] = typer.Option(None),
    video_type: Optional[str] = typer.Option(None, "--type", "-t", help="The kind of reel: one of your video types, by key or name"),
):
    """All in one: new + analyze + plan + render."""
    new(name, clips, brief, brief_file, length, lang, video_type)
    analyze(name, whisper_model)
    plan(name)
    render(name, music=music, font=font, out=None, music_volume=None)


def _print_plan(pl: EditPlan) -> None:
    console.print(f"\n[bold]{pl.title}[/bold]  —  {pl.duration():.1f}s")
    console.print(pl.concept)
    t = Table(show_lines=False)
    for col in ("#", "clip", "in", "out", "role", "frame", "audio", "fx", "why"):
        t.add_column(col)
    for i, s in enumerate(pl.segments, 1):
        fx = [x for x in (
            f"{s.speed:g}x" if s.speed != 1 else "", f"zoom {s.zoom} {s.zoom_amount:g}x" if s.zoom != "none" else "",
            s.look if s.look != "none" else "",
            f"→ {s.transition}" if s.transition != "cut" and i < len(pl.segments) else "",
        ) if x]
        t.add_row(str(i), s.clip_id, f"{s.start:.2f}", f"{s.end:.2f}", s.role + (f" · {s.part}" if s.part else ""), s.reframe,
                  "✓" if s.keep_audio else "", ", ".join(fx), s.reason)
    console.print(t)
    for o in pl.overlays:
        console.print(f"  text {o.start:.1f}-{o.end:.1f}s ({o.style}, {o.position}): {o.text}")
    for x in pl.layers:
        what = x.image if x.kind == "image" else f"{x.clip_id} {x.start:.2f}-{x.end:.2f}"
        where = "over the whole frame" if x.size >= 0.999 else f"window {x.size:.0%} at {x.x:.2f},{x.y:.2f}"
        console.print(f"  layer {x.at:.1f}-{x.at + x.out_duration():.1f}s: {what}, {where}{', with its sound' if x.keep_audio else ''}")
    if pl.music_mood:
        console.print(f"  music: {pl.music_mood}")
    if pl.notes:
        console.print(f"[yellow]notes:[/yellow] {pl.notes}")


if __name__ == "__main__":
    app()
