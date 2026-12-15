import assert from 'node:assert/strict';
import { test } from 'node:test';
import { AGENT_HEALTH, NativeEngine } from './native.ts';
import { Supervisor, type SupervisorDeps } from './supervisor.ts';

function rig(over: { setUp?: boolean; marker?: string; inDocker?: boolean; version?: string; light?: boolean } = {}) {
	const files = new Map<string, string>();
	if (over.setUp !== false) {
		files.set('L\\Yuna\\runtime\\Scripts\\python.exe', '');
		files.set('L\\Yuna\\runtime\\yuna-ready.txt', over.marker ?? 'v1');
	}
	const up = { agent: !!over.inDocker, stt: false, engine: over.inDocker ? 'docker' : 'native' };
	const log = { spawned: [] as Array<{ line: string; env: Record<string, string> }>, killed: 0, runs: [] as string[], built: [] as string[], warmed: 0 };
	const exits: Array<() => void> = [];
	const deps = {
		env: { LOCALAPPDATA: 'L', USERPROFILE: 'U' },
		exists: (path: string) => files.has(path),
		run: async (cmd: string, args: string[]) => {
			log.runs.push([cmd, ...args].join(' '));
			if (cmd === 'docker') up.agent = false;
			return { code: 0, stdout: '', stderr: '' };
		},
		runStreaming: async (cmd: string, args: string[]) => {
			log.built.push([cmd, ...args].join(' '));
			if (args[0] === 'venv') files.set('L\\Yuna\\runtime\\Scripts\\python.exe', '');
			return { code: 0, stdout: '', stderr: '' };
		},
		spawn: (cmd: string, args: string[], env: Record<string, string>) => {
			log.spawned.push({ line: [cmd, ...args].join(' '), env });
			if (args.includes('8765')) Object.assign(up, { agent: true, engine: 'native' });
			return { pid: 1, kill: () => void log.killed++, onExit: (done: () => void) => void exits.push(done) };
		},
		fetchJson: async (url: string) => {
			if (url === AGENT_HEALTH && up.agent) return { ok: true, engine: up.engine };
			if (url.includes('11434')) {
				if (url.endsWith('generate')) log.warmed++;
				return {};
			}
			throw new Error('ECONNREFUSED');
		},
		agentStatus: async () => ({ mode: 'local', light: over.light, models: { main: 'm' }, roles: { main: { provider: 'local' } }, ollama: { ok: true, installed: ['m'] } }),
		browserUp: async () => false,
		startBrowser: async () => assert.fail('the Yuna browser opens only when needed'),
		sleep: async () => undefined,
		now: () => 0,
	} as unknown as SupervisorDeps;
	const native = new NativeEngine(deps, { home: 'L\\Yuna', stackRoot: 'R', dataDir: 'D', env: () => ({ GEMINI_API_KEY: 'secret', WHISPER_MODEL: 'small' }), version: over.version ?? 'v1', readText: (p) => files.get(p) ?? '', writeText: (p, t) => void files.set(p, t), graphicsMb: async () => 2048 });
	return { supervisor: new Supervisor(deps, { repoRoot: 'R', native, browserOnDemand: true }), log, exits };
}
const services = (s: Supervisor) => s.stages.find((stage) => stage.id === 'services')!;

test('without Docker: starts the agent and speech as background processes and is ready', async () => {
	const { supervisor, log } = rig();
	await supervisor.start();
	assert.ok(supervisor.ready);
	assert.ok(!supervisor.stages.some((stage) => stage.id === 'docker'));
	assert.deepEqual(log.runs, []);
	const [stt, agent] = log.spawned;
	assert.match(stt.line, /app:app .*127\.0\.0\.1 --port 8790/);
	assert.match(agent.line, /yuna_agent\.app:app .*127\.0\.0\.1 --port 8765/);
	assert.equal(agent.env.YUNA_VRAM_MB, '2048');
	assert.equal(stt.env.GEMINI_API_KEY, undefined); // speech recognition never gets the keys
	assert.ok(stt.env.YUNA_STT_KEY && stt.env.YUNA_STT_KEY === agent.env.YUNA_STT_KEY && !stt.line.includes(stt.env.YUNA_STT_KEY)); // it answers only the agent
	assert.ok(!agent.line.includes('secret'));
	await supervisor.stop();
	assert.equal(log.killed, 2);
});

test('an agent left running in Docker makes way for the native one', async () => {
	const { supervisor, log } = rig({ inDocker: true });
	await supervisor.start();
	assert.deepEqual(log.runs, ['docker stop yuna-agent-1 yuna-stt-1']);
	assert.equal(services(supervisor).state, 'ready');
});

test('first use and updates ask before downloading anything; setting up then starts', async () => {
	const { supervisor, log } = rig({ setUp: false });
	await supervisor.start();
	assert.equal(services(supervisor).action, 'build_services');
	assert.deepEqual([log.spawned, log.built], [[], []]);
	await supervisor.setUpServices();
	assert.equal(log.built.length, 4);
	assert.ok(supervisor.ready);
	const old = rig({ marker: 'v0' });
	await old.supervisor.start();
	assert.match(services(old.supervisor).message, /updated/);
});

test('a crashed agent comes back, but not for ever', async () => {
	const { supervisor, log, exits } = rig();
	await supervisor.start();
	for (let i = 0; i < 10 && exits.length; i++) exits.pop()!();
	assert.ok(log.spawned.length > 2 && log.spawned.length <= 5);
});

test('light mode leaves the graphics card free until a model is needed', async () => {
	const light = rig({ light: true });
	await light.supervisor.start();
	assert.equal(light.log.warmed, 0);
	const full = rig();
	await full.supervisor.start();
	assert.equal(full.log.warmed, 1);
});
