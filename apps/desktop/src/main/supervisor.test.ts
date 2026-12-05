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
		...overrides,
	};
	const log = { runs: [] as string[], spawned: [] as string[], launched: [] as string[], killed: [] as number[], warmed: [] as string[], spawnEnv: {} as Record<string, string> };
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
		agentStatus: async () => (world.agentUp ? { mode: 'local', models: { main: world.mainModel }, roles: { main: { provider: 'local' } }, ollama: { ok: world.ollamaUp, installed: world.installed } } : null),
	};
	const supervisor = new Supervisor(deps, { repoRoot: 'C:\\yuna', pollMs: 1000, dockerTimeoutMs: 20_000, ollamaTimeoutMs: 10_000, agentTimeoutMs: 10_000 });
	return { supervisor, world, log };
}

const state = (s: Supervisor, id: string) => s.stages.find((stage) => stage.id === id);

test('everything already running: reuses it, starts nothing, all ready', async () => {
	const { supervisor, log } = rig();
	await supervisor.start();
	assert.deepEqual(supervisor.stages.map((s) => s.state), ['ready', 'ready', 'ready', 'ready', 'ready']);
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
	assert.ok(seen.length >= 5);
	assert.equal(seen.at(-1), 'rrrrr');
});
