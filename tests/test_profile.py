"""The style profile: what counts as data, and learning from the same reel only once."""
from types import SimpleNamespace

from reelcut import profile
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
