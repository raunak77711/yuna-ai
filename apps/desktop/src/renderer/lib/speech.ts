// Spoken output for local mode: the system's own voices (Windows SAPI/OneCore), no network.
// Each utterance carries the task generation it belongs to; anything older than the current generation is dropped.
//
// Four separate things, never confused: `muted` (the owner said "be quiet": nothing is spoken until "unmute"),
// `cancel()` (stop what's being said now, e.g. Stop or barge-in), the microphone (not here), and the task (the agent).
import { enqueue, QuietBudget, sentences } from './speech-plan';

export class Speaker {
	private generation = 0;
	private queue: Array<{ text: string; longForm: boolean; onDone?: (completed: boolean) => void }> = [];
	private current: SpeechSynthesisUtterance | null = null;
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
		this.queue = enqueue(this.queue, sentences(text).map((sentence) => ({ text: sentence, longForm: false })));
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
		if (this.current) return;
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
		const interrupted = this.current ? this.currentDone : undefined;
		this.currentDone = undefined;
		this.queue = [];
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
	return voices.find((v) => v.name === name) || voices.find((v) => /aria|jenny|zira|natural/i.test(v.name)) || voices.find((v) => v.localService) || voices[0];
}
