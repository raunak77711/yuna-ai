import assert from 'node:assert/strict';
import { test } from 'node:test';
import { validSettings } from './settings-check.ts';

test('good values pass through and unknown keys are dropped', () => {
	assert.deepEqual(validSettings({ theme: 'light', volume: 0.4, sounds: false, bogus: 1 }), { theme: 'light', volume: 0.4, sounds: false });
});

test('the wrong type never gets in', () => {
	assert.deepEqual(validSettings({ speechRate: '1.2', sounds: 'yes', hotkey: 5, localVoice: 1, naturalVoice: ['af_heart'], capsuleX: '10' }), {});
	assert.deepEqual(validSettings({ speechRate: Number.NaN, volume: Number.POSITIVE_INFINITY, endOfSpeechMs: null }), {});
});

test('a choice that does not exist is refused, one that does is kept', () => {
	assert.deepEqual(validSettings({ localVoice: 'robot', voiceMode: 'telepathy', edge: 'middle' }), {});
	assert.deepEqual(validSettings({ localVoice: 'windows', voiceMode: 'local-whisper', edge: 'left', speech: 'screen-reader' }), { localVoice: 'windows', voiceMode: 'local-whisper', edge: 'left', speech: 'screen-reader' });
});

test('numbers are held to the range the sliders offer', () => {
	assert.deepEqual(validSettings({ speechRate: 9, volume: -3, followUpSeconds: 0, textScale: 0.1, quietAfterSeconds: 0 }), { speechRate: 1.5, volume: 0, followUpSeconds: 2, textScale: 0.9, quietAfterSeconds: 0 });
});

test('a dragged position may be reset to null, but nothing else may be null', () => {
	assert.deepEqual(validSettings({ capsuleX: null, orbY: 120.5 }), { capsuleX: null, orbY: 120.5 });
	assert.deepEqual(validSettings({ hotkey: null, volume: null, theme: null }), {});
});

test('long text is refused and anything that is not an object gives nothing', () => {
	assert.deepEqual(validSettings({ voiceName: 'x'.repeat(201) }), {});
	assert.deepEqual(validSettings({ voiceName: 'Microsoft Zira' }), { voiceName: 'Microsoft Zira' });
	for (const bad of [null, undefined, 'theme', 7, ['theme']]) assert.deepEqual(validSettings(bad), {});
	assert.deepEqual(validSettings(JSON.parse('{"__proto__": {"theme": "light"}}')), {});
});

test('a damaged blocked app is dropped without unblocking the others', () => {
	const spotify = { id: 'exe:spotify', name: 'Spotify' };
	assert.deepEqual(validSettings({ blockedApps: [null, 5, { id: 'spotify' }, { id: 'exe:' }, { id: 7 }, spotify, { id: 'EXE:Spotify', name: 'Spotify' }, { id: 'app:A.B_c!App' }] }).blockedApps, [{ id: 'EXE:Spotify', name: 'Spotify' }, { id: 'app:A.B_c!App', name: 'A.B_c!App' }]);
	assert.deepEqual(validSettings({ blockedApps: 'exe:spotify' }), {}); // not a list: the old one stays
	assert.deepEqual(validSettings({ blockedApps: [] }), { blockedApps: [] });
});
