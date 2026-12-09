"""Video types (templates.py): the templates every creator starts with and their own, what Claude is told
about the reel's type, which part of it each piece of the reel serves, and how a part is remembered when a
piece goes out of the reel and comes back. Through the HTTP API too: a type for a new reel, a reel's type
changed, the creator's types edited.

No Claude: its answers are written by hand. No video: the transcript of conftest.SPEECH."""
import json

import pytest
from fastapi.testclient import TestClient

from reelcut import director, profile, templates
from reelcut.decisions import pieces, settle
from reelcut.edits import Editor
from reelcut.plan import Keep, Selection
from reelcut.web import server

from conftest import make_index, make_plan, seg

API = "/api/projects/demo"
TIPS = templates.default("tips")


def parts(plan):
    return [s.part for s in plan.segments]


# ----------------------------------------------------------------------------- the templates
def test_every_creator_starts_with_four_types():
    keys = [t["key"] for t in templates.defaults()]
    assert keys == ["review", "tips", "story", "unboxing"]
    assert templates.part_names(TIPS) == ["פתיחה", "הטיפים", "סיכום"]
    assert [p["required"] for p in TIPS["parts"]] == [True, True, False]
    assert templates.default("nope") is None and templates.part_names(None) == []


def test_claude_is_told_the_parts_in_order_and_how_to_use_them():
    text = templates.prompt_text(TIPS)
    assert text.startswith("# Video type: טיפים")
    assert "1. פתיחה: מה תרוויחו מהסרטון" in text and "3. סיכום: סיכום או קריאה לפעולה (optional)" in text
    for rule in ("`part`", "opening", "never force", "off_topic", "`uncertain`"):
        assert rule in text
    assert templates.prompt_text(None) == ""
    brief = director._brief_text("טיפים לעריכה", 30, template=TIPS)
    assert brief.startswith("# Creator's brief") and "# Video type: טיפים" in brief
    assert "# Video type" not in director._brief_text("טיפים לעריכה", 30)


def test_a_saved_list_of_types_is_checked(home):
    mine = templates.defaults()[:2]
    mine[0]["name"] = "  סקירה   קצרה "
    mine[0]["parts"].append({"name": "מחיר", "about": "כמה זה עולה", "required": False})
    out = templates.save_all(mine)
    assert out[0]["name"] == "סקירה קצרה" and templates.all_templates() == out
    assert templates.find("tips")["name"] == "טיפים" and templates.find("סקירה קצרה")["key"] == "review"
    assert templates.find("story") is None and templates.find("") is None
    bad = [
        [],                                                                     # no type at all
        [TIPS, {**TIPS, "name": "אחר"}],                                       # two with one key
        [TIPS, {**TIPS, "key": "tips2"}],                                      # two with one name
        [{**TIPS, "parts": []}],                                               # a type without parts
        [{**TIPS, "parts": [{"name": "  "}]}],                                 # a part without a name
        [{**TIPS, "parts": [{"name": "א"}, {"name": "א"}]}],                    # two parts with one name
        [{**TIPS, "key": "Tips!"}],                                            # a key that is not a key
        [{**TIPS, "parts": [{"name": f"חלק {k}"} for k in range(13)]}],        # too many parts
    ]
    for items in bad:
        with pytest.raises(ValueError):
            templates.clean(items)
    assert templates.all_templates() == out                                    # nothing that failed was saved


def test_the_types_live_with_the_style_and_learning_leaves_them(home):
    prof = profile.load()
    prof["rules"] = [{"text": "פתיחה בפנים", "category": "hook", "confidence": 3, "source": "user"}]
    profile.save(prof)
    templates.save_all(templates.defaults()[:1])
    prof = profile.load()
    assert prof["rules"][0]["text"] == "פתיחה בפנים" and [t["key"] for t in prof["templates"]] == ["review"]
    prof["summary"] = "קצב מהיר"   # what learning does: load, change, save
    profile.save(prof)
    assert [t["key"] for t in templates.all_templates()] == ["review"]


# ----------------------------------------------------------------------------- Claude's first edit
def selection(*part_names) -> Selection:
    keep = [Keep(clip_id="c1", start=0.4, end=2.05, role="hook", reframe="auto", keep_audio=True, part=part_names[0], reason="פתיחה"),
            Keep(clip_id="c2", start=1.0, end=3.0, role="broll", reframe="center", keep_audio=False, part=part_names[1], reason="ים"),
            Keep(clip_id="c1", start=4.7, end=6.4, role="payoff", reframe="auto", keep_audio=True, part=part_names[2], reason="סוף")]
    return Selection(reply="", title="t", concept="c", keep=keep, dropped=[], takes=[], notes="", ig_caption="", hashtags=[])


def test_each_piece_of_the_first_edit_serves_a_part(tmp_path):
    idx = make_index(tmp_path)
    plan = director.plan_from(selection("פתיחה", " הטיפים ", "סוף טוב"), idx, template=TIPS)
    assert parts(plan) == ["פתיחה", "הטיפים", None]         # spaces do not matter; a part the type does not have is not kept
    assert parts(director.plan_from(selection("פתיחה", "הטיפים", "סיכום"), idx)) == [None, None, None]   # no type, no parts


