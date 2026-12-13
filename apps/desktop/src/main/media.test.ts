import assert from 'node:assert/strict';
import { test } from 'node:test';
import { permissionRefusal, validateDesktopRequest } from './desktop.ts';
import { decodePng, fitWithin, mediaAllowed, pictureName, sourceForWindow } from './media.ts';
import { checkUploadPath, pathEnv } from './paths.ts';

const id = 'dsk_0123456789ab';
const on = { allowDesktop: true, allowFiles: true, allowScreen: true, allowCamera: true };
const env = pathEnv('C:\\Users\\me', 'C:\\Users\\me\\AppData\\Roaming\\Yuna', { SystemRoot: 'C:\\Windows' });

test('only real PNG bytes are accepted for saving', () => {
	assert.ok(decodePng(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2]).toString('base64')));
	assert.equal(decodePng(Buffer.from('MZ this is a program').toString('base64')), null);
	assert.equal(decodePng(''), null);
});

test('picture names carry the local time and nothing that could leave the folder', () => {
	assert.equal(pictureName('page', new Date(2026, 11, 12, 9, 4, 5)), 'Yuna page 2026-12-12-09-04-05.png');
	assert.ok(!/[\\/.]{2}/.test(pictureName('..\\..\\evil', new Date())));
});

test('vision pictures are downscaled, and a window is found by its handle', () => {
	assert.deepEqual(fitWithin(3840, 2160), { width: 1600, height: 900 });
	assert.deepEqual(fitWithin(800, 600), { width: 800, height: 600 });
	const sources = [{ id: 'window:12:0' }, { id: 'window:123:0' }];
	assert.equal(sourceForWindow(sources, 12)?.id, 'window:12:0');
	assert.equal(sourceForWindow(sources, 0), undefined);
});

test('video is only ever granted to the camera window', () => {
	assert.equal(mediaAllowed('file:///capsule.html', false, false), true);
	assert.equal(mediaAllowed('file:///capsule.html', true, false), false);
	assert.equal(mediaAllowed('file:///media.html?view=camera', true, true), true);
	assert.equal(mediaAllowed('https://example.com', false, true), false);
});

test('keys, password files and protected places are never uploaded', () => {
	assert.equal(checkUploadPath('C:\\Users\\me\\Documents\\report.pdf', 1000, env), null);
	for (const path of ['C:\\Users\\me\\Documents\\.env', 'C:\\Users\\me\\Desktop\\server.pem', 'C:\\Users\\me\\Documents\\passwords.kdbx', 'C:\\Users\\me\\.ssh\\id_rsa']) {
		assert.notEqual(checkUploadPath(path, 100, env), null, path);
	}
	assert.match(String(checkUploadPath('C:\\Users\\me\\Videos\\film.mp4', 900 * 1024 * 1024, env)), /too large/);
});

test('the new commands are typed, and switching a permission off never blocks ending things', () => {
	assert.ok(validateDesktopRequest({ request_id: id, cmd: 'camera', args: { action: 'open' } }).ok);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'camera', args: { action: 'record' } }).ok, false);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'image.save', args: { name: '../x', data_b64: 'aa' } }).ok, false);
	assert.ok(validateDesktopRequest({ request_id: id, cmd: 'screenshot', args: { target: 'window', hwnd: 5 } }).ok);
	const off = { allowDesktop: false, allowFiles: false, allowScreen: false, allowCamera: false };
	assert.match(String(permissionRefusal('camera', off, { action: 'open' })), /Camera access is off/);
	assert.equal(permissionRefusal('camera', off, { action: 'close' }), null);
	assert.match(String(permissionRefusal('screen.share', off, { state: 'on' })), /Screen access is off/);
	assert.equal(permissionRefusal('screen.share', off, { state: 'off' }), null);
	assert.match(String(permissionRefusal('screen.capture', off)), /Screen access is off/);
	assert.match(String(permissionRefusal('files.check_upload', { ...on, allowFiles: false })), /File access is off/);
	assert.equal(permissionRefusal('screen.capture', { ...on, allowDesktop: false }), null);
});
