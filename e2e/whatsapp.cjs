// WhatsApp alerts from setup to message, against a stand-in for Meta's server. About a minute and a half.
//   ROOTLINE_WHATSAPP_API_URL=http://127.0.0.1:9199/v26.0 ./dev.sh --reset
//   node e2e/whatsapp.cjs [http://localhost:8000] [screenshot-dir]
const { chromium } = require('playwright'), http = require('http');
const BASE = process.argv[2] || 'http://localhost:8000', OUT = process.argv[3], t0 = Date.now(), got = [];
const ok = (m) => console.log(`ok   ${((Date.now() - t0) / 1000).toFixed(0).padStart(3)}s  ${m}`);
const must = (c, m) => { if (!c) throw new Error(m); };
const meta = http.createServer((q, r) => { let b = ''; q.on('data', (x) => (b += x)); q.on('end', () => {
  const good = q.headers.authorization === 'Bearer good-token';
  if (good) got.push(JSON.parse(b));
  r.writeHead(good ? 200 : 401, { 'Content-Type': 'application/json' });
  r.end(JSON.stringify(good ? { messaging_product: 'whatsapp', messages: [{ id: 'wamid.' + got.length, message_status: 'accepted' }] } : { error: { message: 'Error validating access token', code: 190 } }));
}); });
(async () => {
  await new Promise((r) => meta.listen(9199, '127.0.0.1', r));
  const b = await chromium.launch(), errs = [], p = await (await b.newContext({ viewport: { width: 1280, height: 860 } })).newPage();
  p.setDefaultTimeout(12000); const shot = async (n) => OUT && p.screenshot({ path: `${OUT}/${n}.png`, fullPage: true });
  const btn = (n) => p.getByRole('button', { name: n, exact: true }), d = p.getByRole('dialog');
  try {
    await p.goto(BASE + '/login'); await p.getByLabel('Email').fill('admin@demo.example.com'); await p.getByLabel('Password').fill('demo-operations-2026');
    await btn('Sign in').click(); await p.waitForURL('**/app'); p.on('pageerror', (e) => errs.push(e.message));
    await p.goto(BASE + '/app/notifications/channels'); await btn('Add channel').click();
    await d.getByText('What you need from Meta first').click(); await d.getByText(/Severity: \{\{1\}\}/).waitFor(); await p.waitForTimeout(300); await shot('1-setup');
    await d.getByLabel('Name', { exact: true }).fill('Shift phones'); await d.getByLabel('Phone number ID').fill('106540352242922'); await d.getByLabel('Access token').fill('old-token');
    await d.getByLabel('Send to').fill('98765 43210'); await d.getByLabel('These people agreed').check(); await d.getByRole('button', { name: 'Add channel' }).click();
    await d.getByText(/Start with \+ and the country code/).waitFor(); ok('a number without a country code is refused, with the reason');
    await d.getByLabel('Send to').fill('+91 98765 43210\n+91 91234 56789'); await d.getByRole('button', { name: 'Add channel' }).click(); await d.waitFor({ state: 'detached' });
    await btn('Send test').click(); await p.getByText(/paste a new one/).waitFor(); await shot('2-expired'); ok('an expired token is explained');
    await btn('Edit').click(); must((await d.getByLabel('Access token').inputValue()) === '', 'token came back to the browser'); await d.getByLabel('Access token').fill('good-token'); await d.getByLabel('These people agreed').check(); await btn('Save channel').click(); await d.waitFor({ state: 'detached' });
    await btn('Send test').click(); await p.getByText(/WhatsApp accepted it for 2/).waitFor(); must(got.length === 2, `${got.length} test messages`); await shot('3-tested'); ok('after replacing the token, the test reaches both numbers');

    await p.goto(BASE + '/app/notifications/rules'); await btn('Add rule').click(); await d.getByLabel('Name', { exact: true }).fill('WhatsApp the shift'); await d.getByRole('checkbox', { name: 'Shift phones' }).check(); await btn('Add rule').last().click(); await d.waitFor({ state: 'detached' }); ok('routing rule added');
    await btn('Trigger a failure').click(); const began = Date.now(); await d.getByRole('listitem').filter({ hasText: 'P-117' }).getByRole('button').click();
    while (got.length < 4 && Date.now() - began < 110000) await p.waitForTimeout(300);
    must(got.length === 4, `${got.length - 2} alert messages`); const v = got[3].template.components[0].parameters.map((x) => x.text); ok(`alert sent to both phones ${((Date.now() - began) / 1000).toFixed(0)} s after the fault began: ${v.join(' | ')}`);
    await p.goto(BASE + '/app/notifications/deliveries?channel=whatsapp'); await p.getByText('+91•••••3210').first().waitFor(); await p.getByText('Sent', { exact: true }).first().waitFor(); await shot('4-log'); ok('the delivery log shows it as sent, with the number hidden');
    await p.setViewportSize({ width: 390, height: 844 }); await p.goto(BASE + '/app/notifications/channels'); await btn('Edit').click(); await p.waitForTimeout(400); must(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'scrolls sideways'); await shot('5-phone'); ok('phone layout fits');
    must(!errs.length, errs.join(' | ')); console.log('PASS');
  } catch (e) { await shot('failed').catch(() => {}); console.log('FAIL', e.message, errs); process.exitCode = 1; } finally { await b.close(); meta.close(); meta.closeAllConnections(); }
})();
