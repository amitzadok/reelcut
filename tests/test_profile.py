"""The style profile: what counts as data, and learning from the same reel only once."""
import hashlib
import json
from types import SimpleNamespace

from reelcut import profile
from reelcut.plan import Layer, LevelPoint, Sound
from reelcut.project import Project

from conftest import make_plan


class FakeClaude:
    """Stands in for the Anthropic client: remembers what it was asked, answers with fixed rules."""

    def __init__(self):
        self.asked = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kw):
        self.asked.append(kw)
        upd = profile.ProfileUpdate(summary="עורך מהיר", insights=[], rules=[
            profile.Rule(text="שוט ראשון קצר", category="hook", confidence=9),
            profile.Rule(text="בלי מעברים", category="transitions", confidence=2),
        ])
        return SimpleNamespace(stop_reason="end_turn", parsed_output=upd)


def test_only_real_numbers_count():
    meta = {"performance": {"views": 1200, "likes": 0, "saves": None, "url": "https://x", "updated": 123.0,
                            "avg_watch_s": 6.5, "shares": "7"}}
    assert profile.perf_numbers(meta) == {"views": 1200, "avg_watch_s": 6.5}
    assert profile.perf_numbers({}) == {} and profile.perf_numbers({"performance": {}}) == {}


def test_learning_twice_from_the_same_reel_asks_claude_once(project, monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(profile, "_client", lambda: fake)
    profile.save({**profile.load(), "rules": [{"text": "בלי מעברים", "category": "transitions", "source": "user"}]})
    assert not profile.up_to_date(project)

    prof = profile.learn(project, Project.all())
    assert len(fake.asked) == 1 and profile.up_to_date(project)
    assert prof["learned"] == ["demo"]
    # the creator's own rule stays theirs (not duplicated as a learned rule); confidence stays 1-5
    assert [(r["text"], r["source"], r.get("confidence")) for r in prof["rules"]] == [
        ("בלי מעברים", "user", None), ("שוט ראשון קצר", "learned", 5)]
    assert '"already_learned_from_this_project": false' in fake.asked[0]["messages"][0]["content"]

    profile.learn(project, Project.all())                      # same edit, same numbers
    assert len(fake.asked) == 1

    with project.edit_meta() as m:                             # new numbers: worth another look,
        m["performance"] = {"views": 5000, "updated": 1.0}     # flagged as the same reel
    assert not profile.up_to_date(project)
    profile.learn(project, Project.all())
    assert len(fake.asked) == 2
    sent = fake.asked[1]["messages"][0]["content"]
    assert '"already_learned_from_this_project": true' in sent and '"views": 5000' in sent
    assert profile.load()["learned"] == ["demo"]

    with project.edit_meta() as m:                             # only the timestamp changed: nothing new
        m["performance"]["updated"] = 2.0
    assert profile.up_to_date(project)

    project.save_current(make_plan(title="other", overlays=[]))  # the edit changed
    assert not profile.up_to_date(project)


def test_profile_text_for_claude():
    assert profile.prompt_text({"enabled": True, "rules": []}) == ""
    p = {"enabled": True, "summary": "סיכום", "rules": [{"text": "א", "source": "user"}, {"text": "ב"}]}
    assert profile.prompt_text(p) == "סיכום\n- א (the creator wrote this)\n- ב"
    assert profile.prompt_text({**p, "enabled": False}) == ""


def test_stats(plan):
    st = profile.plan_stats(plan)
    assert st["shots"] == 3 and st["length_s"] in (4.9, 5.0) and st["speech_shots"] == 2 and st["first_shot_s"] == 1.65
    assert st["transitions"] == {"cut": 1, "fade": 1} and st["hook_overlay_in_first_2s"] is True


def test_what_lies_on_top_of_the_shots_is_evidence_too(project, monkeypatch):
    """Learning sees texts with their place and look, layers, effects and voice-over and the music, each with the
    shot under it, in Claude's first edit and in the edit the creator approved; and the song under the reel."""
    fake = FakeClaude()
    monkeypatch.setattr(profile, "_client", lambda: fake)
    first = project.plan()
    mine = first.model_copy(deep=True)
    mine.overlays[0].x, mine.overlays[0].y, mine.overlays[0].size, mine.overlays[0].color = 0.5, 0.2, 0.8, "#FFE500"
    mine.layers = [Layer(kind="clip", clip_id="c2", start=3.0, end=5.0, at=3.5, fade=0.2),                   # B-roll over the payoff
                   Layer(kind="image", image="logo.png", at=0.0, end=mine.duration(), size=0.2, x=0.85, y=0.15)]
    mine.sounds = [Sound(file="whoosh.m4a", at=1.6, end=0.8, volume=0.7), Sound(file="voice.m4a", kind="voice", at=0.2, end=3.0)]
    mine.music_start, mine.music_levels = 32.5, [LevelPoint(t=3.4, v=1.0), LevelPoint(t=3.6, v=0.3)]
    project.save_current(mine)
    with project.edit_meta() as m:
        m["music"], m["music_volume"] = "/somewhere/song.mp3", 0.3

    top = profile.on_top(mine)
    title, cta = top["texts"]
    assert title == {"text": "פתיחה", "style": "hook", "animation": "fade", "at": 0.0, "seconds": 1.5, "placed_by_hand": True,
                     "x": 0.5, "y": 0.2, "size": 0.8, "color": "#FFE500", "over_shot": 1, "shot_role": "hook", "shot_speaks": True}
    assert cta["position"] == "bottom" and "placed_by_hand" not in cta and "size" not in cta and cta["over_shot"] == 3
    broll, logo = top["layers"]
    assert broll == {"kind": "clip", "shows": "c2", "at": 3.5, "seconds": 2.0, "covers_the_frame": True, "fade": 0.2,
                     "over_shot": 3, "shot_role": "payoff", "shot_speaks": True}
    assert logo["over_the_whole_reel"] and (logo["window_size"], logo["x"], logo["y"]) == (0.2, 0.85, 0.15) and logo["shows"] == "logo.png"
    whoosh, voice = top["sounds"]
    assert (whoosh["from_nearest_cut"], whoosh["over_shot"], whoosh["shot_speaks"], whoosh["volume"]) == (-0.05, 1, True, 0.7)
    assert (voice["kind"], voice["seconds"], voice["from_nearest_cut"]) == ("voice", 3.0, 0.2)
    assert top["music"] == {"song_starts_at_second": 32.5, "level_points": [
        {"t": 3.4, "level": 1.0, "over_shot": 3, "shot_role": "payoff", "shot_speaks": True},
        {"t": 3.6, "level": 0.3, "over_shot": 3, "shot_role": "payoff", "shot_speaks": True}]}
    assert top["voice_clean_up"] == {"less_background_noise": False, "even_speech_level": False}
    assert profile.on_top(first)["layers"] == [] and profile.on_top(first)["music"] == {}
    assert profile.plan_stats(mine)["texts_placed_by_hand"] == 1 and profile.plan_stats(mine)["layers"] == 2

    profile.learn(project, Project.all())
    sent = json.loads(fake.asked[0]["messages"][0]["content"].split("# New evidence\n\n", 1)[1].rsplit("\n\nReturn", 1)[0])
    assert sent["approved_edit"]["on_top"] == json.loads(json.dumps(top, ensure_ascii=False))
    assert sent["ai_first_edit"]["on_top"]["sounds"] == [] and sent["music_track"] == {"song": "song.mp3", "volume": 0.3}
    system = fake.asked[0]["system"]
    assert "on_top" in system and "music_track" in system and "never\nhow they sound" in system
    assert {"layers", "sounds", "music"} <= set(profile.CATEGORIES)


def test_a_change_on_top_of_the_shots_is_learned_from_again(project, monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(profile, "_client", lambda: fake)
    plan = project.plan()
    # a reel learned from before learning looked at layers, sounds and music has the signature it had then
    old = {"segments": plan.model_dump()["segments"], "overlays": plan.model_dump()["overlays"], "captions": plan.captions, "numbers": {}}
    assert profile._signature(plan, {}) == hashlib.sha1(json.dumps(old, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    profile.learn(project, Project.all())
    assert profile.up_to_date(project) and len(fake.asked) == 1
    changes = [lambda p, m: p.sounds.append(Sound(file="whoosh.m4a", at=1.6, end=0.8)),
               lambda p, m: p.layers.append(Layer(kind="clip", clip_id="c2", start=1.0, end=2.0, at=3.5)),
               lambda p, m: p.music_levels.append(LevelPoint(t=2.0, v=0.4)),
               lambda p, m: setattr(p, "music_start", 12.0),
               lambda p, m: m.update(music="song.mp3"),
               lambda p, m: m.update(music_volume=0.6),
               lambda p, m: m.update(use_music=False)]
    for k, change in enumerate(changes):
        plan = project.plan().model_copy(deep=True)
        with project.edit_meta() as m:
            change(plan, m)
        project.save_current(plan)
        assert not profile.up_to_date(project), k                # something new to learn from
        profile.learn(project, Project.all())
        assert profile.up_to_date(project) and len(fake.asked) == k + 2


def test_a_weak_rule_says_so_and_a_rule_counts_as_asking():
    from reelcut.director import _system

    p = {"enabled": True, "summary": "", "rules": [{"text": "ווש על כל חיתוך", "category": "sounds", "confidence": 1, "source": "learned"},
                                                   {"text": "לוגו בפינה", "category": "layers", "confidence": 4, "source": "learned"}]}
    assert profile.prompt_text(p) == "- ווש על כל חיתוך (seen in few reels: a weak preference)\n- לוגו בפינה"
    style = _system(profile.prompt_text(p))[1]["text"]
    assert "counts as their asking" in style and "Use only files that are in this reel's lists" in style
    assert "no reason to change what is already in an edit" in style


def test_every_category_has_a_name_in_the_app():
    from conftest import ROOT

    app = (ROOT / "reelcut" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    cats = app.split("const CATS = {", 1)[1].split("};", 1)[0]
    assert {c.split(":")[0].strip() for c in cats.split(",")} == set(profile.CATEGORIES)
