// The definition of done, driven through the browser against a running demo stack.
//   npm i playwright && npx playwright install chromium && node e2e/flow.cjs [http://localhost:8000] [screenshot-dir]
const { chromium } = require('playwright');
const BASE = process.argv[2] || 'http://localhost:8000', OUT = process.argv[3], PW = 'demo-operations-2026';
const TAG = 'E2E-' + Date.now().toString(36).slice(-5).toUpperCase(), t0 = Date.now();
const ok = (m) => console.log(`ok   ${((Date.now() - t0) / 1000).toFixed(0).padStart(3)}s  ${m}`);
const must = (c, m) => { if (!c) throw new Error(m); };
(async () => {
  const b = await chromium.launch(), errs = [];
  const open = async (who) => {
    const p = await (await b.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true, deviceScaleFactor: 2 })).newPage();
    p.setDefaultTimeout(12000);
    let signedIn = false; // the first session check answers 401 by design
    p.on('pageerror', (e) => errs.push(`${who}: ${e.message}`)); p.on('console', (m) => signedIn && m.type() === 'error' && errs.push(`${who}: ${m.text()}`));
    await p.goto(BASE + '/login'); await p.getByLabel('Email').fill(`${who}@demo.example.com`); await p.getByLabel('Password').fill(PW);
    await p.getByRole('button', { name: 'Sign in', exact: true }).click(); await p.waitForURL('**/app'); signedIn = true; return p;
  };
  const shot = async (p, n) => OUT && p.screenshot({ path: `${OUT}/${n}.png` });
  let p, q;
  try {
    p = await open('engineer'); ok('engineer signed in');
    const org = (await (await p.request.get(BASE + '/api/auth/me')).json()).organizations[0].id, get = async (u) => (await p.request.get(BASE + '/api' + u, { headers: { 'X-Org-Id': org } })).json();
    let dev = process.env.RESUME; // a device id from an earlier run: skips registration and the wait for the failure
    if (!dev) {
    // 1. register a device by discovery
    await p.goto(BASE + '/app/devices/new'); await p.getByLabel('Device ID').fill(TAG); await p.getByLabel('Name', { exact: true }).fill('Commissioning test motor');
    await p.getByLabel('Type', { exact: true }).fill('motor'); await p.getByLabel('Integration', { exact: true }).selectOption({ label: 'Packing line PLC' });
    await p.getByLabel('Event source name').fill('M-204'); await p.getByLabel('What happens if it fails').fill('Test line stops.');
    await p.getByRole('button', { name: 'Discover' }).click();
    const dlg = p.getByRole('dialog'); await dlg.getByLabel('Filter readings').fill('M-204'); await dlg.getByRole('checkbox').first().waitFor();
    const boxes = await dlg.getByRole('checkbox').all(); for (const x of boxes) await x.check();
    await shot(p, '01-discover'); await dlg.getByRole('button', { name: /^Add \d+ reading/ }).click();
    await p.getByRole('button', { name: 'Add device' }).click(); await p.waitForURL(/\/app\/devices\/[0-9a-f]{32}/); ok(`${TAG} registered with ${boxes.length} discovered readings`);
    // 2. live telemetry and status
    await p.getByText('Online').first().waitFor({ timeout: 25000 }); ok('device is online with live readings'); await shot(p, '02-device');
    dev = p.url().split('/').pop();
    // 3. trigger the failure
    const reset = p.getByRole('button', { name: 'Reset equipment' });
    if (await reset.count()) { await reset.click(); await p.getByRole('dialog').getByRole('button', { name: /reset/i }).click(); await p.getByRole('dialog').waitFor({ state: 'detached' }); }
    await p.getByRole('button', { name: 'Trigger a failure' }).click();
    await p.getByRole('dialog').getByRole('listitem').filter({ hasText: 'M-204' }).getByRole('button').click(); ok('failure triggered');
    }
    // 4. incident
    let inc; for (let i = 0; i < 80 && !inc; i++) { await p.waitForTimeout(2000); inc = (await get(`/incidents?device_id=${dev}`)).items[0]; }
    must(inc, 'no incident opened'); ok(`${inc.ref} opened: ${inc.title}`);
    // 5. operator follows it in the browser
    q = await open('operator'); await q.getByRole('button', { name: /^Notifications, [1-9]/ }).click(); await q.getByText(inc.ref).first().waitFor(); ok('operator has an unread notification'); await shot(q, '03-notified');
    await q.goto(`${BASE}/app/incidents/${inc.id}`); await q.getByRole('heading', { level: 1 }).waitFor();
    await q.getByRole('link', { name: /Winding temperature reached/ }).first().click(); await q.getByText('Original record').waitFor(); must(/THERMAL_TRIP/.test(await q.getByRole('dialog').innerText()), 'drawer lacks the alarm code'); ok('evidence opens the original device record'); await shot(q, '04-event');
    await q.keyboard.press('Escape'); await q.getByText('Original record').waitFor({ state: 'detached' });
    await q.locator('.charts svg').first().waitFor(); ok('signals around the failure are plotted');
    // 6. investigation and report
    let inv; for (let i = 0; i < 40 && inv?.status !== 'completed'; i++) { await q.waitForTimeout(1500); inv = (await get(`/investigations?incident_id=${inc.id}`)).items.find((x) => x.incident?.id === inc.id); must(inv?.status !== 'failed', 'investigation failed'); }
    must(inv?.status === 'completed', 'investigation did not finish'); ok(`${inv.ref} completed`);
    await q.goto(`${BASE}/app/investigations/${inv.id}`); await q.getByRole('heading', { name: 'Recommended actions' }).waitFor(); const text = await q.locator('main').innerText();
    must(/Built-in rules, no language model/.test(text), 'engine is not disclosed'); must(/[Uu]nknown|not known|missing/.test(text), 'no uncertainty shown'); await shot(q, '05-investigation');
    await q.getByRole('link', { name: /Open report/ }).click(); await q.waitForURL('**/reports/*'); await q.getByRole('heading', { name: 'Recommended next steps' }).waitFor();
    const rep = await q.locator('main').innerText(); must(/Root cause not yet confirmed|not yet confirmed/i.test(rep), 'report does not say the cause is unconfirmed'); must(rep.includes('Test line stops.'), 'impact missing'); await shot(q, '06-report');
    const [dl] = await Promise.all([q.waitForEvent('download'), q.getByRole('link', { name: /PDF/ }).or(q.getByRole('button', { name: /PDF/ })).first().click()]); must(/\.pdf$/.test(dl.suggestedFilename()), 'no pdf'); if (OUT) await dl.saveAs(`${OUT}/report.pdf`); ok('report opened and downloaded as PDF');
    must(/Delivered/.test(await q.locator('main').innerText()), 'no delivery status on the report'); ok('delivery status recorded');
    // 7. acknowledge and resolve
    await q.goto(`${BASE}/app/incidents/${inc.id}`); await q.getByRole('button', { name: 'Acknowledge' }).click(); await q.getByText(`${inc.ref} acknowledged`).first().waitFor(); await shot(q, '07-acknowledged');
    must((await get(`/incidents/${inc.id}`)).status === 'acknowledged', 'not stored as acknowledged'); ok('operator acknowledged it');
    await q.getByRole('button', { name: 'Resolve', exact: true }).click(); const rd = q.getByRole('dialog'); await rd.getByRole('radio').first().check().catch(() => {});
    await rd.getByLabel('Confirmed cause').fill('Test overload'); await rd.getByLabel('Resolution').fill('End-to-end test'); await rd.getByRole('button', { name: /Resolve|Save/ }).last().click();
    await rd.waitFor({ state: 'detached' }); must((await get(`/incidents/${inc.id}`)).status === 'resolved', 'not resolved'); ok('operator resolved it with a confirmed cause');
    // 8. clean up; only administrators may delete
    const adm = await open('admin'); must((await adm.request.delete(`${BASE}/api/devices/${dev}`, { headers: { 'X-Org-Id': org, origin: BASE } })).ok(), 'cleanup failed'); ok('test device removed');
    must(!errs.length, 'browser errors: ' + errs.join(' | ')); console.log('PASS');
  } catch (e) { console.log('FAIL', e.message.slice(0, 900), errs.join(' | ')); for (const [n, x] of [['p', p], ['q', q]]) if (x && OUT) await x.screenshot({ path: `${OUT}/fail-${n}.png` }); process.exitCode = 1; }
  await b.close();
})();
