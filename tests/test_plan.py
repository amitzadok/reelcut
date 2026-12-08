"""Timing of the edit plan, and the clean-up Claude's plans go through."""
import pytest

from reelcut.director import apply_hook, lead_count, sanitize
from reelcut.plan import HookOption

from conftest import make_plan, seg


def test_timeline_and_duration(plan):
    tl = plan.timeline()
    assert [round(a, 2) for a, _ in tl] == [0.0, 1.65, 3.25]   # the fade overlaps shot 2 and 3 by 0.4s
    assert [round(d, 2) for _, d in tl] == [1.65, 2.0, 1.7]
    assert plan.duration() == pytest.approx(4.95)
    assert plan.transition_at(0) == 0 and plan.transition_at(1) == pytest.approx(0.4) and plan.transition_at(2) == 0


def test_speed_changes_the_length_on_screen():
    p = make_plan([seg(start=0, end=2, speed=2.0), seg(start=2, end=3, speed=0.5)], [])
    assert [d for _, d in p.timeline()] == [1.0, 2.0]
    assert p.duration() == 3.0


def test_a_transition_never_swallows_a_short_shot():
    p = make_plan([seg(start=0, end=0.6, transition="dissolve", transition_duration=1.0), seg(start=2, end=5)], [])
    assert p.transition_at(0) == pytest.approx(0.45 * 0.6)
    assert make_plan([], []).duration() == 0


def points(s):
    return [x for p in s.levels for x in (p.t, p.v)]


def test_level_points_draw_the_sound_of_a_shot(index):
    flat = make_plan([seg(start=1, end=4, volume=0.6)], []).segments[0]
    assert flat.levels == [] and flat.level_at(0) == flat.level_at(2.5) == 0.6     # no points: one level, `volume`
    dip = make_plan([seg(start=1, end=4, levels=[{"t": 1.5, "v": 1}, {"t": 2, "v": 0.2}, {"t": 3, "v": 0.2}, {"t": 3.5, "v": 1}])], [])
    s = dip.segments[0]
    assert [s.level_at(t) for t in (1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0)] == pytest.approx([1, 1, 0.2, 0.2, 0.2, 1, 1])
    assert s.level_at(1.75) == pytest.approx(0.6) and s.level_at(3.25) == pytest.approx(0.6)   # straight lines between points

    # the shot is trimmed into the dip: a point on each new edge keeps what is heard inside it the same
    s.start, s.end = 1.75, 3.25
    before = [s.level_at(t) for t in (1.75, 2.0, 2.6, 3.25)]
    s.tidy_levels()
    assert points(s) == pytest.approx([1.75, 0.6, 2, 0.2, 3, 0.2, 3.25, 0.6])
    assert [s.level_at(t) for t in (1.75, 2.0, 2.6, 3.25)] == pytest.approx(before)

    # what a plan can bring: points out of order, on top of each other, out of range, far too many
    messy = make_plan([seg(start=1, end=4, levels=[{"t": 3, "v": 5}, {"t": 2, "v": -1}, {"t": 2.005, "v": 1}, {"t": 9, "v": 0.5}]),
                       seg(start=0, end=6, levels=[{"t": k * 0.05, "v": 1} for k in range(100)])], [])
    clean = sanitize(messy, index, snap=False)
    assert points(clean.segments[0]) == pytest.approx([2, 0, 3, 2, 4, 1.75])
    assert len(clean.segments[1].levels) == 60
    assert sanitize(make_plan([seg(start=1, end=4)], []), index, snap=False).segments[0].levels == []


def test_a_revision_keeps_the_level_points_it_does_not_mention(index):
    fade = [{"t": 4.7, "v": 0.0}, {"t": 5.2, "v": 1.0}]
    mine = make_plan([seg(start=0.4, end=2.05), seg(start=4.7, end=6.4, levels=fade)], [])
    # Claude returns the second shot a little shorter and says nothing about its levels: they stay
    silent = sanitize(make_plan([seg(start=0.4, end=2.05), seg(start=4.7, end=6.0)], []), index, keep=mine)
    assert points(silent.segments[1]) == pytest.approx([4.7, 0, 5.2, 1]) and silent.segments[0].levels == []
    # an empty list is an answer: the fade was removed on request
    cleared = sanitize(make_plan([seg(start=0.4, end=2.05), seg(start=4.7, end=6.4, levels=[])], []), index, keep=mine)
    assert cleared.segments[1].levels == []
    # and new points replace the old ones
    redrawn = sanitize(make_plan([seg(start=4.7, end=6.4, levels=[{"t": 5.0, "v": 0.5}])], []), index, keep=mine)
    assert points(redrawn.segments[0]) == pytest.approx([5.0, 0.5])


