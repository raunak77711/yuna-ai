import assert from 'node:assert/strict';
import { test } from 'node:test';
import { Supervisor, type SupervisorDeps } from './supervisor.ts';

const DOCKER_EXE = 'C:\\Program Files\\Docker\\Docker\\Docker Desktop.exe';
const OLLAMA_EXE = 'C:\\Users\\me\\AppData\\Local\\Programs\\Ollama\\ollama.exe';

type World = {
	dockerUp: boolean;
	dockerInstalled: boolean;
	dockerStartsAfterPolls: number;
	servicesRunning: boolean;
	ollamaUp: boolean;
	ollamaInstalled: boolean;
	installed: string[];
	mainModel: string;
	agentUp: boolean;
	imagesBuilt: boolean;
	buildFails: boolean;
	browserUp: boolean;
	browserInstalled: boolean;
	stackLabel: string;
};

function rig(overrides: Partial<World> = {}) {
	const world: World = {
		dockerUp: true,
		dockerInstalled: true,
		dockerStartsAfterPolls: 2,
		servicesRunning: true,
		ollamaUp: true,
		ollamaInstalled: true,
		installed: ['qwen3:8b'],
		mainModel: 'qwen3:8b',
		agentUp: true,
		imagesBuilt: true,
		buildFails: false,
		browserUp: true,
		browserInstalled: true,
		stackLabel: 'v1',
		...overrides,
	};
	const log = { runs: [] as string[], spawned: [] as string[], launched: [] as string[], killed: [] as number[], warmed: [] as string[], spawnEnv: {} as Record<string, string>, browserStarts: 0, browserCloses: 0, streamed: [] as string[] };
	let dockerPolls = 0;
	let clock = 0;
	const deps: SupervisorDeps = {
		env: { ProgramFiles: 'C:\\Program Files', LOCALAPPDATA: 'C:\\Users\\me\\AppData\\Local' },
		exists: (path) => (path === DOCKER_EXE ? world.dockerInstalled : path === OLLAMA_EXE ? world.ollamaInstalled : false),
		now: () => clock,
		sleep: async (ms) => {
			clock += ms;
		},
		launch: (path) => {
			log.launched.push(path);
		},
		run: async (cmd, args) => {
			const line = [cmd, ...args].join(' ');
			log.runs.push(line);
			if (args[0] === 'info') {
				if (!world.dockerUp && log.launched.length && ++dockerPolls >= world.dockerStartsAfterPolls) world.dockerUp = true;
				return world.dockerUp ? { code: 0, stdout: '28.5.1', stderr: '' } : { code: 1, stdout: '', stderr: 'daemon not running' };
			}
			if (args[0] === 'image' && args[1] === 'inspect') return world.imagesBuilt ? { code: 0, stdout: `${world.stackLabel}\n${world.stackLabel}\n`, stderr: '' } : { code: 1, stdout: '', stderr: 'Error: No such image: yuna-agent:latest' };
			if (args.includes('ps')) {
				const rows = world.servicesRunning ? [{ Service: 'agent', State: 'running', Health: 'healthy' }, { Service: 'stt', State: 'running', Health: 'healthy' }] : [];
				return { code: 0, stdout: rows.map((r) => JSON.stringify(r)).join('\n'), stderr: '' };
			}
			if (args.includes('up')) {
				world.servicesRunning = true;
				return { code: 0, stdout: '', stderr: '' };
			}
			return { code: 0, stdout: '', stderr: '' };
		},
		spawn: (cmd, args, env) => {
			log.spawned.push([cmd, ...args].join(' '));
			log.spawnEnv = env;
			world.ollamaUp = true;
			const pid = 4000 + log.spawned.length;
			return { pid, kill: () => log.killed.push(pid), onExit: () => undefined };
		},
		fetchJson: async (url, init) => {
			if (url.endsWith('/api/version')) {
				if (!world.ollamaUp) throw new Error('ECONNREFUSED');
				return { version: '0.40.21' };
			}
			if (url.endsWith('/api/generate')) {
				log.warmed.push(String((init?.body as { model: string }).model));
				return { done: true };
			}
			throw new Error(`unexpected ${url}`);
		},
		runStreaming: async (cmd, args, onLine) => {
			log.streamed.push([cmd, ...args].join(' '));
			for (const line of ['#1 [internal] load build definition', '#5 [agent base 2/7] RUN pip install -r requirements.lock', '#9 [stt 5/8] RUN mkdir -p /models']) onLine(line);
			if (world.buildFails) {
				onLine('ERROR: failed to solve: network unreachable');
				return { code: 1, stdout: '', stderr: '' };
			}
			world.imagesBuilt = true;
			return { code: 0, stdout: '', stderr: '' };
		},
		browserUp: async () => world.browserUp,
		startBrowser: async () => {
			if (!world.browserInstalled) return 'missing';
			log.browserStarts++;
			world.browserUp = true;
			return 'started';
		},
		closeBrowser: async () => {
			log.browserCloses++;
			world.browserUp = false;
		},
		agentStatus: async () => (world.agentUp ? { mode: 'local', models: { main: world.mainModel }, roles: { main: { provider: 'local' } }, ollama: { ok: world.ollamaUp, installed: world.installed } } : null),
	};
	const supervisor = new Supervisor(deps, { repoRoot: 'C:\\yuna', pollMs: 1000, dockerTimeoutMs: 20_000, ollamaTimeoutMs: 10_000, agentTimeoutMs: 10_000 });
	return { supervisor, world, log };
}

