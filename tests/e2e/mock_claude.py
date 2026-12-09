"""A stand-in for the Claude API, for end-to-end tests: no key, no cost, fixed answers.

Speaks just enough of the Messages API for reelcut: streamed (SSE) replies for the director
calls and a plain JSON reply for the style-profile call. A first edit (a selection: what goes in,
what stays out and why, and which take of a line said twice; with a video type in the request, the
part of the type each piece serves) and the openings come back as JSON;
a change to an edit comes back as tool calls (drop, edit_segments, add_layer, ...), and the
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

# The first edit is a selection, with no polish (the creator adds that, if at all). The fake transcript of c1
# (launch.py): "שלום לכולם, היום אני אה אראה לכם איך [a 1.2s pause] עורכים רילז בקלות, עורכים רילז בקלות!"
# What it shows on the decisions page: the "אה" out as a filler word, with Claude unsure about it; the line said
# twice, with the first time in the reel; the pause at the end out as silence (reelcut decides that one itself);
# and a clip that does not exist (reelcut drops it).
SELECTION = {
    "reply": "בניתי עריכה של כ-8 שניות: פתיחה בפנייה לצופים, שוט ויזואלי באמצע, והמשפט המרכזי בסוף.",
    "title": "בדיקה", "concept": "מבחן",
    "keep": [
        {"clip_id": "c1", "start": 0.4, "end": 2.65, "role": "hook", "reframe": "auto", "keep_audio": True, "reason": "פתיחה בפנייה לצופים"},
        {"clip_id": "c2", "start": 1.0, "end": 3.0, "role": "broll", "reframe": "center", "keep_audio": False, "reason": "ויזואל"},
        {"clip_id": "c1", "start": 3.2, "end": 7.7, "role": "payoff", "reframe": "left", "keep_audio": True, "reason": "המשפט המרכזי"},
        {"clip_id": "c9", "start": 0, "end": 1, "role": "beat", "reframe": "auto", "keep_audio": True, "reason": "a clip that does not exist"}],
    "dropped": [
        {"clip_id": "c1", "start": 2.65, "end": 3.2, "kind": "filler", "reason": "היסוס, אבל אולי הוא חלק מהקצב הטבעי של המשפט",
         "uncertain": True}],
    "takes": [{"line": "עורכים רילז בקלות", "takes": [{"clip_id": "c1", "start": 6.05, "end": 7.7}, {"clip_id": "c1", "start": 7.7, "end": 9.35}],
               "chosen": 0, "reason": "בפעם הראשונה הקצב טבעי יותר"}],
    "notes": "חסר שוט סיום ברור. כדאי לצלם אחד, קצר, מול המצלמה, ולהעלות אותו לפרויקט.",
    "ig_caption": "נסו את זה!", "hashtags": ["רילז", "עריכה"]}

HOOKS = {"reply": "הנה שלוש פתיחות שונות. בחרו אחת ואחליף את הפתיחה.", "options": [
    {"title": "השורה החזקה", "why": "פותח ישר במשפט שמסביר מה מרוויחים.",
     "pieces": [{"clip_id": "c1", "start": 3.3, "end": 5.5, "keep_audio": True}], "text": "הטריק שחוסך שעות"},
    {"title": "ויזואל מפתיע", "why": "תמונה חזקה בלי מילים עוצרת את הגלילה.",
     "pieces": [{"clip_id": "c2", "start": 2.0, "end": 3.4, "keep_audio": False}], "text": ""},
    {"title": "שאלה על המסך", "why": "שאלה גורמת לצופה לחכות לתשובה.",
     "pieces": [{"clip_id": "c1", "start": 0.4, "end": 1.6, "keep_audio": True}], "text": "איך עורכים רילז בדקה?"}]}

SCREEN = {"insights": True, "views": 12340, "reach": 9100, "likes": 812, "comments": 40, "saves": 120, "shares": 33,
          "follows": None, "avg_watch_s": 6.5, "skip_rate": 31.5, "length_s": 9.2}
reviews = 0


def learned(texts: list) -> dict:
    """The learned profile: one rule from each source the evidence has, with the ids it names, and one rule with an id
    that is not in the evidence (reelcut drops it: it counts only what it can check). The openings of the published
    videos whose pictures came are described."""
    ev = json.loads(texts[0].split("# Evidence\n\n", 1)[1])
    rules = [{"text": "שורה ממוצאת", "category": "content", "source": "corrections", "applies": ["R99"], "support": ["R99"]}]
    if ev.get("corrections"):
        ids = [r["id"] for r in ev["corrections"]]
        rules.append({"text": "לפתוח בתוצאה, לא בהקדמה", "category": "hook", "source": "corrections", "applies": ids, "support": ids})
    if ev.get("published"):
        ids = [v["id"] for v in ev["published"]]
        rules.append({"text": "שוטים קצרים, ממוצע מתחת ל-2 שניות", "category": "pacing", "source": "published",
                      "applies": ids, "support": ids[:-1] or ids})
    if ev.get("performance"):
        ids = [r["id"] for r in ev["performance"]["reels"]]
        rules.append({"text": "פתיחה בתוצאה מורידה את אחוז הדילוג", "category": "hook", "source": "performance", "applies": ids, "support": ids})
    return {"summary": "פותח בתוצאה, קצב מהיר, בלי הקדמות.", "rules": rules,
            "openings": [{"id": t, "look": "פנים מול המצלמה"} for t in texts if re.fullmatch(r"P\d+", t)]}


def video_parts(texts: list) -> list:
    """The parts of the reel's video type, as reelcut lists them under "# Video type" ([] without one)."""
    brief = next((t for t in texts if t.startswith("# Creator's brief")), "")
    if "# Video type:" not in brief:
        return []
    block = brief.split("# Video type:", 1)[1].split("How to use it:", 1)[0]
    return [re.sub(r" \(optional\)$", "", m.group(1)).split(": ", 1)[0] for m in re.finditer(r"^\d+\. (.+)$", block, re.M)]


