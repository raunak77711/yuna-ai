// How loud a sentence of Yuna's own voice is, moment by moment, read from the samples she is about to play. The orb and
// waveform follow this while she speaks. It is measured from the audio itself rather than by routing the element through
// an AudioContext, which would ignore the output device chosen in Settings.

export type Envelope = { hopMs: number; rms: Float32Array };

/** RMS of each `hopMs` slice (0..1) of a 16-bit PCM WAV, or null for anything else. */
export function wavEnvelope(input: ArrayBuffer | Uint8Array, hopMs = 20): Envelope | null {
	const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
	if (bytes.byteLength < 44) return null;
	const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
	const tag = (at: number) => String.fromCharCode(view.getUint8(at), view.getUint8(at + 1), view.getUint8(at + 2), view.getUint8(at + 3));
	if (tag(0) !== 'RIFF' || tag(8) !== 'WAVE') return null;
	let channels = 0;
	let rate = 0;
	let bits = 0;
	let format = 0;
	for (let at = 12; at + 8 <= bytes.byteLength; ) {
		const size = view.getUint32(at + 4, true);
		const body = at + 8;
		if (tag(at) === 'fmt ' && body + 16 <= bytes.byteLength) {
			format = view.getUint16(body, true);
			channels = view.getUint16(body + 2, true);
			rate = view.getUint32(body + 4, true);
			bits = view.getUint16(body + 14, true);
		} else if (tag(at) === 'data') {
			if (format !== 1 || bits !== 16 || channels < 1 || channels > 2 || rate < 8000) return null;
			const frames = Math.floor(Math.min(size, bytes.byteLength - body) / (2 * channels));
			const perHop = Math.max(1, Math.round((rate * hopMs) / 1000));
			const rms = new Float32Array(Math.ceil(frames / perHop));
			for (let hop = 0; hop < rms.length; hop += 1) {
				const from = hop * perHop;
				const to = Math.min(frames, from + perHop);
				let sum = 0;
				for (let frame = from; frame < to; frame += 1) {
					let mixed = 0;
					for (let channel = 0; channel < channels; channel += 1) mixed += view.getInt16(body + (frame * channels + channel) * 2, true) / 32768;
					mixed /= channels;
					sum += mixed * mixed;
				}
				rms[hop] = Math.sqrt(sum / Math.max(1, to - from));
			}
			return { hopMs, rms };
		}
		at = body + size + (size % 2); // chunks are padded to an even length
	}
	return null;
}

/** The loudness `seconds` into the sentence: the louder of the two slices around it, so short syllables aren't skipped. */
export function levelAt(envelope: Envelope | null, seconds: number): number {
	if (!envelope || !(seconds >= 0)) return 0;
	const index = Math.floor((seconds * 1000) / envelope.hopMs);
	if (index >= envelope.rms.length) return 0;
	return Math.max(envelope.rms[index] ?? 0, envelope.rms[index + 1] ?? 0);
}
