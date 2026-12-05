import assert from 'node:assert/strict';
import { test } from 'node:test';
import { checkDocumentPath, protectedReason } from './paths.ts';

const env = {
	home: 'C:\\Users\\me',
	windir: 'C:\\Windows',
	programFiles: ['C:\\Program Files', 'C:\\Program Files (x86)'],
	programData: 'C:\\ProgramData',
	appData: 'C:\\Users\\me\\AppData\\Roaming',
	localAppData: 'C:\\Users\\me\\AppData\\Local',
	yunaData: 'C:\\Users\\me\\AppData\\Roaming\\Yuna',
};

test('system, program and app-data folders are protected', () => {
	const paths = [
		'C:\\Windows\\System32\\drivers\\etc\\hosts',
		'c:\\windows',
		'C:\\Program Files\\App\\a.txt',
		'C:\\ProgramData\\cache',
		'C:\\Users\\me\\AppData\\Roaming\\Yuna\\token',
		'C:\\Users\\me\\AppData\\Local\\Google\\Chrome\\Login Data',
		'C:\\Users\\me\\.ssh\\id_rsa',
		'C:\\Users\\me\\.aws\\credentials',
		'C:\\',
		'C:\\Users\\me',
	];
	for (const p of paths) assert.ok(protectedReason(p, env), p);
});

test('ordinary user files are not protected', () => {
	for (const p of ['C:\\Users\\me\\Documents\\book.epub', 'C:\\Users\\me\\Downloads\\paper.pdf', 'D:\\Books\\dune.txt', 'C:\\Users\\me\\Desktop\\Windows notes.txt']) {
		assert.equal(protectedReason(p, env), null, p);
	}
});

test('dot-dot and forward slashes do not slip past the check', () => {
	assert.ok(protectedReason('C:/Users/me/Documents/../../../Windows/win.ini', env));
	assert.ok(protectedReason('C:\\Users\\me\\Documents\\..\\.ssh\\id_rsa', env));
});

test('device, UNC and relative paths are refused', () => {
	for (const p of ['\\\\server\\share\\a.txt', '\\\\?\\C:\\a.txt', 'book.txt', '..\\a.txt', 'CON', 'C:a.txt', 'C:\\Users\\me\\Documents\\nul.txt']) assert.ok(protectedReason(p, env), p);
});

test('only readable document types under 10 MB can be read', () => {
	assert.equal(checkDocumentPath('C:\\Users\\me\\Documents\\b.epub', 1000, env), null);
	assert.equal(checkDocumentPath('C:\\Users\\me\\Documents\\b.MD', 1000, env), null);
	assert.match(String(checkDocumentPath('C:\\Users\\me\\Documents\\b.exe', 10, env)), /can't read/);
	assert.match(String(checkDocumentPath('C:\\Users\\me\\Documents\\b.pdf', 11 * 1024 * 1024, env)), /too large/);
	assert.match(String(checkDocumentPath('C:\\Users\\me\\.ssh\\notes.txt', 10, env)), /protected/);
});
