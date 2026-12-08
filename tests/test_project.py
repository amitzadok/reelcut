"""The project on disk: names, versions, and the fingerprint that says whether a render is up to date."""
import json

import pytest

from reelcut.plan import EditPlan, ZoomPoint
from reelcut.project import LABEL_FIRST, LABEL_REVIEW, Project, valid_name

from conftest import make_plan


def test_names():
    assert all(valid_name(n) for n in ("demo", "boker-bayam", "רילז_1", "a" * 60))
    assert not any(valid_name(n) for n in ("", ".", "..", "a b", "a/b", "../x", "a" * 61, "x.json"))
    with pytest.raises(ValueError):
        Project("../etc")


def test_render_key_follows_what_is_seen_and_heard(project):
    base = project.render_key()
    assert base and base == project.render_key()

    def key(change) -> str:
        pl = project.plan()
        change(pl)
        return project.render_key(pl)

    # notes for people do not change the video
    assert key(lambda pl: setattr(pl.segments[0], "reason", "x")) == base
    assert key(lambda pl: setattr(pl.segments[0], "role", "beat")) == base
    assert key(lambda pl: setattr(pl, "ig_caption", "x")) == base
    # everything on screen does
    assert key(lambda pl: setattr(pl.segments[0], "end", 1.9)) != base
    assert key(lambda pl: setattr(pl.segments[0], "look", "warm")) != base
    assert key(lambda pl: setattr(pl.overlays[0], "text", "אחר")) != base
    assert key(lambda pl: setattr(pl, "fade_out", True)) != base
    assert key(lambda pl: setattr(pl, "captions", False)) != base
    # and so does the voice clean-up, each switch by itself
    clean, even = key(lambda pl: setattr(pl, "clean_voice", True)), key(lambda pl: setattr(pl, "even_voice", True))
    assert len({base, clean, even}) == 3
    # zoom points are part of the picture; a shot that has none leaves no trace of them in the key
    def points(pl, v=1.3):
        s = pl.segments[0]
        s.zoom, s.zooms = "keys", [ZoomPoint(t=s.start, v=1.0), ZoomPoint(t=s.start + 0.5, v=v)]

    assert len({base, key(points), key(lambda pl: points(pl, 1.4))}) == 3
    assert key(lambda pl: setattr(pl.segments[0], "zooms", [])) == base


def test_render_key_sees_style_words_music_and_targets(project):
    base = project.render_key()
    with project.edit_meta() as m:
        m["style"] = {"size": 100}
    styled = project.render_key()
    assert styled != base

    idx = project.index()
    idx["clips"]["c1"]["transcript"][0]["words"][0]["word"] = "היי"
    project.save_index(idx)
    worded = project.render_key()
    assert worded != styled

    with project.edit_meta() as m:
        m["music"] = "/somewhere/song.mp3"
    with_music = project.render_key()
    assert with_music != worded
    with project.edit_meta() as m:
        m["music_volume"] = 0.6
    assert project.render_key() != with_music      # and so is how loud the music plays
    assert project.music_volume() == 0.6
    with project.edit_meta() as m:
        m["use_music"] = False
    assert project.render_key() == worded          # music that is switched off is not in the video

    # a marked item matters only for shots that follow it
    with project.edit_meta() as m:
        m["targets"] = {"c1": {"t": 1, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}}
    assert project.render_key() == worded
    pl = project.plan()
    pl.segments[0].reframe = "track"
    tracked = project.render_key(pl)
    with project.edit_meta() as m:
        m["targets"]["c1"]["x"] = 0.5
    assert project.render_key(pl) != tracked


def test_no_key_without_an_edit(home, project):
    project.plan_path.unlink()
    assert project.render_key() == ""


def test_versions_restore_and_undo(project):
    v2 = project.store_plan(make_plan(title="second"), "עריכה ידנית")
    assert v2 == "v002" and project.version_label("v002") == "עריכה ידנית"
    assert project.plan().title == "second"
    assert project.restore("v001").title == "t" and project.plan().title == "t"
    for bad in ("v999", "../v001", "v1"):
        with pytest.raises(FileNotFoundError):
            project.restore(bad)
    assert project.undo() == "v001"
    assert [v.stem for v in project.versions()] == ["v001"]
    assert project.undo() is None                  # nothing before the first version
    assert project.store_plan(make_plan(), "x") == "v003"   # an undone number is not reused


def test_baseline_is_claudes_own_edit(project):
    assert project.baseline_version().stem == "v001"
    project.store_plan(make_plan(title="reviewed"), LABEL_REVIEW)
    project.store_plan(make_plan(title="mine"), "עריכה ידנית")
    assert project.baseline_version().stem == "v002"        # Claude's edit after its own review
    # "edit from scratch": the comparison starts again from the new first edit
    project.store_plan(make_plan(title="again"), LABEL_FIRST)
    project.store_plan(make_plan(title="mine 2"), "עריכה ידנית")
    assert project.baseline_version().stem == "v004"


def test_files_are_replaced_whole(project):
    with project.edit_meta() as m:
        m["brief"] = "חדש"
    project.add_chat("user", "היי")
    project.save_hooks({"options": []})
    assert project.meta()["brief"] == "חדש" and project.chat()[0]["text"] == "היי" and project.hooks() == {"options": []}
    assert not list(project.dir.rglob("*.tmp"))
    json.loads((project.dir / "plan.json").read_text(encoding="utf-8"))
    EditPlan.load(project.dir / "plans" / "v001.json")
    project.save_hooks(None)
    assert project.hooks() is None


def test_index_is_reread_after_a_change(project):
    assert project.index()["language"] == "he"
    idx = project.index()
    idx["language"] = "en"
    project.save_index(idx)
    assert project.index()["language"] == "en"