def test_a_zoom_keeps_within_its_limits_and_keeps_what_the_creator_set(index):
    zoom = lambda s: (s.zoom, s.zoom_amount, s.zoom_x, s.zoom_y)  # noqa: E731
    # a plan from before zooms had an amount and a focus: the same gentle zoom on the middle as then
    old = make_plan([seg(start=0.4, end=2.05, zoom="punch")], [])
    assert zoom(old.segments[0]) == ("punch", 1.15, 0.5, 0.5)
    wild = make_plan([seg(start=0.4, end=2.05, zoom="in", zoom_amount=9, zoom_x=-2, zoom_y=1.5),
                      seg(start=4.7, end=6.4, zoom="punch", zoom_amount=0.2, zoom_x=float("nan"), zoom_y=0.25)], [])
    p = sanitize(wild, index)
    assert zoom(p.segments[0]) == ("in", 3.0, 0.0, 1.0) and zoom(p.segments[1]) == ("punch", 1.05, 0.5, 0.25)
    # the creator dragged the frame of the second shot; Claude trims the shot and zooms without saying where or how far
    mine = make_plan([seg(start=0.4, end=2.05), seg(start=4.7, end=6.4, zoom="punch", zoom_amount=2.2, zoom_x=0.3, zoom_y=0.8)], [])
    silent = sanitize(make_plan([seg(start=0.4, end=2.05, zoom="punch"), seg(start=4.7, end=6.0, zoom="in")], []), index, keep=mine)
    assert zoom(silent.segments[1]) == ("in", 2.2, 0.3, 0.8)
    assert zoom(silent.segments[0]) == ("punch", 1.15, 0.5, 0.5)       # a shot that had no zoom gets the default
    # what the revision does say is what counts
    said = sanitize(make_plan([seg(start=4.7, end=6.0, zoom="punch", zoom_amount=1.4, zoom_y=0.5)], []), index, keep=mine)
    assert zoom(said.segments[0]) == ("punch", 1.4, 0.3, 0.5)
    # and a shot whose zoom was taken away stays without one
    off = sanitize(make_plan([seg(start=4.7, end=6.0)], []), index, keep=mine)
    assert off.segments[0].zoom == "none"


def test_a_wide_shot_shown_whole_has_no_zoom_and_claude_knows_it(index):
    """reframe 'fit' (the whole horizontal picture over its own blurred picture): only for a wide clip, and
    never with a zoom, whoever set it. Claude is told what it is for, in its instructions and in the field."""
    from reelcut.director import REVIEW_BRIEF, SYSTEM
    from reelcut.plan import EditPlan

    p = sanitize(make_plan([seg("c1", 0.4, 2.05, reframe="fit", zoom="in", zoom_amount=2.0),
                            seg("c2", 1.0, 3.0, reframe="fit", zoom="punch", keep_audio=False)], []), index)
    assert (p.segments[0].reframe, p.segments[0].zoom) == ("fit", "none")
    assert (p.segments[1].reframe, p.segments[1].zoom) == ("auto", "punch")    # an upright clip has no framing to choose
    # the same clean-up for a plan the creator saved by hand
    hand = sanitize(make_plan([seg("c1", 0.4, 2.05, reframe="fit", zoom="punch")], []), index, snap=False)
    assert hand.segments[0].zoom == "none"
    # what Claude is told: when to show the whole picture, that it has no zoom, and to keep it where the creator set it
    assert '"fit"' in SYSTEM and "blurred" in SYSTEM and 'Keep "fit"' in SYSTEM and '"fit"' in REVIEW_BRIEF
    field = EditPlan.model_json_schema()["$defs"]["Segment"]["properties"]["reframe"]
    assert "fit" in field["enum"] and "No zoom" in field["description"]


def zooms(s):
    return [x for p in s.zooms for x in (p.t, p.v)]


# a zoom on the word that is said from 1.05 to 1.5: a quick move in, held for the word, and back out
WORD = [{"t": 0.93, "v": 1.0}, {"t": 1.05, "v": 1.25}, {"t": 1.5, "v": 1.25}, {"t": 1.7, "v": 1.0}]