const state = (s: Supervisor, id: string) => s.stages.find((stage) => stage.id === id);

test('everything already running: reuses it, starts nothing, all ready', async () => {
	const { supervisor, log } = rig();
	await supervisor.start();
	assert.deepEqual(supervisor.stages.map((s) => s.state), ['ready', 'ready', 'ready', 'ready', 'ready', 'ready']);
	assert.deepEqual(log.spawned, []);
	assert.deepEqual(log.launched, []);
	assert.ok(!log.runs.some((r) => r.includes(' up ')));
	assert.deepEqual(log.warmed, ['qwen3:8b']);
});

test('reuses running ollama', async () => {
	const { supervisor, log } = rig({ ollamaUp: true });
	await supervisor.start();
	assert.equal(state(supervisor, 'ollama')?.state, 'ready');
	assert.equal(supervisor.startedOllama, false);
	assert.deepEqual(log.spawned, []);
});

test('start twice spawns once', async () => {
	const { supervisor, log } = rig({ ollamaUp: false });
	await Promise.all([supervisor.start(), supervisor.start()]);
	assert.equal(log.spawned.length, 1);
	assert.match(log.spawned[0], /ollama\.exe serve$/);
	assert.equal(log.spawnEnv.OLLAMA_HOST, '127.0.0.1:11434');
	assert.equal(supervisor.startedOllama, true);
});

test('launches docker desktop when daemon down', async () => {
	const { supervisor, log } = rig({ dockerUp: false });
	await supervisor.start();
	assert.deepEqual(log.launched, [DOCKER_EXE]);
	assert.equal(state(supervisor, 'docker')?.state, 'ready');
});

test('docker not installed → error with install action, later stages wait', async () => {
	const { supervisor } = rig({ dockerUp: false, dockerInstalled: false });
	await supervisor.start();
	assert.equal(state(supervisor, 'docker')?.state, 'error');
	assert.equal(state(supervisor, 'docker')?.action, 'install_docker');
	assert.equal(state(supervisor, 'services')?.state, 'waiting');
});

test('docker that never starts → timeout error with retry', async () => {
	const { supervisor } = rig({ dockerUp: false, dockerStartsAfterPolls: 10_000 });
	await supervisor.start();
	assert.equal(state(supervisor, 'docker')?.state, 'error');
	assert.equal(state(supervisor, 'docker')?.action, 'retry');
});

test('services down → compose up without building, and remembered as started', async () => {
	const { supervisor, log } = rig({ servicesRunning: false });
	await supervisor.start();
	const up = log.runs.find((r) => r.includes(' up '));
	assert.ok(up);
	assert.match(up!, /-p yuna/);
	assert.match(up!, /--no-build/);
	assert.match(up!, /agent stt$/);
	assert.equal(supervisor.startedServices, true);
});

test('ollama not installed → install_ollama action', async () => {
	const { supervisor, log } = rig({ ollamaUp: false, ollamaInstalled: false });
	await supervisor.start();
	assert.equal(state(supervisor, 'ollama')?.action, 'install_ollama');
	assert.deepEqual(log.spawned, []);
});

test('missing model → download_model, never pulls', async () => {
	const { supervisor, log } = rig({ installed: [] });
	await supervisor.start();
	assert.equal(state(supervisor, 'model')?.state, 'action');
	assert.equal(state(supervisor, 'model')?.action, 'download_model');
	assert.ok(!log.runs.some((r) => r.includes('pull')));
	assert.deepEqual(log.warmed, []);
});

test('no model chosen → choose_model action', async () => {
	const { supervisor } = rig({ mainModel: '' });
	await supervisor.start();
	assert.equal(state(supervisor, 'model')?.action, 'choose_model');
});

test('does not stop what it did not start', async () => {
	const { supervisor, log } = rig();
	await supervisor.start();
	await supervisor.stop();
	assert.deepEqual(log.killed, []);
	assert.ok(!log.runs.some((r) => r.includes(' stop ')));
});

test('stops own ollama and services on stop', async () => {
	const { supervisor, log } = rig({ ollamaUp: false, servicesRunning: false });
	await supervisor.start();
	await supervisor.stop();
	assert.deepEqual(log.killed, [4001]);
	assert.ok(log.runs.some((r) => /compose -p yuna .* stop agent stt$/.test(r)));
});

