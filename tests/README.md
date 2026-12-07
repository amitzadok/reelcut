# Tests

Two layers. Neither calls Claude or downloads the transcription model.

## 1. pytest (seconds)

```bash
pip install -e ".[dev]"
```

```bash
pytest
```

| File | What it checks |
|---|---|
| `test_plan.py` | timeline arithmetic, the clean-up of Claude's plans (cuts never land inside a word; cuts the creator placed are never moved), swapping the opening |
| `test_captions.py` | which words are shown and when, subtitle lines never overlap, Hebrew lines are forced right-to-left (also around punctuation and digits), balanced line breaks, the highlight lead, caption style validation, the ASS and SRT files |
| `test_project.py` | project names, versions / restore / undo, the render fingerprint that drives the "edit changed" badge (including the music level), which version counts as Claude's own edit |
| `test_profile.py` | learning from the same reel twice asks Claude once; empty performance fields are not data |
| `test_perfcsv.py` | performance numbers from CSV exports (English and Hebrew columns, `3.2K`, `0:00:07`, UTF-16) |
| `test_audio.py` | tempo and beat positions of click tracks, no beats in noise, waveform peaks |
| `test_export.py` | the Final Cut 7 XML timeline (frame numbers, audio items, file references) |
| `test_server.py` | the HTTP API: requests from other sites are refused, settings, word fixes, one job at a time, Claude's jobs with fixed answers, marking an item, brand kit, the music level, progress lines shown in Hebrew |
| `test_js.py` | **Python and JavaScript agree on time**: 300 random plans go through `reelcut/web/static/timing.js` and through `plan.py` / `captions.py`, and every shot start, transition, total length and subtitle word must match. Also runs `js/timing.test.js` (texts that follow their shots, silence removal, cutting on the beat). Needs `node`; skipped without it. |
| `test_media.py` | runs ffmpeg on small synthetic clips: frame sampling is on time, the item tracker follows a moving square, the 9:16 crop follows it, a small reel renders (preview and full quality, with music), picture and sound stay in step over many cuts, the music is as loud as the creator set it, the export bundle, and a synthetic HLG (iPhone-style HDR) clip is tone-mapped to BT.709. Needs `ffmpeg`; skipped without it. |

The JavaScript helper tests also run on their own:

```bash
node tests/js/timing.test.js
```

## 2. Browser end-to-end (a few minutes)

Drives the real editor in Chromium against a fake Claude (`e2e/mock_claude.py`, port 8799) and a
fake transcription (`e2e/launch.py`), on synthetic footage. It walks through the whole product:
new project, analysis, first edit with the automatic review, the story view and the one-line note,
shortening pauses, look / zoom / transition, trimming with texts that follow, split / undo / redo /
reorder, text overlays, zoom slider, fixing a subtitle word, caption style and brand kit, sound on
the timeline (dragging a piece's level, muting it, lane toggles), music with waveform, level line
and beat snapping, marking an item to follow, preview, chat (question with a folded long answer,
change, undo), openings, review on request, versions, CSV import, learning, export, final render,
the style page, and the refusal of requests from another website.

Needs `ffmpeg`, `node` and Playwright (`npm i playwright && npx playwright install chromium`).

```bash
python tests/e2e/make_media.py /tmp/reelcut-media
```

```bash
python tests/e2e/mock_claude.py &
```

```bash
REELCUT_HOME=/tmp/reelcut-e2e ANTHROPIC_BASE_URL=http://127.0.0.1:8799 ANTHROPIC_API_KEY=x python tests/e2e/launch.py &
```

```bash
node tests/e2e/e2e.js /tmp/reelcut-media /tmp/reelcut-shots
```

`REELCUT_HOME` must be an empty folder (the test creates the project `boker-bayam`). The script
prints one line per check and `ALL PASSED` at the end; screenshots of every stage go to the second
argument (the folder must exist).

## What these tests cannot cover

Real answers from Claude, real Hebrew transcription, faces, real iPhone HDR footage, a real Meta
CSV export, and importing `timeline.xml` into Premiere or DaVinci Resolve.