def test_zoom_points_draw_a_zoom_that_changes_along_a_shot(index):
    s = make_plan([seg(start=0.4, end=3.2, zoom="keys", zooms=WORD)], []).segments[0]
    s.tidy_zoom()
    assert zooms(s) == pytest.approx([0.93, 1, 1.05, 1.25, 1.5, 1.25, 1.7, 1]) and s.zoom_amount == 1.25
    # not zoomed before the word, closer for all of it, and back afterwards
    assert [s.zoom_at(0, t) for t in (0.4, 0.93, 1.05, 1.3, 1.5, 1.7, 3.0)] == pytest.approx([1, 1, 1.25, 1.25, 1.25, 1, 1])
    # between two points the zoom moves at a steady pace to the eye: halfway there in time is halfway there in size
    assert s.zoom_at(0, 0.99) == pytest.approx(1.25 ** 0.5) and s.zoom_at(0, 1.6) == pytest.approx(1.25 ** 0.5)
    # with no second given, the part of the shot that has played says where on the line
    assert s.zoom_at((1.3 - 0.4) / 2.8) == pytest.approx(1.25) and s.zoom_at(0) == 1 and s.zoom_at(1) == 1

    # the shot is trimmed into the word: a point on the new edge keeps what is seen inside it the same
    s.start, s.end = 1.2, 1.6
    before = [s.zoom_at(0, t) for t in (1.2, 1.4, 1.55, 1.6)]
    s.tidy_zoom()
    assert zooms(s) == pytest.approx([1.2, 1.25, 1.5, 1.25, 1.6, 1.25 ** 0.5], abs=1e-3)
    assert [s.zoom_at(0, t) for t in (1.2, 1.4, 1.55, 1.6)] == pytest.approx(before, abs=1e-3)

    # what a plan can bring: points out of order, on top of each other, out of range, far too many,
    # points that never zoom in, and points on a shot whose zoom is not drawn with points
    messy = make_plan([seg(start=1, end=4, zoom="keys", zooms=[{"t": 3, "v": 9}, {"t": 2, "v": 0.2}, {"t": 2.005, "v": 2}, {"t": 9, "v": 1.5}]),
                       seg(start=0, end=6, zoom="keys", zooms=[{"t": k * 0.05, "v": 1.1} for k in range(100)]),
                       seg(start=4.7, end=6.4, zoom="keys", zooms=[{"t": 5, "v": 1}, {"t": 6, "v": 1}]),
                       seg(start=4.7, end=6.4, zoom="keys"),
                       seg(start=0.4, end=3.2, zoom="punch", zoom_amount=1.4, zooms=WORD)], [])
    clean = sanitize(messy, index, snap=False)
    assert zooms(clean.segments[0]) == pytest.approx([2, 1, 3, 3, 4, 3 * 0.5 ** (1 / 6)], abs=1e-3) and clean.segments[0].zoom_amount == 3
    assert len(clean.segments[1].zooms) == 24 and clean.segments[1].zoom_amount == 1.1
    assert [(x.zoom, x.zooms) for x in clean.segments[2:4]] == [("none", [])] * 2
    assert (clean.segments[4].zoom, clean.segments[4].zoom_amount, clean.segments[4].zooms) == ("punch", 1.4, [])
    # a wide shot shown whole has no zoom, drawn with points or not
    whole = sanitize(make_plan([seg(start=0.4, end=3.2, reframe="fit", zoom="keys", zooms=WORD)], []), index, snap=False)
    assert (whole.segments[0].zoom, whole.segments[0].zooms) == ("none", [])


def test_a_revision_keeps_the_zoom_points_the_creator_placed(index):
    flat = [x for p in WORD for x in (p["t"], p["v"])]
    mine = sanitize(make_plan([seg(start=0.4, end=3.2, zoom="keys", zooms=WORD, zoom_x=0.3), seg(start=4.7, end=6.4)], []), index, snap=False)
    # Claude shortens the shot and says nothing about its zoom: the points stay, and so does where the zoom closes in
    silent = sanitize(make_plan([seg(start=0.4, end=2.05), seg(start=4.7, end=6.0)], []), index, keep=mine)
    assert silent.segments[0].zoom == "keys" and zooms(silent.segments[0]) == pytest.approx(flat)
    assert (silent.segments[0].zoom_amount, silent.segments[0].zoom_x) == (1.25, 0.3) and silent.segments[1].zoom == "none"
    # "keys" with no points is not an answer about the points either
    named = sanitize(make_plan([seg(start=0.4, end=3.2, zoom="keys")], []), index, keep=mine)
    assert zooms(named.segments[0]) == pytest.approx(flat)
    # a shot that is cut into the word keeps the zoom that is seen in what is left of it
    cut = sanitize(make_plan([seg(start=0.4, end=1.3)], []), index, keep=mine, snap=False)
    assert zooms(cut.segments[0]) == pytest.approx([0.93, 1, 1.05, 1.25, 1.3, 1.25])
    # new points replace the old ones
    drawn = sanitize(make_plan([seg(start=0.4, end=3.2, zoom="keys", zooms=[{"t": 1.6, "v": 1}, {"t": 2.0, "v": 1.5}])], []), index, keep=mine)
    assert zooms(drawn.segments[0]) == pytest.approx([1.6, 1, 2.0, 1.5]) and drawn.segments[0].zoom_amount == 1.5
    # and a zoom that is named is the answer: a plain zoom has no points, and "none" takes the zoom away
    plain = sanitize(make_plan([seg(start=0.4, end=3.2, zoom="punch")], []), index, keep=mine)
    assert (plain.segments[0].zoom, plain.segments[0].zooms, plain.segments[0].zoom_amount) == ("punch", [], 1.25)
    off = sanitize(make_plan([seg(start=0.4, end=3.2, zoom="none")], []), index, keep=mine)
    assert (off.segments[0].zoom, off.segments[0].zooms) == ("none", [])


