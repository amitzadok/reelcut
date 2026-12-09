"""The style profile (profile.py, lessons.py, perfshot.py): what the creator's decisions teach, counted from
evidence that can be checked, and the numbers of reels.

All on made-up projects (conftest): Claude is a stand-in that answers with fixed rules and remembers what it
was asked; nothing is transcribed and no video is made."""
import json
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from reelcut import lessons, perfshot, profile, published
from reelcut.plan import Take, TakeGroup
from reelcut.project import Project
from reelcut.web import server

API = "/api/projects/demo"


class FakeClaude:
    """Stands in for the Anthropic client: remembers what it was asked, and answers with `answer(request)`."""

    def __init__(self, answer):
        self.asked = []
        self.answer = answer
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kw):
        self.asked.append(kw)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=self.answer(kw))


def evidence_sent(kw) -> dict:
    text = next(b["text"] for b in kw["messages"][0]["content"] if b["type"] == "text" and "# Evidence" in b["text"])
    return json.loads(text.split("# Evidence\n\n", 1)[1])


@pytest.fixture
def client(project):
    server.JOBS.clear()
    yield TestClient(server.app, base_url="http://127.0.0.1:8765")
    server.JOBS.clear()


def wait_job(client, url=API + "/job", timeout=10.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(url).json()
        job = job.get("job", job) if isinstance(job, dict) and "videos" in job else job
        if job and job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("the job did not finish")


def piece(view, text):
    return next(x for c in view["clips"] for x in c["items"] if x.get("text") == text)


# ----------------------------------------------------------------------------- why? (the decisions page)
def test_a_change_to_claudes_decision_is_written_down_and_the_creator_is_asked_why(client, project):
    r = client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 1.6, "end": 2.0}).json()   # "היום": in Claude's reel
    assert (r["ask"]["op"], r["ask"]["said"]) == ("out", "היום")
    rec = project.meta()["corrections"][0]
    assert rec["claude"] == {"part": "hook", "reason": ""} and rec["why"] == "" and (rec["start"], rec["end"]) == (1.6, 2.0)
    w = client.post(API + "/why", json={"id": r["ask"]["id"], "why": "  לא   קשור לנושא "}).json()
    assert w["why"] == "לא קשור לנושא" and project.meta()["corrections"][0]["why"] == "לא קשור לנושא"
    assert piece(w["decisions"], "היום")["reason"] == "לא קשור לנושא"           # shown with the decision on the page
    # back in: the creator takes back their own click. Nothing to ask, and the record of it goes
    r = client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 1.6, "end": 2.0}).json()
    assert r["ask"] is None and project.meta()["corrections"] == []
    # what Claude left out (here nobody decided about it) and the creator brings back is asked about
    r = client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 2.4, "end": 3.6}).json()
    assert (r["ask"]["op"], r["ask"]["said"]) == ("in", "אני מראה לכם")
    assert project.meta()["corrections"][0]["claude"]["by"] == "auto"
    client.post(API + "/why", json={"id": r["ask"]["id"], "why": "סיפור אישי"})
    assert piece(client.get(API + "/decisions").json(), "אני מראה לכם")["reason"] == "סיפור אישי"
    # a pause is not asked about
    pause = next(x for c in r["decisions"]["clips"] for x in c["items"] if x.get("unit") == "pause" and x["status"] != "in")
    r = client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": pause["start"], "end": pause["end"]}).json()
    assert r["ask"] is None and len(project.meta()["corrections"]) == 1
    # out again: undecided and unsure, as it was before the creator brought it back
    r = client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 2.4, "end": 3.6}).json()
    assert r["ask"] is None and project.meta()["corrections"] == []
    assert any(d.by == "auto" and d.uncertain and d.kind is None and d.start <= 3.0 <= d.end for d in project.plan().dropped)
    assert client.post(API + "/why", json={"id": "nothing", "why": "x"}).status_code == 404


