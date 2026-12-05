import type { Interaction, Task } from '../../shared/contracts';

export type { Interaction };

export type CardModel =
	| { kind: 'question'; questionId: string; prompt: string; choices: string[] }
	| { kind: 'approval'; approvalId: string; summary: Array<[string, string]>; expiresAt: number }
	| { kind: 'consent'; consentId: string; what: 'screenshot' | 'page_text' | 'selected_text'; summary: string; expiresAt: number }
	| { kind: 'confirm'; confirmId: string; title: string; details: Array<[string, string]>; danger: boolean; expiresAt: number }
	| { kind: 'reading'; title: string; index: number; total: number; paused: boolean }
	| { kind: 'working'; detail: string; done: number; total: number }
	| { kind: 'receipt'; reference: string; outcome: string; evidence: string[] }
	| { kind: 'problem'; title: string; message: string; actions: Array<'continue' | 'open-browser' | 'settings' | 'retry'> }
	| { kind: 'paused'; detail: string }
	| { kind: 'reply'; text: string }
	| { kind: 'palette' };

export interface View {
	interaction: Interaction; // what the conversation is doing (separate from the task)
	task: Task | null; // what the work is doing
	label: string;
	levels: number[];
	busyLabel: string | null; // set only when real pending work outlasted the threshold
	card: CardModel | null;
	expanded: boolean;
	micOn: boolean;
	canStop: boolean;
	connection: 'connecting' | 'connected' | 'offline' | 'unauthorized';
	mode: 'local' | 'gemini';
	caption: string;
	captionsOn: boolean;
	transcript: string;
	hotkey?: string; // e.g. "Ctrl+Space", shown in the idle capsule
	reply?: string; // Yuna's last answer, kept on the voice stage after the caption fades
}

const RECEIPT = /^receipt:(.+)$/;

export function cardForTask(task: Task | null): CardModel | null {
	if (!task) return null;
	switch (task.status) {
		case 'needs_input':
			return task.question ? { kind: 'question', questionId: task.question.question_id, prompt: task.question.prompt, choices: task.question.choices } : null;
		case 'needs_approval':
			return task.approval && task.approval.state === 'pending'
				? { kind: 'approval', approvalId: task.approval.approval_id, summary: task.approval.summary, expiresAt: task.approval.expires_at }
				: null;
		case 'completed': {
			const reference = task.evidence.map((e) => e.match(RECEIPT)?.[1]).find(Boolean) ?? '';
			return { kind: 'receipt', reference, outcome: task.outcome, evidence: task.evidence };
		}
		case 'outcome_unknown':
			return { kind: 'problem', title: 'Not confirmed', message: task.status_detail || 'I stopped. The last submission is still unconfirmed.', actions: ['continue', 'open-browser'] };
		case 'blocked':
			return { kind: 'problem', title: 'I need a hand', message: task.status_detail || task.blocker, actions: ['continue', 'open-browser'] };
		case 'failed':
			return { kind: 'problem', title: 'Something went wrong', message: task.status_detail || 'Your page is untouched from here on.', actions: ['continue'] };
		case 'paused':
			return { kind: 'paused', detail: task.status_detail || 'Paused.' };
		case 'running': {
			const fields = Object.values(task.fields);
			return { kind: 'working', detail: task.status_detail, done: fields.filter((f) => f.status === 'verified' || f.status === 'user_kept').length, total: fields.filter((f) => f.required || f.status === 'verified').length };
		}
		default:
			return null;
	}
}

export function labelFor(view: Pick<View, 'interaction' | 'task' | 'busyLabel' | 'connection'>): string {
	if (view.connection === 'offline') return 'Offline';
	if (view.connection === 'unauthorized') return 'Needs setup';
	if (view.interaction === 'hearing') return 'Listening…';
	if (view.interaction === 'transcribing') return 'Thinking…';
	if (view.interaction === 'speaking') return 'Speaking';
	if (view.busyLabel) return `${view.busyLabel}…`;
	const task = view.task;
	if (task) {
		if (task.status === 'needs_input') return 'Needs your answer';
		if (task.status === 'needs_approval') return 'Ready to submit';
		if (task.status === 'running') return shorten(task.status_detail || 'Working');
		if (task.status === 'completed') return 'Done · verified';
		if (task.status === 'paused') return 'Paused';
		if (task.status === 'cancelled') return 'Stopped';
		if (task.status === 'outcome_unknown') return 'Not confirmed';
		if (task.status === 'blocked') return 'Needs a hand';
	}
	if (view.interaction === 'listening') return 'Listening';
	return 'Yuna';
}

function shorten(text: string): string {
	const clean = text.replace(/\.$/, '');
	return clean.length > 28 ? `${clean.slice(0, 27)}…` : clean;
}
