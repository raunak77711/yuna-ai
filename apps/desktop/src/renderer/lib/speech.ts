// Spoken output for local mode. Yuna's own natural voice (Kokoro, on this computer, no network) when it is loaded;
// the system's voices (Windows SAPI/OneCore) while it loads, if it isn't installed, or if the owner prefers them.
// Each utterance carries the task generation it belongs to; anything older than the current generation is dropped.
//
// Four separate things, never confused: `muted` (the owner said "be quiet": nothing is spoken until "unmute"),
// `cancel()` (stop what's being said now, e.g. Stop or barge-in), the microphone (not here), and the task (the agent).
import { type Envelope, levelAt, wavEnvelope } from './envelope.ts';
import { enqueue, QuietBudget, sentences, startQuickly } from './speech-plan.ts';

type Item = { text: string; longForm: boolean; onDone?: (completed: boolean) => void; audio?: Promise<Blob | null> };
/** One sentence in Yuna's own voice -> WAV bytes, or null when that voice isn't available right now. */
export type Synthesize = (text: string, voice: string, speed: number) => Promise<Uint8Array | null>;
const RETRY_NATURAL_AFTER_MS = 15_000;

export class Speaker {
	private generation = 0;
	private queue: Item[] = [];
	private current: SpeechSynthesisUtterance | null = null;
	private playing: HTMLAudioElement | null = null;
	private envelopes = new WeakMap<Blob, Envelope>(); // how loud each made sentence is, for the waveform
	private loudness: Envelope | null = null; // of the sentence playing now
	private starting = false; // a sentence is being made in the natural voice
	private epoch = 0; // bumped by cancel(): anything still in flight from before it is dropped
	private naturalDownUntil = 0;
	engine: 'natural' | 'windows' = 'natural';
	naturalVoice = 'af_bella';
	sinkId = 'default';
	synthesize: Synthesize = async () => null;

	constructor() {
		// Windows fills its voice list only once asked: ask now, or the first sentence gets the default (male) voice.
		globalThis.speechSynthesis?.getVoices?.();
	}
	private currentDone: ((completed: boolean) => void) | undefined;
	speaking = false;
	enabled = true;
	muted = false;
	rate = 1.05;
	voiceName = '';
	volume = 1;
	budget = new QuietBudget(45_000);
	onState: (speaking: boolean) => void = () => undefined;

	setGeneration(generation: number): void {
		if (generation > this.generation) {
			this.generation = generation;
			this.cancel(); // a newer plan exists: obsolete speech stops now
		}
	}

	setMuted(muted: boolean): void {
		this.muted = muted;
		if (muted) this.cancel(); // "be quiet" stops the current sentence and everything queued, at once
	}

	/** A reply: spoken sentence by sentence, and cut short (between sentences) when the owner has gone quiet. */
	say(text: string, generation: number | null | undefined): void {
		if (!this.enabled || this.muted || !text) return;
		if (generation != null && generation < this.generation) return;
		const parts = this.engine === 'natural' ? startQuickly(sentences(text)) : sentences(text);
		this.queue = enqueue(this.queue, parts.map((sentence) => ({ text: sentence, longForm: false })));
		this.next();
	}

	/** Long-form reading the owner asked for (an article, a chapter): not cut by the quiet budget. `onDone(true)` when
	 * the passage was spoken to the end, `onDone(false)` if it was cancelled or muted. */
	read(text: string, onDone: (completed: boolean) => void): void {
		if (!this.enabled || this.muted || !text) {
			onDone(false);
			return;
		}
		const parts = sentences(text);
		parts.forEach((sentence, index) => this.queue.push({ text: sentence, longForm: true, onDone: index === parts.length - 1 ? onDone : undefined }));
		this.next();
	}

	private next(): void {
		if (this.current || this.playing || this.starting) return;
		const item = this.queue.shift();
		if (!item) {
			this.set(false);
			return;
		}
		if (!item.longForm && !this.budget.mayContinue()) {
			this.queue = this.queue.filter((queued) => queued.longForm); // the rest of this reply stays on screen only
			this.next();
			return;
		}
		if (this.engine === 'natural' && Date.now() >= this.naturalDownUntil) {
			void this.playNatural(item);
			return;
		}
		this.playSystem(item);
	}