def test_another_take_is_asked_about_and_claudes_take_back_is_not(client, project):
    plan = project.plan()
    plan.takes = [TakeGroup(line="פתיחה", takes=[Take(clip_id="c1", start=0.45, end=1.55), Take(clip_id="c1", start=2.35, end=3.68)],
                            chosen=0, reason="ברור")]
    project.save_current(plan)
    r = client.post(API + "/decide", json={"op": "take", "group": 0, "take": 2}).json()
    assert (r["ask"]["op"], r["ask"]["said"]) == ("take", "פתיחה")
    rec = project.meta()["corrections"][0]
    assert (rec["claude_take"], rec["creator_take"], rec["claude"]["reason"]) == (1, 2, "ברור")
    assert project.plan().takes[0].reason == ""                      # Claude's reason was for its own take
    client.post(API + "/why", json={"id": r["ask"]["id"], "why": "נשמעת טבעית יותר"})
    assert project.plan().takes[0].reason == "נשמעת טבעית יותר"
    r = client.post(API + "/decide", json={"op": "take", "group": 0, "take": 1}).json()
    assert r["ask"] is None and project.meta()["corrections"] == []
    g = project.plan().takes[0]
    assert (g.chosen, g.by, g.reason) == (0, "claude", "ברור")        # Claude's take again, as Claude had it


# ----------------------------------------------------------------------------- what a reel teaches (lessons.py)
def test_a_reel_teaches_what_the_creator_changed_with_their_reasons(client, project):
    r = client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 1.6, "end": 2.0}).json()
    client.post(API + "/why", json={"id": r["ask"]["id"], "why": "לא קשור"})
    r = client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 2.4, "end": 3.6}).json()
    client.post(API + "/why", json={"id": r["ask"]["id"], "why": "סיפור אישי"})
    project.add_chat("user", "תפתח בים")
    project.add_chat("assistant", "פתחתי בים")
    # a change made in the polish tab counts too: the shot of the sea moved to the start (no reason asked there)
    plan = project.plan().model_dump()
    plan["segments"].insert(0, plan["segments"].pop(next(i for i, s in enumerate(plan["segments"]) if s["clip_id"] == "c2")))
    assert client.put(API + "/plan", json=plan).status_code == 200

    reel = lessons.reel(project, "R1")
    assert reel["taken_out"] == [{"file": "talk.mp4", "at_s": 1.6, "says": "היום",
                                  "claude": {"put_it_in_as": "hook", "reason": ""}, "why": "לא קשור"}]
    back = reel["brought_back"]
    assert [(b["says"], b["why"]) for b in back] == [("אני מראה לכם", "סיפור אישי")]
    assert back[0]["claude"] == {"did_not_decide": True, "marked_unsure": True}
    assert reel["order_changed"] and reel["opening"] == {"claude": "שלום לכולם, היום", "creator": "(a shot without speech)"}
    assert reel["claude_outline"][0]["part"] == "hook" and reel["creator_outline"][0]["says"] == "(a shot without speech)"
    assert reel["chat_requests"] == ["תפתח בים"] and reel["takes"] == []
    assert reel["length_s"]["claude"] < reel["length_s"]["creator"]
    # a record whose change was undone some other way is evidence of nothing
    project.restore("v001")
    reel = lessons.reel(project, "R1")
    assert reel["taken_out"] == [] and reel["brought_back"] == [] and not reel["order_changed"]


# ----------------------------------------------------------------------------- learning (profile.py)
def lesson(text, source, applies, support, category="hook"):
    return profile.Lesson(text=text, category=category, source=source, applies=applies, support=support)


def test_old_rules_about_the_polish_go_and_the_creators_own_stay(home):
    profile.save({**profile.load(), "insights": ["פי 2 שמירות"], "rules": [
        {"text": "בלי מוזיקה", "category": "audio", "source": "user"},
        {"text": "מעבר עמעום לפני הסוף", "category": "transitions", "source": "learned"},
        {"text": "עד 30 שניות", "category": "length", "source": "learned"}]})
    prof = profile.load()
    assert [r["text"] for r in prof["rules"]] == ["בלי מוזיקה", "עד 30 שניות"] and "insights" not in prof


