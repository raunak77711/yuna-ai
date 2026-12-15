// The single owner of microphone capture. Every recognition path (command utterances for local Whisper, the local
// wake-phrase check, Gemini Live streaming) is fed from this one pipeline; nothing else opens the microphone.
import workletUrl from './capture-worklet.js?url';

export const SAMPLE_RATE = 16000;
const FRAME_MS = 20;

// ptt: push-to-talk, records everything until the shortcut is released (no voice-activity cut-off).
export type Route = 'off' | 'command' | 'wake' | 'live' | 'ptt';

export interface AudioCallbacks {
	level: (rms: number) => void; // real input amplitude, drives the waveform
	speechStart: () => void; // barge-in: stop speaking, hold browser actions
	/** `overlap`: the share of the utterance recorded while Yuna's own voice was playing (0..1), for the echo guard. */
	utterance: (wav: ArrayBuffer, route: Route, durationMs: number, overlap: number) => void;
	liveChunk: (pcm16Base64: string) => void;
	error: (message: string) => void;
}

export class AudioManager {
	private context: AudioContext | null = null;
	private stream: MediaStream | null = null;
	private node: AudioWorkletNode | null = null;
	route: Route = 'off';
	private noiseFloor = 0.004;
	private speechFrames = 0;
	private silenceFrames = 0;
	private overlapFrames = 0; // frames of the current utterance recorded while Yuna was talking
	private inSpeech = false;
	private segment: Float32Array[] = [];
	private preRoll: Float32Array[] = [];
	private liveBuffer: Float32Array[] = [];
	private held: Float32Array[] = [];
	sensitivity = 0.5;
	outputActive = false; // Yuna is talking: require clearer speech to count as barge-in (speaker echo)
	endOfSpeechMs = 750; // Settings → Voice: a pause this long ends what the owner is saying; shorter pauses don't
	sealed = false; // words from a page or the screen are being read out: the cloud voice gets silence, barge-in or not

	constructor(private readonly callbacks: AudioCallbacks) {}

	get active(): boolean {
		return this.stream !== null;
	}

	async open(deviceId = 'default'): Promise<void> {
		if (this.stream) return;
		try {
			this.stream = await navigator.mediaDevices.getUserMedia({
				audio: {
					deviceId: deviceId && deviceId !== 'default' ? { exact: deviceId } : undefined,
					channelCount: 1,
					echoCancellation: true,
					noiseSuppression: true,
					autoGainControl: true,
				},
			});
		} catch (error) {
			const name = (error as DOMException).name;
			this.callbacks.error(
				name === 'NotAllowedError' ? 'Microphone access is blocked. Allow it in Windows privacy settings.' : name === 'NotFoundError' ? 'No microphone found.' : 'The microphone could not be opened.',
			);
			throw error;
		}
		// The context resamples the device rate (often 48 kHz) to 16 kHz for us.
		this.context = new AudioContext({ sampleRate: SAMPLE_RATE, latencyHint: 'interactive' });
		await this.context.audioWorklet.addModule(workletUrl);
		const source = this.context.createMediaStreamSource(this.stream);
		this.node = new AudioWorkletNode(this.context, 'yuna-capture');
		this.node.port.onmessage = (event) => this.onFrame(event.data as Float32Array);
		source.connect(this.node);
		// Device unplugged: report it and release everything.
		this.stream.getAudioTracks()[0].addEventListener('ended', () => {
			this.callbacks.error('The microphone was disconnected.');
			void this.close();
		});
	}

	setRoute(route: Route): void {
		this.route = route;
		this.reset();
		if (route === 'ptt') this.held = [...this.preRoll]; // up to 500 ms from before the hold was confirmed
	}

	/** Ends push-to-talk and returns the recording (null if it was too short to be speech). */
	finishPtt(): { wav: ArrayBuffer; durationMs: number } | null {
		const frames = this.held;
		this.held = [];
		const durationMs = frames.length * FRAME_MS;
		let energy = 0;
		for (const frame of frames) for (let i = 0; i < frame.length; i += 4) energy = Math.max(energy, Math.abs(frame[i]));
		if (durationMs < 350 || energy < 0.01) return null;
		return { wav: encodeWav(concat(frames)), durationMs };
	}

	private reset(): void {
		this.inSpeech = false;
		this.speechFrames = 0;
		this.silenceFrames = 0;
		this.overlapFrames = 0;
		this.segment = [];
		this.liveBuffer = [];
	}

