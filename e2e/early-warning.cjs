// Drives an early warning end to end against a running demo stack: slow failure, warning, notification, limit reached, outcome.
//   node e2e/early-warning.cjs [http://localhost:8000] [screenshot-dir]     Takes about eight minutes, because the failure is slow.
const { chromium } = require('playwright');
const BASE = process.argv[2] || 'http://localhost:8000', OUT = process.argv[3], PW = 'demo-operations-2026', t0 = Date.now();
const ok = (m) => console.log(`ok   ${((Date.now() - t0) / 1000).toFixed(0).padStart(3)}s  ${m}`);
const must = (c, m) => { if (!c) throw new Error(m); };
(async () => {
  const b = await chromium.launch(), errs = [];
  const p = await (await b.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  p.setDefaultTimeout(12000);
  const shot = async (n) => OUT && p.screenshot({ path: `${OUT}/${n}.png`, fullPage: true });
  try {
    await p.goto(BASE + '/login'); await p.getByLabel('Email').fill('engineer@demo.example.com'); await p.getByLabel('Password').fill(PW);
    await p.getByRole('button', { name: 'Sign in', exact: true }).click(); await p.waitForURL('**/app');
    p.on('pageerror', (e) => errs.push(e.message)); p.on('console', (m) => m.type() === 'error' && errs.push(m.text()));
    const org = (await (await p.request.get(BASE + '/api/auth/me')).json()).organizations[0].id, h = { 'X-Org-Id': org };
    const get = async (u) => (await p.request.get(BASE + '/api' + u, { headers: h })).json();

    // A workspace from before this feature has limits but no early warnings. One button adds them.
    for (const r of (await get('/rules')).filter((r) => r.kind === 'forecast')) await p.request.delete(`${BASE}/api/rules/${r.id}`, { headers: h });
    await p.goto(BASE + '/app/monitoring/rules'); await p.getByText('Get warned before a limit is reached.').waitFor(); await shot('1-offer');
    await p.getByRole('button', { name: 'Add early warnings' }).click(); await p.getByText(/early warnings? added/).waitFor();
    await p.getByText('Get warned before a limit is reached.').waitFor({ state: 'detached' }); ok('early warnings added from the existing limits'); await shot('2-rules');
    await p.getByRole('row').filter({ hasText: 'Early warning: Compressor oil' }).getByRole('button', { name: 'Edit' }).click();
    must(await p.getByLabel('Judge the trend over (minutes)').inputValue() === '10', 'trend minutes wrong'); await shot('3-form');
    await p.getByRole('button', { name: 'Save rule' }).click(); await p.getByText('Rule saved').waitFor(); ok('rule edits and saves');

    await p.getByRole('button', { name: 'Trigger a failure' }).click();
    await p.getByRole('dialog').getByRole('listitem').filter({ hasText: 'slowly overheats' }).getByRole('button').click(); const began = Date.now(); ok('slow failure triggered');
    await p.goto(BASE + '/app');
    const panel = p.locator('.panel').filter({ has: p.getByRole('heading', { name: 'Early warnings' }) });
    await panel.getByText('C-301').waitFor({ timeout: 240000 }); const warned = Date.now(); ok(`warned after ${((warned - began) / 1000).toFixed(0)} s: ${(await panel.innerText()).replace(/\s+/g, ' ')}`); await shot('4-overview');
    const w = (await get('/overview')).early_warnings.items[0]; must(!w.incident, 'should come before any incident');
    await p.getByRole('button', { name: /^Notifications, [1-9]/ }).click(); await p.getByText('Early warning: C-301').first().waitFor(); ok('people were notified'); await shot('5-notified'); await p.keyboard.press('Escape');
    await panel.getByRole('link', { name: /C-301/ }).click(); await p.getByText('The dotted line shows where it is heading.').waitFor(); await p.locator('.charts svg').first().waitFor(); await p.waitForTimeout(1500); await shot('6-device'); ok('device page shows where the reading is heading');
    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(800); await shot('7-phone-device'); await p.goto(BASE + '/app'); await panel.waitFor(); await shot('8-phone-overview');
    must(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'page scrolls sideways on a phone'); await p.setViewportSize({ width: 1440, height: 900 });

    let a; for (let i = 0; i < 220; i++) { await p.waitForTimeout(2000); a = (await get(`/alerts?device_id=${w.device.id}&limit=50`)).items.find((x) => x.id === w.id); if (a.state !== 'active') break; }
    must(a.observed.outcome === 'reached', `outcome was ${a.observed.outcome}`);
    const hit = +new Date(a.cleared_at); ok(`limit reached ${((hit - warned) / 1000).toFixed(0)} s after the warning; the first estimate was off by ${Math.abs((a.observed.first_eta_ms - hit) / 1000).toFixed(0)} s`);
    let inc; for (let i = 0; i < 30 && !inc; i++) { await p.waitForTimeout(2000); inc = (await get(`/incidents?device_id=${w.device.id}&status=active`)).items[0]; }
    must(inc, 'no incident'); const full = await get(`/incidents/${inc.id}`); must(full.alerts.some((x) => x.kind === 'forecast'), 'warning is not part of the incident'); ok(`${inc.ref} opened and includes the early warning`);
    await p.goto(BASE + '/app/monitoring/alerts?state=cleared'); await p.getByText(/The limit was reached .* after this warning/).first().waitFor(); await shot('9-outcome'); ok('the outcome is recorded');
    must(!errs.length, 'browser errors: ' + errs.join(' | ')); console.log('PASS');
  } catch (e) { await shot('failed'); console.log('FAIL', e.message, errs); process.exitCode = 1; } finally { await b.close(); }
})();
