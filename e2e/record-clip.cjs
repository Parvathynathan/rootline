// Records the front-page clip from a running demonstration stack, so it always shows the real application.
//   node e2e/record-clip.cjs [http://localhost:8000]      needs playwright and ffmpeg
// Writes frontend/public/tour.mp4, tour.jpg and frontend/src/landing/clip.json. Rebuild the web client afterwards.
const { chromium } = require('playwright'), fs = require('fs'), os = require('os'), path = require('path'), { execFileSync } = require('child_process');
const BASE = process.argv[2] || 'http://localhost:8000', ROOT = path.join(__dirname, '..', 'frontend'), W = 1600, H = 900;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'clip-')), frames = [], speeds = [], chapters = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch(), c = await b.newContext({ viewport: { width: W, height: H } });
  await c.addInitScript(() => {
    const css = `#cap{position:fixed;left:50%;bottom:26px;transform:translateX(-50%);z-index:2147483646;display:flex;gap:14px;align-items:center;padding:13px 24px;border-radius:99px;background:rgb(0 18 72/.95);color:#fff;font:640 20px/1.3 "Mona Sans Variable",Arial;box-shadow:0 12px 40px rgb(0 15 61/.4);pointer-events:none;white-space:nowrap}
      #cap:empty{display:none}#cap b{padding:3px 12px;border-radius:99px;background:linear-gradient(100deg,#fc5356,#c8102e);font-size:16px}#cur{position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;width:26px;height:26px;margin:-3px 0 0 -5px}
      #rip{position:fixed;z-index:2147483645;width:44px;height:44px;margin:-22px;border-radius:50%;background:rgb(252 83 86/.45);pointer-events:none;opacity:0}#rip.go{animation:rp .5s}@keyframes rp{0%{opacity:1;transform:scale(.2)}100%{opacity:0;transform:scale(1.4)}}.toasts{bottom:100px!important}`;
    const put = () => {
      if (document.getElementById('cap')) return; const s = document.createElement('style'); s.textContent = css; document.head.append(s);
      const mk = (id, h = '') => { const e = document.createElement('div'); e.id = id; e.innerHTML = h; document.documentElement.append(e); return e; };
      mk('cap'); const rip = mk('rip'), cur = mk('cur', '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M5 2l14 11-6.5.8L16 21l-3 1.4-3.300-7.200L5 19.500z" fill="#fff" stroke="#001b66" stroke-width="1.600"/></svg>');
      addEventListener('mousemove', (e) => { cur.style.transform = `translate(${e.clientX}px,${e.clientY}px)`; }, true);
      addEventListener('mousedown', (e) => { rip.style.left = e.clientX + 'px'; rip.style.top = e.clientY + 'px'; rip.className = ''; void rip.offsetWidth; rip.className = 'go'; }, true);
    };
    addEventListener('DOMContentLoaded', put);
  });
  const p = await c.newPage(); p.setDefaultTimeout(15000);
  const org = async () => (await (await p.request.get(BASE + '/api/auth/me')).json()).organizations[0].id;
  const get = async (u) => (await p.request.get(BASE + '/api' + u, { headers: { 'X-Org-Id': id } })).json();
  let at = [900, 500], id;
  const move = async (x, y) => { const n = 22, [a, d] = at; for (let i = 1; i <= n; i++) { const k = i / n, e = k * k * (3 - 2 * k); await p.mouse.move(a + (x - a) * e, d + (y - d) * e); await sleep(16); } at = [x, y]; };
  const click = async (l) => { await l.waitFor(); await l.scrollIntoViewIfNeeded(); const r = await l.boundingBox(); await move(r.x + Math.min(r.width / 2, 130), r.y + r.height / 2); await sleep(220); await p.mouse.down(); await sleep(60); await p.mouse.up(); };
  const say = (name, s) => p.evaluate(([n, t]) => { const e = document.getElementById('cap'); e.textContent = ''; if (n) { const b = document.createElement('b'); b.textContent = n; e.append(b, t); } }, [name, s]);
  const now = () => Date.now() / 1000, speed = (k) => speeds.push([now(), k]);
  const chapter = async (name, text, cap) => { chapters.push({ at: now(), name, text }); await say(name, cap); };
  const glide = async (dy, ms) => { const n = Math.round(ms / 25); for (let i = 0; i < n; i++) { await p.mouse.wheel(0, dy / n); await sleep(25); } };
  const nav = (n) => p.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: n, exact: false }).first();

  await p.goto(BASE + '/login'); await p.request.post(BASE + '/api/auth/login', { data: { email: 'engineer@demo.example.com', password: 'demo-operations-2026' }, headers: { origin: BASE } }); id = await org();
  if ((await get('/incidents?status=open&limit=100')).items.some((x) => x.device.external_id === 'M-204')) throw new Error('M-204 already has an open incident. Resolve it, or start with: ./dev.sh --reset');
  await p.request.post(BASE + '/api/simulator/reset', { headers: { 'X-Org-Id': id, origin: BASE } }); await sleep(6000);
  await p.goto(BASE + '/app'); await p.getByText('Demonstration workspace.').waitFor(); await p.mouse.move(...at); await sleep(1500);
  const cdp = await c.newCDPSession(p);
  cdp.on('Page.screencastFrame', ({ data, metadata, sessionId }) => { const f = path.join(tmp, `${String(frames.length).padStart(6, '0')}.jpg`); fs.writeFileSync(f, Buffer.from(data, 'base64')); frames.push([metadata.timestamp, f]); cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {}); });
  await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 92, maxWidth: W, maxHeight: H }); speed(1);

  await chapter('Connect', 'PLCs, sensors, drives and applications report through read-only connectors.', 'The whole plant on one screen'); await sleep(3200);
  await click(nav('Integrations')); await say('Connect', 'Read-only connections to PLCs, sensors and apps'); await sleep(3600);
  await chapter('Monitor', 'Live readings arrive every second. An overload is started on motor M-204.', 'Live readings from motor M-204');
  const dev = (await get('/devices?limit=100')).items.find((d) => d.external_id === 'M-204');
  await click(nav('Devices')); await click(p.getByRole('main').locator(`a[href*="${dev.id}"]`).first()); await p.waitForURL('**/' + dev.id + '**'); await sleep(1200); await click(p.getByRole('button', { name: '15 min' })); await sleep(2000);
  const began = new Date(Date.now() - 2000).toISOString();
  await click(p.getByRole('button', { name: 'Trigger a failure' })); await say('Monitor', 'We overload the simulated motor'); await sleep(1500);
  await click(p.getByRole('dialog').locator('li').filter({ hasText: 'thermal trip' }).getByRole('button', { name: 'Start' })); await sleep(1500);
  await say('Monitor', 'Vibration, current and temperature start to climb (sped up)'); await move(1250, 560); speed(7);
  let inc; for (let i = 0; i < 150 && !inc; i++) { await sleep(1000); inc = (await get('/incidents?limit=20')).items.find((x) => x.detected_at > began && x.device.external_id === 'M-204'); } if (!inc) throw new Error('no incident'); await sleep(5000);
  speed(1); await chapter('Detect', 'The trip opens one incident instead of a flood of alarms.', 'The motor trips. One incident opens by itself'); await sleep(2200);
  await click(nav('Incidents')); await sleep(1500); await click(p.getByRole('main').locator(`a[href*="${inc.id}"]`).first()); await sleep(3200); await glide(420, 1500); await sleep(1800);
  speed(5); let inv; for (let i = 0; i < 60 && inv?.status !== 'completed'; i++) { inv = (await get('/investigations?limit=20')).items.find((x) => x.created_at > began && x.question.includes('M-204')); if (inv?.status !== 'completed') await sleep(1000); } if (!inv) throw new Error('no investigation'); speed(1);
  await chapter('Investigate', 'Each statement links to the record that supports it. What is unknown stays marked as unknown.', 'The records are lined up to find the likely cause');
  await click(nav('AI Investigations')); await sleep(1200); await click(p.getByRole('main').locator(`a[href*="${inv.id}"]`).first()); await sleep(3400); await say('Investigate', 'Every statement links to its evidence'); await click(p.locator('.cite').first()); await sleep(2400); await glide(520, 1800); await sleep(2600);
  await chapter('Report', 'The operator gets the cause, the evidence and what to check first.', 'The report is written and delivered');
  await click(nav('Reports')); await sleep(1500); const rep = (await get('/reports?limit=20')).items.find((x) => x.incident.id === inc.id); if (!rep) throw new Error('no report'); await click(p.getByRole('main').locator(`a[href*="${rep.id}"]`).first()); await sleep(2600); await glide(620, 2200); await say('Report', 'Your team knows what to check first'); await sleep(3000);
  await say('', ''); await sleep(300); const end = now(); await cdp.send('Page.stopScreencast'); await p.request.post(BASE + '/api/simulator/reset', { headers: { 'X-Org-Id': id, origin: BASE } }); await b.close();

  // Real time to film time, with the waiting sped up
  const film = (t) => speeds.reduce((s, [a, k], i) => { const z = speeds[i + 1]?.[0] ?? Infinity; return s + Math.max(0, Math.min(t, z) - a) / k; }, 0);
  const list = frames.filter(([t]) => t >= speeds[0][0] - 1).map(([t, f], i, all) => `file '${f}'\nduration ${Math.max(0.001, film(all[i + 1]?.[0] ?? end) - film(t)).toFixed(4)}`).join('\n') + `\nfile '${frames.at(-1)[1]}'\n`;
  fs.writeFileSync(path.join(tmp, 'list.txt'), list); const out = path.join(ROOT, 'public', 'tour.mp4');
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', path.join(tmp, 'list.txt'), '-vf', `fps=30,scale=${W}:${H},format=yuv420p`, '-c:v', 'libx264', '-crf', '23', '-preset', 'slow', '-tune', 'animation', '-movflags', '+faststart', out]);
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-ss', '2', '-i', out, '-frames:v', '1', '-q:v', '3', path.join(ROOT, 'public', 'tour.jpg')]);
  fs.writeFileSync(path.join(ROOT, 'src', 'landing', 'clip.json'), JSON.stringify({ seconds: +film(end).toFixed(1), chapters: chapters.map((x) => ({ ...x, at: +film(x.at).toFixed(1) })) }, null, 2) + '\n');
  fs.rmSync(tmp, { recursive: true }); console.log(`${frames.length} frames, ${film(end).toFixed(0)} s, ${(fs.statSync(out).size / 1e6).toFixed(1)} MB`);
})().catch((e) => { console.error(e); process.exit(1); });
