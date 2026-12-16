// Mirror of services/agent/yuna_agent/contracts.py (the agent is the source of truth). Inbound events are validated
// with zod in the main process before any window sees them.
import { z } from 'zod';

export const TaskStatus = z.enum([
	'running',
	'needs_input',
	'needs_approval',
	'paused',
	'completed',
	'partially_completed',
	'blocked',
	'cancelled',
	'failed',
	'outcome_unknown',
]);
export type TaskStatus = z.infer<typeof TaskStatus>;

const Option = z.object({ value: z.string(), label: z.string() });
const TaskField = z.object({
	field_id: z.string(),
	label: z.string(),
	kind: z.string(),
	required: z.boolean(),
	options: z.array(Option).default([]),
	source: z.string().nullable().optional(),
	observed_value: z.string().default(''),
	status: z.string(),
	step: z.string().default(''),
	material: z.boolean().default(false),
});
export type TaskField = z.infer<typeof TaskField>;

export const Task = z.object({
	task_id: z.string(),
	kind: z.string(),
	goal: z.string(),
	target_url: z.string().default(''),
	revision: z.number(),
	execution_generation: z.number(),
	status: TaskStatus,
	status_detail: z.string().default(''),
	fields: z.record(z.string(), TaskField).default({}),
	question: z.object({ question_id: z.string(), field_id: z.string(), prompt: z.string(), choices: z.array(z.string()), task_revision: z.number() }).nullable().optional(),
	approval: z
		.object({
			approval_id: z.string(),
			task_revision: z.number(),
			summary: z.array(z.tuple([z.string(), z.string()])),
			expires_at: z.number(),
			state: z.string(),
		})
		.nullable()
		.optional(),
	blocker: z.string().default(''),
	evidence: z.array(z.string()).default([]),
	outcome: z.string().default(''),
});
export type Task = z.infer<typeof Task>;

export const AgentEvent = z.object({
	event_id: z.string(),
	sequence: z.number(),
	timestamp: z.number(),
	task_id: z.string().nullable().optional(),
	task_revision: z.number().nullable().optional(),
	execution_generation: z.number().nullable().optional(),
	event_type: z.enum(['hello', 'task_updated', 'say', 'caption', 'highlight', 'clear_highlight', 'busy', 'notice', 'error', 'live_audio', 'live_state', 'transcript', 'desktop_request', 'ui', 'cloud_consent', 'ai_status', 'confirm', 'reading', 'reminder', 'today']),
	payload: z.record(z.string(), z.unknown()),
	source: z.string(),
});
export type AgentEvent = z.infer<typeof AgentEvent>;

// Commands the renderer may ask main to forward. Anything else is rejected at the IPC boundary.
export const RendererCommand = z.discriminatedUnion('type', [
	z.object({ type: z.literal('utterance'), text: z.string().min(1).max(2000), input_mode: z.enum(['voice', 'keyboard']) }),
	z.object({ type: z.literal('control'), control: z.enum(['stop', 'pause', 'continue', 'dismiss', 'hold', 'release']) }),
	z.object({ type: z.literal('approval'), approval_id: z.string(), approve: z.boolean(), input_mode: z.enum(['voice', 'keyboard']) }),
	z.object({ type: z.literal('answer'), question_id: z.string(), choice: z.string().max(500), input_mode: z.enum(['voice', 'keyboard']) }),
	z.object({ type: z.literal('live_start'), voice: z.string().max(40).optional(), greet: z.boolean().optional(), text: z.string().max(2000).optional() }),
	z.object({ type: z.literal('live_stop') }),
	z.object({ type: z.literal('live_audio'), audio_b64: z.string().max(200_000) }),
	// The owner's answer to "send this screenshot / page text to Gemini?" (Hybrid only; the agent asks per transfer).
	z.object({ type: z.literal('cloud_consent'), consent_id: z.string().regex(/^consent_[a-f0-9]{12}$/), approve: z.boolean() }),
	// The owner's answer to a confirmation card (recycle a file, add to cart, read the clipboard…).
	z.object({ type: z.literal('confirm'), confirm_id: z.string().regex(/^confirm_[a-f0-9]{12}$/), approve: z.boolean() }),
	// Reading aloud: which paragraph the capsule finished (the agent saves the position), or that it was interrupted.
	z.object({ type: z.literal('reading_progress'), doc_id: z.string().regex(/^[a-z0-9_:-]{1,80}$/), index: z.number().int().min(0).max(1_000_000), state: z.enum(['spoken', 'interrupted']) }),
]);
export type RendererCommand = z.infer<typeof RendererCommand>;

