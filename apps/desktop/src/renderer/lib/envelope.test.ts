import assert from 'node:assert/strict';
import { test } from 'node:test';
import { levelAt, wavEnvelope } from './envelope.ts';

/** A mono 16-bit WAV: `seconds` of a tone at `amplitude` (0..1), then `quiet` seconds of silence. */
function wav(amplitude: number, seconds: number, quiet = 0, rate = 24000, channels = 1): Uint8Array {
	const frames = Math.round((seconds + quiet) * rate);
	const out = new Uint8Array(44 + frames * 2 * channels);
	const view = new DataView(out.buffer);
	const put = (at: number, text: string) => [...text].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
	put(0, 'RIFF'); view.setUint32(4, 36 + frames * 2 * channels, true); put(8, 'WAVE'); put(12, 'fmt ');
	view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, channels, true); view.setUint32(24, rate, true);
	view.setUint32(28, rate * 2 * channels, true); view.setUint16(32, 2 * channels, true); view.setUint16(34, 16, true); put(36, 'data'); view.setUint32(40, frames * 2 * channels, true);
	for (let frame = 0; frame < Math.round(seconds * rate); frame += 1) {
		const sample = Math.round(Math.sin((2 * Math.PI * 220 * frame) / rate) * amplitude * 32767);
		for (let channel = 0; channel < channels; channel += 1) view.setInt16(44 + (frame * channels + channel) * 2, sample, true);
	}
	return out;
}

test('a loud passage reads loud and the silence after it reads zero', () => {
	const envelope = wavEnvelope(wav(0.5, 0.5, 0.5));
	assert.ok(envelope);
	assert.ok(Math.abs(levelAt(envelope, 0.25) - 0.5 / Math.SQRT2) < 0.02); // a sine's RMS is its peak / sqrt 2
	assert.equal(levelAt(envelope, 0.75), 0);
	assert.equal(levelAt(envelope, 5), 0); // past the end
});

test('louder speech reads louder than quiet speech', () => {
	const quiet = levelAt(wavEnvelope(wav(0.1, 0.2)), 0.1);
	const loud = levelAt(wavEnvelope(wav(0.8, 0.2)), 0.1);
	assert.ok(loud > quiet * 4);
});

test('stereo is averaged and the slice length follows the hop', () => {
	const envelope = wavEnvelope(wav(0.4, 1, 0, 24000, 2), 50);
	assert.ok(envelope);
	assert.equal(envelope.rms.length, 20); // one second in 50 ms slices
});

test('anything that is not 16-bit PCM WAV gives no envelope instead of noise', () => {
	assert.equal(wavEnvelope(new Uint8Array(100)), null);
	assert.equal(wavEnvelope(new Uint8Array(10)), null);
	const text = new TextEncoder().encode('RIFF....WAVEfmt ' + 'x'.repeat(60));
	assert.equal(wavEnvelope(text), null);
	assert.equal(levelAt(null, 1), 0);
	assert.equal(levelAt(wavEnvelope(wav(0.5, 0.1)), Number.NaN), 0);
});
