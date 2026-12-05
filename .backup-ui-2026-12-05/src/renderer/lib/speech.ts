// Spoken output for local mode: the system's own voices (Windows SAPI/OneCore), no network.
// Each utterance carries the task generation it belongs to; anything older than the current generation is dropped.
export class Speaker {
	private generation = 0;
	speaking = false;
	enabled = true;
	rate = 1.05;
	voiceName = '';
	volume = 1;
	onState: (speaking: boolean) => void = () => undefined;

	setGeneration(generation: number): void {
		if (generation > this.generation) {
			this.generation = generation;
			this.cancel(); // a newer plan exists: obsolete speech stops now
		}
	}

	say(text: string, generation: number | null | undefined): void {
		if (!this.enabled || !text) return;
		if (generation != null && generation < this.generation) return;
		const utterance = new SpeechSynthesisUtterance(text);
		utterance.rate = this.rate;
		utterance.volume = this.volume;
		const voice = pickVoice(this.voiceName);
		if (voice) utterance.voice = voice;
		utterance.onstart = () => this.set(true);
		utterance.onend = () => this.set(window.speechSynthesis.pending);
		utterance.onerror = () => this.set(false);
		window.speechSynthesis.speak(utterance);
	}

	private set(speaking: boolean): void {
		if (this.speaking !== speaking) {
			this.speaking = speaking;
			this.onState(speaking);
		}
	}

	cancel(): void {
		window.speechSynthesis.cancel();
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
