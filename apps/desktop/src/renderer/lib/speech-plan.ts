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