def answer(system: str, texts: list, images: int = 0) -> dict:
    """The JSON of a first edit, of the openings, or of the learned style. With a video type, the opening serves its
    first part and every other piece its second (for tips: the opening, then the tips; the summary is optional)."""
    if "DECIDES their videos" in system:
        return learned(texts)
    if system.startswith("You read numbers off a screenshot"):
        return SCREEN if images else {"insights": False}
    if any(t.startswith("# Three alternative openings") for t in texts):
        return HOOKS
    parts = video_parts(texts)
    keep = [{**k, "part": (parts[0] if i == 0 else parts[min(1, len(parts) - 1)]) if parts else None}
            for i, k in enumerate(SELECTION["keep"])]
    return {**SELECTION, "keep": keep}


def listed(texts: list) -> dict:
    """The edit as reelcut lists it for Claude: {"reel": {...}, "s": [segments], "t": [texts], "l": [layers], "a": [sounds],
    "d": [what is dropped], "g": [lines said more than once]}."""
    block = next(t for t in texts if t.startswith("# The edit as it is now"))
    out = {"reel": {}, "s": [], "t": [], "l": [], "a": [], "d": [], "g": []}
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
        # what a viewer sees: the framing of shot 2. Nothing of the polish (there is none yet, and it is not Claude's to add).
        return ("בדקתי את התצוגה: הזזתי את המסגור של שוט 2, שהנושא בו היה חתוך.",
                [("edit_segments", {"ids": [segs[1]["id"]], "reframe": "right"})], [])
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
        # Said only when Claude was told about layers: in the tools, which is where the polish is explained.
        told = "add_layer" in tools and "over_clip" in tools
        return ("הוספתי שכבת בי-רול מעל הדיבור." if told else "לא סופר לי על שכבות.",
                [("add_layer", {"kind": "clip", "clip_id": "c2", "start": 3.0, "end": 4.2,
                                "over_clip": "c1", "over_time": round(last_c1[0]["start"] + 0.5, 2)})], [])
    if "אפקט" in msg:
        # an effect on the cut into the last piece of c1: a new sound, placed by the footage it starts over, from the
        # first file in the list of uploaded sounds; and one from a file nobody uploaded (reelcut refuses it, and says
        # so in that tool's answer). Said only when Claude was told about sounds, in the tools.
        brief = next((t for t in texts if "Uploaded sounds" in t), "")
        name = brief.split("Uploaded sounds", 1)[1].split("): ", 1)[1].split(" (")[0] if brief else "none.m4a"
        told = "add_sound" in tools and "list of uploaded sounds" in tools and "over_clip" in tools
        return ("הוספתי את האפקט על החיתוך." if told else "לא סופר לי על צלילים.",
                [("add_sound", {"file": name, "over_clip": "c1", "over_time": last_c1[0]["start"], "end": 600, "volume": 0.8}),
                 ("add_sound", {"file": "invented.m4a", "at": 1.0, "end": 2.0})], ["invented.m4a"])
    if "רעש" in msg:
        # noise behind the voice: the switch of the voice clean-up, and nothing else. Said only when Claude was told about it.
        told = "`clean_voice`" in tools and "even_voice" in tools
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
        told = '"keys"' in tools and "`zooms`" in tools and '"zooms"' in tools
        return ("הוספתי זום על המילה." if told else "לא סופר לי על נקודות זום.",
                [("edit_segments", {"ids": [last_c1[0]["id"]], "zoom": "keys",
                                    "zooms": [{"t": round(a - 0.12, 2), "v": 1.0}, {"t": round(a, 2), "v": 1.5},
                                              {"t": round(a + 0.4, 2), "v": 1.5}, {"t": round(a + 0.6, 2), "v": 1.0}]})], [])
    if "?" in msg.split("\n\n", 1)[1].split("\n")[0]:
        # a question: no tool, and an answer longer than Claude is asked to write (the chat has to fold it)
        return ("אפשר לחזק את הפתיחה: לקצר את השנייה הראשונה ולהוסיף קירוב. " + "עוד פרט שאפשר לשקול בהמשך העריכה. " * 8 +
                "רוצה שאעשה את זה?"), [], []
    # anything else: the opening half a second shorter, every piece after the third out, a new title. What goes out
    # goes with a kind of reason (a segment is taken out with `drop`, which reelcut keeps on the decisions page).
    s0 = segs[0]
    calls = [("drop", {"clip_id": s0["clip_id"], "start": s0["start"], "end": round(s0["start"] + 0.5, 2), "kind": "weak",
                       "reason": "פתיחה ארוכה מדי", "uncertain": False})]
    # a second copy of footage that stays in the reel (a piece shown twice) goes with `remove`
    seen, copies = set(), []
    for s in segs[3:]:
        key = (s["clip_id"], s["start"], s["end"])
        if any(x["clip_id"] == s["clip_id"] and x["start"] <= s["start"] + 0.01 and x["end"] >= s["end"] - 0.01 for x in segs[:3]):
            copies.append(s["id"])
        elif key not in seen:
            seen.add(key)
            calls.append(("drop", {"clip_id": s["clip_id"], "start": s["start"], "end": s["end"], "kind": "weak",
                                   "reason": "שוט מיותר", "uncertain": False}))
    if copies:
        calls.append(("remove", {"ids": copies}))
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

    def do_GET(self):
        # the key check on the home page lists the models: free, and enough to know the key. A key with "bad" in it is
        # one Claude does not know, one with "nocredit" belongs to an account with no credit left
        if not self.path.startswith("/v1/models"):
            return self.reply(404, {"type": "error", "error": {"type": "not_found_error", "message": "not found"}})
        key = self.headers.get("x-api-key") or self.headers.get("authorization", "")   # the SDK sends either
        print("REQ models | key:", "bad" if "bad" in key else "ok", file=sys.stderr, flush=True)
        if "bad" in key:
            return self.reply(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
        if "nocredit" in key:
            return self.reply(400, {"type": "error", "error": {"type": "invalid_request_error", "message":
                              "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade or purchase credits."}})
        model = {"type": "model", "id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "created_at": "2026-01-01T00:00:00Z"}
        self.reply(200, {"data": [model], "has_more": False, "first_id": model["id"], "last_id": model["id"]})

    def reply(self, code: int, obj: dict) -> None:
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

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
            text = json.dumps(answer(system, texts, images), ensure_ascii=False)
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
