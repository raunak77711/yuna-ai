// The whole path by utterance, on this PC: real agent (a throwaway container, no cloud keys, its own empty data) <->
// the shell's own request checks <-> real yuna-winhost <-> real windows. Only the Electron window is left out.
//   node --experimental-strip-types tests/e2e/desktop/bridge.mjs script.json
// A script is a list of steps: {"say": "..."} {"answer": [["question regex","reply"], ...], "until": "regex", "timeout": s}
// {"wait": s} {"open": "url"} {"form": "dirty"} {"expect": "regex"}. Exit code 1 if anything expected didn't happen.
//
// Someone may be using this PC. So the agent only ever sees windows this test opened itself (a browser with a throwaway
// profile, the throwaway form), and every request that isn't aimed at one of them is refused here. It also waits until
// nobody has touched the keyboard or mouse for a while, because test windows do come to the front.
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createInterface } from 'node:readline';
import { DESKTOP_COMMANDS, permissionRefusal, validateDesktopRequest } from '../../../apps/desktop/src/main/desktop.ts';

const PORT = process.env.YUNA_TEST_PORT ?? '8799';
const exe = new URL('../../../apps/desktop/native/winhost/bin/Release/net10.0-windows10.0.19041.0/yuna-winhost.exe', import.meta.url);
const allow = { allowDesktop: true, allowFiles: true, allowScreen: true, allowCamera: false };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const t0 = performance.now();
const log = (...a) => console.log(String(Math.round(performance.now() - t0)).padStart(6), ...a);

const IDLE = Number(process.env.YUNA_TEST_IDLE ?? 45);
const idleSeconds = () => Number(execFileSync('powershell', ['-NoProfile', '-Command', `Add-Type 'using System;using System.Runtime.InteropServices;public class I{[StructLayout(LayoutKind.Sequential)]public struct L{public uint s;public uint t;}[DllImport("user32.dll")]public static extern bool GetLastInputInfo(ref L l);public static uint G(){L l=new L();l.s=8;GetLastInputInfo(ref l);return ((uint)Environment.TickCount-l.t)/1000;}}';[I]::G()`]).toString());
for (let idle = idleSeconds(), tries = 0; idle < IDLE; idle = idleSeconds()) {
	if (++tries > 40) { console.log('someone is using this PC: not running'); process.exit(3); }
	if (tries === 1) console.log(`waiting until this PC has been idle for ${IDLE} s`);
	await sleep((IDLE - idle + 1) * 1000);
}