export type Edge = 'bottom' | 'top' | 'left' | 'right';
export interface Settings {
	hotkey: string;
	listenOnActivate: boolean;
	ambientWake: boolean;
	allowBareYuna: boolean;
	wakeSensitivity: number; // 0..1, higher = triggers on quieter speech
	micDeviceId: string;
	edge: Edge;
	theme: 'system' | 'light' | 'dark';
	reducedMotion: 'system' | 'on' | 'off';
	highContrast: boolean;
	textScale: number;
	captions: boolean;
	cursorCaptions: boolean; // what she says, in a bubble by the mouse
	speech: 'voice' | 'screen-reader' | 'off';
	voiceName: string;
	localVoice: 'natural' | 'windows'; // Yuna's own offline voice (Kokoro), or the Windows voice
	naturalVoice: string; // which natural voice
	speechRate: number;
	sounds: boolean;
	volume: number;
	voiceMode: 'auto' | 'gemini-live' | 'local-whisper';
	hideFromCapture: boolean; // keep the capsule and ring out of screenshots, recordings and Yuna's own screen look
	invisible: boolean; // voice-only: no capsule appears; Yuna still listens, speaks and acts
	liveVoice: string; // Gemini Live prebuilt voice
	verbatimDictation: boolean; // push-to-talk into a text field types exactly what was said (no polishing)
	holdToTalkMs: number; // hold the shortcut at least this long for push-to-talk; shorter is a tap
	onboarded: boolean;
	startMinimized: boolean; // start in the tray without opening the home window
	launchAtLogin: boolean; // mirrored to Windows' login items by the shell
	allowDesktop: boolean; // Windows actions through yuna-winhost (apps, windows, volume, media, typing)
	allowFiles: boolean; // finding and opening files and folders
	allowScreen: boolean; // screenshots, local OCR of a window, watching a window, and the vision model's look at the screen
	allowCamera: boolean; // the webcam; each time it is turned on still asks first
	blockedApps: BlockedApp[]; // apps Yuna may not open, use or look at; enforced by yuna-winhost (Blocked.cs)
	capsuleSize: 'compact' | 'regular' | 'large';
	speakerDeviceId: string; // output for Gemini Live's voice and Yuna's sounds ('default' = Windows default)
	speechMuted: boolean; // "be quiet": Yuna speaks nothing (captions stay) until "unmute". Not the microphone, not the task
	endOfSpeechMs: number; // pause that ends what the owner is saying (normal pauses shorter than this don't cut them off)
	followUpSeconds: number; // after Yuna answers, keep listening this long for a follow-up, then stop listening
	quietAfterSeconds: number; // stop a long spoken reply between sentences when the owner has said nothing this long (0 = never)
	restingState: 'tiny' | 'hidden'; // what Yuna returns to when idle: the tiny floating logo, or nothing on screen
	idleSeconds: number; // inactivity before the capsule shrinks back to the resting state
	orbX: number | null; // where the owner dragged the tiny logo (screen DIPs); null = bottom-right corner
	orbY: number | null;
	capsuleX: number | null; // where the owner dragged the capsule (the side of the bar that stays put); null = the chosen edge
	capsuleY: number | null;
	capsuleAlign: 'start' | 'center' | 'end'; // which side of the bar that is
	widgetShown: boolean; // the small today window: timers, focus, tasks and habits
	widgetX: number | null;
	widgetY: number | null;
	widgetOnTop: boolean; // in front of other windows, or behind them like a note on the desk
}

