// Brings up everything Yuna needs, in order, without visible windows: Docker Desktop -> Yuna's services (agent, stt)
// -> Ollama on Windows (GPU) -> the agent -> the local model. Anything already running is reused, never duplicated, and
// on quit only what this supervisor started is stopped. Model weights are never downloaded here: a missing model is
// reported so the owner can press Download.
//
// All process and network access goes through `SupervisorDeps`, so the sequence is unit-tested with fakes
// (supervisor.test.ts) and main.ts supplies the real implementations.
import { EventEmitter } from 'node:events';

export type StageId = 'docker' | 'services' | 'ollama' | 'agent' | 'model';
export type StageState = 'waiting' | 'starting' | 'ready' | 'error' | 'action';
export type StageAction = 'install_docker' | 'install_ollama' | 'download_model' | 'choose_model' | 'retry';
export interface StartupStage {
	id: StageId;
	label: string;
	state: StageState;
	message: string;
	action?: StageAction;
}
export interface RunResult {
	code: number;
	stdout: string;
	stderr: string;
}
export interface Child {
	pid: number;
	kill(): void;
	onExit(callback: (code: number | null) => void): void;
}
export interface AgentAiStatus {
	mode: string;
	models: { main?: string };
	roles: { main?: { provider?: string } };
	ollama: { ok?: boolean; installed?: string[] };
}
export interface SupervisorDeps {
	env: Record<string, string | undefined>;
	exists(path: string): boolean;
	run(cmd: string, args: string[], timeoutMs?: number): Promise<RunResult>;
	spawn(cmd: string, args: string[], env: Record<string, string>): Child;
	launch(path: string): void;
	fetchJson(url: string, init?: { method?: string; body?: unknown; timeoutMs?: number }): Promise<any>;
	agentStatus(): Promise<AgentAiStatus | null>;
	sleep(ms: number): Promise<void>;
	now(): number;
}
export interface SupervisorOptions {
	repoRoot: string;
	pollMs?: number;
	dockerTimeoutMs?: number;
	composeTimeoutMs?: number;
	ollamaTimeoutMs?: number;
	agentTimeoutMs?: number;
}

export const OLLAMA_API = 'http://127.0.0.1:11434';
const SERVICES = ['agent', 'stt'];
const LABELS: Record<StageId, string> = { docker: 'Docker', services: 'Yuna services', ollama: 'Ollama', agent: 'Agent', model: 'Local model' };
// Applied only to an Ollama this supervisor starts. Loopback only; KV cache and flash attention fit 8 GB GPUs better;
// one model in memory at a time, so the reasoning and vision models swap instead of overflowing VRAM.
export const OLLAMA_ENV = { OLLAMA_HOST: '127.0.0.1:11434', OLLAMA_FLASH_ATTENTION: '1', OLLAMA_KV_CACHE_TYPE: 'q8_0', OLLAMA_MAX_LOADED_MODELS: '1' };

export class Supervisor extends EventEmitter {
	stages: StartupStage[];
	startedServices = false;
	private ollamaChild: Child | null = null;
	private running: Promise<void> | null = null;
	private readonly deps: SupervisorDeps;
	private readonly options: Required<SupervisorOptions>;

	constructor(deps: SupervisorDeps, options: SupervisorOptions) {
		super();
		this.deps = deps;
		this.options = { pollMs: 2000, dockerTimeoutMs: 180_000, composeTimeoutMs: 240_000, ollamaTimeoutMs: 30_000, agentTimeoutMs: 90_000, ...options };
		this.stages = (Object.keys(LABELS) as StageId[]).map((id) => ({ id, label: LABELS[id], state: 'waiting', message: '' }));
	}

	get startedOllama(): boolean {
		return this.ollamaChild !== null;
	}

	get ready(): boolean {
		return this.stages.every((stage) => stage.state === 'ready');
	}

	/** Runs the sequence once; a call while it runs joins the same run (no duplicate processes). */
	start(): Promise<void> {
		this.running ??= this.sequence().finally(() => {
			this.running = null;
		});
		return this.running;
	}

	retry(): Promise<void> {
		return this.start();
	}

