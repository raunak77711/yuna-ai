// What a settings value may be. The settings file is read at start-up and patches arrive from the windows over IPC; both
// pass through here, so a hand-edited file or a buggy caller can't put a string where a number goes, a voice mode that
// doesn't exist, or a slider value the controls could never produce. Anything wrong is dropped and the old value stays.
import { type BlockedApp, defaultSettings, type Settings } from './contracts.ts';

const CHOICES: Partial<Record<keyof Settings, readonly string[]>> = {
	edge: ['bottom', 'top', 'left', 'right'],
	theme: ['system', 'light', 'dark'],
	reducedMotion: ['system', 'on', 'off'],
	speech: ['voice', 'screen-reader', 'off'],
	localVoice: ['natural', 'windows'],
	voiceMode: ['auto', 'gemini-live', 'local-whisper'],
	capsuleSize: ['compact', 'regular', 'large'],
	restingState: ['tiny', 'hidden'],
	capsuleAlign: ['start', 'center', 'end'],
};

// The range each slider in Settings offers: a value outside it is clamped, not refused.
const RANGES: Partial<Record<keyof Settings, readonly [number, number]>> = {
	wakeSensitivity: [0, 1],
	textScale: [0.9, 1.5],
	speechRate: [0.7, 1.5],
	volume: [0, 1],
	holdToTalkMs: [200, 500],
	endOfSpeechMs: [400, 2500],
	followUpSeconds: [2, 60],
	quietAfterSeconds: [0, 180],
	idleSeconds: [3, 60],
};

const MAX_TEXT = 200;

/** Each good entry is kept even if another is damaged: losing the whole list would unblock everything. */
function blockedApps(value: unknown[]): BlockedApp[] {
	const apps = new Map<string, BlockedApp>();
	for (const item of value.slice(0, 500)) {
		const { id, name } = (item ?? {}) as { id?: unknown; name?: unknown };
		if (typeof id !== 'string' || !/^(exe|app):[^\x00-\x1f]{1,300}$/i.test(id)) continue;
		apps.set(id.toLowerCase(), { id, name: typeof name === 'string' && name.trim() ? name.trim().slice(0, 120) : id.slice(4) });
	}
	return [...apps.values()];
}

/** The part of `input` that is a valid setting; unknown keys, wrong types and impossible choices are left out. */
export function validSettings(input: unknown): Partial<Settings> {
	const clean: Record<string, unknown> = {};
	if (typeof input !== 'object' || input === null || Array.isArray(input)) return clean;
	for (const [key, value] of Object.entries(input)) {
		if (!Object.hasOwn(defaultSettings, key)) continue;
		const name = key as keyof Settings;
		const fallback: unknown = defaultSettings[name];
		if (name === 'blockedApps') {
			if (Array.isArray(value)) clean[key] = blockedApps(value);
			continue;
		}
		const choices = CHOICES[name];
		if (choices) {
			if (typeof value === 'string' && choices.includes(value)) clean[key] = value;
		} else if (typeof fallback === 'boolean') {
			if (typeof value === 'boolean') clean[key] = value;
		} else if (typeof fallback === 'number' || fallback === null) {
			if (value === null && fallback === null) clean[key] = null; // a dragged position that was reset
			else if (typeof value === 'number' && Number.isFinite(value)) {
				const range = RANGES[name];
				clean[key] = range ? Math.min(range[1], Math.max(range[0], value)) : value;
			}
		} else if (typeof fallback === 'string') {
			if (typeof value === 'string' && value.length <= MAX_TEXT) clean[key] = value;
		}
	}
	return clean as Partial<Settings>;
}
