"""Read performance numbers from a spreadsheet export (Meta Business Suite, Instagram insights
exports, or any CSV with similar column names), so the creator does not have to type them.

Exports differ between accounts and languages, so this matches columns by name, loosely, in
English and Hebrew, and returns every row for the creator to pick the right post.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Dict, List, Optional

# field -> column-name fragments (lowercase). Checked in order; the first column that matches wins.
COLUMNS: Dict[str, List[str]] = {
    "views": ["views", "plays", "video views", "צפיות", "הפעלות"],
    "reach": ["reach", "accounts reached", "חשיפה", "חשבונות שהגיעו"],
    "likes": ["likes", "לייקים", "סימוני לייק"],
    "comments": ["comments", "תגובות"],
    "saves": ["saves", "saved", "שמירות"],
    "shares": ["shares", "שיתופים"],
    "follows": ["follows", "new followers", "עוקבים"],
    "avg_watch_s": ["average watch time", "avg watch", "average time watched", "זמן צפייה ממוצע", "צפייה ממוצעת"],
}
META: Dict[str, List[str]] = {
    "label": ["description", "caption", "title", "post name", "תיאור", "כיתוב", "כותרת"],
    "permalink": ["permalink", "link", "url", "קישור"],
    "date": ["publish time", "published", "date", "מועד פרסום", "תאריך"],
}


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1255", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _number(text: str, seconds: bool = False) -> Optional[float]:
    t = (text or "").strip().replace("‏", "").replace("‎", "")
    if not t or t in ("-", "--", "N/A", "n/a"):
        return None
    if seconds and ":" in t:  # 0:00:07 or 00:07
        try:
            parts = [float(x) for x in t.split(":")]
        except ValueError:
            return None
        total = 0.0
        for p in parts:
            total = total * 60 + p
        return total
    mult = 1.0
    m = re.fullmatch(r"([\d.,]+)\s*([kKmM])", t)
    if m:
        t, mult = m.group(1), (1e3 if m.group(2) in "kK" else 1e6)
        t = t.replace(",", ".") if t.count(",") == 1 and "." not in t else t
    t = re.sub(r"[^\d.\-]", "", t.replace(",", ""))
    try:
        return float(t) * mult
    except ValueError:
        return None


def _match(headers: List[str], names: List[str], taken: set) -> Optional[int]:
    low = [h.strip().lower() for h in headers]
    for exact in (True, False):
        for name in names:
            for i, h in enumerate(low):
                if i in taken:
                    continue
                if (h == name) if exact else (name in h):
                    return i
    return None


def parse(raw: bytes) -> dict:
    """-> {"fields": [fields found], "rows": [{"label", "date", "permalink", "numbers": {field: value}}]}"""
    text = _decode(raw)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if lines and lines[0].lower().startswith("sep="):
        lines = lines[1:]
    if len(lines) < 2:
        return {"fields": [], "rows": []}
    head = lines[0]
    delim = max((",", "\t", ";"), key=head.count)
    table = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim))
    headers = table[0]
    taken: set = set()
    cols: Dict[str, int] = {}
    for field, names in {**COLUMNS, **META}.items():
        i = _match(headers, names, taken)
        if i is not None:
            cols[field] = i
            taken.add(i)
    rows = []
    for r in table[1:]:
        get = lambda f: r[cols[f]].strip() if f in cols and cols[f] < len(r) else ""  # noqa: E731
        numbers = {}
        for field in COLUMNS:
            v = _number(get(field), seconds=(field == "avg_watch_s"))
            if v is not None and v >= 0:
                numbers[field] = round(v, 1) if field == "avg_watch_s" else int(v)
        if numbers:
            rows.append({"label": get("label")[:140], "date": get("date"), "permalink": get("permalink"), "numbers": numbers})
    return {"fields": [f for f in COLUMNS if f in cols], "rows": rows}
