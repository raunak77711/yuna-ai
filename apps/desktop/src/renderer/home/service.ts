import type { Reminder } from '../../shared/reminders';
// Typed access to Yuna for the home window. Everything goes through the preload bridge (window.yuna), which the main
// process validates; this file adds types and a safe "not connected" fallback so the page still renders (honestly
// offline) when opened outside the desktop shell, e.g. in the ui-preview container.
import type { AgentEvent, AppInfo, AssistantState, BlockedApp, RendererCommand, Settings, Status, Task, Today } from '../../shared/contracts';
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
	speak(text: string, voice: string, speed: number): Promise<Uint8Array | null>;
	localVoice(warm?: boolean): Promise<{ ready: boolean; loading: boolean; error: string; voices: Array<{ id: string; name: string; tone: string }> } | null>;
	openBrowser(): void;
	getAssistant(): Promise<{ state: AssistantState; task: Task | null } | null>;
	talk(): void;
	hideAssistant(): void;
	cancelAll(): void;
	setMuted(muted: boolean): void;
	quit(): void;
	logTail(): Promise<string[]>;
	apps(): Promise<BlockedApp[]>;
	appInfo(): Promise<AppInfo | null>;
	startup(): Promise<StartupStage[]>;
	retryStartup(): Promise<boolean>;
	install(what: 'ollama' | 'docker' | 'services' | 'browser'): Promise<{ ok: boolean; detail?: string }>;
	gpu(): Promise<Gpu | null>;
	pullModel(model: string): Promise<{ ok: boolean; error?: string }>;
	today(): Promise<Today | null>;
	on: Record<'today' | 'event' | 'status' | 'settings' | 'activated' | 'settingsTab' | 'assistant' | 'levels' | 'startup' | 'pullProgress', (listener: Listener<any>) => Off>;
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
	asleep: false,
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
	apps: () => bridge?.apps() ?? Promise.resolve([]),
	appInfo: () => bridge?.appInfo() ?? Promise.resolve(null),
	startup: () => bridge?.startup() ?? Promise.resolve([] as StartupStage[]),
	retryStartup: () => bridge?.retryStartup() ?? Promise.resolve(false),
	install: (what: 'ollama' | 'docker' | 'services' | 'browser') => bridge?.install(what) ?? Promise.resolve({ ok: false }),
	today: () => bridge?.today() ?? Promise.resolve(null),
	gpu: () => bridge?.gpu() ?? Promise.resolve(null),
	pullModel: (model: string) => bridge?.pullModel(model) ?? Promise.resolve({ ok: false, error: 'not connected' }),
	speak: (text: string, voice: string, speed: number) => bridge?.speak(text, voice, speed) ?? Promise.resolve(null),
	localVoice: (warm?: boolean) => bridge?.localVoice(warm) ?? Promise.resolve(null),
	wakeTest: (wav: ArrayBuffer) => bridge?.voice('wake-test', wav) ?? Promise.resolve(null),
	say: (text: string) => bridge?.command({ type: 'utterance', text, input_mode: 'keyboard' }) ?? Promise.resolve(false),
	answer: (questionId: string, choice: string) => bridge?.command({ type: 'answer', question_id: questionId, choice, input_mode: 'keyboard' }),
	approve: (approvalId: string, approve: boolean) => bridge?.command({ type: 'approval', approval_id: approvalId, approve, input_mode: 'keyboard' }),
	consent: (consentId: string, approve: boolean) => bridge?.command({ type: 'cloud_consent', consent_id: consentId, approve }),
	confirm: (confirmId: string, approve: boolean) => bridge?.command({ type: 'confirm', confirm_id: confirmId, approve }),
	continueTask: () => bridge?.command({ type: 'control', control: 'continue' }),
	on: {
		today: (l: Listener<Today>) => (bridge?.on.today ?? noop)(l),
		event: (l: Listener<AgentEvent>) => (bridge?.on.event ?? noop)(l),
		status: (l: Listener<Status>) => (bridge?.on.status ?? noop)(l),
		settings: (l: Listener<Settings>) => (bridge?.on.settings ?? noop)(l),
		activated: (l: Listener<{ source: string }>) => (bridge?.on.activated ?? noop)(l),
		settingsTab: (l: Listener<string>) => (bridge?.on.settingsTab ?? noop)(l),
		assistant: (l: Listener<AssistantState>) => (bridge?.on.assistant ?? noop)(l),
		levels: (l: Listener<number[]>) => (bridge?.on.levels ?? noop)(l),
		startup: (l: Listener<StartupStage[]>) => (bridge?.on.startup ?? noop)(l),
		pullProgress: (l: Listener<PullProgress>) => (bridge?.on.pullProgress ?? noop)(l),
	},
};