test('stages are broadcast as they change', async () => {
	const { supervisor } = rig();
	const seen: string[] = [];
	supervisor.on('stages', (stages: Array<{ state: string }>) => seen.push(stages.map((s) => s.state[0]).join('')));
	await supervisor.start();
	assert.ok(seen.length >= 6);
	assert.equal(seen.at(-1), 'rrrrrr');
});

test('services never built on this PC → one-time setup is offered, nothing is built or downloaded by itself', async () => {
	const { supervisor, log } = rig({ imagesBuilt: false, servicesRunning: false });
	await supervisor.start();
	assert.equal(state(supervisor, 'services')?.state, 'action');
	assert.equal(state(supervisor, 'services')?.action, 'build_services');
	assert.match(state(supervisor, 'services')!.message, /download/i);
	assert.deepEqual(log.streamed, []);
	assert.ok(!log.runs.some((r) => r.includes(' up ') || r.includes(' build')));
	assert.equal(state(supervisor, 'agent')?.state, 'waiting');
});

test('setting up services builds agent and stt with progress, then carries on to ready', async () => {
	const { supervisor, log } = rig({ imagesBuilt: false, servicesRunning: false });
	await supervisor.start();
	const messages: string[] = [];
	supervisor.on('stages', (stages: Array<{ id: string; message: string }>) => messages.push(stages.find((s) => s.id === 'services')!.message));
	await supervisor.setUpServices();
	assert.equal(log.streamed.length, 1);
	assert.match(log.streamed[0], /compose -p yuna -f C:\\yuna\\docker-compose\.yml build --progress plain agent stt$/);
	assert.ok(messages.some((m) => /agent: step 2 of 7/.test(m)));
	assert.ok(messages.some((m) => /stt: step 5 of 8/.test(m)));
	assert.equal(state(supervisor, 'services')?.state, 'ready');
	assert.ok(supervisor.ready);
});

test('a failed setup says why and offers retry', async () => {
	const { supervisor } = rig({ imagesBuilt: false, servicesRunning: false, buildFails: true });
	await supervisor.start();
	await supervisor.setUpServices();
	assert.equal(state(supervisor, 'services')?.state, 'error');
	assert.equal(state(supervisor, 'services')?.action, 'build_services');
	assert.match(state(supervisor, 'services')!.message, /network unreachable/);
});

test('a Yuna browser that is already open is reused and left open on quit', async () => {
	const { supervisor, log } = rig({ browserUp: true });
	await supervisor.start();
	assert.equal(state(supervisor, 'browser')?.state, 'ready');
	await supervisor.stop();
	assert.equal(log.browserStarts, 0);
	assert.equal(log.browserCloses, 0);
});

test('the browser Yuna opened is closed when Yuna quits', async () => {
	const { supervisor, log } = rig({ browserUp: false });
	await supervisor.start();
	assert.equal(log.browserStarts, 1);
	assert.equal(supervisor.startedBrowser, true);
	await supervisor.stop();
	assert.equal(log.browserCloses, 1);
	assert.equal(supervisor.startedBrowser, false);
});

test('no Chrome or Edge → browser stage asks for one; the rest still starts', async () => {
	const { supervisor } = rig({ browserUp: false, browserInstalled: false });
	await supervisor.start();
	assert.equal(state(supervisor, 'browser')?.state, 'error');
	assert.equal(state(supervisor, 'browser')?.action, 'install_browser');
	assert.equal(state(supervisor, 'model')?.state, 'ready');
});

test('the browser stage runs even when Docker is missing', async () => {
	const { supervisor, log } = rig({ dockerUp: false, dockerInstalled: false, browserUp: false });
	await supervisor.start();
	assert.equal(state(supervisor, 'docker')?.state, 'error');
	assert.equal(state(supervisor, 'browser')?.state, 'ready');
	assert.equal(log.browserStarts, 1);
});

test('the settings file is handed to docker compose', async () => {
	const { supervisor, log } = rig({ servicesRunning: false });
	(supervisor as unknown as { options: { envFile: string } }).options.envFile = 'C:\Users\me\AppData\Roaming\Yuna\.env';
	await supervisor.start();
	assert.ok(log.runs.find((r) => r.includes(' up '))!.includes('--env-file C:\Users\me\AppData\Roaming\Yuna\.env'));
});

test('after an update, services built from older sources are offered a rebuild, not started stale', async () => {
	const { supervisor, log } = rig({ servicesRunning: false });
	(supervisor as unknown as { options: { stackVersion: string } }).options.stackVersion = 'v2';
	await supervisor.start();
	assert.equal(state(supervisor, 'services')?.action, 'build_services');
	assert.match(state(supervisor, 'services')!.message, /updated/i);
	assert.ok(!log.runs.some((r) => r.includes(' up ')));
});

test('services built from the current sources start normally', async () => {
	const { supervisor, log } = rig({ servicesRunning: false, stackLabel: 'v2' });
	(supervisor as unknown as { options: { stackVersion: string } }).options.stackVersion = 'v2';
	await supervisor.start();
	assert.equal(state(supervisor, 'services')?.state, 'ready');
	assert.ok(log.runs.some((r) => r.includes(' up ')));
});
