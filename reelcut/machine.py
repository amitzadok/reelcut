"""What reelcut keeps on this computer outside the projects: the Claude key the creator pasted, the ffmpeg the
installer brought, and where the reels go.

The installer (install.sh) puts everything in one folder, the app folder: `bin/` with ffmpeg and ffprobe, a
fonts.conf for that ffmpeg, a marker that says reelcut was installed that way, and later the key. A copy of reelcut
that runs from a checkout (a developer's) has no marker and keeps working as before: ffmpeg from PATH, projects in
./projects, the key from the environment or from `ant auth login`.

The key: the creator pastes it once in the app. It is kept in a file only they can read, and goes nowhere but to
Claude. A key in ANTHROPIC_API_KEY wins over it (the tests and the browser test rely on that: they point reelcut at a
stand-in for Claude), and a sign-in with `ant auth login` is used when neither is there.
"""
from __future__ import annotations

import os
import platform
import stat
import threading
import time
from pathlib import Path
from typing import List, Optional, Tuple

import anthropic

MARKER = "installed"          # written by install.sh: reelcut came from the installer, not from a checkout
KEY_FILE = "claude-key"
FONTS_CONF = "fonts.conf"


def app_dir() -> Path:
    """The app folder. REELCUT_APP moves it (the tests, and a second install side by side)."""
    if os.environ.get("REELCUT_APP"):
        return Path(os.environ["REELCUT_APP"]).expanduser()
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "reelcut"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "reelcut"


def installed() -> bool:
    return (app_dir() / MARKER).exists()


def default_home() -> Path:
    """Where the reels go when nothing says otherwise. An installed reelcut keeps them in Movies (not Documents, which
    iCloud may sync and empty from the disk); a checkout keeps them in ./projects, as it always did."""
    if installed():
        return Path.home() / "Movies" / "reelcut"
    return Path("projects")


def prepare_env() -> None:
    """Before anything runs: the installer's ffmpeg first on PATH, its fonts, and the place of the reels. Nothing the
    environment already says is overridden."""
    d = app_dir()
    b = d / "bin"
    if (b / "ffmpeg").exists():
        path = os.environ.get("PATH", "")
        if str(b) not in path.split(os.pathsep):
            os.environ["PATH"] = str(b) + (os.pathsep + path if path else "")
        # a static ffmpeg looks for its fonts in a place that does not exist on a Mac: without this file the
        # captions and the texts render with no font at all
        if (d / FONTS_CONF).exists():
            os.environ.setdefault("FONTCONFIG_FILE", str(d / FONTS_CONF))
    if installed():
        os.environ.setdefault("REELCUT_HOME", str(default_home()))
        # the speech model in the app folder too, so that removing the folder removes all of reelcut
        os.environ.setdefault("HF_HOME", str(d / "models"))


# ------------------------------------------------------------------------------------------------ is this computer ready

# what reelcut asks of ffmpeg, and why (the words `reelcut setup` prints when one is missing)
FILTERS = {"ass": "כתוביות וטקסטים", "zscale": "צילומי HDR מהטלפון", "afftdn": "ניקוי רעשים מהקול",
           "loudnorm": "עוצמת קול אחידה לאינסטגרם", "fillborders": "רקע מטושטש לצילום רחב",
           "convolution": "רקע מטושטש לצילום רחב"}
ENCODERS = {"libx264": "קידוד הווידאו", "aac": "קידוד הקול"}


def checks() -> List[Tuple[str, bool, str]]:
    """(what, works, why it matters or what was found), for `reelcut setup` and the installer."""
    import shutil
    import subprocess
    import tempfile

    out = []
    for tool in ("ffmpeg", "ffprobe"):
        where = shutil.which(tool)
        out.append((tool, bool(where), where or "לא נמצא"))
    if not all(ok for _, ok, _ in out):
        return out

    def names(flag: str) -> set:
        text = subprocess.run(["ffmpeg", "-hide_banner", flag], capture_output=True, text=True).stdout
        return {ln.split()[1] for ln in text.splitlines() if len(ln.split()) > 1}

    have = names("-filters")
    out += [(f"ffmpeg: {k}", k in have, why) for k, why in FILTERS.items()]
    have = names("-encoders")
    out += [(f"ffmpeg: {k}", k in have, why) for k, why in ENCODERS.items()]
    if "ass" in names("-filters"):
        out.append(("גופנים", _draws_hebrew(tempfile.gettempdir()), "כתוביות בעברית"))
    return out


def _draws_hebrew(tmp: str) -> bool:
    """Do subtitles come out with letters? A static ffmpeg that finds no fonts renders nothing, without an error."""
    import subprocess
    import tempfile

    import cv2

    with tempfile.TemporaryDirectory(dir=tmp) as d:
        ass, png = Path(d) / "t.ass", Path(d) / "t.png"
        ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 180\n\n[V4+ Styles]\n"
                       "Format: Name, Fontname, Fontsize, PrimaryColour, Alignment\nStyle: D,Arial,60,&H00FFFFFF,5\n\n"
                       "[Events]\nFormat: Layer, Start, End, Style, Text\nDialogue: 0,0:00:00.00,0:00:01.00,D,שלום\n",
                       encoding="utf-8")
        r = subprocess.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=0.2",
                            "-vf", "ass=t.ass", "-frames:v", "1", "t.png"], cwd=d, capture_output=True, text=True)
        img = cv2.imread(str(png), cv2.IMREAD_GRAYSCALE) if r.returncode == 0 else None
        return img is not None and int((img > 128).sum()) > 200


