"""Subtitles: which words show, when, and in which style."""
from reelcut.captions import (RLM, _chunks, build_ass, build_srt, caption_events, caption_lines, clean_style, max_chars_for,
                              output_words, text_box)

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
                 "box": True, "max_words": 3, "lead": 0.06, "punct": False}
    assert clean_style({"lead": 9})["lead"] == 0.3 and clean_style({"lead": "x"})["lead"] == 0.06
    assert clean_style(None)["font"] == "Arial"
    assert clean_style({"font": "A, B"})["font"] == "A  B"   # a comma would break the ASS style line


def test_ass_file_uses_the_style(plan, index, tmp_path):
    f = tmp_path / "a.ass"
    build_ass(plan, index, f, style={"font": "Heebo", "size": 100, "color": "#112233", "highlight": "#FF0000",
                                     "position": "top", "max_words": 2, "lead": 0})
    text = f.read_text(encoding="utf-8")
    caption_style = next(ln for ln in text.splitlines() if ln.startswith("Style: Caption"))
    assert caption_style.startswith("Style: Caption,Heebo,100,&H00332211,")
    assert caption_style.endswith(",8,90,90,420,-1")           # top of the frame; -1 = direction follows the letters
    spoken = [ln for ln in text.splitlines() if ",Caption," in ln and ln.startswith("Dialogue")]
    assert len(spoken) == 6                                    # one event per spoken word
    assert spoken[0].startswith("Dialogue: 0,0:00:00.10,0:00:00.65,Caption,")
    # the comma is not shown; every piece of the line starts with the right-to-left mark
    assert spoken[0].endswith(f",,{RLM}{{\\c&H000000FF&}}{RLM}שלום{{\\c&H00332211&}}{RLM} לכולם")
    assert sum(1 for ln in text.splitlines() if ",Hook," in ln or ",CTA," in ln) == 2


def test_every_style_lets_the_letters_decide_the_direction(plan, index, tmp_path):
    # Encoding 1 forces left-to-right: Hebrew words around the highlighted word swap places,
    # and punctuation lands on the wrong side
    f = tmp_path / "a.ass"
    build_ass(plan, index, f)
    styles = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.startswith("Style:")]
    assert len(styles) == 4 and all(ln.endswith(",-1") for ln in styles)


def test_hebrew_lines_are_marked_right_to_left_and_english_ones_are_not(index, tmp_path):
    index["clips"]["c1"]["transcript"][0]["words"][0]["word"] = "Hello"
    index["clips"]["c1"]["transcript"][0]["words"][1]["word"] = "world."
    p = make_plan(overlays=[
        {"text": "3 טיפים!\nבלי מאמץ", "start": 0, "end": 1, "position": "top", "style": "hook"},
        {"text": "Follow me!", "start": 0, "end": 1, "position": "bottom", "style": "cta"}])
    f = tmp_path / "a.ass"
    build_ass(p, index, f)
    events = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.startswith("Dialogue")]
    english = [ln for ln in events if "Hello" in ln]
    assert english and all(RLM not in ln for ln in english)
    hebrew = [ln for ln in events if "עורכים" in ln]
    assert hebrew and all(ln.count(RLM) == 3 for ln in hebrew)       # line start + after each colour change
    assert any(ln.endswith(f"}}{RLM}3 טיפים!\\N{RLM}בלי מאמץ") for ln in events)   # each row of a text on its own
    assert any(ln.endswith("}Follow me!") for ln in events)


def spoken_lines(path):
    return [ln for ln in path.read_text(encoding="utf-8").splitlines() if ",Caption," in ln and ln.startswith("Dialogue")]


