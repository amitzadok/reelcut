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