export interface StartupStage {
	id: 'docker' | 'services' | 'browser' | 'ollama' | 'agent' | 'model';
	label: string;
	state: 'waiting' | 'starting' | 'ready' | 'error' | 'action';
	message: string;
	action?: 'install_docker' | 'install_ollama' | 'download_model' | 'choose_model' | 'retry' | 'build_services' | 'install_browser';
}
export interface Gpu {
	name: string;
	totalMb: number;
	usedMb: number;
}
export interface PullProgress {
	model: string;
	status: string;
	total?: number;
	completed?: number;
	error?: string;
}
export type Role = 'main' | 'fast' | 'vision' | 'embedding';
export type CloudRole = 'main' | 'fast' | 'vision' | 'voice';
export interface AiStatus {
	mode: 'local' | 'hybrid';
	gemini_roles: CloudRole[];
	models: Record<Role, string>;
	performance: 'auto' | 'light' | 'full';
	light: boolean;
	roles: Record<Role | 'voice', { provider: 'local' | 'gemini'; model: string; ready: boolean; detail: string }>;
	ollama: { ok: boolean; version: string; installed: string[]; sizes?: Record<string, number>; loaded: Array<{ name: string; size_vram: number }>; detail: string };
}

// ---- the Yuna service's local HTTP API (through main's allowlist; tokens never reach this page)

export interface ActivityItem {
	task_id: string;
	kind: string;
	status: string;
	summary: string;
	evidence: string[];
	at: number;
}
export interface AuditEntry {
	audit_id: string;
	at: number;
	tool: string;
	permission: 'read' | 'change' | 'destructive' | string;
	summary: string;
	outcome: string;
	detail: string;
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
	// A form ("kind" absent) has sites and questions; a task made of Yuna's own tools has parameters instead.
	body: { kind?: string; required_inputs?: string[]; permitted_domains?: string[]; parameters?: Array<{ label: string; ask: boolean }>; steps: unknown[] };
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
	gemini: { configured: boolean; saved_key?: boolean; checked?: boolean; ok?: boolean; key?: string; keys_configured?: number; reasoning_model?: string; vision_model?: string; thinking?: string; live_model?: string | null; models_visible?: number; check_ms?: number; detail?: string };
	stt: { ok: boolean; model?: string; wake_model?: string; compute_type?: string; load_ms?: number };
	allowed_domains: string[];
	data_encryption: boolean;
	mode: 'local' | 'hybrid';
	ai?: AiStatus;
	desktop: { connected: boolean; winhost: string | null; tools: number };
	live_voice: string;
}

export interface Options {
	permission_profile: 'standard' | 'trusted' | 'hands-free';
	profiles: Record<string, string>;
	music_app: 'spotify' | 'youtube';
}
export interface SavedAccount {
	site: string;
	account: string;
}

export interface SiteGrant {
	host: string;
	capabilities: string[];
}

const ok = <T,>(value: any, fallback: T): T => (value && !value.error ? (value as T) : fallback);