def test_learning_counts_only_what_it_can_check(client, project, monkeypatch):
    profile.save({**profile.load(), "rules": [{"text": "בלי מוזיקה", "category": "audio", "source": "user"}]})
    fake = FakeClaude(lambda kw: profile.ProfileUpdate(summary="מחליט מהר", rules=[
        lesson("לפתוח בתוצאה", "corrections", ["R1", "R7"], ["R1"]),
        lesson("ממציא", "corrections", ["R9"], ["R9"]),                       # an id that is not in the evidence
        lesson("בלי מוזיקה", "corrections", ["R1"], ["R1"]),                  # the creator's own rule, not twice
        lesson("לא נראה", "published", ["P1"], ["P1"]),                       # no published videos: no such id
        lesson("דילוג נמוך כשפותחים בשאלה", "performance", ["R1"], ["R1"]),
    ]))
    monkeypatch.setattr(profile, "_client", lambda: fake)
    with pytest.raises(RuntimeError):
        profile.learn(Project.all())                     # nothing finished, nothing published: nothing to learn from
    with project.edit_meta() as m:
        m["performance"] = {"skip_rate": 30.0, "avg_watch_s": 4.0, "views": 999, "updated": 1.0}

    prof = profile.learn(Project.all(), project)         # the reel went to CapCut
    ev = evidence_sent(fake.asked[0])
    assert [r["id"] for r in ev["corrections"]] == ["R1"] and ev["performance"]["reels"][0]["id"] == "R1"
    row = ev["performance"]["reels"][0]
    assert row["skip_rate_pct"] == 30.0 and row["watched_share"] == round(4.0 / project.plan().duration(), 2)
    assert "999" not in json.dumps(ev["performance"])    # views are not evidence about the editing
    assert ev["performance"]["enough_for_rules"] is False and "published" not in ev
    learned = [r for r in prof["rules"] if r["source"] == "learned"]
    assert [(r["text"], r["support"], r["of"], r["evidence"], r["seen_in"]) for r in learned] == [
        ("לפתוח בתוצאה", 1, 1, "corrections", ["demo"])]
    assert [(h["text"], h["support"], h["of"]) for h in prof["hypotheses"]] == [("דילוג נמוך כשפותחים בשאלה", 1, 1)]
    assert prof["learned"] == ["demo"] and prof["perf_reels"] == 1 and prof["evidence_count"]["corrections"] == 1
    text = profile.prompt_text()
    assert "- בלי מוזיקה (the creator wrote this)" in text and "- לפתוח בתוצאה (seen in 1 of 1 reels the creator edited)" in text
    assert "דילוג" not in text                            # a hypothesis is not for Claude

    profile.learn(Project.all(), project)                 # the same evidence: Claude is not asked again
    assert len(fake.asked) == 1
    project.add_chat("user", "קצר יותר")                  # new evidence
    profile.learn(Project.all())
    assert len(fake.asked) == 2
    sent = json.dumps(fake.asked[1]["messages"][0]["content"][0]["text"], ensure_ascii=False)
    assert "לפתוח בתוצאה" in sent and "1 of 1" in sent    # Claude sees its previous rules and their counts

    # numbers for enough reels: what they show is a rule Claude follows
    monkeypatch.setattr(profile, "PERF_MIN", 1)
    project.add_chat("user", "עוד")
    prof = profile.learn(Project.all())
    assert prof["hypotheses"] == [] and "דילוג נמוך כשפותחים בשאלה" in profile.prompt_text()


def test_a_hypothesis_the_creator_agrees_with_becomes_their_rule(client):
    profile.save({**profile.load(), "hypotheses": [{"text": "פתיחה בשאלה", "category": "hook", "source": "learned",
                                                    "evidence": "performance", "support": 3, "of": 4}]})
    prof = client.post("/api/profile/hypotheses/0/adopt").json()
    assert prof["hypotheses"] == [] and prof["rules"][-1] == {"text": "פתיחה בשאלה", "category": "hook", "source": "user"}
    assert "פתיחה בשאלה (the creator wrote this)" in profile.prompt_text()
    assert client.post("/api/profile/hypotheses/0/adopt").status_code == 404
    # rules saved from the page keep what they were learned from
    rule = {"text": "קצר", "category": "length", "source": "learned", "evidence": "published", "support": 4, "of": 5, "seen_in": ["a.mp4"]}
    prof = client.put("/api/profile", json={"enabled": True, "summary": "", "rules": [rule]}).json()
    assert prof["rules"] == [rule] and prof["perf_min"] == profile.PERF_MIN


def test_learning_from_the_reel_page(client, project, monkeypatch):
    fake = FakeClaude(lambda kw: profile.ProfileUpdate(summary="", rules=[lesson("קצר", "corrections", ["R1"], ["R1"], "length")]))
    monkeypatch.setattr(profile, "_client", lambda: fake)
    client.post(API + "/learn")
    assert "התעדכן" in wait_job(client)["logs"][-1]
    client.post(API + "/learn")
    assert "כבר למדתי" in wait_job(client)["logs"][-1] and len(fake.asked) == 1