	/** One sentence in the natural voice. The next sentence is made while this one plays, so they join up. */
	private async playNatural(item: Item): Promise<void> {
		const epoch = this.epoch;
		this.starting = true;
		let audio: Blob | null = null;
		try {
			audio = await (item.audio ?? this.fetchAudio(item.text));
		} catch {
			audio = null;
		}
		if (epoch !== this.epoch) return; // cancelled while it was being made: cancel() already told the listeners
		this.starting = false;
		if (!audio) {
			this.naturalDownUntil = Date.now() + RETRY_NATURAL_AFTER_MS; // still loading or not installed: Windows voice for now
			this.playSystem(item);
			return;
		}
		const url = URL.createObjectURL(audio);
		const element = new Audio(url);
		element.volume = Math.max(0, Math.min(1, this.volume));
		const sink = (element as HTMLAudioElement & { setSinkId?: (id: string) => Promise<void> }).setSinkId;
		if (sink && this.sinkId && this.sinkId !== 'default') void sink.call(element, this.sinkId).catch(() => undefined);
		this.playing = element;
		this.loudness = this.envelopes.get(audio) ?? null;
		this.currentDone = item.onDone;
		const finish = (completed: boolean) => {
			if (this.playing !== element) return;
			this.playing = null;
			this.loudness = null;
			element.onplaying = element.onended = element.onerror = null;
			URL.revokeObjectURL(url);
			this.currentDone = undefined;
			item.onDone?.(completed);
			this.next();
		};
		element.onplaying = () => this.set(true);
		element.onended = () => finish(true);
		element.onerror = () => finish(false);
		element.play().catch(() => finish(false));
		const upcoming = this.queue[0];
		if (upcoming && !upcoming.audio) upcoming.audio = this.fetchAudio(upcoming.text);
	}

	/** How loud Yuna's voice is right now (0..1, RMS), or null when nothing measurable is playing (the Windows voice can't be measured). */
	level(): number | null {
		if (!this.playing || !this.loudness || this.playing.paused) return null;
		return levelAt(this.loudness, this.playing.currentTime) * Math.max(0, Math.min(1, this.volume));
	}

	private async fetchAudio(text: string): Promise<Blob | null> {
		const bytes = await this.synthesize(text, this.naturalVoice, this.rate);
		if (!bytes || bytes.byteLength <= 44) return null;
		const blob = new Blob([bytes as BlobPart], { type: 'audio/wav' });
		const envelope = wavEnvelope(bytes);
		if (envelope) this.envelopes.set(blob, envelope);
		return blob;
	}

	private playSystem(item: Item): void {
		const utterance = new SpeechSynthesisUtterance(item.text);
		utterance.rate = this.rate;
		utterance.volume = this.volume;
		const voice = pickVoice(this.voiceName);
		if (voice) utterance.voice = voice;
		utterance.onstart = () => this.set(true);
		const finish = (completed: boolean) => {
			if (this.current !== utterance) return;
			this.current = null;
			item.onDone?.(completed);
			this.next();
		};
		utterance.onend = () => finish(true);
		utterance.onerror = () => finish(false);
		this.current = utterance;
		this.currentDone = item.onDone;
		window.speechSynthesis.speak(utterance);
	}

	private set(speaking: boolean): void {
		if (this.speaking !== speaking) {
			this.speaking = speaking;
			this.onState(speaking);
		}
	}

	cancel(): void {
		const pending = this.queue.filter((item) => item.onDone);
		const interrupted = this.current || this.playing ? this.currentDone : undefined;
		this.currentDone = undefined;
		this.queue = [];
		this.epoch += 1;
		this.starting = false;
		const element = this.playing;
		this.playing = null;
		this.loudness = null;
		if (element) {
			element.onplaying = element.onended = element.onerror = null;
			element.pause();
			URL.revokeObjectURL(element.src);
		}
		const current = this.current;
		this.current = null;
		window.speechSynthesis.cancel();
		interrupted?.(false);
		for (const item of pending) item.onDone?.(false);
		if (current) current.onend = current.onerror = null;
		this.set(false);
	}
}

export function englishVoices(): SpeechSynthesisVoice[] {
	return window.speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith('en'));
}

function pickVoice(name: string): SpeechSynthesisVoice | undefined {
	const voices = englishVoices();
	return voices.find((v) => v.name === name) || voices.find((v) => /aria|jenny|zira|hazel|susan|heera|sonia|female/i.test(v.name)) || voices.find((v) => v.localService) || voices[0];
}
