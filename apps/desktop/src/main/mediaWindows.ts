// The three small windows for seeing: the camera (the only place video is ever granted), the preview of a picture just
// taken (crop, save as, show in folder), and the "Yuna is watching" indicator that must be up before anything watches.
// A photo lives in the camera window's memory until the owner says or presses save; nothing is written before that.
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { app, BrowserWindow, dialog, ipcMain, screen, shell } from 'electron';
import { decodePng, pictureName } from './media';
import { protectedReason, type PathEnv } from './paths';
import type { WinHostReply } from './winhost';

export type MediaDeps = {
	renderer: string;
	webPreferences: Electron.WebPreferences;
	protect: () => boolean; // keep these windows out of screen captures (Settings)
	paths: () => PathEnv;
	/** A button on the indicator: the same words the owner would say. */
	say: (words: string) => void;
};

type View = 'camera' | 'preview' | 'share';
type Reply = { ok: boolean; detail: string };

export class MediaWindows {
	private windows = new Map<View, BrowserWindow>();
	private ready = new Map<number, () => void>(); // webContents id -> its page is listening
	private waiting = new Map<number, (reply: Reply) => void>();
	private nextRequest = 1;
	private saved = { camera: '', preview: '' };
	private readonly deps: MediaDeps;

	constructor(deps: MediaDeps) {
		this.deps = deps;
		ipcMain.on('yuna:media:ready', (event) => {
			this.ready.get(event.sender.id)?.();
			this.ready.delete(event.sender.id);
		});
		ipcMain.on('yuna:media:reply', (event, id: unknown, ok: unknown, detail: unknown) => {
			if (!this.viewOf(event.sender) || typeof id !== 'number') return;
			this.waiting.get(id)?.({ ok: ok === true, detail: String(detail ?? '').slice(0, 300) });
			this.waiting.delete(id);
		});
		ipcMain.on('yuna:media:button', (event, button: unknown) => this.press(event.sender, String(button)));
		ipcMain.handle('yuna:media:save', (event, png: unknown, choose: unknown) => this.save(event.sender, png, choose === true));
	}

	isCamera(contents: Electron.WebContents | null): boolean {
		return !!contents && this.viewOf(contents) === 'camera';
	}

	async camera(action: 'open' | 'capture' | 'retake' | 'save' | 'close'): Promise<WinHostReply> {
		if (action === 'close') {
			this.close('camera');
			return { ok: true, result: { open: false } };
		}
		if (action === 'open') {
			const window = await this.open('camera', { width: 560, height: 560, title: 'Yuna camera (on)' });
			const started = await this.ask(window, 'start', 15_000);
			if (!started.ok) {
				this.close('camera');
				return { ok: false, error: started.detail || "I couldn't start the camera." };
			}
			return { ok: true, result: { open: true } };
		}
		const window = this.windows.get('camera');
		if (!window) return { ok: false, error: "The camera isn't on." };
		this.saved.camera = '';
		const reply = await this.ask(window, action, 15_000);
		if (!reply.ok) return { ok: false, error: reply.detail || "The camera didn't respond." };
		if (action !== 'save') return { ok: true, result: { open: true } };
		const path = this.saved.camera;
		if (!path) return { ok: false, error: 'There is no photo to save yet.' };
		setTimeout(() => this.close('camera'), 1200); // the camera goes off once the photo is kept
		return { ok: true, result: { path } };
	}

	/** Show a picture that was just saved, so it can be checked, cropped, saved elsewhere or found. */
	async preview(png: Buffer, path: string): Promise<void> {
		this.saved.preview = path;
		const window = await this.open('preview', { width: 900, height: 660, title: 'Yuna picture' });
		window.webContents.send('yuna:media', { type: 'picture', src: `data:image/png;base64,${png.toString('base64')}`, path });
	}

	async share(state: 'on' | 'paused' | 'off', label: string): Promise<WinHostReply> {
		if (state === 'off') {
			this.close('share');
			return { ok: true, result: { state } };
		}
		const area = screen.getPrimaryDisplay().workArea;
		const window = await this.open('share', {
			width: 480,
			height: 64,
			x: area.x + Math.round((area.width - 480) / 2),
			y: area.y + 8,
			frame: false,
			resizable: false,
			minimizable: false,
			focusable: false,
			skipTaskbar: true,
			title: 'Yuna is watching',
		});
		window.webContents.send('yuna:media', { type: 'share', state, label });
		return window.isVisible() ? { ok: true, result: { state } } : { ok: false, error: "I couldn't show the watching indicator, so I won't watch." };
	}

