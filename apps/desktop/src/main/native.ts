// Runs Yuna's agent and speech recognition as two ordinary background processes: no Docker, no virtual machine. They live
// in their own Python environment under %LOCALAPPDATA%\Yuna, which the owner sets up once. Both listen on this PC only.
import { createHmac } from 'node:crypto';
import type { Child, RunResult, SupervisorDeps } from './supervisor';

export interface NativeOptions {
	home: string; // %LOCALAPPDATA%\Yuna: runtime (Python), models (speech)
	stackRoot: string; // where services/agent and services/stt are
	dataDir: string;
	/** Yuna's settings file as values. Passed to the agent only; never logged. */
	env: () => Record<string, string>;
	version: string; // of the shipped services; "" in development, where the sources are used as they are
	readText: (path: string) => string;
	writeText: (path: string, text: string) => void;
	graphicsMb: () => Promise<number>;
}
export const AGENT_HEALTH = 'http://127.0.0.1:8765/health';
export const STT_HEALTH = 'http://127.0.0.1:8790/health';
const BROWSER_USE = 'https://github.com/browser-use/browser-use/archive/f109c3840bbbc707277928d5ffc0b3d3626f261b.tar.gz';
const RESTARTS = 3;

export class NativeEngine {
	private children = new Map<string, Child>();
	private restarts = 0;
	private stopping = false;
	private readonly deps: SupervisorDeps;
	private readonly options: NativeOptions;

	constructor(deps: SupervisorDeps, options: NativeOptions) {
		this.deps = deps;
		this.options = options;
	}

	private get python(): string {
		return `${this.options.home}\\runtime\\Scripts\\python.exe`;
	}
	private get marker(): string {
		return `${this.options.home}\\runtime\\yuna-ready.txt`;
	}
	get startedByUs(): boolean {
		return this.children.size > 0;
	}

	/** Set up, and for the same services this app shipped. */
	state(): 'ready' | 'missing' | 'outdated' {
		if (!this.deps.exists(this.python) || !this.deps.exists(this.marker)) return 'missing';
		return !this.options.version || this.options.readText(this.marker).trim() === this.options.version ? 'ready' : 'outdated';
	}

	private async uv(): Promise<string | null> {
		const own = `${this.deps.env.USERPROFILE || ''}\\.local\\bin\\uv.exe`;
		const linked = `${this.deps.env.LOCALAPPDATA || ''}\\Microsoft\\WinGet\\Links\\uv.exe`;
		const find = async () => {
			for (const path of [own, linked]) if (this.deps.exists(path)) return path;
			return (await this.deps.run('uv', ['--version'], 10_000).catch(() => ({ code: -1 }) as RunResult)).code === 0 ? 'uv' : null;
		};
		const found = await find();
		if (found) return found;
		await this.deps.run('winget', ['install', '--id', 'astral-sh.uv', '-e', '--silent', '--accept-package-agreements', '--accept-source-agreements'], 300_000).catch(() => undefined);
		return find();
	}

	/** The one-time setup. Returns why it failed, or ''. */
	async build(say: (message: string) => void): Promise<string> {
		const { home, stackRoot } = this.options;
		say('Getting Python ready (step 1 of 3)…');
		const uv = await this.uv();
		if (!uv) return 'couldn’t get uv, the Python installer. Check the internet connection.';
		let last = '';
		const run = async (cmd: string, args: string[], label: string) => {
			const result = await this.deps
				.runStreaming(cmd, args, (line) => {
					if (line.trim()) last = line.trim();
				}, 1_800_000)
				.catch((error) => ({ code: -1, stdout: '', stderr: String(error) }));
			return result.code === 0 ? '' : `${label}: ${(result.stderr.trim().split(/\r?\n/).pop() || last || 'unknown error').slice(0, 200)}`;
		};
		const runtime = `${home}\\runtime`;
		let problem = this.deps.exists(this.python) ? '' : await run(uv, ['venv', '--python', '3.12', runtime], 'Python');
		if (problem) return problem;
		say('Downloading what the agent needs (step 2 of 3)…');
		problem = await run(uv, ['pip', 'install', '--python', this.python, '--require-hashes', '-r', `${stackRoot}\\services\\native.lock`], 'packages');
		problem ||= await run(uv, ['pip', 'install', '--python', this.python, '--no-deps', BROWSER_USE], 'packages');
		if (problem) return problem;
		say('Downloading speech recognition, about 600 MB (step 3 of 3)…');
		const env = this.options.env();
		// WHISPER_MODEL=auto lets the speech service pick for this hardware; what is downloaded here is the safe CPU model it falls back to.
		const models = [!env.WHISPER_MODEL || env.WHISPER_MODEL === 'auto' ? 'small' : env.WHISPER_MODEL, env.WHISPER_WAKE_MODEL || 'base.en'];
		problem = await run(this.python, ['-c', 'import sys; from faster_whisper import WhisperModel; [WhisperModel(m, device="cpu", compute_type="int8", download_root=sys.argv[1]) for m in sys.argv[2:]]', `${home}\\models`, ...models], 'speech models');
		if (problem) return problem;
		this.options.writeText(this.marker, this.options.version || 'development');
		return '';
	}

