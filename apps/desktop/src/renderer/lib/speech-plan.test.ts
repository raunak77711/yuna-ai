import assert from 'node:assert/strict';
import { test } from 'node:test';
import { enqueue, QuietBudget, sentences, startQuickly } from './speech-plan.ts';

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

test('a reply goes ahead of a queued reading, never in the middle of a reply', () => {
	const reading = [{ text: 'p1', longForm: true }, { text: 'p2', longForm: true }];
	const queue = enqueue(reading, [{ text: 'Reading Dune.', longForm: false }]);
	assert.deepEqual(queue.map((q) => q.text), ['Reading Dune.', 'p1', 'p2']);
	const second = enqueue(queue, [{ text: 'Also.', longForm: false }]);
	assert.deepEqual(second.map((q) => q.text), ['Reading Dune.', 'Also.', 'p1', 'p2']);
	assert.deepEqual(enqueue(second, [{ text: 'p3', longForm: true }]).map((q) => q.text), ['Reading Dune.', 'Also.', 'p1', 'p2', 'p3']);
});

test('a long first sentence is cut at its first comma so speech starts sooner; short ones and later ones are left alone', () => {
	const long = 'I found your project folder on the desktop, so I opened it in Visual Studio Code for you.';
	assert.deepEqual(startQuickly([long, 'Anything else?']), ['I found your project folder on the desktop,', 'so I opened it in Visual Studio Code for you.', 'Anything else?']);
	assert.deepEqual(startQuickly(['Done, thanks.', 'Next.']), ['Done, thanks.', 'Next.']);
	assert.deepEqual(startQuickly(['A very long first sentence with no comma anywhere in it at all that just keeps on going.']), ['A very long first sentence with no comma anywhere in it at all that just keeps on going.']);
	assert.deepEqual(startQuickly(['Yes, ' + 'x'.repeat(80) + ', ok']), ['Yes, ' + 'x'.repeat(80) + ', ok']); // the only early comma is under 20 characters in
});
