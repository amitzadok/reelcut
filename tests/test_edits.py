"""Changes to an edit that exists: Claude names them as operations (edits.py) and nothing else moves.

The operations are tried on a small plan, one at a time; then the whole way through director.py,
with a stand-in for the API that answers with tool calls."""
import json
from types import SimpleNamespace

import pytest

from reelcut import decisions, director
from reelcut.director import _ACCOUNT, _SELECT, MAX_ROUNDS, SYSTEM, SYSTEM_EDIT, review_plan, revise_plan, sanitize
from reelcut.edits import LISTS, PHOTO_ZOOM, TOOLS, Editor
from reelcut.plan import MAX_LAYERS, EditPlan, Layer, Segment, Sound, TextOverlay

from conftest import make_plan, seg

SOUNDS = {"whoosh.m4a": 0.8, "voice.m4a": 12.0}   # the sounds of the project, and how long each is
WORD = [{"t": 0.93, "v": 1.0}, {"t": 1.05, "v": 1.25}, {"t": 1.5, "v": 1.25}, {"t": 1.7, "v": 1.0}]   # a zoom on "לכולם,"


def layer(**kw) -> dict:
    return {"kind": "clip", "clip_id": "c2", "start": 1.0, "end": 3.0, "at": 0.0, **kw}


def ok(ed: Editor, name: str, **args) -> str:
    text, failed = ed.run(name, args)
    assert not failed, text
    return text


def bad(ed: Editor, name: str, **args) -> str:
    """An operation that cannot be carried out says why, and leaves the edit exactly as it was."""
    before, done = ed.plan.model_dump(), ed.done
    text, failed = ed.run(name, args)
    assert failed, text
    assert ed.plan.model_dump() == before and ed.done == done
    return text


def ids(ed: Editor) -> list:
    return [ed._id(s) for s in ed.plan.segments]


def points(s) -> list:
    return [x for p in s.levels for x in (p.t, p.v)]


def zooms(s) -> list:
    return [x for p in s.zooms for x in (p.t, p.v)]


# ----------------------------------------------------------------------------- what is not named stays
def test_only_what_claude_names_changes(index):
    """The reason for operations: an edit full of the creator's own work (a cut inside a word, zoom points, a fade
    drawn on a shot's sound, a text dragged and coloured, a layer, a sound, the music, the voice clean-up) comes
    out of a change with everything but the named field exactly as it was."""
    mine = sanitize(make_plan(
        [seg("c1", 0.7, 2.05, role="hook", zoom="keys", zooms=WORD, zoom_x=0.3),
         seg("c2", 1.0, 3.0, role="broll", keep_audio=False, transition="fade", transition_duration=0.4),
         seg("c1", 4.7, 6.0, role="payoff", levels=[{"t": 4.7, "v": 0}, {"t": 5.2, "v": 1}], zoom="punch", zoom_amount=2.2, zoom_x=0.3, zoom_y=0.8)],
        [{"text": "כותרת", "start": 0, "end": 1.2, "position": "top", "style": "hook", "x": 0.3, "y": 0.62, "size": 1.4, "color": "#FFE500"}],
        layers=[layer(at=3.4, end=2.0)], sounds=[{"file": "whoosh.m4a", "at": 1.35}],
        music_start=12.5, music_levels=[{"t": 2.0, "v": 0.3}], clean_voice=True), index, snap=False, sounds=SOUNDS)
    decisions.settle(mine, index)                                 # what is out of the reel is listed, as it is in a saved edit
    ed = Editor(mine, index, sounds=SOUNDS)
    ok(ed, "edit_segments", ids=["s2"], look="warm")
    want = mine.model_dump()
    want["segments"][1]["look"] = "warm"
    assert ed.plan.model_dump() == want
    assert mine.segments[1].look == "none"                       # the plan the editor was given is not touched
    # the same field on every segment: still no cut moves, although two of them are inside words
    ok(ed, "edit_segments", ids=["all"], look="cool")
    for s in want["segments"]:
        s["look"] = "cool"
    assert ed.plan.model_dump() == want
    # and what the reel as a whole has: one switch named, one switch set
    ok(ed, "edit_reel", even_voice=True)
    want["even_voice"] = True
    assert ed.plan.model_dump() == want and ed.done == 3


def test_a_cut_claude_sets_leaves_words_whole_and_the_creators_cuts_stay(index):
    ed = Editor(make_plan([seg(start=0.7, end=1.3)], []), index)      # both cuts inside a word, put there by hand
    s = ed.plan.segments[0]
    ok(ed, "edit_segments", ids=["s1"], end=1.8)
    assert s.start == 0.7                                             # not named: exactly where it was
    assert s.end == pytest.approx(2.08)                               # named, inside "היום": moved to the word's end
    ok(ed, "edit_segments", ids=["s1"], start=0.7, volume=0.5)        # the in-point as it is, named again, is no new cut
    assert s.start == 0.7 and s.volume == 0.5
    ok(ed, "edit_segments", ids=["s1"], start=1.2)
    assert s.start == pytest.approx(1.0)                              # before "לכולם," (1.05)
    # a shot whose sound is not heard is cut where Claude says
    quiet = Editor(make_plan([seg(start=0.7, end=1.3, keep_audio=False)], []), index)
    ok(quiet, "edit_segments", ids=["s1"], end=1.8)
    assert quiet.plan.segments[0].end == 1.8
    # values out of range are brought in, as in any plan
    ok(quiet, "edit_segments", ids=["s1"], end=99, speed=7, volume=9, transition_duration=5)
    q = quiet.plan.segments[0]
    assert (q.end, q.speed, q.volume, q.transition_duration) == (10.0, 2.0, 2.0, 1.5)


