// Yuna's own two things on screen: her cursor, which shows where she is pointing or acting without moving the owner's
// mouse, and her drawing board. Neither takes focus or input from the app underneath.
import { BrowserWindow, ipcMain, screen, type WebContents, type WebPreferences } from 'electron';

export interface Target {
	x: number; // physical screen pixels, as the Windows helper reports them
	y: number;
	w: number;
	h: number;
	label?: string;
}

export interface Drawing {
	action: 'show' | 'close';
	title?: string;
	caption?: string;
	layers?: string[]; // SVG fragments, shown as pictures: nothing in them can run or load
	parts?: Array<{ shape: string; at: number[]; size: number[]; color: string; label?: string }>; // a model to turn
	step?: number;
	of?: number;
}

const POINT_MS = 3500;

export class Stage {
	private pointer: BrowserWindow | null = null;
	private board: BrowserWindow | null = null;
	private hide: NodeJS.Timeout | null = null;
	private aim: unknown = null;
	private pointing = false;
	private drawing: Drawing | null = null;
	private from: { x: number; y: number } | null = null; // where her cursor was last, so it flies from there
	private readonly options: { webPreferences: WebPreferences; pointerPage: string; boardPage: string };

	constructor(options: { webPreferences: WebPreferences; pointerPage: string; boardPage: string }) {
		this.options = options;
		ipcMain.on('yuna:stage:ready', (event) => this.send(event.sender));
	}

	point(target: Target): void {
		const box = screen.screenToDipRect(null, { x: target.x, y: target.y, width: target.w, height: target.h });
		const { bounds } = screen.getDisplayMatching(box);
		const at = { x: box.x - bounds.x, y: box.y - bounds.y, w: box.width, h: box.height };
		this.aim = { ...at, label: target.label ?? '', from: this.from ?? { x: bounds.width - 40, y: bounds.height - 40 } };
		this.from = { x: at.x + at.w / 2, y: at.y + at.h / 2 };
		this.pointing = true;
		this.open(bounds, POINT_MS);
	}

	/** What she is saying, in a bubble by the owner's mouse (or by her own cursor while she is pointing). */
	say(text: string, hidden: boolean): void {
		if (this.pointing) return;
		const at = screen.getCursorScreenPoint();
		const { bounds } = screen.getDisplayNearestPoint(at);
		const here = { x: at.x - bounds.x + 18, y: at.y - bounds.y + 14 };
		this.aim = { x: here.x, y: here.y, w: 0, h: 0, label: '', caption: text.slice(0, 240), from: here };
		this.open(bounds, Math.min(12_000, 2500 + text.length * 60), hidden);
	}

	private open(bounds: Electron.Rectangle, ms: number, hidden = false): void {
		if (!this.pointer || this.pointer.isDestroyed()) {
			const window = new BrowserWindow({ ...bounds, show: false, frame: false, transparent: true, backgroundColor: '#00000000', focusable: false, skipTaskbar: true, resizable: false, hasShadow: false, alwaysOnTop: true, enableLargerThanScreen: true, title: 'Yuna cursor', webPreferences: this.options.webPreferences });
			this.pointer = window;
			window.setAlwaysOnTop(true, 'screen-saver');
			window.setIgnoreMouseEvents(true);
			window.on('closed', () => this.pointer === window && (this.pointer = null));
			void window.loadFile(this.options.pointerPage).catch(() => window.destroy());
		} else this.send(this.pointer.webContents);
		this.pointer.setContentProtection(hidden);
		this.pointer.setBounds(bounds);
		this.pointer.showInactive();
		if (this.hide) clearTimeout(this.hide);
		this.hide = setTimeout(() => {
			this.pointing = false;
			this.pointer?.destroy();
		}, ms);
	}

	draw(drawing: Drawing): { shown: boolean } {
		if (drawing.action === 'close') {
			this.board?.destroy();
			this.board = this.drawing = null;
			return { shown: false };
		}
		this.drawing = drawing;
		if (!this.board || this.board.isDestroyed()) {
			const window = new BrowserWindow({ width: 900, height: 760, show: false, title: 'Yuna board', backgroundColor: '#0b0b0b', autoHideMenuBar: true, alwaysOnTop: true, webPreferences: this.options.webPreferences });
			this.board = window;
			window.on('closed', () => this.board === window && (this.board = null));
			window.once('ready-to-show', () => window.showInactive());
			void window.loadFile(this.options.boardPage).catch(() => window.destroy());
		} else this.send(this.board.webContents);
		return { shown: true };
	}

	close(): void {
		if (this.hide) clearTimeout(this.hide);
		this.pointer?.destroy();
		this.board?.destroy();
		this.pointer = this.board = this.drawing = null;
		this.pointing = false;
	}

	private send(contents: WebContents): void {
		if (this.pointer && !this.pointer.isDestroyed() && contents.id === this.pointer.webContents.id) contents.send('yuna:stage', this.aim);
		if (this.board && !this.board.isDestroyed() && contents.id === this.board.webContents.id) contents.send('yuna:stage', this.drawing);
	}
}