// ---- windows this test owns
const mine = new Set(); // hwnds
const started = []; // child processes to end, by the pid we got
const EDGE = ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
const profile = mkdtempSync(join(tmpdir(), 'yuna-test-browser-'));
const list = async () => (await call('windows.list')).result?.windows ?? [];
async function adopt(open, known) {
	const before = new Set((await list()).map((w) => w.hwnd));
	open();
	for (let i = 0; i < 80; i++) {
		await sleep(150);
		const found = (await list()).find((w) => !before.has(w.hwnd) && known(w));
		if (found) { mine.add(found.hwnd); return found; }
	}
	return null;
}
async function openBrowser(url) {
	const go = () => started.push(spawn(EDGE, [`--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--disable-sync', url], { stdio: 'ignore' }));
	const open = (await list()).find((w) => mine.has(w.hwnd) && w.process === 'msedge');
	if (!open) return adopt(go, (w) => w.process === 'msedge');
	go(); // the same profile: a new tab in the window we already own
	await sleep(1200);
	await call('windows.focus', { hwnd: open.hwnd });
	return (await list()).find((w) => w.hwnd === open.hwnd);
}
const openForm = (dirty) => adopt(() => started.push(spawn('powershell', ['-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', fileURLToPath(new URL('testform.ps1', import.meta.url)), '-Title', 'Yuna Test Form', '-Log', join(profile, 'form.log'), ...(dirty ? ['-Dirty'] : [])], { stdio: 'ignore', windowsHide: true })), (w) => w.title === 'Yuna Test Form');

const NO_WINDOW = new Set(['browsers.info', 'media.status', 'windows.list', 'windows.previous', 'apps.list', 'accounts.list', 'foreground', 'volume.get']);
let refs = new Set(); // snapshots taken of our own windows
async function guarded(cmd, args) {
	if (cmd === 'browsers.open') {
		const window = await openBrowser(args.url);
		return { ok: !!window, result: { browser: { id: 'msedge', name: 'the test browser' }, window, visible: !!window, foreground: true } };
	}
	if (cmd === 'ui.act') return refs.has(String(args.ref).split('.')[0]) ? call(cmd, args) : { ok: false, error: 'TEST GUARD: not a test window' };
	if (NO_WINDOW.has(cmd)) {
		const reply = await call(cmd, args);
		if (reply.result?.windows) reply.result.windows = reply.result.windows.filter((w) => mine.has(w.hwnd));
		if (cmd === 'foreground' || cmd === 'windows.previous') return mine.has(reply.result?.hwnd) ? reply : { ok: false, error: 'TEST GUARD: not a test window' };
		return reply;
	}
	if (!mine.has(args.hwnd)) return { ok: false, error: `TEST GUARD: ${cmd} isn't aimed at a test window` };
	const reply = await call(cmd, args);
	const ref = reply.result?.elements?.[0]?.ref ?? reply.result?.question?.buttons?.[0]?.ref;
	if (ref) refs.add(ref.split('.')[0]);
	return reply;
}

// ---- winhost
const host = spawn(exe.pathname.slice(1).replaceAll('%20', ' '), { stdio: ['pipe', 'pipe', 'ignore'] });
const waiting = new Map();
let n = 0, windows = null, ws = null;
const call = (cmd, args = {}) => new Promise((resolve) => { const id = `b${++n}`; waiting.set(id, resolve); host.stdin.write(JSON.stringify({ id, cmd, args }) + '\n'); });
const sendWindows = () => ws?.readyState === 1 && windows && ws.send(JSON.stringify({ type: 'desktop_windows', result: { windows: (windows.windows ?? []).filter((w) => mine.has(w.hwnd)), foreground: mine.has(windows.foreground) ? windows.foreground : 0 } }));
createInterface({ input: host.stdout }).on('line', (line) => {
	const m = JSON.parse(line);
	if (waiting.has(m.id)) { waiting.get(m.id)(m); waiting.delete(m.id); }
	else if (m.event === 'windows') { windows = m.result ?? m; sendWindows(); }
});

// ---- agent
const said = [], calls = [];
let task = null, confirm = null;
ws = new WebSocket(`ws://127.0.0.1:${PORT}/ws`);
await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = () => no(new Error('the test agent is not running')); });
ws.send(JSON.stringify({ type: 'auth', token: 'test-token' }));
ws.send(JSON.stringify({ type: 'desktop_hello', text: '2.0.0', result: { commands: Object.keys(DESKTOP_COMMANDS) } }));
ws.onmessage = async ({ data }) => {
	const e = JSON.parse(data), p = e.payload ?? {};
	if (e.event_type === 'say') { said.push({ text: p.text, at: performance.now() }); log('YUNA:', p.text); }
	else if (e.event_type === 'task' || p.task) task = p.task ?? p;
	else if (/confirm/.test(e.event_type)) { confirm = p; log('CONFIRM:', JSON.stringify(p).slice(0, 300)); }
	else if (e.event_type === 'desktop_request') {
		const started = performance.now(), request = validateDesktopRequest(p);
		const refusal = request.ok ? permissionRefusal(request.cmd, allow, request.args) : request.error;
		const reply = refusal ? { ok: false, error: refusal } : await guarded(request.cmd, request.args);
		const ms = Math.round(performance.now() - started);
		calls.push({ cmd: p.cmd, ms });
		if (process.env.VERBOSE || !reply.ok) log(`   ${p.cmd} ${p.args?.action ?? p.args?.name ?? ''} ${reply.ok ? 'ok' : `refused: ${reply.error}`} ${ms} ms`);
		ws.send(JSON.stringify({ type: 'desktop_result', request_id: p.request_id, ok: reply.ok, result: reply.result && !Array.isArray(reply.result) ? reply.result : null, error: reply.error ?? null }));
	} else if (e.event_type === 'error') log('ERROR', JSON.stringify(p));
};
for (let i = 0; i < 50 && !windows; i++) await sleep(100);
sendWindows();

const utter = (text) => { log('USER:', text); ws.send(JSON.stringify({ type: 'utterance', text, input_mode: 'keyboard' })); };
let failed = 0;
const until = async (test, timeout) => { const end = performance.now() + timeout * 1000; while (performance.now() < end) { if (test()) return true; await sleep(25); } return false; };
for (const step of JSON.parse(readFileSync(process.argv[2], 'utf8'))) {
	let from = step.say ? said.length : Math.max(0, said.length - 1);
	const started = performance.now();
	if (step.wait) await sleep(step.wait * 1000);
	if (step.open || step.form) { const w = step.open ? await openBrowser(step.open) : await openForm(step.form === 'dirty'); log('OPEN', w?.title); await sleep(1500); windows = (await call('windows.list')).result; windows.foreground = w?.hwnd; sendWindows(); await sleep(200); }
	if (step.say) utter(step.say);
	if (step.answer) {
		const done = new RegExp(step.until, 'i');
		let finished = false;
		const ok = await until(() => {
			for (; from < said.length; from++) {
				const text = said[from].text;
				if (done.test(text)) { finished = true; return true; }
				const hit = step.answer.find(([q]) => new RegExp(q, 'i').test(text));
				if (hit) utter(hit[1]);
			}
			return finished;
		}, step.timeout ?? 120);
		if (!ok) { failed++; log('FAIL never heard', step.until); }
	}
	if (step.expect) {
		const want = new RegExp(step.expect, 'i');
		const ok = await until(() => said.slice(from).some((s) => want.test(s.text)), step.timeout ?? 15);
		log(ok ? 'ok  ' : 'FAIL', step.expect, `${Math.round(performance.now() - started)} ms`);
		failed += !ok;
	}
}
const by = {};
for (const c of calls) (by[c.cmd] ??= []).push(c.ms);
for (const [cmd, ms] of Object.entries(by)) { ms.sort((a, b) => a - b); log(`${cmd}: ${ms.length}x p50 ${ms[ms.length >> 1]} p95 ${ms[Math.min(ms.length - 1, Math.floor(ms.length * 0.95))]} ms`); }
log('failed:', failed);
if (existsSync(join(profile, 'form.log'))) console.log(readFileSync(join(profile, 'form.log'), 'utf8'));
for (const w of await list()) if (mine.has(w.hwnd) && w.process === 'msedge') await call('windows.close', { hwnd: w.hwnd });
ws.close(); host.stdin.end();
for (const p of started) if (p.exitCode === null) p.kill();
await sleep(800);
try { rmSync(profile, { recursive: true, force: true, maxRetries: 5 }); } catch { /* the browser is still letting go of it */ }
process.exitCode = failed ? 1 : 0;
setTimeout(() => process.exit(), 800);