def test_claude_is_told_about_zoom_points():
    from reelcut.director import SYSTEM
    from reelcut.plan import EditPlan

    assert '"keys"' in SYSTEM and "`zooms`" in SYSTEM and "on a word" in SYSTEM and "exactly as they are" in SYSTEM
    defs = EditPlan.model_json_schema()["$defs"]
    field = defs["Segment"]["properties"]
    assert "keys" in field["zoom"]["enum"] and "keys" in field["zoom"]["description"]
    assert "12.40" in field["zooms"]["description"] and set(defs["ZoomPoint"]["properties"]) == {"t", "v"}
    assert "keys" not in defs["Layer"]["properties"]["zoom"]["enum"]      # what is over the picture has no zoom points


def layer(**kw) -> dict:
    return {"kind": "clip", "clip_id": "c2", "start": 1.0, "end": 3.0, "at": 0.0, **kw}


def test_layers_are_put_on_their_footage_and_kept_inside_the_reel(index):
    """What is shown over the picture. Claude says which footage a new layer goes over; the clean-up
    turns that into a moment of the reel, and drops or trims what cannot be shown."""
    p = sanitize(make_plan(layers=[
        layer(over_clip="c1", over_time=5.0),                  # over the third shot, 0.3s into it
        layer(clip_id="nope"),                                 # footage that does not exist
        layer(at=4.5, speed=9, size=7, corner=3, fade=-1, volume=9, reframe="track", start=0.5, end=99),
        layer(at=99),                                          # after the end of the reel
        {"kind": "image", "image": "../logo.png", "start": 5, "end": 9, "at": 1.0, "keep_audio": True, "look": "bw"},
        {"kind": "image", "image": "other.png", "at": 0, "end": 3},   # an image that was never uploaded
    ]), index, images=["logo.png"])
    total = p.duration()
    assert total == pytest.approx(4.95) and len(p.layers) == 3
    a, b, c = p.layers
    assert a.at == pytest.approx(3.25 + 0.3) and a.over_clip is None and a.over_time is None
    assert a.at + a.out_duration() == pytest.approx(total)     # it ran past the end: it ends with the reel
    assert (b.speed, b.size, b.corner, b.fade, b.volume, b.reframe) == (2.0, 1.0, 0.5, 0.0, 2.0, "auto")
    assert b.end == pytest.approx(0.5 + (total - 4.5) * 2)      # the footage is 6s long, and the reel ends first
    assert (c.image, c.start, c.keep_audio, c.look, c.clip_id) == ("logo.png", 0.0, False, "none", "")
    assert c.at == 1.0 and c.at + c.out_duration() == pytest.approx(total)
    # a hand-made plan goes through the same clean-up
    hand = sanitize(make_plan(layers=[layer(at=1.0, reframe="fit", zoom="punch")]), index, snap=False)
    assert (hand.layers[0].reframe, hand.layers[0].zoom, hand.layers[0].at) == ("fit", "none", 1.0)
    assert len(sanitize(make_plan(layers=[layer(at=k * 0.1) for k in range(60)]), index).layers) == 40