MODEL_FILES = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*")   # faster-whisper's


def download_speech_model(name: str, patterns=MODEL_FILES) -> str:
    """The speech model, file by file with a bar in megabytes (faster-whisper hides it): 1.6 GB, the first time only.
    Into the same cache faster-whisper reads, so the first transcription finds it there."""
    import fnmatch

    import huggingface_hub
    from huggingface_hub.utils import logging as hf_logging

    hf_logging.set_verbosity_error()   # its notes are for developers
    files = [f for f in huggingface_hub.list_repo_files(name) if any(fnmatch.fnmatch(f, p) for p in patterns)]
    path = ""
    for f in sorted(files, key=lambda f: f == "model.bin"):   # the big one last, after the quick ones
        path = huggingface_hub.hf_hub_download(name, f)
    return str(Path(path).parent)


# ------------------------------------------------------------------------------------------------ the Claude key

def _key_path() -> Path:
    return app_dir() / KEY_FILE


def saved_key() -> Optional[str]:
    try:
        k = _key_path().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return k or None


def save_key(key: str) -> None:
    """Only the creator can read the file (0600, in a folder only they can open). Written next to it and renamed, so
    a crash never leaves half a key."""
    d = app_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        d.chmod(stat.S_IRWXU)
    except OSError:
        pass
    tmp = d / (KEY_FILE + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key.strip() + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, _key_path())
    forget_status()


def forget_key() -> None:
    try:
        _key_path().unlink()
    except FileNotFoundError:
        pass
    forget_status()


def masked(key: Optional[str]) -> str:
    """Enough of a key to recognise it in the Console, never enough to use it."""
    if not key:
        return ""
    return key[:10] + "…" + key[-4:] if len(key) > 18 else "…" + key[-4:]


def clean_key(raw: str) -> str:
    """What a paste brings with it: spaces, a line break, quotes, `ANTHROPIC_API_KEY=` in front."""
    k = (raw or "").strip().strip("\"'").strip()
    if "=" in k and k.split("=", 1)[0].strip().upper().endswith("API_KEY"):
        k = k.split("=", 1)[1].strip().strip("\"'").strip()
    return "".join(k.split())


def _env_credential() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def client(**kw) -> anthropic.Anthropic:
    """The client every call to Claude goes through: a key in the environment, else the one pasted in the app, else
    the sign-in of `ant auth login` (the SDK finds it by itself)."""
    if not _env_credential():
        k = saved_key()
        if k:
            return anthropic.Anthropic(api_key=k, **kw)
    return anthropic.Anthropic(**kw)


def source() -> Optional[str]:
    """Where the credential comes from: "env", "saved", "signin" or None (nothing: Claude cannot be reached)."""
    if _env_credential():
        return "env"
    if saved_key():
        return "saved"
    try:
        c = anthropic.Anthropic()
    except Exception:
        return None
    if getattr(c, "api_key", None) or getattr(c, "auth_token", None) or getattr(c, "credentials", None) is not None:
        return "signin"
    return None


# ------------------------------------------------------------------------------------------------ checking a key

NO_CREDENTIAL = "no_credential"

# what the creator reads when Claude cannot be used, by what went wrong (the same words in the check and in a job)
MESSAGES = {
    NO_CREDENTIAL: "עוד אין חיבור ל-Claude. בעמוד הראשי, ב״חיבור ל-Claude״, מדביקים מפתח ולוחצים ״בדיקה ושמירה״.",
    "bad_key": "המפתח לא עובד: Claude לא מכיר אותו. אולי חסר בו חלק בהעתקה, או שהוא בוטל ב-Console. "
               "צרו מפתח חדש ב-Console (בעמוד API keys) והדביקו אותו ב״חיבור ל-Claude״ בעמוד הראשי.",
    "no_credit": "נגמר הקרדיט בחשבון ה-Claude. טוענים עוד ב-Console, בעמוד Billing (״Buy credits״), ואז מנסים שוב.",
    "spend_limit": "הגעתם לתקרת ההוצאה החודשית של החשבון. מעלים אותה ב-Console, בעמוד Spend limits, "
                   "או מחכים לתחילת החודש הבא.",
    "forbidden": "למפתח הזה אין הרשאה להשתמש ב-Claude. בדקו ב-Console שהמפתח שייך לחשבון הנכון ושלא הוגבל.",
    "limit": "יותר מדי בקשות ל-Claude בבת אחת. מחכים דקה ומנסים שוב.",
    "busy": "Claude עמוס כרגע. נסו שוב בעוד דקה.",
    "offline": "אין חיבור לאינטרנט, או שאין גישה ל-Claude. בדקו את החיבור ונסו שוב.",
}


