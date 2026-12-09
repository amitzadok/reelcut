"""The things reelcut keeps on this computer (machine.py): the creator's Claude key, the installer's ffmpeg, and the
words the creator reads when Claude cannot be used. No test reaches Claude: the key check is replaced where needed."""
import json
import os
import stat
from pathlib import Path

import anthropic
import pytest
from fastapi.testclient import TestClient

from reelcut import machine

try:  # the SDK's own HTTP library, whatever its name in the installed version
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx

KEY = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789-XYZW"


def status_error(cls, code: int, message: str, body=None):
    req = httpx.Request("GET", "https://api.anthropic.com/v1/models")
    return cls(message, response=httpx.Response(code, request=req), body=body if body is not None else {"error": {"message": message}})


@pytest.fixture
def no_env_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)


# ------------------------------------------------------------------------------------------------ the key on disk

def test_the_key_is_kept_where_only_the_creator_can_read_it():
    machine.save_key(KEY)
    f = machine.app_dir() / machine.KEY_FILE
    assert machine.saved_key() == KEY
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert stat.S_IMODE(machine.app_dir().stat().st_mode) == 0o700
    assert not list(machine.app_dir().glob("*.tmp"))
    machine.forget_key()
    assert machine.saved_key() is None and not f.exists()
    machine.forget_key()   # forgetting twice is fine


def test_a_pasted_key_is_cleaned_of_what_the_paste_brought():
    assert machine.clean_key(f"  {KEY}\n") == KEY
    assert machine.clean_key(f'"{KEY}"') == KEY
    assert machine.clean_key(f"export ANTHROPIC_API_KEY='{KEY}'") == KEY
    assert machine.clean_key(f"{KEY[:20]}\n{KEY[20:]}") == KEY   # broken across two lines in a mail
    assert machine.clean_key("") == ""


def test_the_page_sees_the_key_masked():
    m = machine.masked(KEY)
    assert m.startswith("sk-ant-api") and m.endswith("XYZW")
    assert KEY[12:-6] not in m and len(m) < 20
    assert machine.masked(None) == ""


def test_a_key_in_the_environment_wins_then_the_pasted_one(monkeypatch, no_env_key):
    machine.save_key(KEY)
    assert machine.source() == "saved"
    assert machine.client().api_key == KEY
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    assert machine.source() == "env"
    assert machine.client().api_key == "sk-ant-from-env"   # the tests and the browser test point at a stand-in this way


# ------------------------------------------------------------------------------------------------ what the creator reads

@pytest.mark.parametrize("make,kind", [
    (lambda: TypeError('"Could not resolve authentication method. Expected one of api_key, auth_token"'), "no_credential"),
    (lambda: status_error(anthropic.AuthenticationError, 401, "invalid x-api-key"), "bad_key"),
    (lambda: status_error(anthropic.PermissionDeniedError, 403, "not allowed"), "forbidden"),
    (lambda: status_error(anthropic.BadRequestError, 400, "Your credit balance is too low to access the Anthropic API. "
                                                          "Please go to Plans & Billing to upgrade or purchase credits."), "no_credit"),
    (lambda: status_error(anthropic.BadRequestError, 400, "You have reached your specified API usage limits."), "spend_limit"),
    (lambda: status_error(anthropic.RateLimitError, 429, "limit", {"error": {"type": "rate_limit_error",
                                                                              "code": "enforced_spend_limit_reached"}}), "spend_limit"),
    (lambda: status_error(anthropic.RateLimitError, 429, "Number of request tokens has exceeded your per-minute rate limit"), "limit"),
    (lambda: status_error(anthropic.InternalServerError, 529, "Overloaded"), "busy"),
    (lambda: anthropic.APIConnectionError(request=httpx.Request("GET", "https://api.anthropic.com")), "offline"),
])
def test_every_way_claude_cannot_be_used_has_words_and_a_way_out(make, kind):
    got = machine.problem(make())
    assert got and got[0] == kind
    assert got[1] == machine.MESSAGES[kind] and any("֐" <= ch <= "׿" for ch in got[1])


def test_other_errors_are_not_mistaken_for_claude():
    assert machine.problem(ValueError("x")) is None
    assert machine.problem(TypeError("unsupported operand")) is None
    assert machine.problem(status_error(anthropic.BadRequestError, 400, "max_tokens is too large")) is None


def test_a_job_that_fails_on_claude_says_so_in_hebrew():
    from reelcut.web import server

    msg = server.friendly_error(status_error(anthropic.BadRequestError, 400, "Your credit balance is too low"))
    assert msg == machine.MESSAGES["no_credit"] and "Billing" in msg


def test_the_check_lists_the_models_and_names_what_went_wrong(monkeypatch):
    seen = {}

    class Models:
        def list(self, limit):
            raise status_error(anthropic.AuthenticationError, 401, "invalid x-api-key")

    class Client:
        def __init__(self, api_key=None, **kw):
            seen["key"] = api_key
            self.models = Models()

    monkeypatch.setattr(machine.anthropic, "Anthropic", Client)
    ok, kind, msg = machine.check(KEY)
    assert (ok, kind, seen["key"]) == (False, "bad_key", KEY)
    Models.list = lambda self, limit: None
    assert machine.check(KEY) == (True, "ok", "")


# ------------------------------------------------------------------------------------------------ the page

