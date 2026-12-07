"""The timeline file for Premiere / DaVinci (Final Cut 7 XML)."""
from xml.etree import ElementTree as ET

from reelcut.export import fcp7_xml


def test_timeline_xml(plan, index):
    text = fcp7_xml(plan, index, "demo")
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>')
    root = ET.fromstring(text.split("<!DOCTYPE xmeml>")[1])
    seq = root.find("sequence")
    assert seq.findtext("name") == "demo" and seq.findtext("rate/timebase") == "30"
    fmt = seq.find("media/video/format/samplecharacteristics")
    assert (fmt.findtext("width"), fmt.findtext("height")) == ("1080", "1920")

    video = seq.findall("media/video/track/clipitem")
    audio = seq.findall("media/audio/track/clipitem")
    assert len(video) == 3 and len(audio) == 2                 # the silent b-roll has no audio item

    def nums(ci):
        return tuple(int(ci.findtext(k)) for k in ("start", "end", "in", "out"))

    # shot 1: 0.4-2.05s of a 30fps clip; shot 2: 1.0-3.0s of a 29.97fps clip; cuts only, back to back
    assert nums(video[0]) == (0, 50, 12, 62)
    assert nums(video[1]) == (50, 110, 30, 90)
    assert nums(video[2]) == (110, 161, 141, 192)
    assert seq.findtext("duration") == "161"
    assert video[1].findtext("rate/ntsc") == "TRUE" and video[0].findtext("rate/ntsc") == "FALSE"

    # a source file is described once; later uses refer to it by id
    files = root.iter("file")
    described = [f for f in files if f.find("pathurl") is not None]
    assert sorted(f.get("id") for f in described) == ["file-c1", "file-c2"]
    url = described[0].findtext("pathurl")
    assert url.startswith("file://localhost/") and url.endswith("/talk.mp4")
    assert video[2].find("file").get("id") == "file-c1" and video[2].find("file").find("pathurl") is None
