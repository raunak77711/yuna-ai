// The tiny floating logo's look, from the one assistant state. Pure, so it's unit-tested.
export type OrbState = 'idle' | 'listening' | 'thinking' | 'working' | 'speaking' | 'asking' | 'approval';
export interface OrbInput {
	interaction: 'idle' | 'listening' | 'hearing' | 'transcribing' | 'speaking';
	micOn: boolean;
	busy: boolean;
	taskStatus: string | null;
	pendingConfirm: boolean; // a confirmation or cloud-consent card is waiting
	micMuted: boolean;
	speechMuted: boolean;
}
export interface OrbLook {
	state: OrbState;
	mic: 'listening' | 'muted' | 'off';
	voiceMuted: boolean;
	label: string;
}

const WORDS: Record<OrbState, string> = {
	idle: 'Yuna',
	listening: 'Yuna is listening',
	thinking: 'Yuna is thinking',
	working: 'Yuna is working',
	speaking: 'Yuna is speaking',
	asking: 'Yuna has a question',
	approval: 'Yuna is waiting for your approval',
};

export function orbLook(input: OrbInput): OrbLook {
	let state: OrbState = 'idle';
	// What needs the owner comes first; then what Yuna is doing right now; then background work.
	if (input.taskStatus === 'needs_approval' || input.pendingConfirm) state = 'approval';
	else if (input.taskStatus === 'needs_input') state = 'asking';
	else if (input.interaction === 'speaking') state = 'speaking';
	else if (input.interaction === 'listening' || input.interaction === 'hearing') state = 'listening';
	else if (input.interaction === 'transcribing' || input.busy) state = 'thinking';
	else if (input.taskStatus === 'running') state = 'working';
	const mic = input.micMuted ? 'muted' : input.micOn ? 'listening' : 'off';
	const parts = [WORDS[state], mic === 'muted' ? 'microphone muted' : mic === 'listening' ? 'microphone on' : 'microphone off'];
	if (input.speechMuted) parts.push('voice muted');
	return { state, mic, voiceMuted: input.speechMuted, label: parts.join(', ') };
}