/** What the today widget and the home window show (organizer.today in the agent). */
export interface TodayTask {
	id: string;
	title: string;
	priority: 'high' | 'normal' | 'low';
	due: number | null;
	all_day: boolean;
	repeat: string;
	done_at?: number | null;
}
export interface Today {
	now: number;
	timers: Array<{ id: string; name: string; total: number; ends: number }>;
	focus: { on: string; started: number; ends: number; total: number } | null;
	focus_minutes: number;
	tasks: TodayTask[];
	done_today: TodayTask[];
	habits: Array<{ id: string; name: string; routine: string; done: boolean; streak: number; week: boolean[] }>;
}

/** An app by program ("exe:spotify") or AppUserModelID ("app:…"), and the name the owner knows it by. */
export interface BlockedApp {
	id: string;
	name: string;
}

export const defaultSettings: Settings = {
	hotkey: 'Control+Space',
	listenOnActivate: true,
	ambientWake: false,
	allowBareYuna: false,
	wakeSensitivity: 0.5,
	micDeviceId: 'default',
	edge: 'bottom',
	theme: 'dark',
	reducedMotion: 'system',
	highContrast: false,
	textScale: 1,
	captions: true,
	cursorCaptions: true,
	speech: 'voice',
	voiceName: '',
	localVoice: 'natural',
	naturalVoice: 'af_bella',
	speechRate: 1.05,
	sounds: true,
	volume: 0.6,
	voiceMode: 'auto',
	hideFromCapture: true,
	invisible: false,
	liveVoice: 'Sulafat',
	verbatimDictation: false,
	holdToTalkMs: 250,
	onboarded: false,
	startMinimized: false,
	launchAtLogin: false,
	allowDesktop: true,
	allowFiles: true,
	allowScreen: true,
	allowCamera: true,
	blockedApps: [],
	capsuleSize: 'regular',
	speakerDeviceId: 'default',
	speechMuted: false,
	endOfSpeechMs: 750,
	followUpSeconds: 8,
	quietAfterSeconds: 45,
	restingState: 'tiny',
	idleSeconds: 7,
	orbX: null,
	orbY: null,
	capsuleX: null,
	capsuleY: null,
	capsuleAlign: 'center',
	widgetShown: false,
	widgetX: null,
	widgetY: null,
	widgetOnTop: true,
};

// What the floating assistant is doing right now. The capsule owns the microphone and speech, so it reports this to
// the main process, which shares it with the home window: one state, two surfaces.
export type Interaction = 'idle' | 'listening' | 'hearing' | 'transcribing' | 'speaking';
export interface AssistantState {
	interaction: Interaction;
	micOn: boolean;
	busyLabel: string | null;
	caption: string;
	transcript: string;
	reply: string;
	shown: boolean;
}
export const idleAssistant: AssistantState = { interaction: 'idle', micOn: false, busyLabel: null, caption: '', transcript: '', reply: '', shown: false };

export interface AppInfo {
	version: string;
	electron: string;
	chrome: string;
	node: string;
	packaged: boolean;
	loginItem: boolean;
	logFile: string;
	settingsFile: string;
}

export interface ScreenRect {
	x: number;
	y: number;
	width: number;
	height: number;
}

export interface HighlightMessage {
	rect: ScreenRect; // screen DIPs
	display: ScreenRect;
	label: string;
	style: 'focus' | 'question' | 'approval' | 'point';
}

export interface Status {
	connection: 'connecting' | 'connected' | 'offline' | 'unauthorized';
	mode: 'local' | 'gemini';
	browser: 'unknown' | 'running' | 'stopped';
	hotkey: { accelerator: string; registered: boolean; detail: string };
	agentDetail: string;
	windows: 'starting' | 'ready' | 'unavailable'; // yuna-winhost, the typed Windows helper
	micMuted: boolean;
	asleep: boolean; // hidden and silent from the widget's Hide button; only her name (or the shortcut) brings her back
}
