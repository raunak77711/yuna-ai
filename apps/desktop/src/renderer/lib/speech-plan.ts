// Pure helpers behind Yuna's voice (no DOM), so they run under node:test.

/** Split a reply into sentences for speaking one at a time. A sentence ends at . ! ? before a capital (so "5 p.m. now"
 * stays whole) or at the Devanagari danda; a fragment shorter than 6 characters rides with the next sentence. */
export function sentences(text: string): string[] {
	const pieces = text
		.trim()
		.split(/(?<=[.!?])\s+(?=[A-Z0-9"'“(])|(?<=।)\s*/u)
		.map((piece) => piece.trim())
		.filter(Boolean);
	const out: string[] = [];
	let carry = '';
	for (const piece of pieces) {
		const joined = carry ? `${carry} ${piece}` : piece;
		if (joined.length < 6) carry = joined;
		else {
			out.push(joined);
			carry = '';
		}
	}
	if (carry) {
		if (out.length) out[out.length - 1] = `${out[out.length - 1]} ${carry}`;
		else out.push(carry);
	}
	return out;
}

/** "If I stop responding, stop unnecessary speech": once `limitMs` has passed since Yuna last heard the user, she
 * finishes the sentence she's in and starts no new one. Reading aloud (which the user asked for) doesn't use this.
 * Silence never approves or runs anything; it only shortens speech. */
export class QuietBudget {
	private lastHeard: number;
	private readonly limitMs: number;
	private readonly now: () => number;

	constructor(limitMs: number, now: () => number = () => Date.now()) {
		this.limitMs = limitMs;
		this.now = now;
		this.lastHeard = now();
	}

	heardUser(): void {
		this.lastHeard = this.now();
	}

	mayContinue(): boolean {
		return this.limitMs <= 0 || this.now() - this.lastHeard <= this.limitMs;
	}
}

/** Where new speech goes: a reply is spoken before any long-form reading still waiting (after earlier replies), so
 * "Reading Dune." comes before the book; reading passages always go to the end. */
export function enqueue<T extends { longForm: boolean }>(queue: T[], items: T[]): T[] {
	if (items.every((item) => item.longForm)) return [...queue, ...items];
	const firstReading = queue.findIndex((item) => item.longForm);
	if (firstReading === -1) return [...queue, ...items];
	return [...queue.slice(0, firstReading), ...items, ...queue.slice(firstReading)];
}
