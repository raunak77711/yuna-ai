// Quiet, distinct earcons (synthesised, no files): activation, done, attention. Brief, volume-controlled, optional.
import { applySink } from './audio';

let context: AudioContext | null = null;
let sink = 'default';

function tone(notes: Array<[number, number]>, volume: number, type: OscillatorType = 'sine'): void {
	if (!context) {
		context = new AudioContext();
		void applySink(context, sink);
	}
	let at = context.currentTime + 0.01;
	for (const [frequency, duration] of notes) {
		const oscillator = context.createOscillator();
		const gain = context.createGain();
		oscillator.type = type;
		oscillator.frequency.value = frequency;
		gain.gain.setValueAtTime(0, at);
		gain.gain.linearRampToValueAtTime(0.12 * volume, at + 0.012);
		gain.gain.exponentialRampToValueAtTime(0.0001, at + duration);
		oscillator.connect(gain).connect(context.destination);
		oscillator.start(at);
		oscillator.stop(at + duration + 0.02);
		at += duration * 0.7;
	}
}

export const sounds = {
	enabled: true,
	volume: 0.6,
	setSink(deviceId: string) {
		sink = deviceId || 'default';
		void applySink(context, sink);
	},
	activate() {
		if (this.enabled) tone([[660, 0.09], [880, 0.12]], this.volume);
	},
	done() {
		if (this.enabled) tone([[784, 0.1], [1046, 0.16]], this.volume);
	},
	attention() {
		if (this.enabled) tone([[587, 0.12]], this.volume, 'triangle');
	},
	error() {
		if (this.enabled) tone([[392, 0.14], [330, 0.18]], this.volume, 'triangle');
	},
};
