"""What was decided about every moment of the footage (decisions.py): the guard that leaves nothing
undecided, the operations that take a stretch out, bring it back or switch a take, the first edit as a
choice of moments, and the decisions page through the HTTP API.

All of it on made-up footage: a transcript written by hand (conftest.SPEECH), no Claude, no video."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reelcut import decisions, director
from reelcut.decisions import cut_out, pieces, put_back, settle
from reelcut.edits import Editor
from reelcut.plan import Drop, Dropped, Keep, Selection, Take, TakeChoice, TakeGroup
from reelcut.web import server

from conftest import make_index, make_plan, seg

API = "/api/projects/demo"


def out(plan):
    """The dropped stretches, short: (clip, start, end, kind, uncertain, by)."""
    return [(d.clip_id, d.start, d.end, d.kind, d.uncertain, d.by) for d in plan.dropped]


def cut(plan):
    return [(s.clip_id, s.start, s.end) for s in plan.segments]


def every_word_is_decided(plan, index) -> bool:
    for cid, c in index["clips"].items():
        spans = [(s.start, s.end) for s in plan.segments if s.clip_id == cid] + \
                [(d.start, d.end) for d in plan.dropped if d.clip_id == cid]
        for w in decisions.spoken(c):
            m = (w["start"] + w["end"]) / 2
            if not any(a - 1e-6 <= m <= b + 1e-6 for a, b in spans):
                return False
    return True


@pytest.fixture
def scenes_index(tmp_path):
    """The usual footage, and c3: 12 seconds of the sea without speech, in three scenes."""
    idx = make_index(tmp_path)
    idx["clips"]["c3"] = {**idx["clips"]["c2"], "duration": 12.0, "scene_cuts": [4.0, 8.0]}
    return idx


# ----------------------------------------------------------------------------- the guard
def test_nothing_that_was_said_is_left_without_a_decision(plan, index):
    """The default edit keeps "שלום לכולם, היום" and "איך עורכים רילז", and nobody said anything about the rest."""
    settle(plan, index)
    assert out(plan) == [
        ("c1", 2.05, 3.68, None, True, "auto"),          # "אה אני מראה לכם": nobody decided, so the creator should look
        ("c1", 3.68, 4.7, "silence", False, "auto"),     # the long pause before "איך"
        ("c1", 6.4, 10.0, "silence", False, "auto"),     # and the end of the clip
    ]
    assert every_word_is_decided(plan, index)
    before = plan.model_dump()
    assert settle(plan, index).model_dump() == before    # once whole, it stays as it is


def test_what_is_in_the_reel_is_not_also_out_and_the_creator_wins(plan, index):
    plan.dropped = [
        Dropped(clip_id="c1", start=1.6, end=2.4, kind="filler", reason="מילת מילוי"),      # reaches into the opening
        Dropped(clip_id="c1", start=2.0, end=3.68, kind="weak", reason="חלש", uncertain=True),
        Dropped(clip_id="c1", start=2.4, end=3.0, kind=None, by="creator"),                # the creator took these out
        Dropped(clip_id="c9", start=0, end=1, kind="weak"),                                # a clip that is not there
    ]
    settle(plan, index)
    assert out(plan) == [
        ("c1", 2.05, 2.4, "weak", True, "claude"),       # the later of Claude's two decisions about "אה"
        ("c1", 2.4, 3.0, None, False, "creator"),        # the creator's stays whole
        ("c1", 3.0, 3.68, "weak", True, "claude"),
        ("c1", 3.68, 4.7, "silence", False, "auto"),
        ("c1", 6.4, 10.0, "silence", False, "auto"),
    ]
    assert every_word_is_decided(plan, index)


def test_speech_the_creator_trims_away_by_hand_is_theirs(plan, index):
    settle(plan, index)
    mine = plan.model_copy(deep=True)
    mine.segments[0].end = 1.55                                   # "היום" is no longer in the opening
    mine.segments[2].start = 5.15                                 # nor "איך"
    settle(mine, index, before=plan, who="creator")
    assert ("c1", 1.55, 2.05, None, False, "creator") in out(mine)
    assert ("c1", 4.75, 5.15, None, False, "creator") in out(mine)   # "איך", with the air before it
    assert ("c1", 2.05, 3.68, None, True, "auto") in out(mine)    # what nobody decided about is still nobody's
    # the same trim from Claude, with no word of why: Claude did not decide about it, and the creator should look
    claude = plan.model_copy(deep=True)
    claude.segments[0].end = 1.55
    settle(claude, index)
    assert ("c1", 1.55, 3.68, None, True, "auto") in out(claude)


def test_a_line_said_twice_has_one_take_in_the_reel(index):
    """"שלום לכולם," (0.5-1.5) and "איך עורכים רילז" (4.8-6.3) stand in for two takes of one line."""
    one, two = Take(clip_id="c1", start=0.45, end=1.55), Take(clip_id="c1", start=4.75, end=6.38)
    plan = make_plan([seg(start=4.7, end=6.4)], [], takes=[TakeGroup(line="פתיחה", takes=[one, two], chosen=0, reason="ברור")])
    settle(plan, index)
    g = plan.takes[0]
    assert g.chosen == 1 and g.reason == ""                      # the take that is in the reel is the chosen one
    assert ("c1", 0.45, 1.55, "repeat", False, "auto") in out(plan)   # and the other is a repeat
    assert every_word_is_decided(plan, index)
    # a group with fewer than two takes that exist is no group
    plan.takes = [TakeGroup(line="x", takes=[one, Take(clip_id="c9", start=0, end=1)])]
    assert settle(plan, index).takes == []


def test_footage_without_speech_is_decided_scene_by_scene(scenes_index):
    plan = make_plan([seg(start=0.4, end=2.05), seg("c3", 5.0, 6.5, keep_audio=False, role="broll")], [],
                     dropped=[Dropped(clip_id="c3", start=0.0, end=4.0, kind="weak", reason="מטושטש")],
                     layers=[{"kind": "clip", "clip_id": "c2", "start": 1.0, "end": 3.0, "at": 0.5}])
    settle(plan, scenes_index)
    scenes = [d for d in plan.dropped if d.clip_id in ("c2", "c3")]
    # c3: the first scene Claude dropped, the second is in the reel, the third nobody decided about; c2 is over the picture
    assert [(d.clip_id, d.start, d.end, d.kind, d.uncertain, d.by) for d in scenes] == [
        ("c3", 0.0, 4.0, "weak", False, "claude"), ("c3", 8.0, 12.0, None, True, "auto")]
    assert decisions.scenes(scenes_index["clips"]["c3"]) == [(0.0, 4.0), (4.0, 8.0), (8.0, 12.0)]


# ----------------------------------------------------------------------------- the operations
def test_a_stretch_taken_out_of_the_middle_of_a_segment_and_brought_back(index):
    ed = Editor(make_plan([seg(start=0.4, end=3.65, levels=[{"t": 0.5, "v": 0.2}, {"t": 3.5, "v": 1.0}])],
                          [{"text": "סוף", "start": 2.6, "end": 3.2, "position": "top", "style": "label"}]), index)
    said = ed.run("drop", {"clip_id": "c1", "start": 2.12, "end": 2.28, "kind": "filler", "reason": "אה", "uncertain": False})[0]
    assert "Dropped c1 2.05-2.35" in said and 'said: "אה"' in said    # the cuts move to the edges of the word, with air
    assert cut(ed.plan) == [("c1", 0.4, 2.05), ("c1", 2.35, 3.65)]
    assert ed.plan.overlays[0].start == pytest.approx(2.3)            # the text after it moved earlier with its picture
    ed.settle()
    d = next(x for x in ed.plan.dropped if x.kind == "filler")
    assert (d.start, d.end, d.reason, d.by) == (2.05, 2.35, "אה", "claude")
    # back in: it goes where it was, and the two pieces are one again
    ed.listing()
    said, failed = ed.run("bring_back", {"ids": [ed._mark("d", d)]})
    assert not failed and cut(ed.plan) == [("c1", 0.4, 3.65)] and ed.plan.overlays[0].start == pytest.approx(2.6)
    ed.settle()
    assert not any(x.kind == "filler" for x in ed.plan.dropped)
    # a whole segment asked for goes whole, also one that begins inside a word ("אני", 2.4-2.7)
    ed2 = Editor(make_plan([seg(start=0.4, end=2.05), seg(start=2.55, end=3.65)], []), index)
    said, failed = ed2.run("drop", {"clip_id": "c1", "start": 2.55, "end": 3.65, "kind": "weak", "reason": "", "uncertain": False})
    assert not failed and cut(ed2.plan) == [("c1", 0.4, 2.05)]
    # what Claude cannot do: drop without a reason, take out the whole reel
    assert "`kind`" in ed.run("drop", {"clip_id": "c1", "start": 0.4, "end": 1.0})[0]
    assert "at least one segment" in ed.run("drop", {"clip_id": "c1", "start": 0, "end": 4, "kind": "weak", "reason": "", "uncertain": False})[0]
    assert "d99" in ed.run("bring_back", {"ids": ["d99"]})[0]


def test_a_stretch_brought_back_goes_where_it_was_in_the_footage(index):
    """The reel opens with its payoff ("איך עורכים רילז"), then the greeting: "אה אני מראה לכם" comes back after the greeting."""
    plan = make_plan([seg(start=4.7, end=6.4, role="hook"), seg("c2", 1.0, 3.0, keep_audio=False, role="broll"), seg(start=0.4, end=2.05)], [])
    settle(plan, index)
    unsure = next(d for d in plan.dropped if d.uncertain)
    at = decisions.source_place(plan, index, "c1", unsure.start, unsure.end)
    assert at == 3                                                # after the greeting, not after the opening
    seg_back = put_back(plan, index, "c1", unsure.start, unsure.end)
    assert seg_back is plan.segments[2] and cut(plan)[2] == ("c1", 0.4, 3.68)   # it lengthens the greeting
    # a long shot without speech comes back with its middle three seconds
    sea = put_back(plan, index, "c2", 0.0, 6.0, at=0)
    assert (sea.start, sea.end, sea.keep_audio, sea.role) == (1.5, 4.5, False, "broll")


def test_a_piece_taken_out_by_hand_comes_back_as_it_was(index):
    """The creator clicks the opening out, then back in: it is the opening again, at the start, from the same
    frame (the sliver before its first word, too short to stay on its own, went out with it and comes back)."""
    plan = settle(make_plan(), index)
    before = cut(plan)
    ed = Editor(plan, index, by="creator")
    said, failed = ed.run("drop", {"clip_id": "c1", "start": 0.5, "end": 2.0})
    assert not failed and cut(ed.plan) == before[1:]
    d = next(x for x in ed.plan.dropped if x.by == "creator")
    assert (d.start, d.end, d.role, d.kind) == (0.4, 2.05, "hook", None)   # what was in the reel, and its part there
    ed.settle()
    said, failed = ed.run("bring_back", {"ids": [ed._mark("d", d)]})
    assert not failed and cut(ed.plan) == before and ed.plan.segments[0].role == "hook"
    # an opening that ran on into the footage of the next piece comes back as the opening, not as part of that piece
    ed = Editor(settle(make_plan([seg(start=0.4, end=2.05, role="hook"), seg("c2", 1.0, 3.0, keep_audio=False, role="broll"),
                                  seg(start=2.05, end=3.65, role="payoff")], []), index), index, by="creator")
    ed.run("drop", {"clip_id": "c1", "start": 0.5, "end": 2.0})
    d = next(x for x in ed.plan.dropped if x.by == "creator")
    ed.run("bring_back", {"ids": [ed._mark("d", d)]})
    assert [(s.clip_id, s.start, s.end, s.role) for s in ed.plan.segments] == [
        ("c1", 0.4, 2.05, "hook"), ("c2", 1.0, 3.0, "broll"), ("c1", 2.05, 3.65, "payoff")]
    # the same by hand in the editor: the opening trimmed away remembers that it was the opening
    mine = plan.model_copy(deep=True)
    del mine.segments[0]
    settle(mine, index, before=plan, who="creator")
    assert [(d.start, d.role) for d in mine.dropped if d.by == "creator"] == [(0.45, "hook")]


def test_cut_out_trims_splits_and_removes():
    plan = make_plan([seg(start=0.4, end=3.6), seg("c2", 1.0, 3.0), seg(start=4.7, end=6.4)], [])
    assert cut_out(plan, "c1", 2.0, 2.4) == 1                    # where the stretch was: after the first piece
    assert cut(plan) == [("c1", 0.4, 2.0), ("c1", 2.4, 3.6), ("c2", 1.0, 3.0), ("c1", 4.7, 6.4)]
    assert cut_out(plan, "c1", 3.5, 5.0) == 2                    # the end of one piece and the start of another
    assert cut(plan) == [("c1", 0.4, 2.0), ("c1", 2.4, 3.5), ("c2", 1.0, 3.0), ("c1", 5.0, 6.4)]
    assert cut_out(plan, "c2", 0.0, 6.0) == 2 and len(plan.segments) == 3
    assert cut_out(plan, "c1", 8.0, 9.0) is None


def test_another_take_goes_in_where_the_first_was(index):
    one, two = Take(clip_id="c1", start=0.45, end=1.55), Take(clip_id="c1", start=4.75, end=6.38)
    plan = make_plan([seg(start=0.4, end=2.05, role="hook", reframe="left"), seg("c2", 1.0, 3.0, keep_audio=False, role="broll")], [],
                     takes=[TakeGroup(line="פתיחה", takes=[one, two], chosen=0, reason="ברור")])
    ed = Editor(plan, index, by="creator")
    ed.listing()
    said, failed = ed.run("choose_take", {"id": "g1", "take": 2})
    assert not failed, said
    assert cut(ed.plan) == [("c1", 4.75, 6.38), ("c1", 1.55, 2.05), ("c2", 1.0, 3.0)]   # in the place of the first take
    assert (ed.plan.segments[0].role, ed.plan.segments[0].reframe) == ("hook", "left")     # as the first take was
    g = ed.plan.takes[0]
    assert (g.chosen, g.by, g.reason) == (1, "creator", "")
    ed.settle()
    assert ("c1", 0.45, 1.55, "repeat", False, "creator") in out(ed.plan)
    assert "already" in ed.run("choose_take", {"id": "g1", "take": 2})[0]
    assert ed.run("choose_take", {"id": "g1", "take": 3})[1] is True


# ----------------------------------------------------------------------------- the first edit
def test_the_first_edit_is_a_choice_of_moments(index, monkeypatch):
    sel = Selection(
        reply="בניתי", title="בוקר", concept="איך עורכים", notes="", ig_caption="נסו", hashtags=["רילז"],
        keep=[Keep(clip_id="c1", start=4.75, end=6.35, role="hook", reframe="auto", keep_audio=True, part=None, reason="שורה חזקה"),
              Keep(clip_id="c2", start=1.0, end=3.0, role="broll", reframe="center", keep_audio=True, part=None, reason="ים"),
              Keep(clip_id="c1", start=0.45, end=2.03, role="payoff", reframe="left", keep_audio=True, part=None, reason="סיום"),
              Keep(clip_id="c9", start=0, end=1, role="beat", reframe="auto", keep_audio=True, part=None, reason="לא קיים")],
        dropped=[Drop(clip_id="c1", start=2.05, end=2.35, kind="filler", reason="אה", uncertain=False),
                 Drop(clip_id="c1", start=2.35, end=3.68, kind="off_topic", reason="הקדמה", uncertain=True)],
        takes=[TakeChoice(line="שלום", takes=[Take(clip_id="c1", start=0.45, end=1.55), Take(clip_id="c1", start=4.75, end=6.38)],
                          chosen=1, reason="יותר אנרגיה")])
    seen = {}

    def fake(content, profile_text="", fmt=None, **k):
        seen["fmt"] = fmt
        return sel

    monkeypatch.setattr(director, "_call", fake)
    rev = director.make_plan(index, "רילז על עריכה")
    plan = rev.plan
    assert seen["fmt"] is Selection and rev.changed and rev.reply == "בניתי"
    assert cut(plan) == [("c1", 4.75, 6.35), ("c2", 1.0, 3.0), ("c1", 0.45, 2.03)]      # in order; the clip that is not there is gone
    s0, s1, s2 = plan.segments
    assert s1.keep_audio is False                                 # the sea has no sound
    assert (s0.zoom, s0.transition, s0.look, s2.reframe) == ("none", "cut", "none", "left")   # no polish: every field at its default
    assert plan.overlays == [] and plan.layers == [] and plan.sounds == [] and plan.captions is False   # subtitles too: one switch in the polish
    assert plan.cover_time == pytest.approx(0.8)                 # the middle of the opening
    assert ("c1", 2.05, 2.35, "filler", False, "claude") in out(plan) and ("c1", 2.35, 3.68, "off_topic", True, "claude") in out(plan)
    assert every_word_is_decided(plan, index)
    # the two takes are both in the reel: the one Claude chose stays the chosen one
    assert plan.takes[0].chosen == 1 and plan.takes[0].reason == "יותר אנרגיה"


def test_the_shapes_claude_answers_in_have_no_optional_fields():
    """A structured answer may have only so many optional fields: these have none."""
    from reelcut.plan import HookIdeas

    def optional(schema) -> int:
        n = 0

        def walk(node):
            nonlocal n
            if isinstance(node, dict):
                if node.get("type") == "object" and "properties" in node:
                    n += len(set(node["properties"]) - set(node.get("required", [])))
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(schema)
        return n

    assert optional(Selection.model_json_schema()) == 0 and optional(HookIdeas.model_json_schema()) == 0


# ----------------------------------------------------------------------------- the decisions page
def test_the_page_shows_the_footage_in_the_order_it_was_filmed(index):
    one, two = Take(clip_id="c1", start=0.45, end=1.55), Take(clip_id="c1", start=4.75, end=6.38)
    plan = make_plan([seg("c2", 1.0, 3.0, keep_audio=False, role="broll"), seg(start=4.7, end=6.4, role="hook")], [],
                     takes=[TakeGroup(line="פתיחה", takes=[one, two], chosen=1, reason="ברור")],
                     dropped=[Dropped(clip_id="c1", start=2.05, end=2.35, kind="filler", reason="אה")])
    view = pieces(plan, index)
    c1, c2 = view["clips"]
    rows = [(x["type"], x.get("text"), x.get("status"), x.get("kind")) for x in c1["items"]]
    assert rows == [
        ("takes", None, None, None),                             # the line said twice, where it was first said
        ("piece", "היום", "unsure", None),                       # nobody decided about it
        ("piece", "אה", "out", "filler"),
        ("piece", "אני מראה לכם", "unsure", None),
        ("piece", "", "out", "silence"),                         # the long pause
        ("piece", "", "out", "silence"),                         # the end of the clip
    ]
    assert view["takes"][0]["chosen"] == 1 and [t["in_reel"] for t in view["takes"][0]["takes"]] == [False, True]
    assert view["takes"][0]["takes"][0]["text"] == "שלום לכולם,"
    assert [(x["status"], x["seg"]) for x in c2["items"]] == [("in", 0)] and not c2["speech"]
    assert view["counts"] == {"in": 1, "out": 1, "unsure": 2, "takes": 1}
    assert plan.dropped == [Dropped(clip_id="c1", start=2.05, end=2.35, kind="filler", reason="אה")]   # the page settles a copy


# ----------------------------------------------------------------------------- through the HTTP API
@pytest.fixture
def client(project):
    server.JOBS.clear()
    yield TestClient(server.app, base_url="http://127.0.0.1:8765")
    server.JOBS.clear()


def test_a_click_on_the_page_takes_a_stretch_out_or_brings_it_back(client, project):
    view = client.get(API + "/decisions").json()
    first = view["clips"][0]["items"][0]
    assert (first["text"], first["status"]) == ("שלום לכולם, היום", "in")
    r = client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 1.6, "end": 2.0}).json()   # "היום"
    plan = project.plan()
    assert cut(plan)[0] == ("c1", 0.4, 1.55) and ("c1", 1.55, 2.05, None, False, "creator") in out(plan)
    assert r["plan"]["segments"][0]["end"] == 1.55 and r["render_key"] == project.render_key()
    assert [x["text"] for x in r["decisions"]["clips"][0]["items"][:2]] == ["שלום לכולם,", "היום"]
    assert len(project.versions()) == 1                          # a click is saved like a change by hand, not a version
    # and back: "היום" and the unsure stretch after it, one at a time
    client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 1.6, "end": 2.0})
    client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 2.1, "end": 3.6})
    assert cut(project.plan())[0] == ("c1", 0.4, 3.68)
    assert client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 2.1, "end": 3.6}).status_code == 404
    assert client.post(API + "/decide", json={"op": "go"}).status_code == 400
    # the whole reel cannot go, and while Claude edits nothing changes
    for a, b in ((0.4, 3.68), (4.7, 6.4)):
        client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": a, "end": b})
    r = client.post(API + "/decide", json={"op": "out", "clip_id": "c2", "start": 1.0, "end": 3.0})
    assert r.status_code == 400 and "לפחות קטע אחד" in r.json()["detail"]
    server.JOBS["demo"] = server.Job("demo", "revise")
    assert client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 0.5, "end": 0.9}).status_code == 409


def test_a_click_brings_back_only_the_piece_that_was_clicked(client, project):
    """Claude took a long stretch out in one go. A click on one line of it brings back that line alone (with a
    little air), and the rest stays out with Claude's reason; the same for one scene of footage without speech."""
    idx = project.index()
    idx["clips"]["c2"]["scene_cuts"] = [2.0, 4.0]
    project.save_index(idx)
    plan = make_plan([seg("c1", 0.4, 2.05, role="hook")], [],
                     dropped=[Dropped(clip_id="c1", start=2.05, end=6.4, kind="off_topic", reason="לא קשור", by="claude"),
                              Dropped(clip_id="c2", start=0.0, end=6.0, kind="weak", reason="חשוך", by="claude")])
    project.save_current(settle(plan, idx))
    rows = lambda: [(x["text"], x["status"]) for x in client.get(API + "/decisions").json()["clips"][0]["items"]]
    assert ("אה אני מראה לכם", "out") in rows() and ("איך עורכים רילז", "out") in rows()
    assert client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 4.8, "end": 6.3}).status_code == 200
    plan = project.plan()
    assert cut(plan) == [("c1", 0.4, 2.05), ("c1", 4.75, 6.4)]      # with a little air, up to where the stretch ended
    assert ("c1", 2.05, 4.75, "off_topic", False, "claude") in out(plan) and plan.dropped[0].reason == "לא קשור"
    assert ("אה אני מראה לכם", "out") in rows() and ("איך עורכים רילז", "in") in rows()
    # a scene: that scene, not the middle of the whole clip
    client.post(API + "/decide", json={"op": "in", "clip_id": "c2", "start": 0.0, "end": 2.0})
    scenes = [(x["start"], x["status"]) for x in client.get(API + "/decisions").json()["clips"][1]["items"]]
    assert scenes == [(0.0, "in"), (2.0, "out"), (4.0, "out")]
    assert ("c2", 0.0, 2.0) in cut(project.plan())