def test_level_points_and_zoom_change_only_when_named(index):
    zoom = lambda s: (s.zoom, s.zoom_amount, s.zoom_x, s.zoom_y)  # noqa: E731
    fade = [{"t": 4.7, "v": 0.0}, {"t": 5.2, "v": 1.0}]
    ed = Editor(make_plan([seg(start=0.4, end=2.05), seg(start=4.7, end=6.4, levels=fade, zoom="punch", zoom_amount=2.2, zoom_x=0.3, zoom_y=0.8)], []), index)
    s = ed.plan.segments[1]
    ok(ed, "edit_segments", ids=["s2"], end=5.75)                     # a trim says nothing about the sound or the zoom
    assert points(s) == pytest.approx([4.7, 0, 5.2, 1]) and zoom(s) == ("punch", 2.2, 0.3, 0.8)
    ok(ed, "edit_segments", ids=["s2"], zoom="in")                    # another kind of zoom, on the point the creator chose
    assert zoom(s) == ("in", 2.2, 0.3, 0.8)
    ok(ed, "edit_segments", ids=["s2"], zoom_amount=1.4, zoom_y=0.5)
    assert zoom(s) == ("in", 1.4, 0.3, 0.5)
    ok(ed, "edit_segments", ids=["s2"], levels=[{"t": 5.0, "v": 0.5}])  # new points replace the old ones
    assert points(s) == pytest.approx([5.0, 0.5])
    ok(ed, "edit_segments", ids=["s2"], levels=[], zoom="none")       # and an empty list takes them away
    assert s.levels == [] and s.zoom == "none"
    assert ed.plan.segments[0].model_dump() == make_plan([seg(start=0.4, end=2.05)], []).segments[0].model_dump()


def test_zoom_points_stay_until_the_zoom_of_their_shot_is_named(index):
    flat = [x for p in WORD for x in (p["t"], p["v"])]
    mine = sanitize(make_plan([seg(start=0.4, end=3.2, zoom="keys", zooms=WORD, zoom_x=0.3, keep_audio=False), seg(start=4.7, end=6.4)], []), index, snap=False)
    ed = Editor(mine, index)
    s = ed.plan.segments[0]
    ok(ed, "edit_segments", ids=["s1"], end=2.05, look="warm")        # shorter: the points stay, and where the zoom closes in
    assert s.zoom == "keys" and zooms(s) == pytest.approx(flat) and (s.zoom_amount, s.zoom_x) == (1.25, 0.3)
    ok(ed, "edit_segments", ids=["s1"], end=1.3)                      # cut into the word: the zoom that is seen in what is left
    assert zooms(s) == pytest.approx([0.93, 1, 1.05, 1.25, 1.3, 1.25])
    ok(ed, "edit_segments", ids=["s1"], end=3.2, zooms=[{"t": 1.6, "v": 1}, {"t": 2.0, "v": 1.5}])   # new points replace them
    assert s.zoom == "keys" and zooms(s) == pytest.approx([1.6, 1, 2.0, 1.5]) and s.zoom_amount == 1.5
    ok(ed, "edit_segments", ids=["s1"], zoom="punch")                 # a plain zoom has no points
    assert (s.zoom, s.zooms) == ("punch", [])
    # points given for a shot that had no zoom make it a zoom drawn with points
    ok(ed, "edit_segments", ids=["s2"], zooms=[{"t": 5.08, "v": 1}, {"t": 5.2, "v": 1.3}, {"t": 5.7, "v": 1.3}, {"t": 5.9, "v": 1}])
    assert ed.plan.segments[1].zoom == "keys" and len(ed.plan.segments[1].zooms) == 4
    # a wide shot shown whole has no zoom, whoever asks
    ok(ed, "edit_segments", ids=["s2"], reframe="fit")
    assert (ed.plan.segments[1].reframe, ed.plan.segments[1].zoom, ed.plan.segments[1].zooms) == ("fit", "none", [])


# ----------------------------------------------------------------------------- what follows its picture
def test_layers_texts_and_the_cover_follow_the_picture_under_them(index):
    old = sanitize(make_plan(layers=[layer(at=3.55, end=2.0), layer(at=0.6, end=1.6),
                                     {"kind": "image", "image": "logo.png", "at": 0, "end": 600}], cover_time=3.5),
                   index, snap=False, images=["logo.png"])
    assert old.layers[2].out_duration() == pytest.approx(old.duration())
    ed = Editor(old, index, images=["logo.png"])
    # half a second off the opening and a longer ending; not a word about layers, texts or the cover
    ok(ed, "edit_segments", ids=["s1"], start=0.97)
    said = ok(ed, "edit_segments", ids=["s3"], end=7.4)
    assert "s3: c1 4.70-7.40, on the reel" in said
    new = ed.plan
    cut = new.segments[0].start - 0.4
    assert cut == pytest.approx(0.57) and new.duration() > old.duration()
    assert new.layers[0].at == pytest.approx(3.55 - cut, abs=0.002)        # still 0.3s into the third shot
    assert new.layers[1].at == pytest.approx(0.6 - cut, abs=0.002)         # still on the same words of the opening
    logo = new.layers[2]
    assert logo.at == 0 and logo.out_duration() == pytest.approx(new.duration())   # a logo over the whole reel stays over all of it
    # the opening text starts with the reel as before; the closing one is on the same frames of the last shot
    assert [(o.start, o.end) for o in new.overlays] == [(0.0, 1.5), (pytest.approx(4.0 - cut), pytest.approx(4.9 - cut))]
    assert new.cover_time == pytest.approx(3.5 - cut)                      # the cover is the same frame of the same shot
    # a layer Claude moves is put where it says: by the footage under it, or by the second of the reel
    ok(ed, "edit_layers", ids=["l1"], over_clip="c2", over_time=2.0)
    assert new.layers[0].at == pytest.approx(new.timeline()[1][0] + 1.0) and new.layers[0].over_clip is None
    ok(ed, "edit_layers", ids=["l1"], at=1.0)
    assert new.layers[0].at == 1.0


