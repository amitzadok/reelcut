"""The editor in the browser must agree with the renderer about time.

reelcut/web/static/timing.js repeats the arithmetic of plan.py and captions.py (where every shot
starts, how long the reel is, when every spoken word is on screen). If the two drift apart, the
timeline shows one thing and the video another, so both are run on the same plans and compared.
"""
import json
import random
import subprocess

import pytest

from reelcut.captions import output_words
from reelcut.plan import EditPlan

from conftest import NODE, ROOT, make_index, needs_node, seg

TIMING = ROOT / "reelcut" / "web" / "static" / "timing.js"
SCRIPT = """
const RC = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(cases.map(({ plan, clips }) => ({
  timeline: RC.timeline(plan).map((x) => [x.start, x.dur]),
  transitions: plan.segments.map((_, i) => RC.transAt(plan, i)),
  total: RC.totalDur(plan),
  words: RC.outputWords(plan, clips),
}))));
"""
TRANSITIONS = ["cut", "cut", "cut", "fade", "dissolve", "slideleft", "zoomin"]


def random_plan(rng: random.Random, index: dict) -> EditPlan:
    segs = []
    for _ in range(rng.randint(1, 8)):
        cid = rng.choice(["c1", "c1", "c2"])
        dur = index["clips"][cid]["duration"]
        start = round(rng.uniform(0, dur - 0.5), 2)
        end = round(min(dur, start + rng.uniform(0.15, 4.0)), 2)
        segs.append(seg(cid, start, end, keep_audio=rng.random() < 0.8, speed=rng.choice([0.5, 0.75, 1, 1, 1, 1.25, 1.5, 2]),
                        transition=rng.choice(TRANSITIONS), transition_duration=round(rng.uniform(0.05, 1.8), 2)))
    return EditPlan.model_validate({"title": "", "concept": "", "segments": segs, "overlays": [], "captions": True,
                                    "music_mood": None, "ig_caption": "", "hashtags": [], "cover_time": 0, "notes": ""})


@needs_node
def test_python_and_javascript_agree_on_timing(tmp_path):
    rng = random.Random(7)
    index = make_index(tmp_path)
    index["clips"]["c1"]["transcript"][0]["words"][2]["word"] = ""       # a word the creator hid
    clips = {cid: {"duration": c["duration"], "words": [w for line in c["transcript"] for w in line["words"]]}
             for cid, c in index["clips"].items()}
    plans = [random_plan(rng, index) for _ in range(300)]
    plans.append(EditPlan.model_validate({**plans[0].model_dump(), "segments": []}))
    out = subprocess.run([NODE, "-e", SCRIPT, str(TIMING)], input=json.dumps(
        [{"plan": p.model_dump(), "clips": clips} for p in plans]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    results = json.loads(out.stdout)
    assert len(results) == len(plans)
    spoken = 0
    for p, js in zip(plans, results):
        assert [v for row in js["timeline"] for v in row] == pytest.approx([v for row in p.timeline() for v in row], abs=1e-9)
        assert js["transitions"] == pytest.approx([p.transition_at(i) for i in range(len(p.segments))], abs=1e-9)
        assert js["total"] == pytest.approx(p.duration(), abs=1e-9)
        py_words = output_words(p, index)
        assert [w["word"] for w in js["words"]] == [w["word"] for w in py_words]
        assert [w["start"] for w in js["words"]] == pytest.approx([w["start"] for w in py_words], abs=1e-9)
        assert [w["end"] for w in js["words"]] == pytest.approx([w["end"] for w in py_words], abs=1e-9)
        spoken += len(py_words)
    assert spoken > 300      # the comparison really covered words, not only empty lists


@needs_node
def test_editing_helpers():
    """Texts that follow their shots, silence removal, cutting on the beat (tests/js/timing.test.js)."""
    out = subprocess.run([NODE, str(ROOT / "tests" / "js" / "timing.test.js")], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
