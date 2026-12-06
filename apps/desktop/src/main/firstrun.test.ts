import assert from 'node:assert/strict';
import { test } from 'node:test';
import { type EnvFs, ensureLocalEnv } from './firstrun.ts';

function memoryFs(files: Record<string, string> = {}) {
	let counter = 0;
	const writes: string[] = [];
	const fs: EnvFs = {
		exists: (path) => path in files,
		read: (path) => files[path],
		write: (path, text) => {
			files[path] = text;
			writes.push(path);
		},
		random: (n) => new Uint8Array(n).fill(++counter),
	};
	return { fs, files, writes };
}

const FILE = 'C:\\Users\\me\\AppData\\Roaming\\Yuna\\.env';
const TEMPLATE = '# comment\nYUNA_LOCAL_TOKEN=\nYUNA_DATA_KEY=\nYUNA_AI_MODE=local\n';
const value = (text: string, key: string) => text.match(new RegExp(`^${key}=(.*)$`, 'm'))?.[1];

test('first run creates the file from the template with both secrets', () => {
	const { fs, files } = memoryFs();
	const result = ensureLocalEnv(FILE, TEMPLATE, fs);
	assert.deepEqual(result, { created: true, generated: ['YUNA_LOCAL_TOKEN', 'YUNA_DATA_KEY'] });
	assert.match(value(files[FILE], 'YUNA_LOCAL_TOKEN')!, /^[0-9a-f]{64}$/);
	assert.match(value(files[FILE], 'YUNA_DATA_KEY')!, /^[A-Za-z0-9_-]{43}=$/);
	assert.equal(value(files[FILE], 'YUNA_AI_MODE'), 'local');
	assert.notEqual(value(files[FILE], 'YUNA_LOCAL_TOKEN'), value(files[FILE], 'YUNA_DATA_KEY'));
});

test('existing secrets are never replaced, and the file is not rewritten', () => {
	const { fs, files, writes } = memoryFs({ [FILE]: 'YUNA_LOCAL_TOKEN=abc\nYUNA_DATA_KEY=keep-me=\n' });
	const result = ensureLocalEnv(FILE, TEMPLATE, fs);
	assert.deepEqual(result, { created: false, generated: [] });
	assert.deepEqual(writes, []);
	assert.equal(value(files[FILE], 'YUNA_DATA_KEY'), 'keep-me=');
});

test('an empty or missing secret is filled; other lines and line endings are kept', () => {
	const { fs, files } = memoryFs({ [FILE]: 'GEMINI_API_KEY=x\r\nYUNA_LOCAL_TOKEN=\r\nYUNA_DATA_KEY=keep=\r\n' });
	const result = ensureLocalEnv(FILE, TEMPLATE, fs);
	assert.deepEqual(result.generated, ['YUNA_LOCAL_TOKEN']);
	assert.match(files[FILE], /^GEMINI_API_KEY=x\r\nYUNA_LOCAL_TOKEN=[0-9a-f]{64}\r\nYUNA_DATA_KEY=keep=\r\n$/);
	const { fs: fs2, files: files2 } = memoryFs({ [FILE]: 'GEMINI_API_KEY=x\n' });
	assert.deepEqual(ensureLocalEnv(FILE, TEMPLATE, fs2).generated, ['YUNA_LOCAL_TOKEN', 'YUNA_DATA_KEY']);
	assert.ok(value(files2[FILE], 'YUNA_DATA_KEY'));
});

test('without a template the file still gets both secrets', () => {
	const { fs, files } = memoryFs();
	ensureLocalEnv(FILE, null, fs);
	assert.ok(value(files[FILE], 'YUNA_LOCAL_TOKEN') && value(files[FILE], 'YUNA_DATA_KEY'));
});