def test_sounds_and_the_music_follow_the_picture_under_them(index):
    at = lambda p: [(s.at, s.volume) for s in p.sounds]  # noqa: E731
    mine = sanitize(make_plan(sounds=[{"file": "whoosh.m4a", "at": 1.65}, {"file": "whoosh.m4a", "at": 3.6, "volume": 0.5}]),
                    index, snap=False, sounds=SOUNDS)
    ed = Editor(mine, index, sounds=SOUNDS)
    ok(ed, "edit_segments", ids=["s1"], end=1.55)                     # half a second off the first shot
    assert at(ed.plan) == [(1.15, 1.0), (3.1, 0.5)]                   # each sound still on its picture
    ok(ed, "edit_sounds", ids=["a2"], at=2.0)                         # one Claude moves stays where it put it
    assert at(ed.plan) == [(1.15, 1.0), (2.0, 0.5)]
    ok(ed, "remove", ids=["a1", "a2"])
    assert ed.plan.sounds == []

    # the music: lowered under the second shot, the song started where the creator chose
    pts = lambda p: [(q.t, q.v) for q in p.music_levels]  # noqa: E731
    two = [seg(start=0.4, end=2.4, keep_audio=False), seg(start=4.0, end=6.0)]
    mine = make_plan(two, [], music_start=12.5, music_levels=[{"t": 1.8, "v": 1.0}, {"t": 2.2, "v": 0.3}, {"t": 4.0, "v": 0.3}])
    ed = Editor(mine, index)
    ok(ed, "edit_segments", ids=["s1"], end=1.9)
    assert ed.plan.music_start == 12.5 and pts(ed.plan) == [(1.5, 1.0), (1.7, 0.3), (3.5, 0.3)]
    ok(ed, "edit_reel", music_start=30, music_levels=[])             # what Claude does say about the music is what counts
    assert ed.plan.music_start == 30 and ed.plan.music_levels == []


def test_a_text_keeps_the_place_and_the_look_the_creator_gave_it(index):
    look = lambda o: (o.x, o.y, o.size, o.color, o.box, o.font)  # noqa: E731
    text = {"text": "כותרת", "start": 0, "end": 1.5, "position": "top", "style": "hook"}
    mine = make_plan(overlays=[{**text, "x": 0.3, "y": 0.62, "size": 1.4, "color": "#FFE500"}, {**text, "text": "עקבו", "position": "bottom", "style": "cta"}])
    ed = Editor(mine, index)
    t1 = ed.plan.overlays[0]
    ok(ed, "edit_texts", ids=["t1"], end=1.2, text="כותרת קצרה")       # retimed and reworded: the place and the look stay
    assert (t1.text, t1.end) == ("כותרת קצרה", 1.2) and look(t1) == (0.3, 0.62, 1.4, "#FFE500", None, None)
    ok(ed, "edit_texts", ids=["t1"], size=0.8, x=0.5, y=0.2)
    assert look(t1) == (0.5, 0.2, 0.8, "#FFE500", None, None)
    ok(ed, "edit_texts", ids=["t1"], position="center")               # sent to a fixed place: it lets go of where it was dragged
    assert look(t1) == (None, None, 0.8, "#FFE500", None, None) and t1.position == "center"
    said = ok(ed, "add_text", text="חדש", start=2.0, end=3.0, position="top", style="label")
    assert "t3" in said and look(ed.plan.overlays[2]) == (None, None, 1.0, None, None, None)   # a new text starts plain
    ok(ed, "edit_texts", ids=["t3"], x=1.7, y=-3, size=40, color="red")   # values that cannot be drawn are put right
    assert look(ed.plan.overlays[2]) == (0.98, 0.02, 3.0, None, None, None)
    assert ed.plan.overlays[1].model_dump() == mine.overlays[1].model_dump()
    assert "never be on screen" in bad(ed, "add_text", text="מאוחר", start=40, end=42, position="top", style="label")


# ----------------------------------------------------------------------------- the order of the segments
def test_a_new_segment_goes_where_claude_says_and_the_rest_moves_along(plan, index):
    ed = Editor(plan, index)
    new = dict(clip_id="c2", start=4.0, end=5.0, role="broll", reframe="center", keep_audio=False, speed=1.0, reason="הים")
    said = ok(ed, "add_segment", **new, after="s1")
    assert "s4: c2 4.00-5.00, on the reel 1.65-2.65" in said and ids(ed) == ["s1", "s4", "s2", "s3"]
    assert ed.plan.duration() == pytest.approx(plan.duration() + 1.0)
    assert [(o.start, o.end) for o in ed.plan.overlays] == [(0.0, 1.5), (5.0, 5.9)]    # the closing text is still on the last shot
    ok(ed, "add_segment", **new, after="start")
    ok(ed, "add_segment", **{**new, "start": 0.7, "end": 1.3, "clip_id": "c1", "keep_audio": True}, after="end")
    assert ids(ed) == ["s5", "s1", "s4", "s2", "s3", "s6"]
    last = ed.plan.segments[-1]
    assert (last.start, last.end) == (pytest.approx(0.45), pytest.approx(1.58))        # Claude's cuts, moved out of the words
    assert "after" in bad(ed, "add_segment", **new)                                   # it has to say where
    assert "s9" in bad(ed, "add_segment", **new, after="s9")
    assert "c7" in bad(ed, "add_segment", **{**new, "clip_id": "c7"}, after="end")
    assert "6.00s long" in bad(ed, "add_segment", **{**new, "start": 8.0, "end": 9.0}, after="end")
    assert "Field required" in bad(ed, "add_segment", clip_id="c2", start=0, end=1, after="end")