	/** Stop only what this supervisor started. Docker Desktop is left running: it may serve other containers. */
	async stop(): Promise<void> {
		if (this.ollamaChild) {
			this.ollamaChild.kill();
			this.ollamaChild = null;
		}
		if (this.startedServices) {
			this.startedServices = false;
			await this.deps.run('docker', [...this.compose(), 'stop', ...SERVICES], 60_000).catch(() => undefined);
		}
	}

	private set(id: StageId, state: StageState, message: string, action?: StageAction): void {
		this.stages = this.stages.map((stage) => (stage.id === id ? { ...stage, state, message, action } : stage));
		this.emit('stages', this.stages);
	}

	private compose(): string[] {
		return ['compose', '-p', 'yuna', '-f', `${this.options.repoRoot}\\docker-compose.yml`];
	}

	private async sequence(): Promise<void> {
		for (const step of [this.docker, this.services, this.ollama, this.agent, this.model]) {
			if (!(await step.call(this))) return; // later stages stay "waiting" with the reason on the failed one
		}
	}

	private async until(check: () => Promise<boolean>, timeoutMs: number): Promise<boolean> {
		const deadline = this.deps.now() + timeoutMs;
		while (this.deps.now() < deadline) {
			if (await check()) return true;
			await this.deps.sleep(this.options.pollMs);
		}
		return check();
	}

	private async dockerUp(): Promise<boolean> {
		const result = await this.deps.run('docker', ['info', '--format', '{{.ServerVersion}}'], 15_000).catch(() => ({ code: -1, stdout: '', stderr: '' }));
		return result.code === 0;
	}

	private async docker(): Promise<boolean> {
		this.set('docker', 'starting', 'Checking Docker…');
		if (await this.dockerUp()) {
			this.set('docker', 'ready', 'Docker is running.');
			return true;
		}
		const exe = `${this.deps.env.ProgramFiles || 'C:\\Program Files'}\\Docker\\Docker\\Docker Desktop.exe`;
		if (!this.deps.exists(exe)) {
			this.set('docker', 'error', 'Docker Desktop isn’t installed. Yuna’s services run in Docker.', 'install_docker');
			return false;
		}
		this.set('docker', 'starting', 'Starting Docker Desktop…');
		this.deps.launch(exe);
		if (await this.until(() => this.dockerUp(), this.options.dockerTimeoutMs)) {
			this.set('docker', 'ready', 'Docker is running.');
			return true;
		}
		this.set('docker', 'error', `Docker Desktop didn’t start within ${Math.round(this.options.dockerTimeoutMs / 1000)} s. Open it once to check for an update or a sign-in prompt, then retry.`, 'retry');
		return false;
	}

	private async servicesHealthy(): Promise<{ healthy: boolean; anyRunning: boolean }> {
		const result = await this.deps.run('docker', [...this.compose(), 'ps', '--format', 'json'], 20_000).catch(() => ({ code: -1, stdout: '', stderr: '' }));
		const rows: Array<{ Service?: string; State?: string; Health?: string }> = [];
		const text = result.stdout.trim();
		if (text.startsWith('[')) rows.push(...JSON.parse(text));
		else for (const line of text.split(/\r?\n/)) if (line.trim()) rows.push(JSON.parse(line));
		const running = rows.filter((row) => SERVICES.includes(row.Service || '') && row.State === 'running' && (row.Health || 'healthy') === 'healthy');
		return { healthy: running.length === SERVICES.length, anyRunning: rows.some((row) => SERVICES.includes(row.Service || '') && row.State === 'running') };
	}

