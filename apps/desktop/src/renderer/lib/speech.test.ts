import assert from 'node:assert/strict';
import { test } from 'node:test';

// Stand-ins for the browser: a speech synthesiser that finishes at once, and audio elements the test can end by hand.
const spoken: string[] = [];
const played: FakeAudio[] = [];
class FakeAudio {
	volume = 1;
	currentTime = 0;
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

/** A 1-second mono 16-bit WAV: loud for the first half, silent for the second. */
function halfLoudWav(): Uint8Array {
	const rate = 24000;
	const out = new Uint8Array(44 + rate * 2);
	const view = new DataView(out.buffer);
	const put = (at: number, text: string) => [...text].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
	put(0, 'RIFF'); view.setUint32(4, 36 + rate * 2, true); put(8, 'WAVE'); put(12, 'fmt ');
	view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true); view.setUint32(24, rate, true);
	view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true); put(36, 'data'); view.setUint32(40, rate * 2, true);
	for (let i = 0; i < rate / 2; i += 1) view.setInt16(44 + i * 2, Math.round(Math.sin((2 * Math.PI * 200 * i) / rate) * 20000), true);
	return out;
}

test('the level follows the voice as it plays, scales with the volume, and is unknown when nothing measurable plays', async () => {
	const speaker = make(async () => halfLoudWav());
	assert.equal(speaker.level(), null); // nothing playing
	speaker.say('Hello there.', 1);
	await tick();
	assert.equal(played.length, 1);
	played[0].currentTime = 0.2;
	const loud = speaker.level();
	assert.ok(loud !== null && loud > 0.3, `expected a clear level, got ${loud}`);
	played[0].currentTime = 0.8;
	assert.equal(speaker.level(), 0); // the silent half
	speaker.volume = 0.5;
	played[0].currentTime = 0.2;
	assert.ok(Math.abs((speaker.level() ?? 0) - loud / 2) < 0.01);
	played[0].end();
	await tick();
	assert.equal(speaker.level(), null); // finished
});

test('the Windows voice cannot be measured, so it reports no level rather than a made-up one', async () => {
	const speaker = make(async () => null);
	speaker.say('Hello.', 1);
	await tick();
	assert.equal(speaker.level(), null);
});
