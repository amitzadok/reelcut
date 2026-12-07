"""Subtitles: which words show, when, and in which style."""
from reelcut.captions import build_ass, build_srt, caption_lines, clean_style, output_words

from conftest import make_plan, seg


def test_words_are_retimed_onto_the_reel(plan, index):
    words = output_words(plan, index)
    assert [w["word"] for w in words] == ["שלום", "לכולם,", "היום", "איך", "עורכים", "רילז"]
    assert abs(words[0]["start"] - 0.1) < 1e-9              # 0.5 in the clip, the shot starts at 0.4
    # "איך" is spoken from 3.35 on the reel, during the fade into shot 3: it shows from the middle of the fade
    assert abs(words[3]["start"] - 3.45) < 1e-9 and abs(words[3]["end"] - 3.65) < 1e-9
    assert all(a["end"] <= b["start"] + 1e-9 for a, b in zip(words, words[1:]))


def test_speed_and_muted_shots(index):
    p = make_plan([seg(start=0.4, end=2.05, speed=2.0), seg(start=4.7, end=6.4, keep_audio=False)], [])
    words = output_words(p, index)
    assert [w["word"] for w in words] == ["שלום", "לכולם,", "היום"]   # nothing from the muted shot
    assert abs(words[1]["start"] - (1.05 - 0.4) / 2) < 1e-9


def test_a_blanked_word_is_not_shown(plan, index):
    index["clips"]["c1"]["transcript"][0]["words"][1]["word"] = ""
    assert [w["word"] for w in output_words(plan, index)][:2] == ["שלום", "היום"]


def test_lines_never_overlap(index):
    # words that follow each other closely used to give lines that were on screen together
    p = make_plan([seg(start=0.4, end=6.4)], [])
    for n in range(1, 7):
        lines = caption_lines(p, index, n)
        assert sum(len(ln["words"]) for ln in lines) == 10
        assert all(len(ln["words"]) <= n for ln in lines)
        for a, b in zip(lines, lines[1:]):
            assert a["end"] <= b["start"] + 1e-9
        assert all(ln["end"] > ln["start"] for ln in lines)


def test_style_is_validated():
    s = clean_style({"size": 9999, "color": "red", "highlight": "#00ff00", "position": "sideways", "max_words": "x",
                     "box": 1, "font": "", "something": "else"}, "Heebo")
    assert s == {"font": "Heebo", "size": 130, "color": "#FFFFFF", "highlight": "#00ff00", "position": "bottom",
                 "box": True, "max_words": 3}
    assert clean_style(None)["font"] == "Arial"
    assert clean_style({"font": "A, B"})["font"] == "A  B"   # a comma would break the ASS style line


def test_ass_file_uses_the_style(plan, index, tmp_path):
    f = tmp_path / "a.ass"
    build_ass(plan, index, f, style={"font": "Heebo", "size": 100, "color": "#112233", "highlight": "#FF0000",
                                     "position": "top", "max_words": 2})
    text = f.read_text(encoding="utf-8")
    caption_style = next(ln for ln in text.splitlines() if ln.startswith("Style: Caption"))
    assert caption_style.startswith("Style: Caption,Heebo,100,&H00332211,")
    assert ",8,90,90,420,1" in caption_style                  # top of the frame
    spoken = [ln for ln in text.splitlines() if ",Caption," in ln and ln.startswith("Dialogue")]
    assert len(spoken) == 6                                    # one event per spoken word
    assert "{\\c&H000000FF&}שלום{\\c&H00332211&} לכולם," in spoken[0]
    assert sum(1 for ln in text.splitlines() if ",Hook," in ln or ",CTA," in ln) == 2


def test_no_subtitles_when_turned_off(index, tmp_path):
    f = tmp_path / "a.ass"
    build_ass(make_plan(captions=False), index, f)
    assert ",Caption," not in f.read_text(encoding="utf-8").split("[Events]")[1]


def test_srt(plan, index, tmp_path):
    f = tmp_path / "c.srt"
    assert build_srt(plan, index, f, max_words=5) == 3
    blocks = f.read_text(encoding="utf-8").strip().split("\n\n")
    assert blocks[0].splitlines() == ["1", "00:00:00,100 --> 00:00:01,200", "שלום לכולם,"]  # until the next line starts
