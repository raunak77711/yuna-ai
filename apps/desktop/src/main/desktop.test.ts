import assert from 'node:assert/strict';
import { test } from 'node:test';
import { acceleratorKeys, cannotBlock, pathsToCheck, permissionRefusal, validateDesktopRequest, VOICE_SETTINGS, voiceSetting, winhostOutdated, withoutContent } from './desktop.ts';
import { defaultSettings } from '../shared/contracts.ts';

const id = 'dsk_0123456789ab';

test('allowed commands pass with typed arguments', () => {
	const ok = validateDesktopRequest({ request_id: id, cmd: 'volume.set', args: { level: 30 } });
	assert.deepEqual(ok, { ok: true, id, cmd: 'volume.set', args: { level: 30 } });
});

test('anything not on the list is refused, whatever the agent says', () => {
	for (const cmd of ['shell.run', 'process.start', 'files.delete', 'registry.set']) {
		const result = validateDesktopRequest({ request_id: id, cmd, args: {} });
		assert.equal(result.ok, false);
	}
});

test('arguments are checked per command', () => {
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'volume.set', args: { level: 900 } }).ok, false);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'keys.press', args: { key: 'delete' } }).ok, false);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'open.uri', args: { uri: 'file:///C:/Windows/System32/cmd.exe' } }).ok, false);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'open.uri', args: { uri: 'vscode://file/C:/Users/me/project' } }).ok, true);
	assert.equal(validateDesktopRequest({ request_id: 'bogus', cmd: 'volume.get', args: {} }).ok, false);
});

test('vscode links are limited to opening a folder and handing Claude Code a prompt, not any extension\'s URL handler', () => {
	const open = (uri: string) => validateDesktopRequest({ request_id: id, cmd: 'open.uri', args: { uri } }).ok;
	assert.equal(open('vscode://file/C:/Users/me/project'), true);
	assert.equal(open('vscode://anthropic.claude-code/open?prompt=fix%20the%20tests'), true);
	assert.equal(open('vscode://vscode.git/clone?url=https%3A%2F%2Fexample.com%2Frepo.git'), false); // would start a clone
	assert.equal(open('vscode://some.extension/anything'), false);
	assert.equal(open('vscode:extension/some.extension'), false); // would open an install page
	assert.equal(open('vscode-insiders://file/C:/x'), false);
});

test('unknown extra arguments are dropped, not passed to the helper', () => {
	const result = validateDesktopRequest({ request_id: id, cmd: 'volume.get', args: { sneaky: 'x' } });
	assert.ok(result.ok);
	assert.deepEqual(result.ok && result.args, {});
});

test('the shortcut maps to the keys the helper polls', () => {
	assert.deepEqual(acceleratorKeys('Control+Space'), [0x11, 0x20]);
	assert.deepEqual(acceleratorKeys('Control+Alt+Y'), [0x11, 0x12, 0x59]);
	assert.equal(acceleratorKeys('Control+F13'), null);
});

test('local OCR of a window is allowed, typed, and takes nothing else', () => {
	assert.deepEqual(validateDesktopRequest({ request_id: id, cmd: 'ocr.read', args: { hwnd: 1234 } }), { ok: true, id, cmd: 'ocr.read', args: { hwnd: 1234 } });
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'ocr.read', args: { hwnd: -1 } }).ok, false);
	const extra = validateDesktopRequest({ request_id: id, cmd: 'ocr.read', args: { path: 'C:/secret.png' } });
	assert.ok(extra.ok);
	assert.deepEqual(extra.ok && extra.args, {});
});

test('reading the screen with OCR is screen access: refused when Screen access is off', () => {
	const off = { allowDesktop: true, allowFiles: true, allowScreen: false };
	assert.match(String(permissionRefusal('ocr.read', off)), /Screen access is off/);
	assert.match(String(permissionRefusal('screenshot', off)), /Screen access is off/);
	assert.equal(permissionRefusal('ocr.read', { ...off, allowScreen: true }), null);
	assert.equal(permissionRefusal('volume.set', off), null);
	assert.match(String(permissionRefusal('files.find', { ...off, allowFiles: false })), /File access is off/);
	assert.match(String(permissionRefusal('volume.set', { ...off, allowDesktop: false })), /Windows actions are off/);
});

test('reading a document is file access, read by the shell, and takes only a path', () => {
	const read = validateDesktopRequest({ request_id: id, cmd: 'document.read', args: { path: 'C:/Users/me/book.epub', mode: 'write' } });
	assert.ok(read.ok);
	assert.deepEqual(read.ok && read.args, { path: 'C:/Users/me/book.epub' });
	const on = { allowDesktop: false, allowFiles: true, allowScreen: false };
	assert.equal(permissionRefusal('document.read', on), null);
	assert.match(String(permissionRefusal('document.read', { ...on, allowFiles: false })), /File access is off/);
});