	private async answers(url: string): Promise<Record<string, unknown> | null> {
		try {
			return (await this.deps.fetchJson(url, { timeoutMs: 1500 })) as Record<string, unknown>;
		} catch {
			return null;
		}
	}

	private launch(name: 'agent' | 'stt', module: string, port: string, env: Record<string, string>): void {
		const folder = `${this.options.stackRoot}\\services\\${name}`;
		const child = this.deps.spawn(this.python, ['-m', 'uvicorn', module, '--app-dir', folder, '--host', '127.0.0.1', '--port', port, '--no-access-log'], { PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1', ...env });
		this.children.set(name, child);
		child.onExit(() => {
			if (this.children.get(name) !== child) return;
			this.children.delete(name);
			// A crash shouldn't end the conversation: bring it back, but never in an endless loop.
			if (!this.stopping && this.restarts++ < RESTARTS) this.launch(name, module, port, env);
		});
	}

	/** Starts what isn't running yet. Returns why it didn't start, or ''. */
	async start(until: (check: () => Promise<boolean>, timeoutMs: number) => Promise<boolean>): Promise<string> {
		this.stopping = false;
		const running = await this.answers(AGENT_HEALTH);
		if (running && running.engine !== 'native') {
			// The same agent left in Docker by an earlier version holds the port: stop Yuna's own two containers, nothing else.
			await this.deps.run('docker', ['stop', 'yuna-agent-1', 'yuna-stt-1'], 40_000).catch(() => undefined);
			if (await this.answers(AGENT_HEALTH)) return 'another program is using the port Yuna’s agent needs (8765).';
		}
		const values = this.options.env();
		// Speech recognition answers only the agent. Derived, so a restarted Yuna still fits services that kept running.
		const key = createHmac('sha256', values.YUNA_LOCAL_TOKEN || 'yuna').update('speech').digest('hex');
		if (!(await this.answers(STT_HEALTH))) {
			const speech = Object.fromEntries(Object.entries(values).filter(([key, value]) => key.startsWith('WHISPER_') && value));
			this.launch('stt', 'app:app', '8790', { ...speech, WHISPER_MODELS_DIR: `${this.options.home}\\models`, HF_HUB_OFFLINE: '1', YUNA_STT_KEY: key });
		}
		if (!(await this.answers(AGENT_HEALTH))) {
			this.launch('agent', 'yuna_agent.app:app', '8765', {
				...values,
				YUNA_ENGINE: 'native',
				YUNA_STT_KEY: key,
				YUNA_DATA_DIR: this.options.dataDir,
				YUNA_STT_URL: 'http://127.0.0.1:8790',
				YUNA_BROWSER_CDP_HOST: '127.0.0.1',
				OLLAMA_URL: 'http://127.0.0.1:11434',
				YUNA_VRAM_MB: String(await this.options.graphicsMb()),
				ANONYMIZED_TELEMETRY: 'false',
				BROWSER_USE_SETUP_LOGGING: 'false',
			});
		}
		// Speech loads in the background: Yuna answers typed and clicked requests meanwhile.
		return (await until(async () => (await this.answers(AGENT_HEALTH)) !== null, 60_000)) ? '' : 'Yuna’s agent didn’t start. See Settings → Diagnostics, then retry.';
	}

	stop(): void {
		this.stopping = true;
		for (const child of this.children.values()) child.kill();
		this.children.clear();
	}
}
