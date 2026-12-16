// The only API Yuna's renderers get. No Node, no tokens, no arbitrary IPC: a fixed set of calls main validates.
import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';

type Listener = (payload: any) => void;
function subscribe(channel: string, listener: Listener): () => void {
	const wrapped = (_event: IpcRendererEvent, payload: unknown) => listener(payload);
	ipcRenderer.on(channel, wrapped);
	return () => ipcRenderer.removeListener(channel, wrapped);
}

const api = {
	command: (command: unknown) => ipcRenderer.invoke('yuna:command', command),
	speak: (text: string, voice: string, speed: number): Promise<Uint8Array | null> => ipcRenderer.invoke('yuna:speak', text, voice, speed),
	localVoice: (warm?: boolean): Promise<{ ready: boolean; loading: boolean; error: string; voices: Array<{ id: string; name: string; tone: string }> } | null> => ipcRenderer.invoke('yuna:voice:local', warm === true),
	voice: (kind: 'utterance' | 'wake' | 'wake-test' | 'ptt', wav: ArrayBuffer, meta?: { overlap?: number }) => ipcRenderer.invoke('yuna:voice', kind, wav, meta),
	getSettings: () => ipcRenderer.invoke('yuna:settings:get'),
	setSettings: (patch: unknown) => ipcRenderer.invoke('yuna:settings:set', patch),
	getStatus: () => ipcRenderer.invoke('yuna:status'),
	agent: (method: string, path: string, body?: unknown) => ipcRenderer.invoke('yuna:agent', method, path, body),
	setInteractive: (interactive: boolean) => ipcRenderer.send('yuna:capsule:interactive', interactive),
	capsuleDrag: (phase: 'start' | 'move' | 'end', bar?: { x: number; y: number; width: number; height: number }) => ipcRenderer.send('yuna:capsule:drag', phase, bar),
	// the today widget
	today: () => ipcRenderer.invoke('yuna:today'),
	widgetSize: (height: number) => ipcRenderer.send('yuna:widget:size', height),
	widgetClose: () => ipcRenderer.send('yuna:widget:close'),
	widgetPin: (on: boolean) => ipcRenderer.send('yuna:widget:pin', on),
	hide: () => ipcRenderer.send('yuna:capsule:hide'),
	show: () => ipcRenderer.send('yuna:capsule:show'),
	overlayIdle: () => ipcRenderer.send('yuna:overlay:idle'),
	// her cursor and drawing board
	stageReady: () => ipcRenderer.send('yuna:stage:ready'),
	// the zoom lens
	zoomReady: () => ipcRenderer.send('yuna:zoom:ready'),
	zoomDrawing: (width: number, height: number) => ipcRenderer.send('yuna:zoom:drawing', width, height),
	zoomFailed: () => ipcRenderer.send('yuna:zoom:failed'),
	focus: () => ipcRenderer.send('yuna:capsule:focus'),
	openSettings: (tab?: string) => ipcRenderer.send('yuna:open-settings', tab),
	openBrowser: () => ipcRenderer.send('yuna:open-browser'),
	diag: (message: string) => ipcRenderer.send('yuna:diag', message), // states and timings only, never words or audio
	// capsule -> main: the one live assistant state, shared with the home window
	reportState: (state: unknown) => ipcRenderer.send('yuna:assistant-state', state),
	reportLevels: (levels: number[]) => ipcRenderer.send('yuna:levels', levels),
	// home window
	getAssistant: () => ipcRenderer.invoke('yuna:assistant:get'),
	talk: () => ipcRenderer.send('yuna:talk'),
	hideAssistant: () => ipcRenderer.send('yuna:hide-assistant'),
	cancelAll: () => ipcRenderer.send('yuna:cancel-all'),
	sleep: () => ipcRenderer.send('yuna:capsule:sleep'),
	setMuted: (muted: boolean) => ipcRenderer.send('yuna:mute', muted),
	quit: () => ipcRenderer.send('yuna:quit'),
	logTail: () => ipcRenderer.invoke('yuna:log-tail'),
	apps: () => ipcRenderer.invoke('yuna:apps'), // installed and open apps, to choose which to block
	appInfo: () => ipcRenderer.invoke('yuna:app-info'),
	// startup (Docker, Yuna's services, Ollama, model) and the AI settings tab
	startup: () => ipcRenderer.invoke('yuna:startup:get'),
	retryStartup: () => ipcRenderer.invoke('yuna:startup:retry'),
	install: (what: 'ollama' | 'docker' | 'services' | 'browser') => ipcRenderer.invoke('yuna:startup:install', what),
	gpu: () => ipcRenderer.invoke('yuna:gpu'),
	pullModel: (model: string) => ipcRenderer.invoke('yuna:ai:pull', model),
	// the tiny floating logo
	orbReady: () => ipcRenderer.send('yuna:orb:ready'),
	orbClick: () => ipcRenderer.send('yuna:orb:click'),
	orbDrag: (phase: 'start' | 'move' | 'end', x: number, y: number) => ipcRenderer.send('yuna:orb:drag', phase, x, y),
	// camera, picture preview and watching-indicator windows (main checks which window is asking)
	mediaReady: () => ipcRenderer.send('yuna:media:ready'),
	mediaReply: (id: number, ok: boolean, detail = '') => ipcRenderer.send('yuna:media:reply', id, ok, detail),
	mediaButton: (button: 'close' | 'folder' | 'pause' | 'resume' | 'stop') => ipcRenderer.send('yuna:media:button', button),
	mediaSave: (png: ArrayBuffer, choose: boolean) => ipcRenderer.invoke('yuna:media:save', png, choose),
	// reading aloud: the agent saves the position; the capsule reports what it finished
	readingProgress: (docId: string, index: number, state: 'spoken' | 'interrupted') => ipcRenderer.invoke('yuna:command', { type: 'reading_progress', doc_id: docId, index, state }),
	on: {
		event: (listener: Listener) => subscribe('yuna:event', listener),
		status: (listener: Listener) => subscribe('yuna:status', listener),
		settings: (listener: Listener) => subscribe('yuna:settings', listener),
		activated: (listener: Listener) => subscribe('yuna:activated', listener),
		highlight: (listener: Listener) => subscribe('yuna:highlight', listener),
		zoom: (listener: Listener) => subscribe('yuna:zoom', listener),
		stage: (listener: Listener) => subscribe('yuna:stage', listener),
		zoomCursor: (listener: Listener) => subscribe('yuna:zoom:cursor', listener),
		power: (listener: Listener) => subscribe('yuna:power', listener),
		localNotice: (listener: Listener) => subscribe('yuna:local-notice', listener),
		settingsTab: (listener: Listener) => subscribe('yuna:settings-tab', listener),
		dismiss: (listener: Listener) => subscribe('yuna:dismiss', listener),
		pttEnd: (listener: Listener) => subscribe('yuna:ptt-end', listener),
		pttPrepare: (listener: Listener) => subscribe('yuna:ptt-prepare', listener),
		cancel: (listener: Listener) => subscribe('yuna:cancel', listener),
		mirror: (listener: Listener) => subscribe('yuna:mirror', listener),
		assistant: (listener: Listener) => subscribe('yuna:assistant', listener),
		levels: (listener: Listener) => subscribe('yuna:levels', listener),
		startup: (listener: Listener) => subscribe('yuna:startup', listener),
		pullProgress: (listener: Listener) => subscribe('yuna:ai:pull-progress', listener),
		today: (listener: Listener) => subscribe('yuna:today', listener),
		todayRefresh: (listener: Listener) => subscribe('yuna:today:refresh', listener),
		orb: (listener: Listener) => subscribe('yuna:orb', listener),
		orbLeave: (listener: Listener) => subscribe('yuna:orb-leave', listener),
		speechStop: (listener: Listener) => subscribe('yuna:speech-stop', listener),
		media: (listener: Listener) => subscribe('yuna:media', listener),
	},
};

contextBridge.exposeInMainWorld('yuna', api);
export type YunaApi = typeof api;
