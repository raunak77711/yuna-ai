import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fromLocalInput, repeatLabel, toLocalInput } from './reminders.ts';

test('datetime-local values round-trip through milliseconds', () => {
	const ms = new Date(2026, 11, 3, 9, 15).getTime();
	assert.equal(toLocalInput(ms), '2026-12-03T09:15');
	assert.equal(fromLocalInput('2026-12-03T09:15'), ms);
});

test('invalid times are refused, not rolled over', () => {
	assert.equal(fromLocalInput(''), null);
	assert.equal(fromLocalInput('2026-02-30T10:00'), null);
	assert.equal(fromLocalInput('tomorrow'), null);
});

test('repeat labels match what the agent stores', () => {
	assert.equal(repeatLabel(''), 'Once');
	assert.equal(repeatLabel('weekly:0'), 'Every Monday');
	assert.equal(repeatLabel('weekdays'), 'Every weekday');
});
