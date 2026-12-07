/* End-to-end test of the web editor in a real browser, against the fake Claude (mock_claude.py)
   and the fake transcription (launch.py). See tests/README.md for how to run it.

   node tests/e2e/e2e.js <media dir> [screenshots dir] [base url]                              */
const { chromium } = require('playwright');
const MEDIA = process.argv[2];
const SHOTS = process.argv[3] || null;
const BASE = process.argv[4] || 'http://127.0.0.1:8765';
const NAME = 'boker-bayam';

(async () => {
  const browser = await chromium.launch();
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
  const saved = () => page.waitForSelector('#savestate:has-text("נשמר")');
  const toastText = () => page.locator('#toast').innerText();
  const clips = () => page.locator('.tclip').count();

  // ---------------------------------------------------------------- create, analyze, first edit (+ automatic review)
  await page.goto(BASE + '/');
  await page.fill('input[placeholder^="שם"]', NAME);
  await page.fill('textarea', 'רילז על הבוקר שלי בים, מהקפה הראשון ועד הגל הראשון');
  await page.setInputFiles('input[type=file]', [`${MEDIA}/h.mp4`, `${MEDIA}/v.mp4`]);
  await shot('01-home');
  await page.click('button[type=submit]');
  await page.click('button:has-text("נתח את החומר")');
  await page.waitForSelector('button:has-text("צור עריכה"):not([disabled])', { timeout: 120000 });
  await page.click('button:has-text("צור עריכה")');
  await page.waitForSelector('.tclip', { timeout: 180000 });
  await page.waitForTimeout(500);
  let p = await project();
  log('first edit');
  check('the plan dropped the clip that does not exist', (await clips()) === 3, `clips=${await clips()}`);
  check('automatic review answered in the chat', (await page.locator('.msg.ai').count()) === 2 && (await page.locator('.msg.ai .chip:has-text("ביקורת")').count()) === 1);
  check('review fix became its own version', p.versions.length === 2 && p.versions[1].label === 'תיקוני המבקר', JSON.stringify(p.versions.map((v) => v.label)));
  check('review fix is in the plan', p.plan.segments[1].reframe === 'right' && p.plan.overlays[0].text === 'ככה עורכים רילז');
  check('a preview is ready and matches the edit', !!p.outputs.preview && p.outputs.preview.key === p.render_key);
  check('no "edit changed" badge on a fresh preview', (await page.locator('#stale:visible').count()) === 0);
  await shot('02-editor');

  // ---------------------------------------------------------------- silences and filler words, without Claude
  // the fake transcript has an "אה" at the end of shot 1 and a 1.2s pause in the middle of shot 3
  const d0 = p.duration, cta0 = p.plan.overlays[1].start;
  await page.click('.tlbar button:has-text("נקה שקטים")');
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

  // ---------------------------------------------------------------- shot inspector: look, zoom, transition
  await page.locator('.tclip').nth(1).click();
  await page.click('.itabs button:has-text("מראה")');
  await page.click('.look:has-text("חי")');
  await page.click('.segc button:has-text("פאנץ\'")');
  await page.locator('.trb').first().click();
  await page.click('.tr-tile:has-text("עמעום")');
  await saved();
  p = await project();
  check('look, zoom and transition are saved', p.plan.segments[0].transition === 'fade' && p.plan.segments[1].look === 'vivid' && p.plan.segments[1].zoom === 'punch');
  check('badge appears once the edit differs from the preview', (await page.locator('#stale:visible').count()) === 1);
  await shot('04-look-transition');

  // speed buttons are in order
  await page.locator('.tclip').nth(0).click();
  const speeds = await page.locator('.field:has-text("מהירות") .segc button').allInnerTexts();
  check('speed buttons in ascending order', speeds.join(' ') === '0.5× 0.75× 1× 1.25× 1.5× 2×', speeds.join(' '));

  // ---------------------------------------------------------------- trim: texts follow their shots
  const before = (await project()).plan;
  const c0 = await page.locator('.tclip').nth(0).boundingBox();
  await page.mouse.move(c0.x + c0.width - 3, c0.y + c0.height / 2);
  await page.mouse.down(); await page.mouse.move(c0.x + c0.width - 43, c0.y + c0.height / 2, { steps: 6 }); await page.mouse.up();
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
  check('dragging the last shot to the front selects it as shot 1', (await page.locator('.ihead h2').innerText()) === 'שוט 1');
  await page.keyboard.press('Control+KeyZ');

  // ---------------------------------------------------------------- overlays: drag, delete (no leftover highlight)
  const ov = await page.locator('.tov').first().boundingBox();
  await page.mouse.move(ov.x + ov.width / 2, ov.y + 8); await page.mouse.down();
  await page.mouse.move(ov.x + ov.width / 2 + 30, ov.y + 8, { steps: 4 }); await page.mouse.up();
  check('dragging a text opens its inspector', (await page.locator('.ihead h2').innerText()) === 'טקסט על המסך');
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
  await page.click('button:has-text("התאם")');

  // ---------------------------------------------------------------- fix a word of the subtitles
  await page.locator('.tclip').nth(0).click();
  await page.click('.itabs button:has-text("כתוביות")');
  const word = page.locator('.wedit .wd').nth(1);
  const orig = await word.inputValue();
  await word.fill('לכולכם');
  await word.press('Tab');
  await page.waitForSelector('.wedit .wd.changed');
  idx = await get(`/api/projects/${NAME}/index`);
  const w = idx.clips.c1.words.find((x) => x.word === 'לכולכם');
  check('the corrected word is stored, with the original kept', !!w && w.orig === orig, JSON.stringify(w));
  check('the corrected word shows in the subtitle track', (await page.locator('.ccw[title="לכולכם"]').count()) === 1);
  await shot('05-captions-tab');

  // ---------------------------------------------------------------- subtitle style + brand kit
  await page.keyboard.press('Escape');  // leaves the word field
  await page.keyboard.press('Escape');  // deselects the shot: the reel's own settings appear
  await page.click('.capstyle .sugg button:has-text("מילה-מילה")');
  await page.waitForTimeout(600);
  p = await project();
  check('caption preset is saved on the project', p.style.max_words === 1 && p.style.position === 'center' && p.style.size === 112, JSON.stringify(p.style));
  await page.click('button:has-text("שמור כערכת המותג שלי")');
  await page.waitForTimeout(400);
  check('brand kit saved in the profile', ((await get('/api/profile')).brand || {}).size === 112);
  await page.click('.capstyle .sugg button:has-text("קלאסי")');
  await page.waitForTimeout(600);
  await shot('06-caption-style');

  // ---------------------------------------------------------------- music: waveform, beats, cut on the beat
  await page.click('.ptabs button:has-text("הגדרות")');
  await page.setInputFiles('.pbody input[type=file]', `${MEDIA}/music.wav`);
  await page.waitForSelector('.mwave', { timeout: 20000 });
  await page.waitForSelector('.mus:has-text("BPM")', { timeout: 20000 });
  check('tempo of the click track was found', (await page.locator('.mus').innerText()).includes('120 BPM'), await page.locator('.mus').innerText());
  check('clips with sound show a waveform', (await page.locator('.cwave').count()) > 0);
  await page.click('.tlbar button:has-text("יישר לביט")');
  log('beat snap:', await toastText());
  await saved();
  const beat = await page.evaluate(() => {
    const tl = RC.timeline(S.plan), beats = RC.loopBeats(S.music, RC.totalDur(S.plan));
    const cuts = tl.slice(1).map((x, i) => x.start + RC.transAt(S.plan, i) / 2);
    return { cuts: cuts.length, on: cuts.filter((c) => Math.abs(RC.nearest(beats, c) - c) < 0.03).length };
  });
  check('cuts sit on beats of the music', beat.on >= 2, `${beat.on} of ${beat.cuts} cuts`);
  p = await project();
  await shot('07-music-beats');

  // ---------------------------------------------------------------- item tracking: mark the red square, the crop follows it
  const hIdx = p.plan.segments.findIndex((s) => s.clip_id === 'c1');
  await page.locator('.tclip').nth(hIdx).click();
  await page.click('.itabs button:has-text("קליפ")');
  await page.evaluate(() => { const v = document.querySelector('.src video'); v.pause(); v.currentTime = 0; });
  await page.waitForTimeout(300);
  await page.click('button:has-text("סמן פריט למעקב")');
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
  await shot('08-tracking');

  // ---------------------------------------------------------------- preview; what is typed in the chat survives the job
  await page.click('.ptabs button:has-text("שיחה")');
  await page.click('#top button:has-text("תצוגה")');
  await page.fill('.composer textarea', 'טקסט שהתחלתי לכתוב');
  await page.keyboard.press('Enter');
  check('Enter during a job explains instead of doing nothing', (await toastText()).includes('עדיין רץ'), await toastText());
  await idle();
  await page.waitForTimeout(1200);
  check('the draft is still in the box after the job', (await page.locator('.composer textarea').inputValue()) === 'טקסט שהתחלתי לכתוב');
  check('fresh preview: no badge', (await page.locator('#stale:visible').count()) === 0);
  await page.fill('.composer textarea', '');
  await shot('09-preview');

  // ---------------------------------------------------------------- chat: question, change, undo of Claude's change
  await page.fill('.composer textarea', 'מה אפשר לשפר?');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.msg.ai:has-text("רוצה שאעשה")', { timeout: 60000 });
  check('a question changes nothing', (await page.locator('.msg.ai').last().locator('.chip').innerText()) === 'בלי שינוי');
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
  await page.click('.composer button:has-text("3 פתיחות")');
  await page.waitForSelector('.hook', { timeout: 60000 });
  check('three openings are offered', (await page.locator('.hook').count()) === 3);
  await shot('10-hooks');
  await page.locator('.hook').nth(1).locator('button:has-text("החל")').click();
  await page.waitForSelector('.hook.on');
  p = await project();
  check('the chosen opening replaced the first shot', p.plan.segments[0].clip_id === 'c2' && p.plan.segments[0].role === 'hook' && p.hooks.applied === 1,
    JSON.stringify(p.plan.segments.map((s) => s.clip_id + ':' + s.role)));
  check('the old opening text went with the old opening', !p.plan.overlays.some((o) => o.style === 'hook'));

  // ---------------------------------------------------------------- review on request
  await page.click('.composer button:has-text("ביקורת")');
  await page.waitForSelector('.msg.ai:has-text("אין מה לתקן")', { timeout: 240000 });
  await idle();
  const chips = await page.locator('.msg.ai').last().locator('.chip').allInnerTexts();
  check('review without changes says so', chips.join(',') === 'ביקורת,בלי שינוי', chips.join(','));

  // ---------------------------------------------------------------- versions: restoring keeps unsaved manual work as a version
  await page.locator('.tclip').nth(1).click();
  await page.click('.itabs button:has-text("מראה")');
  await page.click('.look:has-text("קר")');
  await saved();
  const vBefore = (await project()).versions.length;
  await page.click('.ptabs button:has-text("גרסאות")');
  await page.locator('.ver button:has-text("שחזר")').last().click();
  await page.waitForSelector('text=שוחזרה');
  await page.waitForTimeout(500);
  p = await project();
  check('restore stored the manual edit first, then the restored version', p.versions.length === vBefore + 2 && p.versions[vBefore].label === 'עריכה ידנית',
    JSON.stringify(p.versions.slice(-2).map((v) => v.label)));
  await shot('11-versions');

  // ---------------------------------------------------------------- post: CSV import, learning, export
  await page.click('.ptabs button:has-text("פוסט")');
  await page.setInputFiles('.pbody input[accept*=".csv"]', `${MEDIA}/posts.csv`);
  await page.waitForSelector('.csvlist .line');
  check('the CSV rows are offered', (await page.locator('.csvlist .line').count()) === 2);
  await page.locator('.csvlist .line').first().click();
  check('numbers from the CSV filled the form', (await page.locator('[data-k="perf-views"]').inputValue()) === '12340' && (await page.locator('[data-k="perf-avg_watch_s"]').inputValue()) === '7');
  await page.click('button:has-text("שמור מספרים")');
  await page.waitForSelector('#toast:has-text("נשמר")');
  await page.click('button:has-text("למד מהתוצאות")');
  await page.waitForSelector('#toast:has-text("פרופיל הסגנון עודכן")', { timeout: 60000 });
  await page.click('button:has-text("למד מהתוצאות")');
  await page.waitForSelector('#toast:has-text("כבר למדתי")', { timeout: 60000 });
  check('learning twice from the same reel is skipped', true);
  await page.click('.pbody button:has-text("ייצא")');
  await page.waitForSelector('a:has-text("הורד ZIP")', { timeout: 240000 });
  const zip = await page.request.get(BASE + (await page.locator('a:has-text("הורד ZIP")').getAttribute('href')));
  check('export bundle downloads', zip.ok() && (await zip.body()).length > 10000, `${(await zip.body()).length} bytes`);
  await shot('12-post');

  // ---------------------------------------------------------------- final render
  await page.click('#top button:has-text("רנדר סופי")');
  await idle();
  await page.waitForTimeout(800);
  p = await project();
  check('final render is ready and matches the edit', !!p.outputs.final && p.outputs.final.key === p.render_key && (await page.locator('a[download$=".mp4"]').count()) > 0);
  await shot('13-final');

  // ---------------------------------------------------------------- style page
  await page.click('a:has-text("הסגנון שלי")');
  await page.waitForSelector('.rule');
  check('learned rules and the brand kit show on the style page', (await page.locator('.rule').count()) === 2 && (await page.locator('.capprev').count()) === 1);
  await page.fill('.card input[placeholder^="הוסף"]', 'בלי מוזיקה ברקע כשאני מדבר');
  await page.click('button:has-text("הוסף")');
  await page.click('button:has-text("שמור")');
  await page.waitForTimeout(500);
  const prof = await get('/api/profile');
  check('my own rule is kept, and so is the brand kit', prof.rules.some((r) => r.source === 'user') && !!prof.brand);
  await shot('14-style');
  await page.goto(BASE + '/');
  await page.waitForSelector('.pcard');

  // ---------------------------------------------------------------- the server refuses other websites
  const foreign = await page.request.post(`${BASE}/api/projects/${NAME}/render`, { data: {}, headers: { Origin: 'https://example.com' } });
  check('a request from another website is refused', foreign.status() === 403, `status ${foreign.status()}`);

  check('no errors in the browser console', errs.length === 0, JSON.stringify(errs));
  console.log(fails.length ? `\nFAILED (${fails.length}): ${fails.join(' | ')}` : '\nALL PASSED');
  await browser.close();
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error('FAIL', e); process.exit(1); });