def test_a_save_from_the_editor_keeps_the_decisions(client, project):
    client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 1.6, "end": 2.0})
    stale = make_plan().model_dump()                             # the editor's copy, from before the click
    stale["segments"][2]["end"] = 5.75                           # and a trim by hand: "רילז" is out
    client.put(API + "/plan", json=stale)
    plan = project.plan()
    assert ("c1", 5.75, 6.38, None, False, "creator") in out(plan)
    assert ("c1", 1.55, 2.05, None, False, "creator") not in out(plan)   # the editor's copy had "היום" in: it is in again
    assert cut(plan)[0] == ("c1", 0.4, 2.05)


def test_choosing_a_take_on_the_page(client, project):
    plan = project.plan()
    plan.takes = [TakeGroup(line="פתיחה", takes=[Take(clip_id="c1", start=0.45, end=1.55), Take(clip_id="c1", start=2.35, end=3.68)],
                            chosen=0, reason="ברור")]
    project.save_current(plan)
    assert client.post(API + "/decide", json={"op": "take", "group": 0, "take": 2}).status_code == 200
    plan = project.plan()
    assert plan.takes[0].chosen == 1 and plan.takes[0].by == "creator"
    assert cut(plan)[:2] == [("c1", 2.35, 3.68), ("c1", 1.55, 2.05)]    # the other take, where the first one was
    assert ("c1", 0.45, 1.55, "repeat", False, "creator") in out(plan)
    assert client.post(API + "/decide", json={"op": "take", "group": 4, "take": 1}).status_code == 404


