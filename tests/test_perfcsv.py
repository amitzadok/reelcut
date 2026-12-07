"""Reading performance numbers from spreadsheet exports."""
from reelcut import perfcsv


def test_english_export_with_bom_and_sep_line():
    raw = ("sep=,\nPost ID,Description,Publish time,Permalink,Views,Reach,Likes,Comments,Saves,Shares,Follows,"
           "Average watch time\n"
           '1,"בוקר בים, קפה",2026-11-02 08:00,https://www.instagram.com/reel/aaa/,"12,340",9800,512,31,220,48,17,0:00:07\n'
           "2,אחר,2026-11-05,https://www.instagram.com/reel/bbb/,3.2K,2100,80,2,10,1,,5.4\n").encode("utf-8-sig")
    res = perfcsv.parse(raw)
    assert res["fields"] == ["views", "reach", "likes", "comments", "saves", "shares", "follows", "avg_watch_s"]
    a, b = res["rows"]
    assert a["label"] == "בוקר בים, קפה" and a["permalink"].endswith("/aaa/") and a["date"] == "2026-11-02 08:00"
    assert a["numbers"] == {"views": 12340, "reach": 9800, "likes": 512, "comments": 31, "saves": 220, "shares": 48,
                            "follows": 17, "avg_watch_s": 7.0}
    assert b["numbers"]["views"] == 3200 and b["numbers"]["avg_watch_s"] == 5.4 and "follows" not in b["numbers"]


def test_hebrew_columns_semicolons():
    raw = "תיאור;צפיות;לייקים;שמירות;שיתופים\nרילז ראשון;1500;90;12;3\n".encode("utf-8")
    res = perfcsv.parse(raw)
    assert res["rows"] == [{"label": "רילז ראשון", "date": "", "permalink": "",
                            "numbers": {"views": 1500, "likes": 90, "saves": 12, "shares": 3}}]


def test_utf16_tabs_as_excel_saves_it():
    raw = "Title\tPlays\tLikes\nmy reel\t1.5M\t2,000\n".encode("utf-16")
    assert perfcsv.parse(raw)["rows"][0]["numbers"] == {"views": 1500000, "likes": 2000}


def test_files_without_numbers_give_no_rows():
    assert perfcsv.parse(b"")["rows"] == []
    assert perfcsv.parse(b"name,city\nA,B\n")["rows"] == []
    assert perfcsv.parse(b"Views,Likes\n-,N/A\n")["rows"] == []