def test_a_revision_leaves_layers_on_the_picture_they_were_put_over(index):
    old = sanitize(make_plan(layers=[layer(at=3.55, end=2.0), layer(at=0.6, end=1.6),
                                     {"kind": "image", "image": "logo.png", "at": 0, "end": 600}]), index, images=["logo.png"])
    assert old.layers[2].out_duration() == pytest.approx(old.duration())
    same = [x.model_dump() for x in old.layers]
    # Claude trims half a second off the opening, makes the ending longer, and returns the layers as they were
    new = sanitize(make_plan([seg("c1", 0.97, 2.05, role="hook"), seg("c2", 1.0, 3.0, role="broll", keep_audio=False, transition="fade"),
                              seg("c1", 4.7, 7.4, role="payoff")], layers=same), index, keep=old, images=["logo.png"])
    cut = new.segments[0].start - 0.4
    assert cut > 0.4 and new.duration() > old.duration()
    assert new.layers[0].at == pytest.approx(3.55 - cut, abs=0.002)     # still 0.3s into the third shot
    assert new.layers[1].at == pytest.approx(0.6 - cut, abs=0.002)      # still on the same words of the opening
    logo = new.layers[2]
    assert logo.at == 0 and logo.out_duration() == pytest.approx(new.duration())   # a logo over the whole reel stays over all of it
    # a layer Claude moved on purpose is put where it said
    moved = sanitize(make_plan(layers=[{**same[0], "at": 1.0}]), index, keep=old)
    assert moved.layers[0].at == 1.0


def test_claude_is_told_about_layers():
    from reelcut.director import REVIEW_BRIEF, SYSTEM
    from reelcut.plan import EditPlan

    assert "`layers`" in SYSTEM and "over_clip" in SYSTEM and "B-roll" in SYSTEM and "Layers" in REVIEW_BRIEF
    schema = EditPlan.model_json_schema()
    assert "layers" in schema["properties"] and schema["properties"]["layers"]["description"]
    assert all(f.get("description") for f in schema["$defs"]["Layer"]["properties"].values())


def test_a_text_keeps_the_place_and_the_look_the_creator_gave_it(index):
    look = lambda o: (o.x, o.y, o.size, o.color, o.box, o.font)  # noqa: E731
    text = {"text": "כותרת", "start": 0, "end": 1.5, "position": "top", "style": "hook"}
    # a plan from before texts could be moved: every text where its `position` says, as its style looks
    old = make_plan(overlays=[text])
    assert look(old.overlays[0]) == (None, None, 1.0, None, None, None) and not old.overlays[0].free()
    # values that cannot be drawn are put right
    wild = sanitize(make_plan(overlays=[{**text, "x": 1.7, "y": -3, "size": 40, "color": "red", "box": "#12345", "font": " Rubik, Bold "},
                                        {**text, "text": "חצי", "x": 0.4, "size": 0, "box": "none", "color": "#ABCDEF"}]), index)
    assert look(wild.overlays[0]) == (0.98, 0.02, 3.0, None, None, "Rubik  Bold")
    assert look(wild.overlays[1]) == (None, None, 1.0, "#ABCDEF", "none", None)      # half a place is no place
    # the creator dragged the title and made it larger; Claude rewrites the plan and says nothing about either
    mine = make_plan(overlays=[{**text, "x": 0.3, "y": 0.62, "size": 1.4, "color": "#FFE500"}, {**text, "text": "עקבו", "position": "bottom", "style": "cta"}])
    silent = sanitize(make_plan(overlays=[{**text, "end": 1.2}, {**text, "text": "חדש"}]), index, keep=mine)
    assert look(silent.overlays[0]) == (0.3, 0.62, 1.4, "#FFE500", None, None)
    assert look(silent.overlays[1]) == (None, None, 1.0, None, None, None)           # a new text starts plain
    # what the revision does say is what counts, and a text it moved lets go of the place it was dragged to
    said = sanitize(make_plan(overlays=[{**text, "size": 0.8, "x": 0.5, "y": 0.2}]), index, keep=mine)
    assert look(said.overlays[0]) == (0.5, 0.2, 0.8, "#FFE500", None, None)
    moved = sanitize(make_plan(overlays=[{**text, "position": "center"}]), index, keep=mine)
    assert look(moved.overlays[0]) == (None, None, 1.4, "#FFE500", None, None)


def test_claude_is_told_about_placing_and_styling_texts():
    from reelcut.director import SYSTEM
    from reelcut.plan import EditPlan

    assert "`x`, `y`" in SYSTEM and "`box`" in SYSTEM and "by hand" in SYSTEM
    fields = EditPlan.model_json_schema()["$defs"]["TextOverlay"]["properties"]
    assert all(fields[k].get("description") for k in ("x", "y", "size", "color", "box", "font"))


