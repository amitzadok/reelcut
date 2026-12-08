"""A stand-in for the Claude API, for end-to-end tests: no key, no cost, fixed answers.

Speaks just enough of the Messages API for reelcut: streamed (SSE) replies for the director
calls and a plain JSON reply for the style-profile call. A first edit and the openings come back
as JSON; a change to an edit comes back as tool calls (edit_segments, add_layer, ...), and the
request that follows them, with the tools' answers, gets the message for the creator. Run it,
then start reelcut with
ANTHROPIC_BASE_URL=http://127.0.0.1:8799 ANTHROPIC_API_KEY=x
"""
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8799

PLAN = {"title": "בדיקה", "concept": "מבחן", "segments": [
    {"clip_id": "c1", "start": 0.4, "end": 3.2, "role": "hook", "reframe": "auto", "keep_audio": True, "speed": 1.0, "reason": "פתיחה", "transition": "cut"},
    {"clip_id": "c2", "start": 1.0, "end": 3.0, "role": "broll", "reframe": "center", "keep_audio": False, "speed": 1.0, "reason": "ויזואל",
     "transition": "dissolve", "transition_duration": 0.4},
    {"clip_id": "c1", "start": 3.3, "end": 7.8, "role": "payoff", "reframe": "left", "keep_audio": True, "speed": 1.0, "reason": "סיום", "zoom": "punch", "look": "warm"},
    {"clip_id": "c9", "start": 0, "end": 1, "role": "beat", "reframe": "auto", "keep_audio": True, "speed": 1.0, "reason": "a clip that does not exist"}],
    "overlays": [{"text": "ככה עורכים רילז ב-30 שניות", "start": 0, "end": 2.5, "position": "top", "style": "hook", "animation": "pop"},
                 {"text": "עקבו לעוד טיפים", "start": 7.5, "end": 9.3, "position": "bottom", "style": "cta"}],
    "captions": True, "music_mood": "קליל", "ig_caption": "נסו את זה!", "hashtags": ["רילז", "עריכה"], "cover_time": 1.0, "notes": "חסר שוט סיום ברור. כדאי לצלם אחד, קצר, מול המצלמה, ולהעלות אותו לפרויקט.", "fade_out": True}

HOOKS = {"reply": "הנה שלוש פתיחות שונות. בחרו אחת ואחליף את הפתיחה.", "options": [
    {"title": "השורה החזקה", "why": "פותח ישר במשפט שמסביר מה מרוויחים.",
     "segments": [{"clip_id": "c1", "start": 3.3, "end": 5.5, "role": "hook", "reframe": "auto", "keep_audio": True, "speed": 1.0, "reason": "המשפט המרכזי"}],
     "overlay": {"text": "הטריק שחוסך שעות", "start": 0, "end": 2.0, "position": "top", "style": "hook", "animation": "pop"}},
    {"title": "ויזואל מפתיע", "why": "תמונה חזקה בלי מילים עוצרת את הגלילה.",
     "segments": [{"clip_id": "c2", "start": 2.0, "end": 3.4, "role": "hook", "reframe": "center", "keep_audio": False, "speed": 1.0, "reason": "השוט הכי יפה"}],
     "overlay": None},
    {"title": "שאלה על המסך", "why": "שאלה גורמת לצופה לחכות לתשובה.",
     "segments": [{"clip_id": "c1", "start": 0.4, "end": 1.6, "role": "hook", "reframe": "auto", "keep_audio": True, "speed": 1.0, "reason": "פתיחה קצרה"}],
     "overlay": {"text": "איך עורכים רילז בדקה?", "start": 0, "end": 1.2, "position": "center", "style": "hook", "animation": "fade"}}]}

LEARNED = {"summary": "קצב מהיר, פתיחה בפנים, טקסט הוק גדול בשנייה הראשונה.",
           "rules": [{"text": "לפתוח בשוט פנים עם הוק מדובר", "category": "hook", "confidence": 4},
                     {"text": "שוטים קצרים, ממוצע מתחת ל-2 שניות", "category": "pacing", "confidence": 3}],
           "insights": ["רילז עם הוק טקסט בשנייה הראשונה קיבלו פי 2 שמירות"]}
reviews = 0


def answer(system: str, texts: list) -> dict:
    """The JSON of a first edit, of the openings, or of the learned style."""
    if "editing fingerprint" in system:
        return LEARNED
    if any(t.startswith("# Three alternative openings") for t in texts):
        return HOOKS
    return {"reply": "בניתי עריכה של כ-9 שניות: פתיחה בהוק מדובר, B-roll באמצע ושיא בסוף.", "changed": True, "plan": PLAN}


def listed(texts: list) -> dict:
    """The edit as reelcut lists it for Claude: {"reel": {...}, "s": [segments], "t": [texts], "l": [layers], "a": [sounds]}."""
    block = next(t for t in texts if t.startswith("# The edit as it is now"))
    out = {"reel": {}, "s": [], "t": [], "l": [], "a": []}
    for line in block.split("\n\n", 1)[1].splitlines():
        if line.startswith("reel: "):
            out["reel"] = json.loads(line[6:])
        elif line.startswith("{"):
            row = json.loads(line)
            out[row["id"][0]].append(row)
    return out


