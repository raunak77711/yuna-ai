// Reminders as Settings shows and edits them. Times are absolute milliseconds; the form uses this PC's local time.

export interface Reminder {
	reminder_id: string;
	text: string;
	due_at: number;
	recurrence: string;
	timezone: string;
	status: string;
	created_at: number;
	last_fired_at: number | null;
}

export const REPEATS: Array<[string, string]> = [
	['', 'Once'],
	['daily', 'Every day'],
	['weekdays', 'Every weekday'],
	['weekly:0', 'Every Monday'],
	['weekly:1', 'Every Tuesday'],
	['weekly:2', 'Every Wednesday'],
	['weekly:3', 'Every Thursday'],
	['weekly:4', 'Every Friday'],
	['weekly:5', 'Every Saturday'],
	['weekly:6', 'Every Sunday'],
];

export function repeatLabel(recurrence: string): string {
	return REPEATS.find(([value]) => value === recurrence)?.[1] ?? 'Once';
}

const pad = (n: number) => String(n).padStart(2, '0');

/** Milliseconds -> the value of an <input type="datetime-local"> in this PC's time. */
export function toLocalInput(ms: number): string {
	const d = new Date(ms);
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** The value of a datetime-local input -> milliseconds, or null if it isn't a valid time. */
export function fromLocalInput(value: string): number | null {
	const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
	if (!m) return null;
	const d = new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
	return Number.isNaN(d.getTime()) || d.getMonth() !== +m[2] - 1 ? null : d.getTime();
}
