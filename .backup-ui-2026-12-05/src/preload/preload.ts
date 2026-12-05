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
	voice: (kind: 'utterance' | 'wake' | 'wake-test' | 'ptt', wav: ArrayBuffer) => ipcRenderer.invoke('yuna:voice', kind, wav),
	getSettings: () => ipcRenderer.invoke('yuna:settings:get'),
	setSettings: (patch: unknown) => ipcRenderer.invoke('yuna:settings:set', patch),
	getStatus: () => ipcRenderer.invoke('yuna:status'),
	agent: (method: string, path: string, body?: unknown) => ipcRenderer.invoke('yuna:agent', method, path, body),
	setInteractive: (interactive: boolean) => ipcRenderer.send('yuna:capsule:interactive', interactive),
	hide: () => ipcRenderer.send('yuna:capsule:hide'),
	show: () => ipcRenderer.send('yuna:capsule:show'),
	overlayIdle: () => ipcRenderer.send('yuna:overlay:idle'),
	focus: () => ipcRenderer.send('yuna:capsule:focus'),
	openSettings: (tab?: string) => ipcRenderer.send('yuna:open-settings', tab),
	openBrowser: () => ipcRenderer.send('yuna:open-browser'),
	diag: (message: string) => ipcRenderer.send('yuna:diag', message), // states and timings only, never words or audio
	on: {
		event: (listener: Listener) => subscribe('yuna:event', listener),
		status: (listener: Listener) => subscribe('yuna:status', listener),
		settings: (listener: Listener) => subscribe('yuna:settings', listener),
		activated: (listener: Listener) => subscribe('yuna:activated', listener),
		highlight: (listener: Listener) => subscribe('yuna:highlight', listener),
		power: (listener: Listener) => subscribe('yuna:power', listener),
		localNotice: (listener: Listener) => subscribe('yuna:local-notice', listener),
		settingsTab: (listener: Listener) => subscribe('yuna:settings-tab', listener),
		dismiss: (listener: Listener) => subscribe('yuna:dismiss', listener),
		pttEnd: (listener: Listener) => subscribe('yuna:ptt-end', listener),
		pttPrepare: (listener: Listener) => subscribe('yuna:ptt-prepare', listener),
		cancel: (listener: Listener) => subscribe('yuna:cancel', listener),
	},
};

contextBridge.exposeInMainWorld('yuna', api);
export type YunaApi = typeof api;
