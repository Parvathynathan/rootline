// Live Insights against a running demo stack: push speed, a failure as it unfolds, a dropped connection, phone layout. About three minutes.
//   node e2e/live-insights.cjs [http://localhost:8000] [screenshot-dir]
const { chromium } = require('playwright');
const BASE = process.argv[2] || 'http://localhost:8000', OUT = process.argv[3], t0 = Date.now();
const ok = (m) => console.log(`ok   ${((Date.now() - t0) / 1000).toFixed(0).padStart(3)}s  ${m}`);
const must = (c, m) => { if (!c) throw new Error(m); };
(async () => {
  const b = await chromium.launch(), errs = [];
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } }), p = await ctx.newPage();
  p.setDefaultTimeout(12000); let watch = true;
  const shot = async (n) => OUT && p.screenshot({ path: `${OUT}/${n}.png`, fullPage: true });
  try {
    await p.goto(BASE + '/login'); await p.getByLabel('Email').fill('operator@demo.example.com'); await p.getByLabel('Password').fill('demo-operations-2026');
    await p.getByRole('button', { name: 'Sign in', exact: true }).click(); await p.waitForURL('**/app');
    p.on('pageerror', (e) => errs.push(e.message)); p.on('console', (m) => watch && m.type() === 'error' && errs.push(m.text()));
    await p.getByRole('link', { name: 'Live Insights' }).click(); await p.getByText('Live', { exact: true }).waitFor(); ok('the live connection opens');
    const card = (id) => p.getByRole('article', { name: new RegExp('^' + id) });
    await card('P-117').getByText('Healthy').waitFor(); await p.waitForTimeout(1500); await shot('1-normal');

    const org = (await (await p.request.get(BASE + '/api/auth/me')).json()).organizations[0].id;
    const delays = await p.evaluate(async (org) => {
      const r = (await fetch('/api/live', { headers: { 'X-Org-Id': org } })).body.getReader(), dec = new TextDecoder(), out = [], end = Date.now() + 20000;
      for (let rest = ''; Date.now() < end;) { const { value } = await r.read(); const parts = (rest + dec.decode(value, { stream: true })).split('\n\n'); rest = parts.pop();
        for (const x of parts) if (x.startsWith('data: ')) for (const d of Object.values(JSON.parse(x.slice(6)).devices ?? {})) { const v = d.values.flow; if (v) out.push(Date.now() - v.ts); } }
      r.cancel(); return out.sort((a, b) => a - b); }, org);
    must(delays.length > 20, 'too few pushes'); const mid = delays[delays.length >> 1], p95 = delays[Math.floor(delays.length * .95)]; ok(`pump reading reaches the browser in ${mid} ms typically, ${p95} ms at worst 5% (${delays.length} readings)`); must(p95 < 4000, 'too slow');
    const flow = card('P-117').locator('.livereading').filter({ hasText: 'Flow' }).locator('b.num'); const seen = new Set(); for (let i = 0; i < 40; i++) { seen.add(await flow.innerText()); await p.waitForTimeout(250); } must(seen.size >= 4, `number changed ${seen.size} times in 10 s`); ok(`the number on screen changed ${seen.size} times in 10 s`);

    await p.getByRole('button', { name: 'Trigger a failure' }).click(); await p.getByRole('dialog').getByRole('listitem').filter({ hasText: 'P-117' }).getByRole('button').click(); const began = Date.now();
    const feed = p.locator('.panel').filter({ has: p.getByRole('heading', { name: 'Right now' }) });
    await feed.getByText(/P-117/).first().waitFor({ timeout: 90000 }); ok(`first insight ${((Date.now() - began) / 1000).toFixed(0)} s in: ${(await feed.getByRole('listitem').first().innerText()).replace(/\s+/g, ' ')}`); await shot('2-unusual');
    await card('P-117').getByText('Act now').waitFor({ timeout: 90000 }); await feed.getByText('nobody has acknowledged it').waitFor(); ok(`incident on screen ${((Date.now() - began) / 1000).toFixed(0)} s in`);
    must((await p.getByRole('article').first().getAttribute('aria-label')).startsWith('P-117'), 'worst machine is not first'); await p.waitForTimeout(6000); await shot('3-failure');
    const why = (await card('P-117').locator('.why').innerText()).split('\n'), score = +(await card('P-117').locator('.gauge text').textContent()), lost = why.reduce((a, x) => a + +(x.match(/−(\d+)/)?.[1] ?? 0), 0); must(score === Math.max(0, 100 - lost), `score ${score} does not match reasons ${lost}`); ok(`health ${score}, explained by: ${why.join('; ')}`);

    watch = false; await p.evaluate(() => { const f = window.fetch; window.__f = f; window.fetch = (u, o) => String(u).includes('/api/live') ? Promise.reject(new Error('down')) : f(u, o); Object.defineProperty(document, 'hidden', { value: true, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); Object.defineProperty(document, 'hidden', { value: false, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); });
    await p.getByText('Refreshing every few seconds').waitFor(); const v1 = await flow.innerText(); await p.waitForTimeout(8000); must(await flow.innerText() !== v1, 'numbers froze without the stream'); ok('without the stream it says so and keeps refreshing');
    await p.evaluate(() => { window.fetch = window.__f; }); await p.getByText('Live', { exact: true }).waitFor({ timeout: 20000 }); watch = true; ok('it reconnects by itself');

    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(800); must(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'scrolls sideways on a phone'); await shot('4-phone'); ok('phone layout fits');
    must(!errs.length, 'browser errors: ' + errs.join(' | ')); console.log('PASS');
  } catch (e) { await shot('failed'); console.log('FAIL', e.message, errs); process.exitCode = 1; } finally { await b.close(); }
})();