def test_published_videos_are_learned_from_and_their_openings_seen_once(home, tmp_path, monkeypatch):
    video = tmp_path / "a.mp4"
    video.write_bytes(b"x")
    published.save({"folder": str(tmp_path), "videos": {"aaaaaaaaaaaa": {
        "file": "a.mp4", "path": str(video), "length_s": 21.0, "cuts": 9, "avg_shot_s": 2.1, "first_cut_s": 0.9,
        "speech_share": 0.8, "words_per_min": 160, "opening_words": "שלוש טעויות", "first_word_s": 0.2}}})
    cv2.imwrite(str(published.strip_path("aaaaaaaaaaaa")), np.zeros((40, 120, 3), np.uint8))
    fake = FakeClaude(lambda kw: profile.ProfileUpdate(summary="", rules=[lesson("פותח במספר", "published", ["P1"], ["P1"])],
                                                       openings=[profile.Opening(id="P1", look="פנים קרוב")]))
    monkeypatch.setattr(profile, "_client", lambda: fake)
    prof = profile.learn([])
    content = fake.asked[0]["messages"][0]["content"]
    assert [b["type"] for b in content].count("image") == 1 and evidence_sent(fake.asked[0])["published"][0]["opening_words"] == "שלוש טעויות"
    assert prof["rules"][0]["seen_in"] == ["a.mp4"] and prof["rules"][0]["evidence"] == "published"
    assert published.load()["videos"]["aaaaaaaaaaaa"]["opening_look"] == "פנים קרוב"
    profile.learn([])                                     # what Claude saw is kept as words: nothing new to ask
    assert len(fake.asked) == 1
    profile.learn([], force=True)
    content = fake.asked[1]["messages"][0]["content"]
    assert "image" not in [b["type"] for b in content] and evidence_sent(fake.asked[1])["published"][0]["opening_look"] == "פנים קרוב"


# ----------------------------------------------------------------------------- numbers from a screenshot (perfshot.py)
def test_numbers_are_read_off_a_screenshot(monkeypatch):
    shot = np.full((2532, 1170, 3), 255, np.uint8)
    ok, png = cv2.imencode(".png", shot)
    fake = FakeClaude(lambda kw: perfshot.ScreenNumbers(insights=True, views=12340, avg_watch_s=6.5, skip_rate=140.0, length_s=21.0))
    monkeypatch.setattr(perfshot, "_client", lambda: fake)
    res = perfshot.read(png.tobytes())
    assert res == {"insights": True, "numbers": {"views": 12340, "avg_watch_s": 6.5, "published_len_s": 21.0}}   # no 140%
    img = fake.asked[0]["messages"][0]["content"][0]
    sent = cv2.imdecode(np.frombuffer(__import__("base64").b64decode(img["source"]["data"]), np.uint8), cv2.IMREAD_COLOR)
    assert img["source"]["media_type"] == "image/jpeg" and max(sent.shape[:2]) == perfshot.LONG_SIDE
    with pytest.raises(ValueError):
        perfshot.read(b"not a picture")


def test_the_screenshot_through_the_api(client, project, monkeypatch):
    monkeypatch.setattr(perfshot, "read", lambda raw: {"insights": True, "numbers": {"skip_rate": 28.5, "views": 10}})
    r = client.post(API + "/performance/screenshot", files={"file": ("s.png", b"png", "image/png")})
    assert r.json()["numbers"] == {"skip_rate": 28.5, "views": 10}
    monkeypatch.setattr(perfshot, "read", lambda raw: {"insights": False, "numbers": {}})
    r = client.post(API + "/performance/screenshot", files={"file": ("s.png", b"png", "image/png")})
    assert r.status_code == 400 and "תובנות" in r.json()["detail"]
    # what the creator checked is saved, with the two numbers that teach about the editing
    perf = client.put(API + "/performance", json={"skip_rate": 28.5, "avg_watch_s": 5.0, "published_len_s": 19.0, "views": 10}).json()
    assert profile.perf_numbers(project.meta()) == {"views": 10, "avg_watch_s": 5.0, "skip_rate": 28.5, "published_len_s": 19.0}
    assert perf["updated"] and client.put(API + "/performance", json={"skip_rate": 140}).status_code == 422
    assert client.get("/api/projects").json()[0]["has_numbers"] is True
