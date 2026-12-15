// Copies the compose project for Yuna's services into build/stack, which the installer ships as resources/stack.
// Only what `docker compose build agent stt` needs: the compose file, the ignore file, the settings template and the
// two services' sources. No .env, no tests, no caches, no secrets.
import { createHash } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const desktop = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = resolve(desktop, '../..');
const out = join(desktop, 'build', 'stack');
const files = [
	'docker-compose.yml',
	'.dockerignore',
	'.env.example',
	'services/native.lock',
	'services/agent/Dockerfile',
	'services/agent/requirements.in',
	'services/agent/requirements.lock',
	'services/agent/yuna_agent',
	'services/stt/Dockerfile',
	'services/stt/app.py',
	'services/stt/tts.py', // the offline voice: app.py imports it, so a package without it would not start
	'services/stt/hardware.py', // picks the Whisper model for this PC: app.py imports it too (tests/test_packaging.py checks every import)
	'services/stt/requirements.in',
	'services/stt/requirements.lock',
];
const skip = (path) => /(^|[\\/])(__pycache__|\.pytest_cache)([\\/]|$)|\.pyc$|(^|[\\/])\.env$/.test(path);

rmSync(out, { recursive: true, force: true });
for (const file of files) {
	const from = join(repo, file);
	if (!existsSync(from)) throw new Error(`missing ${file}`);
	mkdirSync(dirname(join(out, file)), { recursive: true });
	cpSync(from, join(out, file), { recursive: true, filter: (path) => !skip(path) });
}
// A hash of exactly what was staged: the images Yuna builds carry it as a label (ai.yuna.stack), so after an update the
// app can tell that its services were built from older sources and offer to rebuild them.
const hash = createHash('sha256');
const walk = (dir) => {
	for (const name of readdirSync(dir).sort()) {
		const path = join(dir, name);
		if (statSync(path).isDirectory()) walk(path);
		else hash.update(relative(out, path).replaceAll('\\', '/')).update('\0').update(readFileSync(path));
	}
};
walk(out);
const version = hash.digest('hex').slice(0, 16);
writeFileSync(join(out, 'STACK_VERSION'), version);
console.log(`stack ${version} staged in ${out}`);
