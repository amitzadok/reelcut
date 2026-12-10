/* End-to-end test of the web editor in a real browser, against the fake Claude (mock_claude.py)
   and the fake transcription (launch.py). See tests/README.md for how to run it.

   node tests/e2e/e2e.js <media dir> [screenshots dir] [base url]                              */
const { chromium } = require('playwright');
const MEDIA = process.argv[2];
const SHOTS = process.argv[3] || null;
const BASE = process.argv[4] || 'http://127.0.0.1:8765';
let NAME = null;   // the app names the project's folder (by the date): read from the address once the files are up

(async () => {
  // a made-up microphone (it beeps), allowed without asking: for recording a voice-over
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const errs = [], fails = [];
  page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); });
  page.on('pageerror', (e) => errs.push(String(e)));
  page.on('dialog', (d) => d.accept());
  const log = (...a) => console.log('•', ...a);
  const check = (name, ok, detail = '') => { console.log(ok ? '  ✓' : '  ✗', name, detail); if (!ok) fails.push(name); };
  const shot = async (n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${n}.png` }); };
  const get = async (path) => (await page.request.get(BASE + path)).json();
  const project = () => get(`/api/projects/${NAME}`);
  // a job that was just started: wait until it shows up, then until it is over
  const idle = async () => {
    await page.waitForSelector('.jobpill .spinner', { timeout: 8000 }).catch(() => {});
    await page.waitForFunction(() => !document.querySelector('.jobpill .spinner'), null, { timeout: 300000 });
  };
  const saved = () => page.waitForSelector('#savestate:has-text("נשמר")').catch(async (e) => {   // and when it is not, why
    const st = await page.evaluate(() => ({ text: ($('#savestate') || {}).textContent, saving: S.saving, toast: ($('#toast') || {}).textContent, tab: S.tab }));
    throw new Error(`not saved: ${JSON.stringify(st)}\n${e.message}`);
  });
  const toastText = () => page.locator('#toast').innerText();
  const clips = () => page.locator('.tclip').count();
  const tool = (name) => page.click(`.rail button[data-tool="${name}"]`);
  // ---- the live view (the edit played straight from the footage)
  const live = () => page.evaluate(() => S.live.debug());
  const liveReady = () => page.waitForFunction(() => S.live && !liveWait(), null, { timeout: 120000 });
  const view = (name) => page.click(`.vrow .segc button:has-text("${name === 'live' ? 'תצוגה חיה' : 'הסרטון המוכן'}")`);
  // puts the playhead on second t and waits until the live view shows that moment
  const seek = async (t) => {
    await page.evaluate((t) => setPlayhead(t), t);
    await page.waitForFunction(() => { const d = S.live.debug(); return d.late.length > 0 && d.late.every((x) => x !== null && Math.abs(x) < 0.05); }, null, { timeout: 15000 });
    await page.waitForTimeout(150);
  };
  /* How far the live picture is from a rendered file at second t: the mean difference, in levels
     of 0..255, over a grid of points. Both are read in the browser, so both get the same colours.
     The rows keep clear of the texts and the subtitles: in a file they are part of the picture,
     in the live view they are laid over it. */
  const GRID = [];
  for (const y of [0.04, 0.09, 0.14, 0.28, 0.34, 0.4, 0.46, 0.84, 0.9, 0.96]) for (let x = 0.1; x < 1; x += 0.2) GRID.push([x, y]);
  // every point of an element on screen is the element itself or inside it: nothing lies over it
  const onTop = (sel) => page.evaluate((sel) => {
    const el = document.querySelector(sel), r = el && el.getBoundingClientRect();
    if (!r) return false;
    // every 5 pixels (the handles that resize the columns are only 9 wide), inside the round corners
    for (let x = r.left + 14; x < r.right - 14; x += 5) for (let y = r.top + 14; y < r.bottom - 14; y += 5) {
      if (!el.contains(document.elementFromPoint(x, y))) return false;
    }
    return true;
  }, sel);
  const fileColours = (url, t, pts = GRID) => page.evaluate(async ({ url, t, pts }) => {
    const v = document.createElement('video');
    v.muted = true; v.preload = 'auto'; v.src = url;
    await new Promise((res, rej) => { v.onloadeddata = res; v.onerror = () => rej(new Error('cannot load ' + url)); });
    await new Promise((res) => { v.onseeked = res; v.currentTime = t + 1 / 60; });   // the middle of a frame
    await new Promise((res) => setTimeout(res, 120));
    const c = document.createElement('canvas');
    c.width = 270; c.height = 480;
    const g = c.getContext('2d', { willReadFrequently: true });
    g.drawImage(v, 0, 0, c.width, c.height);
    v.removeAttribute('src'); v.load();   // let go of the file: the browser has six connections to the app
    return pts.map(([x, y]) => Array.from(g.getImageData(Math.floor(x * c.width), Math.floor(y * c.height), 1, 1).data.slice(0, 3)));
  }, { url, t, pts });
  const liveColours = (pts = GRID) => page.evaluate((pts) => S.live.pixels(pts), pts);
  // second of the reel where piece i is alone on screen for the first time (after the transition into it)
  const startOf = (i) => page.evaluate((i) => RC.timeline(S.plan)[i].start + (i > 0 ? RC.transAt(S.plan, i - 1) : 0), i);
  const apart = (a, b) => a.reduce((s, c, i) => s + Math.abs(c[0] - b[i][0]) + Math.abs(c[1] - b[i][1]) + Math.abs(c[2] - b[i][2]), 0) / (a.length * 3);

  // ---------------------------------------------------------------- create, analyze, first edit (+ automatic review)
  await page.goto(BASE + '/');
  // ---- Claude: connected through the environment (the stand-in), one quiet line at the bottom
  await page.waitForSelector('#claudebottom #claude');
  check('connected: one quiet line, no card', (await page.locator('#claudebottom .chip.ok').innerText()).includes('מחובר')
    && (await page.locator('#claudetop .claude').count()) === 0 && (await page.locator('#claudebottom').innerText()).includes('ANTHROPIC_API_KEY'));
  // a computer with no key yet: the card alone, in place of the form (which could only refuse until Claude is connected)
  await page.route(BASE + '/api/claude', (r) => r.fulfill({ json: { source: null, key: '', installed: true, ok: false, kind: 'no_credential', message: 'עוד אין חיבור ל-Claude.' } }));
  await page.reload();
  await page.waitForSelector('#claudetop .claude');
  const card = await page.locator('#claudetop .claude').innerText();
  check('no key: the card says where to get one, step by step', /Claude Console/.test(card) && /Billing/.test(card) && /API keys/.test(card) && /Create key/.test(card), card.slice(0, 120));
  const primaries = await page.locator('.page .btn.primary:visible').allInnerTexts();
  check('and stands alone: no form, and one button that matters', !(await page.locator('.startform').isVisible())
    && primaries.join('|') === 'בדיקה ושמירה', primaries.join('|'));
  await page.fill('#ckey', 'sk-ant-api03-bad-key');
  await page.click('#claude .keyrow button');
  await page.waitForSelector('#claude .cmsg.cwarn');
  check('a key Claude does not know is refused, and says what to do', (await page.locator('#claude .cmsg').innerText()).includes('Console'));
  // the refusal is an answer of 400, which the browser logs; it is the answer the page expects, not an error
  const refused = errs.findIndex((e) => e.includes('status of 400'));
  if (refused >= 0) errs.splice(refused, 1);
  await page.fill('#ckey', '  sk-ant-api03-good-key-0123456789\n');
  await page.click('#claude .keyrow button');
  await page.waitForSelector('#claudebottom .chip.ok');
  check('a good key is checked and kept: the card gives way to the line', (await page.locator('#claudetop .claude').count()) === 0
    && (await toastText()).includes('המפתח עובד'));
  check('and to the form, with the cursor where the idea is written', await page.locator('.startform').isVisible()
    && await page.evaluate(() => document.activeElement === document.querySelector('.startform textarea')));
  await page.unroute(BASE + '/api/claude');
  await page.reload();
  check('a new reel asks for no name', (await page.locator('.startform input:not([type=file])').count()) === 0);
  await page.fill('textarea', 'רילז על הבוקר שלי בים, מהקפה הראשון ועד הגל הראשון');
  await page.setInputFiles('input[type=file]', [`${MEDIA}/h.mp4`, `${MEDIA}/photo.jpg`, `${MEDIA}/v.mp4`]);
  const chosen = await page.locator('.drop .chip').allInnerTexts();
  check('the new project form takes photos with the footage, and names them as photos', chosen.length === 3 && chosen[1].includes('photo.jpg') && chosen[1].includes('תמונה'), JSON.stringify(chosen));
  await page.locator('.drop .chip:has-text("photo.jpg") a').click();   // this reel starts from the two videos; a photo is added to it later
  check('a file can be taken out of the list', (await page.locator('.drop .chip').count()) === 2);
  // the kind of reel: the four types every creator starts with, and none
  await page.waitForSelector('#types .pick');
  const typeChips = await page.locator('#types .pick').allInnerTexts();
  check('the form offers the video types, and a reel without one', typeChips.join('|') === 'סקירה|טיפים|סיפור|פתיחת קופסה|בלי תבנית', typeChips.join('|'));
  check('with none picked at first', (await page.locator('#types .pick.on').innerText()) === 'בלי תבנית');
  await page.click('#types .pick[data-type="tips"]');
  const tipParts = await page.locator('#types .typeparts').innerText();
  check('a type picked shows its parts, in order', (await page.locator('#types .pick.on').innerText()) === 'טיפים'
    && /פתיחה.*הטיפים.*\(סיכום\)/.test(tipParts.replace(/\n/g, ' ')), tipParts);
  await shot('01-home');
  // the making screen is held on its first step for a moment, to read what it says there (the reel is made meanwhile)
  const held = { on: true, model: true };
  await page.route('**/api/projects/*/job', (r) => {
    if (!held.on) return r.continue();
    const now = Date.now() / 1000;
    return r.fulfill({ json: { id: 'held', kind: 'make', status: 'running', logs: ['מנתח את החומר'], error: null, started: now - 3, finished: null,
      stages: [{ key: 'listen', at: now - 3 }], detail: null, model_download: held.model, now } });
  });
  await page.click('button[type=submit]');
  // one button: the footage is looked through, and Claude edits and reviews, with no other click
  await page.waitForSelector('#making .step', { timeout: 60000 });
  NAME = decodeURIComponent((await page.evaluate(() => location.hash)).split('/')[2]);
  check('the folder is named by the date', /^\d{4}-\d{2}-\d{2}(-\d+)?$/.test(NAME), NAME);
  const shown = await page.locator('#making .step').evaluateAll((els) => els.map((e) => e.dataset.step));
  check('while the reel is made, its steps are shown', shown.join(',') === 'upload,listen,edit,review', shown.join(','));
  check('and the reel is called by its idea', (await page.locator('.crumb').innerText()) === 'רילז על הבוקר שלי בים');
  await page.waitForSelector('#making .step.now[data-step="listen"] .hint');
  const hintDown = await page.locator('#making .step.now .hint').innerText();
  held.model = false;
  await page.waitForFunction(() => { const x = document.querySelector('#making .step.now .hint'); return !!x && !x.textContent.includes('מודל'); });
  const hintHere = await page.locator('#making .step.now .hint').innerText();
  check('the speech model is said to come down only when it does', hintDown.includes('הפעם יורד גם מודל התמלול') && hintHere === 'התמלול נעשה על המחשב שלכם.',
    JSON.stringify([hintDown, hintHere]));
  const stepTexts = await page.locator('#making .step').allInnerTexts();
  check('and Claude watches the reel to check its choices, not to polish', stepTexts.some((t) => t.includes('Claude צופה בריל ובודק את הבחירות'))
    && !stepTexts.some((t) => t.includes('מלטש')), JSON.stringify(stepTexts));
  held.on = false;
  await page.unroute('**/api/projects/*/job');
  // a made reel opens on its decisions: everything that was filmed, and what is in the reel, what is out and why
  await page.waitForSelector('#dec .dp', { timeout: 180000 });
  await page.waitForTimeout(500);
  let p = await project();
  log('first edit');
  check('the server said so for this reel: the model came down with its first transcription', (await get(`/api/projects/${NAME}/job`)).model_download === true);
  check('then by the name Claude gave it', (await page.locator('.crumb').innerText()) === 'בדיקה' && p.title === 'בדיקה');
  check('the plan dropped the clip that does not exist', p.plan.segments.length === 3 && !p.plan.segments.some((s) => s.clip_id === 'c9'), `segments=${p.plan.segments.length}`);
  check('automatic review answered in the chat', (await page.locator('.msg.ai').count()) === 2 && (await page.locator('.msg.ai .chip:has-text("בדיקה")').count()) === 1);
  check('review fix became its own version', p.versions.length === 2 && p.versions[1].label === 'תיקונים אחרי בדיקה', JSON.stringify(p.versions.map((v) => v.label)));
  check('review fix is in the plan', p.plan.segments[1].reframe === 'right');
  check('the reel keeps a copy of its type', !!p.video_type && p.video_type.key === 'tips' && p.video_type.parts.length === 3, JSON.stringify(p.video_type));
  check('Claude says which part of the type each piece serves', JSON.stringify(p.plan.segments.map((s) => s.part)) === '["פתיחה","הטיפים","הטיפים"]',
    JSON.stringify(p.plan.segments.map((s) => s.part)));
  check('the first edit is a choice of moments, with no polish', !p.plan.overlays.length && !p.plan.layers.length && !p.plan.sounds.length
    && p.plan.segments.every((s) => s.zoom === 'none' && s.look === 'none' && s.speed === 1) && p.plan.captions === false,
    JSON.stringify(p.plan.segments.map((s) => [s.transition, s.zoom, s.look])));

  // ---------------------------------------------------------------- the decisions page
  const rows = () => page.locator('#dec .dp').evaluateAll((els) => els.map((e) => ({ clip: e.dataset.clip, status: e.dataset.status,
    unit: ['speech', 'pause', 'scene'].find((c) => e.classList.contains(c)), start: +e.dataset.start, end: +e.dataset.end,
    say: (e.querySelector('.say') || {}).textContent || '', why: (e.querySelector('.why') || {}).textContent || '' })));
  const decided = () => page.waitForFunction(() => !S.decBusy && !document.querySelector('#declist.busy'));
  const segsNow = (pl) => JSON.stringify(pl.segments.map((s) => [s.clip_id, s.start, s.end, s.role]));
  check('the decisions tab is the one open, with the chat and the reel, and no timeline', (await page.locator('#tab-decide.on').count()) === 1
    && (await page.locator('.tclip').count()) === 0 && (await page.locator('#panel .composer textarea').count()) === 1
    && (await page.locator('.rail').count()) === 0 && (await page.locator('#viewer .phone.live').count()) === 1);
  let R = await rows();
  check('every file of the footage is listed, in the order filmed', JSON.stringify([...new Set(R.map((r) => r.clip))]) === '["c1","c2"]'
    && (await page.locator('.dclip .dchead').allInnerTexts()).join('|').includes('h.mp4'), JSON.stringify([...new Set(R.map((r) => r.clip))]));
  const unsure = R.find((r) => r.status === 'unsure');
  check('what Claude was not sure about is out, marked as unsure, with its kind of reason and its reason', !!unsure && unsure.say.includes('אה')
    && unsure.why.includes('לא בטוח') && unsure.why.includes('מילות מילוי') && unsure.why.includes('הקצב הטבעי'), JSON.stringify(unsure));
  const quiet = R.find((r) => r.unit === 'pause');
  check('the pause at the end is out as silence, decided by reelcut itself', !!quiet && quiet.status === 'out' && quiet.why.includes('שתיקה') && quiet.start > 9,
    JSON.stringify(quiet));
  const inRows = R.filter((r) => r.status === 'in' && r.unit === 'speech');
  check('what is in the reel says its part in it and why', inRows.some((r) => r.say.includes('שלום לכולם') && r.why.includes('פתיחה') && r.why.includes('פנייה לצופים'))
    && inRows.some((r) => r.say.includes('לכם איך') && r.why.includes('הטיפים') && r.why.includes('המשפט המרכזי')), JSON.stringify(inRows));
  // the parts of the type, in order: how much of the reel each one has; the optional summary has none
  const strip = () => page.locator('#pstrip .ppart').evaluateAll((els) => els.map((e) => ({ part: e.dataset.part || '', cls: e.className, text: e.innerText.replace(/\n/g, ' ') })));
  let PS = await strip();
  check('above the list, the parts of the type in order, with the seconds of each', PS.length === 3 && PS[0].part === 'פתיחה' && PS[0].cls.includes('has')
    && PS[1].part === 'הטיפים' && /\d/.test(PS[1].text) && PS[2].part === 'סיכום' && PS[2].cls.includes('none') && PS[2].text.includes('אין'), JSON.stringify(PS));
  await page.locator('#pstrip .ppart[data-part="הטיפים"]').click();
  const tipsAt = await page.evaluate(() => RC.timeline(S.plan)[1].start);
  check('a click on a part moves the reel to its first piece', Math.abs((await page.evaluate(() => S.playhead)) - tipsAt) < 0.05);
  check('nothing of the speech is left without a decision', R.filter((r) => r.unit === 'speech').every((r) => r.why.trim().length > 0));
  const sceneRow = R.find((r) => r.clip === 'c2');
  check('a shot without speech is a picture in the same list', !!sceneRow && sceneRow.unit === 'scene' && sceneRow.status === 'in'
    && (await page.locator('#dec .dp.scene img').count()) >= 1, JSON.stringify(sceneRow));
  const takesNow = () => page.locator('.dtakes .dtake').evaluateAll((els) => els.map((e) => ({ inReel: e.classList.contains('in'), say: e.querySelector('.say').textContent })));
  let tk = await takesNow();
  check('a line said twice: its takes together, the one in the reel marked, and why it was chosen', tk.length === 2 && tk[0].inReel && !tk[1].inReel
    && tk.every((t) => t.say.includes('עורכים רילז בקלות')) && (await page.locator('.dtakes .why').innerText()).includes('הקצב טבעי'), JSON.stringify(tk));
  check('the counter says how much is in, out and unsure', (await page.locator('#deccount').innerText()).includes('1 לא בטוח'), await page.locator('#deccount').innerText());
  check('above the list, what a question mark means and what to do with it', (await page.locator('#unsurehelp').innerText()).includes('להשאיר בחוץ'));
  await page.locator('#dec .dp.unsure').hover();
  check('a piece Claude was not sure about offers both choices on the row', await page.locator('#dec .dp.unsure .actin').isVisible()
    && await page.locator('#dec .dp.unsure .actkeep').isVisible());
  await page.locator('#dec .dp.in', { hasText: 'שלום לכולם' }).hover();
  check('any other row says what a click on it does', (await page.locator('#dec .dp.in', { hasText: 'שלום לכולם' }).locator('.act').textContent()) === 'להוציא מהריל');
  check('the list is not dimmed while a click is on its way', await page.evaluate(() => {
    const e = document.querySelector('#declist'); e.classList.add('busy');
    const o = getComputedStyle(e).opacity; e.classList.remove('busy');
    return o === '1';
  }));
  check('a stretch nobody decided about says so', await page.evaluate(() => {
    const t = h('div', {}, decWhy({ status: 'unsure', by: 'auto', kind: null, reason: '' })).textContent;
    return t.includes('Claude לא החליט') && t.includes('לא בטוח');
  }));
  // the reel's bar under the live view: its pieces, the playhead and the time; a piece in the reel says where it plays
  const bar = () => page.evaluate(() => ({ segs: document.querySelectorAll('#reelbar .rbseg').length, time: (document.querySelector('#rbtime') || {}).textContent || '',
    note: (document.querySelector('#dres') || {}).textContent || '', mark: !!document.querySelector('#rbmark'), cut: !!document.querySelector('#rbcut'),
    ph: S.playhead, len: RC.totalDur(S.plan), playing: !!(S.live && S.live.playing) }));
  let B = await bar();
  check('under the live view, a bar of the reel: its pieces, and the time', B.segs === 3 && B.time.includes(' / ') && B.note === '', JSON.stringify(B));
  check('a piece in the reel says where in the reel it plays', (await page.locator('#dec .dp.in', { hasText: 'שלום לכולם' }).locator('.rtime').innerText()).includes('בריל 00:00'));
  const track = await page.locator('#rbtrack').boundingBox();
  await page.mouse.click(track.x + track.width * 0.75, track.y + track.height / 2);
  B = await bar();
  check('a click on the bar moves the reel there', Math.abs(B.ph - 0.75 * B.len) < 0.25, JSON.stringify(B));
  check('and lights the piece that plays there, in the list', (await page.locator('#dec .dp.now').count()) >= 1
    && (await page.locator('#dec .dp.now').first().getAttribute('data-seg')) === String(await page.evaluate(() => segAt(S.playhead))));
  await page.mouse.move(track.x + track.width * 0.1, track.y + track.height / 2);
  await page.mouse.down();
  await page.mouse.move(track.x + track.width * 0.4, track.y + track.height / 2, { steps: 5 });
  await page.mouse.up();
  B = await bar();
  check('and a drag on it scrubs', Math.abs(B.ph - 0.4 * B.len) < 0.2, JSON.stringify(B));
  await page.locator('#rbplay').click();
  await page.waitForFunction((t) => S.live.playing && S.playhead > t + 0.4, B.ph, { timeout: 15000 });
  check('its play button plays the reel', (await bar()).playing);
  await page.locator('#dec .dchead').first().click();   // the focus off the button: space is the page's again
  await page.keyboard.press('Space');
  await page.waitForTimeout(200);
  check('and the space bar stops it, on the decisions page too', !(await bar()).playing);
  // while the reel plays, the list goes to the row that is playing (the list made short, so that it scrolls)
  const follow = () => page.evaluate(() => {
    const d = document.querySelector('#dec'), b = d.getBoundingClientRect(), t = S.playhead;
    const row = [...d.querySelectorAll('#declist [data-at]')].find((x) => +x.dataset.at - 0.01 <= t && t < +x.dataset.to);
    const r = row && row.getBoundingClientRect();
    return { at: t, row: row ? row.dataset.at : null, seen: !!r && r.top >= b.top - 1 && r.bottom <= b.bottom + 1, top: d.scrollTop, max: d.scrollHeight - d.clientHeight };
  });
  const tlNow = await page.evaluate(() => RC.timeline(S.plan).map((x) => x.start));
  const [listTop, phWas] = await page.evaluate(() => [document.querySelector('#dec').scrollTop, S.playhead]);
  await page.evaluate(() => { const d = document.querySelector('#dec'); d.style.maxHeight = '260px'; d.scrollTop = d.scrollHeight; setPlayhead(0.2); });
  await page.locator('#rbplay').click();
  await page.waitForFunction(() => S.live.playing && S.playhead > 0.5, null, { timeout: 15000 });
  await page.waitForTimeout(900);   // the list scrolls smoothly
  let F = await follow();
  check('play: the list goes to the row that is playing', F.seen && F.max > 40, JSON.stringify(F));
  await page.evaluate((t) => setPlayhead(t + 0.2), tlNow[2]);
  await page.waitForFunction((t) => S.live.playing && S.playhead > t + 0.5, tlNow[2], { timeout: 15000 });
  await page.waitForTimeout(900);
  F = await follow();
  check('and it follows the reel as it plays on, to a piece further down', F.seen && F.at > tlNow[2], JSON.stringify(F));
  // scrolled by hand while the reel plays, the list stays where the creator put it
  const decBox = await page.locator('#dec').boundingBox();
  await page.mouse.move(decBox.x + decBox.width / 2, decBox.y + 60);
  await page.mouse.wheel(0, -4000);
  await page.waitForTimeout(400);
  const handTop = (await follow()).top;
  await page.evaluate((t) => setPlayhead(t + 0.2), tlNow[1]);   // the shot without speech, at the end of the list
  await page.waitForFunction((t) => S.live.playing && S.playhead > t + 0.5, tlNow[1], { timeout: 15000 });
  await page.waitForTimeout(900);
  F = await follow();
  check('scrolled by hand while it plays, the list stays where it was put', F.top === handTop && !F.seen, JSON.stringify({ handTop, ...F }));
  await page.evaluate(() => { S.live.pause(); document.querySelector('#dec').style.maxHeight = ''; });
  await page.waitForFunction(() => !S.live.playing);
  await page.evaluate(([top, t]) => { setPlayhead(t); document.querySelector('#dec').scrollTop = top; }, [listTop, phWas]);   // as it was, for what follows
  await shot('02-decisions');
  // "leave it out": the creator looked at what Claude was not sure about, and the question mark goes. It stays
  // Claude's decision, with its reason, so that bringing it back later still counts as a change to it
  const unsStart = +(await page.locator('#dec .dp.unsure').getAttribute('data-start'));
  const cut0 = segsNow((await project()).plan);
  await page.locator('#dec .dp.unsure').hover();
  await page.locator('#dec .dp.unsure .actkeep').click();
  await decided();
  p = await project();
  const kept = p.plan.dropped.find((d) => d.kind === 'filler');
  check('"leave it out" keeps it out, sure now, with Claude\'s reason, and nothing in the reel moves', !!kept && !kept.uncertain && kept.by === 'claude'
    && segsNow(p.plan) === cut0, JSON.stringify(kept));
  check('and the question mark goes, with a word under the row', (await page.locator('#dec .dp.unsure').count()) === 0 && (await page.locator('#unsurehelp').count()) === 0
    && (await bar()).note.includes('נשאר בחוץ') && !(await page.locator('#deccount').innerText()).includes('לא בטוח'), (await bar()).note);
  // a click on it puts it in the reel, joined to the piece it continues
  const uns = page.locator(`#dec .dp.out[data-clip="c1"][data-start="${unsStart}"]`);
  const unsMid = (unsStart + +(await uns.getAttribute('data-end'))) / 2;
  const unsBox = await uns.evaluate((e) => { const r = e.getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; });
  const seen0 = await page.evaluate(() => momentAt(S.playhead));
  await uns.click();
  await decided();
  p = await project();
  R = await rows();
  B = await bar();
  // the row that holds the piece now (it may have joined the row of the piece it continues)
  const back = await page.evaluate((m) => {
    const e = [...document.querySelectorAll('#dec .dp[data-clip="c1"]')].find((x) => +x.dataset.start <= m && m <= +x.dataset.end);
    const r = e.getBoundingClientRect(), box = document.querySelector('#dec').getBoundingClientRect();
    return { status: e.dataset.status, lit: e.classList.contains('lit-in'), seen: r.top >= box.top && r.bottom <= box.bottom, at: +e.dataset.at, to: +e.dataset.to,
      chip: (e.querySelector('.rtime') || {}).textContent || '', start: +e.dataset.start, top: r.top, bottom: r.bottom,
      next: (e.nextElementSibling || {}).id || '' };
  }, unsMid);
  check('the clicked piece is in, still in view, and lights up', back.status === 'in' && back.lit && back.seen, JSON.stringify(back));
  const joined = back.start < unsStart - 0.02;
  check('it stays where it was clicked: nothing jumps', Math.abs(joined ? back.bottom - unsBox.bottom : back.top - unsBox.top) < 3,
    JSON.stringify({ joined, before: unsBox, after: back }));
  check('right under the row, what it did: it went in, where, and how long the reel is now', back.next === 'dafter' && B.note.includes('נכנס לריל ב־')
    && B.note.includes('התארך') && B.mark && back.chip.includes('בריל'), JSON.stringify(B));
  const seen1 = await page.evaluate(() => momentAt(S.playhead));
  check('the live view stays on the picture it showed', !!seen0 && !!seen1 && seen1.clip === seen0.clip && Math.abs(seen1.t - seen0.t) < 0.05,
    JSON.stringify({ seen0, seen1 }));
  check('a click puts it in the reel, as part of the piece before it', p.plan.segments.length === 3 && p.plan.segments[0].clip_id === 'c1'
    && Math.abs(p.plan.segments[0].start - 0.4) < 0.06 && Math.abs(p.plan.segments[0].end - 3.2) < 0.06 && !R.some((r) => r.status === 'unsure')
    && R.some((r) => r.status === 'in' && r.say.includes('אה')), segsNow(p.plan));
  check('the edit on screen is the saved one', (await page.evaluate(() => JSON.stringify(S.plan.segments.map((s) => [s.clip_id, s.start, s.end, s.role])))) === segsNow(p.plan));
  check('a decision is saved at once, with no version of its own', p.versions.length === 2);
  // what Claude left out and the creator brought back: they are asked why, right under the row (not a must)
  const ask = () => page.evaluate(() => { const e = document.querySelector('#dask'); return e ? { text: e.textContent, done: e.classList.contains('done'),
    after: (e.closest('#dafter').previousElementSibling || {}).dataset || {} } : null; });
  let A = await ask();
  check('after a click that changes what Claude decided, the creator is asked why, under the row', !!A && A.text.includes('למה החזרת את זה?') && !A.done
    && +A.after.start <= unsMid && unsMid <= +A.after.end && (await page.locator('#dask .askchips .chip').count()) === 6, JSON.stringify(A));
  await page.locator('#dask .askchips .chip', { hasText: 'סיפור אישי' }).click();
  await page.waitForSelector('#dask.done');
  check('a reason picked is saved, and the page says so', (await ask()).text.includes('נשמר: סיפור אישי'));
  // a click takes a piece out; a second click brings it back where it was
  const segs0 = segsNow(p.plan);
  await page.locator('#dec .dp.in', { hasText: 'שלום לכולם' }).click();
  await decided();
  p = await project();
  R = await rows();
  const outRow = R.find((r) => r.say.includes('שלום לכולם'));
  check('a click takes a piece out of the reel, marked as taken out by the creator', p.plan.segments.length === 2 && !!outRow && outRow.status === 'out'
    && outRow.why.includes('הוצא על ידך') && p.plan.dropped.some((d) => d.by === 'creator'), JSON.stringify(outRow));
  A = await ask();
  check('the next click that changes what Claude decided asks about itself', !!A && A.text.includes('למה הוצאת את זה?')
    && (await page.locator('#dask').count()) === 1, JSON.stringify(A));
  await page.fill('#askwhy', 'פתיחה חלשה מדי');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#dask.done');
  check('a reason in the creator\'s own words shows with the decision', (await rows()).find((r) => r.say.includes('שלום לכולם')).why.includes('פתיחה חלשה מדי'));
  PS = await strip();
  check('without its opening, the reel shows the opening as missing', PS[0].part === 'פתיחה' && PS[0].cls.includes('missing') && PS[0].text.includes('חסר'), JSON.stringify(PS));
  B = await bar();
  check('the note says it went out and how much shorter the reel is, and the bar marks where', B.note.includes('הוצא מהריל') && B.note.includes('התקצר') && B.cut && B.segs === 2,
    JSON.stringify(B));
  await page.locator('#dhear').click();
  await page.waitForFunction(() => S.live.playing, null, { timeout: 10000 });
  check('"hear the cut" plays the reel across the place it was taken from', (await bar()).playing);
  await page.evaluate(() => S.live.pause());
  await page.locator('#dec .dp.out', { hasText: 'שלום לכולם' }).click();
  await decided();
  p = await project();
  check('and a second click puts it back where it was', segsNow(p.plan) === segs0, `${segs0} -> ${segsNow(p.plan)}`);
  check('taking back one\'s own click asks nothing, and the piece has Claude\'s reason again', (await ask()) === null
    && (await rows()).find((r) => r.say.includes('שלום לכולם')).why.includes('פנייה לצופים'), JSON.stringify((await rows()).find((r) => r.say.includes('שלום לכולם'))));
  PS = await strip();
  check('as the opening of the type again', p.plan.segments[0].part === 'פתיחה' && PS[0].cls.includes('has'), JSON.stringify(PS));
  // the other take
  await page.locator('.dtake:not(.in)').click();
  await decided();
  p = await project();
  tk = await takesNow();
  check('the note says the other take went in', (await bar()).note.includes('גרסה 2 נכנסה לריל'), (await bar()).note);
  A = await ask();
  check('another take is asked about too', !!A && A.text.includes('למה הגרסה הזאת?') && A.after.group === '0', JSON.stringify(A));
  await page.click('#askskip');
  check('and the question can be skipped', (await ask()) === null);
  check('a click on the other take puts it in the reel instead', p.plan.takes[0].chosen === 1 && p.plan.takes[0].by === 'creator' && !tk[0].inReel && tk[1].inReel
    && p.plan.segments.some((s) => s.clip_id === 'c1' && Math.abs(s.start - 7.7) < 0.1) && !p.plan.segments.some((s) => s.clip_id === 'c1' && s.start < 6.5 && s.end > 7.0),
    segsNow(p.plan));
  check('the take that went out is out as a repeat', p.plan.dropped.some((d) => d.kind === 'repeat' && Math.abs(d.start - 6.05) < 0.1 && Math.abs(d.end - 7.7) < 0.1),
    JSON.stringify(p.plan.dropped));
  await page.locator('.dtake:not(.in)').click();   // and back to the first, for what follows
  await decided();
  p = await project();
  check('and back to the first take', segsNow(p.plan) === segs0 && p.plan.takes[0].chosen === 0, segsNow(p.plan));
  check("Claude's take again, with Claude's reason, and nothing asked", (await ask()) === null && p.plan.takes[0].by === 'claude'
    && (await page.locator('.dtakes .why').innerText()).includes('הקצב טבעי'));
  // a pause brought back is in the reel with a row of its own, where it can be found and taken out again
  const segs1 = segsNow(p.plan);
  const endQuiet = page.locator('#dec .dp.out.pause[data-clip="c1"]').last();
  const qMid = (+(await endQuiet.getAttribute('data-start')) + +(await endQuiet.getAttribute('data-end'))) / 2;
  await endQuiet.click();
  await decided();
  p = await project();
  const qRow = () => page.evaluate((m) => { const e = [...document.querySelectorAll('#dec .dp.pause[data-clip="c1"]')].find((x) => +x.dataset.start - 0.02 <= m && m <= +x.dataset.end + 0.02);
    return e ? { status: e.dataset.status, chip: (e.querySelector('.rtime') || {}).textContent || '' } : null; }, qMid);
  let Q = await qRow();
  check('a pause brought back has its row, in the reel, with its place there', !!Q && Q.status === 'in' && Q.chip.includes('בריל') && segsNow(p.plan) !== segs1
    && (await ask()) === null, JSON.stringify(Q));
  await page.locator('#dec .dp.in.pause[data-clip="c1"]').last().click();
  await decided();
  p = await project();
  Q = await qRow();
  const sameCut = (a, b) => a.length === b.length && a.every((s, k) => s[0] === b[k][0] && Math.abs(s[1] - b[k][1]) < 0.1 && Math.abs(s[2] - b[k][2]) < 0.1);
  check('and one click takes it out again', !!Q && Q.status === 'out' && sameCut(JSON.parse(segsNow(p.plan)), JSON.parse(segs1)), `${JSON.stringify(Q)} ${segs1} -> ${segsNow(p.plan)}`);
  check('a decision is a change by hand: Claude keeps a version of it before its next change', await page.evaluate(() => S.manual));
  // a piece plays from the footage, and stops at its end
  const firstRow = page.locator('#dec .dp.in', { hasText: 'שלום לכולם' });
  const pieceEnd = +(await firstRow.getAttribute('data-end'));
  await firstRow.locator('.dplay').click();
  await page.waitForFunction(() => { const v = document.querySelector('#decplay video'); return !!v && !v.paused && v.currentTime > 0.8; }, null, { timeout: 15000 });
  await page.waitForFunction(() => { const v = document.querySelector('#decplay video'); return v.paused; }, null, { timeout: 15000 });
  const stopAt = await page.evaluate(() => document.querySelector('#decplay video').currentTime);
  check('the play button plays the piece from the footage, and stops at its end', stopAt > pieceEnd - 0.1 && stopAt < pieceEnd + 0.3, `${stopAt.toFixed(2)} (the piece ends at ${pieceEnd})`);
  await shot('02-decisions-after');

  // ---------------------------------------------------------------- the polish: the timeline and the tools, on the other tab
  await page.click('#tab-polish');
  await page.waitForSelector('.tclip');
  check('the polish tab has the timeline and every tool', (await clips()) === 3 && (await page.locator('.rail button').count()) === 9 && (await page.locator('#dec').count()) === 0);
  check('a new reel has no subtitles until they are switched on', (await page.locator('.ccw').count()) === 0);
  await page.click('#tog-cc');
  await saved();
  check('one switch turns them on', (await project()).plan.captions === true && (await page.locator('.ccw').count()) > 0);
  // the creator polishes (Claude adds none of it by itself): an opening text, a closing text, a dissolve into shot 2,
  // and a zoom and a warm look on shot 3. Then a fresh preview, to hold the live view against.
  await page.evaluate(() => edit((p) => {
    p.overlays = [{ ...TEXT0, text: 'ככה עורכים רילז', start: 0, end: 2.5, position: 'top', style: 'hook', animation: 'pop' },
                  { ...TEXT0, text: 'עקבו לעוד טיפים', start: 7.0, end: 8.3, position: 'bottom', style: 'cta' }];
    Object.assign(p.segments[1], { transition: 'dissolve', transition_duration: 0.4 });
    Object.assign(p.segments[2], { zoom: 'punch', look: 'warm' });
  }));
  await saved();
  await page.evaluate(() => doRender(true));
  await idle();
  p = await project();
  check('a preview is ready and matches the edit', !!p.outputs.preview && p.outputs.preview.key === p.render_key);
  await view('live');
  // ---------------------------------------------------------------- the viewer: the edit, played live from the footage
  await liveReady();
  let lv = await live();
  check('the viewer opens on the live view, drawn with the looks of the renderer',
    (await page.evaluate(() => S.view)) === 'live' && (await page.locator('.phone.live canvas').count()) === 1 && lv.webgl && lv.looks, JSON.stringify([lv.webgl, lv.looks]));
  await seek(0.3);
  lv = await live();
  check('the live view shows the subtitle line, right to left, with the spoken word marked',
    !!lv.caption && lv.caption.words.join(' ') === 'שלום לכולם' && lv.caption.hi === 0 && lv.caption.dir === 'rtl', JSON.stringify(lv.caption));
  const capWords = await page.locator('.lv-cap > span > span').evaluateAll((els) => els.map((el) => [el.textContent, el.className, Math.round(el.getBoundingClientRect().left)]));
  check('the first word of a Hebrew line is on the right, in the highlight colour', capWords.length === 2 && capWords[0][0] === 'שלום' && capWords[0][1] === 'hi' && capWords[0][2] > capWords[1][2], JSON.stringify(capWords));
  await seek(0.6);
  lv = await live();
  check('the highlight moves on with the speech', !!lv.caption && lv.caption.hi === 1, JSON.stringify(lv.caption));
  check('the live view shows the opening text', lv.texts.join('|') === 'ככה עורכים רילז', JSON.stringify(lv.texts));
  const hookBox = await page.locator('.lv-ov.ov-hook span').first().boundingBox(), phoneBox = await page.locator('.phone.live').boundingBox();
  const hookMid = (hookBox.x + hookBox.width / 2 - phoneBox.x) / phoneBox.width;
  check('the opening text sits in the middle of the frame, near the top', Math.abs(hookMid - 0.5) < 0.03 && (hookBox.y - phoneBox.y) / phoneBox.height < 0.3, hookMid.toFixed(3));
  // the same moments of the rendered preview: a plain piece, and one that is reframed, zoomed and coloured
  const prevUrl = `${p.outputs.preview.url}?v=${p.outputs.preview.mtime}`;
  const plainFile = await fileColours(prevUrl, 0.6), lookFile = await fileColours(prevUrl, 6.5);
  const plainLive = await liveColours();
  await seek(6.5);
  const lookLive = await liveColours();
  check('the live picture is the picture of the rendered video', apart(plainLive, plainFile) < 6 && apart(plainLive, lookFile) > 30,
    `${apart(plainLive, plainFile).toFixed(1)} levels apart (another piece: ${apart(plainLive, lookFile).toFixed(1)})`);
  check('also with a reframe, a zoom and a look', apart(lookLive, lookFile) < 12 && apart(lookLive, plainFile) > 30,
    `${apart(lookLive, lookFile).toFixed(1)} levels apart (another piece: ${apart(lookLive, plainFile).toFixed(1)})`);
  // play: the clock runs with the piece's own sound; the next piece is waiting, silent
  await seek(0.2);
  await page.click('#playbtn');
  await page.waitForFunction(() => S.live.time > 1.0, null, { timeout: 15000 });
  lv = await live();
  const c1 = lv.elements.find((e) => e.key === 'c1#0');
  check('play runs the edit with the sound of the piece on screen', lv.playing && lv.audio === 'running' && !!c1 && !c1.paused && c1.level > 0.99
    && Math.abs(c1.t - (p.plan.segments[0].start + lv.time)) < 0.08 && lv.elements.filter((e) => e.key !== 'c1#0').every((e) => e.level === 0),
    JSON.stringify(lv.elements.map((e) => [e.key, +e.t.toFixed(2), e.level])));
  check('the playhead of the timeline follows', Math.abs((await page.evaluate(() => S.playhead)) - lv.time) < 0.15);
  await page.waitForFunction((t) => S.live.time > t, (await startOf(1)) + 0.3, { timeout: 15000 });
  lv = await live();
  check('a cut goes on to the next piece without a stop', lv.playing && !lv.waiting && lv.layout.a === 1 && Math.abs(lv.late[0]) < 0.08, JSON.stringify([lv.layout, lv.late]));
  await page.keyboard.press('Space');
  lv = await live();
  check('Space stops, and every video with it', !lv.playing && lv.elements.every((e) => e.paused), JSON.stringify(lv.elements.map((e) => e.paused)));
  await shot('02a-live');
  // the rendered file has a view of its own
  await view('file');
  check('the other view plays the rendered file', (await page.locator('#player').count()) === 1 && (await page.locator('.phone.live').count()) === 0);
  check('no "edit changed" badge on a fresh preview', (await page.locator('#stale:visible').count()) === 0);
  await view('live');
  // the main view is the cut itself: one row per piece; subtitles are one tool among the others
  check('the story lists every piece of the cut', (await page.locator('.story .srow').count()) === 3);
  const nb = await page.locator('.note').boundingBox();
  check("Claude's note takes one line until it is opened", !!nb && nb.height < 40, JSON.stringify(nb));
  check('no subtitle settings on the main view', (await page.locator('#insp .capstyle').count()) === 0 && (await page.locator('.rail button').count()) === 9);
  await shot('02-editor');
  await page.locator('.story .srow').nth(1).click();
  check('a click on a row opens that piece', (await page.locator('.ihead h2').innerText()) === 'קטע 2' && (await page.locator('.tclip.sel').count()) === 1);
  await shot('02b-piece');
  await page.keyboard.press('Escape');
  check('Esc goes back to the story', (await page.locator('.story .srow').count()) === 3);

  // ---------------------------------------------------------------- silences and filler words, without Claude
  // the fake transcript has an "אה" at the end of shot 1 (Claude was unsure about it, and it was brought back) and a 1.2s pause in the middle of shot 3
  const d0 = p.duration, cta0 = p.plan.overlays[1].start;
  await page.click('#cmd-tighten');
  await saved();
  p = await project();
  log('clean silences:', await toastText());
  check('the long pause was cut out of the middle of a shot', (await clips()) === 4 && p.duration < d0 - 1.2, `${d0.toFixed(2)}s -> ${p.duration.toFixed(2)}s`);
  let idx = await get(`/api/projects/${NAME}/index`);
  const filler = idx.clips.c1.words.find((x) => x.word === 'אה');
  check('the filler word is out of the reel', !p.plan.segments.some((s) => s.clip_id === 'c1' && s.keep_audio && filler.start < s.end - 0.02 && filler.end > s.start + 0.02));
  check('the closing text moved earlier with its shot', p.plan.overlays[1].start < cta0 - 1.0, `${cta0} -> ${p.plan.overlays[1].start}`);
  await page.keyboard.press('Control+KeyZ');
  check('one Ctrl+Z brings the silences back', (await clips()) === 3);
  await page.keyboard.press('Control+Shift+KeyZ');
  await shot('03-silences');
  const N = await clips();  // shots from here on

  // ---------------------------------------------------------------- tools on one piece: look, zoom, transition
  await page.locator('.tclip').nth(1).click();
  await tool('look');
  await page.click('.look[data-look="vivid"]');
  await page.click('.tbody .segc button:has-text("קירוב")');
  // ---- the zoom: how close it gets, how sharp it stays, and what it closes in on
  await page.waitForSelector('#zoomamt');
  await seek((await startOf(1)) + 0.3);
  const pic = await page.locator('.src').boundingBox();
  // the piece's 9:16 window, as parts of its picture (the whole picture when the clip is upright)
  const zw = await page.evaluate(() => { const s = S.plan.segments[1], c = S.index.clips[s.clip_id]; return { ...RCLive.math.cropWindow(c.display_w, c.display_h, s.reframe), dw: c.display_w }; });
  let zb = await page.locator('#zoombox').boundingBox();
  check('a zoomed piece shows its zoom frame on its picture, in the middle of its 9:16 window',
    Math.abs(zb.width - pic.width * zw.w / 1.15) < 2.5 && Math.abs(zb.x + zb.width / 2 - pic.x - pic.width * (zw.x + zw.w / 2)) < 2.5, JSON.stringify([zb, pic, zw]));
  check('an item can be marked on any piece, for its zoom to follow', (await page.locator('#marktarget').count()) === 1);
  const zs = await page.locator('#zoomamt').boundingBox();
  const zAt = (v) => zs.x + zs.width * (1 - (v - 1.05) / 1.95);   // the page reads right to left: the weak end is on the right
  await page.mouse.move(zAt(1.15), zs.y + zs.height / 2);
  await page.mouse.down();
  await page.mouse.move(zAt(1.6), zs.y + zs.height / 2, { steps: 4 });
  const during = await page.evaluate(() => [S.plan.segments[1].zoom_amount, S.live.debug().shown.w, document.querySelector('#zoombox').getBoundingClientRect().width]);
  check('the picture and the frame answer while the slider moves', during[0] > 1.3 && during[0] < 1.9 && Math.abs(during[1] - zw.w / during[0]) < 0.005
    && Math.abs(during[2] - pic.width * zw.w / during[0]) < 2.5, JSON.stringify(during));
  await page.mouse.move(zAt(2.0), zs.y + zs.height / 2, { steps: 4 });
  await page.mouse.up();
  const amt = await page.evaluate(() => S.plan.segments[1].zoom_amount);
  check('the slider sets how close the zoom gets', amt > 1.8 && amt < 2.2, String(amt));
  const sharp = await page.locator('#sharp').innerText(), sharpCls = await page.locator('#sharp').getAttribute('class');
  // the test footage is small: twice as close, every pixel of it becomes about three pixels of the video
  const stretch = 1080 * amt / (zw.w * zw.dw);
  check('the sharpness meter says what the zoom costs', stretch > 2 && sharpCls.includes('soft') && sharp.includes(`פי ${stretch.toFixed(1)}`) && sharp.includes(`${Math.round(100 / (amt * amt))}%`),
    `${sharpCls}: ${sharp.replace(/\n/g, ' / ')}`);
  zb = await page.locator('#zoombox').boundingBox();
  await page.mouse.move(zb.x + zb.width / 2, zb.y + zb.height / 2);
  await page.mouse.down();
  await page.mouse.move(zb.x + zb.width / 2 - pic.width * zw.w * 0.1, zb.y + zb.height / 2 + pic.height * zw.h * 0.15, { steps: 5 });
  await page.mouse.up();
  const zf = await page.evaluate(() => { const s = S.plan.segments[1], d = S.live.debug(); return [s.zoom_x, s.zoom_y, d.shown, d.window]; });
  // a tenth of the window to the left, 15% of it down; the live view shows that spot in the middle
  check('dragging the frame chooses what the zoom closes in on', Math.abs(zf[0] - 0.4) < 0.02 && Math.abs(zf[1] - 0.65) < 0.02
    && Math.abs(zf[2].x + zf[2].w / 2 - (zf[3].x + zf[0] * zf[3].w)) < 0.005 && Math.abs(zf[2].y + zf[2].h / 2 - (zf[3].y + zf[1] * zf[3].h)) < 0.005
    && Math.abs(zf[2].w - zf[3].w / amt) < 0.005, JSON.stringify(zf));
  await saved();
  p = await project();
  check('the zoom is saved with its amount and its focus', p.plan.segments[1].zoom_amount === amt && p.plan.segments[1].zoom_x === zf[0] && p.plan.segments[1].zoom_y === zf[1]);
  await shot('04a-zoom');
  // the slider still has the focus: undo works from there (twice: the frame, then the amount)
  await page.focus('#zoomamt');
  await page.keyboard.press('Control+KeyZ');
  await page.keyboard.press('Control+KeyZ');
  const zback = await page.evaluate(() => { const s = S.plan.segments[1]; return [s.zoom, s.zoom_amount, s.zoom_x, s.zoom_y]; });
  check('two undos bring back the gentle zoom on the middle', JSON.stringify(zback) === JSON.stringify(['punch', 1.15, 0.5, 0.5]), JSON.stringify(zback));
  await page.locator('.trb').first().click();
  check('the mark between two pieces opens the transitions tool', (await page.locator('.rail button.on[data-tool="trans"]').count()) === 1);
  await page.click('.tr-tile[data-tr="fade"]');
  await saved();
  p = await project();
  check('look, zoom and transition are saved', p.plan.segments[0].transition === 'fade' && p.plan.segments[1].look === 'vivid' && p.plan.segments[1].zoom === 'punch');
  // nothing was rendered, and the viewer already shows it: half way through the fade both pieces are on screen
  const mid = await page.evaluate(() => { const tl = RC.timeline(S.plan); return tl[1].start + RC.transAt(S.plan, 0) / 2; });
  await seek(mid);
  lv = await live();
  check('the new transition is on screen at once', lv.layout.a === 0 && lv.layout.b === 1 && Math.abs(lv.layout.p - 0.5) < 0.05, JSON.stringify(lv.layout));
  const mixed = await liveColours();
  await seek(mid - 0.6);
  const onlyA = await liveColours();
  await seek(mid + 0.6);
  const onlyB = await liveColours();
  const half = onlyA.map((c, i) => c.map((v, k) => (v + onlyB[i][k]) / 2));
  check('half way through a fade the picture is half of each piece', apart(mixed, half) < 12 && apart(mixed, onlyA) > 20 && apart(mixed, onlyB) > 20,
    `${apart(mixed, half).toFixed(1)} from the mix, ${apart(mixed, onlyA).toFixed(1)} and ${apart(mixed, onlyB).toFixed(1)} from the pieces`);
  await view('file');
  check('badge appears once the edit differs from the preview', (await page.locator('#stale:visible').count()) === 1);
  await view('live');
  await shot('04-look-transition');

  // speed buttons are in order
  await page.locator('.tclip').nth(0).click();
  const speeds = await page.locator('[data-f="speed"] .segc button').allInnerTexts();
  check('speed buttons in ascending order', speeds.join(' ') === '0.5× 0.75× 1× 1.25× 1.5× 2×', speeds.join(' '));

  // ---------------------------------------------------------------- trim: texts follow their shots
  const before = (await project()).plan;
  const c0 = await page.locator('.tclip').nth(0).boundingBox();
  await page.mouse.move(c0.x + c0.width - 3, c0.y + c0.height / 2);
  await page.mouse.down(); await page.mouse.move(c0.x + c0.width - 43, c0.y + c0.height / 2, { steps: 6 });
  await page.waitForTimeout(500);
  const drag = await page.evaluate(() => ({ time: S.live.time, end: S.plan.segments[0].end, el: S.live.debug().elements.find((e) => e.key === 'c1#0').t }));
  await page.mouse.up();
  check('while an edge is dragged, the viewer shows the frame it is on', drag.end < before.segments[0].end - 0.2 && Math.abs(drag.el - drag.end) < 0.12, JSON.stringify(drag));
  await saved();
  const after = (await project()).plan;
  const cut = (before.segments[0].end - before.segments[0].start) - (after.segments[0].end - after.segments[0].start);
  const moved = before.overlays[1].start - after.overlays[1].start;
  check('trimming shot 1 made it shorter', cut > 0.2, `by ${cut.toFixed(2)}s`);
  check('the later text moved with its shot', Math.abs(moved - cut) < 0.06, `text moved ${moved.toFixed(2)}s`);
  check('the opening text stayed at the start', Math.abs(after.overlays[0].start - before.overlays[0].start) < 0.02);

  // ---------------------------------------------------------------- split / undo / redo / reorder
  const c2 = await page.locator('.tclip').nth(2).boundingBox();
  const ruler = await page.locator('.ruler').boundingBox();
  await page.mouse.click(c2.x + c2.width / 2, ruler.y + 8);
  await page.keyboard.press('KeyS');
  check('split adds a shot', (await clips()) === N + 1);
  await page.keyboard.press('Control+KeyZ');
  check('undo', (await clips()) === N);
  await page.keyboard.press('Control+Shift+KeyZ');
  check('redo', (await clips()) === N + 1);
  const last = await page.locator('.tclip').last().boundingBox();
  const first = await page.locator('.tclip').first().boundingBox();
  await page.mouse.move(last.x + last.width / 2, last.y + 20);
  await page.mouse.down(); await page.mouse.move(first.x + 5, first.y + 20, { steps: 8 }); await page.mouse.up();
  await page.waitForTimeout(200);
  check('dragging the last shot to the front selects it as shot 1', (await page.locator('.ihead h2').innerText()) === 'קטע 1');
  await page.keyboard.press('Control+KeyZ');

  // ---------------------------------------------------------------- overlays: drag, delete (no leftover highlight)
  const ov = await page.locator('.tov').first().boundingBox();
  await page.mouse.move(ov.x + ov.width / 2, ov.y + 8); await page.mouse.down();
  await page.mouse.move(ov.x + ov.width / 2 + 30, ov.y + 8, { steps: 4 }); await page.mouse.up();
  check('dragging a text opens it in the texts tool', (await page.locator('.rail button.on[data-tool="text"]').count()) === 1 && (await page.locator('.item.open textarea').count()) === 1);
  await page.keyboard.press('Delete');
  check('deleting a text leaves nothing selected', (await page.locator('.tov.sel').count()) === 0 && (await page.locator('.tov').count()) === 1);
  await page.keyboard.press('Control+KeyZ');
  await page.keyboard.press('Control+KeyZ');
  await page.keyboard.press('Escape');

  // ---------------------------------------------------------------- zoom slider keeps working through a drag
  const slider = page.locator('#zoomr');
  const sb = await slider.boundingBox();
  const z0 = +(await slider.inputValue());
  await page.mouse.move(sb.x + sb.width / 2, sb.y + sb.height / 2);
  await page.mouse.down();
  for (let k = 1; k <= 10; k++) await page.mouse.move(sb.x + sb.width / 2 + k * 4, sb.y + sb.height / 2);
  await page.mouse.up();
  const z1 = +(await slider.inputValue());
  check('zoom slider follows a 40px drag', Math.abs(z1 - z0) > 60, `${z0} -> ${z1}`);
  await page.click('#cmd-fit');

  // ---------------------------------------------------------------- several pieces at once: ⌘ / ⇧ + click, one action on all, settings copied
  await page.keyboard.press('Escape');
  const segsOf = () => page.evaluate(() => S.plan.segments.map((s) => ({ look: s.look, speed: s.speed, transition: s.transition, volume: s.volume, reframe: s.reframe, zoom: s.zoom, clip: s.clip_id, start: s.start, end: s.end })));
  const undoSteps = () => page.evaluate(() => S.hist.length);
  const plan0 = await page.evaluate(() => JSON.stringify(S.plan)), h0 = await undoSteps(), M = await clips();
  const selCount = () => page.locator('.tclip.sel').count();
  await tool('look');
  check('with nothing selected, the tool says how to pick several pieces', (await page.locator('.tbody .scope').innerText()).includes('⌘ או ⇧'));
  await page.locator('.tclip').nth(0).click();
  await page.locator('.tclip').nth(2).click({ modifiers: ['Control'] });
  check('⌘ + click adds a piece to the selection', (await selCount()) === 2 && (await page.locator('.srow.on').count()) === 2
    && (await page.locator('#grouptitle').innerText()) === '2 קטעים נבחרו', `${await selCount()} selected`);
  check('the "applies to" row counts the selected pieces', (await page.locator('.tbody .scope').innerText()).includes('2 הקטעים שנבחרו'));
  await page.locator('.tclip').nth(0).click();
  await page.locator('.tclip').nth(3).click({ modifiers: ['Shift'] });
  check('⇧ + click selects every piece up to it', (await selCount()) === 4, `${await selCount()} selected`);
  await page.locator('.srow[data-i="1"]').click({ modifiers: ['Control'] });
  const picked = await page.evaluate(() => selIdx());
  check('⌘ + click on a row of the story takes a piece out', JSON.stringify(picked) === '[0,2,3]', JSON.stringify(picked));
  const before3 = await segsOf();
  await page.click('.look[data-look="bw"]');
  let now = await segsOf();
  check('a look goes on every selected piece, in one step of ⌘Z', [0, 2, 3].every((k) => now[k].look === 'bw') && now[1].look === before3[1].look
    && now.slice(4).every((x, k) => x.look === before3[k + 4].look) && (await undoSteps()) === h0 + 1, JSON.stringify(now.map((x) => x.look)));
  await page.click('.group [data-f="speed"] button:has-text("1.5×")');
  now = await segsOf();
  check('the speed of all the selected pieces, from the story', [0, 2, 3].every((k) => now[k].speed === 1.5) && now[1].speed === before3[1].speed);
  await tool('trans');
  await page.click('.tr-tile[data-tr="fade"]');
  now = await segsOf();
  check('a transition after each selected piece', [0, 2, 3].every((k) => now[k].transition === 'fade') && now[1].transition === before3[1].transition
    && (await page.locator('.trb.sel').count()) === 3, JSON.stringify(now.map((x) => x.transition)));
  await tool('sound');
  await page.locator('[data-k="segvol"]').evaluate((el) => { el.value = '0.5'; el.dispatchEvent(new Event('change', { bubbles: true })); });
  now = await segsOf();
  check('the volume of the selected pieces', [0, 2, 3].every((k) => now[k].volume === 0.5) && now[1].volume === before3[1].volume);
  await page.click('.group [data-f="reframe"] button:has-text("שמאל")');
  now = await segsOf();
  check('the framing of the selected pieces', [0, 2, 3].every((k) => now[k].reframe === 'left'));
  await page.click('.group [data-f="reframe"] button:has-text("מעקב")');
  check('following an item needs an item marked first', (await toastText()).includes('קודם מסמנים') && (await segsOf()).every((x, k) => x.reframe === now[k].reframe));
  await page.locator('.tclip').nth(1).click({ modifiers: ['Control'] });   // the upright piece joins: framing is only for the wide ones
  check('the framing row says it is for the wide pieces', (await page.locator('.group [data-f="reframe"]').innerText()).includes('הרחבים'));
  await page.click('.group [data-f="reframe"] button:has-text("ימין")');
  now = await segsOf();
  check('framing changes the wide pieces and leaves the upright one alone', [0, 2, 3].every((k) => now[k].reframe === 'right') && now[1].reframe === before3[1].reframe);
  await seek((await startOf(2)) + 0.2);
  const win2 = (await live()).window;
  check('the live view shows the framing set on the selected pieces', win2 && Math.abs(win2.x + win2.w / 2 - 0.7) < 0.01, JSON.stringify(win2));   // 'right': centred at 70% of the width
  await page.keyboard.press('KeyD');
  check('duplicate works on one piece only', (await toastText()) === 'שכפול עובד על קטע אחד' && (await clips()) === M);
  const steps = await undoSteps();
  await page.keyboard.press('Delete');
  check('Delete removes all the selected pieces', (await clips()) === M - 4 && (await selCount()) === 0, `${M} -> ${await clips()}`);
  await page.keyboard.press('Control+KeyZ');
  check('one ⌘Z brings all of them back', (await clips()) === M && (await undoSteps()) === steps);
  // a piece of a selection dragged by its edge: the drag works on that piece alone
  await page.locator('.tclip').nth(0).click();
  await page.locator('.tclip').nth(2).click({ modifiers: ['Control'] });
  const e2 = await page.locator('.tclip').nth(2).boundingBox();
  await page.mouse.move(e2.x + e2.width - 3, e2.y + e2.height / 2);
  await page.mouse.down(); await page.mouse.move(e2.x + e2.width - 30, e2.y + e2.height / 2, { steps: 5 }); await page.mouse.up();
  await saved();
  check('dragging an edge of a selected piece selects only that piece', (await selCount()) === 1 && (await page.locator('.ihead h2').innerText()) === 'קטע 3');
  await page.keyboard.press('Control+KeyZ');
  // ⌘C on one piece, ⌘V on others
  await page.locator('.tclip').nth(1).click();
  await page.keyboard.press('Control+KeyC');
  check('⌘C copies the settings of the piece', (await toastText()).includes('ההגדרות של קטע 2 הועתקו'));
  await page.locator('.tclip').nth(M - 1).click();
  await page.locator('.tclip').nth(M - 2).click({ modifiers: ['Shift'] });
  const b4 = await segsOf();
  await page.keyboard.press('Control+KeyV');
  now = await segsOf();
  const src = now[1];
  check('⌘V puts them on the selected pieces', (await toastText()).includes('ההגדרות של קטע 2 הוחלו על 2 קטעים')
    && [M - 2, M - 1].every((k) => now[k].look === src.look && now[k].speed === src.speed && now[k].zoom === src.zoom), (await toastText()));
  check('what is not copied: in and out points, the framing of an upright picture, the transition after the last piece',
    [M - 2, M - 1].every((k) => now[k].start === b4[k].start && now[k].end === b4[k].end && now[k].reframe === b4[k].reframe) && now[M - 1].transition === b4[M - 1].transition);
  await page.keyboard.press('Control+KeyZ');
  check('one ⌘Z takes the pasted settings off', JSON.stringify(await segsOf()) === JSON.stringify(b4));
  // the settings of the piece the selection started from, on the rest
  await page.keyboard.press('Escape');
  await page.locator('.srow[data-i="0"]').click({ modifiers: ['Control'] });
  check('⌘ + click on one row keeps the story in view, with the row marked', (await page.locator('.srow.on').count()) === 1 && (await selCount()) === 1);
  await page.locator('.srow[data-i="2"]').click({ modifiers: ['Shift'] });
  const pf = page.locator('#pastefrom');
  check('the selection offers the settings of the piece it started from', (await pf.innerText()).includes('החלת ההגדרות של קטע 1 על השאר'));
  await pf.click();
  now = await segsOf();
  check('the settings of piece 1 go on pieces 2 and 3', [1, 2].every((k) => now[k].look === now[0].look && now[k].speed === now[0].speed)
    && now[1].reframe === before3[1].reframe && now[2].reframe === now[0].reframe, JSON.stringify(now.slice(0, 3)));
  await shot('04b-several-pieces');
  await page.keyboard.press('Escape');
  check('Esc clears the selection', (await selCount()) === 0 && (await page.locator('#grouptitle').count()) === 0);
  while ((await undoSteps()) > h0) await page.keyboard.press('Control+KeyZ');
  check('every change of the selection undoes back to the edit as it was', (await page.evaluate(() => JSON.stringify(S.plan))) === plan0);
  await saved();

  // ---------------------------------------------------------------- fix a word of the subtitles
  await page.locator('.tclip').nth(0).click();
  await tool('captions');
  const word = page.locator('.wedit .wd').nth(1);
  const orig = await word.inputValue();
  await word.fill('לכולכם');
  await word.press('Tab');
  await page.waitForSelector('.wedit .wd.changed');
  idx = await get(`/api/projects/${NAME}/index`);
  const w = idx.clips.c1.words.find((x) => x.word === 'לכולכם');
  check('the corrected word is stored, with the original kept', !!w && w.orig === orig, JSON.stringify(w));
  check('the corrected word shows in the subtitle track', (await page.locator('.ccw[title="לכולכם"]').count()) === 1);
  // a word the transcription missed: + after a word adds one; × takes it away again
  const first0 = (await get(`/api/projects/${NAME}/index`)).clips.c1.words[0];
  const box0 = page.locator('.wedit .wbox').nth(0);
  await box0.hover();
  await box0.locator('.wplus').click();
  await page.keyboard.type('חברים');
  await page.keyboard.press('Enter');
  // (the box it was typed in has the same look: wait for the list of words that came back with it)
  await page.waitForFunction(() => [...document.querySelectorAll('.wedit .wbox:not(.wnew) .wd.added')].some((e) => e.value === 'חברים'));
  idx = await get(`/api/projects/${NAME}/index`);
  const nw = idx.clips.c1.words[1];
  check('+ adds a word after the word, in the second half of its time', nw.word === 'חברים' && nw.added
    && Math.abs(nw.start - (first0.start + first0.end) / 2) < 0.01 && idx.clips.c1.words[0].end === nw.start, JSON.stringify(idx.clips.c1.words.slice(0, 3)));
  check('the added word shows in the subtitles', (await page.locator('.ccw[title="חברים"]').count()) === 1);
  await shot('05-captions-tab');
  const added = page.locator('.wedit .wbox', { has: page.locator('.wd.added') }).first();
  await added.hover();
  await added.locator('.wx').click();
  await page.waitForFunction(() => ![...document.querySelectorAll('.wedit .wd')].some((e) => e.value === 'חברים'));
  idx = await get(`/api/projects/${NAME}/index`);
  check('× on an added word takes it away, and the word before it has its time back', !idx.clips.c1.words.some((x) => x.word === 'חברים')
    && idx.clips.c1.words[0].end === first0.end && (await page.locator('.ccw[title="חברים"]').count()) === 0);
  // × on a word that was heard hides it from the subtitles; ↺ brings it back
  const box2 = page.locator('.wedit .wbox').nth(2);
  const w2 = await box2.locator('.wd').inputValue();
  const ccw2 = await page.locator(`.ccw[title="${w2}"]`).count();
  await box2.hover();
  await box2.locator('.wx').click();
  await page.waitForSelector('.wedit .wd.off');
  check('× hides a word that was heard from the subtitles', ccw2 >= 1 && (await page.locator(`.ccw[title="${w2}"]`).count()) === ccw2 - 1
    && (await box2.locator('.wx').innerText()) === '↺', `${w2}: ${ccw2}`);
  await box2.locator('.wx').click();
  await page.waitForFunction(() => !document.querySelector('.wedit .wd.off'));
  check('and ↺ brings it back', (await page.locator(`.ccw[title="${w2}"]`).count()) === ccw2);
  await page.locator('.wedit .wd').nth(1).click();   // the focus in a word field, as below expects

  // ---------------------------------------------------------------- subtitle style + brand kit
  await page.keyboard.press('Escape');  // leaves the word field
  await page.keyboard.press('Escape');  // deselects the piece
  await page.click('.capstyle .sugg button:has-text("מילה-מילה")');
  await page.waitForTimeout(600);
  p = await project();
  check('caption preset is saved on the project', p.style.max_words === 1 && p.style.position === 'center' && p.style.size === 112, JSON.stringify(p.style));
  await page.click('#savebrand');
  await page.waitForTimeout(400);
  check('brand kit saved in the profile', ((await get('/api/profile')).brand || {}).size === 112);
  await page.click('.capstyle .sugg button:has-text("קלאסי")');
  await page.waitForTimeout(600);
  const key0 = (await project()).render_key;
  await page.click('.capstyle .switch:has-text("סימני פיסוק")');
  await page.waitForTimeout(600);
  p = await project();
  check('punctuation in the subtitles can be switched on', p.style.punct === true && p.render_key !== key0, JSON.stringify(p.style));
  await page.click('.capstyle .switch:has-text("סימני פיסוק")');
  await page.locator('[data-k="caplead"]').evaluate((el) => { el.value = '0.12'; el.dispatchEvent(new Event('change', { bubbles: true })); });
  await page.waitForTimeout(600);
  p = await project();
  check('the timing of the highlighted word is adjustable', p.style.punct === false && Math.abs(p.style.lead - 0.12) < 1e-6, JSON.stringify(p.style));
  await page.locator('[data-k="caplead"]').evaluate((el) => { el.value = '0.06'; el.dispatchEvent(new Event('change', { bubbles: true })); });
  await page.waitForTimeout(600);
  await shot('06-caption-style');

  // ---------------------------------------------------------------- music: waveform, beats, cut on the beat
  await tool('sound');
  await page.setInputFiles('#musicfile', `${MEDIA}/music.wav`);
  await page.waitForSelector('.mwave', { timeout: 20000 });
  await page.waitForSelector('.mus:has-text("BPM")', { timeout: 20000 });
  check('tempo of the click track was found', (await page.locator('.mus').innerText()).includes('120 BPM'), await page.locator('.mus').innerText());
  check('pieces with sound show a waveform in the sound lane', (await page.locator('.awave').count()) > 0);
  await page.click('#beatsnap');
  log('beat snap:', await toastText());
  await saved();
  const beat = await page.evaluate(() => {
    const tl = RC.timeline(S.plan), beats = RC.loopBeats(S.music, RC.totalDur(S.plan));
    const cuts = tl.slice(1).map((x, i) => x.start + RC.transAt(S.plan, i) / 2);
    return { cuts: cuts.length, on: cuts.filter((c) => Math.abs(RC.nearest(beats, c) - c) < 0.03).length };
  });
  check('cuts sit on beats of the music', beat.on >= 2, `${beat.on} of ${beat.cuts} cuts`);
  p = await project();
  // the music in the live view: in step with the reel, at its level, lower while the piece speaks
  await page.waitForFunction(() => S.liveSrc && S.liveSrc.music, null, { timeout: 30000 });
  const voiced = p.plan.segments.findIndex((x) => x.keep_audio);
  await seek((await startOf(voiced)) + 0.1);
  const from = (await live()).time;
  await page.keyboard.press('Space');
  await page.waitForFunction((t) => S.live.time > t + 1.0, from, { timeout: 15000 });
  lv = await live();
  check('the music plays in step with the reel', !!lv.music && !lv.music.paused && Math.abs(lv.music.t - lv.time) < 0.08, JSON.stringify([lv.time, lv.music]));
  check('and is lowered while the piece speaks', lv.music.duck < 0.8 && Math.abs(lv.music.level - p.music_volume * lv.music.duck) < 0.03, JSON.stringify(lv.music));
  await page.keyboard.press('Space');
  // a busy computer shows the picture slowly (here: a frame every 45 ms): the music starts all the same, in step
  await page.evaluate(() => {
    window.rafWas = [window.requestAnimationFrame, window.cancelAnimationFrame];
    window.requestAnimationFrame = (f) => setTimeout(() => f(performance.now()), 45);
    window.cancelAnimationFrame = (id) => clearTimeout(id);
  });
  await seek((await startOf(voiced)) + 0.1);
  const slowFrom = (await live()).time;
  await page.keyboard.press('Space');
  await page.waitForFunction((t) => S.live.time > t + 1.2, slowFrom, { timeout: 15000 });
  lv = await live();
  check('the music starts, and in step, when the picture is slow too', !!lv.music && !lv.music.paused && Math.abs(lv.music.t - lv.time) < 0.1, JSON.stringify([lv.time, lv.music]));
  await page.keyboard.press('Space');
  await page.evaluate(() => { [window.requestAnimationFrame, window.cancelAnimationFrame] = window.rafWas; });
  await shot('07-music-beats');

  // ---------------------------------------------------------------- sound on the timeline: level lines and mute buttons
  const ai = p.plan.segments.findIndex((x) => x.keep_audio);
  const ab = await page.locator(`.aclip[data-i="${ai}"]`).boundingBox();
  await page.mouse.move(ab.x + ab.width / 2, ab.y + ab.height / 2);
  await page.mouse.down(); await page.mouse.move(ab.x + ab.width / 2, ab.y + ab.height / 2 + 8, { steps: 4 }); await page.mouse.up();
  await saved();
  p = await project();
  check('dragging the level line down lowers the piece', p.plan.segments[ai].volume < 0.8 && p.plan.segments[ai].volume > 0.2, `volume ${p.plan.segments[ai].volume}`);
  check('the lane shows the new level', (await page.locator(`.aclip[data-i="${ai}"] .pct`).innerText()) === `${Math.round(p.plan.segments[ai].volume * 100)}%`);
  // heard at once: the piece plays at its new level, and not at all once it is muted
  const heard = async () => {
    await seek((await startOf(ai)) + 0.1);
    const t0 = (await live()).time;
    await page.keyboard.press('Space');
    await page.waitForFunction((t) => S.live.time > t + 0.5, t0, { timeout: 15000 });
    const d = await live();
    await page.keyboard.press('Space');
    const el = d.elements.find((e) => !e.paused && e.key.startsWith(p.plan.segments[ai].clip_id + '#'));
    return el ? el.level : null;
  };
  let level = await heard();
  check('the live view plays the piece at its new level', Math.abs(level - p.plan.segments[ai].volume) < 0.02, `gain ${level}`);
  await page.locator(`.aclip[data-i="${ai}"] .spk`).click();
  await saved();
  p = await project();
  check('the speaker button mutes the piece', p.plan.segments[ai].keep_audio === false && (await page.locator(`.aclip.off[data-i="${ai}"]`).count()) === 1);
  level = await heard();
  check('and the live view plays it without its sound', level === 0, `gain ${level}`);
  await page.keyboard.press('Control+KeyZ');
  await page.keyboard.press('Control+KeyZ');
  await saved();
  p = await project();
  check('two undos bring the sound back as it was', p.plan.segments[ai].keep_audio === true && p.plan.segments[ai].volume === 1);

  // ---------------------------------------------------------------- level points: the sound goes down and up inside one piece
  const seg0 = p.plan.segments[ai];
  const aclip = () => page.locator(`.aclip[data-i="${ai}"]`).boundingBox();
  const dotAt = async (k) => { const b = await page.locator(`.aclip[data-i="${ai}"] .lpt[data-k="${k}"]`).boundingBox(); return [b.x + b.width / 2, b.y + b.height / 2]; };
  const levels = async () => (await project()).plan.segments[ai].levels;
  let bx = await aclip();
  await page.mouse.dblclick(bx.x + bx.width * 0.5, bx.y + bx.height * 0.5);
  await saved();
  let pts = await levels();
  check('a double click on the level line puts a point there, and one on each edge of the piece',
    pts.length === 3 && Math.abs(pts[0].t - seg0.start) < 0.011 && Math.abs(pts[2].t - seg0.end) < 0.011
    && Math.abs(pts[1].t - (seg0.start + seg0.end) / 2) < 0.1 && pts.every((q) => q.v === 1), JSON.stringify(pts));
  let [dx, dy] = await dotAt(1);
  await page.mouse.move(dx, dy);
  await page.mouse.down(); await page.mouse.move(dx, dy + 14, { steps: 5 });
  const tip = await page.locator('.lptip').innerText();
  check('while it is dragged, the point shows its level and its moment', /^\d+% · \d\d:\d\d\.\d$/.test(tip), tip);
  await page.mouse.up();
  await saved();
  pts = await levels();
  check('dragging the point down makes a dip', pts.length === 3 && pts[1].v < 0.75 && pts[1].v > 0.1 && pts[0].v === 1 && pts[2].v === 1, JSON.stringify(pts));
  check('the lane shows the range of levels', (await page.locator(`.aclip[data-i="${ai}"] .pct`).innerText()) === `${Math.round(pts[1].v * 100)}–100%`,
    await page.locator(`.aclip[data-i="${ai}"] .pct`).innerText());
  // heard at once: around the point the piece plays at the level of the line
  const reelT = (t) => page.evaluate(({ i, t }) => { const x = S.plan.segments[i]; return RC.timeline(S.plan)[i].start + (t - x.start) / (x.speed || 1); }, { i: ai, t });
  const dipAt = await reelT(pts[1].t);
  await seek(dipAt - 0.3);
  await page.keyboard.press('Space');
  await page.waitForFunction((t) => S.live.time > t, dipAt - 0.05, { timeout: 15000 });
  const got = await page.evaluate((i) => {
    const d = S.live.debug(), x = S.plan.segments[i], el = d.elements.find((e) => !e.paused && e.key.startsWith(x.clip_id + '#'));
    return el ? [el.level, RC.levelAt(x, el.t)] : null;
  }, ai);
  await page.keyboard.press('Space');
  check('the live view follows the line', !!got && Math.abs(got[0] - got[1]) < 0.06 && got[0] < 0.9, JSON.stringify(got));
  await shot('07a-level-points');
  // a cut through the dip: both halves keep the line, with a point on the new edge of each
  await page.evaluate((t) => setPlayhead(t), dipAt);
  await page.keyboard.press('KeyS');
  await saved();
  p = await project();
  const [half1, half2] = [p.plan.segments[ai].levels, p.plan.segments[ai + 1].levels];
  check('a cut keeps the line on both sides', half1.length === 2 && half2.length === 2 && Math.abs(half1[1].v - pts[1].v) < 0.03 && Math.abs(half2[0].v - pts[1].v) < 0.03
    && half1[0].v === 1 && half2[1].v === 1, JSON.stringify([half1, half2]));
  await page.keyboard.press('Control+KeyZ');
  await saved();
  // a double click on a point removes it; with no slope left the piece is back to one level
  [dx, dy] = await dotAt(1);
  await page.mouse.dblclick(dx, dy);
  await saved();
  p = await project();
  check('a double click on a point removes it', p.plan.segments[ai].levels.length === 0 && p.plan.segments[ai].volume === 1, JSON.stringify(p.plan.segments[ai].levels));
  // the ready-made slopes of the sound tool
  await page.click('#fade-in');
  await page.click('#fade-out');
  await saved();
  pts = await levels();
  check('the fade buttons start the piece from silence and end it in silence', pts.length === 4 && pts[0].v === 0 && pts[3].v === 0 && pts[1].v === 1 && pts[2].v === 1
    && Math.abs(pts[0].t - seg0.start) < 0.011 && Math.abs(pts[3].t - seg0.end) < 0.011 && pts[1].t - pts[0].t > 0.2 && pts[3].t - pts[2].t > 0.2, JSON.stringify(pts));
  await page.click('#pts-clear');
  await saved();
  p = await project();
  check('removing the points brings back one level', p.plan.segments[ai].levels.length === 0 && p.plan.segments[ai].volume === 1);
  const mb = await page.locator('.mus').boundingBox(), keyM = p.render_key;
  await page.mouse.move(mb.x + 200, mb.y + mb.height / 2);
  await page.mouse.down(); await page.mouse.move(mb.x + 200, mb.y + mb.height / 2 - 6, { steps: 3 }); await page.mouse.up();
  await page.waitForTimeout(500);
  p = await project();
  check('dragging the music line up makes the music louder', p.music_volume > 0.5 && p.music_volume < 0.75 && p.render_key !== keyM, `music ${p.music_volume}`);
  check('the sound tool shows the same level', (await page.locator('[data-k="musvol"]').inputValue()) === String(p.music_volume), await page.locator('[data-k="musvol"]').inputValue());
  await page.click('#tog-music');
  await page.waitForTimeout(400);
  check('the music lane has its own mute', (await project()).use_music === false && (await page.locator('.mus.off').count()) === 1);
  await page.keyboard.press('Space');
  await page.waitForTimeout(700);
  lv = await live();
  check('muted music is not heard in the live view', lv.playing && (!lv.music || lv.music.paused || lv.music.level === 0), JSON.stringify(lv.music));
  await page.keyboard.press('Space');
  await page.click('#tog-music');
  await page.waitForTimeout(400);
  // the song under the reel: which part of it, and how loud along the way
  {
    const music = () => page.evaluate(() => ({ from: S.plan.music_start, pts: S.plan.music_levels, total: RC.totalDur(S.plan), pps: S.pps, len: S.music.duration, vol: S.project.music_volume }));
    const drag = async (sel, mx, my, fx = 0.5, fy = 0.75) => {
      const b = await page.locator(sel).boundingBox(), x = b.x + fx * b.width, y = b.y + fy * b.height;
      await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + mx, y + my, { steps: 6 }); await page.mouse.up();
      await page.waitForTimeout(300);
    };
    let m = await music();
    const keyS = (await project()).render_key, beat0 = await page.evaluate(() => beatsNow()[0]);
    check('the song starts from its beginning, at one level, until the creator says otherwise', m.from === 0 && m.pts.length === 0 && (await page.locator('.mpt').count()) === 0);
    await drag('.mus', -60, 2);
    m = await music();
    const beat1 = await page.evaluate(() => beatsNow()[0]);
    check('dragging the music lane sideways moves the song under the reel', Math.abs(m.from - 60 / m.pps) < 0.02 && m.vol === (await project()).music_volume, `${m.from} (60px at ${m.pps.toFixed(1)}px a second)`);
    const off = Math.abs(((beat0 - m.from - beat1) % 0.5 + 0.5) % 0.5);   // the click track has a beat every half second
    check('the beats move with the song', Math.min(off, 0.5 - off) < 0.011, JSON.stringify([beat0, beat1]));
    check('the sound tool shows where the song starts', Math.abs(parseFloat(await page.locator('[data-k="musfrom"]').inputValue()) - m.from) < 0.06);
    await saved();
    check('and the video is to be made again', (await project()).render_key !== keyS && (await project()).plan.music_start === m.from);
    const mbox = await page.locator('.mus').boundingBox();
    await page.mouse.dblclick(mbox.x + 0.4 * mbox.width, mbox.y + 0.75 * mbox.height);
    await page.waitForTimeout(400);
    m = await music();
    check('a double click on the music lane puts a level point there, with one on each end of the reel',
      m.pts.length === 3 && m.pts[0].t === 0 && Math.abs(m.pts[2].t - m.total) < 0.011 && Math.abs(m.pts[1].t - 0.4 * mbox.width / m.pps) < 0.05 && m.pts.every((q) => q.v === 1) && (await page.locator('.mpt').count()) === 3, JSON.stringify(m.pts));
    await drag('.mpt >> nth=1', 0, 6, 0.5, 0.5);
    m = await music();
    const dip = m.pts[1];
    check('dragging the point down makes the music quieter from there', dip.v < 0.9 && dip.v > 0 && m.pts[0].v === 1 && m.pts[2].v === 1, JSON.stringify(m.pts));
    check('the sound tool counts the points', (await page.locator('#mptsrow').innerText()).includes('3 נקודות עוצמה'));
    // the live view plays that part of the song, as loud as the line says
    await seek(Math.max(0.3, dip.t - 0.6));
    await page.keyboard.press('Space');
    await page.waitForTimeout(900);
    const heard = await page.evaluate(() => { const d = S.live.debug(); return { time: d.time, music: d.music, want: RC.musicAt(S.plan, d.time, S.music.duration), line: RC.musicLevelAt(S.plan, d.time), vol: S.project.music_volume }; });
    await page.keyboard.press('Space');
    check('the live view plays the song from the chosen second', !!heard.music && !heard.music.paused && Math.abs(heard.music.t - heard.want) < 0.08 && m.from > 0.2 && Math.abs(heard.want - heard.time - m.from) < 0.011, JSON.stringify(heard));
    check('and as loud as its level line says', heard.line < 0.99 && Math.abs(heard.music.level - heard.vol * heard.line * heard.music.duck) < 0.03, JSON.stringify(heard));
    // the points belong to the picture under them
    await page.evaluate(() => edit((pl) => { pl.segments[0].start = RC.r2(pl.segments[0].start + 0.2); }));
    const after = await music();
    check('when a piece before a point is trimmed, the point moves with its picture', Math.abs(after.pts[1].t - (dip.t - 0.2)) < 0.011 && after.pts[0].t === 0 && Math.abs(after.pts[2].t - after.total) < 0.011 && after.from === m.from, JSON.stringify(after.pts));
    await page.keyboard.press('Control+KeyZ');
    await page.locator('.mpt >> nth=1').dblclick();
    await page.waitForTimeout(400);
    check('a double click on a point removes it; with every point at 100% the plain line is back', (await music()).pts.length === 0 && (await page.locator('.mpt').count()) === 0 && (await page.locator('.mus .lvl').count()) === 1);
    await page.keyboard.press('Control+KeyZ');
    await page.click('#mpts-clear');
    await page.waitForTimeout(300);
    check('"remove the points" does the same in one click', (await music()).pts.length === 0);
    await page.fill('[data-k="musfrom"]', '0');
    await page.keyboard.press('Tab');
    await page.waitForTimeout(300);
    check('typing 0 puts the song back on its beginning', (await music()).from === 0);
    await saved();
    check('and the edit is what it was', (await project()).render_key === keyS);
  }
  await page.click('#tog-cc');
  await saved();
  check('the subtitles lane has its own on/off', (await project()).plan.captions === false && (await page.locator('.ccw').count()) === 0);
  await page.click('#tog-cc');
  await saved();
  await shot('07b-sound-lanes');

  // ---------------------------------------------------------------- item tracking: mark the red square, the crop follows it
  const hIdx = p.plan.segments.findIndex((s) => s.clip_id === 'c1');
  await page.locator('.tclip').nth(hIdx).click();
  await page.evaluate(() => { const v = document.querySelector('.src video'); v.pause(); v.currentTime = 0; });
  await page.waitForTimeout(300);
  await page.click('#marktarget');
  const lay = await page.locator('.marklayer').boundingBox();
  // at second 0 the square is at x 100-190, y 300-390 of the 1280x720 frame
  await page.mouse.move(lay.x + lay.width * 95 / 1280, lay.y + lay.height * 295 / 720);
  await page.mouse.down();
  await page.mouse.move(lay.x + lay.width * 195 / 1280, lay.y + lay.height * 395 / 720, { steps: 5 });
  await page.mouse.up();
  await page.waitForSelector('text=עוקב אחרי הפריט', { timeout: 30000 });
  await saved();
  p = await project();
  const seg = p.plan.segments[hIdx];
  const tr = await get(`/api/projects/${NAME}/track/c1?start=${seg.start}&end=${seg.end}`);
  const trueX = (tm) => (100 + 900 * (0.5 - 0.5 * Math.cos(tm * 0.9)) + 45) / 1280;
  const worst = Math.max(...tr.points.map(([tm, x]) => Math.abs(x - trueX(tm))));
  check('the shot is set to follow the marked item', seg.reframe === 'track' && !!p.targets.c1, JSON.stringify(p.targets));
  check('the tracker follows the moving square', tr.found > 0.9 && worst < 0.06, `found ${Math.round(tr.found * 100)}%, worst error ${(worst * 100).toFixed(1)}% of the width`);
  // the live view frames the piece the way the render will: the window is where the square is
  await page.waitForFunction(() => S.live.debug().framing.some(([key, n]) => key.includes('|track|') && n > 1), null, { timeout: 30000 });
  let off = 0;
  const reelAt = (src) => page.evaluate(({ i, src }) => RC.timeline(S.plan)[i].start + (src - S.plan.segments[i].start) / (S.plan.segments[i].speed || 1), { i: hIdx, src });
  for (const f of [0.4, 0.6, 0.8]) {
    const at = seg.start + (seg.end - seg.start) * f;
    await seek(await reelAt(at));
    const win = (await live()).window;
    const want = Math.min(Math.max(trueX(at), win.w / 2), 1 - win.w / 2);
    off = Math.max(off, Math.abs(win.x + win.w / 2 - want));
  }
  check('the window of the live view follows the item too', off < 0.06, `worst ${(off * 100).toFixed(1)}% of the width`);
  // a zoom on a piece that follows an item closes in on the item itself, across the picture and down it
  await page.evaluate((i) => edit((p) => Object.assign(p.segments[i], { zoom: 'punch', zoom_amount: 2 })), hIdx);
  await page.waitForFunction(() => S.live.debug().framing.some(([key, n, f]) => key.includes('|track|') && f > 1), null, { timeout: 30000 });
  let zoff = 0;
  for (const f of [0.4, 0.6, 0.8]) {
    const at = seg.start + (seg.end - seg.start) * f;
    await seek(await reelAt(at));
    const sh = (await live()).shown;
    zoff = Math.max(zoff, Math.abs(sh.x + sh.w / 2 - trueX(at)), Math.abs(sh.y + sh.h / 2 - 345 / 720));
  }
  check('a zoom on that piece stays on the item', zoff < 0.05, `worst ${(zoff * 100).toFixed(1)}% of the picture`);
  check('its zoom frame is not dragged by hand: it follows the item', (await page.locator('#zoombox.auto').count()) === 1
    && (await page.locator('#tracknote').innerText()).includes('המסגור והזום עוקבים'), await page.locator('#tracknote').innerText());
  await saved();
  await shot('08-tracking');

  // ---------------------------------------------------------------- preview; what is typed in the chat survives the job
  await tool('chat');
  await view('file');
  await page.click('#stale button');   // the file is older than the edit: one click makes it again
  await page.fill('.composer textarea', 'טקסט שהתחלתי לכתוב');
  await page.keyboard.press('Enter');
  check('Enter during a job explains instead of doing nothing', (await toastText()).includes('עדיין בעבודה'), await toastText());
  await idle();
  await page.waitForTimeout(1200);
  check('the draft is still in the box after the job', (await page.locator('.composer textarea').inputValue()) === 'טקסט שהתחלתי לכתוב');
  check('fresh preview: no badge, and the viewer shows the file', (await page.locator('#stale:visible').count()) === 0 && (await page.locator('#player').count()) === 1);
  await page.fill('.composer textarea', '');
  await shot('09-preview');
  // the live view against the file that was just made, on the piece that follows the item
  const fresh = (await project()).outputs.preview;
  const trackAt = await reelAt(seg.start + (seg.end - seg.start) * 0.6);
  const trackFile = await fileColours(`${fresh.url}?v=${fresh.mtime}`, trackAt);
  await page.locator('.ruler').click({ position: { x: 14, y: 8 } });   // anything done on the timeline brings the live view back
  check('a click on the timeline goes back to the live view', (await page.evaluate(() => S.view)) === 'live' && (await page.locator('#player').count()) === 0);
  await seek(trackAt);
  const trackLive = await liveColours();
  check('the live picture matches the file on a piece that follows an item, zoomed in on it', apart(trackLive, trackFile) < 8, `${apart(trackLive, trackFile).toFixed(1)} levels apart`);

  // ---------------------------------------------------------------- chat: question, change, undo of Claude's change
  await page.fill('.composer textarea', 'מה אפשר לשפר?');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.msg.ai:has-text("רוצה שאעשה")', { timeout: 60000 });
  check('a question changes nothing', (await page.locator('.msg.ai').last().locator('.chip').innerText()) === 'ללא שינוי');
  check('a long answer is folded in the chat', (await page.locator('.msg.ai').last().locator('.fold').count()) === 1);
  await page.locator('.msg.ai').last().locator('.more').click();
  check('and opens on request', (await page.locator('.msg.ai').last().locator('.fold').count()) === 0);
  const nBefore = await clips();
  await page.fill('.composer textarea', 'תקצר את הפתיחה');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.msg.ai:has-text("קיצרתי את הפתיחה בחצי שנייה")', { timeout: 60000 });
  await page.waitForTimeout(400);
  check('a change comes back as a new version', /^v\d{3}$/.test(await page.locator('.msg.ai').last().locator('.chip').innerText()) && (await clips()) === 3, `clips ${nBefore} -> ${await clips()}`);
  await page.keyboard.press('Control+KeyZ');
  check('Ctrl+Z goes back to the edit before Claude', (await clips()) === nBefore);
  await page.keyboard.press('Control+Shift+KeyZ');
  await saved();

  // ---------------------------------------------------------------- three openings
  await page.click('#askhooks');
  await page.waitForSelector('.hook', { timeout: 60000 });
  check('three openings are offered', (await page.locator('.hook').count()) === 3);
  await shot('10-hooks');
  await page.locator('.hook').nth(1).locator('button:has-text("בחירה")').click();
  await page.waitForSelector('.hook.on');
  p = await project();
  check('the chosen opening replaced the first shot', p.plan.segments[0].clip_id === 'c2' && p.plan.segments[0].role === 'hook' && p.hooks.applied === 1,
    JSON.stringify(p.plan.segments.map((s) => s.clip_id + ':' + s.role)));
  check('the old opening text went with the old opening', !p.plan.overlays.some((o) => o.style === 'hook'));

  // ---------------------------------------------------------------- review on request
  await page.click('#askreview');
  await page.waitForSelector('.msg.ai:has-text("אין מה לתקן")', { timeout: 240000 });
  await idle();
  const chips = await page.locator('.msg.ai').last().locator('.chip').allInnerTexts();
  check('review without changes says so', chips.join(',') === 'בדיקה,ללא שינוי', chips.join(','));
  const box = await page.locator('.composer textarea').boundingBox();
  check('after a long conversation the box to write in is still on screen', !!box && box.y + box.height <= page.viewportSize().height,
    JSON.stringify(box));

  // ---------------------------------------------------------------- versions: restoring keeps unsaved manual work as a version
  await page.locator('.tclip').nth(1).click();
  await tool('look');
  await page.click('.look[data-look="cool"]');
  await saved();
  const vBefore = (await project()).versions.length;
  await tool('project');
  // v003: the edit after the clicks on the decisions page and the creator's polish (the opening runs to 3.2s)
  await page.locator('.ver', { hasText: 'v003' }).locator('button:has-text("שחזור")').click();
  await page.waitForSelector('text=שוחזרה');
  await page.waitForTimeout(500);
  p = await project();
  check('restore stored the manual edit first, then the restored version', p.versions.length === vBefore + 2 && p.versions[vBefore].label === 'עריכה ידנית',
    JSON.stringify(p.versions.slice(-2).map((v) => v.label)));
  await shot('11-versions');

  // ---------------------------------------------------------------- a wide piece shown whole, over its own blurred picture
  await page.keyboard.press('Escape');
  const wIdx = await page.evaluate(() => S.plan.segments.findIndex((s, i) => s.clip_id === 'c1' && i < S.plan.segments.length - 1));
  const wSeg = () => page.evaluate((i) => S.plan.segments[i], wIdx);
  const w0 = await wSeg(), planW = await page.evaluate(() => JSON.stringify(S.plan));
  await page.locator('.tclip').nth(wIdx).click();
  await tool('look');
  await page.click('.look[data-look="none"]');                    // the drawing without WebGL has no looks
  await page.click('.tbody .segc button:has-text("קירוב")');       // a zoom, for the whole picture to take off
  check('the framing offers the whole picture', (await page.locator('.piece [data-f="reframe"] button:has-text("כל התמונה")').count()) === 1);
  await page.click('.piece [data-f="reframe"] button:has-text("כל התמונה")');
  let ws = await wSeg();
  check('choosing the whole picture takes the zoom off, and says so', ws.reframe === 'fit' && ws.zoom === 'none' && (await toastText()).includes('הזום הוסר'), JSON.stringify([ws.reframe, ws.zoom]));
  await page.keyboard.press('Control+KeyZ');
  ws = await wSeg();
  check('one ⌘Z brings back the framing and the zoom', ws.reframe === w0.reframe && ws.zoom === 'punch', JSON.stringify([ws.reframe, ws.zoom]));
  await page.keyboard.press('Control+Shift+KeyZ');
  await saved();
  check('a piece shown whole has no 9:16 window on its picture, and no item to follow', (await page.locator('.cropbox').count()) === 0
    && (await page.locator('#marktarget').count()) === 0 && (await page.locator('#wholenote').count()) === 1);
  check('the zoom tool says why there is no zoom, instead of its controls', (await page.locator('#nozoom').count()) === 1
    && (await page.locator('.tbody .segc button:has-text("קירוב")').count()) === 0 && (await page.locator('#zoomamt').count()) === 0);
  await tool('trans');
  await page.click('.tr-tile[data-tr="fade"]');                     // and a transition out of it
  await saved();
  const wt = await page.evaluate((i) => { const tl = RC.timeline(S.plan); return { start: tl[i].start, dur: tl[i].dur, next: tl[i + 1].start, td: RC.transAt(S.plan, i) }; }, wIdx);
  const wAlone = (await startOf(wIdx)) + Math.min(0.3, (wt.next - (await startOf(wIdx))) / 2), wMix = wt.next + wt.td / 2;
  await seek(wAlone);
  lv = await live();
  check('the live view shows the whole picture in a band across the middle', !!lv.whole && Math.abs(lv.whole.y - 656 / 1920) < 1e-9 && Math.abs(lv.whole.h - 608 / 1920) < 1e-9, JSON.stringify(lv.whole));
  await shot('11b-whole-picture');
  // the band and the background against the rendered file (rows away from the edges of the band)
  const FIT_GRID = GRID.filter(([, y]) => y !== 0.34), BAND = FIT_GRID.filter(([, y]) => y > 0.35 && y < 0.65), BACK = FIT_GRID.filter(([, y]) => y < 0.33 || y > 0.67);
  const fitLive = await liveColours(FIT_GRID), backLive = await liveColours(BACK);
  await seek(wMix);
  const mixLive = await liveColours(FIT_GRID);
  await tool('chat');
  await view('file');
  await page.click('#stale button');
  await idle();
  const fp = (await project()).outputs.preview, fitUrl = `${fp.url}?v=${fp.mtime}`;
  const fitFile = await fileColours(fitUrl, wAlone, FIT_GRID), backFile = await fileColours(fitUrl, wAlone, BACK), bandFile = await fileColours(fitUrl, wAlone, BAND);
  const mixFile = await fileColours(fitUrl, wMix, FIT_GRID);
  const lum = (px) => px.reduce((a, c) => a + c[0] + c[1] + c[2], 0) / (px.length * 3);
  check('the live picture of a piece shown whole is the picture of the file', apart(fitLive, fitFile) < 6, `${apart(fitLive, fitFile).toFixed(1)} levels apart`);
  check('its background is the blurred picture, darker than the picture itself', apart(backLive, backFile) < 6 && lum(backFile) < lum(bandFile),
    `${apart(backLive, backFile).toFixed(1)} levels apart; ${lum(backFile).toFixed(0)} vs ${lum(bandFile).toFixed(0)}`);
  check('also half way through the transition out of it', apart(mixLive, mixFile) < 12, `${apart(mixLive, mixFile).toFixed(1)} levels apart`);
  await page.locator('.ruler').click({ position: { x: 14, y: 8 } });
  // without WebGL (an old or locked-down browser) the piece is still drawn whole, over its background
  const flat = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  flat.on('pageerror', (e) => errs.push('no WebGL: ' + String(e)));
  await flat.addInitScript(() => {
    const get = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (kind, ...rest) { return /webgl/i.test(kind) ? null : get.call(this, kind, ...rest); };
  });
  await flat.goto(`${BASE}/#/p/${NAME}`);
  await flat.waitForFunction(() => typeof S !== 'undefined' && S.live && !liveWait(), null, { timeout: 120000 });
  await flat.evaluate((t) => setPlayhead(t), wAlone);
  await flat.waitForFunction(() => { const d = S.live.debug(); return d.late.length > 0 && d.late.every((x) => x !== null && Math.abs(x) < 0.05); }, null, { timeout: 15000 });
  await flat.waitForTimeout(400);
  const fl = await flat.evaluate((pts) => ({ webgl: S.live.debug().webgl, px: S.live.pixels(pts) }), FIT_GRID);
  await flat.close();
  check('without WebGL the piece shown whole is drawn over its blurred background too', !fl.webgl && apart(fl.px, fitFile) < 8, `${apart(fl.px, fitFile).toFixed(1)} levels apart`);
  for (let k = 0; k < 4; k++) await page.keyboard.press('Control+KeyZ');   // the transition, the whole picture, the zoom, the look
  check('four steps of ⌘Z undo it all', (await page.evaluate(() => JSON.stringify(S.plan))) === planW);
  await saved();
  // Claude knows the whole picture: asked for it, it sets it, and the clean-up keeps the zoom off it
  await tool('chat');
  await page.fill('.composer textarea', 'תראה את כל התמונה בקטע של הדיבור');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.msg.ai:has-text("מוצג עכשיו במלואו")', { timeout: 60000 });
  await page.waitForTimeout(400);
  const cs = await page.evaluate(() => S.plan.segments.find((s) => s.clip_id === 'c1'));
  check('Claude, told about the whole picture, sets it, with no zoom', cs.reframe === 'fit' && cs.zoom === 'none', JSON.stringify([cs.reframe, cs.zoom]));
  await page.keyboard.press('Control+KeyZ');
  await saved();
  check('and ⌘Z takes Claude\'s change back', (await page.evaluate(() => JSON.stringify(S.plan))) === planW);

  // ---------------------------------------------------------------- over the picture: footage over speech, a window, a logo
  {
    await page.keyboard.press('Escape');
    const layers = () => page.evaluate(() => JSON.parse(JSON.stringify(S.plan.layers)));
    const hOf = (sel) => page.evaluate((q) => document.querySelector(q).getBoundingClientRect().height, sel);
    // the playhead on second t, and the live view showing that moment with `n` layers over the picture
    const seekL = async (t, n, pg = page) => {
      await pg.evaluate((t) => setPlayhead(t), t);
      await pg.waitForFunction((n) => { const d = S.live.debug(); return d.late.length > 0 && d.late.every((x) => x !== null && Math.abs(x) < 0.05) && d.layers.length === n && d.layers.every((x) => Math.abs(x.late) < 0.05); }, n, { timeout: 15000 });
      await pg.waitForTimeout(250);
    };
    const pullL = async (sel, mx, my, free) => {
      const b = await page.locator(sel).boundingBox(), x = b.x + b.width / 2, y = b.y + b.height / 2;
      if (free) await page.keyboard.down('Alt');
      await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + mx, y + my, { steps: 6 }); await page.mouse.up();
      if (free) await page.keyboard.up('Alt');
      await page.waitForTimeout(250);
    };
    const nPieces = await clips(), tlPlain = await hOf('#tl');
    await tool('media');
    check('nothing about layers is on the timeline before there is one', (await page.locator('.track.h-over').count()) === 0 && (await layers()).length === 0);
    await page.click('#addwhere .segc button:has-text("מעל התמונה")');
    await seek(0.8);
    await page.locator('.mclip:has-text("v.mp4") .mframe').first().click();
    await page.waitForTimeout(400);
    let ly = await layers();
    check('a click on the raw footage puts it over the picture, at the playhead, without its sound', ly.length === 1 && ly[0].clip_id === 'c2' && Math.abs(ly[0].at - 0.8) < 0.011 && ly[0].size === 1 && ly[0].keep_audio === false && (await clips()) === nPieces, JSON.stringify(ly));
    check('its lane appears, and the timeline grows to hold it', (await page.locator('.track.h-over .tly').count()) === 1 && Math.round((await hOf('#tl')) - tlPlain) === 30, `${tlPlain} -> ${await hOf('#tl')}`);
    check('the new layer is selected and its settings are open', (await page.evaluate(() => S.sel.kind)) === 'ly' && (await page.locator('.ihead h2').innerText()) === 'שכבה מעל התמונה');
    await seekL(1.3, 1);
    lv = await live();
    check('the live view draws it over the whole frame', lv.layers[0].box.w === 1080 && lv.layers[0].box.h === 1920 && lv.layers[0].alpha === 1, JSON.stringify(lv.layers));
    await seek(0.9);
    await page.evaluate(() => S.live.play());
    await page.waitForTimeout(800);
    lv = await live();
    await page.evaluate(() => S.live.pause());
    check('while playing the layer keeps time, silent, and the piece under it goes on sounding',
      lv.layers.length === 1 && Math.abs(lv.layers[0].late) < 0.09 && lv.layers[0].level === 0 && lv.elements.some((e) => !e.key.startsWith('over:') && e.level > 0.3), JSON.stringify([lv.time, lv.layers, lv.elements.map((e) => [e.key, e.level])]));
    // into a window, and around the frame by hand
    await seekL(1.3, 1);
    await page.click('[data-f="lymode"] button:has-text("בחלון")');
    await page.waitForTimeout(300);
    ly = await layers(); lv = await live();
    const frameOf = () => page.evaluate(() => { const a = document.querySelector('#lybox').getBoundingClientRect(), b = document.querySelector('.phone.live').getBoundingClientRect(); return [(a.left - b.left) / b.width, (a.top - b.top) / b.height, a.width / b.width, a.height / b.height]; });
    let fr = await frameOf();
    check('as a window it is smaller, with round corners, and the live view draws it there', ly[0].size === 0.4 && ly[0].corner > 0 && lv.layers[0].box.w === 432 && lv.layers[0].box.h === 768, JSON.stringify(lv.layers[0].box));
    check('a frame marks the window on the live view', Math.abs(fr[0] - lv.layers[0].box.x / 1080) < 0.02 && Math.abs(fr[1] - lv.layers[0].box.y / 1920) < 0.02 && Math.abs(fr[2] - 0.4) < 0.02, JSON.stringify(fr));
    await pullL('#lybox', -36, 90, true);
    const moved = (await layers())[0], lvMoved = (await live()).layers[0];
    check('dragging the frame moves the window in the picture', moved.x < ly[0].x - 0.05 && moved.y > ly[0].y + 0.1 && lvMoved.box.x < lv.layers[0].box.x && lvMoved.box.y > lv.layers[0].box.y, JSON.stringify([ly[0].x, ly[0].y, moved.x, moved.y]));
    await page.keyboard.press('Control+KeyZ');
    check('one ⌘Z puts it back', (await layers())[0].x === ly[0].x && (await layers())[0].y === ly[0].y);
    await page.keyboard.press('Control+Shift+KeyZ');
    await pullL('#lybox .c.br', -24, -24);
    check('dragging a corner of the frame changes its size', (await layers())[0].size < 0.4 && (await layers())[0].size > 0.1, String((await layers())[0].size));
    // on its lane: moved in time, and trimmed from its end
    const pps = await page.evaluate(() => S.pps);
    ly = await layers();
    await pullL('.tly', 40, 0, true);
    check('dragging it along its lane moves it in time', Math.abs((await layers())[0].at - (ly[0].at + 40 / pps)) < 0.011, `${ly[0].at} -> ${(await layers())[0].at}`);
    await pullL('.tly .hdl.r', -30, 0, true);
    check('dragging its edge trims it', Math.abs((await layers())[0].end - (ly[0].end - 30 / pps)) < 0.011 && (await layers())[0].start === ly[0].start, `${ly[0].end} -> ${(await layers())[0].end}`);
    // a logo: uploaded, kept for the next projects, over the whole reel
    await page.locator('#images .switch').click();
    await page.setInputFiles('#imgfile', `${MEDIA}/logo.png`);
    await page.waitForFunction(() => S.plan.layers.length === 2, null, { timeout: 15000 });
    await page.waitForTimeout(300);
    p = await project();
    check('an uploaded image goes over the picture as a small window, and is kept for the next projects',
      !!p.images['logo.png'] && p.images['logo.png'].w === 300 && (await layers())[1].kind === 'image' && (await layers())[1].size < 0.5 && (await get('/api/brand/images')).images.some((b) => b.name === 'logo.png'), JSON.stringify(p.images));
    await page.click('#lyalways');
    await page.waitForTimeout(300);
    const totalL = await page.evaluate(() => RC.totalDur(S.plan));
    ly = await layers();
    const tops = await page.locator('.tly').evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().top)));
    check('"along the whole reel" lays it from the first frame to the last', ly[1].at === 0 && Math.abs(ly[1].end - totalL) < 0.011);
    check('layers that are on screen together get a row each', tops.length === 2 && tops[0] !== tops[1] && Math.round((await hOf('#tl')) - tlPlain) === 54, JSON.stringify(tops));
    // the layer is tied to the picture under it; the logo stays over everything
    await page.evaluate(() => edit((pl) => { const tl = RC.timeline(pl); Object.assign(pl.layers[0], { x: 0.3, y: 0.48, start: 0.2, end: 0.2 + Math.min(1.5, tl[0].dur - 0.7), at: RC.r2(tl[0].start + 0.3) }); }));
    ly = await layers();
    await page.evaluate(() => edit((pl) => { pl.segments[0].start = RC.r2(pl.segments[0].start + 0.2); }));
    let after = await layers();
    check('when the piece under a layer is trimmed, the layer moves with its picture', Math.abs(after[0].at - (ly[0].at - 0.2)) < 0.011, `${ly[0].at} -> ${after[0].at}`);
    check('and the logo still covers the whole reel', after[1].at === 0 && Math.abs(after[1].end - (totalL - 0.2)) < 0.011, JSON.stringify([after[1].at, after[1].end]));
    await page.keyboard.press('Control+KeyZ');
    await saved();
    // the rendered video shows the same thing
    await page.evaluate(() => doRender(true));
    await idle();
    p = await project();
    const lyUrl = `${p.outputs.preview.url}?v=${p.outputs.preview.mtime}`, tWin = ly[0].at + 0.6, tLogo = 4.0;
    await seekL(tWin, 2);
    lv = await live();
    const inBox = (b, fx, fy) => [(b.x + b.w * fx) / 1080, (b.y + b.h * fy) / 1920];
    const WIN = [], LOGO = [];
    // the window shows eight colour bars: the points are in the middle of bars, where half a pixel does not change the colour
    for (const fy of [0.3, 0.4, 0.5, 0.6]) for (const fx of [0.1875, 0.3125, 0.4375, 0.5625, 0.6875]) WIN.push(inBox(lv.layers[0].box, fx, fy));
    for (const fy of [0.4, 0.5, 0.6]) for (const fx of [0.35, 0.5, 0.65]) LOGO.push(inBox(lv.layers[1].box, fx, fy));
    const winLive = await liveColours(WIN), gridLive = await liveColours(), winFile = await fileColours(lyUrl, tWin, WIN), gridFile = await fileColours(lyUrl, tWin);
    const underFile = await fileColours(lyUrl, ly[0].at + (ly[0].end - ly[0].start) + 0.3, WIN);   // the same place, after the layer has gone
    check('the preview with layers is fresh', p.outputs.preview.key === p.render_key);
    check('the window in the rendered video is the window of the live view', apart(winLive, winFile) < 8 && apart(winFile, underFile) > 30, `${apart(winLive, winFile).toFixed(1)} levels apart (without it: ${apart(winFile, underFile).toFixed(1)})`);
    check('and so is the picture around it', apart(gridLive, gridFile) < 8, `${apart(gridLive, gridFile).toFixed(1)} levels apart`);
    await seekL(tLogo, 1);
    const logoLive = await liveColours(LOGO), logoFile = await fileColours(lyUrl, tLogo, LOGO);
    const yellow = (px) => px.every((c) => Math.abs(c[0] - 250) < 22 && Math.abs(c[1] - 210) < 22 && Math.abs(c[2] - 40) < 30);
    check('the logo has its own colours, in the live view and in the video', yellow(logoLive) && yellow(logoFile) && apart(logoLive, logoFile) < 8, JSON.stringify([logoLive[4], logoFile[4]]));
    const cornerPt = [inBox(lv.layers.find((x) => x.i === 1).box, 0.04, 0.04)];
    check('its see-through corners show the picture under it', !yellow(await liveColours(cornerPt)) && apart(await liveColours(cornerPt), await fileColours(lyUrl, tLogo, cornerPt)) < 12);
    await seekL(tWin, 2);
    await shot('11c-layers');
    // without WebGL the layers are drawn all the same
    const flatL = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
    flatL.on('pageerror', (e) => errs.push('no WebGL: ' + String(e)));
    await flatL.addInitScript(() => {
      const get = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (kind, ...rest) { return /webgl/i.test(kind) ? null : get.call(this, kind, ...rest); };
    });
    await flatL.goto(`${BASE}/#/p/${NAME}`);
    await flatL.waitForFunction(() => typeof S !== 'undefined' && S.live && !liveWait(), null, { timeout: 120000 });
    await seekL(tWin, 2, flatL);
    const flL = await flatL.evaluate(({ win, grid }) => ({ webgl: S.live.debug().webgl, win: S.live.pixels(win), grid: S.live.pixels(grid) }), { win: WIN, grid: GRID });
    await flatL.close();
    check('without WebGL the layers are drawn too', !flL.webgl && apart(flL.win, winFile) < 10 && apart(flL.grid, gridFile) < 10, `${apart(flL.win, winFile).toFixed(1)} and ${apart(flL.grid, gridFile).toFixed(1)} levels apart`);
    // Claude knows layers: asked for B-roll over the speech, it adds one by the footage it goes over, and leaves the others alone
    ly = await layers();
    const want = await page.evaluate(() => { const tl = RC.timeline(S.plan), k = S.plan.segments.map((s) => s.clip_id).lastIndexOf('c1'), s = S.plan.segments[k]; return tl[k].start + 0.5 / (s.speed || 1); });
    await tool('chat');
    await page.fill('.composer textarea', 'תוסיף בי-רול מעל הדיבור בסוף');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.ai:has-text("שכב")', { timeout: 60000 });
    await page.waitForTimeout(400);
    after = await layers();
    check('Claude, told about layers, adds one', (await page.locator('.msg.ai').last().innerText()).includes('הוספתי שכבת בי-רול') && after.length === 3, `${after.length} layers`);
    check('the clean-up puts it on the moment of the footage Claude named', after.length === 3 && after[2].clip_id === 'c2' && Math.abs(after[2].at - want) < 0.011 && after[2].over_clip === null, JSON.stringify([want, after[2]]));
    check('and the layers that were there stay as they were', JSON.stringify(after.slice(0, 2)) === JSON.stringify(ly));
    await page.keyboard.press('Control+KeyZ');
    await saved();
    // duplicate and delete; a layer goes with the piece it lies on
    await page.locator('.tly').first().click();
    await page.keyboard.press('KeyD');
    after = await layers();
    check('D makes a copy of the layer right after it', after.length === 3 && Math.abs(after[2].at - (ly[0].at + (ly[0].end - ly[0].start))) < 0.011, JSON.stringify(after.map((x) => x.at)));
    await page.keyboard.press('Delete');
    check('Delete removes the selected layer only', (await layers()).length === 2 && (await clips()) === nPieces);
    await page.locator('.tclip').first().click();
    await page.keyboard.press('Delete');
    check('deleting a piece takes the layer that lay on it along, and says so', (await layers()).length === 1 && (await layers())[0].kind === 'image' && (await toastText()).includes('השכבה'), await toastText());
    await page.keyboard.press('Control+KeyZ');
    check('⌘Z brings the piece back with its layer', (await layers()).length === 2 && (await clips()) === nPieces);
    await page.keyboard.press('Escape');
    await saved();
  }

  // ---------------------------------------------------------------- effects and voice-over: sounds on top of the reel
  {
    const sounds = () => page.evaluate(() => JSON.parse(JSON.stringify(S.plan.sounds)));
    const hOf = (sel) => page.evaluate((q) => document.querySelector(q).getBoundingClientRect().height, sel);
    const pullS = async (sel, mx, free) => {
      const b = await page.locator(sel).boundingBox(), x = b.x + b.width / 2, y = b.y + b.height / 2;
      if (free) await page.keyboard.down('Alt');
      await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + mx, y, { steps: 6 }); await page.mouse.up();
      if (free) await page.keyboard.up('Alt');
      await page.waitForTimeout(250);
    };
    // how strong the tone `hz` is in a rendered file, in the tenth of a second from each of `times`
    const tone = (url, hz, times) => page.evaluate(async ({ url, hz, times }) => {
      const au = await new OfflineAudioContext(1, 48000, 48000).decodeAudioData(await (await fetch(url)).arrayBuffer());
      const x = au.getChannelData(0), sr = au.sampleRate, n = Math.round(0.1 * sr);
      return times.map((t) => { let re = 0, im = 0; const i0 = Math.round(t * sr); for (let k = 0; k < n && i0 + k < x.length; k++) { const a = 2 * Math.PI * hz * k / sr; re += x[i0 + k] * Math.cos(a); im -= x[i0 + k] * Math.sin(a); } return 2 * Math.hypot(re, im) / n; });
    }, { url, hz, times });
    await page.keyboard.press('Escape');
    await saved();
    const keyQ = (await project()).render_key, tlPlain = await hOf('#tl'), nPieces = await clips(), pps = await page.evaluate(() => S.pps);
    await tool('sound');
    check('nothing about sounds is on the timeline before there is one', (await page.locator('.track.h-snd').count()) === 0 && (await sounds()).length === 0 && (await page.locator('#sndlist').count()) === 0);
    await seek(1.5);
    await page.setInputFiles('#soundfile', `${MEDIA}/ding.wav`);
    await page.waitForSelector('.tsn');
    await page.waitForTimeout(400);
    let sn = await sounds();
    const files = await page.evaluate(() => S.project.sounds);
    check('an uploaded sound is kept as AAC and put on the reel at the playhead, as an effect', sn.length === 1 && sn[0].file === 'ding.m4a' && sn[0].kind === 'effect' && Math.abs(sn[0].at - 1.5) < 0.011
      && sn[0].start === 0 && Math.abs(sn[0].end - 0.6) < 0.05 && !!files['ding.m4a'] && Math.abs(files['ding.m4a'].duration - 0.6) < 0.05, JSON.stringify([sn, files]));
    check('its lane appears, and the timeline grows to hold it', (await page.locator('.track.h-snd .tsn').count()) === 1 && Math.round((await hOf('#tl')) - tlPlain) === 28, `${tlPlain} -> ${await hOf('#tl')}`);
    check('the new sound is selected and its settings are open, with a player to hear it', (await page.evaluate(() => S.sel.kind)) === 'snd' && (await page.locator('.ihead h2').innerText()) === 'אפקט' && (await page.locator('audio.sndplay').count()) === 1);
    check('the sound tool lists it, to put it on the reel again', (await page.locator('#sndlist .chip').count()) === 1 && (await page.locator('#sndlist .chip').innerText()).includes('ding'));
    await page.waitForFunction(() => !!document.querySelector('.tsn canvas'), null, { timeout: 15000 }).catch(() => {});
    check('its waveform is drawn on it', (await page.locator('.tsn canvas').count()) === 1);
    await saved();
    check('and the video is to be made again', (await project()).render_key !== keyQ && (await project()).plan.sounds.length === 1);
    // on its lane: moved and trimmed
    await pullS('.tsn', 90, true);
    let moved = (await sounds())[0];
    check('dragging it on its lane moves it in time', Math.abs(moved.at - (sn[0].at + 90 / pps)) < 0.02 && moved.end === sn[0].end, `${sn[0].at} -> ${moved.at}`);
    await page.keyboard.press('Control+KeyZ');
    check('one ⌘Z puts it back', Math.abs((await sounds())[0].at - sn[0].at) < 1e-9);
    await page.keyboard.press('Control+Shift+KeyZ');
    await pullS('.tsn .hdl.r', -Math.round(0.2 * pps), true);
    let cut = (await sounds())[0];
    check('dragging its end makes it shorter', Math.abs(cut.end - (moved.end - Math.round(0.2 * pps) / pps)) < 0.02 && cut.at === moved.at && cut.start === 0, JSON.stringify(cut));
    await pullS('.tsn .hdl.r', 200, true);
    check('and never longer than its file', Math.abs((await sounds())[0].end - files['ding.m4a'].duration) < 0.011);
    await pullS('.tsn .hdl.l', Math.round(0.15 * pps), true);
    cut = (await sounds())[0];
    check('dragging its start cuts into it: what was heard at a moment stays on that moment', Math.abs(cut.start - Math.round(0.15 * pps) / pps) < 0.02 && Math.abs((cut.at - cut.start) - moved.at) < 0.02, JSON.stringify(cut));
    await page.keyboard.press('Control+KeyZ');
    await page.locator('.tsn').click();
    await page.fill('[data-k="sndat"]', '2.4');
    await page.keyboard.press('Tab');
    await page.waitForTimeout(300);
    sn = await sounds();
    check('typing a second puts it exactly there', sn[0].at === 2.4 && Math.abs(sn[0].end - 0.6) < 0.05, JSON.stringify(sn));
    // the live view plays it, in step with the reel
    const at = sn[0].at, len = sn[0].end - sn[0].start;
    const listen = async () => {
      await seek(at - 0.7);
      await page.evaluate(() => S.live.play());
      const trace = [];
      for (let k = 0; k < 17; k++) { await page.waitForTimeout(90); trace.push(await page.evaluate(() => { const d = S.live.debug(); return { T: d.time, s: d.sounds[0], duck: d.music ? d.music.duck : null }; })); }
      await page.evaluate(() => S.live.pause());
      return trace;
    };
    let trace = await listen();
    let inside = trace.filter((q) => q.T > at + 0.15 && q.T < at + len - 0.1), outside = trace.filter((q) => q.T < at - 0.05 || q.T > at + len + 0.12);
    check('while the reel plays, the sound is heard from its moment to its end, in step with the picture',
      inside.length >= 2 && inside.every((q) => q.s && !q.s.paused && Math.abs(q.s.t - (q.T - at)) < 0.09 && Math.abs(q.s.level - 1) < 0.05)
      && outside.length >= 3 && outside.every((q) => !q.s || q.s.level === 0), JSON.stringify(trace.map((q) => [+q.T.toFixed(2), q.s && +q.s.t.toFixed(2), q.s && q.s.level])));
    check('an effect goes straight out, beside the music', inside.every((q) => q.s.bus === 'master'));
    await page.locator('.tsn').click();
    const sb = await page.locator('[data-k="sndvol"]').boundingBox();
    await page.mouse.click(sb.x + sb.width * 0.75, sb.y + sb.height / 2);      // the page reads right to left: a quarter of the way up
    await page.waitForTimeout(300);
    const quiet = (await sounds())[0].volume;
    check('its own volume slider', quiet > 0.3 && quiet < 0.7, String(quiet));
    await page.click('[data-f="sndkind"] button:has-text("קריינות")');
    await page.waitForTimeout(300);
    check('a sound can be marked as a voice-over', (await sounds())[0].kind === 'voice' && (await page.locator('.ihead h2').innerText()) === 'קריינות' && (await page.locator('.tsn.voice').count()) === 1);
    trace = await listen();
    inside = trace.filter((q) => q.T > at + 0.15 && q.T < at + len - 0.1);
    check('a voice-over goes with what is said, at the level it was given', inside.length >= 2 && inside.every((q) => q.s.bus === 'voice' && Math.abs(q.s.level - quiet) < 0.05), JSON.stringify(inside.map((q) => [q.s.bus, q.s.level, q.duck])));
    await page.click('[data-f="sndkind"] button:has-text("אפקט")');
    await page.waitForTimeout(200);
    await shot('13a-sound-effect');
    // a voice-over recorded over the picture
    await page.keyboard.press('Escape');
    await tool('sound');
    await seek(0.5);
    await page.click('#recvoice');
    await page.waitForSelector('#recnote');
    await page.waitForTimeout(1300);
    const during = await page.evaluate(() => ({ rec: !!S.rec, playing: S.live.playing, hushed: S.live.debug().hushed, time: S.live.time }));
    check('recording a voice-over plays the reel from the playhead, without its sound', during.rec && during.playing && during.hushed && during.time > 1.2, JSON.stringify(during));
    await shot('13b-recording');
    await page.click('#recvoice');
    await page.waitForFunction(() => S.plan.sounds.length === 2, null, { timeout: 30000 });
    await page.waitForTimeout(400);
    sn = await sounds();
    const rec = sn[1], state = await page.evaluate(() => ({ rec: !!S.rec, playing: S.live.playing, hushed: S.live.debug().hushed, files: Object.keys(S.project.sounds) }));
    check('the recording lies on the reel from where it began, as a voice-over', rec.kind === 'voice' && rec.file === 'voiceover.m4a' && rec.at === 0.5 && rec.end > 1.0 && rec.end < 3.5 && state.files.includes('voiceover.m4a'), JSON.stringify(rec));
    check('and the reel is heard again', !state.rec && !state.playing && !state.hushed, JSON.stringify(state));
    await saved();
    // the rendered video has both, where the lane shows them
    await page.evaluate(() => doRender(true));
    await idle();
    const pr = await project(), url = `${pr.outputs.preview.url}?v=${pr.outputs.preview.mtime}`;
    const ding = await tone(url, 2500, [at - 0.4, at + 0.1, at + 0.35, at + len + 0.3]);
    check('the preview with sounds is fresh', pr.outputs.preview.key === pr.render_key && pr.plan.sounds.length === 2);
    check('the rendered video has the effect exactly where its lane shows it', ding[1] > 20 * ding[0] && ding[2] > 20 * ding[0] && ding[1] > 20 * ding[3], JSON.stringify(ding.map((v) => +v.toFixed(5))));
    const all = await page.evaluate(async (url) => {
      const au = await new OfflineAudioContext(1, 48000, 48000).decodeAudioData(await (await fetch(url)).arrayBuffer());
      return au.duration;
    }, url);
    check('and is as long as the reel', Math.abs(all - pr.duration) < 0.06, `${all} vs ${pr.duration}`);
    await view('live');
    // Claude knows sounds: asked for an effect on a cut, it adds one by the footage it starts over, from the project's files
    const wantS = await page.evaluate(() => {
      const tl = RC.timeline(S.plan), segs = S.plan.segments, last = segs[segs.map((s) => s.clip_id).lastIndexOf('c1')];
      const k = segs.findIndex((s) => s.clip_id === 'c1' && last.start >= s.start - 0.01 && last.start <= s.end + 0.01);
      return tl[k].start + (last.start - segs[k].start) / (segs[k].speed || 1);
    });
    await tool('chat');
    await page.fill('.composer textarea', 'תוסיף אפקט על החיתוך האחרון');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.ai:has-text("האפקט")', { timeout: 60000 });
    await page.waitForTimeout(400);
    let after = await sounds();
    check('Claude, told about sounds, adds one of the project\'s', (await page.locator('.msg.ai').last().innerText()).includes('הוספתי את האפקט') && after.length === 3 && after[2].file === 'ding.m4a', JSON.stringify(after.map((x) => x.file)));
    check('the clean-up puts it on the moment of the footage Claude named, as long as its file, and drops a file the project does not have',
      after.length === 3 && Math.abs(after[2].at - wantS) < 0.011 && Math.abs(after[2].end - 0.6) < 0.05 && after[2].volume === 0.8 && after[2].over_clip === null, JSON.stringify([wantS, after[2]]));
    check('and the sounds that were there stay as they were', JSON.stringify(after.slice(0, 2)) === JSON.stringify(sn));
    await page.keyboard.press('Control+KeyZ');
    await saved();
    // a sound follows the picture it starts over; D and Delete; a sound goes with the piece it lay on
    await page.evaluate(() => edit((pl) => { pl.segments[0].start = RC.r2(pl.segments[0].start + 0.2); }));
    after = await sounds();
    check('when a piece before a sound is trimmed, the sound moves with its picture', Math.abs(after[0].at - (sn[0].at - 0.2)) < 0.011 && Math.abs(after[1].at - (sn[1].at - 0.2)) < 0.011, JSON.stringify(after.map((x) => x.at)));
    await page.keyboard.press('Control+KeyZ');
    await page.locator('.tsn:not(.voice)').click();
    await page.keyboard.press('KeyD');
    after = await sounds();
    check('D makes a copy of the sound right after it', after.length === 3 && after[2].file === 'ding.m4a' && Math.abs(after[2].at - (sn[0].at + len)) < 0.011, JSON.stringify(after.map((x) => x.at)));
    await page.keyboard.press('Delete');
    check('Delete removes the selected sound only', (await sounds()).length === 2 && (await clips()) === nPieces);
    const under = await page.evaluate((t) => { const tl = RC.timeline(S.plan); let k = 0; tl.forEach((x, i) => { if (t >= x.start - 1e-6) k = i; }); return k; }, sn[0].at);
    await page.locator('.tclip').nth(under).click();
    await page.keyboard.press('Delete');
    after = await sounds();
    check('deleting a piece takes the effect that lay on it along, and says so', !after.some((x) => x.file === 'ding.m4a') && (await toastText()).includes('צליל'), `${JSON.stringify(after.map((x) => x.file))} ${await toastText()}`);
    await page.keyboard.press('Control+KeyZ');
    check('⌘Z brings the piece back with its sound', (await sounds()).length === 2 && (await clips()) === nPieces);
    await page.keyboard.press('Escape');
    await shot('13c-sounds');
    // without sounds the edit is what it was
    await page.evaluate(() => edit((pl) => { pl.sounds = []; }));
    await saved();
    check('with the sounds taken off, the lane is gone and the edit is what it was', (await page.locator('.track.h-snd').count()) === 0 && Math.round(await hOf('#tl')) === Math.round(tlPlain) && (await project()).render_key === keyQ);
  }

  // ---------------------------------------------------------------- sounds kept for the next projects
  {
    await page.keyboard.press('Escape');
    await tool('sound');
    await saved();
    const keyK = (await project()).render_key, kit0 = (await get('/api/brand/sounds')).sounds.length, mine0 = await page.evaluate(() => Object.keys(S.project.sounds).length);
    check('a sound is kept for other projects only when asked', (await page.locator('#sndkept').count()) === 0 && (await page.locator('.switch:has-text("לשמור צלילים")').count()) === 1);
    await page.locator('.switch:has-text("לשמור צלילים")').click();
    await seek(1.0);
    await page.setInputFiles('#soundfile', `${MEDIA}/ding.wav`);
    await page.waitForFunction((n) => Object.keys(S.project.sounds).length === n + 1 && S.plan.sounds.length === 1, mine0, { timeout: 20000 });
    const name = await page.evaluate(() => S.plan.sounds[0].file);
    const kit = (await get('/api/brand/sounds')).sounds;
    check('with the switch on, an uploaded sound goes to the kept sounds as well', kit.length === kit0 + 1 && kit.some((b) => b.name === name && Math.abs(b.duration - 0.6) < 0.05)
      && (await page.locator('#sndkept').count()) === 0, JSON.stringify(kit));        // it is in this project already: not offered twice
    // as another project sees it: the sound is not one of its own, and is offered from the kept ones
    await page.evaluate((name) => { delete S.project.sounds[name]; edit((pl) => { pl.sounds = []; }); renderTools(); }, name);
    check('a project that does not have the sound is offered it', (await page.locator('#sndkept .chip').count()) >= 1 && (await page.locator('#sndkept').innerText()).includes(name.replace('.m4a', '')));
    await seek(2.0);
    await page.locator(`#sndkept .chip:has-text("${name.replace('.m4a', '')}")`).first().click();
    await page.waitForFunction(() => S.plan.sounds.length === 1, null, { timeout: 20000 });
    const took = await page.evaluate(() => ({ snd: S.plan.sounds[0], mine: Object.keys(S.project.sounds), kept: document.querySelectorAll('#sndkept .chip').length }));
    check('a click brings it into the project and onto the reel, at the playhead', took.snd.file === name && Math.abs(took.snd.at - 2.0) < 0.011 && took.mine.includes(name), JSON.stringify(took));
    await page.locator('.switch:has-text("לשמור צלילים")').click();
    await page.evaluate(() => edit((pl) => { pl.sounds = []; }));
    await saved();
    check('and with the sound taken off the edit is what it was', (await project()).render_key === keyK);
  }

  // ---------------------------------------------------------------- voice clean-up: less noise under the speech, one level in every file
  {
    const sources = () => page.evaluate(() => S.live.debug().sources);
    const mode = (m) => page.waitForFunction((m) => S.liveSrc && S.liveSrc.mode === m && !liveWait(), m, { timeout: 60000 });
    const heard = async () => {   // the piece of c1 at the start of the reel, playing: how loud its element is
      await seek(0.3);
      await page.evaluate(() => S.live.play());
      await page.waitForTimeout(1100);
      return page.evaluate(() => { const d = S.live.debug(), i = d.layout.a, e = d.elements.find((x) => !x.paused && x.level > 0); S.live.pause();
        return { playing: d.playing, time: d.time, clip: S.plan.segments[i].clip_id, level: e ? e.level : 0, key: e ? e.key : '', late: d.late[0] }; });
    };
    await page.keyboard.press('Escape');
    await view('live');
    await tool('sound');
    await saved();
    const key0 = (await project()).render_key, src0 = await sources();
    check('the voice clean-up is in the sound tool, with both switches off', (await page.locator('#voiceclean input').count()) === 2
      && !(await page.locator('#voiceclean input').nth(0).isChecked()) && !(await page.locator('#voiceclean input').nth(1).isChecked()) && !src0.c1.includes('clean='), JSON.stringify(src0));
    const base = await heard();
    // a clean voice: the live view moves to a copy of the footage with its voice cleaned
    await page.locator('#voiceclean .switch').nth(0).click();
    await mode('10');
    const src1 = await sources();
    check('with a clean voice the live view plays a cleaned copy of the file with speech, and the file without speech as it was',
      src1.c1.includes('clean=') && src1.c2 === src0.c2, JSON.stringify(src1));
    await saved();
    let pr = await project();
    check('the switch is part of the edit, and a video made before it is no longer up to date', pr.plan.clean_voice === true && pr.plan.even_voice === false && pr.render_key !== key0);
    const clean = await heard();
    check('the cleaned copy plays in step with the reel, as loud as the plain one', clean.playing && clean.clip === 'c1' && clean.key.startsWith('c1#') && Math.abs(clean.level - base.level) < 0.02 && base.level > 0.3
      && Math.abs(clean.late) < 0.12, JSON.stringify([base, clean]));
    await shot('13d-voice');
    await page.keyboard.press('Control+KeyZ');
    await mode('00');
    check('one ⌘Z switches it off, and the plain copies are back', JSON.stringify(await sources()) === JSON.stringify(src0) && !(await page.evaluate(() => S.plan.clean_voice)));
    // an even voice: the server says by how much every file is raised or lowered, and the live view does it
    await page.locator('#voiceclean .switch').nth(1).click();
    await mode('01');
    const gains = await page.evaluate(() => S.liveSrc.voice), note = await page.locator('#voicenote').innerText();
    check('an even voice with speech in one file changes nothing, and the tool says so', JSON.stringify(gains) === '{"c1":0}' && note.includes('רק בקובץ אחד')
      && JSON.stringify(await sources()) === JSON.stringify(src0), `${JSON.stringify(gains)} ${note}`);
    await page.evaluate(() => { S.liveSrc.voice = { c1: -6, c2: 0 }; S.live.setSources(S.liveSrc); renderTools(); });
    const low = await heard(), note2 = await page.locator('#voicenote').innerText();
    check('a file the server lowers by 6 dB is heard at half its level in the live view, and the tool names it', Math.abs(low.level / base.level - 0.501) < 0.02 && note2.includes('h.mp4 הונמך ב־6.0 dB'), `${JSON.stringify([base.level, low.level])} ${note2}`);
    // Claude knows the switches: asked about noise it turns the clean voice on, and the even voice stays as the creator set it
    await tool('chat');
    await page.fill('.composer textarea', 'יש רעש ברקע של הדיבור, תנקה אותו');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.ai:has-text("רעש הרקע")', { timeout: 60000 });
    await mode('11');
    pr = await project();
    check('Claude, told about the voice clean-up, switches the clean voice on and leaves the even voice on',
      (await page.locator('.msg.ai').last().innerText()).includes('הפעלתי את הפחתת רעש הרקע') && pr.plan.clean_voice === true && pr.plan.even_voice === true, JSON.stringify([pr.plan.clean_voice, pr.plan.even_voice]));
    check('and the live view is on the cleaned copy again', (await sources()).c1 === src1.c1);
    // the video is made with both, and is up to date
    await page.evaluate(() => doRender(true));
    await idle();
    pr = await project();
    const made = await page.evaluate(async (url) => {
      const au = await new OfflineAudioContext(1, 48000, 48000).decodeAudioData(await (await fetch(url)).arrayBuffer());
      const x = au.getChannelData(0); let sum = 0; for (let k = 0; k < x.length; k++) sum += x[k] * x[k];
      return { secs: au.duration, rms: Math.sqrt(sum / x.length) };
    }, `${pr.outputs.preview.url}?v=${pr.outputs.preview.mtime}`);
    check('the video rendered with the voice clean-up is fresh, as long as the reel, and has its sound', pr.outputs.preview.key === pr.render_key && Math.abs(made.secs - pr.duration) < 0.06 && made.rms > 0.01, JSON.stringify(made));
    await view('live');
    await tool('sound');
    check('the switches show what Claude set', (await page.locator('#voiceclean input').nth(0).isChecked()) && (await page.locator('#voiceclean input').nth(1).isChecked()));
    // both off: the edit is what it was
    await page.evaluate(() => edit((pl) => { pl.clean_voice = false; pl.even_voice = false; }));
    await mode('00');
    await saved();
    check('with the voice clean-up off, the edit and the live view are what they were', (await project()).render_key === key0 && JSON.stringify(await sources()) === JSON.stringify(src0));
  }

  // ---------------------------------------------------------------- zoom points: a zoom that changes along a piece, and a zoom on a word
  {
    const piece = (i) => page.evaluate((i) => { const s = S.plan.segments[i]; return { zoom: s.zoom, amount: s.zoom_amount, x: s.zoom_x, zooms: s.zooms, start: s.start, end: s.end }; }, i);
    // second of the reel that shows second t of the footage of piece i
    const reelAt = (i, t) => page.evaluate(([i, t]) => { const s = S.plan.segments[i]; return RC.timeline(S.plan)[i].start + (t - s.start) / (s.speed || 1); }, [i, t]);
    // how much of the piece's 9:16 window is on screen at second t of its footage: 1 = all of it (no zoom), 0.8 = 125% closer
    const part = async (i, t) => { await seek(await reelAt(i, t)); return page.evaluate(() => { const d = S.live.debug(); return d.shown.w / d.window.w; }); };
    const lane = () => page.evaluate(() => ({ lanes: document.querySelectorAll('.track.h-zoom').length, drawn: document.querySelectorAll('.zclip:not(.plain)').length,
      dots: document.querySelectorAll('.zclip .zpt').length, h: document.querySelector('#tl').clientHeight }));
    const pick = async (i) => { await page.locator('.tclip').nth(i).click(); await tool('look'); await page.waitForSelector('#zoompts'); };
    const dot = async (k) => { const b = await page.locator('.zclip:not(.plain) .zpt').nth(k).boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };
    await page.keyboard.press('Escape');
    await view('live');
    // the first piece that has words said in it, and the last piece of the same file (Claude's zoom goes there)
    const [i, j] = await page.evaluate(() => { const i = S.plan.segments.findIndex((s) => s.reframe !== 'fit' && wordsOf(s).length > 2); return [i, S.plan.segments.map((s) => s.clip_id).lastIndexOf(S.plan.segments[i].clip_id)]; });
    await saved();
    const was = [await piece(i), await piece(j)], keyWas = (await project()).render_key;
    // no zoom on the piece yet; when there is one it closes in on the left of the picture, where a zoomed picture is easy to tell from a plain one
    await page.evaluate((i) => edit((pl) => { pl.segments[i].zoom = 'none'; pl.segments[i].zoom_x = 0.15; }), i);
    await saved();
    const key0 = (await project()).render_key, lane0 = await lane();
    check('there is no zoom lane while no piece has zoom points', i >= 0 && j > i && lane0.lanes === 0, JSON.stringify([i, j, lane0]));
    await pick(i);
    const w = await page.evaluate((i) => wordsOf(S.plan.segments[i])[1], i);
    const chips = await page.locator('#zwords .chip').allInnerTexts();
    check('the look tool offers the words said in the piece, for a zoom on one of them', chips.length > 2 && chips[1] === w.word && (await page.locator('#zwords .chip.on').count()) === 0, JSON.stringify(chips));

    // ---- a zoom on a word
    await page.locator('#zwords .chip').nth(1).click();
    await page.waitForSelector('#zwords .chip.on');
    let s = await piece(i);
    const flat = (z) => z.map((q) => `${q.t}:${q.v}`).join(' ');
    const r2 = (x) => Math.round(x * 100) / 100;
    const word = `${r2(w.start - 0.12)}:1 ${r2(w.start)}:1.25 ${r2(w.end)}:1.25 ${r2(w.end + 0.2)}:1`;
    check('a click on a word draws the zoom with points: in just before the word, held for it, and back out',
      s.zoom === 'keys' && s.amount === 1.25 && flat(s.zooms) === `${s.start}:1 ${word} ${s.end}:1`, flat(s.zooms));
    const lane1 = await lane();
    check('the zoom lane appears in the timeline, with the line of the piece and a dot for every point',
      lane1.lanes === 1 && lane1.drawn === 1 && lane1.dots === s.zooms.length && lane1.h > lane0.h + 30, JSON.stringify([lane0, lane1]));
    check('the word is marked, and the zoom is named "points"', (await page.locator('#zwords .chip.on').innerText()) === w.word
      && (await page.locator('.tbody .segc button.on:has-text("נקודות")').count()) === 1 && (await page.locator('#zptsrow').innerText()).includes(`${s.zooms.length} נקודות זום`));
    const mid = (w.start + w.end) / 2;
    const seen = [await part(i, w.start - 0.3), await part(i, w.start - 0.06), await part(i, mid), await part(i, w.end + 0.1), await part(i, w.end + 0.4)];
    check('the live view is not zoomed before the word, moves in, holds 125% for the word, and moves back out',
      Math.abs(seen[0] - 1) < 0.004 && Math.abs(seen[1] - 1 / Math.sqrt(1.25)) < 0.012 && Math.abs(seen[2] - 0.8) < 0.004 && Math.abs(seen[3] - 1 / Math.sqrt(1.25)) < 0.012
      && Math.abs(seen[4] - 1) < 0.004, JSON.stringify(seen));
    await saved();
    let pr = await project();
    check('the points are saved with the edit, and a video made before them is no longer up to date',
      pr.plan.segments[i].zoom === 'keys' && flat(pr.plan.segments[i].zooms) === flat(s.zooms) && pr.render_key !== key0);
    await shot('13e-zoom-word');

    // ---- a point is dragged: the picture answers while it moves
    await seek(await reelAt(i, mid));
    const want = await page.evaluate(() => Math.exp(Math.log(1.25) + 10 / ((laneH('zoom') - 3) / Math.log(zoomTop(S.plan)))));
    let d = await dot(2);                                  // the point on the word's first moment
    await page.mouse.move(d.x, d.y);
    await page.mouse.down();
    await page.mouse.move(d.x, d.y - 10, { steps: 5 });
    const held = await page.evaluate((i) => { const q = S.live.debug(); return { part: q.shown.w / q.window.w, tip: (document.querySelector('.lptip') || {}).textContent || '', v: S.plan.segments[i].zooms[2].v }; }, i);
    await page.mouse.up();
    const dragged = await piece(i);
    check('dragging a point up brings the picture closer there, and the picture answers while it is held',
      Math.abs(dragged.zooms[2].v - want) < 0.02 && dragged.zooms[2].t === s.zooms[2].t && dragged.amount === dragged.zooms[2].v && held.tip.includes('%')
      && Math.abs(held.part - 1 / Math.sqrt(held.v * 1.25)) < 0.006, JSON.stringify([want, dragged.zooms[2], held]));
    await page.keyboard.press('Control+KeyZ');
    check('one ⌘Z puts the point back', flat((await piece(i)).zooms) === flat(s.zooms));
    // a double click on the line adds a point where the line is, and a double click on a point removes it
    const blk = await page.locator('.zclip:not(.plain)').first().boundingBox();
    await page.mouse.dblclick(blk.x + blk.width * 0.85, blk.y + blk.height / 2);
    await page.waitForTimeout(200);
    const added = await piece(i), tNew = r2(s.start + 0.85 * (s.end - s.start));
    const kNew = added.zooms.findIndex((q) => Math.abs(q.t - tNew) < 0.04);
    check('a double click on the line adds a point on it', added.zooms.length === s.zooms.length + 1 && kNew >= 0 && added.zooms[kNew].v === 1, flat(added.zooms));
    d = await dot(kNew);
    await page.mouse.dblclick(d.x, d.y);
    await page.waitForTimeout(200);
    check('a double click on a point removes it', flat((await piece(i)).zooms) === flat(s.zooms), flat((await piece(i)).zooms));
    // a point where the playhead stands
    const tHead = r2(w.end + 0.6);
    await seek(await reelAt(i, tHead));
    await page.click('#zpt-add');
    await page.waitForTimeout(200);
    const atHead = await piece(i);
    check('the button puts a point where the playhead stands', atHead.zooms.length === s.zooms.length + 1 && atHead.zooms.some((q) => Math.abs(q.t - tHead) < 0.011 && q.v === 1), flat(atHead.zooms));
    await page.click('#zpt-add');
    check('and says so when a point is already there', (await toastText()).includes('כבר יש נקודת זום') && (await piece(i)).zooms.length === atHead.zooms.length);
    await page.keyboard.press('Control+KeyZ');

    // ---- the piece is cut inside the word: both halves keep the zoom that was seen
    const n0 = await clips();
    await seek(await reelAt(i, mid));
    await page.evaluate(() => document.activeElement.blur());
    await page.keyboard.press('KeyS');
    await page.waitForTimeout(200);
    const [a, b] = [await piece(i), await piece(i + 1)];
    check('a piece cut inside the word becomes two pieces with zoom points, joined at the cut',
      (await clips()) === n0 + 1 && a.zoom === 'keys' && b.zoom === 'keys' && a.zooms[a.zooms.length - 1].v === 1.25 && Math.abs(a.zooms[a.zooms.length - 1].t - a.end) < 0.011
      && b.zooms[0].v === 1.25 && Math.abs(b.zooms[0].t - b.start) < 0.011 && (await lane()).drawn === 2, `${flat(a.zooms)} | ${flat(b.zooms)}`);
    const cutSeen = [await part(i, w.start - 0.3), await part(i, mid - 0.05), await part(i + 1, mid + 0.05), await part(i + 1, w.end + 0.4)];
    check('and the picture is as close as it was on both sides of the cut', Math.abs(cutSeen[0] - 1) < 0.004 && Math.abs(cutSeen[1] - 0.8) < 0.004 && Math.abs(cutSeen[2] - 0.8) < 0.004 && Math.abs(cutSeen[3] - 1) < 0.004, JSON.stringify(cutSeen));
    await page.keyboard.press('Control+KeyZ');
    check('one ⌘Z joins them again', (await clips()) === n0 && flat((await piece(i)).zooms) === flat(s.zooms));

    // ---- a plain zoom takes the points away, and they are one ⌘Z away
    await pick(i);
    await page.click('.tbody .segc button:has-text("קירוב")');
    await page.waitForTimeout(200);
    const plain = await piece(i), lane2 = await lane();
    check('choosing a plain zoom removes the points and the lane, and keeps how close it was', plain.zoom === 'punch' && plain.zooms.length === 0 && plain.amount === 1.25 && lane2.lanes === 0 && lane2.h === lane0.h, JSON.stringify([plain, lane2]));
    await page.keyboard.press('Control+KeyZ');
    check('⌘Z brings the points back', flat((await piece(i)).zooms) === flat(s.zooms) && (await lane()).lanes === 1);

    // ---- how close: the slider moves the whole drawing, and keeps its shape
    await pick(i);
    const zs = await page.locator('#zoomamt').boundingBox();
    const zAt = (v) => zs.x + zs.width * (1 - (v - 1.05) / 1.95);
    await page.mouse.move(zAt(1.25), zs.y + zs.height / 2);
    await page.mouse.down();
    await page.mouse.move(zAt(1.5), zs.y + zs.height / 2, { steps: 4 });
    await page.mouse.move(zAt(1.8), zs.y + zs.height / 2, { steps: 4 });
    await page.mouse.up();
    const closer = await piece(i), big = closer.amount;
    check('the amount slider brings every point closer in proportion, and leaves them where they are in time',
      big > 1.65 && big < 1.95 && closer.zooms.map((q) => q.t).join() === s.zooms.map((q) => q.t).join()
      && closer.zooms.every((q, k) => q.v === (s.zooms[k].v > 1 ? big : 1)), flat(closer.zooms));
    await page.focus('#zoomamt');
    await page.keyboard.press('Control+KeyZ');
    check('one ⌘Z brings the drawing back', flat((await piece(i)).zooms) === flat(s.zooms));
    await page.keyboard.press('Control+Shift+KeyZ');
    check('and ⌘⇧Z brings the closer one again', flat((await piece(i)).zooms) === flat(closer.zooms));
    await page.evaluate(() => document.activeElement.blur());

    // ---- Claude knows zoom points: it draws a zoom on a word of another piece, and the creator's points stay as they are
    await tool('chat');
    await page.fill('.composer textarea', 'תעשה זום על המילה החשובה בקטע האחרון');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.ai:has-text("זום על המילה")', { timeout: 60000 });
    await page.waitForFunction((j) => S.plan.segments[j] && S.plan.segments[j].zoom === 'keys', j, { timeout: 20000 });
    const [mine, theirs] = [await piece(i), await piece(j)];
    const t0 = theirs.start + 0.4;
    check('Claude, told about zoom points, draws a zoom on a word with them',
      (await page.locator('.msg.ai').last().innerText()).includes('הוספתי זום על המילה') && theirs.amount === 1.5
      && flat(theirs.zooms) === `${r2(t0 - 0.12)}:1 ${r2(t0)}:1.5 ${r2(t0 + 0.4)}:1.5 ${r2(t0 + 0.6)}:1`, flat(theirs.zooms));
    check('and the points the creator drew are still there, though Claude said nothing about them', mine.zoom === 'keys' && flat(mine.zooms) === flat(closer.zooms) && (await lane()).drawn === 2, flat(mine.zooms));

    // ---- the video is made with the same zoom the live view shows
    await page.evaluate(() => doRender(true));
    await idle();
    pr = await project();
    const url = `${pr.outputs.preview.url}?v=${pr.outputs.preview.mtime}`;
    await view('live');
    const tw = await reelAt(i, mid), tb = await reelAt(i, w.start - 0.3), tc = await reelAt(j, t0 + 0.2);
    await seek(tw);
    const wordLive = await liveColours(), wordFile = await fileColours(url, tw);
    await seek(tb);
    const beforeLive = await liveColours(), beforeFile = await fileColours(url, tb);
    await seek(tc);
    const claudeLive = await liveColours(), claudeFile = await fileColours(url, tc);
    check('the rendered video is fresh, and at the word its picture is the zoomed picture of the live view', pr.outputs.preview.key === pr.render_key && apart(wordLive, wordFile) < 8,
      `${apart(wordLive, wordFile).toFixed(1)} levels apart`);
    check('before the word both show the picture that is not zoomed', apart(beforeLive, beforeFile) < 8, `${apart(beforeLive, beforeFile).toFixed(1)} levels apart`);
    check('and so on the word Claude zoomed on', apart(claudeLive, claudeFile) < 12, `${apart(claudeLive, claudeFile).toFixed(1)} levels apart`);
    await shot('13f-zoom-lane');

    // ---- the points are removed: the lane goes, and the edit is what it was
    await pick(j);
    await page.click('#zpts-clear');
    await pick(i);
    await page.click('#zpts-clear');
    await page.waitForFunction(() => !document.querySelector('.track.h-zoom'));
    await seek(tw);
    const offLive = await liveColours();
    await seek(tc);
    const offClaude = await liveColours();
    check('without the points the live picture is no longer the zoomed picture of that video', apart(offLive, wordFile) > 2 * apart(wordLive, wordFile) && apart(offClaude, claudeFile) > 2 * apart(claudeLive, claudeFile),
      `${apart(offLive, wordFile).toFixed(1)} and ${apart(offClaude, claudeFile).toFixed(1)} levels apart`);
    await saved();
    const lane3 = await lane();
    pr = await project();
    check('with the zoom points removed the lane is gone, and the pieces have no zoom', lane3.lanes === 0 && lane3.h === lane0.h
      && [i, j].every((k) => pr.plan.segments[k].zoom === 'none' && pr.plan.segments[k].zooms.length === 0), JSON.stringify(lane3));
    // all that is left of them is how close they were; with that put back, the edit is the edit from before the points
    await page.evaluate(([i, j, was]) => edit((pl) => [i, j].forEach((k, n) => Object.assign(pl.segments[k], { zoom: was[n].zoom, zoom_amount: was[n].amount, zoom_x: was[n].x, zooms: was[n].zooms }))), [i, j, was]);
    await saved();
    check('and nothing else of them is left in the edit', (await project()).render_key === keyWas);
  }

  // ---------------------------------------------------------------- photos: a photo becomes a piece that stands still and moves in slowly
  {
    const piece = (i) => page.evaluate((i) => { const s = S.plan.segments[i]; return s && { clip: s.clip_id, start: s.start, end: s.end, zoom: s.zoom, amount: s.zoom_amount, sound: s.keep_audio, photo: !!S.index.clips[s.clip_id].photo }; }, i);
    // how much of the piece's 9:16 window is on screen at second t of the reel: 1 = all of it
    const part = async (t) => { await seek(t); return page.evaluate(() => { const d = S.live.debug(); return d.shown.w / d.window.w; }); };
    await page.keyboard.press('Escape');
    await view('live');
    await tool('media');
    await saved();
    const n0 = await clips(), files0 = await page.locator('.mclip:not(#images)').count(), key0 = (await project()).render_key;
    check('the raw footage tool offers to add photos', (await page.locator('#addclips').count()) === 1 && (await page.locator('#footagefile').getAttribute('accept')).includes('image/jpeg')
      && (await page.locator('.mclip .chip:has-text("תמונה")').count()) === 0);
    await seek(0.5);
    await page.setInputFiles('#footagefile', `${MEDIA}/photo.jpg`);
    await page.waitForFunction((n) => S.plan.segments.length === n + 1, n0, { timeout: 60000 });
    const i = await page.evaluate(() => S.sel.i);
    let s = await piece(i);
    check('an uploaded photo goes into the reel after the playhead, as a piece of 3 seconds with a slow push-in and no sound',
      i === 1 && s.photo && s.start === 0 && s.end === 3 && s.zoom === 'in' && s.amount === 1.12 && s.sound === false && (await toastText()).includes('התמונה נכנסה לסרטון'), JSON.stringify(s));
    const info = await page.evaluate((c) => ({ ...S.project.clip_info[c], frames: S.index.clips[c].frames.length, files: document.querySelectorAll('.mclip:not(#images)').length,
      chips: document.querySelectorAll('.mclip .chip').length }), s.clip);
    check('it is listed with the footage, as a photo', info.file === 'photo.jpg' && info.photo === true && info.duration === 60 && info.display_w === 1200 && info.display_h === 1600
      && info.frames === 1 && info.files === files0 + 1 && (await page.locator('.mclip .chip:has-text("תמונה")').count()) === 1, JSON.stringify(info));
    await liveReady();
    const t0 = await startOf(i);
    const seen = [await part(t0 + 0.05), await part(t0 + 1.5), await part(t0 + 2.9)];
    check('the live view shows the photo moving in slowly: all of it at first, 112% at the end',
      Math.abs(seen[0] - 1) < 0.01 && Math.abs(seen[1] - 1 / Math.sqrt(1.12)) < 0.01 && Math.abs(seen[2] - 1 / 1.12) < 0.01, JSON.stringify(seen));
    // the green square of the photo is where it should be in the live picture (the photo fills the height; 9:16 of a 3:4 picture is its middle 3/4)
    await seek(t0 + 0.05);
    const px = await liveColours([[(0.7 - 0.125) / 0.75, 0.35], [0.15, 0.2], [0.15, 0.8]]);
    check('and it is the photo that is on screen', px[0][1] > 200 && px[0][0] < 80 && px[1][0] > 150 && px[1][2] < 110 && Math.abs(px[2][0] - px[2][2]) < 25, JSON.stringify(px));
    await shot('13g-photo');

    // ---- the piece of a photo: how long it stays, instead of a beginning, an end and a pace
    check('a photo piece asks how long it stays on screen, and has no speed and nothing to play',
      (await page.locator('#photolen input').inputValue()) === '3.0' && (await page.locator('#photonote').count()) === 1 && (await page.locator('[data-f="speed"]').count()) === 0
      && (await page.locator('button:has-text("ניגון הקטע")').count()) === 0);
    await page.fill('#photolen input', '4.5');
    await page.locator('#photolen input').blur();
    await page.waitForFunction((i) => S.plan.segments[i].end === 4.5, i);
    check('typing a length makes the piece that long', (await piece(i)).start === 0 && (await piece(i)).end === 4.5);
    await page.keyboard.press('Control+KeyZ');
    check('and ⌘Z brings back the 3 seconds', (await piece(i)).end === 3);
    await page.fill('#photolen input', '25');
    await page.locator('#photolen input').blur();
    await page.waitForFunction((i) => S.plan.segments[i].end === 25, i);
    const long = [await part(t0 + 0.05), await part(t0 + 24.9)];
    check('a photo can stay for up to a minute, moving in all the while', (await page.locator('#photolen').innerText()).includes('עד 60') && Math.abs(long[0] - 1) < 0.01 && Math.abs(long[1] - 1 / 1.12) < 0.01, JSON.stringify(long));
    await page.keyboard.press('Control+KeyZ');
    check('and ⌘Z brings back the 3 seconds again', (await piece(i)).end === 3);
    // the look tool moves it another way
    await page.locator('.tclip').nth(i).click();
    await tool('look');
    await page.click('.tbody .segc button:has-text("התרחקות איטית")');
    await saved();
    let pr = await project();
    check('the zoom of a photo is chosen in the look tool like any zoom, and saved', pr.plan.segments[i].zoom === 'out' && pr.plan.segments[i].zoom_amount === 1.12 && pr.render_key !== key0);
    const out = [await part(t0 + 0.05), await part(t0 + 2.9)];
    check('a slow pull-out starts close and ends on the whole photo', Math.abs(out[0] - 1 / 1.12) < 0.01 && Math.abs(out[1] - 1) < 0.01, JSON.stringify(out));

    // ---- a click on the photo in the footage puts it in again; over the picture it is a layer like any footage
    await tool('media');
    await page.click('#addwhere .segc button:has-text("לסרטון, כקטע")');   // the layers part of this run left "over the picture" chosen
    await seek(t0 + 1);
    await page.locator('.mclip:has(.chip:has-text("תמונה")) .mframe').first().click();
    await page.waitForFunction((n) => S.plan.segments.length === n + 2, n0);
    const again = await piece(i + 1);
    check('a click on the photo in the footage puts another piece of it in, moving in slowly', again.photo && again.end - again.start === 3 && again.zoom === 'in' && again.amount === 1.12, JSON.stringify(again));
    await page.keyboard.press('Control+KeyZ');
    const layers0 = await page.evaluate(() => S.plan.layers.length);
    await page.click('#addwhere .segc button:has-text("מעל התמונה")');
    await page.locator('.mclip:has(.chip:has-text("תמונה")) .mframe').first().click();
    await page.waitForFunction((n) => S.plan.layers.length === n + 1, layers0);
    const lay = await page.evaluate(() => { const L = S.plan.layers[S.plan.layers.length - 1]; return { kind: L.kind, clip: L.clip_id, len: L.end - L.start }; });
    check('and with "over the picture" chosen it is laid over the reel', lay.kind === 'clip' && lay.clip === s.clip && lay.len === 3 && (await clips()) === n0 + 1, JSON.stringify(lay));
    await page.keyboard.press('Control+KeyZ');
    await page.click('#addwhere .segc button:has-text("לסרטון, כקטע")');
    check('one ⌘Z takes the layer off', (await page.evaluate(() => S.plan.layers.length)) === layers0);

    // ---- the video is made with the photo, moving as the live view shows it
    await saved();
    await page.evaluate(() => doRender(true));
    await idle();
    pr = await project();
    const url = `${pr.outputs.preview.url}?v=${pr.outputs.preview.mtime}`;
    await view('live');
    await seek(t0 + 0.2);
    const nearLive = await liveColours(), nearFile = await fileColours(url, t0 + 0.2);
    await seek(t0 + 2.8);
    const farLive = await liveColours(), farFile = await fileColours(url, t0 + 2.8);
    check('the rendered video is fresh and shows the photo as the live view does, close at first', pr.outputs.preview.key === pr.render_key && apart(nearLive, nearFile) < 8, `${apart(nearLive, nearFile).toFixed(1)} levels apart`);
    check('and on the whole photo at the end of the pull-out', apart(farLive, farFile) < 8 && apart(nearFile, farFile) > 5 && apart(nearLive, farFile) > apart(nearLive, nearFile) + 2,
      `${apart(farLive, farFile).toFixed(1)} levels apart; the two moments of the video: ${apart(nearFile, farFile).toFixed(1)}`);

    // ---- Claude knows what a photo is: one it puts in without a word about its zoom moves in slowly
    await page.locator('.tclip').nth(i).click();
    await page.keyboard.press('Delete');
    await saved();
    check('with its piece deleted the photo stays in the footage, out of the reel', (await clips()) === n0 && (await project()).render_key === key0
      && (await page.evaluate(() => Object.values(S.index.clips).filter((c) => c.photo).length)) === 1, JSON.stringify([await clips(), n0, (await project()).render_key, key0, errs]));
    await tool('chat');
    await page.fill('.composer textarea', 'תכניס גם את התמונה מהחופשה בסוף');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.ai:has-text("את התמונה בסוף")', { timeout: 60000 });
    await page.waitForFunction((n) => S.plan.segments.length === n + 1, n0, { timeout: 20000 });
    const theirs = await piece(n0);
    check('Claude, told which clip is a photo, puts it in, and it moves in slowly though Claude said nothing about a zoom',
      (await page.locator('.msg.ai').last().innerText()).includes('הכנסתי את התמונה בסוף') && theirs.photo && theirs.clip === s.clip && theirs.end === 2.5 && theirs.zoom === 'in' && theirs.amount === 1.12, JSON.stringify(theirs));
    // out again: the reel is the reel from before the photo
    await page.keyboard.press('Escape');
    await view('live');
    await page.locator('.tclip').nth(n0).click();
    await page.keyboard.press('Delete');
    await saved();
    check('and with that piece deleted the edit is what it was', (await clips()) === n0 && (await project()).render_key === key0);
  }

  // ---------------------------------------------------------------- more footage while the reel is edited: a video is looked through, and joins the list
  {
    await page.keyboard.press('Escape');
    await view('live');
    await tool('media');
    await page.click('#addwhere .segc button:has-text("לסרטון, כקטע")');
    await saved();
    const n0 = await clips(), files0 = await page.evaluate(() => Object.keys(S.index.clips).length), key0 = (await project()).render_key;
    const before = await page.evaluate(() => JSON.stringify(S.plan));
    check('the raw footage tool takes videos and photos', (await page.locator('#addclips').innerText()).includes('הוספת חומר גלם') && (await page.locator('#footagefile').getAttribute('accept')).includes('video/'));
    await page.setInputFiles('#footagefile', `${MEDIA}/v.mp4`);
    await page.waitForFunction(() => S.job && S.job.kind === 'footage', null, { timeout: 30000 });
    const during = await page.evaluate(() => ({ status: S.job.status, pill: (document.querySelector('.jobpill') || {}).innerText || '', off: document.querySelector('#addclips').disabled, note: document.querySelector('#addfootage').innerText }));
    check('a video that is added is looked through as a job, and the tool says the edit can go on meanwhile',
      during.status === 'running' && during.pill.includes('מנתח את החומר החדש') && during.off && during.note.includes('אפשר להמשיך לערוך'), JSON.stringify(during));
    await page.waitForFunction((n) => S.index && Object.keys(S.index.clips).length === n + 1 && !(S.job && S.job.status === 'running'), files0, { timeout: 120000 });
    await page.waitForTimeout(400);
    const cid = await page.evaluate(() => Object.keys(S.index.clips).slice(-1)[0]);
    const got = await page.evaluate((cid) => ({ file: S.index.clips[cid].file, frames: S.index.clips[cid].frames.length, info: S.project.clip_info[cid], tool: S.tool,
      toast: document.querySelector('#toast').innerText, rows: document.querySelectorAll('.mclip:not(#images)').length, same: JSON.stringify(S.plan) }), cid);
    check('when the work is done the video is in the footage with its pictures, and the edit is what it was',
      /^v_\d+\.mp4$/.test(got.file) && got.frames > 1 && !!got.info && got.info.duration === 6 && got.info.photo === false && got.tool === 'media' && got.toast.includes('החומר החדש נוסף')
      && got.rows === files0 + 1 && got.same === before && (await project()).render_key === key0, JSON.stringify({ ...got, same: got.same === before }));
    // a piece of it goes into the reel like a piece of any footage, and the live view plays it
    await seek(0.5);
    await page.locator('.mclip').filter({ hasText: got.file }).locator('.mframe').first().click();
    await page.waitForFunction((n) => S.plan.segments.length === n + 1, n0);
    const i = await page.evaluate(() => S.sel.i);
    await page.waitForFunction((cid) => S.liveSrc && S.liveSrc.clips[cid] && S.liveSrc.clips[cid].ready, cid, { timeout: 120000 });
    await liveReady();
    await seek((await startOf(i)) + 0.3);
    const lv = await live();
    check('a piece is taken from it like from any footage, and the live view plays it', (await page.evaluate((i) => S.plan.segments[i].clip_id, i)) === cid
      && lv.late.length > 0 && lv.late.every((x) => x !== null && Math.abs(x) < 0.05), JSON.stringify(lv.late));
    await shot('13h-footage');
    await page.keyboard.press('Control+KeyZ');
    await saved();
    check('⌘Z takes the piece out, and the video stays in the footage', (await clips()) === n0 && (await project()).render_key === key0 && (await page.evaluate((cid) => !!S.index.clips[cid], cid)));
    // Claude is given the new footage with the rest
    await tool('chat');
    await page.fill('.composer textarea', 'תשלב בסוף קטע מהחומר החדש');
    await page.keyboard.press('Enter');
    await page.waitForSelector(`.msg.ai:has-text("הוספתי בסוף קטע מ-${cid}")`, { timeout: 60000 });
    await page.waitForFunction((n) => S.plan.segments.length === n + 1, n0, { timeout: 20000 });
    check('Claude is given the new footage with the rest, and can use it', (await page.evaluate(() => S.plan.segments[S.plan.segments.length - 1].clip_id)) === cid);
    await page.keyboard.press('Escape');
    await view('live');
    await page.locator('.tclip').nth(n0).click();
    await page.keyboard.press('Delete');
    await saved();
    check('and with that piece deleted the edit is what it was', (await clips()) === n0 && (await project()).render_key === key0);
  }

  // ---------------------------------------------------------------- the numbers after publishing: a screenshot, a CSV, learning
  await page.click('#btnperf');
  await page.waitForSelector('#perfpanel');
  check('nothing lies over the numbers panel (a click anywhere on it lands on it, not on a handle under the top bar)', await onTop('#perfpanel'));
  check('the numbers have a button at the top of the reel', (await page.locator('#perfpanel #shotdrop').count()) === 1
    && (await page.locator('[data-k="perf-skip_rate"]').count()) === 1 && (await page.locator('[data-k="perf-published_len_s"]').getAttribute('placeholder')).includes('בכלי'));
  await page.setInputFiles('#shotfile', `${MEDIA}/photo.jpg`);
  await page.waitForSelector('#readnote', { timeout: 30000 });
  const perfVal = (k) => page.locator(`[data-k="perf-${k}"]`).inputValue();
  check('Claude reads the numbers off a screenshot of the insights, and they wait to be checked', (await perfVal('skip_rate')) === '31.5'
    && (await perfVal('views')) === '12340' && (await perfVal('published_len_s')) === '9.2' && (await page.locator('#perfpanel .field.filled').count()) === 9,
    `${await perfVal('skip_rate')} ${await page.locator('#perfpanel .field.filled').count()}`);
  await page.fill('[data-k="perf-skip_rate"]', '30');      // the creator fixes a number before it is saved
  await page.click('#saveperf');
  await page.waitForSelector('#toast:has-text("נשמרו")');
  p = await project();
  check('what the creator checked is saved', p.performance.skip_rate === 30 && p.performance.published_len_s === 9.2 && p.performance.views === 12340, JSON.stringify(p.performance));
  await page.setInputFiles('#csvfile', `${MEDIA}/posts.csv`);
  await page.waitForSelector('.csvlist .line');
  check('the CSV rows are offered', (await page.locator('.csvlist .line').count()) === 2);
  await page.locator('.csvlist .line').first().click();
  check('numbers from the CSV filled the form', (await perfVal('views')) === '12340' && (await perfVal('avg_watch_s')) === '7' && (await perfVal('skip_rate')) === '30');
  await page.click('#saveperf');
  await page.waitForSelector('#toast:has-text("נשמרו")');
  await page.keyboard.press('Escape');
  check('Esc closes the panel', (await page.locator('#perfpanel').count()) === 0);
  await page.click('#btnperf');
  await page.click('#learn');
  await page.waitForSelector('#toast:has-text("התעדכן")', { timeout: 60000 });
  await page.click('#btnperf');
  await page.click('#learn');
  await page.waitForSelector('#toast:has-text("כבר למדתי")', { timeout: 60000 });
  check('learning twice from the same evidence asks Claude once', true);
  await tool('post');
  check('the polish has no numbers of its own any more', (await page.locator('[data-k="perf-views"]').count()) === 0);
  await page.click('#mkexport');
  await page.waitForSelector('#dlexport', { timeout: 240000 });
  const zip = await page.request.get(BASE + (await page.locator('#dlexport').getAttribute('href')));
  check('export bundle downloads', zip.ok() && (await zip.body()).length > 10000, `${(await zip.body()).length} bytes`);
  await shot('12-post');

  // ---------------------------------------------------------------- final render
  await page.click('#btnrender');
  await idle();
  await page.waitForTimeout(800);
  p = await project();
  check('final render is ready and matches the edit', !!p.outputs.final && p.outputs.final.key === p.render_key && (await page.locator('a[download$=".mp4"]').count()) > 0);
  check('the viewer shows the exported video', (await page.evaluate(() => S.view)) === 'file' && ((await page.locator('#player').getAttribute('src')) || '').includes(p.outputs.final.url));
  await shot('13-final');

  // ---------------------------------------------------------------- to CapCut: the rough cut and its subtitles, in one click
  check('"to CapCut" is the main button of a reel, and the export of the finished video stands beside it',
    (await page.locator('#btncapcut.primary').count()) === 1 && (await page.locator('#btnrender.primary').count()) === 0);
  await page.click('#btncapcut');
  await idle();
  await page.waitForSelector('#cappanel', { timeout: 30000 });
  p = await project();
  const cc = p.outputs.capcut, ccs = p.outputs.capcut_srt;
  check('one click makes the rough cut and its subtitles, and their panel opens', !!cc && !!ccs && cc.key === p.capcut_key
    && ccs.name === cc.name.replace(/\.mp4$/, '.srt') && (await page.locator('#cappanel').innerText()).includes('מוכנים'), JSON.stringify([cc, ccs]));
  await shot('13b-capcut');
  const ccMeta = await page.evaluate((url) => new Promise((ok) => {
    const v = document.createElement('video');
    // let go of the file once it is read: a video left half loaded keeps one of the browser's six connections to the app
    const done = (r) => { v.removeAttribute('src'); v.load(); ok(r); };
    v.preload = 'metadata'; v.onloadedmetadata = () => done({ d: v.duration, w: v.videoWidth, h: v.videoHeight }); v.onerror = () => done(null); v.src = url;
  }), cc.url);
  const cutLen = p.plan.segments.reduce((a, s) => a + (s.end - s.start), 0);
  check('the rough cut is upright, with every piece whole, at normal speed and cut to cut', !!ccMeta && ccMeta.w === 1080 && ccMeta.h === 1920
    && Math.abs(ccMeta.d - cutLen) < 0.06, `${JSON.stringify(ccMeta)} vs ${cutLen.toFixed(3)} (the polished reel: ${p.duration.toFixed(3)})`);
  const srtText = await (await page.request.get(BASE + ccs.url)).text();
  const blocks = srtText.split('\r\n\r\n').filter(Boolean);
  const srtOk = blocks.every((b, i) => new RegExp(`^${i + 1}\\r\\n\\d\\d:\\d\\d:\\d\\d,\\d{3} --> \\d\\d:\\d\\d:\\d\\d,\\d{3}\\r\\n\u200f[^\\r\\n]+\u200f$`).test(b));
  const lastEnd = blocks.length ? blocks[blocks.length - 1].split('\r\n')[1].split(' --> ')[1].split(/[:,]/).map(Number) : [0, 0, 0, 0];
  check('the subtitles are a SubRip file of the speech, each line right to left, none past the end', blocks.length > 0 && srtOk
    && !srtText.replace(/\r\n/g, '').includes('\n') && lastEnd[0] * 3600 + lastEnd[1] * 60 + lastEnd[2] + lastEnd[3] / 1000 <= ccMeta.d + 0.05,
    JSON.stringify(srtText.slice(0, 160)));
  check('nothing lies over the CapCut panel (a click anywhere on it lands on it, not on a handle under the top bar)', await onTop('#cappanel'));
  const [openResp] = await Promise.all([page.waitForResponse((r) => r.url().endsWith('/capcut/open')), page.click('#capopen')]);
  const opened = await openResp.json();
  if (!opened.opened) await page.waitForSelector('#toast:has-text("הקבצים נמצאים ב")');
  check('"open the folder" opens it on the computer, or says where it is', opened.folder.endsWith('/לקאפקאט')
    && (opened.opened || (await toastText()).includes(opened.folder)), JSON.stringify(opened));
  await page.keyboard.press('Escape');
  check('Esc closes the panel', (await page.locator('#cappanel').count()) === 0);
  // a change on the polish tab leaves the files up to date; a decision does not
  await page.click('#tog-cc');
  await saved();
  check('a change on the polish tab: the files for CapCut are still up to date', (await project()).capcut_key === cc.key
    && (await page.locator('#capdot').evaluate((e) => e.hidden)));
  await page.click('#tog-cc');
  await saved();
  await page.click('#tab-decide');
  await page.waitForSelector('#dec .dp');
  const ccRow = await page.locator('#dec .dp.in[data-clip="c1"]').first().evaluate((e) => ({ clip: e.dataset.clip, start: +e.dataset.start, end: +e.dataset.end }));
  await page.locator(`#dec .dp.in[data-clip="c1"][data-start="${ccRow.start}"]`).click();
  await decided();
  await page.waitForTimeout(300);
  check('a decision: the button says the files are out of date', (await project()).capcut_key !== cc.key
    && !(await page.locator('#capdot').evaluate((e) => e.hidden)));
  await page.click('#btncapcut');
  await page.waitForSelector('#cappanel #capremake');
  check('and its panel says the edit changed since', (await page.locator('#cappanel').innerText()).includes('העריכה השתנתה'));
  await page.click('#capremake');
  await idle();
  await page.waitForSelector('#cappanel', { timeout: 30000 });
  p = await project();
  check('made again, under a new name: the files a CapCut project may use are kept', p.outputs.capcut.name === cc.name.replace(/\.mp4$/, ' 2.mp4')
    && p.outputs.capcut.key === p.capcut_key && (await page.request.get(BASE + cc.url)).ok(), p.outputs.capcut.name);
  await page.keyboard.press('Escape');
  // and the piece back in, for what follows
  await page.evaluate((r) => [...document.querySelectorAll('#dec .dp.out')].find((e) => e.dataset.clip === r.clip
    && +e.dataset.start <= r.start + 0.01 && +e.dataset.end >= r.start + 0.05).click(), ccRow);
  await decided();

  // ---------------------------------------------------------------- style page
  await page.click('a:has-text("הסגנון שלי")');
  await page.waitForSelector('#learnedcard');
  const learnedRows = () => page.locator('#learnedcard .rule.learned').evaluateAll((els) => els.map((e) => ({ text: e.querySelector('input').value,
    count: (e.querySelector('.chip.count') || {}).textContent || '' })));
  let LR = await learnedRows();
  check('what was learned shows with how many reels agree with it, and from where', LR.length === 1 && LR[0].text === 'לפתוח בתוצאה, לא בהקדמה'
    && LR[0].count.includes('1 מתוך 1') && LR[0].count.includes('מהתיקונים שלך'), JSON.stringify(LR));
  check('a rule whose reels Claude made up is not there', !(await page.locator('.page').innerText()).includes('ממוצאת'));
  check('what the numbers suggest is a hypothesis until there are 15 reels with numbers', (await page.locator('#hypcard .rule.hyp').count()) === 1
    && (await page.locator('#perfcount').innerText()).includes('1 רילים עם מספרים, מתוך 15'), await page.locator('#perfcount').innerText());
  check('and a hypothesis is not given to Claude', !(await get('/api/profile')).rules.some((r) => r.text.includes('אחוז הדילוג')));
  await page.locator('#hypcard [data-k="adopt"]').click();
  await page.waitForSelector('#minecard .rule.mine');
  check('a hypothesis the creator agrees with becomes their own rule', (await page.locator('#minecard .rule.mine input').first().inputValue()).includes('אחוז הדילוג')
    && (await page.locator('#hypcard .rule.hyp').count()) === 0);
  check('the brand kit shows on the style page', (await page.locator('.capprev').count()) === 1);
  await page.fill('#minecard input[placeholder^="כלל"]', 'בלי מוזיקה ברקע כשאני מדבר');
  await page.click('#addrule');
  await page.click('#saveprofile');
  await page.waitForTimeout(500);
  const prof = await get('/api/profile');
  check('my own rules are kept, and so is the brand kit', prof.rules.filter((r) => r.source === 'user').length === 2 && !!prof.brand
    && prof.rules.some((r) => r.source === 'learned' && r.support === 1 && r.of === 1), JSON.stringify(prof.rules));
  // the videos already published: no folder dialog on this computer, so the path is pasted; each video is measured, then learned from
  await page.click('#pubpick');
  await page.waitForSelector('#pubpath');
  await page.fill('#pubpath', MEDIA);
  await page.click('#pubgo');
  await page.waitForSelector('#toast:has-text("התעדכן מהסרטונים")', { timeout: 180000 });
  const pubRows = await page.locator('#pubcard .prow[data-file]').evaluateAll((els) => els.map((e) => ({ file: e.dataset.file, text: e.innerText.replace(/\n/g, ' '),
    img: !!e.querySelector('img') })));
  check('the published videos are measured: length, cuts, how much is speech, and what is said first', pubRows.length === 2
    && pubRows.every((r) => r.img) && pubRows.some((r) => r.file === 'h.mp4' && r.text.includes('״שלום לכולם')) && pubRows.some((r) => r.file === 'v.mp4' && r.text.includes('0%')),
    JSON.stringify(pubRows));
  const pubData = await get('/api/published');
  check('Claude looked at their openings once, and its words are kept', pubData.videos.every((v) => v.opening_look === 'פנים מול המצלמה'), JSON.stringify(pubData.videos));
  LR = await learnedRows();
  check('and what they teach is learned, counted in published videos', LR.some((r) => r.text.startsWith('שוטים קצרים') && r.count.includes('1 מתוך 2')
    && r.count.includes('סרטונים') && r.count.includes('מהסרטונים שפרסמת')), JSON.stringify(LR));
  await page.click('#pubrefresh');
  await page.waitForFunction(() => !document.querySelector('#pubjob') && !document.querySelector('#pubrefresh[disabled]'), null, { timeout: 60000 });
  check('a second look measures nothing again', (await page.locator('#pubcard .prow[data-file]').count()) === 2);
  // the video types: a part renamed, one added and moved up, one made optional; a type added; one back to its default
  const review = page.locator('.ttype[data-type="review"]');
  await review.locator('.tthead').click();
  await review.locator('[data-part="2"] [data-k="pname"]').fill('מה אהבתי');
  await review.locator('[data-k="addpart"]').click();
  await review.locator('[data-part="5"] [data-k="pname"]').fill('מחיר');
  await review.locator('[data-part="5"] [data-k="pabout"]').fill('כמה זה עולה');
  await review.locator('[data-part="5"] button[title="להזיז למעלה"]').click();
  await review.locator('[data-part="1"] [data-k="preq"]').uncheck();
  await page.click('#addtype');
  await page.locator('.ttype.open [data-k="tname"]').fill('ולוג');
  await page.click('#savetypes');
  await page.waitForSelector('#toast:has-text("הסוגים נשמרו")');
  let T = (await get('/api/templates')).templates;
  const rv = T.find((t) => t.key === 'review');
  check('the types are edited and saved', JSON.stringify(rv.parts.map((x) => x.name)) === '["פתיחה","מה זה","מה אהבתי","מה פחות טוב","מחיר","שורה תחתונה"]'
    && rv.parts[4].about === 'כמה זה עולה' && rv.parts[1].required === false && T.length === 5 && T[4].name === 'ולוג', JSON.stringify(T.map((t) => [t.name, t.parts.map((x) => x.name)])));
  await page.locator('.ttype[data-type="review"] .tthead').click();
  await page.locator('.ttype[data-type="review"] [data-k="reset"]').click();
  await page.locator('.ttype:has-text("ולוג") .tthead').click();
  await page.locator('.ttype.open [data-k="deltype"]').click();   // the page says yes to the question
  await page.click('#savetypes');
  await page.waitForSelector('#toast:has-text("הסוגים נשמרו")');
  T = (await get('/api/templates')).templates;
  check('a type goes back to its default, and a type can be deleted', T.length === 4
    && JSON.stringify(T.find((t) => t.key === 'review')) === JSON.stringify((await get('/api/templates')).defaults[0]), JSON.stringify(T.map((t) => t.name)));
  const bad = await page.request.put(BASE + '/api/templates', { data: { templates: [{ key: 'x', name: 'x', parts: [] }] } });
  check('a type without parts is refused', bad.status() === 400);
  await shot('14-style');
  // back to where the style page was opened from; types that were not saved are asked about first
  check('the style page leads back to the reel it was opened from', (await page.locator('#navback').innerText()).includes('חזרה לריל'),
    await page.locator('#navback').innerText());
  await page.locator('.ttype[data-type="tips"] .tthead').click();
  await page.locator('.ttype.open [data-k="tname"]').fill('טיפים!');
  let asked = '';
  page.once('dialog', (d) => { asked = d.message(); });   // (the page says yes to it)
  await page.click('#navback');
  await page.waitForSelector('#dec .dp');
  check('back on the reel, after a question about the types not saved', (await page.evaluate(() => location.hash)) === `#/p/${NAME}` && asked.includes('לא נשמרו'), asked);
  check('which stay as they were saved', (await get('/api/templates')).templates[1].name === 'טיפים');
  check('a reel leads back to the list of reels', (await page.locator('#navhome').getAttribute('href')) === '#/');
  await page.click('#navhome');
  await page.waitForSelector('.pcard');
  await page.waitForSelector('#types .pick.on');
  check('the form remembers the type picked last', (await page.locator('#types .pick.on').innerText()) === 'טיפים');
  // a screenshot of the insights dropped on the reel's card: the reel opens, with the numbers read and waiting to be checked
  check('a reel with numbers says so on its card', (await page.locator(`.pcard[data-name="${NAME}"] .chip:has-text("יש מספרים")`).count()) === 1);
  const jpg = require('fs').readFileSync(`${MEDIA}/photo.jpg`).toString('base64');
  await page.evaluate(({ name, jpg }) => {
    const bytes = Uint8Array.from(atob(jpg), (c) => c.charCodeAt(0));
    const dt = new DataTransfer();
    dt.items.add(new File([bytes], 'insights.jpg', { type: 'image/jpeg' }));
    const card = document.querySelector(`.pcard[data-name="${name}"]`);
    card.dispatchEvent(new DragEvent('dragover', { dataTransfer: dt, bubbles: true, cancelable: true }));
    card.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
  }, { name: NAME, jpg });
  await page.waitForSelector('#readnote', { timeout: 30000 });
  check('a screenshot dropped on a reel card opens the reel with its numbers read', (await page.evaluate(() => location.hash)) === `#/p/${NAME}`
    && (await page.locator('[data-k="perf-skip_rate"]').inputValue()) === '31.5');
  await page.keyboard.press('Escape');
  await page.click('#navhome');
  await page.waitForSelector('.pcard');
  await page.click('a:has-text("הסגנון שלי")');
  await page.waitForSelector('#navback');
  check('from the list, the style page leads back to the list', (await page.locator('#navback').innerText()).includes('חזרה לרילים שלי'));
  await page.goBack();
  await page.waitForSelector('.startform');
  check("and the browser's back button goes back too", (await page.evaluate(() => location.hash)) !== '#/style');

  // ---------------------------------------------------------------- the windows can be resized, the timeline most of all
  await page.goto(`${BASE}/#/p/${NAME}`);
  await page.waitForSelector('#dec .dp');
  check('a reel opens on its decisions', (await page.locator('#tab-decide.on').count()) === 1);
  // the reel's type can be changed: without one there are no parts, and each piece says its part in the story again
  await page.waitForSelector('#pstrip select option[value="tips"]', { state: 'attached' });
  await page.selectOption('#pstrip select', '');
  await page.waitForFunction(() => !S.project.video_type && !document.querySelector('#pstrip .ppart'));
  check('a reel without a type: no parts above the list', (await get(`/api/projects/${NAME}`)).video_type === null);
  const tags = await page.locator('#dec .dp.in .why .tag').allInnerTexts();
  check('and the pieces say their part in the story', tags.length > 0 && await page.evaluate((t) => t.every((x) => Object.values(ROLES).includes(x) || x === 'מעל התמונה'), tags),
    JSON.stringify(tags));
  await page.selectOption('#pstrip select', 'tips');
  await page.waitForSelector('#pstrip .ppart[data-part="פתיחה"]');
  check('and back to tips, with its parts as they were', (await get(`/api/projects/${NAME}`)).video_type.key === 'tips'
    && (await page.locator('#pstrip .ppart.has').count()) >= 2);
  await page.click('#tab-polish');
  await page.waitForSelector('.tclip');
  const size = (sel) => page.evaluate((q) => { const r = document.querySelector(q).getBoundingClientRect(); return [r.width, r.height]; }, sel);
  const pull = async (sel, mx, my) => {
    const b = await page.locator(sel).boundingBox(), x = b.x + b.width / 2, y = b.y + b.height / 2;
    await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + mx, y + my, { steps: 6 }); await page.mouse.up();
    await page.waitForTimeout(250);
  };
  const [, tl0] = await size('#tl'), [, lane0] = await size('.track.h-sound'), [, pic0] = await size('.track.h-video'), [panel0] = await size('#panel');
  await pull('.rz-tl', 0, -220);
  check('dragging its upper border makes the timeline taller', Math.abs((await size('#tl'))[1] - tl0 - 220) < 4, `${tl0} -> ${(await size('#tl'))[1]}`);
  const [, lane1] = await size('.track.h-sound'), [, pic1] = await size('.track.h-video');
  check('the extra height goes to the lanes, the sound lane most of all', lane1 > lane0 + 90 && pic1 > pic0 + 50 && lane1 - lane0 > pic1 - pic0, `sound ${lane0} -> ${lane1}, picture ${pic0} -> ${pic1}`);
  await pull('.rz-panel', -90, 0);
  check('the tools panel can be made wider', Math.abs((await size('#panel'))[0] - panel0 - 90) < 4, `${panel0} -> ${(await size('#panel'))[0]}`);
  const [view0] = await size('#viewer');
  await pull('.rz-viewer', -60, 0);
  check('and so can the viewer', Math.abs((await size('#viewer'))[0] - view0 - 60) < 4, `${view0} -> ${(await size('#viewer'))[0]}`);
  await shot('15-tall-timeline');
  await page.reload();
  await page.click('#tab-polish');
  await page.waitForSelector('.tclip');
  check('the sizes are remembered', Math.abs((await size('#tl'))[1] - tl0 - 220) < 4 && Math.abs((await size('#panel'))[0] - panel0 - 90) < 4);
  for (const k of ['tl', 'panel', 'viewer']) { await page.dblclick(`.rz-${k}`); await page.waitForTimeout(150); }
  check('a double click on a border puts it back', Math.abs((await size('#tl'))[1] - tl0) < 2 && Math.abs((await size('#panel'))[0] - panel0) < 2 && Math.abs((await size('#viewer'))[0] - view0) < 2);
  await page.click('#cmd-tall');
  await page.waitForTimeout(200);
  check('the button on the timeline makes it tall in one click', (await size('#tl'))[1] > tl0 + 150, `${(await size('#tl'))[1]}`);
  await page.click('#cmd-tall');
  await page.waitForTimeout(200);
  check('and back', Math.abs((await size('#tl'))[1] - tl0) < 2);

  // ---------------------------------------------------------------- a text is put anywhere in the picture, and styled on its own
  {
    await liveReady();
    const texts = () => page.evaluate(() => S.plan.overlays);
    const rectOf = (i) => page.evaluate((i) => S.live.textRect(i), i);
    const frameOf = () => page.evaluate(() => { const a = document.querySelector('#txbox').getBoundingClientRect(), b = document.querySelector('.phone.live').getBoundingClientRect(); return { x: (a.left + a.width / 2 - b.left) / b.width, y: (a.top + a.height / 2 - b.top) / b.height, w: a.width / b.width, h: a.height / b.height }; });
    const near = (a, b, d = 0.012) => !!a && !!b && ['x', 'y', 'w', 'h'].every((k) => Math.abs(a[k] - b[k]) < d);
    await page.evaluate(() => setPlayhead(5.0));
    await tool('text');
    check('no frame is on the live view while no text is selected', (await page.locator('#txbox').count()) === 0);
    await page.click('#addtext');
    await page.waitForTimeout(400);
    const n = (await texts()).length - 1, phone = await page.locator('.phone.live').boundingBox();
    let o = (await texts())[n], r0 = await rectOf(n);
    check('a new text is shown at once, with a frame around it on the live view',
      o.x === null && o.y === null && o.size === 1 && !!r0 && Math.abs(r0.x - 0.5) < 0.01 && r0.y < 0.3 && near(await frameOf(), r0) && (await page.evaluate(() => S.playhead)) > o.start + 0.2, JSON.stringify(r0));
    check('the styling of one text stays folded away until it is used', !(await page.locator('#ovmore').evaluate((el) => el.open)));
    await pull('#txbox', -40, 150);
    o = (await texts())[n];
    let r = await rectOf(n);
    check('dragging the frame puts the text where it is dropped', Math.abs(o.x - (r0.x - 40 / phone.width)) < 0.012 && Math.abs(o.y - (r0.y + 150 / phone.height)) < 0.012 && near(r, { ...r0, x: o.x, y: o.y }) && near(await frameOf(), r),
      JSON.stringify([o.x, o.y, r]));
    await page.keyboard.press('Control+KeyZ');
    check('one ⌘Z puts it back in its usual place', (await texts())[n].x === null && near(await rectOf(n), r0));
    await page.keyboard.press('Control+Shift+KeyZ');
    await pull('#txbox .c.br', 22, 12);
    const big = (await texts())[n], rBig = await rectOf(n);
    check('dragging a corner of the frame makes its letters larger', big.size > 1.15 && big.size <= 3 && rBig.h > r.h * 1.1 && Math.abs(rBig.x - big.x) < 0.01 && rBig.x - rBig.w / 2 > 0, JSON.stringify([big.size, rBig]));
    // colours of its own, from the tool
    check('once a text is styled, its styling is open in the tool', await page.locator('#ovmore').evaluate((el) => el.open));
    await page.click('[data-f="ovbg"] button:has-text("צבע")');
    await page.waitForTimeout(200);
    await page.fill('input[data-k="ovbox"]', '#ff50c0');
    await page.waitForTimeout(200);
    await page.fill('input[data-k="ovcolor"]', '#101010');
    await page.waitForTimeout(300);
    o = (await texts())[n];
    const look = await page.evaluate((n) => { const el = [...document.querySelectorAll('.lv-ov')].find((x) => !x.hidden), sp = el.querySelector('span'); return [getComputedStyle(el).color, getComputedStyle(sp).backgroundColor]; }, n);
    check('letters and background take the colours picked for this text', o.color === '#101010' && o.box === '#FF50C0' && look[0] === 'rgb(16, 16, 16)' && look[1] === 'rgb(255, 80, 192)', JSON.stringify([o.color, o.box, look]));
    await saved();
    await shot('15b-free-text');
    // the rendered video has the text in the same place, as large, on the same box
    const tText = await page.evaluate(() => S.playhead);
    r = await rectOf(n);
    await page.evaluate(() => doRender(true));
    await idle();
    p = await project();
    const inFile = await page.evaluate(async ({ url, t }) => {
      const v = document.createElement('video');
      v.muted = true; v.preload = 'auto'; v.src = url;
      await new Promise((res, rej) => { v.onloadeddata = res; v.onerror = () => rej(new Error('cannot load ' + url)); });
      await new Promise((res) => { v.onseeked = res; v.currentTime = t + 1 / 60; });
      await new Promise((res) => setTimeout(res, 150));
      const c = document.createElement('canvas');
      c.width = 540; c.height = 960;
      const g = c.getContext('2d', { willReadFrequently: true });
      g.drawImage(v, 0, 0, c.width, c.height);
      v.removeAttribute('src'); v.load();
      const d = g.getImageData(0, 0, 540, 960).data;
      let l = 1e9, top = 1e9, rt = -1, b = -1, count = 0;   // the box in the text's own pink, which nothing else in the picture has
      for (let y = 0; y < 960; y++) for (let x = 0; x < 540; x++) { const k = (y * 540 + x) * 4; if (d[k] > 200 && d[k + 1] > 40 && d[k + 1] < 125 && d[k + 2] > 150 && d[k + 2] < 235) { count++; l = Math.min(l, x); rt = Math.max(rt, x); top = Math.min(top, y); b = Math.max(b, y); } }
      return { count, x: (l + rt + 1) / 1080, y: (top + b + 1) / 1920, w: (rt - l + 1) / 540, h: (b - top + 1) / 960 };
    }, { url: `${p.outputs.preview.url}?v=${p.outputs.preview.mtime}`, t: tText });
    check('the rendered video has the text in the same place, as large', p.outputs.preview.key === p.render_key && inFile.count > 1500 && near(inFile, r), JSON.stringify([r, inFile]));
    // back to a fixed place, and back to the look of its style
    await view('live');
    await page.waitForTimeout(300);
    await page.click('[data-f="ovpos"] button:has-text("באמצע")');
    await page.waitForTimeout(300);
    o = (await texts())[n]; r = await rectOf(n);
    check('choosing a fixed place lets go of the place it was dragged to', o.x === null && o.y === null && o.position === 'center' && Math.abs(r.x - 0.5) < 0.01 && Math.abs(r.y - 0.5) < 0.01, JSON.stringify(r));
    await page.click('#ovreset');
    await page.waitForTimeout(300);
    o = (await texts())[n];
    check('and one button gives it back the look of its style', o.size === 1 && o.color === null && o.box === null && (await page.locator('#ovreset').count()) === 0);
    await page.keyboard.press('Delete');
    await page.waitForTimeout(300);
    check('the frame goes with the text', (await texts()).length === n && (await page.locator('#txbox').count()) === 0);
  }

  // ---------------------------------------------------------------- "bottom" is low in the frame, and the subtitles keep clear of it
  await liveReady();
  await page.evaluate(() => edit((pl) => {
    pl.overlays = [{ text: 'עקבו לעוד\nטיפים כאלה', start: 0, end: RC.totalDur(pl), position: 'bottom', style: 'cta', animation: 'none' }];
    pl.captions = true;
  }));
  await page.evaluate(() => putSettings({ style: { ...S.project.style, position: 'bottom', size: 84, max_words: 3, box: false } }).then(() => refreshMeta()).then(() => syncLive()));
  const spokenAt = await page.evaluate(() => { const w = RC.outputWords(S.plan, S.index.clips); return w.length ? w[0].start + 0.05 : null; });
  await seek(spokenAt);
  const place = await page.evaluate(() => {
    const frame = document.querySelector('.lv').getBoundingClientRect(), rel = (el) => { const r = el.getBoundingClientRect(); return [(r.top - frame.top) / frame.height, (r.bottom - frame.top) / frame.height]; };
    return { text: rel(document.querySelector('.lv-ov.at-bottom')), cap: rel(document.querySelector('.lv-cap > span')), shift: S.live.debug().caption.shift };
  });
  check('a text at the bottom sits low in the frame', Math.abs(place.text[1] - 1520 / 1920) < 0.01 && place.text[0] > 0.68, JSON.stringify(place.text));
  check('the subtitle moved up, clear of the text', place.shift > 10 && place.cap[1] < place.text[0], JSON.stringify(place));
  await shot('16-bottom-text');

  // ---------------------------------------------------------------- the server refuses other websites
  const foreign = await page.request.post(`${BASE}/api/projects/${NAME}/render`, { data: {}, headers: { Origin: 'https://example.com' } });
  check('a request from another website is refused', foreign.status() === 403, `status ${foreign.status()}`);

  check('no errors in the browser console', errs.length === 0, JSON.stringify(errs));
  console.log(fails.length ? `\nFAILED (${fails.length}): ${fails.join(' | ')}` : '\nALL PASSED');
  await browser.close();
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error('FAIL', e); process.exit(1); });