def test_an_old_edit_shows_its_decisions_too(client, project, tmp_path):
    """An edit made before there were decisions: nothing is stored about what is out, and the page shows it all the same."""
    assert project.plan().dropped == []
    view = client.get(API + "/decisions").json()
    assert view["counts"]["unsure"] == 1 and len(view["dropped"]) == 3
    assert client.get("/api/projects/nothing/decisions").status_code == 404
    assert Path(project.plan_path).exists()



def _pauses(client):
    view = client.get(API + "/decisions").json()
    return [(x["status"], x["start"], x["end"], x.get("role")) for x in view["clips"][0]["items"]
            if x["type"] == "piece" and x["unit"] == "pause"], view["counts"]["in"]


def test_a_pause_brought_back_has_a_row_and_goes_out_again(client, project):
    """A pause between words that the creator brings back is in the reel, and it has a row of its own: the
    creator sees where it went and takes it out again with one click. Next to a piece of the reel it lengthens
    that piece; with nothing next to it, it is a piece of its own (a "בי-רול" on the reel bar) and counts as one."""
    assert _pauses(client) == ([("out", 3.6, 4.7, None), ("out", 6.4, 10.0, None)], 3)
    client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 3.6, "end": 4.7})
    assert cut(project.plan())[2] == ("c1", 3.68, 6.4)          # "איך עורכים רילז" starts with the pause now
    assert _pauses(client) == ([("in", 3.68, 4.8, "payoff"), ("out", 6.4, 10.0, None)], 3)   # listed, and not a piece of its own
    client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 3.68, "end": 4.8})
    assert cut(project.plan())[2] == ("c1", 4.75, 6.4)          # the pause goes, and "איך" keeps its air
    assert _pauses(client)[0][0] == ("out", 3.6, 4.75, None)
    # with nothing of the reel next to it
    plan = make_plan([seg("c1", 0.4, 2.05, role="hook"), seg("c2", 1.0, 3.0, keep_audio=False, role="broll")], [],
                     dropped=[Dropped(clip_id="c1", start=2.05, end=3.68, kind="weak", reason="חלש"),
                              Dropped(clip_id="c1", start=4.75, end=6.4, kind="off_topic", reason="לא קשור")])
    project.save_current(settle(plan, project.index()))
    assert _pauses(client) == ([("out", 3.6, 4.8, None), ("out", 6.3, 10.0, None)], 2)
    client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 3.6, "end": 4.8})
    assert ("c1", 3.68, 4.75) in cut(project.plan())
    assert _pauses(client) == ([("in", 3.68, 4.75, "broll"), ("out", 6.3, 10.0, None)], 3)
    client.post(API + "/decide", json={"op": "out", "clip_id": "c1", "start": 3.68, "end": 4.75})
    assert cut(project.plan()) == [("c1", 0.4, 2.05), ("c2", 1.0, 3.0)] and _pauses(client)[1] == 2