def test_the_music_keeps_its_start_and_its_level_points(index):
    pts = lambda p: [(q.t, q.v) for q in p.music_levels]  # noqa: E731
    two = [seg(start=0.4, end=2.4), seg(start=4.0, end=6.0)]                                  # 2 + 2 seconds
    # a plan from before the music had either: the song from its beginning, at one level
    old = make_plan(two, [])
    assert old.music_start == 0 and old.music_levels == [] and old.music_level_at(1.0) == 1.0
    # values that cannot be played are put right; a point past the end becomes one on the reel's last moment
    wild = sanitize(make_plan(two, [], music_start=-4, music_levels=[{"t": 3.0, "v": 5}, {"t": 1.0, "v": 0.5}, {"t": 1.005, "v": 0.9},
                                                                    {"t": float("nan"), "v": 1}, {"t": 6.0, "v": 0.0}]), index, snap=False)
    assert wild.music_start == 0 and pts(wild) == [(1.0, 0.5), (3.0, 2.0), (4.0, 1.333)]
    assert wild.music_level_at(0.2) == 0.5 and wild.music_level_at(2.0) == pytest.approx(1.25) and wild.music_level_at(9) == pytest.approx(1.333)
    # the creator lowered the music under the second shot and chose where the song starts; Claude trims the first shot
    # by half a second and says nothing about the music: the points stay under the picture they were drawn on
    mine = make_plan(two, [], music_start=12.5, music_levels=[{"t": 1.8, "v": 1.0}, {"t": 2.2, "v": 0.3}, {"t": 4.0, "v": 0.3}])
    silent = sanitize(make_plan([seg(start=0.4, end=1.9), seg(start=4.0, end=6.0)], []), index, snap=False, keep=mine)
    assert silent.music_start == 12.5 and pts(silent) == [(1.5, 1.0), (1.7, 0.3), (3.5, 0.3)]
    # the same when the revision returns them as they were
    echo = sanitize(make_plan([seg(start=0.4, end=1.9), seg(start=4.0, end=6.0)], [], music_start=12.5, music_levels=[q.model_dump() for q in mine.music_levels]),
                    index, snap=False, keep=mine)
    assert pts(echo) == pts(silent)
    # what the revision changes is what counts
    said = sanitize(make_plan(two, [], music_start=30, music_levels=[]), index, snap=False, keep=mine)
    assert said.music_start == 30 and said.music_levels == []


def test_claude_is_told_about_the_music():
    from reelcut.director import SYSTEM
    from reelcut.plan import EditPlan

    assert "`music_start`" in SYSTEM and "`music_levels`" in SYSTEM and "cannot hear" in SYSTEM
    fields = EditPlan.model_json_schema()["properties"]
    assert fields["music_start"]["description"] and fields["music_levels"]["description"]


SOUNDS = {"whoosh.m4a": 0.8, "voice.m4a": 12.0}   # the sounds of the project, and how long each is


def test_sounds_are_put_on_their_moment_and_kept_inside_the_reel(index):
    # a plan from before there were sounds
    assert make_plan().sounds == []
    plan = sanitize(make_plan(sounds=[
        {"file": "whoosh.m4a", "over_clip": "c2", "over_time": 1.0},                       # Claude's: on the cut into the second shot
        {"file": "voice.m4a", "kind": "voice", "at": 1.0, "start": 2.0, "end": 60, "volume": 7, "fade": 9},
        {"file": "other.m4a", "at": 1.0},                                                    # not a sound of this project
        {"file": "whoosh.m4a", "at": 4.9},                                                   # it would begin as the reel ends
        {"file": "../../etc/whoosh.m4a", "at": 0.5, "start": float("nan"), "end": 0.3},
    ]), index, snap=False, sounds=SOUNDS)
    assert plan.duration() == pytest.approx(4.95)
    got = [(s.file, s.kind, s.at, s.start, s.end, s.volume, s.fade, s.over_clip) for s in plan.sounds]
    assert got == [("whoosh.m4a", "effect", 1.65, 0.0, 0.8, 1.0, 0.0, None),               # as long as its file
                   ("voice.m4a", "voice", 1.0, 2.0, 5.95, 2.0, 3.0, None),                 # it stops with the reel
                   ("whoosh.m4a", "effect", 0.5, 0.0, 0.3, 1.0, 0.0, None)]
    # how loud a sound is along the way: its volume, with a fade at both ends (never longer than half of it)
    v = plan.sounds[1]
    assert v.out_duration() == pytest.approx(3.95)
    assert [v.level_at(t) for t in (-0.1, 0.0, 3.95)] == [0.0, 0.0, 0.0]
    assert v.level_at(3.95 / 4) == pytest.approx(1.0) and v.level_at(3.95 / 2) == pytest.approx(2.0) and v.level_at(3.95 * 0.75) == pytest.approx(1.0)
    assert plan.sounds[0].level_at(0.0) == 1.0 and plan.sounds[0].level_at(0.79) == 1.0 and plan.sounds[0].level_at(0.8) == 0.0
    # without the list of the project's sounds nothing is checked against it (the renderer skips a missing file)
    assert len(sanitize(make_plan(sounds=[{"file": "other.m4a", "at": 1.0, "end": 2.0}]), index, snap=False).sounds) == 1


