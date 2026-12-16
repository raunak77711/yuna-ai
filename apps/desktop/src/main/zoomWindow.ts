// Yuna's own zoom: a click-through glass lens drawn over a live picture of the screen. The picture is only drawn, never
// saved or sent anywhere, and the window is left out of screen captures so the lens doesn't magnify itself.
// Apps the owner blocked are magnified like anything else: this shows the owner their own screen, as Windows Magnifier
// does, and Yuna reads nothing. (Finding something by name goes through the helper, which does refuse blocked apps.)
import { BrowserWindow, desktopCapturer, type Display, ipcMain, screen, type WebContents, type WebPreferences } from 'electron';
import { sectionBox, type Box, type Section, type ZoomState } from '../shared/zoom';

export interface ZoomRequest {
	mode: 'lens' | 'section' | 'grid' | 'rect' | 'closer' | 'farther' | 'off' | 'status';
	section?: Section;
	rect?: { x: number; y: number; w: number; h: number }; // physical screen pixels, as the Windows helper reports them
	level?: number;
	label?: string;
}

const GRID_MS = 30_000; // the numbered sections put themselves away if nothing is chosen
const clampLevel = (level: number) => Math.min(Math.max(Math.round(level), 125), 800);

export class ZoomWindow {
	private window: BrowserWindow | null = null;
	private state: ZoomState | null = null;
	private display: Display | null = null;
	private follow: NodeJS.Timeout | null = null;
	private expire: NodeJS.Timeout | null = null;
	private level = 200;
	private closings = 0; // an opening still under way when the zoom is closed must not put it back
	private readonly options: { webPreferences: WebPreferences; page: string; log: (line: string) => void };

	constructor(options: { webPreferences: WebPreferences; page: string; log: (line: string) => void }) {
		this.options = options;
		ipcMain.on('yuna:zoom:ready', (event) => this.owns(event.sender) && this.send());
		ipcMain.on('yuna:zoom:drawing', (event, width: unknown, height: unknown) => this.owns(event.sender) && this.options.log(`zoom: drawing a ${Number(width)}x${Number(height)} picture`));
		ipcMain.on('yuna:zoom:failed', (event) => this.owns(event.sender) && (this.options.log('zoom: no picture of the screen'), this.close()));
	}

	owns(contents: WebContents | null): boolean {
		return !!contents && !!this.window && !this.window.isDestroyed() && this.window.webContents.id === contents.id;
	}

	status(): { on: boolean; mode: string; level: number } {
		return { on: !!this.state, mode: this.state?.mode ?? 'off', level: this.level };
	}

	async run(request: ZoomRequest): Promise<{ on: boolean; mode: string; level: number }> {
		if (request.level) this.level = clampLevel(request.level);
		switch (request.mode) {
			case 'off':
				this.close();
				break;
			case 'status':
				break;
			case 'closer':
			case 'farther':
				this.level = clampLevel(this.level + (request.mode === 'closer' ? 50 : -50));
				if (this.state) (this.state.level = this.level), this.send();
				else await this.open(screen.getDisplayNearestPoint(screen.getCursorScreenPoint()), { mode: 'lens' });
				break;
			case 'lens':
				await this.open(screen.getDisplayNearestPoint(screen.getCursorScreenPoint()), { mode: 'lens' });
				break;
			case 'grid':
				await this.open(screen.getDisplayNearestPoint(screen.getCursorScreenPoint()), { mode: 'grid' });
				break;
			case 'section': {
				// Sections are of the screen the grid was shown on, or else the one the mouse is on.
				const display = this.state?.mode === 'grid' && this.display ? this.display : screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
				const section = request.section ?? 'middle';
				await this.open(display, { mode: 'view', view: sectionBox(display.bounds.width, display.bounds.height, section), label: /^\d$/.test(section) ? `Section ${section}` : section });
				break;
			}
			case 'rect': {
				const r = request.rect!;
				const dip: Box = screen.screenToDipRect(null, { x: r.x, y: r.y, width: r.w, height: r.h });
				const display = screen.getDisplayMatching(dip);
				await this.open(display, { mode: 'view', view: { x: dip.x - display.bounds.x, y: dip.y - display.bounds.y, width: dip.width, height: dip.height }, label: request.label });
				break;
			}
		}
		return this.status();
	}

	close(): void {
		this.closings++;
		if (this.follow) clearInterval(this.follow);
		if (this.expire) clearTimeout(this.expire);
		this.follow = this.expire = null;
		this.state = null;
		this.display = null;
		this.window?.destroy();
		this.window = null;
	}

	private async open(display: Display, what: Pick<ZoomState, 'mode' | 'view' | 'label'>): Promise<void> {
		const asked = this.closings;
		const sources = await desktopCapturer.getSources({ types: ['screen'], thumbnailSize: { width: 0, height: 0 } });
		const source = sources.find((s) => s.display_id === String(display.id)) ?? sources[0];
		if (asked !== this.closings) return;
		if (!source) throw new Error("Windows didn't give me a picture of the screen.");
		const { bounds, scaleFactor } = display;
		this.display = display;
		this.state = { ...what, level: this.level, source: source.id, screen: { width: bounds.width, height: bounds.height, scale: scaleFactor } };
		if (this.expire) clearTimeout(this.expire);
		this.expire = what.mode === 'grid' ? setTimeout(() => this.close(), GRID_MS) : null;
		if (!this.window || this.window.isDestroyed()) {
			const window = new BrowserWindow({ ...bounds, show: false, frame: false, transparent: true, backgroundColor: '#00000000', focusable: false, skipTaskbar: true, resizable: false, movable: false, hasShadow: false, alwaysOnTop: true, enableLargerThanScreen: true, title: 'Yuna zoom', webPreferences: this.options.webPreferences });
			this.window = window;
			window.setAlwaysOnTop(true, 'screen-saver');
			window.setIgnoreMouseEvents(true); // never takes input: the app underneath is used as usual
			window.setContentProtection(true);
			window.on('closed', () => this.window === window && (this.window = null));
			await window.loadFile(this.options.page).catch((error) => {
				if (asked === this.closings) throw error;
			}); // it says when it is ready to draw
		} else this.send();
		if (!this.window || asked !== this.closings) return;
		this.window.setBounds(bounds);
		this.window.showInactive();
		if (what.mode === 'lens') this.follow ??= setInterval(() => this.track(), 16);
		else if (this.follow) (clearInterval(this.follow), (this.follow = null));
		this.track();
	}

	private send(): void {
		if (this.window && !this.window.isDestroyed() && this.state) this.window.webContents.send('yuna:zoom', this.state);
		this.track();
	}

	private track(): void {
		if (!this.window || this.window.isDestroyed() || this.state?.mode !== 'lens' || !this.display) return;
		const cursor = screen.getCursorScreenPoint();
		const under = screen.getDisplayNearestPoint(cursor);
		if (under.id !== this.display.id) {
			this.display = under; // set at once, so the next tick doesn't start a second move
			void this.open(under, { mode: 'lens' }).catch((error) => this.options.log(`zoom: ${String(error)}`));
			return;
		}
		this.window.webContents.send('yuna:zoom:cursor', { x: cursor.x - this.display.bounds.x, y: cursor.y - this.display.bounds.y });
	}
}