	private async services(): Promise<boolean> {
		this.set('services', 'starting', 'Checking Yuna’s services…');
		const before = await this.servicesHealthy().catch(() => ({ healthy: false, anyRunning: false }));
		if (before.healthy) {
			this.set('services', 'ready', 'Agent and speech recognition are running.');
			return true;
		}
		this.set('services', 'starting', 'Starting Yuna’s services (agent, speech recognition)…');
		const up = await this.deps.run('docker', [...this.compose(), 'up', '-d', '--no-build', '--wait', '--wait-timeout', '180', ...SERVICES], this.options.composeTimeoutMs);
		if (up.code !== 0) {
			const missing = /no such image|pull access denied|image .* not found|No such image/i.test(up.stderr);
			const message = missing ? 'Yuna’s services haven’t been built on this PC yet. Run scripts/deploy.ps1 once, then retry.' : `Yuna’s services didn’t start: ${up.stderr.trim().split(/\r?\n/).pop()?.slice(0, 200) || 'unknown error'}`;
			this.set('services', 'error', message, 'retry');
			return false;
		}
		this.startedServices = !before.anyRunning;
		this.set('services', 'ready', 'Agent and speech recognition are running.');
		return true;
	}

	private async ollamaUp(): Promise<boolean> {
		try {
			await this.deps.fetchJson(`${OLLAMA_API}/api/version`, { timeoutMs: 2000 });
			return true;
		} catch {
			return false;
		}
	}

	private async ollama(): Promise<boolean> {
		this.set('ollama', 'starting', 'Checking Ollama…');
		if (await this.ollamaUp()) {
			this.set('ollama', 'ready', this.ollamaChild ? 'Ollama is running (started by Yuna).' : 'Ollama is running.');
			return true;
		}
		const exe = `${this.deps.env.LOCALAPPDATA || ''}\\Programs\\Ollama\\ollama.exe`;
		if (!this.deps.exists(exe)) {
			this.set('ollama', 'error', 'Ollama isn’t installed. It runs Yuna’s local models on your graphics card.', 'install_ollama');
			return false;
		}
		this.set('ollama', 'starting', 'Starting Ollama in the background…');
		const child = this.deps.spawn(exe, ['serve'], OLLAMA_ENV);
		this.ollamaChild = child;
		child.onExit(() => {
			if (this.ollamaChild === child) this.ollamaChild = null;
		});
		if (await this.until(() => this.ollamaUp(), this.options.ollamaTimeoutMs)) {
			this.set('ollama', 'ready', 'Ollama is running (started by Yuna).');
			return true;
		}
		this.set('ollama', 'error', 'Ollama didn’t start. See Settings → Diagnostics for the log, then retry.', 'retry');
		return false;
	}

	private status: AgentAiStatus | null = null;

	private async agent(): Promise<boolean> {
		this.set('agent', 'starting', 'Connecting to Yuna’s agent…');
		const ok = await this.until(async () => {
			this.status = await this.deps.agentStatus().catch(() => null);
			return this.status !== null;
		}, this.options.agentTimeoutMs);
		if (!ok) {
			this.set('agent', 'error', 'The agent didn’t answer. Check that .env has YUNA_LOCAL_TOKEN, then retry.', 'retry');
			return false;
		}
		this.set('agent', 'ready', this.status?.mode === 'hybrid' ? 'Connected (Hybrid: Gemini only for jobs you switched on).' : 'Connected (Local only).');
		return true;
	}

	private async model(): Promise<boolean> {
		const status = this.status;
		if (status?.roles?.main?.provider === 'gemini') {
			this.set('model', 'ready', 'Reasoning is switched to Gemini in Settings → AI.');
			return true;
		}
		const name = status?.models?.main || '';
		if (!name) {
			this.set('model', 'action', 'Choose a local model in Settings → AI.', 'choose_model');
			return false;
		}
		const installed = status?.ollama?.installed || [];
		if (!installed.includes(name) && !installed.includes(`${name}:latest`)) {
			this.set('model', 'action', `${name} isn’t downloaded yet. Download it in Settings → AI.`, 'download_model');
			return false;
		}
		this.set('model', 'starting', `Loading ${name} onto the graphics card…`);
		try {
			await this.deps.fetchJson(`${OLLAMA_API}/api/generate`, { method: 'POST', body: { model: name, keep_alive: '30m' }, timeoutMs: 180_000 });
		} catch (error) {
			this.set('model', 'error', `${name} didn’t load: ${String(error).slice(0, 160)}`, 'retry');
			return false;
		}
		this.set('model', 'ready', `${name} is loaded.`);
		return true;
	}
}
