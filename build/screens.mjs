// The product page's screenshots of the City Campus map: home and rent views, zh and en, light and dark.
// Serve the repo first (python3 -m http.server 8765 --bind 127.0.0.1), then: node build/screens.mjs <outdir>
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