export const api = {
	activity: async () => {
		const list = await yuna_agent('GET', '/v1/activity');
		return Array.isArray(list) ? (list as ActivityItem[]) : [];
	},
	clearActivity: () => yuna_agent('DELETE', '/v1/activity'),
	audit: async () => {
		const list = await yuna_agent('GET', '/v1/audit?limit=100');
		return Array.isArray(list) ? (list as AuditEntry[]) : [];
	},
	preferences: async () => ok<Record<string, Preference>>(await yuna_agent('GET', '/v1/preferences'), {}),
	setPreference: (key: string, value: string) => yuna_agent('PUT', `/v1/preferences/${key}`, { value }),
	forget: (key: string) => yuna_agent('DELETE', `/v1/preferences/${key}`),
	workflows: async () => {
		const list = await yuna_agent('GET', '/v1/workflows');
		return Array.isArray(list) ? (list as Workflow[]) : [];
	},
	reminders: async () => ok<{ reminders: Reminder[]; timezone: string }>(await yuna_agent('GET', '/v1/reminders'), { reminders: [], timezone: '' }),
	addReminder: (text: string, due_at: number, recurrence: string) => yuna_agent('POST', '/v1/reminders', { text, due_at, recurrence }),
	editReminder: (id: string, patch: Partial<Pick<Reminder, 'text' | 'due_at' | 'recurrence'>>) => yuna_agent('PUT', `/v1/reminders/${id}`, patch),
	deleteReminder: (id: string) => yuna_agent('DELETE', `/v1/reminders/${id}`),
	renameWorkflow: (id: string, name: string) => yuna_agent('PUT', `/v1/workflows/${id}`, { name }),
	deleteWorkflow: (id: string) => yuna_agent('DELETE', `/v1/workflows/${id}`),
	profile: async () => ok<Record<string, ProfileFact>>(await yuna_agent('GET', '/v1/profile'), {}),
	setFact: (key: string, label: string, value: string) => yuna_agent('PUT', `/v1/profile/${key}`, { label, value }),
	deleteFact: (key: string) => yuna_agent('DELETE', `/v1/profile/${key}`),
	exportAll: () => yuna_agent('GET', '/v1/export'),
	// which websites Yuna may click, type, attach or submit on (granted by voice or a yes, revocable here)
	sites: async () => ok<{ sites: SiteGrant[] }>(await yuna_agent('GET', '/v1/sites'), { sites: [] }).sites,
	forgetSite: (host: string) => yuna_agent('DELETE', `/v1/sites/${host}`),
	blockSite: (host: string) => yuna_agent('PUT', `/v1/sites/${host}/block`),
	organizer: (op: string, id: string, text: string) => yuna_agent('POST', '/v1/organizer', { op, id, text }),
	options: async () => ok<Options | null>(await yuna_agent('GET', '/v1/options'), null),
	setOptions: async (patch: Partial<Pick<Options, 'permission_profile' | 'music_app'>>) => ok<Options | null>(await yuna_agent('PUT', '/v1/options', patch), null),
	accounts: async () => ok<{ accounts: SavedAccount[] }>(await yuna_agent('GET', '/v1/accounts'), { accounts: [] }).accounts ?? [],
	addAccount: (site: string) => yuna_agent('POST', '/v1/accounts', { site }),
	forgetAccount: ({ site, account }: SavedAccount) => yuna_agent('POST', '/v1/accounts/forget', { site, account }),
	diagnostics: async () => {
		const data = await yuna_agent('GET', '/v1/diagnostics');
		return data && !data.error ? (data as Diagnostics) : null;
	},
	recheckGemini: () => yuna_agent('POST', '/v1/diagnostics/gemini'),
	aiStatus: async () => {
		const data = await yuna_agent('GET', '/v1/ai/status');
		return data && !data.error ? (data as AiStatus) : null;
	},
	setAiConfig: (patch: Partial<{ mode: 'local' | 'hybrid'; performance: 'auto' | 'light' | 'full'; gemini_roles: CloudRole[]; models: Partial<Record<Role, string>> }>) => yuna_agent('PUT', '/v1/ai/config', patch),
	setGeminiKey: (key: string) => yuna_agent('PUT', '/v1/ai/key', { key }),
	deleteGeminiKey: () => yuna_agent('DELETE', '/v1/ai/key'),
	unloadModel: (model: string) => yuna_agent('POST', '/v1/ai/models/unload', { model }),
	deleteModel: (model: string) => yuna_agent('DELETE', `/v1/ai/models/${model}`),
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
