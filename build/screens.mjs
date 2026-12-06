// The product page's screenshots of the City Campus map: home and rent views, zh and en, light and dark.
// Serve the repo first (python3 -m http.server 8765 --bind 127.0.0.1), then: node build/screens.mjs <outdir>
// (add 'og' to capture only the link-preview card from build/og.html)
// Writes 2560x1600 PNGs (1280x800 at 2x: a fractional scale leaves seams between map tiles);
// scale them to 1600x1000 JPEGs for assets/.
import { spawn } from 'node:child_process';
import { writeFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const OUT = process.argv[2];
const BASE = 'http://127.0.0.1:8765/uoa/';
const PORT = 9333;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const sleep = ms => new Promise(r => setTimeout(r, ms));

const prof = mkdtempSync(join(process.env.TMPDIR || tmpdir(), 'shoot-'));
const ch = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${prof}`, '--hide-scrollbars', '--no-first-run', 'about:blank'], { stdio: 'ignore' });

let targets;
for (let i = 0; i < 50; i++) { try { targets = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json(); break; } catch { await sleep(200); } }
const page = targets.find(t => t.type === 'page');
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r => ws.addEventListener('open', r, { once: true }));
let id = 0; const pend = new Map();
ws.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } });
const cmd = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pend.set(i, m => m.error ? rej(new Error(method + ': ' + m.error.message)) : res(m.result)); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = expr => cmd('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true }).then(r => r.result.value);

await cmd('Page.enable');

if (process.argv[3] === 'og') {   // the link-preview card only
  // 1. the map part: City Campus map, light, legend closed, clipped around campus (into .cache/, served with the repo)
  await cmd('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 2, mobile: false });
  await cmd('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] });
  await cmd('Page.navigate', { url: BASE });
  await sleep(1500);
  await ev(`localStorage.clear(); localStorage.setItem('uoaLang', 'zh'); 1`);
  await cmd('Page.navigate', { url: BASE + '?og=' + Date.now() });
  await sleep(12000);
  await ev(`document.getElementById('lgd').open = false; 1`);
  await sleep(800);
  const shot = await cmd('Page.captureScreenshot', { format: 'png', clip: { x: 525, y: 20, width: 640, height: 630, scale: 1 } });
  writeFileSync(new URL('../.cache/og-map.png', import.meta.url), Buffer.from(shot.data, 'base64'));
  // 2. the card around it
  await cmd('Emulation.setDeviceMetricsOverride', { width: 1200, height: 630, deviceScaleFactor: 2, mobile: false });
  await cmd('Page.navigate', { url: BASE.replace(/uoa\/$/, 'build/og.html') });
  await sleep(3000);
  const { data } = await cmd('Page.captureScreenshot', { format: 'png' });
  writeFileSync(join(OUT, 'og.png'), Buffer.from(data, 'base64'));
  console.log(join(OUT, 'og.png'));
  ws.close(); ch.kill(); process.exit(0);
}
await cmd('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 2, mobile: false });

for (const scheme of ['light', 'dark']) {
  await cmd('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: scheme }] });
  for (const lang of ['zh', 'en']) {
    for (const view of ['home', 'rent']) {
      await cmd('Page.navigate', { url: BASE });
      await sleep(1500);
      await ev(`localStorage.clear(); localStorage.setItem('uoaLang', '${lang}'); 1`);
      await cmd('Page.navigate', { url: BASE + '?shot=' + Date.now() + (view === 'rent' ? '#rent' : '') });
      await sleep(12000);   // street network, rent polygons and map tiles
      const info = await ev(`[document.title, document.documentElement.lang, innerWidth, !!document.querySelector('.leaflet-tile-loaded')]`);
      const { data } = await cmd('Page.captureScreenshot', { format: 'png' });
      const f = join(OUT, `map-${view}-${lang}${scheme === 'dark' ? '-dark' : ''}.png`);
      writeFileSync(f, Buffer.from(data, 'base64'));
      console.log(f, JSON.stringify(info));
    }
  }
}
ws.close(); ch.kill();