def test_a_photo_claude_adds_moves_slowly(index):
    index["clips"]["c3"] = {**index["clips"]["c2"], "photo": True, "duration": 60.0}
    ed = Editor(make_plan(), index)
    new = dict(clip_id="c3", start=0, end=2.5, role="beat", reframe="auto", keep_audio=False, speed=1.0, reason="תמונה", after="end")
    ok(ed, "add_segment", **new)                                      # not a word about its zoom: a slow push-in
    ok(ed, "add_segment", **new, zoom="out", zoom_amount=1.2)         # what Claude says counts
    ok(ed, "add_segment", **new, zoom="none")                         # also when it wants the photo to stand still
    assert [(s.zoom, s.zoom_amount) for s in ed.plan.segments[3:]] == [("in", PHOTO_ZOOM), ("out", 1.2), ("none", 1.15)]
    ok(ed, "edit_segments", ids=["s6"], end=3.0)                      # and a photo the creator stilled stays still through a change
    assert ed.plan.segments[5].zoom == "none"


def test_a_segment_is_cut_in_two_and_a_filler_word_taken_out(index):
    fade = [{"t": 1.0, "v": 0.2}, {"t": 3.0, "v": 1.0}]
    mine = sanitize(make_plan([seg(start=0.4, end=3.6, levels=fade, zoom="keys", zooms=WORD, transition="fade"), seg("c2", 1.0, 3.0, keep_audio=False)],
                              [{"text": "סוף", "start": 3.4, "end": 4.4, "position": "top", "style": "label"}]), index, snap=False)
    ed = Editor(mine, index)
    whole = ed.plan.segments[0].model_copy(deep=True)
    said = ok(ed, "split_segment", id="s1", at=2.05)
    assert "s1: c1 0.40-2.05" in said and "s3: c1 2.05-3.60" in said and ids(ed) == ["s1", "s3", "s2"]
    a, b = ed.plan.segments[:2]
    assert (a.transition, b.transition) == ("cut", "fade")            # the halves play on as one; the fade stays after the second
    assert ed.plan.duration() == pytest.approx(mine.duration())
    for half in (a, b):                                               # what is heard and seen in each half is what was there
        for t in (half.start, (half.start + half.end) / 2, half.end):
            assert half.level_at(t) == pytest.approx(whole.level_at(t), abs=1e-3)
            assert half.zoom_at(0, t) == pytest.approx(whole.zoom_at(0, t), abs=1e-3)
    assert zooms(b) == [] or all(p.t >= 2.05 for p in b.zooms)
    # the filler "אה" (2.1-2.3) goes: the second half starts after it, and the text after it moves earlier with its shot
    ok(ed, "edit_segments", ids=["s3"], start=2.35)
    assert b.start == 2.35 and ed.plan.duration() == pytest.approx(mine.duration() - 0.3)
    assert [(o.start, o.end) for o in ed.plan.overlays] == [(pytest.approx(3.1), pytest.approx(4.1))]
    assert "between 0.55 and 1.90" in bad(ed, "split_segment", id="s1", at=2.0)
    assert "`at`" in bad(ed, "split_segment", id="s1")


def test_a_segment_moves_with_what_is_over_it(index):
    mine = sanitize(make_plan(layers=[layer(at=3.55, end=2.0)], sounds=[{"file": "whoosh.m4a", "at": 3.25}]), index, snap=False, sounds=SOUNDS)
    ed = Editor(mine, index, sounds=SOUNDS)
    said = ok(ed, "move_segment", id="s3", after="start")
    assert ids(ed) == ["s3", "s1", "s2"] and "s3: c1 4.70-6.40, on the reel 0.00-1.70" in said
    starts = [st for st, _ in ed.plan.timeline()]
    assert [(o.text, o.start) for o in ed.plan.overlays] == [("פתיחה", pytest.approx(starts[1])), ("עקבו", pytest.approx(0.75))]
    assert ed.plan.layers[0].at == pytest.approx(0.3) and ed.plan.sounds[0].at == 0.0
    ok(ed, "move_segment", id=" S3", after="S2 ")                      # an id is an id, however it is typed
    assert ids(ed) == ["s1", "s2", "s3"]
    assert "after itself" in bad(ed, "move_segment", id="s1", after="s1")
    assert "s8" in bad(ed, "move_segment", id="s1", after="s8")


def test_what_sat_on_a_removed_segment_goes_with_it(index):
    mine = sanitize(make_plan(overlays=[{"text": "פתיחה", "start": 0.0, "end": 1.5, "position": "top", "style": "hook"},
                                        {"text": "ים", "start": 1.9, "end": 3.0, "position": "center", "style": "label"},
                                        {"text": "עקבו", "start": 4.0, "end": 4.9, "position": "bottom", "style": "cta"}],
                              layers=[layer(clip_id="c1", start=7.0, end=8.0, at=2.0), layer(at=3.55, end=2.0)],
                              sounds=[{"file": "whoosh.m4a", "at": 1.7}, {"file": "voice.m4a", "kind": "voice", "at": 0.2, "end": 4.0}]),
                    index, snap=False, sounds=SOUNDS)
    ed = Editor(mine, index, sounds=SOUNDS)
    said = ok(ed, "drop", clip_id="c2", start=1.0, end=3.0, kind="off_topic", reason="לא קשור", uncertain=False)
    assert said.startswith("Dropped c2 1.00-3.00 as d") and all(x in said for x in ("t2 (a text)", "l1 (a layer)", "a1 (a sound)"))
    new = ed.plan
    assert ids(ed) == ["s1", "s3"] and new.duration() == pytest.approx(1.65 + 1.7)
    assert [o.text for o in new.overlays] == ["פתיחה", "עקבו"] and new.overlays[1].start == pytest.approx(1.65 + 0.75)
    assert [(x.clip_id, x.at) for x in new.layers] == [("c2", pytest.approx(1.65 + 0.3))]
    assert [(s.file, s.at) for s in new.sounds] == [("voice.m4a", 0.2)]       # the voice-over that began before it runs on
    # texts, layers and sounds go with `remove`; a segment only with `drop`, which says why
    ok(ed, "remove", ids=["t1", "l2"])
    assert "`drop`" in bad(ed, "remove", ids=["s1"])
    ok(ed, "drop", clip_id="c1", start=0.4, end=2.05, kind="weak", reason="", uncertain=False)
    assert ids(ed) == ["s3"] and [o.text for o in new.overlays] == ["עקבו"] and new.layers == []
    assert "s2" in bad(ed, "remove", ids=["s2"])                               # an id that left the edit is not one any more
    assert "at least one segment" in bad(ed, "drop", clip_id="c1", start=4.7, end=6.4, kind="weak", reason="", uncertain=False)
    assert "t9" in bad(ed, "remove", ids=["t3", "t9"])                         # one wrong id: nothing is removed
    # a second copy of footage that stays in the reel (a piece shown twice) goes with `remove`: nothing of the footage leaves
    twice = Editor(make_plan([seg(start=0.4, end=2.05, role="hook"), seg(start=4.7, end=6.4), seg(start=0.4, end=2.05)], []), index)
    ok(twice, "remove", ids=["s3"])
    assert [(x.start, x.end) for x in twice.plan.segments] == [(0.4, 2.05), (4.7, 6.4)]
    assert "`drop`" in bad(twice, "remove", ids=["s1"])                       # the only copy left
    # the creator, on the decisions page, may take a segment out without a word of why
    creator = Editor(mine, index, sounds=SOUNDS, by="creator")
    ok(creator, "drop", clip_id="c2", start=1.0, end=3.0)
    assert creator.plan.dropped[-1].by == "creator" or any(d.by == "creator" for d in creator.plan.dropped)