	private onFrame(frame: Float32Array): void {
		let sum = 0;
		let peak = 0;
		for (let i = 0; i < frame.length; i++) {
			sum += frame[i] * frame[i];
			peak = Math.max(peak, Math.abs(frame[i]));
		}
		const rms = Math.sqrt(sum / frame.length);
		this.callbacks.level(peak > 0.99 ? 1 : rms); // clipping shows as full scale
		if (this.route === 'off') {
			// Warm but unrouted (the shortcut is down, hold not yet confirmed): keep a short pre-roll only, in memory.
			this.preRoll.push(frame);
			if (this.preRoll.length > 25) this.preRoll.shift();
			return;
		}
		if (this.route === 'ptt') {
			if (this.held.length < 60_000 / FRAME_MS) this.held.push(frame);
			this.preRoll.push(frame);
			if (this.preRoll.length > 15) this.preRoll.shift();
			return;
		}

		if (this.route === 'live') {
			// Echo guard: while Yuna is talking, her own voice from the speakers must not reach Gemini as "the user".
			// Silence is sent instead until the user clearly speaks over her (barge-in), then the real audio flows.
			const guarded = this.sealed || (this.outputActive && !this.inSpeech);
			this.liveBuffer.push(guarded ? new Float32Array(frame.length) : frame);
			if (this.liveBuffer.length >= 5) {
				this.callbacks.liveChunk(toBase64(floatToPcm16(concat(this.liveBuffer))));
				this.liveBuffer = [];
			}
		}

		// Energy VAD with an adaptive noise floor. Sensitivity 0..1 maps to a 4.5x..1.8x threshold over the floor.
		if (!this.inSpeech) this.noiseFloor = this.noiseFloor * 0.98 + Math.min(rms, 0.05) * 0.02;
		const factor = 4.5 - this.sensitivity * 2.7;
		const threshold = Math.max(0.008, this.noiseFloor * factor) * (this.outputActive ? 2.5 : 1);
		const voiced = rms > threshold;

		this.preRoll.push(frame);
		if (this.preRoll.length > 15) this.preRoll.shift(); // 300 ms kept so the first syllable isn't clipped

		if (!this.inSpeech) {
			this.speechFrames = voiced ? this.speechFrames + 1 : 0;
			const needed = this.outputActive ? 12 : 4; // 240 ms of clear speech to barge in over Yuna, else 80 ms
			if (this.speechFrames >= needed) {
				this.inSpeech = true;
				this.silenceFrames = 0;
				this.overlapFrames = this.outputActive ? this.preRoll.length : 0;
				this.segment = [...this.preRoll];
				if (this.route === 'live' && this.outputActive && !this.sealed) { // never replay audio of private words
					// Barge-in over Yuna: the user's first syllables were replaced by silence above; send them now.
					this.liveBuffer = [...this.preRoll.slice(-12)];
				}
				this.callbacks.speechStart();
			}
			return;
		}
		this.segment.push(frame);
		if (this.outputActive) this.overlapFrames += 1;
		this.silenceFrames = voiced ? 0 : this.silenceFrames + 1;
		const maxMs = this.route === 'wake' ? 3500 : 15000;
		const endSilenceMs = this.route === 'wake' ? 450 : Math.min(3000, Math.max(300, this.endOfSpeechMs));
		const durationMs = this.segment.length * FRAME_MS;
		if (this.silenceFrames * FRAME_MS >= endSilenceMs || durationMs >= maxMs) {
			const samples = concat(this.segment);
			const route = this.route;
			const overlap = Math.min(1, this.overlapFrames / Math.max(1, this.segment.length));
			this.reset();
			if (route !== 'live' && durationMs > 300) this.callbacks.utterance(encodeWav(samples), route, durationMs, overlap);
		}
	}

	async close(): Promise<void> {
		this.route = 'off';
		this.node?.disconnect();
		this.stream?.getTracks().forEach((track) => track.stop()); // the OS mic indicator turns off
		await this.context?.close().catch(() => undefined);
		this.node = null;
		this.stream = null;
		this.context = null;
		this.reset();
	}
}

function concat(chunks: Float32Array[]): Float32Array {
	const out = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
	let offset = 0;
	for (const chunk of chunks) {
		out.set(chunk, offset);
		offset += chunk.length;
	}
	return out;
}

function floatToPcm16(samples: Float32Array): Int16Array {
	const out = new Int16Array(samples.length);
	for (let i = 0; i < samples.length; i++) out[i] = Math.max(-32768, Math.min(32767, Math.round(samples[i] * 32767)));
	return out;
}

