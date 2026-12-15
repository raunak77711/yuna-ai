import assert from 'node:assert/strict';
import { test } from 'node:test';

// Stand-ins for the browser: a speech synthesiser that finishes at once, and audio elements the test can end by hand.
const spoken: string[] = [];
const played: FakeAudio[] = [];
class FakeAudio {
	volume = 1;
	paused = false;
	onplaying: (() => void) | null = null;
	onended: (() => void) | null = null;
	onerror: (() => void) | null = null;
	src: string;
	constructor(src: string) { this.src = src; played.push(this); }
	play() { queueMicrotask(() => this.onplaying?.()); return Promise.resolve(); }
	pause() { this.paused = true; }
	end() { this.onended?.(); }
}
class FakeUtterance { onstart: (() => void) | null = null; onend: (() => void) | null = null; onerror: (() => void) | null = null; rate = 1; volume = 1; voice = null; text: string; constructor(text: string) { this.text = text; } }
Object.assign(globalThis, {
	Audio: FakeAudio,
	SpeechSynthesisUtterance: FakeUtterance,
	window: { speechSynthesis: { getVoices: () => [], cancel: () => undefined, speak: (u: FakeUtterance) => { spoken.push(u.text); queueMicrotask(() => { u.onstart?.(); u.onend?.(); }); } } },
});
URL.createObjectURL = () => 'blob:fake';
URL.revokeObjectURL = () => undefined;

const { Speaker } = await import('./speech.ts');
const WAV = new Uint8Array(100);
const tick = () => new Promise((resolve) => setTimeout(resolve, 5));

function make(synth: (text: string) => Promise<Uint8Array | null>) {
	spoken.length = 0;
	played.length = 0;
	const speaker = new Speaker();
	speaker.synthesize = (text) => synth(text);
	return speaker;
}

test('with the natural voice ready, sentences are played from it and the Windows voice stays quiet', async () => {
	const made: string[] = [];
	const speaker = make(async (text) => { made.push(text); return WAV; });
	speaker.say('I started the song you asked for on Spotify. It is playing on this computer now.', 1);
	await tick();
	assert.equal(played.length, 1);
	assert.equal(made.length, 2); // the second sentence is made while the first plays
	played[0].end();
	await tick();
	assert.equal(played.length, 2);
	assert.deepEqual(spoken, []);
});

test('while the natural voice is loading the Windows voice speaks, and the natural one is not asked again for every sentence', async () => {
	let asked = 0;
	const speaker = make(async () => { asked += 1; return null; });
	speaker.say('I found your project folder on the desktop. I opened it in Visual Studio Code for you. Anything else you need?', 1);
	await tick();
	await tick();
	await tick();
	assert.equal(spoken.join(' '), 'I found your project folder on the desktop. I opened it in Visual Studio Code for you. Anything else you need?');
	assert.ok(spoken.length >= 2);
	assert.equal(asked, 1); // only the first sentence was tried; the rest used the Windows voice at once
});

test('choosing the Windows voice never asks the natural one', async () => {
	let asked = 0;
	const speaker = make(async () => { asked += 1; return WAV; });
	speaker.engine = 'windows';
	speaker.say('Hello.', 1);
	await tick();
	assert.equal(asked, 0);
	assert.deepEqual(spoken, ['Hello.']);
});

test('cancel stops the sentence that is playing and drops the ones that were waiting', async () => {
	const speaker = make(async () => WAV);
	const done: boolean[] = [];
	speaker.read('First part. Second part.', (completed) => done.push(completed));
	await tick();
	assert.equal(played.length, 1);
	speaker.cancel();
	assert.equal(played[0].paused, true);
	played[0].end(); // a late "ended" from the stopped element must not start the next sentence
	await tick();
	assert.equal(played.length, 1);
	assert.deepEqual(done, [false]);
	assert.equal(speaker.speaking, false);
});

test('a cancel while a sentence is still being made drops it when it arrives', async () => {
	let release: (value: Uint8Array) => void = () => undefined;
	const speaker = make(() => new Promise<Uint8Array>((resolve) => { release = resolve; }));
	speaker.say('Slow one.', 1);
	await tick();
	speaker.cancel();
	release(WAV);
	await tick();
	assert.equal(played.length, 0);
	assert.deepEqual(spoken, []);
});