def edit(system: str, texts: list, tools: str, first: bool) -> tuple:
    """A change to the edit: (message for the creator, tool calls [(name, input)], the tool failures that are expected).
    `first`: the request that opens the conversation (the next one carries the tools' answers)."""
    global reviews
    now = listed(texts)
    segs = now["s"]
    last_c1 = [s for s in segs if s["clip_id"] == "c1"][-1:]
    if any(t.startswith("# Review of the rendered preview") for t in texts):
        reviews += 1 if first else 0
        if first and reviews > 1:
            return "צפיתי בתצוגה: המסגור והטקסטים עובדים, אין מה לתקן.", [], []
        return ("בדקתי את התצוגה: קיצרתי את טקסט הפתיחה שגלש, והזזתי את המסגור של שוט 2.",
                [("edit_segments", {"ids": [segs[1]["id"]], "reframe": "right"}),
                 ("edit_texts", {"ids": [now["t"][0]["id"]], "text": "ככה עורכים רילז"})], [])
    msg = next(t for t in texts if t.startswith("# The creator's new message"))
    if "כל התמונה" in msg:
        # the whole picture on the first wide shot, with a zoom that has no place there (reelcut takes it off).
        # Said only when Claude was told about it: in its instructions and in the tools' fields.
        k = next(s for s in segs if s["clip_id"] == "c1")
        told = '"fit"' in system and '"fit"' in tools
        return ("הקטע מוצג עכשיו במלואו, עם רקע מטושטש." if told else "לא סופר לי על fit.",
                [("edit_segments", {"ids": [k["id"]], "reframe": "fit", "zoom": "punch", "zoom_amount": 1.5})], [])
    if "מעל הדיבור" in msg:
        # B-roll over speech: a new layer, placed by the footage it goes over (0.5s into the last piece of c1).
        # Said only when Claude was told about layers.
        told = "`layers`" in system and "over_clip" in tools
        return ("הוספתי שכבת בי-רול מעל הדיבור." if told else "לא סופר לי על שכבות.",
                [("add_layer", {"kind": "clip", "clip_id": "c2", "start": 3.0, "end": 4.2,
                                "over_clip": "c1", "over_time": round(last_c1[0]["start"] + 0.5, 2)})], [])
    if "אפקט" in msg:
        # an effect on the cut into the last piece of c1: a new sound, placed by the footage it starts over, from the
        # first file in the list of uploaded sounds; and one from a file nobody uploaded (reelcut refuses it, and says
        # so in that tool's answer). Said only when Claude was told about sounds.
        brief = next((t for t in texts if "Uploaded sounds" in t), "")
        name = brief.split("Uploaded sounds", 1)[1].split("): ", 1)[1].split(" (")[0] if brief else "none.m4a"
        told = "`sounds`" in system and "list of uploaded sounds" in system and "over_clip" in tools
        return ("הוספתי את האפקט על החיתוך." if told else "לא סופר לי על צלילים.",
                [("add_sound", {"file": name, "over_clip": "c1", "over_time": last_c1[0]["start"], "end": 600, "volume": 0.8}),
                 ("add_sound", {"file": "invented.m4a", "at": 1.0, "end": 2.0})], ["invented.m4a"])
    if "רעש" in msg:
        # noise behind the voice: the switch of the voice clean-up, and nothing else. Said only when Claude was told about it.
        told = "`clean_voice`" in system and "clean_voice" in tools and "even_voice" in tools
        return "הפעלתי את הפחתת רעש הרקע." if told else "לא סופר לי על ניקוי קול.", [("edit_reel", {"clean_voice": True})], []
    if "מהחומר החדש" in msg:
        # a piece of the footage that came in last goes in at the end: the list of footage Claude gets holds
        # what was added while the reel was being edited too
        ids = re.findall(r"## Clip (c\d+)  \(", "\n".join(texts))
        if not ids:
            return "לא סופר לי על חומר הגלם.", [], []
        return (f"הוספתי בסוף קטע מ-{ids[-1]}.",
                [("add_segment", {"clip_id": ids[-1], "start": 0.5, "end": 2.0, "role": "broll", "reframe": "auto",
                                  "keep_audio": False, "speed": 1, "reason": "מהחומר החדש", "after": "end"})], [])
    if "את התמונה מ" in msg:
        # a photo of the footage goes in at the end, with not a word about its zoom (reelcut gives a photo that comes
        # like that a slow push-in). Said only when Claude was told about photos, and which clip is one.
        found = re.search(r"## Clip (c\d+)  \([^)]*\)\na PHOTO", "\n".join(texts))
        if not ("PHOTO in the footage list" in system and found):
            return "לא סופר לי על תמונות.", [], []
        return ("הכנסתי את התמונה בסוף.",
                [("add_segment", {"clip_id": found.group(1), "start": 0, "end": 2.5, "role": "beat", "reframe": "auto",
                                  "keep_audio": False, "speed": 1, "reason": "התמונה מהחופשה", "after": "end"})], [])
    if "זום על המילה" in msg:
        # a zoom on a word of the last piece of c1, drawn with zoom points: a quick move in, held for the word, and back
        # out. Nothing is said about any other piece, so the zoom points the creator drew on one stay.
        # Said only when Claude was told about zoom points.
        a = last_c1[0]["start"] + 0.4
        told = '"keys"' in system and "`zooms`" in system and '"zooms"' in tools
        return ("הוספתי זום על המילה." if told else "לא סופר לי על נקודות זום.",
                [("edit_segments", {"ids": [last_c1[0]["id"]], "zoom": "keys",
                                    "zooms": [{"t": round(a - 0.12, 2), "v": 1.0}, {"t": round(a, 2), "v": 1.5},
                                              {"t": round(a + 0.4, 2), "v": 1.5}, {"t": round(a + 0.6, 2), "v": 1.0}]})], [])
    if "?" in msg.split("\n\n", 1)[1].split("\n")[0]:
        # a question: no tool, and an answer longer than Claude is asked to write (the chat has to fold it)
        return ("אפשר לחזק את הפתיחה: לקצר את השנייה הראשונה ולהוסיף קירוב. " + "עוד פרט שאפשר לשקול בהמשך העריכה. " * 8 +
                "רוצה שאעשה את זה?"), [], []
    # anything else: the opening half a second shorter, every piece after the third out, a new title
    calls = [("edit_segments", {"ids": [segs[0]["id"]], "start": round(segs[0]["start"] + 0.5, 2)})]
    if len(segs) > 3:
        calls.append(("remove", {"ids": [s["id"] for s in segs[3:]]}))
    calls.append(("edit_reel", {"title": "בדיקה מקוצרת"}))
    return "קיצרתי את הפתיחה בחצי שנייה והסרתי שוט מיותר.", calls, []


