import assert from 'node:assert/strict';
import { test } from 'node:test';
import { orbLook, type OrbInput } from './orb.ts';

const base: OrbInput = { interaction: 'idle', micOn: false, busy: false, taskStatus: null, pendingConfirm: false, micMuted: false, speechMuted: false };

test('each assistant state has its own look', () => {
	assert.equal(orbLook(base).state, 'idle');
	assert.equal(orbLook({ ...base, micOn: true, interaction: 'listening' }).state, 'listening');
	assert.equal(orbLook({ ...base, interaction: 'transcribing' }).state, 'thinking');
	assert.equal(orbLook({ ...base, busy: true }).state, 'thinking');
	assert.equal(orbLook({ ...base, taskStatus: 'running' }).state, 'working');
	assert.equal(orbLook({ ...base, interaction: 'speaking' }).state, 'speaking');
	assert.equal(orbLook({ ...base, taskStatus: 'needs_input' }).state, 'asking');
	assert.equal(orbLook({ ...base, taskStatus: 'needs_approval' }).state, 'approval');
	assert.equal(orbLook({ ...base, pendingConfirm: true, interaction: 'speaking' }).state, 'approval'); // waiting on the owner wins
});

test('the microphone is always shown as listening, muted or off', () => {
	assert.equal(orbLook({ ...base, micOn: true }).mic, 'listening');
	assert.equal(orbLook({ ...base, micMuted: true, micOn: true }).mic, 'muted');
	assert.equal(orbLook(base).mic, 'off');
});

test('a muted voice is shown, separately from the microphone', () => {
	assert.equal(orbLook({ ...base, speechMuted: true }).voiceMuted, true);
	assert.equal(orbLook({ ...base, speechMuted: true }).mic, 'off');
});

test('the label says it in words for screen readers', () => {
	assert.match(orbLook({ ...base, taskStatus: 'needs_approval' }).label, /approval/i);
	assert.match(orbLook({ ...base, micMuted: true }).label, /microphone muted/i);
});