function toBase64(pcm: Int16Array): string {
	const bytes = new Uint8Array(pcm.buffer);
	let binary = '';
	for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
	return btoa(binary);
}

export function encodeWav(samples: Float32Array): ArrayBuffer {
	const pcm = floatToPcm16(samples);
	const buffer = new ArrayBuffer(44 + pcm.byteLength);
	const view = new DataView(buffer);
	const write = (offset: number, text: string) => [...text].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
	write(0, 'RIFF');
	view.setUint32(4, 36 + pcm.byteLength, true);
	write(8, 'WAVE');
	write(12, 'fmt ');
	view.setUint32(16, 16, true);
	view.setUint16(20, 1, true);
	view.setUint16(22, 1, true);
	view.setUint32(24, SAMPLE_RATE, true);
	view.setUint32(28, SAMPLE_RATE * 2, true);
	view.setUint16(32, 2, true);
	view.setUint16(34, 16, true);
	write(36, 'data');
	view.setUint32(40, pcm.byteLength, true);
	new Int16Array(buffer, 44).set(pcm);
	return buffer;
}

// Gemini Live audio out (24 kHz PCM16). Scheduled gap-free; flush() stops everything at once on interruption.
export class LivePlayer {
	private context: AudioContext | null = null;
	private analyser: AnalyserNode | null = null;
	private samples = new Float32Array(512);
	private nextTime = 0;
	private sources: AudioBufferSourceNode[] = [];
	onLevel: (rms: number) => void = () => undefined;
	onState: (playing: boolean) => void = () => undefined;
	volume = 1;

	/** What the speakers are playing right now (not what was queued): drives the speaking waveform. */
	level(): number {
		if (!this.analyser || !this.sources.length) return 0;
		this.analyser.getFloatTimeDomainData(this.samples);
		let sum = 0;
		for (let i = 0; i < this.samples.length; i++) sum += this.samples[i] * this.samples[i];
		return Math.sqrt(sum / this.samples.length);
	}

	play(pcm16Base64: string, rate: number): void {
		if (!this.context) {
			this.context = new AudioContext({ latencyHint: 'interactive' });
			this.analyser = this.context.createAnalyser();
			this.analyser.fftSize = 512;
			this.analyser.connect(this.context.destination);
			void applySink(this.context, this.sinkId);
		}
		const binary = atob(pcm16Base64);
		const pcm = new Int16Array(binary.length / 2);
		for (let i = 0; i < pcm.length; i++) pcm[i] = binary.charCodeAt(i * 2) | (binary.charCodeAt(i * 2 + 1) << 8);
		const buffer = this.context.createBuffer(1, pcm.length, rate);
		const channel = buffer.getChannelData(0);
		let sum = 0;
		for (let i = 0; i < pcm.length; i++) {
			channel[i] = (pcm[i] / 32768) * this.volume;
			sum += channel[i] * channel[i];
		}
		this.onLevel(Math.sqrt(sum / Math.max(1, pcm.length)));
		const source = this.context.createBufferSource();
		source.buffer = buffer;
		source.connect(this.analyser!);
		this.nextTime = Math.max(this.nextTime, this.context.currentTime + 0.03);
		source.start(this.nextTime);
		this.nextTime += buffer.duration;
		if (!this.sources.length) this.onState(true);
		this.sources.push(source);
		source.onended = () => {
			this.sources = this.sources.filter((s) => s !== source);
			if (!this.sources.length) this.onState(false);
		};
	}

	get playing(): boolean {
		return this.sources.length > 0;
	}

	private sinkId = 'default';
	/** Routes Yuna's Live voice to a chosen output device (Settings → Voice & audio). */
	setSink(deviceId: string): void {
		this.sinkId = deviceId || 'default';
		void applySink(this.context, this.sinkId);
	}

	flush(): void {
		const was = this.sources.length > 0;
		for (const source of this.sources) {
			source.onended = null;
			source.stop();
		}
		this.sources = [];
		this.nextTime = 0;
		if (was) this.onState(false);
	}
}

/** AudioContext.setSinkId (Chromium 110+): '' is the system default output. Failures keep the default. */
export async function applySink(context: AudioContext | null, deviceId: string): Promise<void> {
	const target = context as (AudioContext & { setSinkId?: (id: string) => Promise<void> }) | null;
	if (!target?.setSinkId) return;
	try {
		await target.setSinkId(deviceId && deviceId !== 'default' ? deviceId : '');
	} catch {
		/* the device went away: Windows' default output is used */
	}
}
