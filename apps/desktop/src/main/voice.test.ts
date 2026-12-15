import assert from 'node:assert/strict';
import { test } from 'node:test';
import { echoOverlap } from './voice.ts';

test('echo overlap is a number between 0 and 1, whatever the renderer sends', () => {
	assert.equal(echoOverlap({ overlap: 0.42 }), 0.42);
	assert.equal(echoOverlap({ overlap: 7 }), 1);
	assert.equal(echoOverlap({ overlap: -1 }), 0);
	assert.equal(echoOverlap({ overlap: Number.NaN }), 0);
	assert.equal(echoOverlap({ overlap: '0.9' }), 0);
	assert.equal(echoOverlap(null), 0);
	assert.equal(echoOverlap(undefined), 0);
	assert.equal(echoOverlap([0.5]), 0);
});