def test_a_part_is_not_part_of_the_cut(project):
    """The render key does not change with the parts: a render made before stays up to date."""
    plain = make_plan()
    marked = plain.model_copy(deep=True)
    for s, p in zip(marked.segments, ("פתיחה", "הטיפים", "הטיפים")):
        s.part = p
    assert project.render_key(plain) == project.render_key(marked) != ""


def test_the_first_edit_and_the_changes_are_asked_with_the_type(tmp_path, monkeypatch):
    idx = make_index(tmp_path)
    asked = []

    def fake_call(content, *a, **k):
        asked.append("\n".join(b.get("text", "") for b in content if b.get("type") == "text"))
        return selection("פתיחה", "הטיפים", "הטיפים")

    monkeypatch.setattr(director, "_call", fake_call)
    rev = director.make_plan(idx, "טיפים לעריכה", template=TIPS)
    assert "# Video type: טיפים" in asked[0] and parts(rev.plan) == ["פתיחה", "הטיפים", "הטיפים"]
    monkeypatch.setattr(director, "_edit", lambda content, editor, *a, **k: asked.append(
        "\n".join(b.get("text", "") for b in content)) or "")
    director.revise_plan(idx, "טיפים", rev.plan, "מה חסר?", template=TIPS)
    assert "# Video type: טיפים" in asked[-1] and '"part": "הטיפים"' in asked[-1]   # the edit as listed says each piece's part


# ----------------------------------------------------------------------------- changes to the edit
def tips_plan():
    return make_plan([seg("c1", 0.4, 2.05, role="hook", part="פתיחה"), seg("c2", 1.0, 3.0, role="broll", keep_audio=False, part="הטיפים"),
                      seg("c1", 4.7, 6.4, role="payoff", part="הטיפים")], [])


def test_claude_names_a_part_of_the_type_or_none(tmp_path):
    idx = make_index(tmp_path)
    ed = Editor(tips_plan(), idx, parts=templates.part_names(TIPS))
    text, failed = ed.run("edit_segments", {"ids": ["s3"], "part": "סיכום"})
    assert not failed and parts(ed.plan) == ["פתיחה", "הטיפים", "סיכום"]
    text, failed = ed.run("edit_segments", {"ids": ["s3"], "part": "סוף"})
    assert failed and "פתיחה, הטיפים, סיכום" in text
    ed = Editor(make_plan(), idx)
    text, failed = ed.run("edit_segments", {"ids": ["s1"], "part": "פתיחה"})
    assert failed and "no video type" in text


def test_a_part_the_type_does_not_have_is_forgotten(tmp_path):
    """The creator chose another type, or none: the parts of the one before do not stay behind."""
    idx = make_index(tmp_path)
    assert parts(Editor(tips_plan(), idx, parts=["פתיחה"]).plan) == ["פתיחה", None, None]
    assert parts(Editor(tips_plan(), idx).plan) == [None, None, None]


def test_a_piece_taken_out_comes_back_as_the_part_it_was(tmp_path):
    idx = make_index(tmp_path)
    names = templates.part_names(TIPS)
    ed = Editor(settle(tips_plan(), idx), idx, by="creator", parts=names)
    ed.run("drop", {"clip_id": "c1", "start": 0.4, "end": 2.05})
    assert parts(ed.plan) == ["הטיפים", "הטיפים"]
    d = next(d for d in ed.plan.dropped if d.by == "creator")
    assert (d.role, d.part) == ("hook", "פתיחה")
    assert '"part": "פתיחה"' in ed.listing()                    # Claude sees what it was too
    ident = next(k for k, v in ed._marks.items() if v is d)
    ed.run("bring_back", {"ids": [ident]})
    assert parts(ed.plan) == ["פתיחה", "הטיפים", "הטיפים"] and ed.plan.segments[0].role == "hook"
    # brought back as another part, by name
    ed.run("drop", {"clip_id": "c1", "start": 4.7, "end": 6.4})
    d = next(x for x in ed.plan.dropped if x.by == "creator" and x.start >= 4.0)
    assert d.part == "הטיפים"
    ident = next(k for k, v in ed._marks.items() if v is d)
    text, failed = ed.run("bring_back", {"ids": [ident], "part": "סיכום"})
    assert not failed and [s.part for s in ed.plan.segments if s.clip_id == "c1" and s.start >= 4.0] == ["סיכום"]
    other = next(k for k, v in ed._marks.items() if k.startswith("d") and any(v is x for x in ed.plan.dropped))
    text, failed = ed.run("bring_back", {"ids": [other], "part": "סוף"})
    assert failed and "`part`" in text


def test_the_decisions_page_says_each_piece_s_part(tmp_path):
    idx = make_index(tmp_path)
    view = pieces(settle(tips_plan(), idx), idx)
    ins = [x for c in view["clips"] for x in c["items"] if x.get("status") == "in"]
    assert {x["part"] for x in ins} == {"פתיחה", "הטיפים"}