# ----------------------------------------------------------------------------- layers and sounds
def test_layers_and_sounds_are_put_on_the_footage_claude_names(index):
    ed = Editor(make_plan(), index, images=["logo.png"], sounds=SOUNDS)
    said = ok(ed, "add_layer", kind="clip", clip_id="c2", start=3.0, end=4.2, over_clip="c1", over_time=5.0)
    a = ed.plan.layers[0]
    assert "l1" in said and a.at == pytest.approx(3.25 + 0.3) and (a.over_clip, a.over_time) == (None, None)
    ok(ed, "add_layer", kind="image", image="../logo.png", at=0, end=600, keep_audio=True)
    logo = ed.plan.layers[1]
    assert (logo.image, logo.keep_audio, logo.at) == ("logo.png", False, 0.0) and logo.out_duration() == pytest.approx(ed.plan.duration())
    ok(ed, "edit_layers", ids=["l1"], size=7, speed=9, reframe="track", volume=9)       # wild values are brought in range
    assert (a.size, a.speed, a.reframe, a.volume, a.at) == (1.0, 2.0, "auto", 2.0, pytest.approx(3.55))
    assert "other.png" in bad(ed, "add_layer", kind="image", image="other.png", at=0, end=3)
    assert "c7" in bad(ed, "add_layer", kind="clip", clip_id="c7", start=0, end=1, at=1)
    assert "over_clip" in bad(ed, "add_layer", kind="clip", clip_id="c2", start=0, end=1)           # it has to say when
    assert "s1 (0.40-2.05), s3 (4.70-6.40)" in bad(ed, "add_layer", kind="clip", clip_id="c2", start=0, end=1, over_clip="c1", over_time=9.0)
    assert "would not be seen" in bad(ed, "edit_layers", ids=["l1"], at=99)
    assert "'kind'" in bad(ed, "edit_layers", ids=["l1"], kind="image")

    said = ok(ed, "add_sound", file="whoosh.m4a", over_clip="c2", over_time=1.0)           # on the cut into the second shot
    s = ed.plan.sounds[0]
    assert "a1" in said and (s.at, s.end, s.over_clip) == (1.65, 0.8, None)                # as long as its file
    ok(ed, "add_sound", file="voice.m4a", kind="voice", at=1.0, start=2.0, end=60, volume=7)
    assert (ed.plan.sounds[1].end, ed.plan.sounds[1].volume) == (pytest.approx(5.95), 2.0)    # it stops with the reel
    assert "invented.m4a" in bad(ed, "add_sound", file="invented.m4a", at=1.0) and "whoosh.m4a" in bad(ed, "add_sound", file="x.m4a", at=1)
    assert "over_clip" in bad(ed, "add_sound", file="whoosh.m4a")
    assert "would not be heard" in bad(ed, "edit_sounds", ids=["a1"], at=40)
    for _ in range(MAX_LAYERS - 2):
        ok(ed, "add_layer", kind="clip", clip_id="c2", start=1.0, end=2.0, at=1.0)
    assert "the most it can have" in bad(ed, "add_layer", kind="clip", clip_id="c2", start=1.0, end=2.0, at=1.0)


# ----------------------------------------------------------------------------- what cannot be done
def test_an_operation_that_cannot_be_done_changes_nothing_and_says_why(plan, index):
    ed = Editor(plan, index)
    assert "s9" in bad(ed, "edit_segments", ids=["s1", "s9"], look="warm") and "s1, s2, s3" in bad(ed, "edit_segments", ids=["s9"], look="warm")
    assert "not a segment id" in bad(ed, "edit_segments", ids=["t1"], look="warm")
    assert "'warm'" in bad(ed, "edit_segments", ids=["s1"], look="sepia")                 # the answer lists the looks there are
    assert "'colour'" in bad(ed, "edit_segments", ids=["s1"], colour="warm")
    assert "'clip_id'" in bad(ed, "edit_segments", ids=["s1"], clip_id="c2")              # other footage is another segment
    assert "must be before" in bad(ed, "edit_segments", ids=["s1"], start=3.0, end=2.0)
    assert "must be before" in bad(ed, "edit_segments", ids=["s1", "s3"], end=3.0)        # fine for s1, impossible for s3: neither changes
    assert "at least one field" in bad(ed, "edit_segments", ids=["s2"])
    assert "`ids`" in bad(ed, "edit_segments", look="warm") and "`ids`" in bad(ed, "edit_texts", ids=[], text="x")
    assert "'segments'" in bad(ed, "edit_reel", segments=[]) and "at least one field" in bad(ed, "edit_reel")
    assert "captions" in bad(ed, "edit_reel", captions="perhaps")
    assert "no tool" in bad(ed, "write_plan", plan={})
    assert ed.run("edit_reel", ["captions"]) == ("The tool's input must be a JSON object.", True)
    assert ed.done == 0 and ed.plan.model_dump() == decisions.settle(plan.model_copy(deep=True), index).model_dump()
    ok(ed, "edit_reel", captions=False, cover_time=99, hashtags=["ים"], title="בוקר")
    assert (ed.plan.captions, ed.plan.hashtags, ed.plan.title) == (False, ["ים"], "בוקר")
    assert ed.plan.cover_time == pytest.approx(ed.plan.duration() - 0.1)


