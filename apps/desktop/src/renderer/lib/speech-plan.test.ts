import assert from 'node:assert/strict';
import { test } from 'node:test';
import { QuietBudget, sentences } from './speech-plan.ts';

test('long replies are spoken sentence by sentence; short fragments stay with their neighbour', () => {
	assert.deepEqual(sentences('Hello there. It is 5 p.m. now! Okay? Fine.'), ['Hello there.', 'It is 5 p.m. now!', 'Okay? Fine.']);
	assert.deepEqual(sentences('नमस्ते। म ठिक छु।'), ['नमस्ते।', 'म ठिक छु।']);
	assert.deepEqual(sentences(''), []);
});

test('after the quiet limit without hearing the user, no new sentence starts', () => {
	let now = 0;
	const budget = new QuietBudget(30_000, () => now);
	budget.heardUser();
	now = 29_000;
	assert.equal(budget.mayContinue(), true);
	now = 31_000;
	assert.equal(budget.mayContinue(), false);
	budget.heardUser(); // the user spoke again: Yuna may answer in full
	assert.equal(budget.mayContinue(), true);
});

test('a limit of 0 means never cut a reply short', () => {
	let now = 0;
	const budget = new QuietBudget(0, () => now);
	now = 10 * 60_000;
	assert.equal(budget.mayContinue(), true);
});