@pytest.fixture
def app(home, no_env_key, monkeypatch):
    from reelcut.web import server

    checked = []

    def check(key=None):
        checked.append(key)
        key = key or machine.saved_key()   # with no key, the check is of the credential reelcut would use
        if key and "bad" in key:
            return False, "bad_key", machine.MESSAGES["bad_key"]
        if key and "empty" in key:
            return False, "no_credit", machine.MESSAGES["no_credit"]
        return True, "ok", ""

    monkeypatch.setattr(machine, "check", check)
    monkeypatch.setattr(machine, "source", lambda: "saved" if machine.saved_key() else None)   # no `ant auth login` here
    machine.forget_status()
    c = TestClient(server.app, base_url="http://127.0.0.1:8765")
    c.checked = checked
    return c


def test_without_a_key_the_page_is_told_to_ask_for_one(app):
    st = app.get("/api/claude").json()
    assert (st["ok"], st["kind"], st["source"], st["key"]) == (False, "no_credential", None, "")
    assert app.checked == []   # nothing to check: no call to Claude


def test_a_pasted_key_is_checked_kept_and_never_sent_back(app):
    st = app.post("/api/claude/key", json={"key": f"  {KEY}\n"}).json()
    assert st["ok"] and st["source"] == "saved" and st["key"] == machine.masked(KEY)
    assert KEY not in json.dumps(st)
    assert app.checked[0] == KEY and machine.saved_key() == KEY
    assert app.get("/api/claude").json()["ok"]
    st = app.delete("/api/claude/key").json()
    assert st["kind"] == "no_credential" and machine.saved_key() is None


@pytest.mark.parametrize("key,words", [
    ("", "הדביקו"),
    ("hello there", "sk-ant-"),
    ("sk-ant-admin01-abc", "Admin"),
    ("sk-ant-oat01-abc", "מנוי"),
    ("sk-ant-api03-bad", "לא מכיר"),
])
def test_a_key_that_cannot_work_is_not_kept(app, key, words):
    r = app.post("/api/claude/key", json={"key": key})
    assert r.status_code == 400 and words in r.json()["detail"]
    assert machine.saved_key() is None


def test_a_key_with_no_credit_is_kept_and_the_page_says_what_to_do(app):
    st = app.post("/api/claude/key", json={"key": "sk-ant-api03-empty"}).json()
    assert machine.saved_key() == "sk-ant-api03-empty"
    assert not st["ok"] and st["kind"] == "no_credit" and "Billing" in st["message"]


def test_about_says_it_is_reelcut(app):
    a = app.get("/api/about").json()
    assert a["app"] == "reelcut" and a["installed"] is False and a["update"] is None


# ------------------------------------------------------------------------------------------------ an installed reelcut

def installed_here(tmp_path: Path) -> Path:
    d = machine.app_dir()
    (d / "bin").mkdir(parents=True)
    for tool in ("ffmpeg", "ffprobe"):
        (d / "bin" / tool).write_text("#!/bin/sh\n")
    (d / machine.FONTS_CONF).write_text("<fontconfig/>")
    (d / machine.MARKER).write_text("")
    return d


def test_an_installed_reelcut_uses_its_own_ffmpeg_fonts_and_movies(tmp_path, monkeypatch):
    d = installed_here(tmp_path)
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.delenv("FONTCONFIG_FILE", raising=False)
    monkeypatch.delenv("REELCUT_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    machine.prepare_env()
    assert os.environ["PATH"].split(os.pathsep)[0] == str(d / "bin")
    assert os.environ["FONTCONFIG_FILE"] == str(d / machine.FONTS_CONF)
    assert os.environ["REELCUT_HOME"] == str(tmp_path / "me" / "Movies" / "reelcut")
    machine.prepare_env()   # twice: PATH does not grow
    assert os.environ["PATH"].count(str(d / "bin")) == 1


def test_a_checkout_keeps_working_as_before(monkeypatch):
    monkeypatch.delenv("REELCUT_HOME", raising=False)
    path = os.environ.get("PATH")
    machine.prepare_env()
    assert "REELCUT_HOME" not in os.environ and os.environ.get("PATH") == path
    assert machine.default_home() == Path("projects")


def test_what_the_environment_says_is_never_overridden(tmp_path, monkeypatch):
    installed_here(tmp_path)
    monkeypatch.setenv("REELCUT_HOME", str(tmp_path / "mine"))
    monkeypatch.setenv("FONTCONFIG_FILE", "/etc/fonts/fonts.conf")
    machine.prepare_env()
    assert os.environ["REELCUT_HOME"] == str(tmp_path / "mine")
    assert os.environ["FONTCONFIG_FILE"] == "/etc/fonts/fonts.conf"


def test_a_newer_reelcut_is_told_from_the_answer_of_the_last_day(tmp_path, monkeypatch):
    d = installed_here(tmp_path)
    asked = []
    monkeypatch.setattr(machine, "_latest_commit", lambda: asked.append(1) or "b" * 40)
    assert machine.update_available() is None           # no version written: a checkout, or an old installer
    (d / machine.VERSION_FILE).write_text("a" * 40)
    (d / machine.UPDATE_FILE).write_text(json.dumps({"at": __import__("time").time(), "sha": "a" * 40}))
    assert machine.update_available() is False and asked == []   # asked today: GitHub is not asked again
    (d / machine.UPDATE_FILE).write_text(json.dumps({"at": 0, "sha": "a" * 40}))
    assert machine.update_available() is False          # the old answer now, the new one in the background
    for _ in range(50):
        if json.loads((d / machine.UPDATE_FILE).read_text()).get("sha") == "b" * 40:
            break
        __import__("time").sleep(0.02)
    assert asked == [1] and machine.update_available() is True