def after_tools(reply: str, expected: list, results: list, shown: bool) -> str:
    """The message for the creator once the tools answered. A tool that failed when it should not have, or an edit
    that was not shown again after it changed, is said here, where a test that waits for the usual message sees it."""
    failed = [str(r.get("content")) for r in results if r.get("is_error")]
    wrong = [f for f in failed if not any(e in f for e in expected)] + [e for e in expected if not any(e in f for f in failed)]
    if wrong:
        return "כלי נכשל: " + " | ".join(wrong)
    if not shown:
        return "העריכה לא הוצגה לי אחרי השינוי."
    return reply


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        system = body.get("system", "")
        if isinstance(system, list):
            system = " ".join(b.get("text", "") for b in system)
        content = body["messages"][0]["content"]
        texts = [content] if isinstance(content, str) else [b["text"] for b in content if b["type"] == "text"]
        images = 0 if isinstance(content, str) else sum(1 for b in content if b["type"] == "image")
        print("REQ", "stream" if body.get("stream") else "plain", "|", system[:40].replace("\n", " "), "| images:", images,
              "| max_tokens:", body.get("max_tokens"), "| effort:", body.get("output_config", {}).get("effort"),
              "| tools:", len(body.get("tools") or []), "| messages:", len(body["messages"]), file=sys.stderr, flush=True)
        calls = []
        if body.get("tools"):  # a change to an edit: tool calls first, then, when their answers come, the message
            first = len(body["messages"]) == 1
            text, calls, expected = edit(system, texts, json.dumps(body["tools"]), first)
            if not first:
                back = body["messages"][-1]["content"]
                text = after_tools(text, expected, [b for b in back if b["type"] == "tool_result"],
                                   any(b["type"] == "text" and b["text"].startswith("# The edit as it is now") for b in back))
                calls = []
        else:
            text = json.dumps(answer(system, texts), ensure_ascii=False)
        msg = {"id": "msg_test", "type": "message", "role": "assistant", "model": body["model"], "stop_sequence": None,
               "usage": {"input_tokens": 1, "output_tokens": 1}}
        if not body.get("stream"):
            data = json.dumps({**msg, "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

        def event(name: str, data: dict) -> None:
            self.wfile.write(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n".encode())
            self.wfile.flush()

        event("message_start", {"message": {**msg, "stop_reason": None, "content": []}})
        time.sleep(0.4)  # long enough for the UI to show that Claude is working
        blocks = 0
        if not calls:  # with tool calls Claude keeps its message for the end
            event("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}})
            step = max(1, len(text) // 5)
            for i in range(0, len(text), step):
                event("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text[i:i + step]}})
                time.sleep(0.05)
            event("content_block_stop", {"index": 0})
            blocks = 1
        for k, (name, given) in enumerate(calls):
            event("content_block_start", {"index": blocks + k, "content_block": {"type": "tool_use", "id": f"toolu_{k + 1:02d}", "name": name, "input": {}}})
            raw = json.dumps(given, ensure_ascii=False)
            half = len(raw) // 2  # the input arrives in pieces, as it does from the API
            for part in (raw[:half], raw[half:]):
                event("content_block_delta", {"index": blocks + k, "delta": {"type": "input_json_delta", "partial_json": part}})
            event("content_block_stop", {"index": blocks + k})
        event("message_delta", {"delta": {"stop_reason": "tool_use" if calls else "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 1}})
        event("message_stop", {})


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