def problem(e: BaseException) -> Optional[Tuple[str, str]]:
    """(kind, Hebrew message) for a failure to reach Claude, None for any other error."""
    if isinstance(e, TypeError) and "authentication method" in str(e):
        return NO_CREDENTIAL, MESSAGES[NO_CREDENTIAL]
    if isinstance(e, anthropic.AuthenticationError):
        return "bad_key", MESSAGES["bad_key"]
    if isinstance(e, anthropic.PermissionDeniedError):
        return "forbidden", MESSAGES["forbidden"]
    if isinstance(e, anthropic.APIStatusError):
        text = f"{getattr(e, 'message', '') or e} {getattr(e, 'body', '') or ''}".lower()
        # the self-set monthly limit answers 400 ("You have reached your specified API usage limits"), the account's
        # own cap 429 (enforced_spend_limit_reached): both wait for the creator, not for a minute
        if "usage limits" in text or "spend_limit" in text or "spend limit" in text:
            return "spend_limit", MESSAGES["spend_limit"]
        if "credit balance" in text or "billing" in text:
            return "no_credit", MESSAGES["no_credit"]
        if isinstance(e, anthropic.RateLimitError):
            return "limit", MESSAGES["limit"]
        if e.status_code in (500, 502, 503, 504, 529) or "overloaded" in text:
            return "busy", MESSAGES["busy"]
        return None
    if isinstance(e, anthropic.APIConnectionError):
        return "offline", MESSAGES["offline"]
    return None


def check(key: Optional[str] = None) -> Tuple[bool, str, str]:
    """(works, kind, message): does this key, or the credential reelcut would use, reach Claude? Listing the models
    costs nothing; a key with no credit passes it, so the creator hears about the credit when a reel is made."""
    try:
        c = anthropic.Anthropic(api_key=key, max_retries=1, timeout=20) if key else client(max_retries=1, timeout=20)
        c.models.list(limit=1)
    except Exception as e:  # noqa: BLE001 - every failure is told to the creator
        p = problem(e)
        if p:
            return False, p[0], p[1]
        return False, "other", f"הבדיקה נכשלה: {e}"
    return True, "ok", ""


_status_lock = threading.Lock()
_status: dict = {}
STATUS_FOR = 600   # seconds a good check is trusted: the home page asks every time it opens


def status(fresh: bool = False) -> dict:
    """For the home page: is Claude connected, through what, and the key masked. A failed check is not cached, so a
    key fixed in the Console shows at once."""
    src = source()
    out = {"source": src, "key": masked(saved_key()) if src == "saved" else "", "installed": installed()}
    if src is None:
        return {**out, "ok": False, "kind": NO_CREDENTIAL, "message": MESSAGES[NO_CREDENTIAL]}
    with _status_lock:
        hit = _status.get(src)
        if hit and not fresh and time.time() - hit["at"] < STATUS_FOR:
            return {**out, **hit["result"]}
    ok, kind, msg = check()
    result = {"ok": ok, "kind": kind, "message": msg}
    with _status_lock:
        if ok:
            _status[src] = {"at": time.time(), "result": result}
        else:
            _status.pop(src, None)
    return {**out, **result}


def forget_status() -> None:
    with _status_lock:
        _status.clear()


# ------------------------------------------------------------------------------------------------ is there a newer one

REPO = "amitzadok/reelcut"
VERSION_FILE = "version"          # the commit install.sh installed, written by it
UPDATE_FILE = "update-check.json"
UPDATE_EVERY = 24 * 3600          # GitHub is asked at most once a day
_update_lock = threading.Lock()


def installed_commit() -> Optional[str]:
    try:
        v = (app_dir() / VERSION_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return v or None


def _latest_commit() -> Optional[str]:
    import urllib.request

    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/commits/main",
                                 headers={"Accept": "application/vnd.github.sha", "User-Agent": "reelcut"})
    with urllib.request.urlopen(req, timeout=10) as r:
        sha = r.read().decode().strip()
    return sha if len(sha) == 40 and all(ch in "0123456789abcdef" for ch in sha) else None


def update_available() -> Optional[bool]:
    """Only an installed reelcut asks (a checkout is updated with git). None: not known (not installed, offline, the
    repository not public yet). The answer of the last day is kept, and a new question runs in the background, so the
    page never waits for GitHub."""
    import json

    mine = installed_commit()
    if not installed() or not mine:
        return None
    f = app_dir() / UPDATE_FILE
    try:
        last = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    def keep(sha: Optional[str]) -> None:   # whole or not at all: the page may read it at the same moment
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"at": time.time(), "sha": sha}), encoding="utf-8")
        os.replace(tmp, f)

    if time.time() - float(last.get("at", 0)) > UPDATE_EVERY and _update_lock.acquire(blocking=False):
        def ask():
            try:
                keep(_latest_commit())
            except Exception:  # noqa: BLE001 - no internet, rate limit, a private repository: try again tomorrow
                try:
                    keep(last.get("sha"))
                except OSError:
                    pass
            finally:
                _update_lock.release()
        threading.Thread(target=ask, daemon=True).start()
    sha = last.get("sha")
    return None if not sha else sha != mine