def test_a_revision_keeps_the_sounds_and_leaves_them_on_their_picture(index):
    at = lambda p: [(s.at, s.volume) for s in p.sounds]  # noqa: E731
    mine = sanitize(make_plan(sounds=[{"file": "whoosh.m4a", "at": 1.65}, {"file": "whoosh.m4a", "at": 3.6, "volume": 0.5}]),
                    index, snap=False, sounds=SOUNDS)
    # Claude takes half a second off the first shot and says nothing about the sounds: each stays on its picture
    shorter = [seg("c1", 0.4, 1.55, role="hook"), seg("c2", 1.0, 3.0, role="broll", keep_audio=False, transition="fade", transition_duration=0.4),
               seg("c1", 4.7, 6.4, role="payoff")]
    silent = sanitize(make_plan(shorter), index, snap=False, keep=mine, sounds=SOUNDS)
    assert at(silent) == [(1.15, 1.0), (3.1, 0.5)]
    # the same when it returns them as they were
    echo = sanitize(make_plan(shorter, sounds=[s.model_dump() for s in mine.sounds]), index, snap=False, keep=mine, sounds=SOUNDS)
    assert at(echo) == at(silent)
    # one it moved stays where it put it; an empty list removes them
    moved = sanitize(make_plan(shorter, sounds=[{"file": "whoosh.m4a", "at": 2.0}]), index, snap=False, keep=mine, sounds=SOUNDS)
    assert at(moved) == [(2.0, 1.0)]
    assert sanitize(make_plan(shorter, sounds=[]), index, snap=False, keep=mine, sounds=SOUNDS).sounds == []


def test_claude_is_told_about_sounds():
    from reelcut.director import SYSTEM, _brief_text
    from reelcut.plan import Sound

    assert "`sounds`" in SYSTEM and "list of uploaded sounds" in SYSTEM and "cannot hear them" in SYSTEM
    assert all(f.get("description") for f in Sound.model_json_schema()["properties"].values())
    assert "Uploaded sounds" in _brief_text("רעיון", None, None, SOUNDS) and "whoosh.m4a (0.8s)" in _brief_text("רעיון", None, None, SOUNDS)
    assert "Uploaded sounds" not in _brief_text("רעיון", None)


def test_the_voice_clean_up_stays_as_the_creator_set_it(index):
    from reelcut.director import SYSTEM
    from reelcut.plan import EditPlan

    mine = sanitize(make_plan(clean_voice=True), index, snap=False)
    assert mine.clean_voice and not mine.even_voice
    # a revision that says nothing about the switches keeps them; one that names a switch sets it
    assert sanitize(make_plan(), index, snap=False, keep=mine).clean_voice
    asked = sanitize(make_plan(clean_voice=False, even_voice=True), index, snap=False, keep=mine)
    assert not asked.clean_voice and asked.even_voice
    assert not sanitize(make_plan(), index, snap=False).clean_voice          # a first edit has neither
    assert "`clean_voice`" in SYSTEM and "`even_voice`" in SYSTEM and "cannot hear" in SYSTEM
    assert all(EditPlan.model_json_schema()["properties"][f].get("description") for f in ("clean_voice", "even_voice"))


def test_sanitize_moves_cuts_out_of_words(index):
    p = sanitize(make_plan([seg(start=0.7, end=1.3)], []), index)  # both cuts are inside a word
    assert p.segments[0].start == pytest.approx(0.45)   # before "שלום" (0.5)
    assert p.segments[0].end == pytest.approx(1.58)     # after "לכולם," (1.5)


