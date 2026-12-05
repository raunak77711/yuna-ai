// Typed access to Yuna for the home window. Everything goes through the preload bridge (window.yuna), which the main
// process validates; this file adds types and a safe "not connected" fallback so the page still renders (honestly
// offline) when opened outside the desktop shell, e.g. in the ui-preview container.
import type { AgentEvent, AppInfo, AssistantState, RendererCommand, Settings, Status, Task } from '../../shared/contracts';
import { defaultSettings, idleAssistant } from '../../shared/contracts';

type Off = () => void;
type Listener<T> = (value: T) => void;

interface Bridge {
	command(command: RendererCommand): Promise<boolean>;
	getSettings(): Promise<Settings>;
	setSettings(patch: Partial<Settings>): Promise<Settings>;
	getStatus(): Promise<Status>;
	agent(method: string, path: string, body?: unknown): Promise<any>;
	voice(kind: 'wake-test', wav: ArrayBuffer): Promise<any>;
	openBrowser(): void;
	getAssistant(): Promise<{ state: AssistantState; task: Task | null } | null>;
	talk(): void;
	hideAssistant(): void;
	cancelAll(): void;
	setMuted(muted: boolean): void;
	quit(): void;
	logTail(): Promise<string[]>;
	appInfo(): Promise<AppInfo | null>;
	on: Record<'event' | 'status' | 'settings' | 'activated' | 'settingsTab' | 'assistant' | 'levels', (listener: Listener<any>) => Off>;
}

const bridge: Bridge | undefined = (window as unknown as { yuna?: Bridge }).yuna;

export const offlineStatus: Status = {
	connection: 'offline',
	mode: 'local',
	browser: 'unknown',
	hotkey: { accelerator: '', registered: false, detail: '' },
	agentDetail: 'This is a web demo. Live features run only in the Yuna desktop app for Windows.',
	windows: 'unavailable',
	micMuted: false,
};

const noop = () => () => undefined;

/**
 * True when the page is the public website (GitHub Pages build) or otherwise runs without the desktop shell. There is
 * no agent, microphone, memory or computer control behind such a page: it says so, and every live control stays off.
 */
export const webDemo = import.meta.env.MODE === 'pages' || !bridge;

/** Where the website sends people who want the real thing. */
export const REPO_URL = 'https://github.com/raunak77711/yuna-ai';

export const yuna = {
	/** False when the page runs outside the desktop shell (e.g. the static UI preview). */
	connected: !!bridge,
	command: (command: RendererCommand) => bridge?.command(command) ?? Promise.resolve(false),
	getSettings: () => bridge?.getSettings() ?? Promise.resolve({ ...defaultSettings }),
	setSettings: (patch: Partial<Settings>) => bridge?.setSettings(patch) ?? Promise.resolve({ ...defaultSettings, ...patch }),
	getStatus: () => bridge?.getStatus() ?? Promise.resolve(offlineStatus),
	getAssistant: async () => (await bridge?.getAssistant()) ?? { state: idleAssistant, task: null },
	/** Opens the real floating assistant and starts listening (if "Start listening when opened" is on). */
	talk: () => bridge?.talk(),
	hideAssistant: () => bridge?.hideAssistant(),
	/** Stops the current task and anything Yuna is saying. */
	stopAll: () => bridge?.cancelAll(),
	setMuted: (muted: boolean) => bridge?.setMuted(muted),
	quit: () => bridge?.quit(),
	openBrowser: () => bridge?.openBrowser(),
	logTail: () => bridge?.logTail() ?? Promise.resolve([] as string[]),
	appInfo: () => bridge?.appInfo() ?? Promise.resolve(null),
	wakeTest: (wav: ArrayBuffer) => bridge?.voice('wake-test', wav) ?? Promise.resolve(null),
	say: (text: string) => bridge?.command({ type: 'utterance', text, input_mode: 'keyboard' }) ?? Promise.resolve(false),
	answer: (questionId: string, choice: string) => bridge?.command({ type: 'answer', question_id: questionId, choice, input_mode: 'keyboard' }),
	approve: (approvalId: string, approve: boolean) => bridge?.command({ type: 'approval', approval_id: approvalId, approve, input_mode: 'keyboard' }),
	continueTask: () => bridge?.command({ type: 'control', control: 'continue' }),
	on: {
		event: (l: Listener<AgentEvent>) => (bridge?.on.event ?? noop)(l),
		status: (l: Listener<Status>) => (bridge?.on.status ?? noop)(l),
		settings: (l: Listener<Settings>) => (bridge?.on.settings ?? noop)(l),
		activated: (l: Listener<{ source: string }>) => (bridge?.on.activated ?? noop)(l),
		settingsTab: (l: Listener<string>) => (bridge?.on.settingsTab ?? noop)(l),
		assistant: (l: Listener<AssistantState>) => (bridge?.on.assistant ?? noop)(l),
		levels: (l: Listener<number[]>) => (bridge?.on.levels ?? noop)(l),
	},
};

