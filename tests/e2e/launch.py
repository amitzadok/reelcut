"""Start the reelcut web app for end-to-end tests, with a fake transcription.

The real speech-to-text model is a large download; the tests only need words with times. The model counts as
missing until the first file is transcribed, as on a new computer.
Usage: REELCUT_HOME=<dir> ANTHROPIC_BASE_URL=http://127.0.0.1:8799 ANTHROPIC_API_KEY=x python tests/e2e/launch.py [port]
"""
import os
import sys

# the key pasted on the home page goes to a folder of the test, never to this computer's reelcut
os.environ.setdefault("REELCUT_APP", os.environ.get("REELCUT_HOME", "projects").rstrip("/") + "-app")

import uvicorn  # noqa: E402

import reelcut.analyze as analyze  # noqa: E402
import reelcut.transcribe as transcribe  # noqa: E402
from reelcut.web.server import app  # noqa: E402

# with a filler word ("אה"), a long pause, and the last line said twice (a retake, for the decisions page)
WORDS = "שלום לכולם, היום אני אה אראה לכם איך עורכים רילז בקלות, עורכים רילז בקלות!".split()


heard = []   # files transcribed so far: the speech model "comes down" with the first one, as on a new computer


def fake_transcribe(audio, language, model):
    heard.append(audio)
    t, words = 0.5, []
    for n, w in enumerate(WORDS):
        if n == 8:
            t += 1.2  # a long pause, for the silence-removal test
        words.append({"start": round(t, 2), "end": round(t + 0.45, 2), "word": w})
        t += 0.55
    return [{"start": words[0]["start"], "end": words[5]["end"], "text": " ".join(WORDS[:6]), "words": words[:6]},
            {"start": words[6]["start"], "end": words[-1]["end"], "text": " ".join(WORDS[6:]), "words": words[6:]}]


analyze.transcribe = fake_transcribe
transcribe.model_ready = lambda language="he", model_name=None: bool(heard)
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765, log_level="warning")
