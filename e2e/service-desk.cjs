// The Service Desk against a running demo: an operator asks, the team is told, answers and solves it. About half a minute.
//   node e2e/service-desk.cjs [http://localhost:8000] [screenshot-dir]
const { chromium } = require('playwright');
const BASE = process.argv[2] || 'http://localhost:8000', OUT = process.argv[3], t0 = Date.now(), title = `C-301 is loud ${t0 % 1e6}`;
const ok = (m) => console.log(`ok   ${((Date.now() - t0) / 1000).toFixed(0).padStart(3)}s  ${m}`);
const must = (c, m) => { if (!c) throw new Error(m); };
(async () => {
  const b = await chromium.launch(), errs = [];
  const enter = async (role, opts = {}) => {
    const p = await (await b.newContext({ viewport: { width: 1360, height: 900 }, ...opts })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`));
    await p.goto(BASE + '/login'); await p.getByLabel('Email').fill(`${role}@demo.example.com`); await p.getByLabel('Password').fill('demo-operations-2026');
    await p.getByRole('button', { name: 'Sign in', exact: true }).click(); await p.waitForURL('**/app'); return p;
  };
  const shot = async (p, n) => OUT && p.screenshot({ path: `${OUT}/${n}.png` });
  const btn = (p, n) => p.getByRole('button', { name: n, exact: true });
  const say = async (p, t) => { await p.getByRole('textbox', { name: 'Message' }).fill(t); await btn(p, 'Send').click(); await p.getByRole('log').getByText(t).waitFor(); };
  const unread = (p) => p.getByRole('button', { name: /^Notifications, / }).getAttribute('aria-label').then((x) => parseInt(x.split(' ')[1]));
  try {
    const [op, eng, adm, view] = await Promise.all([enter('operator'), enter('engineer'), enter('admin'), enter('viewer')]);
    must(!(await btn(view, 'Ask for help').count()), 'a viewer is offered Ask for help'); ok('four people signed in');
    const before = [await unread(eng), await unread(adm)];

    // Ask from the machine's own page, with a photo
    const png = await op.screenshot({ type: 'jpeg' });
    await op.goto(BASE + '/app/devices'); await op.getByRole('link', { name: /C-301/ }).first().click(); await op.getByRole('heading', { level: 1, name: /C-301/ }).waitFor();
    await btn(op, 'Ask for help').click(); const d = op.getByRole('dialog');
    must(await d.getByLabel('Machine', { exact: true }).evaluate((s) => new Promise((r) => { const f = () => (s.selectedOptions[0]?.text.startsWith('C-301') ? r(true) : setTimeout(f, 100)); f(); })), 'the machine is not filled in');
    await d.getByLabel('What is wrong?').fill(title); await d.getByLabel('Details (optional)').fill('A grinding sound since the morning.'); await d.getByRole('checkbox').check();
    await d.getByLabel('Photo file').setInputFiles({ name: 'panel.jpg', mimeType: 'image/jpeg', buffer: png }); await d.getByText('panel.jpg').waitFor(); await shot(op, '1-ask');
    const asked = Date.now(); await btn(op, 'Send to the team').click(); await op.waitForURL(/\/app\/service\/[0-9a-f]{32}/);
    await Promise.all([[eng, before[0]], [adm, before[1]]].map(([p, n]) => p.waitForFunction((n) => parseInt(document.querySelector('.bell button').getAttribute('aria-label').split(' ')[1]) > n, n)));
    ok(`engineer and administrator were both notified on screen within ${((Date.now() - asked) / 1000).toFixed(1)} s`);
    await op.getByRole('log').getByRole('img').waitFor(); await op.getByText(/\d (person was|people were) notified/).waitFor(); await op.waitForTimeout(400); await shot(op, '2-asked');

    // The engineer opens it from the bell; the administrator tries to take it a moment too late
    await eng.getByRole('button', { name: /^Notifications, / }).click(); await shot(eng, '3-bell'); await eng.getByRole('link', { name: /Urgent: .* asks for help \(C-301\)/ }).first().click(); await eng.getByRole('heading', { level: 1, name: title }).waitFor();
    const url = eng.url(); await adm.goto(url); await view.goto(url); await view.getByText('can read this conversation but not write').waitFor();
    await adm.route('**/take', async (r) => { await btn(eng, 'Take this').click(); await eng.getByText('is helping with this').waitFor(); await r.continue(); }, { times: 1 });
    await btn(adm, 'Take this').click(); await adm.getByText(/has just taken this request/).waitFor(); ok('only one person can take it, and the other is told who did');
    await op.getByRole('log').getByText(/is helping with this/).waitFor(); await eng.getByText('Oil temperature').waitFor(); await eng.getByRole('link', { name: /compressor/i }).first().waitFor();

    // Chat, live both ways
    let t = Date.now(); await eng.getByLabel('I need an answer').isDisabled(); await eng.getByRole('textbox', { name: 'Message' }).fill('Is the fan turning?'); await eng.getByLabel('I need an answer').check(); await eng.keyboard.press('Tab'); await btn(eng, 'Send').click();
    await op.getByRole('log').getByText('Is the fan turning?').waitFor(); ok(`an answer reaches the operator in ${((Date.now() - t) / 1000).toFixed(1)} s without a refresh`); await op.locator('.pagehead').getByText('Waiting for operator').waitFor();
    await op.getByRole('textbox', { name: 'Message' }).fill('No, it is stopped'); await op.keyboard.press('Shift+Enter'); await op.keyboard.type('and hot.'); await op.keyboard.press('Enter');
    await eng.getByRole('log').getByText('No, it is stopped').waitFor(); await eng.waitForTimeout(500); await shot(eng, '4-chat');
    await eng.getByLabel('Photo file').setInputFiles({ name: 'x.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('not a photo') }); await eng.getByRole('textbox', { name: 'Message' }).fill('See this'); await btn(eng, 'Send').click();
    await eng.getByText('This file is not a photo').waitFor(); must(await eng.getByRole('textbox', { name: 'Message' }).inputValue() === 'See this', 'the words were lost'); await btn(eng, 'Remove x.jpg').click(); await btn(eng, 'Send').click(); await op.getByRole('log').getByText('See this').waitFor(); ok('a file that is not a photo is refused and the words are kept');
    await say(op, '<img src=x onerror=alert(1)>'); must(!(await op.locator('.msg img[src=x]').count()), 'a message was run as a page');

    // Solve, not solved, solved, confirmed
    const solve = async (x) => { await btn(eng, 'Mark as solved').click(); await eng.getByLabel('What solved it?').fill(x); await btn(eng.getByRole('dialog'), 'Mark as solved').click(); };
    await solve('Restarted the fan.'); await btn(op, 'Still not working').click(); await op.getByLabel('What is still wrong?').fill('It stopped again.'); await btn(op.getByRole('dialog'), 'Reopen').click();
    await eng.getByRole('log').getByText('It stopped again.').waitFor(); await solve('Replaced the fan relay.'); await btn(op, 'It works now').waitFor(); await op.waitForTimeout(300); await shot(op, '5-solved');
    await btn(op, 'It works now').click(); await btn(op, 'Yes, close it').click(); await eng.getByText('confirmed that it works').waitFor(); await eng.getByText('This request is closed. Reopen it to write again.').waitFor(); ok('solved, reopened, solved again and confirmed by the operator');

    await op.goto(BASE + '/app/service?status=closed'); await op.getByRole('searchbox', { name: /Search requests/ }).fill('fan relay'); await op.getByRole('link', { name: title }).waitFor(); await shot(op, '6-list'); ok('the solution can be found later');
    await adm.goto(BASE + '/app/settings/organization'); await adm.getByLabel('Urgent requests, after (minutes)').fill('4'); await btn(adm, 'Save settings').click(); await adm.getByText('Settings saved').waitFor(); await adm.reload(); must(await adm.getByLabel('Urgent requests, after (minutes)').inputValue() === '4', 'reminder time not saved'); await adm.getByLabel('Urgent requests, after (minutes)').fill('5'); await btn(adm, 'Save settings').click(); await adm.getByText('Settings saved').waitFor(); ok('administrators set the reminder times');

    const ph = await enter('operator', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    for (const [u, n] of [['/app/service?status=all', '7-phone-list'], [new URL(url).pathname, '8-phone-chat']]) { await ph.goto(BASE + u); await ph.getByText(title).first().waitFor(); await ph.waitForTimeout(500); must(await ph.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${n} scrolls sideways`); await shot(ph, n); }
    await btn(ph, 'Ask for help').click(); await ph.getByLabel('What is wrong?').waitFor(); await shot(ph, '9-phone-ask'); ok('fits a phone');
    must(!errs.length, errs.join('\n')); console.log('PASS');
  } catch (e) { console.log('FAIL', e.message, errs); if (OUT) for (const [i, c] of b.contexts().entries()) for (const p of c.pages()) await p.screenshot({ path: `${OUT}/fail-${i}.png` }); process.exitCode = 1; } finally { await b.close(); }
})();