// ---- the Yuna service's local HTTP API (through main's allowlist; tokens never reach this page)

export interface ActivityItem {
	task_id: string;
	kind: string;
	status: string;
	summary: string;
	evidence: string[];
	at: number;
}
export interface Preference {
	key: string;
	value: string;
	source: string;
	updated_at: number;
}
export interface Workflow {
	workflow_id: string;
	name: string;
	success_count: number;
	last_success: number;
	body: { required_inputs: string[]; permitted_domains: string[]; steps: unknown[] };
}
export interface ProfileFact {
	key: string;
	label: string;
	value: string;
	source: string;
}
export interface Diagnostics {
	agent: { ok: boolean; session_id: string; uptime_s: number };
	browser: { connected: boolean; browser?: string };
	gemini: { configured: boolean; checked?: boolean; ok?: boolean; key?: string; keys_configured?: number; reasoning_model?: string; vision_model?: string; thinking?: string; live_model?: string | null; models_visible?: number; check_ms?: number; detail?: string };
	stt: { ok: boolean; model?: string; wake_model?: string; compute_type?: string; load_ms?: number };
	allowed_domains: string[];
	data_encryption: boolean;
	mode: 'gemini' | 'local';
	desktop: { connected: boolean; winhost: string | null; tools: number };
	live_voice: string;
}

const ok = <T,>(value: any, fallback: T): T => (value && !value.error ? (value as T) : fallback);

export const api = {
	activity: async () => {
		const list = await yuna_agent('GET', '/v1/activity');
		return Array.isArray(list) ? (list as ActivityItem[]) : [];
	},
	clearActivity: () => yuna_agent('DELETE', '/v1/activity'),
	preferences: async () => ok<Record<string, Preference>>(await yuna_agent('GET', '/v1/preferences'), {}),
	setPreference: (key: string, value: string) => yuna_agent('PUT', `/v1/preferences/${key}`, { value }),
	forget: (key: string) => yuna_agent('DELETE', `/v1/preferences/${key}`),
	workflows: async () => {
		const list = await yuna_agent('GET', '/v1/workflows');
		return Array.isArray(list) ? (list as Workflow[]) : [];
	},
	deleteWorkflow: (id: string) => yuna_agent('DELETE', `/v1/workflows/${id}`),
	profile: async () => ok<Record<string, ProfileFact>>(await yuna_agent('GET', '/v1/profile'), {}),
	setFact: (key: string, label: string, value: string) => yuna_agent('PUT', `/v1/profile/${key}`, { label, value }),
	deleteFact: (key: string) => yuna_agent('DELETE', `/v1/profile/${key}`),
	exportAll: () => yuna_agent('GET', '/v1/export'),
	diagnostics: async () => {
		const data = await yuna_agent('GET', '/v1/diagnostics');
		return data && !data.error ? (data as Diagnostics) : null;
	},
	recheckGemini: () => yuna_agent('POST', '/v1/diagnostics/gemini'),
	nexus: () => yuna_agent('GET', '/v1/nexus'),
};

async function yuna_agent(method: string, path: string, body?: unknown): Promise<any> {
	if (!bridge) return { error: 'not connected' };
	try {
		return await bridge.agent(method, path, body);
	} catch (error) {
		return { error: String(error) };
	}
}
