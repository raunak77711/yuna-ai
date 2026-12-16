// yuna-winhost: the typed Windows helper (apps/desktop/native/winhost). One JSON line per request on stdin, one JSON
// line per answer on stdout. Restarted if it exits; requests in flight fail cleanly instead of hanging.
import { type ChildProcessWithoutNullStreams, spawn } from 'node:child_process';
import { EventEmitter } from 'node:events';
import { existsSync, statSync } from 'node:fs';
import { join } from 'node:path';

export interface WinHostReply {
	ok: boolean;
	result?: Record<string, unknown>;
	error?: string;
}

export function findWinHost(appPath: string, resourcesPath: string): string | null {
	const shipped = join(resourcesPath, 'winhost', 'yuna-winhost.exe');
	if (existsSync(shipped)) return shipped;
	// Development: whichever build is newest, so a stale one left in another folder is never picked up.
	const candidates = [
		join(appPath, 'build/winhost/yuna-winhost.exe'),
		join(appPath, 'native/winhost/bin/Release/net10.0-windows10.0.19041.0/yuna-winhost.exe'),
		join(appPath, 'native/winhost/bin/Debug/net10.0-windows10.0.19041.0/yuna-winhost.exe'),
	];
	const built = (file: string) => statSync(file.replace(/\.exe$/, '.dll'), { throwIfNoEntry: false })?.mtimeMs ?? 0;
	return candidates.filter((file) => existsSync(file)).sort((a, b) => built(b) - built(a))[0] ?? null;
}

export class WinHost extends EventEmitter {
	private child: ChildProcessWithoutNullStreams | null = null;
	private buffer = '';
	private counter = 0;
	private pending = new Map<string, { resolve: (reply: WinHostReply) => void; timer: NodeJS.Timeout }>();
	private restarts = 0;
	private stopped = false;
	version = '';
	pid = 0;

	/** `blockedApps`: read for every request, so a change in Settings holds from the next one. */
	constructor(private readonly executable: string, private readonly blockedApps: () => unknown[] = () => []) {
		super();
	}

	get ready(): boolean {
		return !!this.child && !!this.version;
	}

	start(): void {
		this.stopped = false;
		const child = spawn(this.executable, [], { stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true, env: { ...process.env, YUNA_BLOCKED_APPS: JSON.stringify(this.blockedApps()) } });
		this.child = child;
		child.stdout.setEncoding('utf8');
		child.stdout.on('data', (chunk: string) => this.onData(chunk));
		child.stderr.setEncoding('utf8');
		child.stderr.on('data', (text: string) => this.emit('log', `winhost: ${text.trim().slice(0, 500)}`)); // error types only, never content
		child.on('error', (error) => this.emit('log', `winhost failed to start: ${error.message}`));
		child.on('exit', (code) => {
			this.child = null;
			this.version = '';
			for (const [, waiter] of this.pending) {
				clearTimeout(waiter.timer);
				waiter.resolve({ ok: false, error: 'The Windows helper stopped.' });
			}
			this.pending.clear();
			this.emit('down');
			if (this.stopped) return;
			const delay = Math.min(10_000, 500 * 2 ** this.restarts++);
			this.emit('log', `winhost exited (${code}); restarting in ${delay} ms`);
			setTimeout(() => !this.stopped && this.start(), delay);
		});
	}

	private onData(chunk: string): void {
		this.buffer += chunk;
		let newline: number;
		while ((newline = this.buffer.indexOf('\n')) >= 0) {
			const line = this.buffer.slice(0, newline).trim();
			this.buffer = this.buffer.slice(newline + 1);
			if (!line) continue;
			let message: { id?: string; event?: string; version?: string; pid?: number } & WinHostReply;
			try {
				message = JSON.parse(line);
			} catch {
				continue;
			}
			if (message.event === 'ready') {
				this.version = message.version || 'unknown';
				this.pid = message.pid || 0;
				this.restarts = 0;
				this.emit('ready', this.version);
				continue;
			}
			if (message.event) {
				this.emit('event', message); // what Windows reports on its own: windows opened, closed, renamed, in front
				continue;
			}
			const waiter = message.id ? this.pending.get(message.id) : undefined;
			if (!waiter) continue;
			clearTimeout(waiter.timer);
			this.pending.delete(message.id!);
			waiter.resolve({ ok: !!message.ok, result: message.result, error: message.error });
		}
	}

	call(cmd: string, args: Record<string, unknown> = {}, timeoutMs = 15_000): Promise<WinHostReply> {
		if (!this.child) return Promise.resolve({ ok: false, error: 'The Windows helper is not running.' });
		const id = `w${++this.counter}`;
		return new Promise((resolve) => {
			const timer = setTimeout(() => {
				this.pending.delete(id);
				resolve({ ok: false, error: 'Windows took too long to answer.' });
			}, timeoutMs);
			this.pending.set(id, { resolve, timer });
			this.child!.stdin.write(`${JSON.stringify({ id, cmd, args, blocked_apps: this.blockedApps() })}\n`);
		});
	}

	stop(): void {
		this.stopped = true;
		this.child?.stdin.end();
		this.child?.kill();
		this.child = null;
	}
}