test('file changes are typed, file access, and name every path the shell must check', () => {
	const move = validateDesktopRequest({ request_id: id, cmd: 'files.move', args: { path: 'C:/Users/me/a.txt', to_folder: 'C:/Users/me/Documents', overwrite: true } });
	assert.ok(move.ok);
	assert.deepEqual(move.ok && move.args, { path: 'C:/Users/me/a.txt', to_folder: 'C:/Users/me/Documents' }); // no overwrite, ever
	assert.deepEqual(pathsToCheck('files.move', { path: 'a', to_folder: 'b' }), ['a', 'b']);
	assert.deepEqual(pathsToCheck('files.recycle', { path: 'a', recursive: true }), ['a']);
	assert.deepEqual(pathsToCheck('volume.set', { level: 3 }), []);
	assert.deepEqual(pathsToCheck('files.move', { path: 'a', to_folder: 'Documents' }), ['a']);
	assert.deepEqual(pathsToCheck('files.create_folder', { in_folder: 'C:/x', name: 'n' }), ['C:/x']);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'files.delete', args: { path: 'C:/x' } }).ok, false); // permanent delete doesn't exist
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'windows.state', args: { hwnd: 5, state: 'close' } }).ok, false);
	const off = { allowDesktop: true, allowFiles: false, allowScreen: true };
	for (const cmd of ['files.info', 'files.move', 'files.create_folder', 'files.recycle']) assert.match(String(permissionRefusal(cmd, off)), /File access is off/);
	assert.match(String(permissionRefusal('clipboard.read', { ...off, allowDesktop: false })), /Windows actions are off/);
});

test('controls are worked by reference only, and reading a window is screen access', () => {
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'ui.act', args: { ref: 's12.3', action: 'set', value: 'Asha' } }).ok, true);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'ui.act', args: { ref: 'anything', action: 'click' } }).ok, false);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'ui.act', args: { ref: 's1.1', action: 'run' } }).ok, false);
	const off = { allowDesktop: true, allowFiles: true, allowScreen: false };
	assert.match(String(permissionRefusal('ui.snapshot', off)), /Screen access is off/);
	assert.match(String(permissionRefusal('ui.act', off, { ref: 's1.1', action: 'read' })), /Screen access is off/);
	assert.equal(permissionRefusal('ui.act', off, { ref: 's1.1', action: 'click' }), null);
	assert.deepEqual(withoutContent('ui.act', { done: false, verified: false, options: ['a'] }, false), { done: false, verified: false });
	assert.deepEqual(withoutContent('ui.act', { done: true, value: 'x' }, true), { done: true, value: 'x' });
	assert.match(String(permissionRefusal('windows.close', { ...off, allowDesktop: false })), /Windows actions are off/);
});

test('a browser only opens web addresses, and a password can never travel through the shell', () => {
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'browsers.open', args: { url: 'file:///C:/x.html' } }).ok, false);
	assert.equal(validateDesktopRequest({ request_id: id, cmd: 'browsers.open', args: { url: 'https://example.com', which: 'firefox', background: true } }).ok, true);
	const save = validateDesktopRequest({ request_id: id, cmd: 'accounts.save', args: { site: 'x.com', account: 'me', password: 'hunter2' } });
	assert.deepEqual(save.ok && save.args, { site: 'x.com', account: 'me' });
});

test('an old helper build is recognised', () => {
	assert.equal(winhostOutdated('1.4.0'), true);
	assert.equal(winhostOutdated('unknown'), true);
	assert.equal(winhostOutdated('2.0.0'), true); // no screen.grab or grounded pointer
	assert.equal(winhostOutdated('2.1.0'), true); // can't scroll a point it was shown, or read Chromium apps' controls
	assert.equal(winhostOutdated('2.2.0'), true); // doesn't know about blocked apps
	assert.equal(winhostOutdated('2.3.0'), false);
	assert.equal(winhostOutdated('2.4.1'), false);
	assert.equal(winhostOutdated('3.0.0'), false);
});