# ----------------------------------------------------------------------------- what Claude is shown and given
def test_the_edit_as_claude_is_shown_it(index):
    mine = sanitize(make_plan(layers=[layer(at=3.55, end=2.0)], sounds=[{"file": "whoosh.m4a", "at": 1.65}], music_start=12.5),
                    index, snap=False, sounds=SOUNDS)
    ed = Editor(mine, index, sounds=SOUNDS)
    lines = ed.listing().splitlines()
    assert lines[0].startswith("reel: ") and lines[1] == "segments, in the order they play:"
    reel = json.loads(lines[0][6:])
    assert reel["duration"] == 4.95 and reel["music_start"] == 12.5 and "segments" not in reel and "overlays" not in reel
    rows = [json.loads(x) for x in lines if x.startswith("{")]
    assert [r["id"] for r in rows] == ["s1", "s2", "s3", "t1", "t2", "l1", "a1", "d1", "d2", "d3"]
    assert [r["on_reel"] for r in rows[:3]] == [[0.0, 1.65], [1.65, 3.65], [3.25, 4.95]]   # the fade lays the third over the second
    assert rows[0]["clip_id"] == "c1" and (rows[0]["start"], rows[0]["end"]) == (0.4, 2.05)
    assert "look" not in rows[0] and "zoom" not in rows[0]              # a field at its default is not listed
    assert rows[0]["said"] == "שלום לכולם, היום" and "said" not in rows[1]   # what is heard in a segment; the sea is silent
    # what is out of the reel: what nobody decided about (to be looked at), and the pauses
    assert [(r["start"], r["end"], r["kind"], r["uncertain"], r["by"]) for r in rows[7:]] == [
        (2.05, 3.68, None, True, "auto"), (3.68, 4.7, "silence", False, "auto"), (6.4, 10.0, "silence", False, "auto")]
    assert rows[7]["said"] == "אה אני מראה לכם"
    assert rows[1]["transition"] == "fade" and rows[3]["text"] == "פתיחה"
    assert (rows[5]["at"], rows[5]["kind"]) == (3.55, "clip") and (rows[6]["file"], rows[6]["at"]) == ("whoosh.m4a", 1.65)
    assert [x for x in lines if x.endswith(":")] == ["segments, in the order they play:", "texts:", "layers:", "sounds:",
                                                     "dropped, not in the reel (in the order filmed):"]
    assert lines[-1] == "lines said more than once: none"
    bare = Editor(make_plan(overlays=[]), index).listing().splitlines()
    assert {"texts: none", "layers: none", "sounds: none"} <= set(bare)
    # an id stays with its item while the edit changes around it, and a new item never gets an old id
    said = ok(ed, "drop", clip_id="c1", start=0.4, end=2.05, kind="weak", reason="חלש", uncertain=False)
    assert "t1 (a text)" in said                                       # the opening's text went with it
    ok(ed, "add_text", text="חדש", start=0.5, end=1.0, position="top", style="label")
    ed.settle()
    listed = [json.loads(x) for x in ed.listing().splitlines() if x.startswith("{")]
    assert [r["id"] for r in listed if r["id"][0] != "d"] == ["s2", "s3", "t2", "t3", "l1", "a1"]
    mine_now = next(r for r in listed if r.get("reason") == "חלש")
    assert (mine_now["start"], mine_now["end"], mine_now["kind"], mine_now["by"]) == (0.4, 2.05, "weak", "claude")


def test_the_tools_claude_is_given():
    names = [t["name"] for t in TOOLS]
    assert names == ["drop", "bring_back", "choose_take", "edit_segments", "add_segment", "split_segment", "move_segment",
                     "add_text", "edit_texts", "add_layer", "edit_layers", "add_sound", "edit_sounds", "edit_reel", "remove"]
    assert all(hasattr(Editor, "op_" + n) for n in names)
    raw = json.dumps(TOOLS, ensure_ascii=False)
    assert "$ref" not in raw and "$defs" not in raw                               # each schema stands on its own
    assert raw.count('"title"') == 1                                              # the reel's title, and no label of pydantic's
    by = {t["name"]: t["input_schema"] for t in TOOLS}
    for t in TOOLS:
        assert t["description"] and t["input_schema"]["type"] == "object"
        assert all(p.get("description") for p in t["input_schema"]["properties"].values()), t["name"]   # every field is explained
        assert set(t["input_schema"]["required"]) <= set(t["input_schema"]["properties"])
    # every field of the plan is one Claude can set: a field added to the plan needs no second list
    assert set(by["edit_segments"]["properties"]) == set(Segment.model_fields) - {"clip_id"} | {"ids"}
    assert set(by["add_segment"]["properties"]) == set(Segment.model_fields) | {"after"}
    assert set(by["edit_texts"]["properties"]) == set(TextOverlay.model_fields) | {"ids"}
    assert set(by["add_layer"]["properties"]) == set(Layer.model_fields) and set(by["add_sound"]["properties"]) == set(Sound.model_fields)
    assert set(by["edit_reel"]["properties"]) == set(EditPlan.model_fields) - set(LISTS)
    assert by["drop"]["required"] == ["clip_id", "start", "end", "kind", "reason", "uncertain"]
    assert by["drop"]["properties"]["kind"]["enum"] == ["repeat", "retake", "off_topic", "silence", "filler", "weak"]
    assert by["bring_back"]["required"] == ["ids"] and by["choose_take"]["required"] == ["id", "take", "reason"]
    # a change names the items and nothing more; a new item needs what the plan needs of one
    assert all(by[n]["required"] == ["ids"] for n in ("edit_segments", "edit_texts", "edit_layers", "edit_sounds", "remove"))
    # the polish is told with its tools, each time with the word that it waits for the creator to ask
    for n in ("edit_texts", "add_layer", "add_sound", "edit_reel"):
        assert "only when the creator asks for this change in so many words" in next(t["description"] for t in TOOLS if t["name"] == n)
    assert by["edit_reel"]["required"] == [] and {"clip_id", "start", "end", "after"} <= set(by["add_segment"]["required"])
    assert '"fit"' in raw and "over_clip" in raw and "clean_voice" in raw and "12.40" in by["edit_segments"]["properties"]["zooms"]["description"]
    assert set(by["edit_segments"]["properties"]["zooms"]["items"]["properties"]) == {"t", "v"}


