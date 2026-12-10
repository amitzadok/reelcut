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
| `test_plan.py` | timeline arithmetic, the clean-up of a plan (cuts never land inside a word; cuts the creator placed are never moved; a picture shown whole only on a wide clip and never zoomed, and what Claude is told about it), **zoom points** (the zoom along the line between them, what a trim leaves of them, the clean-up of messy ones, what Claude is told), **layers over the picture** (a new layer is put on the moment of the footage Claude named, wild values are brought in range, unknown footage and images are dropped, a layer ends with the reel, every field has a description for Claude), **texts placed by hand** (values that cannot be drawn are put right, what Claude is told), swapping the opening (the layers of the old opening leave with it), level points (the line between them, what a trim leaves of them, the clean-up of messy ones), **the music** (messy values are put right, the level points stay on the picture under them when the opening is swapped, what Claude is told), **effects and voice-over** (a sound Claude adds is put on the moment of the footage it named, wild values are brought in range, a file that was not uploaded is dropped, a sound stops with the reel, a new opening takes the effects of the old one with it, what Claude is told), **the voice clean-up** (a new opening keeps its switches, what Claude is told) |
| `test_decisions.py` | **what was decided about every moment of the footage** (`decisions.py`): nothing that was said is left without a decision (what nobody decided about is "not sure", long pauses are "silence", and a settled edit stays as it is); what is in the reel is not also out, and the creator's decision wins, then the later one; speech the creator trims away by hand is marked as theirs, the same trim from Claude is not; a line said twice has one take in the reel and the other is a repeat; footage without speech is decided scene by scene, B-roll over the picture counting as in; a stretch taken out of the middle of a segment (to the edges of its words) and brought back, the two pieces one again and the text over them back on its picture; a whole segment asked for goes whole, also one that begins inside a word; a stretch comes back where it was in the footage; a piece taken out by hand comes back as it was (its part in the reel, the opening at the start and not joined to the footage of the piece that follows it, the sliver before its first word), also when it was taken out by hand in the editor; cut_out trims, splits and removes; another take goes in where the first was; **the first edit is a choice of moments** (Claude's selection becomes an edit with the polish at its defaults, and what Claude must answer has no optional fields); the decisions page in the order filmed (pieces split at line breaks, takes shown once at their first word, scenes as pictures, the counts); through the HTTP API: a click takes a stretch out or brings it back, **a click brings back only the piece clicked** (one line of a long stretch Claude took out, with a little air, the rest still out with its reason; one scene of a clip without speech, not the middle of the whole clip), a save from the editor keeps the decisions, choosing a take, an old edit with no decisions shows them too; **a pause brought back has a row of its own** (joined
to the piece next to it, or a piece of its own that counts as one) and goes out again with one click, the words
around it keeping their air; a pause inside a stretch out of the reel with words goes with those words and is not
counted; whatever plays in the reel has a row (two pieces from one scene); **"leave it out"** takes the question mark
off a piece and leaves the reel as it was: what nobody decided about becomes the creator's decision, what Claude was
not sure about stays Claude's, with its kind and reason, so that bringing it back later is still asked about; it is
refused where nothing is unsure. The first edit has no subtitles (one switch in the polish) |
| `test_capcut.py` | **the hand-off to CapCut** (`capcut.py`): the rough cut keeps the shots, their order, their cuts and the framing the creator chose, and nothing of the polish (speed, transitions, zoom, colour, level points, music, effects, voice-over, layers, texts, burned subtitles, fades), a shot silenced by hand stays silent, the voice switches stay, the reel itself is left as it was; its key changes with a trim, the order, a framing, a subtitle word, the voice switches and the item a tracked shot follows, and not with the polish; **the .srt read by a strict SubRip reader** (numbered from 1, times with a comma, CRLF, a blank line after each entry, no BOM, in order, never two at once, none past the end), every word once and in order, a right-to-left mark at both ends of a Hebrew line, none on an English one, no file without speech; file names from the title; with ffmpeg: ten shots with speed changes, transitions and zoom, cut between frames: the rough cut is 1080x1920 at 30 fps and as long as the shots at normal speed, **every subtitle line starts on the beep of its word** (to 30 ms, at the end as at the start), no text drawn on the picture and no fade, -14 LUFS, and a second pair beside the first instead of over it; a zoom and a colour look left out (the red square as large and as red as without them); through the HTTP API: the files made by a job and named by the reel, their key up to date, still up to date after a change on the polish tab and out of date after a decision, a second pair under a new name; the folder opened in Finder, Explorer or the Linux file manager, and the answer when it cannot be; the command line `reelcut capcut`, which does nothing when the files are up to date; **a reel sent to CapCut is learned from** (the creator's decisions in the tool, after the files are made) |
| `test_templates.py` | **video types** (`templates.py`): the four types every creator starts with and their parts; what Claude is told about the reel's type (the parts in order, which are optional, how to use them) and only when there is one; a list of types the creator saves is checked (no type at all, two with one key or one name, a type without parts, a part without a name, two parts with one name, a key that is not one, more than 12 parts) and nothing that fails is saved; the types live in the style profile beside the rules and learning leaves them; each piece of the first edit keeps the part Claude named only when the type has it; the part does not change the render key; the first edit and a change are asked with the type, and the edit as listed says each piece's part; Claude names a part of the type or none (and is told the parts when it names another), a part the reel's type does not have is forgotten; a piece taken out comes back as the part it was, or as another one named; the decisions page says each piece's part; through the HTTP API: a new reel made with a type (a copy of it kept), an unknown type refused, a reel's type changed (a refused change, or a change of something else, leaves it), a click on the decisions page keeps the parts, the creator's types read, edited, added to and refused when wrong (with a message for each); the command line: `new --type` by name, an unknown type with the list of yours, `make --type` |
| `test_edits.py` | **changes to an edit that exists**: Claude names them as operations (`edits.py`) and nothing else moves. One named field changes and the rest of an edit full of the creator's own work comes out identical; a cut Claude sets is moved out of a word while the cuts it does not name stay where they were put by hand; level points, a zoom and its points, and a text's place and look change only when named; texts, layers, sounds, the music's level points and the cover frame follow the picture under them through a trim, an added segment, a split, a move and a removal (what sat on a removed segment goes with it); a filler word taken out of the middle of a shot; Claude takes a segment out with `drop`, which says why, and with `remove` only a second copy of footage that stays in the reel; a photo Claude adds moves in slowly; layers and sounds placed by the footage Claude names; an operation that cannot be done changes nothing and says why; the edit as Claude is shown it (ids that stay with their items) and the tools it is given (every field of the plan, every field explained). Then the whole conversation with a stand-in for the API: a question changes nothing, a change is carried out and Claude is shown what each call did and the edit as it then is, calls that all fail leave the edit, a reply that was refused or cut off runs no tool, a review fixes with the same tools |
| `test_captions.py` | which words are shown and when, subtitle lines never overlap, Hebrew lines are forced right-to-left (also around punctuation and digits), balanced line breaks, the highlight lead, caption style validation, the ASS and SRT files, a text at the bottom sitting low in the frame and the subtitle lines that move out of a text's way (a whole line at once), **texts placed and styled by hand** (a style line of its own only for a text that was restyled, its middle on the point it was put on, subtitles that give way only to a text that covers their place and only while there is room) |
| `test_project.py` | project names, versions / restore / undo, the render fingerprint that drives the "edit changed" badge (including the music level, each switch of the voice clean-up, and zoom points, which leave no trace in it once they are gone), which version counts as Claude's own edit |
| `test_profile.py` | **learning the creator's decisions** (`lessons.py`, `profile.py`): a click that changes Claude's decision is written down with what Claude had decided and why, and the answer asks why; the reason given is kept and shown in Claude's place; a click that takes back the creator's own click asks nothing, forgets the record and gives Claude's decision and reason back; another take is asked about, Claude's take back is not; what a reel teaches (what was brought back and taken out with Claude's reason and the creator's, the takes, the opening, the order, the length, what was asked in the chat); old rules about the polish are dropped and the creator's own kept; **a rule counts only reels and videos it was given** (an id Claude made up, or one of another source, is left out of "X of Y", a rule with none left goes); what the numbers suggest is a hypothesis, not passed to Claude, until there are numbers for 15 reels, and a hypothesis the creator agrees with becomes their rule (and keeps its count); learning from the reel page; the same evidence is not sent twice; **published videos** go to Claude with three small frames of their opening once, and the look Claude writes is kept; **the numbers read off a screenshot** (a screen that is not Insights, a skip rate out of range and negative numbers left out) and through the API (what is not a picture is refused with a message, so is a screen that is not Insights; the skip rate and the published length saved) |
| `test_published.py` | **the videos the creator already published** (`published.py`): with ffmpeg, a video with speech and one without are measured once (length, upright, cuts, average shot, how much of it is speech, words a minute, the words of the first 3 seconds, a strip of its opening), a second scan measures nothing again, a video gone from the folder is forgotten with its strip; a video without sound measured first in a new projects folder (nothing made the folder for its pictures yet); through the HTTP API: the folder chosen (refused when it is not one, or has no videos), the measuring as a job with its progress in Hebrew, then the learning, the strips served |
| `test_perfcsv.py` | performance numbers from CSV exports (English and Hebrew columns, `3.2K`, `0:00:07`, UTF-16) |
| `test_audio.py` | tempo and beat positions of click tracks, no beats in noise, waveform peaks |
| `test_export.py` | the Final Cut 7 XML timeline (frame numbers, audio items, file references); **effects and voice-over in it**: each on the frame of the picture it starts on (a shot at double speed and a fade before it do not move it off its picture), from its in-point for the length it has, on as many audio tracks as it takes for none to lie on another, its file described once as sound only, a missing file left out, a voice-over that runs past the last shot making the sequence longer |
| `test_server.py` | the HTTP API: requests from other sites are refused, settings, word fixes, **a word added after a word** (it takes the second half of that word's time, shows in the subtitles in its place, can be changed, and emptied it goes and gives its time back), one job at a time, Claude's jobs with fixed answers, marking an item, brand kit, images for layers (upload, what is not a picture is refused, kept in the brand kit and brought into another project, a layer can only show an image of its project), the music level, **sounds for effects and voice-over** (an upload becomes an `.m4a` in the project with its length, two uploads of one name get two files, what is not sound is refused, the waveform, a plan can only use a sound of its project), **sounds kept for the next projects** (kept only when asked, offered with their length, copied into the project that takes one, a sound of the project with the same name left as it was, what cannot be read not offered), progress lines shown in Hebrew, learning that says when there was nothing new to learn, **the speech model said to come down only when it does** (a file with sound is transcribed and the model is not on this computer; not with the model there, nor when nothing is listened to; looked for in the cache only, never online) |
| `test_live.py` | what the live view in the editor is made of. The light copies of the footage (`proxy.py`): H.264 at 720p and 30 fps with a key frame every half second, the same picture at the same second as the original, small footage left alone, nothing left behind by a broken file; the music copy. **The colour table equals the render**: a card of 48 colours is rendered with every look and compared with what the table gives. The 9:16 window the editor is told about is the crop of the render, also when it follows a marked item, and the middle one for a picture shown whole. The endpoints that serve all this (`/live`, `/proxy` with byte ranges, `/music`, `/framing`, `/api/looks.png`), and footage that cannot be read being reported once. **The cleaned voice for the live view**: with a clean voice asked for, a clip with speech is not ready before its cleaned copy is and is then played from it, a clip nobody speaks in keeps its plain copy, an even voice comes with the dB by which every clip is raised, nothing is made twice, and the switches are saved with the edit. Needs `ffmpeg`. |
| `test_js.py` | **Python and JavaScript agree on time**: 300 random plans go through `reelcut/web/static/timing.js` and through `plan.py` / `captions.py`, and every shot start, transition, total length and subtitle word must match, and so must the subtitle lines the live view shows (which words, which one is highlighted, from when to when, how far a line moves out of the way of an on-screen text, in three caption styles), and the level points of every shot (the same points after tidying, the same level at the same moments), and the music (the same level points after tidying, the same level and the same second of the song at the same moments), and the sounds on top (the same sounds after tidying and fitting into the reel, the same level at the same moments through their fades). `live.js` is compared with the renderer too: the 9:16 window for many picture sizes, **a wide picture shown whole** (when it is, and the height of its band in the video and in the half-size preview), **layers** (400 random layers: the window's place and size at both resolutions, the frames it is on screen, how solid it is through its fades, its picture as a piece; the round corners of the renderer's mask against the shader's edge), **its blurred background against ffmpeg** (the 5x5 convolution, its edges mirrored before it as the render does, so that every ffmpeg gives the same, to one level, and the reduction, blur and darkening together, to two), **the window of a zoom** (how far in at a moment of the shot, and on which part of the 9:16 window, for 300 random zooms with a chosen focus or a followed item, a third of them drawn with zoom points that come in out of order, out of range and outside the shot: the same points after tidying, the same zoom at the same second), which pieces are on screen at a moment, the list of looks and of transitions. Also runs `js/timing.test.js` (texts that follow their shots, silence removal in the whole reel or in the selected pieces, cutting on the beat, picking several pieces with ⌘ / ⇧ + click, which settings are copied from one piece to another, never a zoom onto a piece shown whole, zoom points neither copied nor pasted over, the line between zoom points and what is kept of them when a piece is trimmed, the music's level points that stay on their picture through a trim and a reorder, the beats that move with the song, effects and voice-over that stay on the picture they start over and leave with a deleted piece), **compares what follows its picture when Claude changes the segments with the editor**: 400 random edits, each trimmed, reordered, split, added to or cut down once in `edits.py` and once in `timing.js`, must leave every text, layer, sound, music point and the cover frame on the same moment, and `js/live.test.js` (zoom, fades, text animation, lowering the music under speech). Needs `node`; skipped without it.; an on-screen text looks the same in both (letter size, padding, colours) and takes the same room, also when it was placed and styled by hand |
| `test_machine.py` | **what reelcut keeps on this computer** (`machine.py`): the Claude key pasted in the app is kept in a file only the creator can read (0600, in a folder 0700, never half written), cleaned of what a paste brings (spaces, quotes, a line break, `ANTHROPIC_API_KEY=` in front), shown to the page only masked; a key in the environment wins over it (the tests rely on that), the pasted one over `ant auth login`; **every way Claude cannot be used has Hebrew words and a way out** (no key, a wrong key, no permission, no credit, the monthly spend limit (400 and 429), too many requests, Claude busy, no internet), other errors are not mistaken for it; through the HTTP API: with no key the page is told to ask for one, without a call to Claude; a pasted key is checked, kept and never sent back whole; an empty paste, text that is not a key, an Admin key, a subscription token and a key Claude does not know are not kept; a key with no credit is kept and the page says what to do; `/api/about`; **an installed reelcut** uses its own ffmpeg (first on PATH, once), its fonts.conf and Movies for the reels, a checkout works as before, and what the environment says is never overridden; a newer reelcut is told from the answer of the last day, and GitHub asked at most once a day, in the background |
| `test_install.py` | **the install and uninstall scripts**: both parse; nothing runs before a script piped from curl has been read to its end (all in `main()`, called on the last line with nothing on stdin); the installer checks what it downloads against the published checksums and asks for no password; uninstalling removes the app folder and the app, keeps the reels, removes them too with `--reels`, and is fine on a computer without reelcut. The install itself downloads Python, ffmpeg and the speech model, and is not run here |
| `test_media.py` | runs ffmpeg on small synthetic clips: frame sampling is on time, the item tracker follows a moving square (across the picture, also where it moves more than its own size in a step, and on an upright clip down it as well), the 9:16 crop follows it, **layers over the picture** (footage over the whole frame from its frame to its frame, a window with round corners where the plan puts it, an image with a see-through part that fades in, a layer's sound heard only while it is on screen), **a wide shot shown whole** (the whole picture in a band across the middle, the square where it is across the full width; above and below, the middle window reduced, blurred and darkened, to a level or two of the same steps done in numpy; no zoom on it; an upright clip unchanged), **a zoom is cut from the footage at full size** (stripes two pixels wide stay stripes at twice as close, where enlarging the reduced picture leaves grey), **a zoom shows what the plan says** (a marker lands where the zoom window puts it, to 0.6% of the frame, for a punch-in, a push-in and a pull-out at changed speed), **zoom points move the picture when the plan says** (a zoom on a "word": the whole picture until the move in begins, all the way in from the word's first frame to its last, on the line between the points on the way, the whole picture again afterwards; at normal speed and at 1.5x) and **follows a marked item across and down the picture**, a small reel renders (preview and full quality, with music), picture and sound stay in step over many cuts, the music is as loud as the creator set it, **the song starts where the creator chose and follows its level points** (a rising tone as the song: its pitch says which second of it is heard, its loudness follows the line), **effects and voice-over are heard where the plan puts them** (three tones, each found at its moment and nowhere else, at the volume set, through its fades, from the second of the file chosen; a missing file is left out and said so; the music is lowered under a voice-over and not under an effect), **the voice clean-up** (two clips with a voice over a hiss, one recorded much quieter, and a clip of hiss alone: the level of the voice and of the hiss are measured as they were made; with a clean voice the hiss between the words drops to a third or less next to the voice, which stays as loud as it was next to the clip nobody speaks in; a word starts when it started, and a piece that opens inside a word is heard from its first moment, although the noise filter holds the sound back; with an even voice the quiet clip is as loud as the other; the copy the live view plays has the same picture and the same cleaning as the video), **a dip drawn with level points is in the finished video as drawn** (also at double speed, next to a lowered shot) while the whole reel lands on -14 LUFS under the peak ceiling, a reel without sound stays silent, the export bundle (a shot in `shots/` shown whole; the effects and voice-over of the reel come along as files in `sounds/`, in the timeline, and listed in the README with their moments), and a synthetic HLG (iPhone-style HDR) clip is tone-mapped to BT.709, zoomed shots and a shot shown whole included. Needs `ffmpeg`; skipped without it.; a text is drawn where the creator put it, as large as they made it (the box behind it is measured in the rendered frame) |
| `test_footage.py` | **footage added while the reel is edited** (the transcription replaced by fixed words): new videos become new clips after the last one, looked through and transcribed into the index beside what was there, and Claude's list of footage holds them; before the analysis they are only listed; an edit keeps its fingerprint, except one that brings every voice to one level when footage with sound came in; a file that fails (not a video, a transcription that breaks down) leaves the project as it was; through the app it is a job (refused before the analysis, while another job runs, for what is not a video, with nothing kept of a refused upload), its progress in Hebrew, and the live view gets its light copy |
| `test_photos.py` | **photos in the raw footage**: a photo becomes a clip that stands still (60 seconds at 10 frames a second with a key frame every 10 seconds, small on disk, no sound, the photo's own size and colours all the way, tagged bt709 (primaries and transfer too, in the frames as well as the file: ffmpeg 7 and on writes what the frames say); a huge photo brought down to 3840 on its long side, an odd size made even, nothing left of the making), a photo taken on its side stands upright, a file that is not a picture says so, an iPhone's HEIC goes through macOS's `sips` (here a stand-in) and says what to do where there is none; a project lists a photo as a clip of its own and the index gives it one frame and no speech; photos added later become new clips, in the index too; **Claude moves a photo slowly** (a photo that is new to the edit and comes without a word about its zoom gets a slow push-in, what Claude says counts, a change to the edit keeps the move the photo had or the stillness the creator chose, a photo Claude adds later moves in slowly too, an edit saved by hand is left alone, what Claude is told); a photo piece renders at the reel's pace and moves in as the plan says, frame by frame; **a photo after a clip that says nothing about its colours keeps its colours through a dissolve** (the values stored in the joined reel equal those of the photo's own shot: from ffmpeg 7.1 on, the filter that joins two shots that disagree converted one of them; this fails without the fix only on ffmpeg 7.1 and later, such as the one the installer brings); and through the web app: a project made of a video and a photo, the analysis, adding photos (refused before the analysis, while a job runs, for a file that is not a photo and for one that cannot be read), and the light copy for the live view. Needs `ffmpeg`. |

The JavaScript helper tests also run on their own:

```bash
node tests/js/timing.test.js
```

```bash
node tests/js/live.test.js
```

## 2. Browser end-to-end (a few minutes)

Drives the real editor in Chromium against a fake Claude (`e2e/mock_claude.py`, port 8799, which answers a
first edit with a selection (what goes in, what stays out and why, a line said twice) and a request for a change
with tool calls, as the real one does) and a
fake transcription (`e2e/launch.py`), on synthetic footage. It walks through the whole product:
**Claude's connection on the home page** (connected through the environment: one quiet line and no card; a computer
with no key: the card with the steps in the Console, alone in place of the form, with one main button, a key Claude
does not know refused with what to do, a good key checked and kept, and the card giving way to the line and to the
form, with the cursor where the idea is written),
new project (**the type of the reel**: the four types and "no template" offered, none picked at first, the parts of
the type picked shown in order), **the making screen** (its steps, held on the first one for a moment: the speech
model said to come down only when the server says it does, which it does for the first transcription; Claude
watching the reel to check its choices), analysis, first edit with the automatic review (the reel keeps a copy of its type,
and every piece says which part of it it serves), **the decisions page** (the reel opens on it: every
file of the footage in the order filmed, what Claude was unsure about marked so with its reason, a filler word out
with its kind of reason, what is in with its part and why, every word decided, a shot without speech as a picture,
a line said twice with its takes, the counter, what a question mark means (above the list, when there is one), the two
choices on an unsure row ("להכניס", "להשאיר בחוץ") and what a click on any other row does, the list not dimmed
while a click is on its way; **the parts of the type** above the list (in order, the seconds of
each, the optional summary with none; a click on a part moves the reel to its first piece; the opening missing when
it is taken out, and back as the opening when it is put back); the bar of the reel under the live view (its pieces, the time, a
click and a drag that move the reel, the piece playing there lit in the list, its play button, the space bar on this
page; **while the reel plays, the list goes to the row that is playing** and follows it to a piece further down, and
stays where the creator put it when they scroll it by hand), every piece in the reel saying where in the reel it plays; a click brings back the unsure stretch as part of
the piece it continues (after **"להשאיר בחוץ"** on it first: it stays out, sure now and still Claude's decision with
its reason, nothing in the reel moves, and the question mark and its explanation go with a word under the row), and
the piece lights up and **stays where it was clicked** (nothing jumps), right under the
row a note says where it went in and how much longer the reel is, the bar marks the place, and **the live view stays
on the picture it showed**; a click takes a piece out (the note says how much shorter, the bar marks where, "hear the
cut" plays across it) and puts it back where it was, puts the other take in and back; **a pause brought back** has its
row in the reel with its place there, and one click takes it out again; the play button plays a piece from the footage and stops at its end; **"why?" after a change to Claude's decision**: a ready answer for the unsure stretch brought back, a typed one (Enter) for a piece taken out, nothing asked when it is put back and Claude's reason there again, skipped for another take and Claude's reason back with its own take), the polish tab (a new
reel has no subtitles until the switch turns them on; with the creator's own texts, transition, zoom and look, and a
fresh preview), the live view (see below), the story view and the one-line note, shortening pauses, look / zoom / transition, several pieces at once (⌘ / ⇧ + click on the timeline and on the story rows, the "applies to" row, a look,
speed, transition, volume and framing on all of them, Delete of all of them and one ⌘Z, duplicate refused, an edge drag that
leaves one piece selected, ⌘C / ⌘V and "the settings of piece N on the rest", Esc, everything undone back to the edit), the zoom controls (the amount slider moves the
picture and the zoom frame while it is dragged, the sharpness meter, dragging the frame to choose the focus, undo from the
slider), trimming with texts that follow, split / undo / redo /
reorder, text overlays, zoom slider, fixing a subtitle word (and adding a word with +, taking it away with ×, hiding a word that was heard and bringing it back with ↺), caption style and brand kit, sound on
the timeline (dragging a piece's level, muting it, lane toggles), level points (add, drag, cut
through, remove, the fade buttons), music with waveform, level line
and beat snapping, the song under the reel (sliding it sideways to choose the part that is heard, the beats moving with it, level points on the music by double click and by drag, the live view playing that second of the song as loud as the line says, a point that moves with its picture when a piece before it is trimmed, removing a point and all of them, an edit that uses neither keeping its fingerprint), effects and voice-over (see below), the voice clean-up (see below), marking an item to follow, a zoom that stays on that item, the exact preview, chat (question with a folded long answer,
change, undo), openings, review on request, versions, a wide piece shown whole (the framing offers it, choosing it takes
the zoom off with one ⌘Z for both, no 9:16 window and no item to follow on its picture, the zoom tool explaining why it
has no controls, Claude setting it when asked, with its zoom cleaned off), **the performance button** (a screenshot of Insights read into the fields, which are marked, one fixed by hand and saved; a CSV; Esc closes it; learning now, twice, the second time with nothing new; no numbers left on the polish tab; a screenshot dropped on a reel's card on the home page opens it and reads it), export, final render,
the style page (**what was learned** with "1 of 1 reels · from your corrections", a hypothesis from the numbers with "1 reels with numbers, of 15" made the creator's rule, two rules of their own; **the published videos**: a folder pasted, two videos measured with what each opens with, a rule "1 of 2" from them, a scan for new ones; **the video types**: a part renamed, one added, described and moved up, one made optional, a type
added, saved; a type back to its default and another deleted; a type without parts refused; the form remembering the
type picked last), **to CapCut** (the main button of a reel, one click makes the rough cut and its .srt and opens their panel; the video upright, as long as the shots at normal speed; the .srt strict SubRip, right to left; "open the folder", or where it is; Esc closes the panel; a change on the polish tab keeps the files up to date, a decision marks the button; made again under a new name, the old files kept), **the way back** (from the style page to the reel it was opened from, asking first about types not
saved and keeping them unsaved; "my reels" in a reel's top bar; from the style page to the list of reels; the browser's
back button), **a reel's type changed** on the decisions page (with none, no parts and every piece saying its part
in the story; back to tips, with its parts), resizing the windows (the timeline grows and its lanes with it, the sizes are
remembered, a double click resets them), a text put anywhere in the picture (see below), a text at
the bottom with the subtitle moving clear of it, and the refusal of requests from another website.

Texts placed by hand: a new text is shown at once with a frame around it on the live view; dragging
the frame puts the text where it is dropped (one ⌘Z back), dragging a corner makes the letters
larger and keeps the text inside the picture; letters and background take the colours picked in the
tool; the rendered preview has the text's box in the same place and as large as the live view
(compared by measuring the box in a frame of the file); a fixed place lets go of the dragged one, and
one button gives back the look of the style.

Effects and voice-over: no lane before there is a sound; an uploaded file is added at the playhead
and its lane appears with its waveform, the timeline growing by one row; dragged along its lane and
trimmed from both ends, one ⌘Z per gesture; its settings (effect or voice-over, volume, fades); the
live view playing it in step with the reel, a voice-over lowering the music and an effect not; a
voice-over recorded from the (fake) microphone while the reel plays without sound, laid where the
recording began; the rendered preview holding the effect's tone at its moment (the file's sound is
decoded in the page and measured); Claude adding a sound by naming the footage it goes on, and a
file that was never uploaded being left out; a sound following the piece under it through a trim;
D, Delete, a sound leaving with the piece it lay on; and, with all of them removed, the lane gone and
the edit's fingerprint what it was.

Zoom points: no zoom lane before a piece has them; the look tool offers the words said in the
piece, and a click on one draws the zoom with points (in just before the word, held for it, back out);
the lane appears with a dot for every point and the timeline grows; the live view is not zoomed before
the word, on the way in, 125% for the word and back out; a point dragged up brings the picture closer
while it is held; a double click on the line adds a point and one on a point removes it; a point where
the playhead stands, and a note when one is already there; a piece cut inside the word becomes two
pieces that show the same zoom on both sides of the cut; a plain zoom takes the points and the lane
away; the amount slider moves the whole drawing in proportion; one ⌘Z for each of these; Claude, asked
for a zoom on a word, draws one with points on another piece and the creator's points stay though it
said nothing about them; the rendered preview shows the zoomed picture of the live view at both words
and the plain picture before the word; and with the points removed the lane is gone and nothing of
them is left in the edit's fingerprint but how close they were.

Photos: the new project form takes a photo among the videos and names it as one; in the editor the
raw footage tool adds a photo, which goes into the reel after the playhead as a piece of 3 seconds with
a slow push-in and no sound, and is listed with the footage as a photo; the live view shows it moving
in (all of it at first, 112% at the end) and it is the photo's own colours that are on screen; its
piece asks how long it stays instead of a beginning, an end and a speed; the look tool turns the move
into a pull-out; a click on the photo in the footage puts it in again, or over the picture as a layer;
the rendered preview shows it as the live view does at both ends of the move; and Claude, told which
clip is a photo, puts it in without a word about its zoom and it moves in slowly. With its pieces
deleted the edit's fingerprint is what it was. A photo's piece can be made 25 seconds long (up to a
minute), moving in all the while.

More footage while editing: a video dropped on the raw footage tool is looked through as a job (the
tool says the edit can go on meanwhile, and its button waits); when it is done the video is in the
list with its pictures and the edit is untouched; a piece of it goes into the reel and the live view
plays it; Claude, asked for a piece of the new footage, uses it.

Kept sounds: with the switch on, an uploaded sound is also kept for other projects; a project that
does not have it is offered it, and a click brings it in and onto the reel at the playhead.

The voice clean-up: two switches in the sound tool, both off; with a clean voice the live view waits
for a cleaned copy of the file with speech and plays it in step, as loud as before, while the file
without speech keeps its plain copy; the switch is saved with the edit and one ⌘Z takes it off; with
an even voice the tool says what was done to every file, and a file the server lowers by 6 dB is
heard at half its level; Claude, asked about noise, switches the clean voice on and leaves the other
switch alone; the preview rendered with both is fresh and has its sound; with both off the edit's
fingerprint and the live view are what they were.

Layers over the picture: nothing about them on screen before there is one; a click on the raw
footage puts it over the picture at the playhead, silent; its lane appears and the timeline grows; the
live view draws it and keeps it on time while playing, with the piece under it still sounding; into a
window, moved by dragging its frame on the live view, resized from a corner, one ⌘Z per gesture; moved
and trimmed on its lane; a logo uploaded, kept in the brand kit, laid along the whole reel, in a row
of its own; a layer follows the piece under it when that piece is trimmed; the rendered preview shows
the window, the picture around it and the logo (its colours, its see-through corners) as the live
view does, with and without WebGL; Claude adds a layer by naming the footage it goes over and leaves
the others alone; D, Delete, and a layer leaving with the piece it lay on.

The live view is checked as it runs in the browser: its subtitle line (words, highlighted word,
right-to-left) and texts; its picture against the rendered file at the same second (a plain piece,
a piece with reframe + zoom + look, a piece that follows a marked item zoomed in on it twice as close, a piece shown whole:
its band and its blurred background, half way through a fade out of it, and drawn without WebGL in a second page); play, a cut and stop; a
fade seen half way the moment it is chosen; the frame under an edge while it is dragged; the gain
of a piece after its level line is dragged, along a dip made with a level point, and after it is
muted; the music in step with the reel (also when the picture is slow: with a frame every 45 ms
the music still starts, and on its place),
lowered under speech, silent when muted.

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

`REELCUT_HOME` must be an empty folder (the test creates a project, which the app names by the date),
and the fake Claude must be a fresh one: it answers the first review of the preview with a fix and
every later one with none, so start it again before each run. The fake transcript has a filler word, a long
pause, and its last line said twice. The script
prints one line per check and `ALL PASSED` at the end; screenshots of every stage go to the second
argument (the folder must exist).

## What these tests cannot cover

Real answers from Claude (whether its choice of moments, its reasons and what it is unsure about are good is
for the creator to judge on real footage), real Hebrew transcription, faces, real iPhone HDR footage, a real Meta
CSV export, and importing `timeline.xml` into Premiere or DaVinci Resolve.

The live view runs in headless Chromium with software drawing. Safari, a real graphics card, how
smooth playback is on heavy footage, and what the sound is actually like to the ear are not covered.