def test_a_pause_inside_a_stretch_out_of_the_reel_goes_with_its_words(index):
    """A stretch Claude took out with words in it is one decision: the pauses inside it are not more rows to
    look at, and they are not counted."""
    plan = make_plan([seg("c1", 0.4, 2.05, role="hook"), seg("c2", 1.0, 3.0, keep_audio=False, role="broll")], [],
                     dropped=[Dropped(clip_id="c1", start=2.05, end=6.4, kind="off_topic", reason="לא קשור", uncertain=True)])
    view = pieces(plan, index)
    rows = [(x["unit"], x["status"], x["text"]) for x in view["clips"][0]["items"]]
    assert rows == [("speech", "in", "שלום לכולם, היום"), ("speech", "unsure", "אה אני מראה לכם"),
                    ("speech", "unsure", "איך עורכים רילז"), ("pause", "out", "")]   # the end of the clip, a decision of its own
    assert view["counts"] == {"in": 2, "out": 0, "unsure": 2, "takes": 0}


def test_whatever_plays_in_the_reel_has_a_row(scenes_index):
    """Two pieces from one scene of the sea: the scene's row is about the first, and the second gets a row of its
    own, in the order filmed, so it can be found and taken out."""
    plan = make_plan([seg("c1", 0.4, 2.05, role="hook"), seg("c3", 4.5, 5.5, keep_audio=False, role="broll"),
                      seg("c3", 6.5, 7.5, keep_audio=False, role="broll")], [])
    items = pieces(plan, scenes_index)["clips"][2]["items"]
    assert [(x["start"], x["end"], x["status"], x.get("seg")) for x in items] == [
        (0.0, 4.0, "unsure", None), (4.0, 8.0, "in", 1), (6.5, 7.5, "in", 2), (8.0, 12.0, "unsure", None)]