def test_bottom_means_low_in_the_frame_and_subtitles_keep_clear_of_texts(index, tmp_path):
    """A text at the bottom sits just above the part Instagram covers (it used to sit near the
    middle, to stay off the subtitles). The subtitles are the ones that give way now."""
    f = tmp_path / "a.ass"
    speech = [seg(start=0.4, end=6.4)]                         # words from 0.1 to 5.9 on the reel
    one_row = {"text": "עקבו", "start": 0.0, "end": 6.0, "position": "bottom", "style": "cta"}
    p = make_plan(speech, [one_row])
    build_ass(p, index, f)
    text = f.read_text(encoding="utf-8")
    assert "{\\an2\\pos(540,1520)" in text                     # the text's bottom edge, 400 px above the frame's
    top, bottom = text_box(p.overlays[0])
    assert bottom == 1538 and top > 1360 + 6                   # under the subtitles, which stay where they were
    assert all(ev["shift"] == 0 for ev in caption_events(p, index, clean_style(None)))
    assert all(ln.split(",")[7] == "0" for ln in spoken_lines(f))

    # a text of two rows reaches into the subtitles' place: the lines shown with it move up, the others do not
    p = make_plan(speech, [{**one_row, "text": "עקבו לעוד\nטיפים כאלה", "end": 2.0}])
    events = caption_events(p, index, clean_style(None))
    with_text, after = [e for e in events if e["start"] < 1.9], [e for e in events if e["start"] > 2.6]
    shift = with_text[0]["shift"]
    assert shift > 10 and all(e["shift"] == shift for e in with_text) and after and all(e["shift"] == 0 for e in after)
    assert 1360 + 6 - shift < text_box(p.overlays[0])[0]       # the line's lower edge is now above the text
    line = {}                                                  # one line never jumps while it is on screen
    for e in events:
        assert line.setdefault(tuple(e["words"]), e["shift"]) == e["shift"]
    build_ass(p, index, f)
    assert spoken_lines(f)[0].split(",")[7] == str(560 + shift) and spoken_lines(f)[-1].split(",")[7] == "0"

    # subtitles at the top move down from under a title; in the middle they are placed under the text
    top_text = [{"text": "פתיחה", "start": 0.0, "end": 6.0, "position": "top", "style": "hook"}]
    build_ass(make_plan(speech, top_text), index, f, style={"position": "top"})
    assert int(spoken_lines(f)[0].split(",")[7]) > 420 + 20
    build_ass(make_plan(speech, [{**top_text[0], "position": "center"}]), index, f, style={"position": "center"})
    first = spoken_lines(f)[0]
    assert "{\\an5\\pos(540," in first and int(first.split("pos(540,")[1].split(")")[0]) > 960 + 86 / 2 + 84 / 2
    build_ass(make_plan(speech, top_text), index, f)           # a text somewhere else in the frame moves nothing
    assert all(ln.split(",")[7] == "0" and "\\pos" not in ln for ln in spoken_lines(f))


def test_punctuation_and_timing_follow_the_style(plan, index, tmp_path):
    f = tmp_path / "a.ass"
    build_ass(plan, index, f, style={"punct": True, "lead": 0.1})
    spoken = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ",Caption," in ln and ln.startswith("Dialogue")]
    assert spoken[0].endswith("לכולם,")
    assert spoken[0].startswith("Dialogue: 0,0:00:00.00,0:00:00.55,")   # 0.1 -> 0.0, 0.65 -> 0.55: a tenth early
    build_ass(plan, index, f, style={"lead": -0.2})
    late = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ",Caption," in ln and ln.startswith("Dialogue")]
    assert late[0].startswith("Dialogue: 0,0:00:00.30,")


def test_lines_are_even_and_fit_the_frame():
    def lines(words, n, chars=19):
        ws = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.3} for i, w in enumerate(words)]
        return [" ".join(w["word"] for w in c) for c in _chunks(ws, n, chars)]

    assert lines("אחת שתיים שלוש ארבע".split(), 3) == ["אחת שתיים", "שלוש ארבע"]          # not 3 and a lonely word
    assert lines("א ב ג ד ה ו ז".split(), 3) == ["א ב ג", "ד ה", "ו ז"]
    assert lines("אחת שתיים, שלוש ארבע".split(), 3) == ["אחת שתיים,", "שלוש ארבע"]         # a comma ends a line
    assert lines("התארגנויותיהם המשמעותיות והמפתיעות".split(), 3) == ["התארגנויותיהם", "המשמעותיות", "והמפתיעות"]
    assert max_chars_for(84) == 19 and max_chars_for(130) < max_chars_for(48)


def test_a_line_stays_through_a_short_breath(index):
    p = make_plan([seg(start=0.4, end=3.7)], [])
    lines = caption_lines(p, index, 3)
    first = next(ln for ln in lines if ln["words"][-1]["word"] == "לכולם,")   # ends 0.1s before "היום" starts
    nxt = lines[lines.index(first) + 1]
    assert first["end"] == nxt["start"]                       # no blink between the two lines
    assert lines[-1]["end"] == lines[-1]["words"][-1]["end"] + 0.4   # after the last word it lingers a moment


def test_no_subtitles_when_turned_off(index, tmp_path):
    f = tmp_path / "a.ass"
    build_ass(make_plan(captions=False), index, f)
    assert ",Caption," not in f.read_text(encoding="utf-8").split("[Events]")[1]