	closeAll(): void {
		for (const view of [...this.windows.keys()]) this.close(view);
	}

	close(view: View): void {
		const window = this.windows.get(view);
		this.windows.delete(view);
		if (window && !window.isDestroyed()) window.destroy(); // destroying the camera window releases the camera
	}

	protect(on: boolean): void {
		for (const window of this.windows.values()) if (!window.isDestroyed()) window.setContentProtection(on);
	}

	private viewOf(contents: Electron.WebContents): View | null {
		for (const [view, window] of this.windows) if (!window.isDestroyed() && window.webContents.id === contents.id) return view;
		return null;
	}

	private async open(view: View, options: Electron.BrowserWindowConstructorOptions): Promise<BrowserWindow> {
		const existing = this.windows.get(view);
		if (existing && !existing.isDestroyed()) {
			if (!existing.isVisible()) existing.showInactive();
			return existing;
		}
		const window = new BrowserWindow({ ...options, show: false, alwaysOnTop: true, backgroundColor: '#0b0b0d', autoHideMenuBar: true, webPreferences: this.deps.webPreferences });
		window.setAlwaysOnTop(true, view === 'share' ? 'screen-saver' : 'floating');
		window.setContentProtection(this.deps.protect());
		window.setMenu(null);
		window.on('page-title-updated', (event) => event.preventDefault()); // "camera (on)" stays in the title bar
		window.on('closed', () => {
			if (this.windows.get(view) === window) this.windows.delete(view);
		});
		this.windows.set(view, window);
		const listening = new Promise<void>((done, fail) => {
			const timer = setTimeout(() => fail(new Error('window did not load')), 10_000);
			this.ready.set(window.webContents.id, () => {
				clearTimeout(timer);
				done();
			});
		});
		listening.catch(() => undefined); // awaited below; a page that fails to load first must not leave it unhandled
		try {
			await window.loadFile(join(this.deps.renderer, 'media.html'), { query: { view } });
			await listening;
		} catch (error) {
			this.close(view);
			throw error;
		}
		window.showInactive(); // never takes the keyboard from what the owner is doing
		return window;
	}

	private ask(window: BrowserWindow, action: string, timeoutMs: number): Promise<Reply> {
		const id = this.nextRequest++;
		return new Promise((done) => {
			const timer = setTimeout(() => {
				this.waiting.delete(id);
				done({ ok: false, detail: "The camera didn't respond in time." });
			}, timeoutMs);
			this.waiting.set(id, (reply) => {
				clearTimeout(timer);
				done(reply);
			});
			window.webContents.send('yuna:media', { type: 'do', id, action });
		});
	}

	private async save(sender: Electron.WebContents, png: unknown, choose: boolean): Promise<{ path?: string; error?: string }> {
		const view = this.viewOf(sender);
		if ((view !== 'camera' && view !== 'preview') || !(png instanceof ArrayBuffer || png instanceof Uint8Array)) return { error: 'refused' };
		const bytes = decodePng(Buffer.from(png as ArrayBuffer).toString('base64'));
		if (!bytes) return { error: "That isn't a picture." };
		const folder = join(app.getPath('pictures'), view === 'camera' ? 'Yuna' : 'Screenshots');
		let file = join(folder, pictureName(view === 'camera' ? 'photo' : 'crop', new Date()));
		if (choose) {
			const window = this.windows.get(view);
			if (!window) return { error: 'closed' };
			const picked = await dialog.showSaveDialog(window, { defaultPath: file, filters: [{ name: 'PNG picture', extensions: ['png'] }] });
			if (picked.canceled || !picked.filePath) return { error: '' };
			const refusal = protectedReason(picked.filePath, this.deps.paths());
			if (refusal) return { error: `I can't save there: ${refusal}.` };
			file = picked.filePath;
		}
		try {
			mkdirSync(join(file, '..'), { recursive: true });
			writeFileSync(file, bytes);
		} catch {
			return { error: "I couldn't write the file." };
		}
		this.saved[view] = file;
		return { path: file };
	}

	private press(sender: Electron.WebContents, button: string): void {
		const view = this.viewOf(sender);
		if (!view) return;
		if (view === 'share') {
			if (button === 'pause') this.deps.say('pause screen sharing');
			else if (button === 'resume') this.deps.say('resume screen sharing');
			else if (button === 'stop') {
				this.deps.say('end screen sharing');
				this.close('share'); // the owner pressed stop: the indicator goes even if the agent is away
			}
		} else if (button === 'close') this.close(view);
		else if (button === 'folder' && view === 'preview' && this.saved.preview) shell.showItemInFolder(this.saved.preview);
	}
}
