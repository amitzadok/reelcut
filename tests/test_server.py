"""The local web app, through its HTTP API (no browser; ffmpeg only for the uploaded sounds; Claude is
replaced by fixed answers)."""
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from reelcut import director, profile
from reelcut.plan import Revision
from reelcut.project import LABEL_FIRST
from reelcut.web import server

from conftest import make_plan, needs_ffmpeg, seg

API = "/api/projects/demo"


@pytest.fixture
def client(project):
    server.JOBS.clear()
    yield TestClient(server.app, base_url="http://127.0.0.1:8765")
    server.JOBS.clear()


def wait_job(client, timeout=10.0, name="demo") -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/projects/{name}/job").json()
        if job and job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("the job did not finish")


def busy(kind: str) -> None:
    server.JOBS["demo"] = server.Job("demo", kind)


# ------------------------------------------------------------------ who may talk to the app
def test_only_this_computer(client, monkeypatch):
    assert client.get("/api/projects").status_code == 200
    assert client.get("/api/projects", headers={"origin": "http://localhost:8765"}).status_code == 200
    # a page on another website making the browser call the app
    r = client.put(API + "/settings", json={"brief": "x"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    # another name pointed at this computer (DNS rebinding)
    assert client.get("/api/projects", headers={"host": "evil.example"}).status_code == 403
    assert client.get("/", headers={"host": "evil.example:8765"}).status_code == 403
    monkeypatch.setenv("REELCUT_ALLOWED_HOSTS", "studio.local")
    assert client.get("/api/projects", headers={"host": "studio.local:8765"}).status_code == 200


def test_unknown_and_bad_names(client):
    assert client.get("/api/projects/nope").status_code == 404
    assert client.get("/api/projects/a.b").status_code == 400
    assert client.get("/files/demo/../../etc/passwd").status_code in (400, 404)
    assert client.get("/files/demo/project.json").status_code == 200


def test_page_scripts_carry_a_version(client):
    html = client.get("/").text
    assert "__V__" not in html and "timing.js?v=" in html and "app.js?v=" in html
    assert client.get("/static/timing.js").status_code == 200


# ------------------------------------------------------------------ project state
def test_project_detail(client, project):
    d = client.get(API).json()
    assert d["render_key"] == project.render_key() and d["duration"] == pytest.approx(4.95)
    assert d["versions"][0]["label"] == LABEL_FIRST and d["outputs"] == {} and d["review"] is True
    assert d["clip_info"]["c1"] == {"duration": 10.0, "display_w": 1280, "display_h": 720, "has_audio": True,
                                    "file": "talk.mp4", "photo": False, "hdr": False}
    idx = client.get(API + "/index").json()
    assert [w["word"] for w in idx["clips"]["c1"]["words"]][:2] == ["שלום", "לכולם,"]


def test_settings_change_only_what_was_sent(client, project):
    with project.edit_meta() as m:
        m["target_len"] = 20
    r = client.put(API + "/settings", json={"review": False}).json()
    m = project.meta()
    assert m["review"] is False and m["target_len"] == 20 and m["brief"] == "רילז קצר"
    assert client.put(API + "/settings", json={"target_len": None}).status_code == 200
    assert project.meta()["target_len"] is None and project.meta()["review"] is False

    before = r["render_key"]
    r = client.put(API + "/settings", json={"style": {"size": 500, "color": "nope", "max_words": 1, "font": "Heebo"}}).json()
    assert r["style"]["size"] == 130 and r["style"]["color"] == "#FFFFFF" and r["style"]["font"] == "Heebo"
    assert r["render_key"] != before and project.meta()["font"] == "Heebo"
    assert client.put(API + "/settings", json={"brief": "   "}).status_code == 200
    assert project.meta()["brief"] == "רילז קצר"                 # an empty idea is not saved


def test_music_level(client, project):
    assert client.get(API).json()["music_volume"] == 0.35       # until the creator changes it
    with project.edit_meta() as m:
        m["music"] = "/somewhere/song.mp3"
    key = project.render_key()
    r = client.put(API + "/settings", json={"music_volume": 0.6}).json()
    assert r["render_key"] != key and client.get(API).json()["music_volume"] == 0.6
    assert client.put(API + "/settings", json={"music_volume": 1.5}).status_code == 422
    assert client.put(API + "/settings", json={"use_music": False}).status_code == 200
    assert project.meta()["music_volume"] == 0.6                # switching the music off keeps its level


def test_progress_lines_are_shown_in_hebrew():
    from reelcut.web.server import progress_text
    assert progress_text("segment 3/7: c1 1.00-2.00 (hook)") == "קטע 3 מתוך 7"
    assert progress_text("[c1] talk.mp4: scenes & silences").startswith("talk.mp4:")
    assert progress_text("Claude כותב את התשובה…") == "Claude כותב את התשובה…"
    assert progress_text("layer 2/3: c2 1.00-2.20") == "שכבה 2 מתוך 3" and progress_text("voice clean-up") == "מודד ומנקה את הקול"
    assert progress_text("layer 1: the image 'logo.png' is missing, left out") == "התמונה logo.png חסרה בפרויקט, והסרטון נוצר בלעדיה"
    assert progress_text("sound ding.m4a: the file is missing, left out") == "הצליל ding.m4a חסר בפרויקט, והסרטון נוצר בלעדיו"


def test_fixing_words(client, project):
    key = project.render_key()
    r = client.put(API + "/words", json={"clip_id": "c1", "edits": [{"start": 1.05, "word": "  לכולכם "}]}).json()
    assert r["changed"] == 1 and r["render_key"] != key
    line = project.index()["clips"]["c1"]["transcript"][0]
    assert line["words"][1] == {"start": 1.05, "end": 1.5, "word": "לכולכם", "orig": "לכולם,"}
    assert line["text"].startswith("שלום לכולכם היום")            # Claude reads the corrected line

    # hiding a word, then bringing the first transcription back
    client.put(API + "/words", json={"clip_id": "c1", "edits": [{"start": 2.1, "word": ""}]})
    line = project.index()["clips"]["c1"]["transcript"][0]
    assert line["words"][3]["word"] == "" and line["words"][3]["orig"] == "אה" and "אה" not in line["text"].split()
    r = client.put(API + "/words", json={"clip_id": "c1", "edits": [{"start": 1.05, "word": "לכולם,"},
                                                                    {"start": 2.1, "word": "אה"}]}).json()
    assert r["changed"] == 2 and r["render_key"] == key
    assert all("orig" not in w for w in project.index()["clips"]["c1"]["transcript"][0]["words"])
    assert client.put(API + "/words", json={"clip_id": "zz", "edits": []}).status_code == 404


def test_adding_and_removing_a_word(client, project):
    """A word the transcription missed: added after a word it heard, it takes the second half of that word's
    time; it can be changed like any word, and emptied it goes and gives its time back."""
    from reelcut.captions import output_words
    key = project.render_key()
    r = client.post(API + "/words/add", json={"clip_id": "c1", "after": 1.6, "word": " ממש "}).json()   # after "היום" (1.6-2.0)
    assert r["word"] == {"start": 1.8, "end": 2.0, "word": "ממש", "added": True}
    line = project.index()["clips"]["c1"]["transcript"][0]
    assert [(w["word"], w["start"], w["end"]) for w in line["words"][2:4]] == [("היום", 1.6, 1.8), ("ממש", 1.8, 2.0)]
    assert line["text"].startswith("שלום לכולם, היום ממש אה")      # Claude reads it too
    plan = project.plan()
    plan.captions = True
    said = [w["word"] for w in output_words(plan, project.index())]
    assert said[:4] == ["שלום", "לכולם,", "היום", "ממש"]             # in the subtitles, in its place
    # changed like any word, with no first transcription to keep
    client.put(API + "/words", json={"clip_id": "c1", "edits": [{"start": 1.8, "word": "באמת"}]})
    assert project.index()["clips"]["c1"]["transcript"][0]["words"][3] == {"start": 1.8, "end": 2.0, "word": "באמת", "added": True}
    # emptied, it goes, and "היום" has its time back
    r = client.put(API + "/words", json={"clip_id": "c1", "edits": [{"start": 1.8, "word": ""}]}).json()
    line = project.index()["clips"]["c1"]["transcript"][0]
    assert r["changed"] == 1 and [w["word"] for w in line["words"]][:4] == ["שלום", "לכולם,", "היום", "אה"]
    assert line["words"][2] == {"start": 1.6, "end": 2.0, "word": "היום"} and r["render_key"] == key
    assert client.post(API + "/words/add", json={"clip_id": "c1", "after": 9.9, "word": "x"}).status_code == 404
    assert client.post(API + "/words/add", json={"clip_id": "c1", "after": 1.6, "word": "  "}).status_code == 400
    assert client.post(API + "/words/add", json={"clip_id": "zz", "after": 1.6, "word": "x"}).status_code == 404


def test_an_empty_performance_form_is_not_data(client, project):
    assert client.put(API + "/performance", json={}).json() == {}
    assert project.meta()["performance"] == {} and profile.perf_numbers(project.meta()) == {}
    r = client.put(API + "/performance", json={"views": 1200, "saves": 40, "url": ""}).json()
    assert r["views"] == 1200 and "updated" in r and "url" not in r
    assert client.put(API + "/performance", json={"views": None}).json() == {}


def test_csv_import(client):
    csv = "Description,Views,Likes\nרילז,\"1,500\",90\n".encode("utf-8-sig")
    r = client.post(API + "/performance/import", files={"file": ("posts.csv", csv, "text/csv")})
    assert r.status_code == 200 and r.json()["rows"][0]["numbers"] == {"views": 1500, "likes": 90}
    assert client.post(API + "/performance/import", files={"file": ("posts.xlsx", b"PK", "x")}).status_code == 400
    assert client.post(API + "/performance/import", files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")}).status_code == 400


# ------------------------------------------------------------------ saving edits
def test_manual_save_keeps_the_cut_where_it_was_put(client, project):
    pl = make_plan([seg(start=0.7, end=1.3), seg("gone", 0, 1)], [])    # 0.7 is in the middle of a word
    r = client.put(API + "/plan", json=pl.model_dump()).json()
    saved = project.plan()
    assert [(s.clip_id, s.start, s.end) for s in saved.segments] == [("c1", 0.7, 1.3)]
    assert r["version"] is None and len(project.versions()) == 1 and r["render_key"] == project.render_key()
    r = client.put(API + "/plan?snapshot=true", json=pl.model_dump()).json()
    assert r["version"] == "v002" and project.version_label("v002") == "עריכה ידנית"


def test_saving_waits_while_claude_edits(client, project):
    body = project.plan().model_dump()
    for kind in ("plan", "revise", "review"):
        busy(kind)
        assert client.put(API + "/plan", json=body).status_code == 409
        assert client.post(API + "/restore/v001").status_code == 409
    busy("render")                                              # a render does not replace the plan
    assert client.put(API + "/plan", json=body).status_code == 200
    assert client.post(API + "/restore/v001").json() == {"version": "v002"}
    assert client.post(API + "/restore/v777").status_code == 404


def test_a_refused_request_leaves_no_message_behind(client, project):
    busy("render")
    r = client.post(API + "/revise", json={"instruction": "קצר את הפתיחה"})
    assert r.status_code == 409 and project.chat() == []
    assert client.post(API + "/render", json={"preview": True}).status_code == 409
    server.JOBS.clear()
    assert client.post(API + "/revise", json={"instruction": "   "}).status_code == 400 and project.chat() == []


# ------------------------------------------------------------------ Claude's jobs (with fixed answers)
def test_first_edit(client, project, monkeypatch):
    client.put(API + "/settings", json={"review": False})
    project.save_hooks({"options": []})
    new = make_plan(title="חדש")
    monkeypatch.setattr(director, "make_plan", lambda *a, **k: Revision(reply="בניתי עריכה", changed=True, plan=new))
    assert client.post(API + "/plan").json()["kind"] == "plan"
    job = wait_job(client)
    assert job["status"] == "done", job
    assert project.plan().title == "חדש" and project.version_label("v002") == LABEL_FIRST
    assert project.baseline_version().stem == "v002" and project.hooks() is None
    assert project.chat()[-1] | {"ts": 0} == {"role": "assistant", "text": "בניתי עריכה", "version": "v002", "ts": 0}


def test_a_new_project_needs_no_name(client, project, monkeypatch):
    from reelcut import media

    monkeypatch.setattr(media, "probe", lambda path: media.ProbeInfo(
        duration=3.0, width=1920, height=1080, rotation=0, fps=30.0, has_audio=True))
    upload = lambda: [("files", ("a.mov", b"x", "video/quicktime"))]   # noqa: E731
    today = time.strftime("%Y-%m-%d")
    first = client.post("/api/projects", data={"brief": "הבוקר שלי בים: מהקפה הראשון ועד הגל"}, files=upload()).json()
    second = client.post("/api/projects", data={"brief": "עוד ריל"}, files=upload()).json()
    assert first["name"] == today and second["name"] == f"{today}-2"           # the folder: the date
    assert first["title"] == "הבוקר שלי בים" and second["title"] == "עוד ריל"   # on screen: the idea's first words
    assert first["job"] is None                                                 # nothing starts unless asked
    assert client.get(API).json()["title"] == "demo"                            # a project with a name is called by it
    assert client.put(f"/api/projects/{today}/settings", json={"title": "  הים בבוקר "}).json()["ok"]
    assert client.get(f"/api/projects/{today}").json()["title"] == "הים בבוקר"
    r = client.post("/api/projects", data={"brief": "  "}, files=upload())
    assert r.status_code == 400 and "על מה הריל" in r.json()["detail"]


def test_make_goes_from_the_footage_to_a_first_edit(client, project, monkeypatch):
    import reelcut.analyze as analyze
    import reelcut.transcribe as transcribe
    from reelcut.project import Project

    fresh = Project("fresh")
    fresh.dir.mkdir()
    fresh.save_meta({**project.meta(), "name": "fresh", "title": "רילז קצר", "title_auto": True, "review": False})
    seen = []

    def fake_analysis(proj, clips, language, model, log):
        for cid in clips:
            log(f"[{cid}] {cid}.mp4: scenes & silences")
            seen.append(server.JOBS["fresh"].detail)
        Project(proj.name).save_index(project.index())

    monkeypatch.setattr(analyze, "analyze_project", fake_analysis)
    monkeypatch.setattr(server, "start_proxies", lambda p: None)
    monkeypatch.setattr(transcribe, "model_ready", lambda *a: False)   # a new computer: the speech model is not here yet
    monkeypatch.setattr(director, "make_plan", lambda *a, **k: Revision(reply="בניתי עריכה", changed=True, plan=make_plan(title="הים בבוקר")))
    assert client.post("/api/projects/fresh/make").json()["kind"] == "make"
    job = wait_job(client, name="fresh")
    assert job["status"] == "done", job
    assert [s["key"] for s in job["stages"]] == ["listen", "edit"] and seen == ["קובץ 1 מתוך 2", "קובץ 2 מתוך 2"]
    assert job["model_download"] is True   # a file with sound is transcribed, so the page says the model comes down
    d = client.get("/api/projects/fresh").json()
    assert d["analyzed"] and d["has_plan"] and d["versions"][0]["label"] == LABEL_FIRST
    assert d["title"] == "הים בבוקר"   # Claude named the reel

    # once more, after the footage was looked at: straight to the edit; Claude failing says so, and the name stays
    def boom(*a, **k):
        raise RuntimeError("התשובה נקטעה")

    monkeypatch.setattr(director, "make_plan", boom)
    client.post("/api/projects/fresh/make")
    job = wait_job(client, name="fresh")
    assert job["status"] == "error" and "התשובה נקטעה" in job["error"] and [s["key"] for s in job["stages"]] == ["edit"]
    assert fresh.chat()[-1].get("error") is True and client.get("/api/projects/fresh").json()["title"] == "הים בבוקר"
    assert job["model_download"] is False   # nothing was listened to this time


def test_the_model_note_only_when_it_is_so(client, project, monkeypatch):
    """The speech model is said to come down only when a file with sound is transcribed and the model is missing."""
    import reelcut.analyze as analyze
    import reelcut.transcribe as transcribe

    monkeypatch.setattr(analyze, "analyze_project", lambda *a, **k: None)
    m = project.meta()
    for ready, clips, said in [(True, m["clips"], False),                                                 # already here
                               (False, {k: {**c, "has_audio": False} for k, c in m["clips"].items()}, False)]:   # no sound
        monkeypatch.setattr(transcribe, "model_ready", lambda *a, r=ready: r)
        project.save_meta({**m, "clips": clips})
        job = server.Job("demo", "analyze")
        server._analyze(project, job)
        assert job.model_download is said


def test_the_speech_model_is_looked_for_on_this_computer_only(tmp_path):
    from reelcut import transcribe

    assert transcribe.model_ready("he", str(tmp_path))                       # a model in a folder: here
    assert not transcribe.model_ready("he", "reelcut-tests/no-such-model")   # not in the cache, and not looked for online


def test_a_question_changes_nothing(client, project, monkeypatch):
    seen = {}

    def fake(index, brief, plan, instruction, *a, **k):
        seen["instruction"] = instruction
        return Revision(reply="אפשר לקצר את הסוף", changed=False, plan=plan)

    monkeypatch.setattr(director, "revise_plan", fake)
    client.post(API + "/revise", json={"instruction": " מה אפשר לשפר? "})
    assert wait_job(client)["status"] == "done"
    assert seen["instruction"] == "מה אפשר לשפר?" and len(project.versions()) == 1
    chat = project.chat()
    assert [(m["role"], m["text"]) for m in chat] == [("user", "מה אפשר לשפר?"), ("assistant", "אפשר לקצר את הסוף")]
    assert chat[1]["changed"] is False and chat[1]["version"] is None


def test_a_change_becomes_a_version(client, project, monkeypatch):
    new = make_plan(title="קצר יותר")
    monkeypatch.setattr(director, "revise_plan", lambda *a, **k: Revision(reply="קיצרתי", changed=True, plan=new))
    client.post(API + "/revise", json={"instruction": "קצר"})
    assert wait_job(client)["status"] == "done"
    assert project.plan().title == "קצר יותר" and project.version_label("v002") == "קצר"
    assert project.chat()[-1]["version"] == "v002"


def test_claude_failing_is_reported_in_the_chat(client, project, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("התשובה נקטעה")

    monkeypatch.setattr(director, "revise_plan", boom)
    client.post(API + "/revise", json={"instruction": "קצר"})
    job = wait_job(client)
    assert job["status"] == "error" and "התשובה נקטעה" in job["error"]
    chat = project.chat()
    assert chat[0]["role"] == "user" and chat[1].get("error") is True and len(project.versions()) == 1


def test_choosing_an_opening(client, project):
    assert client.post(API + "/hooks/apply", json={"option": 0}).status_code == 404   # nothing was offered
    option = {"title": "שאלה", "why": "סקרנות", "segments": [seg("c2", 0, 1, role="hook", keep_audio=False)],
              "overlay": None}
    project.save_hooks({"ts": 1, "reply": "הנה", "options": [option]})
    assert client.post(API + "/hooks/apply", json={"option": 3}).status_code == 404
    assert client.post(API + "/hooks/apply", json={"option": 0}).json() == {"version": "v002"}
    assert project.plan().segments[0].clip_id == "c2" and project.version_label("v002") == "פתיחה: שאלה"
    assert project.hooks()["applied"] == 0


def test_learning_says_when_there_was_nothing_new(client, project, monkeypatch):
    calls = []
    monkeypatch.setattr(profile, "learn", lambda projects, p=None, force=False: calls.append(p.name) or profile.load())
    client.post(API + "/learn")
    job = wait_job(client)
    assert job["status"] == "done" and calls == ["demo"] and "כבר למדתי" in job["logs"][-1]


# ------------------------------------------------------------------ item to follow
def test_marking_an_item(client, project):
    key = project.render_key()
    r = client.put(API + "/targets/c1", json={"t": 99, "x": 0.9, "y": -1, "w": 0.5, "h": 0.2}).json()
    assert r["target"] == {"t": 9.95, "x": 0.9, "y": 0.0, "w": 0.1, "h": 0.2}     # kept inside the clip and the frame
    assert r["render_key"] == key                               # no shot follows it yet
    pl = project.plan()
    pl.segments[0].reframe = "track"
    r2 = client.put(API + "/plan", json=pl.model_dump()).json()
    assert r2["render_key"] != key
    assert client.delete(API + "/targets/c1").json()["render_key"] != r2["render_key"]
    assert client.get(API).json()["targets"] == {}
    assert client.put(API + "/targets/zz", json={"t": 0, "x": 0, "y": 0, "w": 0.1, "h": 0.1}).status_code == 404
    assert client.get(API + "/track/c1?start=0&end=1").status_code == 404   # nothing marked


def png(w: int, h: int) -> bytes:
    import cv2
    import numpy as np

    ok, buf = cv2.imencode(".png", np.full((h, w, 4), 200, np.uint8))
    assert ok
    return buf.tobytes()


def test_images_for_layers_and_the_brand_kit(client, project, home):
    """An uploaded image can be shown over the picture; one kept in the brand kit is offered in every project."""
    assert client.get(API).json()["images"] == {} and client.get("/api/brand/images").json() == {"images": []}
    r = client.post(API + "/images", files={"file": ("logo.png", png(300, 120), "image/png")}).json()
    assert r["name"] == "logo.png" and r["images"] == {"logo.png": {"w": 300, "h": 120, "url": "/files/demo/images/logo.png"}} and r["brand"] == []
    assert client.get("/files/demo/images/logo.png").status_code == 200
    # what is not a picture is refused, and leaves nothing behind
    assert client.post(API + "/images", files={"file": ("notes.png", b"hello", "image/png")}).status_code == 400
    assert client.post(API + "/images", files={"file": ("clip.mp4", png(10, 10), "video/mp4")}).status_code == 400
    assert list(client.get(API).json()["images"]) == ["logo.png"]
    # kept for the next projects too
    r = client.post(API + "/images", files={"file": ("sticker.png", png(64, 64), "image/png")}, data={"keep": "true"}).json()
    assert [b["name"] for b in r["brand"]] == ["sticker.png"] and (home / ".brand" / "sticker.png").is_file()
    assert client.get(r["brand"][0]["url"]).status_code == 200 and client.get("/brand/..%2Fprofile.json").status_code == 404
    # a layer can only show an image of this project; saving the plan changes what a render would give
    key = client.get(API).json()["render_key"]
    pl = project.plan().model_dump()
    pl["layers"] = [{"kind": "image", "image": "logo.png", "at": 0.5, "end": 2, "size": 0.3, "x": 0.8, "y": 0.1},
                    {"kind": "image", "image": "nope.png", "at": 0.5, "end": 2},
                    {"kind": "clip", "clip_id": "c2", "start": 1.0, "end": 2.5, "at": 1.0}]
    r = client.put(API + "/plan", json=pl).json()
    assert r["render_key"] != key
    saved = client.get(API).json()["plan"]["layers"]
    assert [(x["kind"], x["image"] or x["clip_id"], x["at"]) for x in saved] == [("image", "logo.png", 0.5), ("clip", "c2", 1.0)]
    # the brand kit hides the projects folder from the list of projects, and gives its images to another project
    assert [p["name"] for p in client.get("/api/projects").json()] == ["demo"]
    (project.dir / "images" / "sticker.png").unlink()
    meta = project.meta(); meta["images"].pop("sticker.png"); project.save_meta(meta)
    r = client.post(API + "/images/brand", json={"file": "sticker.png"}).json()
    assert r["name"] == "sticker.png" and r["images"]["sticker.png"]["w"] == 64
    assert client.post(API + "/images/brand", json={"file": "missing.png"}).status_code == 404


def wav(seconds: float, hz: float = 440.0, rate: int = 16000) -> bytes:
    import io
    import wave

    data = (np.sin(2 * np.pi * hz * np.arange(int(seconds * rate)) / rate) * 0.5 * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return buf.getvalue()


@needs_ffmpeg
def test_sounds_for_effects_and_voice_over(client, project):
    """An uploaded sound is kept as AAC, whatever came in, and only a sound of the project can be in its plan."""
    assert client.get(API).json()["sounds"] == {}
    r = client.post(API + "/sounds", files={"file": ("my whoosh!.wav", wav(0.8), "audio/wav")}).json()
    assert r["name"] == "my_whoosh.m4a"
    info = r["sounds"]["my_whoosh.m4a"]
    assert info["url"] == "/files/demo/sounds/my_whoosh.m4a" and abs(info["duration"] - 0.8) < 0.06
    assert client.get(info["url"]).status_code == 200
    # the same name again is kept beside the first
    assert client.post(API + "/sounds", files={"file": ("my whoosh!.wav", wav(0.5), "audio/wav")}).json()["name"] == "my_whoosh_1.m4a"
    # what is not a sound is refused, and leaves nothing behind
    assert client.post(API + "/sounds", files={"file": ("notes.wav", b"hello", "audio/wav")}).status_code == 400
    assert client.post(API + "/sounds", files={"file": ("pic.png", png(10, 10), "image/png")}).status_code == 400
    assert sorted(client.get(API).json()["sounds"]) == ["my_whoosh.m4a", "my_whoosh_1.m4a"]
    assert not list((project.dir / "work" / "incoming").iterdir()) and len(list((project.dir / "sounds").iterdir())) == 2
    # its waveform, for the timeline
    pk = client.get(API + "/sound-peaks/my_whoosh.m4a").json()
    assert pk["per_sec"] == 50 and 35 <= len(pk["peaks"]) <= 46 and max(pk["peaks"]) > 200
    assert client.get(API + "/sound-peaks/nope.m4a").status_code == 404
    # a plan carries only sounds of this project, none longer than its file; a sound changes what a render would give
    key = client.get(API).json()["render_key"]
    pl = project.plan().model_dump()
    pl["sounds"] = [{"file": "my_whoosh.m4a", "at": 1.0, "end": 60}, {"file": "nope.m4a", "at": 1.0}]
    assert client.put(API + "/plan", json=pl).json()["render_key"] != key
    saved = client.get(API).json()["plan"]["sounds"]
    assert [(x["file"], x["at"], x["kind"]) for x in saved] == [("my_whoosh.m4a", 1.0, "effect")] and abs(saved[0]["end"] - 0.8) < 0.06
    pl["sounds"] = []
    assert client.put(API + "/plan", json=pl).json()["render_key"] == key


@needs_ffmpeg
def test_sounds_kept_for_the_next_projects(client, project, home):
    """A sound uploaded with "keep" is offered in every project; taking it copies it into the project."""
    assert client.get("/api/brand/sounds").json() == {"sounds": []}
    r = client.post(API + "/sounds", files={"file": ("ding.wav", wav(0.6), "audio/wav")}).json()
    assert r["name"] == "ding.m4a" and r["brand"] == [] and not (home / ".brand" / "sounds").exists()        # not kept unless asked
    r = client.post(API + "/sounds", files={"file": ("whoosh.wav", wav(0.9), "audio/wav")}, data={"keep": "true"}).json()
    assert [b["name"] for b in r["brand"]] == ["whoosh.m4a"] and abs(r["brand"][0]["duration"] - 0.9) < 0.06
    assert (home / ".brand" / "sounds" / "whoosh.m4a").is_file()
    assert client.get("/api/brand/images").json() == {"images": []} and [p["name"] for p in client.get("/api/projects").json()] == ["demo"]
    # another project (here: this one, without the sound) takes it from the kit
    (project.dir / "sounds" / "whoosh.m4a").unlink()
    assert sorted(client.get(API).json()["sounds"]) == ["ding.m4a"]
    r = client.post(API + "/sounds/brand", json={"file": "whoosh.m4a"}).json()
    assert r["name"] == "whoosh.m4a" and abs(r["sounds"]["whoosh.m4a"]["duration"] - 0.9) < 0.06
    assert client.get(r["sounds"]["whoosh.m4a"]["url"]).status_code == 200
    assert client.post(API + "/sounds/brand", json={"file": "whoosh.m4a"}).json()["name"] == "whoosh.m4a"     # taken twice: still one file
    assert sorted(f.name for f in (project.dir / "sounds").iterdir()) == ["ding.m4a", "whoosh.m4a"]
    # a sound of the project that happens to have the kept sound's name stays what it was
    (home / ".brand" / "sounds" / "ding.m4a").write_bytes((home / ".brand" / "sounds" / "whoosh.m4a").read_bytes())
    was = (project.dir / "sounds" / "ding.m4a").read_bytes()
    assert client.post(API + "/sounds/brand", json={"file": "ding.m4a"}).json()["name"] == "ding_1.m4a"
    assert (project.dir / "sounds" / "ding.m4a").read_bytes() == was
    # what is not there, or is not a sound of the kit
    assert client.post(API + "/sounds/brand", json={"file": "missing.m4a"}).status_code == 404
    assert client.post(API + "/sounds/brand", json={"file": "../profile.json"}).status_code == 404
    (home / ".brand" / "sounds" / "broken.m4a").write_bytes(b"nothing")
    assert [b["name"] for b in client.get("/api/brand/sounds").json()["sounds"]] == ["whoosh.m4a", "ding.m4a"]   # one that cannot be read is not offered
    assert client.post(API + "/sounds/brand", json={"file": "broken.m4a"}).status_code == 400


# ------------------------------------------------------------------ brand kit and profile
def test_brand_kit_starts_new_projects(client, home, tmp_path, monkeypatch):
    r = client.put("/api/profile/brand", json={"style": {"font": "Heebo", "size": 96, "box": True}}).json()
    assert r["brand"]["font"] == "Heebo" and r["brand"]["size"] == 96 and r["brand"]["highlight"] == "#FFE500"
    from reelcut import media
    from reelcut.project import Project

    monkeypatch.setattr(media, "probe", lambda path: media.ProbeInfo(
        duration=3.0, width=1920, height=1080, rotation=0, fps=30.0, has_audio=True, transfer="arib-std-b67"))
    p = Project.create("second", [tmp_path / "a.mov"], "רעיון")
    assert p.style()["font"] == "Heebo" and p.style()["box"] is True and p.meta()["font"] == "Heebo"
    assert client.get("/api/projects/second").json()["clip_info"]["c1"]["hdr"] is True
    assert client.put("/api/profile/brand", json={"style": None}).json()["brand"] is None

    client.put("/api/profile", json={"enabled": True, "summary": "", "rules": [
        {"text": "שוט ראשון קצר", "category": "hook", "confidence": 3, "source": "user"},
        {"text": "  ", "category": "other", "confidence": 1, "source": "user"}]})
    assert [r["text"] for r in client.get("/api/profile").json()["rules"]] == ["שוט ראשון קצר"]
