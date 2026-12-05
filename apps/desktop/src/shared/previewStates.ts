// States shown by the development preview (no model, no agent). Shared so main can capture each one.
export const PREVIEW_STATES = [
	'resting',
	'listening',
	'thinking',
	'working',
	'speaking',
	'question',
	'correction',
	'approval',
	'receipt',
	'error-offline',
	'palette',
	'paused',
] as const;
export type PreviewState = (typeof PREVIEW_STATES)[number];
