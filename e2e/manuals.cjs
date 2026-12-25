// Manuals against a running demo: add, search, open the page, then a failure whose report quotes it. About two and a half minutes.
//   node e2e/manuals.cjs [http://localhost:8000] [screenshot-dir]
const { chromium } = require('playwright');
const BASE = process.argv[2] || 'http://localhost:8000', OUT = process.argv[3], t0 = Date.now();
const ok = (m) => console.log(`ok   ${((Date.now() - t0) / 1000).toFixed(0).padStart(3)}s  ${m}`);
const must = (c, m) => { if (!c) throw new Error(m); };
(async () => {
  const b = await chromium.launch(), errs = [], p = await (await b.newContext({ viewport: { width: 1360, height: 900 }, acceptDownloads: true })).newPage();
  p.setDefaultTimeout(15000); const shot = async (n) => OUT && p.screenshot({ path: `${OUT}/${n}.png`, fullPage: true });
  const btn = (n) => p.getByRole('button', { name: n, exact: true }), d = p.getByRole('dialog'), title = `Test guide ${Date.now()}`;
  const fits = async (n) => must(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${n} scrolls sideways on a phone`);
  try {
    await p.goto(BASE + '/login'); await p.getByLabel('Email').fill('engineer@demo.example.com'); await p.getByLabel('Password').fill('demo-operations-2026');
    await btn('Sign in').click(); await p.waitForURL('**/app'); p.on('pageerror', (e) => errs.push(e.message));
    await p.getByRole('link', { name: 'Manuals', exact: true }).click(); await p.getByText('3 manuals').waitFor(); await shot('1-list');
    // A one-page PDF made here, so the test needs no file.
    await p.setContent('<h1>Alarm ZX-900</h1><p>The widget sprocket has slipped. Tighten the sprocket screw to 12 Nm.</p>'); const pdf = await p.pdf({ format: 'A4' });
    await p.goto(BASE + '/app/manuals'); await btn('Add manual').click();
    await d.getByLabel('PDF file').setInputFiles({ name: 'notes.pdf', mimeType: 'application/pdf', buffer: Buffer.from('not a pdf') }); await btn('Add manual').last().click(); await d.getByText('This file is not a PDF.').waitFor(); ok('a file that is not a PDF is refused, with the reason');
    await d.getByLabel('PDF file').setInputFiles({ name: 'guide.pdf', mimeType: 'application/pdf', buffer: pdf }); await d.getByLabel('Title').fill(title); await d.getByRole('checkbox', { name: /^P-117/ }).check(); await shot('2-add'); await btn('Add manual').last().click(); await d.waitFor({ state: 'detached' });
    await p.getByRole('searchbox', { name: /alarm code/ }).fill('zx-900'); await p.getByRole('link', { name: `${title}, page 1` }).waitFor(); await p.locator('.quote').getByText(/12 Nm/).waitFor(); ok('the new manual is searchable at once');
    await p.getByRole('searchbox', { name: /alarm code/ }).fill('clean the strainer'); await p.getByText('5.2 Cleaning the suction strainer').first().waitFor(); await shot('3-search');
    await p.locator('.list').first().getByRole('link').first().click(); await p.getByRole('img', { name: /quoted passage is highlighted/ }).waitFor(); await p.waitForTimeout(400); await shot('4-page'); ok('a result opens its page with the passage highlighted');
    await btn('Next page').click(); await p.getByText('Page 14 of 14').waitFor(); const [dl] = await Promise.all([p.waitForEvent('download'), btn('Download PDF').click()]); must(dl.suggestedFilename().endsWith('.pdf'), 'no PDF'); ok('paging and download work');

    await btn('Trigger a failure').click(); const began = Date.now(); await d.getByRole('listitem').filter({ hasText: 'P-117' }).getByRole('button').click(); await d.waitFor({ state: 'detached' });
    const org = (await (await p.request.get(BASE + '/api/auth/me')).json()).organizations[0].id, get = async (u) => (await p.request.get(BASE + '/api' + u, { headers: { 'X-Org-Id': org } })).json();
    let rep; while (!rep && Date.now() - began < 170000) { await p.waitForTimeout(1500); rep = (await get('/reports?limit=5')).items.find((r) => +new Date(r.created_at) > began && r.device.external_id === 'P-117'); }
    must(rep, 'no report'); await p.goto(`${BASE}/app/reports/${rep.id}`); await p.getByRole('heading', { name: 'What the manual says' }).waitFor();
    const text = await p.locator('.doc').innerText(); must(/4\.\d Alarm (STRAINER_DP_HIGH|CAVITATION)/.test(text), 'the alarm page is not quoted'); must(!text.includes(title), 'an unrelated manual was quoted'); await shot('5-report'); ok(`report ${rep.ref} quotes the manual ${((Date.now() - began) / 1000).toFixed(0)} s after the fault began`);
    const link = p.locator('.doc').getByRole('link', { name: /, page \d+/ }).first(), where = await link.innerText(); await link.click(); await p.getByRole('img', { name: /quoted passage is highlighted/ }).waitFor(); ok(`its link opens the page (${where})`);
    await p.goto(`${BASE}/app/investigations/${rep.investigation_id}`); await p.getByRole('heading', { name: 'What the manual says' }).waitFor(); await shot('6-investigation');
    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(400); await fits('the investigation'); await p.goto(`${BASE}/app/reports/${rep.id}`); await p.getByRole('heading', { name: 'What the manual says' }).waitFor(); await fits('the report'); await p.goto(BASE + '/app/manuals'); await p.getByText('4 manuals').waitFor(); await fits('the list');
    await p.getByRole('link', { name: title }).click(); await p.getByRole('img', { name: /^Page 1/ }).waitFor(); await fits('the page view'); await shot('7-phone'); ok('phone layout fits');
    await btn('Delete').click(); await btn('Delete manual').click(); await p.getByText('3 manuals').waitFor(); ok('test manual deleted');
    must(!errs.length, errs.join(' | ')); console.log('PASS');
  } catch (e) { await shot('failed').catch(() => {}); console.log('FAIL', e.message, errs); process.exitCode = 1; } finally { await b.close(); }
})();