def test_srt(plan, index, tmp_path):
    f = tmp_path / "c.srt"
    assert build_srt(plan, index, f, max_words=5) == 3
    blocks = f.read_text(encoding="utf-8").strip().split("\n\n")
    assert blocks[0].splitlines() == ["1", "00:00:00,100 --> 00:00:01,200", "שלום לכולם,"]  # until the next line starts


def test_a_text_placed_and_styled_by_hand(index, tmp_path):
    """A text keeps the look of its style until the creator changes something about it. What they
    change is written as a style of that text's own, and its place as the point its middle sits on."""
    f = tmp_path / "a.ass"
    plain = {"text": "כותרת", "start": 0, "end": 2, "position": "top", "style": "hook"}
    build_ass(make_plan(overlays=[plain]), index, f)
    before = f.read_text(encoding="utf-8")
    assert "Style: T" not in before and ",Hook,," in before and "{\\an8\\pos(540,330)" in before

    # only moved: the style of every hook text, on its own point
    build_ass(make_plan(overlays=[{**plain, "x": 0.25, "y": 0.6, "animation": "slide"}]), index, f)
    moved = f.read_text(encoding="utf-8")
    assert "Style: T" not in moved and ",Hook,," in moved and "{\\an5\\move(270,1222,270,1152,0,220)" in moved
    assert moved.split("[Events]")[0] == before.split("[Events]")[0]      # nothing else about the file changed

    # restyled: larger yellow letters on a blue box, in another font; two texts that look alike share a style
    styled = {**plain, "size": 1.5, "color": "#FFE500", "box": "#0000AA", "font": "Rubik, Bold"}
    bare = {**plain, "text": "בלי רקע", "style": "cta", "box": "none", "color": "#101010", "x": 0.5, "y": 0.5}
    build_ass(make_plan(overlays=[styled, {**styled, "text": "עוד אחת"}, bare, plain]), index, f, font="Arial")
    text = f.read_text(encoding="utf-8")
    own = [ln for ln in text.splitlines() if ln.startswith("Style: T")]
    assert len(own) == 2 and all(ln.endswith(",-1") for ln in own)
    assert own[0] == "Style: T1,Rubik  Bold,129,&H0000E5FF,&H0000E5FF,&H00AA0000,&H00AA0000,1,0,0,0,100,100,0,0,3,27,0,5,90,90,0,-1"
    # no box: an outline instead, white around dark letters
    assert own[1] == "Style: T2,Arial,70,&H00101010,&H00101010,&H00FFFFFF,&H96000000,1,0,0,0,100,100,0,0,1,5,2,5,90,90,0,-1"
    events = [ln for ln in text.splitlines() if ln.startswith("Dialogue: 1")]
    assert [ln.split(",")[3] for ln in events] == ["T1", "T1", "T2", "Hook"]
    assert "{\\an5\\pos(540,960)" in events[2] and "{\\an8\\pos(540,330)" in events[0]


def test_subtitles_give_way_to_a_text_placed_over_them_and_to_no_other(index):
    speech = [seg(start=0.4, end=6.4)]
    st = clean_style(None)                                     # subtitles at the bottom: their line is at 1276-1360
    text = {"text": "כאן", "start": 0.0, "end": 6.0, "position": "top", "style": "label"}
    shift = lambda o: {e["shift"] for e in caption_events(make_plan(speech, [o]), index, st)}  # noqa: E731
    assert shift(text) == {0}
    assert shift({**text, "x": 0.5, "y": 0.3}) == {0}          # placed far from them
    over = shift({**text, "x": 0.2, "y": 0.69})                # placed on their line: they move up, clear of it
    top = text_box(make_plan(speech, [{**text, "x": 0.2, "y": 0.69}]).overlays[0])[0]
    assert len(over) == 1 and 1360 + 6 - over.pop() < top
    # a larger text takes more room
    assert text_box(make_plan(speech, [{**text, "size": 2}]).overlays[0])[1] > text_box(make_plan(speech, [text]).overlays[0])[1] + 60
    # a text that fills the frame leaves the subtitles nowhere to go: they stay
    huge = {**text, "text": "\n".join(["שורה"] * 9), "size": 3, "x": 0.5, "y": 0.5}
    assert shift(huge) == {0}
    # subtitles in the middle move down from under a text placed on the middle
    mid = clean_style({"position": "center"})
    events = caption_events(make_plan(speech, [{**text, "x": 0.7, "y": 0.5}]), index, mid)
    assert events and all(e["shift"] > 30 for e in events)