# ----------------------------------------------------------------------------- through the HTTP API
@pytest.fixture
def client(project):
    server.JOBS.clear()
    yield TestClient(server.app, base_url="http://127.0.0.1:8765")
    server.JOBS.clear()


def test_a_new_reel_is_made_with_a_type(client, project, monkeypatch):
    from reelcut import media
    from reelcut.project import Project

    monkeypatch.setattr(media, "probe", lambda path: media.ProbeInfo(
        duration=3.0, width=1920, height=1080, rotation=0, fps=30.0, has_audio=True))
    upload = lambda: [("files", ("a.mov", b"x", "video/quicktime"))]   # noqa: E731
    r = client.post("/api/projects", data={"brief": "טיפים לעריכה", "video_type": "tips"}, files=upload()).json()
    assert Project(r["name"]).meta()["video_type"] == TIPS
    assert client.get(f"/api/projects/{r['name']}").json()["video_type"]["name"] == "טיפים"
    r = client.post("/api/projects", data={"brief": "בלי", "video_type": "nope"}, files=upload())
    assert r.status_code == 400 and "סוג הסרטון" in r.json()["detail"]
    r = client.post("/api/projects", data={"brief": "בלי"}, files=upload()).json()
    assert Project(r["name"]).meta()["video_type"] is None


def test_a_reel_s_type_can_be_changed(client, project):
    r = client.put(API + "/settings", json={"video_type": "story"}).json()
    assert r["video_type"]["key"] == "story" and project.meta()["video_type"] == templates.default("story")
    assert client.put(API + "/settings", json={"video_type": "nope"}).status_code == 400
    assert project.meta()["video_type"]["key"] == "story"            # a refused change changes nothing
    assert client.put(API + "/settings", json={"review": False}).status_code == 200
    assert project.meta()["video_type"]["key"] == "story"            # nor does a change of something else
    assert client.put(API + "/settings", json={"video_type": None}).json()["video_type"] is None


def test_a_click_on_the_decisions_page_keeps_the_parts(client, project):
    project.save_current(tips_plan())
    with project.edit_meta() as m:
        m["video_type"] = TIPS
    r = client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 0.4, "end": 2.05}).json()
    assert [s["part"] for s in r["plan"]["segments"]] == ["הטיפים", "הטיפים"]
    r = client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 0.5, "end": 2.0}).json()
    assert [s["part"] for s in r["plan"]["segments"]] == ["פתיחה", "הטיפים", "הטיפים"]


def test_the_creator_s_types_through_the_api(client):
    got = client.get("/api/templates").json()
    assert got["templates"] == got["defaults"] == templates.defaults()
    mine = json.loads(json.dumps(got["templates"]))
    mine[1]["parts"][1]["name"] = "הטריקים"
    mine.append({"key": "vlog", "name": "ולוג", "parts": [{"name": "פתיחה"}, {"name": "היום שלי", "required": False}]})
    r = client.put("/api/templates", json={"templates": mine}).json()
    assert r["templates"][1]["parts"][1]["name"] == "הטריקים" and r["templates"][4]["parts"][1] == {"name": "היום שלי", "about": "", "required": False}
    assert client.get("/api/templates").json()["templates"] == r["templates"]
    for items, why in (([], "לפחות סוג"), ([mine[0], mine[0]], "מזהה"), ([mine[0], {**mine[1], "name": mine[0]["name"]}], "אותו שם"),
                       ([{**mine[0], "parts": []}], "לפחות חלק")):
        r = client.put("/api/templates", json={"templates": items})
        assert r.status_code == 400 and why in r.json()["detail"], r.json()


# ----------------------------------------------------------------------------- the command line
def test_the_command_line_takes_a_type(home, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from reelcut import cli, media
    from reelcut.project import Project

    monkeypatch.setattr(media, "require_ffmpeg", lambda: None)
    monkeypatch.setattr(media, "probe", lambda path: media.ProbeInfo(
        duration=3.0, width=1920, height=1080, rotation=0, fps=30.0, has_audio=True))
    clip = tmp_path / "a.mov"
    clip.write_bytes(b"x")
    run = lambda *args: CliRunner().invoke(cli.app, list(args))   # noqa: E731
    r = run("new", "trip", str(clip), "--brief", "שלושה טיפים", "--type", "טיפים")
    assert r.exit_code == 0, r.output
    assert Project("trip").meta()["video_type"] == TIPS
    r = run("new", "trip2", str(clip), "--brief", "x", "--type", "nope")
    assert r.exit_code == 1 and "tips (טיפים)" in r.output and not Project("trip2").exists
    assert run("new", "plain", str(clip), "--brief", "x").exit_code == 0 and Project("plain").meta()["video_type"] is None
    # all in one: the type goes to the new project too
    for step in ("analyze", "plan", "render"):
        monkeypatch.setattr(cli, step, lambda *a, **k: None)
    r = run("make", "all", str(clip), "--brief", "סקירה", "--type", "review")
    assert r.exit_code == 0, r.output
    assert Project("all").meta()["video_type"]["key"] == "review"