test('grounded pointer actions and window pictures: typed, bounded, and screen access is required to look', () => {
	const ask = (cmd: string, args: object) => validateDesktopRequest({ request_id: 'dsk_0123456789ab', cmd, args });
	const rect = { x: -1920, y: 0, w: 1920, h: 1080 }; // a monitor left of the main one has negative coordinates
	assert.ok(ask('mouse', { action: 'hover', x: -900, y: 300, expect_hwnd: 4242, expect_rect: rect, require_foreground: true, hold_ms: 400 }).ok);
	assert.ok(ask('screen.grab', { hwnd: 4242, max_side: 1568 }).ok && ask('screen.grab', { picture: false }).ok);
	assert.ok(!ask('screen.grab', { max_side: 99_999 }).ok);
	assert.ok(!ask('mouse', { action: 'click', x: 1, y: 1, expect_rect: { ...rect, w: 0 } }).ok);
	assert.ok(!ask('mouse', { action: 'teleport', x: 1, y: 1 }).ok);
	const allow = { allowDesktop: true, allowFiles: true, allowScreen: false };
	assert.match(permissionRefusal('screen.grab', allow) ?? '', /Screen access/);
	assert.equal(permissionRefusal('screen.grab', { ...allow, allowScreen: true }), null);
	assert.match(permissionRefusal('mouse', { ...allow, allowDesktop: false }) ?? '', /Windows actions/);
});

test('settings by voice: only listed ones, only valid values, never the shortcut or Windows actions', () => {
	assert.deepEqual(voiceSetting('theme', 'light'), { key: 'theme', value: 'light' });
	assert.equal(voiceSetting('theme', 'pink'), null);
	assert.equal(voiceSetting('textScale', 40), null);
	assert.equal(voiceSetting('allowCamera', true), null);
	assert.deepEqual(voiceSetting('allowCamera', false), { key: 'allowCamera', value: false });
	for (const key of ['hotkey', 'allowDesktop', 'micDeviceId', '__proto__', 'constructor']) assert.equal(voiceSetting(key, true), null);
	for (const key of Object.keys(VOICE_SETTINGS)) assert.ok(key in defaultSettings, key);
});

test('chat windows, the magnifier, code files and the widget pass; anything wider does not', () => {
	const ask = (cmd: string, args: object) => validateDesktopRequest({ request_id: 'dsk_0123456789ab', cmd, args }).ok;
	assert.ok(ask('ui.act', { ref: 'c12.4', action: 'click' }) && ask('magnifier', {}) && ask('magnifier', { on: true, level: 200, view: 'lens' }) && ask('widget', { show: true }));
	assert.ok(ask('open.uri', { uri: 'whatsapp://' }) && ask('code.save', { name: 'prime_check.py', text: 'print(1)' }));
	for (const name of ['../x.py', 'run.bat', 'setup.exe', 'a.lnk', 'C:x.py', 'x.py.cmd', 'x.py:evil', '.py', 'a b.py']) assert.ok(!ask('code.save', { name, text: 'x' }), name);
	assert.ok(!ask('magnifier', { level: 99_999 }) && !ask('open.uri', { uri: 'file:///C:/x' }));
	const allow = { allowDesktop: true, allowFiles: false, allowScreen: true };
	assert.match(permissionRefusal('code.save', allow) ?? '', /File access/);
	assert.equal(permissionRefusal('widget', { ...allow, allowDesktop: false }), null);
});

test('blocked apps: a helper that cannot enforce them does nothing, and the agent cannot change the list', () => {
	assert.match(cannotBlock(1, '2.2.0') ?? '', /out of date/);
	assert.match(cannotBlock(1, '') ?? '', /missing/);
	assert.equal(cannotBlock(0, '2.2.0'), null);
	assert.equal(cannotBlock(3, '2.3.0'), null);
	assert.equal(voiceSetting('blockedApps', []), null);
	for (const cmd of ['apps.programs', 'blocked.picture']) assert.equal(validateDesktopRequest({ request_id: id, cmd, args: {} }).ok, false);
	const sneaky = validateDesktopRequest({ request_id: id, cmd: 'windows.list', args: { blocked_apps: [] } });
	assert.ok(sneaky.ok && !('blocked_apps' in sneaky.args));
});

test('the zoom takes a named section or a rectangle, within limits', () => {
	const ask = (args: unknown) => validateDesktopRequest({ request_id: 'dsk_0123456789ab', cmd: 'zoom', args }).ok;
	assert.ok(ask({ mode: 'grid' }) && ask({ mode: 'section', section: 'middle', level: 200 }) && ask({ mode: 'rect', rect: { x: -1900, y: 5, w: 10, h: 10 } }));
	assert.ok(!ask({ mode: 'rect' }) && !ask({ mode: 'section', section: '7' }) && !ask({ mode: 'lens', level: 10_000 }));
});

test('the zoom needs screen access, but can always be closed', () => {
	const off = { allowDesktop: true, allowFiles: true, allowScreen: false };
	for (const mode of ['lens', 'section', 'grid', 'rect', 'closer', 'farther']) assert.match(permissionRefusal('zoom', off, { mode }) ?? '', /Screen access is off/);
	assert.equal(permissionRefusal('zoom', off, { mode: 'off' }), null);
	assert.equal(permissionRefusal('zoom', { ...off, allowDesktop: false, allowScreen: true }, { mode: 'lens' }), null);
});
