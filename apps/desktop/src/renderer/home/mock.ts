// Fixed, clearly-illustrative data for the preview demonstrations. Never shown as something Yuna actually did.
import type { CardModel, View } from '../components/view';
import type { Actions } from '../components/Capsule';

export function mockView(partial: Partial<View>): View {
	return {
		interaction: 'idle',
		task: null,
		label: '',
		levels: Array(11).fill(0.1),
		busyLabel: null,
		card: null,
		expanded: true,
		micOn: false,
		canStop: false,
		connection: 'connected',
		mode: 'gemini',
		caption: '',
		captionsOn: true,
		transcript: '',
		reply: '',
		...partial,
	};
}

export const noActions: Actions = {
	stop() {},
	toggleMic() {},
	sleep() {},
	toggleExpand() {},
	hide() {},
	answer() {},
	approve() {},
	consent() {},
	confirm() {},
	submitText() {},
	continueTask() {},
	openBrowser() {},
	openSettings() {},
	retry() {},
	say() {},
};

export const questionCard: CardModel = { kind: 'question', questionId: 'demo', prompt: 'Which intake should I choose?', choices: ['Fall 2027', 'Spring 2028'] };
export const approvalCard: CardModel = {
	kind: 'approval',
	approvalId: 'demo',
	summary: [
		['Full name', 'Asha Example'],
		['Programme', 'Computer Science'],
		['Intake', 'Spring 2028'],
	],
	// Never expires, and the card shows no countdown for it (an illustration has no real deadline).
	expiresAt: Number.POSITIVE_INFINITY,
};

/** A smooth, speech-like envelope for illustrations only (the preview demo is labelled as such). */
export function illustrativeLevels(t: number): number[] {
	return Array.from({ length: 11 }, (_, i) => {
		const k = t * 5.2 - i * 0.55;
		const syllable = Math.max(0, Math.sin(k) * 0.5 + Math.sin(k * 2.3 + 1) * 0.3 + 0.25);
		const phrase = 0.55 + 0.45 * Math.sin(t * 0.9 - i * 0.2);
		return Math.min(1, syllable * phrase);
	});
}
