"""A stand-in for the Claude API, for end-to-end tests: no key, no cost, fixed answers.

Speaks just enough of the Messages API for reelcut: streamed (SSE) replies for the director
calls and a plain JSON reply for the style-profile call. Run it, then start reelcut with
ANTHROPIC_BASE_URL=http://127.0.0.1:8799 ANTHROPIC_API_KEY=x
"""
import copy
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


def answer(system: str, texts: list, schema: str = "") -> dict:
    global reviews
    if "editing fingerprint" in system:
        return LEARNED
    current = next((json.loads(t.split("\n\n", 1)[1]) for t in texts if t.startswith("# Current edit plan")), None)
    if any(t.startswith("# Three alternative openings") for t in texts):
        return HOOKS
    if any(t.startswith("# Review of the rendered preview") for t in texts):
        reviews += 1
        if reviews > 1:
            return {"reply": "צפיתי בתצוגה: המסגור והטקסטים עובדים, אין מה לתקן.", "changed": False, "plan": current}
        fixed = copy.deepcopy(current)
        fixed["segments"][1]["reframe"] = "right"
        fixed["overlays"][0]["text"] = "ככה עורכים רילז"
        return {"reply": "בדקתי את התצוגה: קיצרתי את טקסט הפתיחה שגלש, והזזתי את המסגור של שוט 2.", "changed": True, "plan": fixed}
    msg = next((t for t in texts if t.startswith("# The creator's new message")), None)
    if msg is None:
        return {"reply": "בניתי עריכה של כ-9 שניות: פתיחה בהוק מדובר, B-roll באמצע ושיא בסוף.", "changed": True, "plan": PLAN}
    if "כל התמונה" in msg:
        # the whole picture on the first wide shot, with a zoom that has no place there (the clean-up takes it off).
        # Said only when Claude was told about it: in its instructions and in the plan's fields.
        p = copy.deepcopy(current)
        k = next(i for i, s in enumerate(p["segments"]) if s["clip_id"] == "c1")
        p["segments"][k].update(reframe="fit", zoom="punch", zoom_amount=1.5)
        told = '"fit"' in system and '"fit"' in schema
        return {"reply": "הקטע מוצג עכשיו במלואו, עם רקע מטושטש." if told else "לא סופר לי על fit.", "changed": True, "plan": p}
    if "מעל הדיבור" in msg:
        # B-roll over speech: a new layer, placed by the footage it goes over (0.5s into the last piece of c1); the
        # layers already there come back as they were. Said only when Claude was told about layers.
        p = copy.deepcopy(current)
        last = [s for s in p["segments"] if s["clip_id"] == "c1"][-1]
        p.setdefault("layers", []).append({"kind": "clip", "clip_id": "c2", "start": 3.0, "end": 4.2, "at": 0,
                                           "over_clip": "c1", "over_time": round(last["start"] + 0.5, 2)})
        told = "`layers`" in system and "over_clip" in schema
        return {"reply": "הוספתי שכבת בי-רול מעל הדיבור." if told else "לא סופר לי על שכבות.", "changed": True, "plan": p}
    if "אפקט" in msg:
        # an effect on the cut into the last piece of c1: a new sound, placed by the footage it starts over, from the
        # first file in the list of uploaded sounds; and one from a file nobody uploaded (the clean-up drops it). The
        # sounds already there come back as they were. Said only when Claude was told about sounds.
        p = copy.deepcopy(current)
        brief = next((t for t in texts if "Uploaded sounds" in t), "")
        name = brief.split("Uploaded sounds", 1)[1].split("): ", 1)[1].split(" (")[0] if brief else "none.m4a"
        last = [s for s in p["segments"] if s["clip_id"] == "c1"][-1]
        p.setdefault("sounds", []).extend([{"file": name, "over_clip": "c1", "over_time": last["start"], "end": 600, "volume": 0.8},
                                           {"file": "invented.m4a", "at": 1.0, "end": 2.0}])
        told = "`sounds`" in system and "list of uploaded sounds" in system and "over_clip" in schema
        return {"reply": "הוספתי את האפקט על החיתוך." if told else "לא סופר לי על צלילים.", "changed": True, "plan": p}
    if "רעש" in msg:
        # noise behind the voice: the switch of the voice clean-up, and nothing else. Said only when Claude was told about it.
        p = copy.deepcopy(current)
        p["clean_voice"] = True
        told = "`clean_voice`" in system and "clean_voice" in schema and "even_voice" in schema
        return {"reply": "הפעלתי את הפחתת רעש הרקע." if told else "לא סופר לי על ניקוי קול.", "changed": True, "plan": p}
    if "מהחומר החדש" in msg:
        # a piece of the footage that came in last goes in at the end: the list of footage Claude gets holds
        # what was added while the reel was being edited too
        p = copy.deepcopy(current)
        ids = re.findall(r"## Clip (c\d+)  \(", "\n".join(texts))
        if ids:
            p["segments"].append({"clip_id": ids[-1], "start": 0.5, "end": 2.0, "role": "broll", "reframe": "auto",
                                  "keep_audio": False, "speed": 1, "reason": "מהחומר החדש"})
        return {"reply": f"הוספתי בסוף קטע מ-{ids[-1]}." if ids else "לא סופר לי על חומר הגלם.", "changed": True, "plan": p}
    if "את התמונה מ" in msg:
        # a photo of the footage goes in at the end, with not a word about its zoom (the clean-up gives a photo that is
        # new to the edit a slow push-in). Said only when Claude was told about photos, and which clip is one.
        p = copy.deepcopy(current)
        found = re.search(r"## Clip (c\d+)  \([^)]*\)\na PHOTO", "\n".join(texts))
        if found:
            p["segments"].append({"clip_id": found.group(1), "start": 0, "end": 2.5, "role": "beat", "reframe": "auto",
                                  "keep_audio": False, "speed": 1, "reason": "התמונה מהחופשה"})
        told = "PHOTO in the footage list" in system and found is not None
        return {"reply": "הכנסתי את התמונה בסוף." if told else "לא סופר לי על תמונות.", "changed": True, "plan": p}
    if "זום על המילה" in msg:
        # a zoom on a word of the last piece of c1, drawn with zoom points: a quick move in, held for the word, and back
        # out. A piece the creator drew zoom points on comes back with nothing said about its zoom (they stay).
        # Said only when Claude was told about zoom points.
        p = copy.deepcopy(current)
        for s in p["segments"]:
            if s.get("zoom") == "keys":
                del s["zoom"], s["zooms"]
        last = [s for s in p["segments"] if s["clip_id"] == "c1"][-1]
        a = last["start"] + 0.4
        last.update(zoom="keys", zooms=[{"t": round(a - 0.12, 2), "v": 1.0}, {"t": round(a, 2), "v": 1.5},
                                        {"t": round(a + 0.4, 2), "v": 1.5}, {"t": round(a + 0.6, 2), "v": 1.0}])
        told = '"keys"' in system and "`zooms`" in system and "ZoomPoint" in schema
        return {"reply": "הוספתי זום על המילה." if told else "לא סופר לי על נקודות זום.", "changed": True, "plan": p}
    if "?" in msg.split("\n\n", 1)[1].split("\n")[0]:
        # longer than Claude is asked to write: the chat has to fold it
        return {"reply": "אפשר לחזק את הפתיחה: לקצר את השנייה הראשונה ולהוסיף קירוב. " + "עוד פרט שאפשר לשקול בהמשך העריכה. " * 8 +
                "רוצה שאעשה את זה?", "changed": False, "plan": current}
    p = copy.deepcopy(current)
    p["segments"] = p["segments"][:3]
    p["segments"][0]["start"] = round(p["segments"][0]["start"] + 0.5, 2)
    p["title"] = "בדיקה מקוצרת"
    return {"reply": "קיצרתי את הפתיחה בחצי שנייה והסרתי שוט מיותר.", "changed": True, "plan": p}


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
              "| max_tokens:", body.get("max_tokens"), "| effort:", body.get("output_config", {}).get("effort"), file=sys.stderr, flush=True)
        schema = json.dumps({k: v for k, v in body.items() if k not in ("messages", "system")})
        text = json.dumps(answer(system, texts, schema), ensure_ascii=False)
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
        event("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}})
        time.sleep(0.4)  # long enough for the UI to show that Claude is working
        step = max(1, len(text) // 5)
        for i in range(0, len(text), step):
            event("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text[i:i + step]}})
            time.sleep(0.05)
        event("content_block_stop", {"index": 0})
        event("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 1}})
        event("message_stop", {})


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