def test_keep_out_says_the_creator_looked(client, project):
    """"להשאיר בחוץ" on a piece nobody decided about: it stays out, as the creator's decision, and the
    question mark goes. On a piece that is not "not sure" there is nothing to do."""
    view = client.get(API + "/decisions").json()
    assert view["counts"]["unsure"] == 1
    assert client.post(API + "/decide", json={"op": "keep", "clip_id": "c1", "start": 2.1, "end": 3.6}).status_code == 200
    assert ("c1", 2.05, 3.68, None, False, "creator") in out(project.plan())
    view = client.get(API + "/decisions").json()
    row = next(x for x in view["clips"][0]["items"] if x["type"] == "piece" and x["text"] == "אה אני מראה לכם")
    assert (row["status"], row["by"]) == ("out", "creator") and view["counts"]["unsure"] == 0
    assert cut(project.plan()) == [("c1", 0.4, 2.05), ("c2", 1.0, 3.0), ("c1", 4.7, 6.4)]   # nothing in the reel moved
    assert client.post(API + "/decide", json={"op": "keep", "clip_id": "c1", "start": 2.1, "end": 3.6}).status_code == 404


def test_a_piece_claude_was_not_sure_about_left_out_is_still_claudes(client, project):
    """Claude took "אה" out, not sure. Left out by the creator, it stays Claude's decision with its reason, only
    sure now; brought back later, that is still a change to what Claude decided, and the creator is asked why."""
    plan = project.plan()
    plan.dropped = [Dropped(clip_id="c1", start=2.05, end=2.35, kind="filler", reason="אה", uncertain=True)]
    project.save_current(settle(plan, project.index()))
    assert client.post(API + "/decide", json={"op": "keep", "clip_id": "c1", "start": 2.1, "end": 2.3}).status_code == 200
    assert ("c1", 2.05, 2.35, "filler", False, "claude") in out(project.plan())
    r = client.post(API + "/decide", json={"op": "in", "clip_id": "c1", "start": 2.1, "end": 2.3}).json()
    assert r["ask"] and r["ask"]["op"] == "in"