def test_what_claude_is_told_about_changing_an_edit():
    assert "never write the plan out again" in SYSTEM_EDIT and "calling tools" not in SYSTEM
    assert "choose the moments" in SYSTEM and "account for all of the footage" in SYSTEM
    for told in ("s3, t1, l2, a1", "(d1)", "(g1)", "`drop`", "`bring_back`", "`choose_take`", "follow the picture under them",
                 "seconds of its source clip", "seconds of the reel", "moved out of the middle of a word", "call no tool",
                 "without ids", "in so many words", "did not decide about"):
        assert told in SYSTEM_EDIT, told
    assert _SELECT in SYSTEM and _SELECT in SYSTEM_EDIT and _ACCOUNT in SYSTEM and _ACCOUNT in SYSTEM_EDIT   # the same choice
    for kind in ("repeat", "retake", "off_topic", "silence", "filler", "weak", "`uncertain`"):
        assert kind in _ACCOUNT
    # no polish in the instructions: it is told with its tools, and used when the creator asks for it
    for polish in ("`transition`", "`zoom_amount`", "`music_levels`", "`layers`", "`clean_voice`", "`animation`", "`look`"):
        assert polish not in SYSTEM and polish not in SYSTEM_EDIT, polish


# ----------------------------------------------------------------------------- the whole way, with a stand-in for the API
def said(text: str):
    return SimpleNamespace(type="text", text=text)


def call(k: int, name: str, **args):
    return SimpleNamespace(type="tool_use", id=f"toolu_{k}", name=name, input=args)


class FakeClaude:
    """Answers each request with the next of `rounds` (a list of content blocks, or a stop reason), and keeps the requests."""

    def __init__(self, rounds: list):
        self.rounds, self.requests = list(rounds), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **request):
        self.requests.append({**request, "messages": [dict(m) for m in request["messages"]]})
        answer = self.rounds.pop(0) if len(self.rounds) > 1 else self.rounds[0]
        if isinstance(answer, str):
            message = SimpleNamespace(stop_reason=answer, content=[])
        else:
            message = SimpleNamespace(stop_reason="tool_use" if any(b.type == "tool_use" for b in answer) else "end_turn", content=answer)
        events = [SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(type="text_delta", text=b.text))
                  for b in message.content if b.type == "text"]

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                return iter(events)

            def get_final_message(self):
                return message

        return Stream()


@pytest.fixture
def claude(monkeypatch):
    def start(*rounds) -> FakeClaude:
        fake = FakeClaude(list(rounds))
        monkeypatch.setattr(director, "_client", lambda: fake)
        return fake
    return start


def test_a_question_is_answered_and_the_edit_is_the_one_it_was(plan, index, claude):
    fake = claude([said("אפשר לחזק את הפתיחה.")])
    stages = []
    rev = revise_plan(index, "רילז על הבוקר", plan, "מה אפשר לשפר?", chat=[{"role": "user", "text": "היי"}], progress=stages.append)
    assert (rev.reply, rev.changed) == ("אפשר לחזק את הפתיחה.", False) and rev.plan is plan and stages == ["writing"]
    req, = fake.requests
    assert req["tools"] is TOOLS and "output_format" not in req and req["system"][0]["text"] == SYSTEM_EDIT
    texts = [b["text"] for b in req["messages"][0]["content"] if b["type"] == "text"]
    shown = next(t for t in texts if t.startswith("# The edit as it is now"))
    assert '"id": "s1"' in shown and '"id": "t2"' in shown and "manual edits" in shown
    assert not any(t.startswith("# Current edit plan") for t in texts)          # the plan is not sent as JSON to copy
    assert texts[-1].startswith("# The creator's new message\n\nמה אפשר לשפר?") and "call no tool" in texts[-1]
    assert any(t.startswith("# Conversation so far") and "Creator: היי" in t for t in texts)
    # the footage comes first and ends with the cache breakpoint; what changes from message to message comes after it
    blocks = req["messages"][0]["content"]
    marked = [k for k, b in enumerate(blocks) if b.get("cache_control")]
    assert len(marked) == 1 and blocks[0]["text"].startswith("# Footage index") and blocks[marked[0] + 1]["text"].startswith("# Creator's brief")