def test_sanitize_leaves_cuts_the_creator_placed(index):
    mine = make_plan([seg(start=0.7, end=1.3)], [])
    # a revision that keeps the creator's in-point and moves the out-point into another word
    p = sanitize(make_plan([seg(start=0.7, end=1.8)], []), index, keep=mine)
    assert p.segments[0].start == 0.7                   # kept exactly
    assert p.segments[0].end == pytest.approx(2.08)     # a new cut: moved to the end of "היום"
    # manual saves never snap
    assert sanitize(make_plan([seg(start=0.7, end=1.3)], []), index, snap=False).segments[0].start == 0.7


def test_sanitize_drops_what_cannot_be_rendered(index):
    p = make_plan(
        [seg("nope", 0, 1), seg("c2", 5.5, 9.0, keep_audio=False, speed=7, volume=9, transition_duration=5)],
        [{"text": "a", "start": 0.2, "end": 30, "position": "top", "style": "label"},
         {"text": "b", "start": 20, "end": 22, "position": "top", "style": "label"}], cover_time=50)
    p = sanitize(p, index)
    assert [s.clip_id for s in p.segments] == ["c2"]
    s = p.segments[0]
    assert (s.start, s.end, s.speed, s.volume, s.transition_duration) == (5.5, 6.0, 2.0, 2.0, 1.5)
    assert [(o.text, o.end) for o in p.overlays] == [("a", p.duration())]   # the text past the end is gone
    assert 0 <= p.cover_time <= p.duration()


def test_lead_count():
    assert lead_count(make_plan([seg(role="hook"), seg(role="hook"), seg(role="beat")], [])) == 2
    assert lead_count(make_plan([seg(role="beat"), seg(role="hook")], [])) == 1   # no hook: the first shot is the opening
    assert lead_count(make_plan([seg(role="hook")], [])) == 1


def test_apply_hook_swaps_the_opening_and_keeps_the_rest_in_sync(plan, index):
    option = HookOption.model_validate({
        "title": "שאלה", "why": "סקרנות",
        "segments": [seg("c2", 0.0, 1.0, role="hook", keep_audio=False)],
        "overlay": {"text": "ראיתם את זה?", "start": 0, "end": 5, "position": "center", "style": "label"},
    })
    new = apply_hook(plan, option, index)
    assert [(s.clip_id, s.role) for s in new.segments] == [("c2", "hook"), ("c2", "broll"), ("c1", "payoff")]
    shift = 1.0 - 1.65                                       # the new opening is shorter
    assert new.duration() == pytest.approx(plan.duration() + shift)
    texts = {o.text: o for o in new.overlays}
    assert "פתיחה" not in texts                               # the old hook text left with the old opening
    assert texts["ראיתם את זה?"].style == "hook" and texts["ראיתם את זה?"].start == 0
    assert texts["ראיתם את זה?"].end <= 1.0 + 1e-6            # stays on the opening
    assert texts["עקבו"].start == pytest.approx(4.0 + shift)  # later texts moved with their shots
    assert plan.segments[0].clip_id == "c1"                   # the original plan is untouched


def test_a_new_opening_takes_the_layers_of_the_old_one_with_it(index):
    plan = sanitize(make_plan(layers=[layer(at=0.3, end=2.0), layer(at=3.5, end=2.0),
                                      {"kind": "image", "image": "logo.png", "at": 0, "end": 600}]), index, snap=False)
    option = HookOption.model_validate({"title": "שאלה", "why": "סקרנות", "segments": [seg("c2", 0.0, 1.0, role="hook", keep_audio=False)], "overlay": None})
    new = apply_hook(plan, option, index)
    shift = 1.0 - 1.65
    assert [(x.kind, round(x.at, 2)) for x in new.layers] == [("clip", round(3.5 + shift, 2)), ("image", 0.0)]
    assert new.layers[1].out_duration() == pytest.approx(new.duration())


def test_a_new_opening_takes_its_effects_with_it(index):
    plan = sanitize(make_plan(sounds=[{"file": "whoosh.m4a", "at": 0.3, "end": 0.5}, {"file": "whoosh.m4a", "at": 3.5, "end": 0.5},
                                      {"file": "voice.m4a", "kind": "voice", "at": 0.2, "end": 4.0}]), index, snap=False)
    option = HookOption.model_validate({"title": "שאלה", "why": "סקרנות", "segments": [seg("c2", 0.0, 1.0, role="hook", keep_audio=False)], "overlay": None})
    new = apply_hook(plan, option, index)
    # the effect of the old opening is gone, the one after it moved along, the voice that runs on past the opening stays
    assert [(s.file, round(s.at, 2)) for s in new.sounds] == [("whoosh.m4a", round(3.5 + 1.0 - 1.65, 2)), ("voice.m4a", 0.2)]
