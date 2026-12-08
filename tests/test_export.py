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
    assert len(seq.findall("media/audio/track")) == 1          # nothing but the footage's own sound


def test_effects_and_voice_over_in_the_timeline(tmp_path):
    """Each sound lies on an audio track of its own kind of place: where the picture it starts on is."""
    from conftest import make_index, make_plan, seg

    index = make_index(tmp_path)
    # the reel: shot 1 at double speed (0-1s), a fade of 0.4s into shot 2 (0.6-2.6s), shot 3 (2.6-4.1s);
    # the sequence knows neither speed nor fades: shots at frames 0-60, 60-120, 120-165
    plan = make_plan([seg("c1", 0.0, 2.0, speed=2.0, transition="fade", transition_duration=0.4),
                      seg("c2", 1.0, 3.0, keep_audio=False), seg("c1", 4.0, 5.5)],
                     sounds=[{"file": "voice.m4a", "kind": "voice", "at": 1.6, "start": 0.5, "end": 600},     # one second into shot 2
                             {"file": "ding.m4a", "at": 0.5, "end": 0.4},                                      # half way through shot 1
                             {"file": "ding.m4a", "at": 2.0, "end": 0.4},                                      # while the voice-over is heard
                             {"file": "gone.m4a", "at": 1.0}])
    sounds = {"ding.m4a": {"path": tmp_path / "sounds" / "ding.m4a", "duration": 0.4},
              "voice.m4a": {"path": tmp_path / "sounds" / "voice.m4a", "duration": 2.5}}
    root = ET.fromstring(fcp7_xml(plan, index, "demo", sounds).split("<!DOCTYPE xmeml>")[1])
    seq = root.find("sequence")
    tracks = seq.findall("media/audio/track")
    assert len(tracks) == 3 and len(seq.findall("media/video/track")) == 1
    assert [len(t.findall("clipitem")) for t in tracks] == [2, 2, 1]             # the footage; a ding and the voice-over; the ding under it

    def item(ci):
        return (ci.findtext("name"),) + tuple(int(ci.findtext(k)) for k in ("start", "end", "in", "out"))

    a, b = tracks[1].findall("clipitem")
    assert item(a) == ("effect ding", 30, 42, 0, 12)                             # 0.5s of the reel is 1s into shot 1's footage
    assert item(b) == ("voice-over voice", 90, 150, 15, 75)                      # from its half second, for the two seconds it has left
    (c,) = tracks[2].findall("clipitem")
    assert item(c) == ("effect ding", 102, 114, 0, 12)
    assert a.findtext("sourcetrack/mediatype") == "audio" and a.findtext("duration") == "12" and b.findtext("duration") == "75"
    # a sound file is described once, as sound only, where it lies in the project
    described = {f.get("id"): f for f in root.iter("file") if f.find("pathurl") is not None}
    assert sorted(described) == ["file-c1", "file-c2", "file-sound-1", "file-sound-2"]
    ding = described["file-sound-1"]
    assert ding.findtext("pathurl").endswith("/sounds/ding.m4a") and ding.find("media/video") is None and ding.findtext("media/audio/channelcount") == "2"
    assert c.find("file").get("id") == "file-sound-1" and c.find("file").find("pathurl") is None
    assert seq.findtext("duration") == "165"
    # a voice-over that goes on after the last shot makes the sequence as long as it is
    plan.sounds[0].at = 3.6
    root = ET.fromstring(fcp7_xml(plan, index, "demo", sounds).split("<!DOCTYPE xmeml>")[1])
    assert root.findtext("sequence/duration") == "210"
    # and without the project's sounds the file is the cut alone
    assert len(ET.fromstring(fcp7_xml(plan, index, "demo").split("<!DOCTYPE xmeml>")[1]).findall("sequence/media/audio/track")) == 1