def test_a_change_is_carried_out_and_claude_is_shown_what_it_did(index, claude):
    mine = sanitize(make_plan([seg("c1", 0.7, 2.05, role="hook", zoom="punch", zoom_amount=2.2, zoom_x=0.3),
                               seg("c2", 1.0, 3.0, role="broll", keep_audio=False),
                               seg("c1", 4.7, 6.4, role="payoff", levels=[{"t": 4.7, "v": 0}, {"t": 5.2, "v": 1}])],
                              music_levels=[{"t": 4.0, "v": 0.4}], clean_voice=True), index, snap=False)
    first = [said("מקצר."), call(1, "edit_segments", ids=["s3"], end=5.75), call(2, "edit_texts", ids=["t7"], text="x"),
             call(3, "add_sound", file="invented.m4a", at=1.0)]
    fake = claude(first, [call(4, "edit_reel", title="בוקר קצר")], [said("קיצרתי את הסוף.")])
    stages = []
    rev = revise_plan(index, "רילז", mine, "תקצר את הסוף", sounds=SOUNDS, progress=stages.append)
    assert (rev.reply, rev.changed) == ("קיצרתי את הסוף.", True) and stages == ["writing", "editing", "writing"]
    # the edit: the trim and the title, and everything else as the creator had it (the cut inside a word too)
    want = mine.model_dump(exclude=set(LISTS[4:]))
    want["segments"][2]["end"], want["title"] = 5.75, "בוקר קצר"
    want["overlays"][1].update(start=3.5, end=pytest.approx(4.4))   # the closing text stays on its shot, which now ends at 4.4
    assert rev.plan.model_dump(exclude=set(LISTS[4:])) == want
    # the word the trim took out was not dropped with a reason: it waits for the creator, as nobody decided about it
    assert any((d.start, d.uncertain, d.by) == (5.75, True, "auto") for d in rev.plan.dropped)
    assert rev.plan.duration() == pytest.approx(mine.duration() - (6.4 - 5.75)) and mine.segments[2].end == 6.4
    # the conversation: Claude's own blocks go back as they came, then one answer per call, in order, then the edit as it is
    assert len(fake.requests) == 3
    second = fake.requests[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"] and second[1]["content"] is first
    back = second[2]["content"]
    assert [b["type"] for b in back] == ["tool_result", "tool_result", "tool_result", "text"]
    assert [b["tool_use_id"] for b in back[:3]] == ["toolu_1", "toolu_2", "toolu_3"]
    assert [bool(b.get("is_error")) for b in back[:3]] == [False, True, True]
    assert "s3: c1 4.70-5.75" in back[0]["content"] and "t7" in back[1]["content"] and "whoosh.m4a" in back[2]["content"]
    assert back[3]["text"].startswith("# The edit as it is now") and '"end": 5.75' in back[3]["text"]
    third = fake.requests[2]["messages"]
    assert len(third) == 5 and third[:3] == second and "Changed: title" in third[4]["content"][0]["content"]
    assert all(r["tools"] is TOOLS and r["system"] == fake.requests[0]["system"] for r in fake.requests)   # one prefix, cached once


def test_calls_that_all_fail_leave_the_edit_and_say_so(plan, index, claude):
    fake = claude([call(1, "edit_segments", ids=["s9"], look="warm")], [said("לא מצאתי את הקטע.")])
    rev = revise_plan(index, "רילז", plan, "תחמם את הקטע התשיעי")
    assert (rev.reply, rev.changed) == ("לא מצאתי את הקטע.", False) and rev.plan is plan
    back = fake.requests[1]["messages"][2]["content"]
    assert [b["type"] for b in back] == ["tool_result"] and back[0]["is_error"] is True    # nothing changed: nothing new to show
    # operations that end where they began are no change either, and a silent Claude still gets the creator a line
    claude([call(1, "edit_reel", captions=False)], [call(2, "edit_reel", captions=True)], [])
    rev = revise_plan(index, "רילז", plan, "כבה ותדליק כתוביות")
    assert rev.changed is False and rev.plan is plan and rev.reply
    claude([call(1, "edit_reel", captions=False)], [])
    rev = revise_plan(index, "רילז", plan, "בלי כתוביות")
    assert rev.changed is True and rev.plan.captions is False and rev.reply


def test_a_reply_that_did_not_end_well_runs_no_tool(plan, index, claude):
    claude("refusal")
    with pytest.raises(RuntimeError, match="declined"):
        revise_plan(index, "רילז", plan, "תקצר")
    claude("max_tokens")
    with pytest.raises(RuntimeError, match="cut off"):
        revise_plan(index, "רילז", plan, "תקצר")
    fake = claude([call(1, "edit_reel", captions=False)])            # it never stops calling tools
    with pytest.raises(RuntimeError, match="did not finish"):
        revise_plan(index, "רילז", plan, "תקצר")
    assert len(fake.requests) == MAX_ROUNDS and plan.captions is True


def test_a_review_fixes_with_the_same_tools(plan, index, claude, tmp_path):
    import cv2
    import numpy as np

    sheet = tmp_path / "sheet.jpg"
    cv2.imwrite(str(sheet), np.zeros((40, 40, 3), np.uint8))
    fake = claude([call(1, "edit_segments", ids=["s2"], reframe="right"), call(2, "edit_texts", ids=["t1"], text="קצר")],
                  [said("הזזתי את המסגור וקיצרתי את הטקסט.")])
    rev = review_plan(index, "רילז", plan, [str(sheet)])
    assert rev.changed and rev.plan.segments[1].reframe == "right" and rev.plan.overlays[0].text == "קצר"
    want = plan.model_dump(exclude=set(LISTS[4:]))
    want["segments"][1]["reframe"], want["overlays"][0]["text"] = "right", "קצר"
    assert rev.plan.model_dump(exclude=set(LISTS[4:])) == want
    first = fake.requests[0]["messages"][0]["content"]
    assert sum(1 for b in first if b["type"] == "image") == 1 and first[-1]["text"].startswith("# Review of the rendered preview")
    assert "s3" in first[-1]["text"] and "call no tool" in first[-1]["text"]
    assert fake.requests[0]["system"][0]["text"] == SYSTEM_EDIT and fake.requests[0]["tools"] is TOOLS
    # an edit that works is left alone
    claude([said("הכול עובד.")])
    rev = review_plan(index, "רילז", plan, [str(sheet)])
    assert (rev.changed, rev.reply) == (False, "הכול עובד.") and rev.plan is plan
