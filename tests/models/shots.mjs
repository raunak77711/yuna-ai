// Makes the vision benchmark's pictures: real pages (the fictional demo sites) drawn by a headless browser, with the
// true position of every control taken from the page itself. Nothing appears on screen.
//   node tests/models/shots.mjs <out folder>
import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const out = process.argv[2];
mkdirSync(out, { recursive: true });
const profile = mkdtempSync(join(tmpdir(), 'yuna-shots-'));
const edge = spawn('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', ['--headless=new', `--user-data-dir=${profile}`, '--remote-debugging-port=9377', '--remote-debugging-address=127.0.0.1', '--no-first-run', '--force-device-scale-factor=1', 'about:blank'], { stdio: 'ignore' });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let target;
for (let i = 0; i < 60 && !target; i++) { await sleep(250); target = await fetch('http://127.0.0.1:9377/json').then((r) => r.json()).then((l) => l.find((t) => t.type === 'page')).catch(() => null); }
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let n = 0; const wait = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); wait.get(m.id)?.(m.result); };
const cdp = (method, params = {}) => new Promise((r) => { wait.set(++n, r); ws.send(JSON.stringify({ id: n, method, params })); });
await cdp('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
const cases = [];
for (const url of process.argv.slice(3)) {
	await cdp('Page.navigate', { url });
	await sleep(1200);
	const found = await cdp('Runtime.evaluate', { returnByValue: true, expression: `(() => {
		const seen = {};
		const all = [...document.querySelectorAll('button,a[href],input:not([type=hidden]),select,textarea,[role=button]')].map((e) => {
			const r = e.getBoundingClientRect();
			const label = (e.labels?.[0]?.innerText || e.getAttribute('aria-label') || e.innerText || e.placeholder || '').replace(/\\s+/g, ' ').replace(/\\*/g, '').trim();
			return { label, kind: e.tagName === 'A' ? 'link' : /INPUT|TEXTAREA|SELECT/.test(e.tagName) ? 'box' : 'button', box: [r.left, r.top, r.right, r.bottom] };
		}).filter((e) => e.label && e.label.length < 50 && e.box[0] >= 0 && e.box[1] >= 0 && e.box[2] <= 1920 && e.box[3] <= 1080 && e.box[2] - e.box[0] > 8 && e.box[3] - e.box[1] > 8);
		for (const e of all) seen[e.label.toLowerCase()] = (seen[e.label.toLowerCase()] || 0) + 1;
		return { title: document.title, heading: document.querySelector('h1,h2')?.innerText || '', controls: all.filter((e) => seen[e.label.toLowerCase()] === 1) };
	})()` });
	const shot = await cdp('Page.captureScreenshot', { format: 'png' });
	const file = `page${cases.length}.png`;
	writeFileSync(join(out, file), Buffer.from(shot.data, 'base64'));
	cases.push({ file, url, ...found.result.value });
	console.log(file, found.result.value.title, found.result.value.controls.length, 'controls');
}
writeFileSync(join(out, 'cases.json'), JSON.stringify(cases, null, 1));
ws.close(); edge.kill(); await sleep(800);
try { rmSync(profile, { recursive: true, force: true }); } catch { /* still closing */ }
process.exit();
