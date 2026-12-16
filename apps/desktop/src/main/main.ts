// Yuna desktop shell (Electron main process): tray, global activation, capsule + overlay windows, the trusted agent
// connection and the managed browser. Renderers are sandboxed; every IPC message is validated here.
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, statSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import {
	app,
	BrowserWindow,
	desktopCapturer,
	globalShortcut,
	ipcMain,
	Menu,
	nativeImage,
	nativeTheme,
	Notification,
	powerMonitor,
	screen,
	session,
	shell,
	Tray,
	type Display,
} from 'electron';
import { type AgentEvent, type AppInfo, type AssistantState, defaultSettings, type HighlightMessage, idleAssistant, RendererCommand, type Settings, type Status } from '../shared/contracts';
import { orbLook } from '../shared/orb';
import { validSettings } from '../shared/settings-check';
import { PREVIEW_STATES } from '../shared/previewStates';
import WebSocket from 'ws';
import { AgentConnection } from './agent';
import { agentRouteAllowed } from './agent-routes';
import { acceleratorKeys, cannotBlock, DESKTOP_COMMANDS, pathsToCheck, permissionRefusal, validateDesktopRequest, VOICE_SETTINGS, voiceSetting, winhostOutdated, withoutContent } from './desktop';
import { echoOverlap } from './voice';
import { normalisedBoxToScreen, type PageMetrics, viewportToScreen } from './geometry';
import { ensureLocalEnv } from './firstrun';
import { type ZoomRequest, ZoomWindow } from './zoomWindow';
import { type Drawing, Stage, type Target } from './stageWindows';
import { docx, html } from './docfile';
import { decodePng, fitWithin, mediaAllowed, pictureName, sourceForWindow } from './media';
import { MediaWindows } from './mediaWindows';
import { cornerAt, spotFor, windowAt } from './placement';
import { checkDocumentPath, checkUploadPath, pathEnv, protectedReason } from './paths';
import { claudeExtensionVersion, vscodeCandidates } from './vscode';
import { NativeEngine } from './native';
import { type RunResult, type StartupStage, Supervisor, type SupervisorDeps } from './supervisor';
import { findWinHost, WinHost, type WinHostReply } from './winhost';

const PREVIEW = process.argv.includes('--preview');
const CAPTURE = process.argv.includes('--capture');
const RENDERER = join(__dirname, '../renderer');
const PRELOAD = join(__dirname, 'preload.js');
const CAPSULE_BASE = { width: 460, height: 620 };
const CAPSULE_PAD = 12; // the empty border in the capsule's window (.stage padding)
const CAPSULE_ZOOM: Record<Settings['capsuleSize'], number> = { compact: 0.9, regular: 1, large: 1.15 };
const capsuleZoom = () => CAPSULE_ZOOM[settings.capsuleSize] ?? 1;
const capsuleSize = () => ({ width: Math.round(CAPSULE_BASE.width * capsuleZoom()), height: Math.round(CAPSULE_BASE.height * capsuleZoom()) });
const FALLBACK_HOTKEYS = ['Control+Alt+Space', 'Control+Shift+Space'];
const CDP_PORT = 9333;

if (!app.requestSingleInstanceLock() || process.argv.includes('--quit')) {
	// Either Yuna already runs (it handles this launch: see second-instance), or `--quit` found nothing to quit.
	app.quit();
	process.exit(0);
}
app.setAppUserModelId('ai.yuna.desktop');

// ---------------------------------------------------------------- configuration

// The compose project for Yuna's services: shipped in the installed app's resources, or the repository when developing.
const STACK_ROOT = app.isPackaged ? join(process.resourcesPath, 'stack') : resolve(app.getAppPath(), '../..');

/**
 * First run without scripts: the settings file (%APPDATA%\Yuna\.env) is created from the shipped template and gets its two
 * local secrets. A developer's repository .env is used as it is. YUNA_ENV_FILE then names the file for this app and
 * for docker compose (the agent container reads it). Values are never logged.
 */
function prepareLocalEnv(): void {
	if (process.env.YUNA_ENV_FILE) return;
	const repoEnv = resolve(app.getAppPath(), '../../.env');
	if (!app.isPackaged && existsSync(repoEnv)) {
		process.env.YUNA_ENV_FILE = repoEnv;
		return;
	}
	const file = join(app.getPath('userData'), '.env');
	const template = join(STACK_ROOT, '.env.example');
	try {
		const result = ensureLocalEnv(file, existsSync(template) ? readFileSync(template, 'utf8') : null, {
			exists: existsSync,
			read: (path) => readFileSync(path, 'utf8'),
			write: (path, text) => {
				mkdirSync(dirname(path), { recursive: true });
				writeFileSync(path, text, 'utf8');
			},
			random: (n) => randomBytes(n),
		});
		if (result.created || result.generated.length) log(`first run: settings file ${result.created ? 'created' : 'completed'}${result.generated.length ? ` (generated ${result.generated.join(', ')})` : ''}`);
		process.env.YUNA_ENV_FILE = file;
	} catch (error) {
		log(`first run: the settings file couldn't be prepared: ${String(error).slice(0, 160)}`);
	}
}

function readEnvFile(): Record<string, string> {
	const candidates = [process.env.YUNA_ENV_FILE, resolve(app.getAppPath(), '../../.env'), join(app.getPath('userData'), '.env')];
	for (const file of candidates) {
		if (file && existsSync(file)) {
			const values: Record<string, string> = {};
			for (const line of readFileSync(file, 'utf8').split(/\r?\n/)) {
				const match = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/);
				if (match) values[match[1]] = match[2];
			}
			return values;
		}
	}
	return {};
}

// ---------------------------------------------------------------- diagnostics log
// Lifecycle facts only (connection, shortcut, displays, highlight geometry, field labels). Never values, audio,
// transcripts or tokens. Kept under 1 MB: the previous file is rotated to yuna.log.1.
const logFile = () => join(app.getPath('userData'), 'yuna.log');
function log(message: string): void {
	const line = `${new Date().toISOString()} ${message}\n`;
	if (!app.isPackaged) process.stdout.write(line);
	try {
		if (existsSync(logFile()) && statSync(logFile()).size > 1_000_000) renameSync(logFile(), `${logFile()}.1`);
		appendFileSync(logFile(), line);
	} catch {
		// logging must never break Yuna
	}
}

const settingsFile = () => join(app.getPath('userData'), 'settings.json');
let settings: Settings = { ...defaultSettings };
function loadSettings(): void {
	try {
		settings = { ...defaultSettings, ...validSettings(JSON.parse(readFileSync(settingsFile(), 'utf8'))) }; // a hand-edited or damaged file can't put a bad value in
		if (settings.hotkey === 'Control+Y') settings.hotkey = defaultSettings.hotkey; // Ctrl+Y is retired: it is Redo everywhere
	} catch {
		settings = { ...defaultSettings };
	}
}
function saveSettings(): void {
	mkdirSync(app.getPath('userData'), { recursive: true });
	writeFileSync(settingsFile(), JSON.stringify(settings, null, 2));
}

// ---------------------------------------------------------------- state

let capsule: BrowserWindow | null = null;
let homeWindow: BrowserWindow | null = null; // the unified home: overview, live control and settings in one window
let widget: BrowserWindow | null = null; // the today card; exists only while it is shown
let orb: BrowserWindow | null = null; // the tiny floating logo: Yuna at rest
let orbSuppressed = false; // "hide" / "invisible": nothing on screen until she's called again
const pendingCards = new Set<string>(); // confirmation and cloud-consent cards waiting on the owner
let tray: Tray | null = null;
let agent: AgentConnection | null = null;
let winhost: WinHost | null = null;
const overlays = new Map<number, BrowserWindow>();
const status: Status = {
	connection: 'connecting',
	mode: 'local',
	browser: 'unknown',
	hotkey: { accelerator: '', registered: false, detail: '' },
	agentDetail: '',
	windows: 'starting',
	micMuted: false,
	asleep: false,
};
let assistant: AssistantState = { ...idleAssistant }; // reported by the capsule, shared with the home window
let lastTask: unknown = null; // the agent's latest task snapshot, so a newly opened home window starts in sync
let targetCaptured: (() => void) | null = null;
let quitting = false;

const secureWebPreferences = {
	preload: PRELOAD,
	contextIsolation: true,
	nodeIntegration: false,
	sandbox: true,
	webSecurity: true,
	spellcheck: false,
	backgroundThrottling: false, // the capsule's audio/waveform must keep running while not focused
};

let media: MediaWindows | null = null; // camera, picture preview and the "watching" indicator
let zoomWindow: ZoomWindow | null = null; // Yuna's glass lens and its six sections
let stage: Stage | null = null; // her cursor and drawing board
let spoken = ''; // Gemini's words this turn, for the bubble by the mouse
const seenControls = new Map<string, Target>(); // where the last snapshots' controls are, so her cursor can go to them

function broadcast(channel: string, payload: unknown): void {
	for (const window of [capsule, homeWindow, widget, ...overlays.values()]) {
		if (window && !window.isDestroyed()) window.webContents.send(channel, payload);
	}
}

function sendStatus(): void {
	broadcast('yuna:status', status);
	updateTray();
	refreshOrb();
}

// ---------------------------------------------------------------- capsule

function activeDisplay(): Display {
	return screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
}

function positionCapsule(display: Display = activeDisplay()): void {
	if (!capsule) return;
	const { width, height } = capsuleSize();
	const { capsuleX, capsuleY } = settings;
	if (capsuleX !== null && capsuleY !== null) {
		// The owner put it somewhere: it comes back there, whatever screen the mouse is on.
		const home = screen.getDisplayNearestPoint({ x: capsuleX, y: capsuleY }).workArea;
		capsule.setBounds(windowAt({ ...settings, capsuleX, capsuleY }, { width, height }, home, CAPSULE_PAD * capsuleZoom()));
		return;
	}
	const area = display.workArea;
	const margin = 12;
	const positions = {
		bottom: { x: area.x + Math.round((area.width - width) / 2), y: area.y + area.height - height - margin },
		top: { x: area.x + Math.round((area.width - width) / 2), y: area.y + margin },
		left: { x: area.x + margin, y: area.y + Math.round((area.height - height) / 2) },
		right: { x: area.x + area.width - width - margin, y: area.y + Math.round((area.height - height) / 2) },
	};
	capsule.setBounds({ ...positions[settings.edge], width, height });
}

// Dragging: the window follows the mouse; letting go remembers where the bar is.
let capsuleGrab: { dx: number; dy: number } | null = null;
function dragCapsule(phase: unknown, bar: unknown): void {
	if (!capsule) return;
	const cursor = screen.getCursorScreenPoint();
	const { x, y } = capsule.getBounds();
	if (phase === 'start') capsuleGrab = { dx: cursor.x - x, dy: cursor.y - y };
	else if (!capsuleGrab) return;
	else if (phase === 'move') capsule.setBounds({ x: cursor.x - capsuleGrab.dx, y: cursor.y - capsuleGrab.dy, ...capsuleSize() });
	else if (phase === 'end') {
		capsuleGrab = null;
		const b = bar as Partial<Record<'x' | 'y' | 'width' | 'height', unknown>> | null;
		if (![b?.x, b?.y, b?.width, b?.height].every((n) => typeof n === 'number' && Number.isFinite(n))) return;
		const zoom = capsuleZoom();
		const box = { x: x + Number(b!.x) * zoom, y: y + Number(b!.y) * zoom, width: Number(b!.width) * zoom, height: Number(b!.height) * zoom };
		updateSettings(spotFor(box, screen.getDisplayNearestPoint(cursor).workArea));
	}
}

function createCapsule(): void {
	capsule = new BrowserWindow({
		...capsuleSize(),
		show: false,
		frame: false,
		transparent: true,
		backgroundColor: '#00000000',
		resizable: false,
		movable: false,
		minimizable: false,
		maximizable: false,
		fullscreenable: false,
		skipTaskbar: true,
		hasShadow: false,
		alwaysOnTop: true,
		title: 'Yuna',
		webPreferences: secureWebPreferences,
	});
	capsule.setAlwaysOnTop(true, 'pop-up-menu');
	capsule.setContentProtection(settings.hideFromCapture); // keep Yuna out of screen captures (off only to record a demo)
	// Transparent areas pass clicks through; the renderer turns hit-testing on over its visible controls.
	capsule.setIgnoreMouseEvents(true, { forward: true });
	capsule.loadFile(join(RENDERER, 'capsule.html'));
	capsule.webContents.on('did-finish-load', () => {
		capsule?.webContents.setZoomFactor(capsuleZoom());
		syncMirror();
	});
	capsule.on('close', (event) => {
		if (!quitting) {
			event.preventDefault();
			capsule?.hide(); // hiding is never cancelling
		}
	});
	positionCapsule();
}

// ---------------------------------------------------------------- the today widget

const WIDGET_WIDTH = 296;
let widgetHeight = 220;
let today: unknown = null; // the agent's latest timers, focus, tasks and habits

function placeWidget(): void {
	if (!widget || widget.isDestroyed()) return;
	const size = { width: WIDGET_WIDTH, height: widgetHeight };
	const { widgetX, widgetY } = settings;
	const saved = widgetX !== null && widgetY !== null;
	const area = (saved ? screen.getDisplayNearestPoint({ x: widgetX, y: widgetY }) : screen.getPrimaryDisplay()).workArea;
	widget.setBounds({ ...cornerAt(saved ? widgetX : area.x + area.width - WIDGET_WIDTH - 16, saved ? widgetY : area.y + 16, size, area), ...size });
}

const showWidget = (show: boolean) => void updateSettings({ widgetShown: show });

/** Shown without taking the keyboard. Hiding closes the window, so a hidden widget costs nothing. */
function syncWidget(): void {
	if (!settings.widgetShown) {
		widget?.destroy();
		widget = null;
		return;
	}
	if (widget && !widget.isDestroyed()) return;
	widget = new BrowserWindow({
		width: WIDGET_WIDTH,
		height: widgetHeight,
		show: false,
		frame: false,
		transparent: true,
		backgroundColor: '#00000000',
		resizable: false,
		minimizable: false,
		maximizable: false,
		fullscreenable: false,
		skipTaskbar: true,
		hasShadow: false,
		alwaysOnTop: settings.widgetOnTop,
		title: 'Yuna today',
		webPreferences: { ...secureWebPreferences, backgroundThrottling: true },
	});
	widget.setContentProtection(settings.hideFromCapture);
	widget.loadFile(join(RENDERER, 'widget.html'));
	widget.on('moved', () => {
		if (!widget || widget.isDestroyed()) return;
		const [x, y] = widget.getPosition();
		updateSettings({ widgetX: x, widgetY: y });
	});
	widget.on('closed', () => (widget = null));
	placeWidget();
}

function registerWidgetIpc(): void {
	ipcMain.on('yuna:widget:size', (event, height: unknown) => {
		if (!fromWidget(event.sender) || typeof height !== 'number' || !Number.isFinite(height)) return;
		widgetHeight = Math.round(Math.min(Math.max(height, 80), 620));
		placeWidget();
		if (!widget!.isVisible()) widget!.showInactive();
	});
	ipcMain.on('yuna:widget:close', (event) => fromWidget(event.sender) && showWidget(false));
	ipcMain.on('yuna:widget:pin', (event, on: unknown) => fromWidget(event.sender) && updateSettings({ widgetOnTop: on === true }));
	ipcMain.handle('yuna:today', async (event) => {
		if (!fromOurWindow(event.sender) && !fromWidget(event.sender)) return null;
		return (today = (await agent?.request('/v1/today', 'GET').catch(() => null)) ?? today);
	});
}

// ---------------------------------------------------------------- the tiny floating logo

const ORB_SIZE = 56;

function orbHome(): { x: number; y: number } {
	const saved = settings.orbX !== null && settings.orbY !== null ? { x: settings.orbX, y: settings.orbY } : null;
	if (saved) {
		// Keep it on a display that still exists (a monitor may have been unplugged since).
		const area = screen.getDisplayNearestPoint(saved).workArea;
		return { x: Math.min(Math.max(saved.x, area.x), area.x + area.width - ORB_SIZE), y: Math.min(Math.max(saved.y, area.y), area.y + area.height - ORB_SIZE) };
	}
	const area = screen.getPrimaryDisplay().workArea;
	return { x: area.x + area.width - ORB_SIZE - 16, y: area.y + area.height - ORB_SIZE - 16 };
}

function createOrb(): void {
	orb = new BrowserWindow({
		width: ORB_SIZE,
		height: ORB_SIZE,
		...orbHome(),
		show: false,
		frame: false,
		transparent: true,
		backgroundColor: '#00000000',
		resizable: false,
		minimizable: false,
		maximizable: false,
		fullscreenable: false,
		focusable: false, // never steals the keyboard from the app the owner is in
		skipTaskbar: true,
		hasShadow: false,
		alwaysOnTop: true,
		title: 'Yuna',
		webPreferences: secureWebPreferences,
	});
	orb.setAlwaysOnTop(true, 'floating');
	orb.setContentProtection(settings.hideFromCapture);
	orb.loadFile(join(RENDERER, 'orb.html'));
	orb.on('close', (event) => {
		if (!quitting) {
			event.preventDefault();
			orb?.hide();
		}
	});
}

let orbLeaving: NodeJS.Timeout | null = null;
/** The logo shows whenever the capsule is down and the resting state is "tiny", unless the owner hid Yuna by voice. */
function refreshOrb(): void {
	if (!orb || orb.isDestroyed()) return;
	const look = orbLook({
		interaction: assistant.interaction,
		micOn: assistant.micOn,
		busy: !!assistant.busyLabel,
		taskStatus: (lastTask as { status?: string } | null)?.status ?? null,
		pendingConfirm: pendingCards.size > 0,
		micMuted: status.micMuted,
		speechMuted: settings.speechMuted,
	});
	orb.webContents.send('yuna:orb', look);
	const wanted = settings.restingState === 'tiny' && !settings.invisible && !orbSuppressed && !status.asleep && !assistant.shown;
	if (wanted) {
		if (orbLeaving) clearTimeout(orbLeaving);
		orbLeaving = null;
		orb.webContents.send('yuna:orb-leave', false);
		if (!orb.isVisible()) orb.showInactive();
	} else if (orb.isVisible() && !orbLeaving) {
		orb.webContents.send('yuna:orb-leave', true); // sink back into the shadow, then go
		orbLeaving = setTimeout(() => {
			orbLeaving = null;
			orb?.hide();
		}, 230);
	}
}

function setOrbVisible(visible: boolean): void {
	orbSuppressed = !visible;
	refreshOrb();
}

function registerOrbIpc(): void {
	const fromOrb = (sender: Electron.WebContents) => !!orb && !orb.isDestroyed() && orb.webContents.id === sender.id;
	ipcMain.on('yuna:orb:ready', (event) => fromOrb(event.sender) && refreshOrb());
	ipcMain.on('yuna:orb:click', (event) => {
		if (fromOrb(event.sender)) void activate('hotkey');
	});
	let grab = { dx: 0, dy: 0 };
	ipcMain.on('yuna:orb:drag', (event, phase: unknown, x: unknown, y: unknown) => {
		if (!fromOrb(event.sender) || !orb || typeof x !== 'number' || typeof y !== 'number' || !Number.isFinite(x) || !Number.isFinite(y)) return;
		const [left, top] = orb.getPosition();
		if (phase === 'start') grab = { dx: x - left, dy: y - top };
		else if (phase === 'move') orb.setPosition(Math.round(x - grab.dx), Math.round(y - grab.dy));
		else if (phase === 'end') {
			const [nx, ny] = orb.getPosition();
			updateSettings({ orbX: nx, orbY: ny });
		}
	});
}

type ActivationSource = 'hotkey' | 'wake' | 'tray' | 'ptt' | 'home' | 'arise';

async function activate(source: ActivationSource, extra: Record<string, unknown> = {}): Promise<void> {
	if (!capsule) return;
	// 1. Capture the user's browser target and foreground window before anything of Yuna's could take focus.
	const captured = new Promise<void>((done) => {
		targetCaptured = done;
		setTimeout(done, 350);
	});
	agent?.send({ type: 'activate' });
	orbSuppressed = false; // being called brings Yuna back from "invisible"
	setAsleep(false); // before 'activated', so the capsule is awake when it arrives
	// 2. Show without taking focus: the user's app keeps the keyboard (dictation types there). Voice-only mode shows nothing.
	if (!settings.invisible) {
		if (!capsule.isVisible()) positionCapsule();
		capsule.showInactive();
	}
	capsule.webContents.send('yuna:activated', { source, listen: settings.listenOnActivate && !status.micMuted, invisible: settings.invisible, ...extra });
	if (homeWindow && !homeWindow.isDestroyed()) homeWindow.webContents.send('yuna:activated', { source }); // the shortcut visual lights up
	if ((source === 'tray' || source === 'home') && !settings.invisible) {
		await captured;
		capsule.focus(); // only from the tray: the user is not in another app, so typing to Yuna is the useful default
	}
}

function dismiss(): void {
	// Hiding is never cancelling: running actions continue and still report back.
	if (capsule && !capsule.isDestroyed()) capsule.webContents.send('yuna:dismiss');
}

/** "Hide"/"Invisible" (nothing on screen) or "Go into the shadows" (back to the tiny logo). Never cancels anything. */
function hideYuna(to: 'tiny' | 'hidden'): void {
	dismiss();
	setOrbVisible(to === 'tiny' && !settings.invisible);
}

/** Hidden and silent: nothing on screen and nothing spoken until she is called by name (or by the shortcut or tray). */
function setAsleep(asleep: boolean): void {
	if (status.asleep === asleep) return;
	status.asleep = asleep;
	log(asleep ? 'hidden until called' : 'awake again');
	sendStatus();
	refreshOrb();
}

// Ctrl+Space: a tap shows or hides Yuna; holding it is push-to-talk (speak, release, done). The helper polls the key
// state for that short moment; Yuna never installs a keyboard hook. Auto-repeat while held is ignored.
let pressing = false;
async function onHotkey(): Promise<void> {
	if (pressing) return;
	pressing = true;
	try {
		// Warm the microphone while we find out whether this is a hold: the first syllable isn't lost.
		if (!status.micMuted && !capsule?.isVisible()) capsule?.webContents.send('yuna:ptt-prepare');
		const keys = acceleratorKeys(status.hotkey.accelerator);
		const held = keys && winhost?.ready ? await winhost.call('keys.held', { vks: keys, ms: settings.holdToTalkMs }, 2000) : null;
		log(`shortcut ${held?.result?.held ? 'held: push-to-talk' : `tap (${held ? `released after ${held.result?.released_after_ms ?? '?'} ms` : 'no key polling'})`}`);
		if (!held?.ok || !held.result?.held) {
			if (capsule?.isVisible()) dismiss();
			else await activate('hotkey');
			return;
		}
		if (status.micMuted) {
			await activate('hotkey');
			return;
		}
		await activate('ptt');
		const released = await winhost!.call('keys.wait_release', { vks: keys, timeout_ms: 60_000 }, 65_000);
		log(`push-to-talk released after ${Number(released.result?.held_ms ?? 0) + settings.holdToTalkMs} ms`);
		capsule?.webContents.send('yuna:ptt-end', { held_ms: Number(released.result?.held_ms ?? 0) + settings.holdToTalkMs });
	} finally {
		pressing = false;
	}
}

// ---------------------------------------------------------------- overlays (click-through highlight)

function overlayFor(display: Display): BrowserWindow {
	let window = overlays.get(display.id);
	if (window && !window.isDestroyed()) return window;
	window = new BrowserWindow({
		...display.bounds,
		show: false,
		frame: false,
		transparent: true,
		backgroundColor: '#00000000',
		focusable: false,
		skipTaskbar: true,
		resizable: false,
		movable: false,
		hasShadow: false,
		alwaysOnTop: true,
		enableLargerThanScreen: true,
		webPreferences: secureWebPreferences,
	});
	window.setAlwaysOnTop(true, 'screen-saver');
	window.setIgnoreMouseEvents(true); // never takes input
	window.setContentProtection(settings.hideFromCapture);
	window.loadFile(join(RENDERER, 'overlay.html'));
	overlays.set(display.id, window);
	return window;
}

function showHighlight(message: HighlightMessage, display: Display): void {
	for (const [id, window] of overlays) if (id !== display.id && !window.isDestroyed()) window.webContents.send('yuna:highlight', null);
	const window = overlayFor(display);
	const send = () => {
		window.webContents.send('yuna:highlight', message);
		if (!window.isVisible()) window.showInactive();
	};
	if (window.webContents.isLoading()) window.webContents.once('did-finish-load', send);
	else send();
}

function clearHighlights(): void {
	for (const window of overlays.values()) if (!window.isDestroyed()) window.webContents.send('yuna:highlight', null);
}

function handleHighlight(payload: Record<string, unknown>): void {
	const style = (payload.style as HighlightMessage['style']) || 'focus';
	const label = String(payload.label || '');
	if (payload.screen_rect) {
		// Local OCR: physical screen pixels from yuna-winhost -> Electron's device-independent pixels.
		const r = payload.screen_rect as { x: number; y: number; w: number; h: number };
		const rect = screen.screenToDipRect(null, { x: r.x, y: r.y, width: r.w, height: r.h });
		const display = screen.getDisplayMatching(rect);
		showHighlight({ rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height }, display: display.bounds, label, style }, display);
		return;
	}
	if (payload.screen_box) {
		const box = payload.screen_box as { box_2d: number[] };
		const capturedDisplay = payload.display as { id?: number; bounds?: HighlightMessage['display'] };
		const display = screen.getAllDisplays().find((d) => d.id === capturedDisplay?.id) || screen.getPrimaryDisplay();
		showHighlight({ rect: normalisedBoxToScreen(box.box_2d, display.bounds), display: display.bounds, label, style }, display);
		return;
	}
	const metrics = payload.metrics as PageMetrics;
	const rect = payload.rect as HighlightMessage['rect'];
	if (!metrics || !rect) {
		log(`highlight "${label}" skipped: no ${metrics ? 'rect' : 'page metrics'}`);
		return;
	}
	const display = screen.getDisplayNearestPoint({ x: Math.round(metrics.screen_x + metrics.outer_width / 2), y: Math.round(metrics.screen_y + 40) });
	const mapped = viewportToScreen(rect, metrics, display.scaleFactor);
	const target = screen.getDisplayNearestPoint({ x: Math.round(mapped.rect.x + mapped.rect.width / 2), y: Math.round(mapped.rect.y + mapped.rect.height / 2) });
	const r = mapped.rect;
	log(`highlight ${style} "${label}" screen=${Math.round(r.x)},${Math.round(r.y)} ${Math.round(r.width)}x${Math.round(r.height)} display=${target.id}@${target.scaleFactor}x`);
	showHighlight({ rect: mapped.rect, display: target.bounds, label, style }, target);
}

function rebuildOverlays(): void {
	for (const window of overlays.values()) if (!window.isDestroyed()) window.destroy();
	overlays.clear();
	zoomWindow?.close();
	placeWidget();
	positionCapsule(capsule?.isVisible() ? screen.getDisplayMatching(capsule.getBounds()) : undefined);
}

// ---------------------------------------------------------------- agent

const HOME_EVENTS = new Set(['hello', 'ai_status', 'cloud_consent', 'confirm', 'reminder', 'reading', 'task_updated', 'say', 'busy', 'notice', 'transcript', 'live_state', 'error']);

function onAgentEvent(event: AgentEvent): void {
	const payload = event.payload;
	switch (event.event_type) {
		case 'hello':
		case 'ai_status': {
			if (event.event_type === 'hello') widget?.webContents.send('yuna:today:refresh');
			// status.mode says who carries the voice conversation: Gemini Live only when the owner switched the voice job
			// to Gemini (Hybrid); otherwise local Whisper and Windows voices.
			const ai = (event.event_type === 'hello' ? payload.ai : payload) as { roles?: { voice?: { provider?: string } } } | undefined;
			status.mode = ai?.roles?.voice?.provider === 'gemini' ? 'gemini' : 'local';
			sendStatus();
			break;
		}
		case 'highlight':
			handleHighlight(payload);
			break;
		case 'clear_highlight':
			clearHighlights();
			break;
		case 'notice':
			if (payload.kind === 'target' && targetCaptured) {
				targetCaptured();
				targetCaptured = null;
			}
			if (payload.kind === 'need_screen') void captureScreenFor(String(payload.query || ''));
			break;
		case 'task_updated': {
			const task = payload.task as { status?: string } | null;
			if (task && ['completed', 'cancelled', 'failed'].includes(String(task.status))) setTimeout(clearHighlights, 1200);
			break;
		}
		case 'desktop_request':
			void runDesktopRequest(payload);
			return; // shell-internal: renderers never see Windows requests
		case 'ui':
			handleUiAction(payload);
			return;
		case 'today':
			today = payload;
			for (const window of [widget, homeWindow]) if (window && !window.isDestroyed()) window.webContents.send('yuna:today', payload);
			return;
	}
	if (event.event_type === 'task_updated') lastTask = payload.task ?? null;
	if (event.event_type === 'confirm' || event.event_type === 'cloud_consent') {
		const id = String(payload.confirm_id ?? payload.consent_id ?? '');
		if (payload.state === 'pending') pendingCards.add(id);
		else pendingCards.delete(id);
	}
	if (['task_updated', 'confirm', 'cloud_consent'].includes(event.event_type)) refreshOrb();
	if (event.event_type === 'reminder') showReminder(String(payload.text ?? ''), Boolean(payload.late), payload.kind === 'timer');
	captionByMouse(event.event_type, payload);
	// The capsule decides when to surface (questions, approvals, results); it never takes focus for an update.
	if (capsule && !capsule.isDestroyed()) capsule.webContents.send('yuna:event', event);
	// The home window mirrors the same task, words and progress (never Live audio, which only the capsule plays).
	if (homeWindow && !homeWindow.isDestroyed() && HOME_EVENTS.has(event.event_type)) homeWindow.webContents.send('yuna:event', event);
}

// A reminder: a Windows notification (it stays in Action Center) plus the spoken line the agent sends with it.
function captionByMouse(type: string, payload: Record<string, unknown>): void {
	if (type === 'live_state' && ['turn_complete', 'interrupted'].includes(String(payload.state))) spoken = '';
	const gemini = type === 'transcript' && payload.role === 'yuna';
	if (status.asleep || !settings.captions || !settings.cursorCaptions || !(gemini || (type === 'say' && payload.kind !== 'progress'))) return;
	const text = gemini ? (spoken = `${spoken}${String(payload.text ?? '')}`.slice(-240)) : String(payload.text ?? '');
	if (text.trim()) stage?.say(text.trim(), settings.hideFromCapture);
}

function showReminder(text: string, late: boolean, timer = false): void {
	if (!text || !Notification.isSupported()) return;
	const note = new Notification({ title: timer ? 'Timer' : late ? 'Reminder (from earlier)' : 'Reminder', body: text.slice(0, 250), silent: false, timeoutType: 'never' });
	note.on('click', () => void activate('tray'));
	note.show();
	log(`reminder shown${late ? ' (late)' : ''}`); // never the text itself
}

// Yuna's voice and visibility, asked for by voice ("be quiet", "arise", "go into the shadows"). Speech output, the
// microphone and the task stay separate: none of these cancels a task, and Stop only cuts what is being said.
function handleUiAction(payload: Record<string, unknown>): void {
	switch (payload.action) {
		case 'speech_mute':
		case 'speech_unmute':
			log(`voice ${payload.action === 'speech_mute' ? 'muted' : 'unmuted'} by voice command`);
			updateSettings({ speechMuted: payload.action === 'speech_mute' });
			break;
		case 'stop_speech':
			if (capsule && !capsule.isDestroyed()) capsule.webContents.send('yuna:speech-stop');
			break;
		case 'hide':
			hideYuna(payload.to === 'hidden' ? 'hidden' : 'tiny');
			break;
		case 'show':
			void activate('arise');
			break;
	}
}

async function captureScreenFor(query: string): Promise<void> {
	if (!settings.allowScreen) {
		log('screen look refused: screen access is off in Settings');
		capsule?.webContents.send('yuna:local-notice', { kind: 'error', message: 'Screen access is off. Turn it on in Settings → Permissions to let me look.' });
		return;
	}
	const blocked = await pictureRefusal();
	if (blocked) {
		capsule?.webContents.send('yuna:local-notice', { kind: 'error', message: blocked });
		return;
	}
	// Native apps: capture the display Yuna was opened on. Yuna's own windows are content-protected, so they're absent.
	const display = activeDisplay();
	try {
		const sources = await desktopCapturer.getSources({
			types: ['screen'],
			thumbnailSize: { width: Math.round(display.bounds.width * display.scaleFactor), height: Math.round(display.bounds.height * display.scaleFactor) },
		});
		const source = sources.find((s) => s.display_id === String(display.id)) || sources[0];
		if (!source) return;
		const png = source.thumbnail.toPNG();
		await agent?.post('/v1/screen', png, 'image/png', `?query=${encodeURIComponent(query)}&display=${encodeURIComponent(JSON.stringify({ id: display.id, bounds: display.bounds }))}`);
	} catch (error) {
		capsule?.webContents.send('yuna:local-notice', { kind: 'error', message: "I couldn't look at the screen." });
	}
}

// ---------------------------------------------------------------- Windows actions (agent -> shell -> yuna-winhost)

function ourPids(): number[] {
	return [process.pid, ...app.getAppMetrics().map((metric) => metric.pid)];
}

function plainObject(value: unknown): Record<string, unknown> | null {
	if (value && typeof value === 'object' && !Array.isArray(value)) return value as Record<string, unknown>;
	return value === undefined || value === null ? null : { value };
}

async function runDesktopRequest(payload: Record<string, unknown>): Promise<void> {
	const started = performance.now();
	const request = validateDesktopRequest(payload);
	if (!request.ok) {
		log(`desktop request refused: ${request.error}`);
		agent?.send({ type: 'desktop_result', request_id: request.id, ok: false, error: request.error });
		return;
	}
	const refusal = permissionRefusal(request.cmd, settings, request.args);
	if (refusal) {
		log(`desktop ${request.cmd} refused by settings`);
		agent?.send({ type: 'desktop_result', request_id: request.id, ok: false, error: refusal });
		return;
	}
	let reply: WinHostReply;
	switch (request.cmd) {
		case 'screenshot':
			reply = await saveScreenshot(request.args.target as 'window' | 'region' | undefined, Number(request.args.hwnd ?? 0));
			break;
		case 'screen.capture':
			reply = await captureForVision(Number(request.args.hwnd ?? 0));
			break;
		case 'screen.share':
			reply = await withMedia((windows) => windows.share(request.args.state as 'on' | 'paused' | 'off', String(request.args.label ?? '')));
			break;
		case 'camera':
			reply = await withMedia((windows) => windows.camera(request.args.action as 'open' | 'capture' | 'retake' | 'save' | 'close'));
			break;
		case 'image.save':
			reply = await savePicture(String(request.args.name), String(request.args.data_b64));
			break;
		case 'files.check_upload':
			reply = checkUpload(String(request.args.path));
			break;
		case 'code.save':
			reply = saveCode(String(request.args.name), String(request.args.text));
			break;
		case 'widget':
			showWidget(request.args.show === true);
			reply = { ok: true, result: { shown: !!widget } };
			break;
		case 'cursor':
			stage!.point(request.args as unknown as Target);
			reply = { ok: true, result: { shown: true } };
			break;
		case 'doc.save':
			reply = await saveDocument(request.args as { name: string; format: 'docx' | 'pdf' | 'md'; title: string; text: string });
			break;
		case 'board':
			reply = { ok: true, result: stage!.draw(request.args as unknown as Drawing) };
			break;
		case 'zoom':
			try {
				reply = { ok: true, result: await zoomWindow!.run(request.args as unknown as ZoomRequest) };
			} catch (error) {
				zoomWindow!.close();
				reply = { ok: false, error: error instanceof Error ? error.message : "The zoom didn't open." };
			}
			break;
		case 'permission.grant': {
			const key = String(request.args.key) as 'allowDesktop' | 'allowFiles' | 'allowScreen' | 'allowCamera';
			log(`permission ${key} granted by the owner`);
			reply = { ok: true, result: { key, value: updateSettings({ [key]: true })[key] } };
			break;
		}
		case 'settings.get':
			reply = { ok: true, result: { settings: Object.fromEntries(Object.keys(VOICE_SETTINGS).map((key) => [key, settings[key as keyof Settings]])) } };
			break;
		case 'settings.set': {
			const change = voiceSetting(String(request.args.key), request.args.value);
			if (!change) {
				if (String(request.args.key).startsWith('allow')) {
					openHome('permissions');
					reply = { ok: true, result: { opened: 'permissions' } };
					break;
				}
				reply = { ok: false, error: "That setting can't be changed by voice." };
				break;
			}
			log(`setting ${change.key} changed by voice`);
			reply = { ok: true, result: { key: change.key, value: updateSettings({ [change.key]: change.value })[change.key] } };
			break;
		}
		case 'ui.hide':
			dismiss();
			reply = { ok: true, result: { hidden: true } };
			break;
		case 'ui.show':
			await activate('hotkey');
			reply = { ok: true, result: { shown: !settings.invisible } };
			break;
		case 'vscode.claude':
			reply = { ok: true, result: vscodeStatus() };
			break;
		case 'document.read':
			reply = readDocument(String(request.args.path));
			break;
		case 'browser.open':
			await openManagedBrowser('about:blank');
			reply = { ok: status.browser === 'running', result: { running: status.browser === 'running' }, error: status.browser === 'running' ? undefined : "I couldn't open the Yuna browser." };
			break;
		default: {
			const args = { ...request.args };
			const unenforced = cannotBlock(settings.blockedApps.length, winhost?.version ?? '');
			if (unenforced) {
				reply = { ok: false, error: unenforced };
				break;
			}
			const protectedPath = shellPathRefusal(request.cmd, args);
			if (protectedPath) {
				reply = { ok: false, error: protectedPath };
				break;
			}
			if (request.cmd === 'windows.list' || request.cmd === 'windows.previous') args.exclude_pids = ourPids(); // never "switch" to Yuna
			// She shows where she is acting: these go through Windows' accessibility, so the owner's own mouse stays put.
			const acting = request.cmd === 'ui.act' && ['click', 'set', 'select', 'check', 'uncheck'].includes(String(args.action));
			const spot = acting ? seenControls.get(String(args.ref)) : undefined;
			if (spot) stage?.point(spot);
			reply = winhost?.ready ? await winhost.call(request.cmd, args, request.cmd === 'accounts.save' ? 200_000 : 40_000) : { ok: false, error: "The Windows helper isn't running, so I can't do that right now." };
		}
	}
	if (reply.ok && request.cmd === 'ui.snapshot') {
		if (seenControls.size > 6000) seenControls.clear();
		for (const e of (reply.result?.elements ?? []) as Array<Record<string, unknown>>) {
			if (typeof e.ref === 'string' && Number(e.w) > 0 && Number(e.h) > 0) seenControls.set(e.ref, { x: Math.round(Number(e.x)), y: Math.round(Number(e.y)), w: Math.round(Number(e.w)), h: Math.round(Number(e.h)), label: String(e.name ?? '').slice(0, 40) });
		}
	}
	// Command names and timings only: arguments can hold the user's text.
	log(`desktop ${request.cmd} ${reply.ok ? 'ok' : 'refused'} ${Math.round(performance.now() - started)} ms`);
	agent?.send({ type: 'desktop_result', request_id: request.id, ok: reply.ok, result: plainObject(withoutContent(request.cmd, reply.result, settings.allowScreen)), error: reply.error ?? null });
}

function vscodeStatus(): { vscode: boolean; claude: string | null } {
	const vscode = vscodeCandidates(process.env).some((path) => existsSync(path));
	let folders: string[] = [];
	try {
		folders = readdirSync(join(app.getPath('home'), '.vscode', 'extensions'));
	} catch {
		folders = [];
	}
	return { vscode, claude: vscode ? claudeExtensionVersion(folders) : null };
}

// File changes are checked here too (paths.ts), on the path as given and, where it exists, on where it really leads.
function shellPathRefusal(cmd: string, args: Record<string, unknown>): string | null {
	const env = pathEnv(app.getPath('home'), app.getPath('userData'));
	for (const path of pathsToCheck(cmd, args)) {
		const reason = protectedReason(path, env);
		if (reason) return `That's protected: ${reason}.`;
		try {
			const real = realpathSync.native(path);
			const through = protectedReason(real, env);
			if (through) return `That's protected: ${through}.`;
		} catch {
			// doesn't exist yet (a new folder): its parent is checked by winhost
		}
	}
	return null;
}

// A book or document to read aloud: only reading-format files outside protected folders (paths.ts), checked here.
function readDocument(path: string): WinHostReply {
	try {
		const asked = resolve(path);
		const real = realpathSync.native(asked); // a link or junction is judged by where it really points
		const info = statSync(real);
		if (!info.isFile()) return { ok: false, error: "That isn't a file." };
		const env = pathEnv(app.getPath('home'), app.getPath('userData'));
		const refusal = checkDocumentPath(asked, info.size, env) ?? checkDocumentPath(real, info.size, env);
		if (refusal) return { ok: false, error: refusal };
		return { ok: true, result: { name: basename(asked), size: info.size, data_b64: readFileSync(real).toString('base64') } };
	} catch {
		return { ok: false, error: "I couldn't open that file." };
	}
}

async function withMedia(run: (windows: MediaWindows) => Promise<WinHostReply>): Promise<WinHostReply> {
	if (!media) return { ok: false, error: "That isn't available right now." };
	try {
		return await run(media);
	} catch {
		return { ok: false, error: "I couldn't open that window." };
	}
}

// Yuna's own windows are content-protected, so they are not in these pictures. A window that can't be captured (or no
// window asked for) means the display Yuna was opened on.
/** Why a picture can't be taken: it would show an app the owner blocked (or that can't be ruled out). hwnd 0: the whole screen. */
async function pictureRefusal(hwnd = 0): Promise<string | null> {
	if (!settings.blockedApps.length) return null;
	const unenforced = cannotBlock(settings.blockedApps.length, winhost?.version ?? '');
	if (unenforced || !winhost) return unenforced;
	const answer = await winhost.call('blocked.picture', { hwnd }, 5000);
	return answer.ok ? null : answer.error || "I couldn't check for the apps you blocked.";
}

class Refused extends Error {}

async function capturePicture(hwnd: number): Promise<Electron.NativeImage | null> {
	const display = activeDisplay();
	const thumbnailSize = { width: Math.round(display.bounds.width * display.scaleFactor), height: Math.round(display.bounds.height * display.scaleFactor) };
	const refuse = async (target: number) => {
		const reason = await pictureRefusal(target);
		if (reason) throw new Refused(reason);
	};
	if (hwnd) {
		await refuse(hwnd);
		const window = sourceForWindow(await desktopCapturer.getSources({ types: ['window'], thumbnailSize }), hwnd);
		if (window && !window.thumbnail.isEmpty()) return window.thumbnail;
	}
	await refuse(0);
	const sources = await desktopCapturer.getSources({ types: ['screen'], thumbnailSize });
	return (sources.find((s) => s.display_id === String(display.id)) || sources[0])?.thumbnail ?? null;
}

/** Writes a PNG to Pictures\Screenshots and shows it, so the owner sees what was kept. */
async function keepPicture(kind: string, png: Buffer): Promise<WinHostReply> {
	const folder = join(app.getPath('pictures'), 'Screenshots');
	mkdirSync(folder, { recursive: true });
	const file = join(folder, pictureName(kind, new Date()));
	writeFileSync(file, png);
	await media?.preview(png, file).catch(() => log('picture preview could not be shown'));
	return { ok: true, result: { path: file } };
}

async function saveScreenshot(target: 'window' | 'region' | undefined, hwnd: number): Promise<WinHostReply> {
	try {
		const image = await capturePicture(target === 'window' ? hwnd : 0);
		if (!image) return { ok: false, error: "I couldn't capture the screen." };
		return await keepPicture(target === 'window' ? 'window' : 'screen', image.toPNG());
	} catch (error) {
		return { ok: false, error: error instanceof Refused ? error.message : "I couldn't capture the screen." };
	}
}

// A look for the vision model the owner chose: downscaled, handed to the agent, never written to disk.
async function captureForVision(hwnd: number): Promise<WinHostReply> {
	try {
		const image = await capturePicture(hwnd);
		if (!image) return { ok: false, error: "I couldn't look at the screen." };
		const { width, height } = image.getSize();
		return { ok: true, result: { data_b64: image.resize(fitWithin(width, height)).toPNG().toString('base64') } };
	} catch (error) {
		return { ok: false, error: error instanceof Refused ? error.message : "I couldn't look at the screen." };
	}
}

async function savePicture(kind: string, base64: string): Promise<WinHostReply> {
	const png = decodePng(base64);
	if (!png) return { ok: false, error: "That isn't a picture." };
	try {
		return await keepPicture(kind, png);
	} catch {
		return { ok: false, error: "I couldn't save the picture." };
	}
}

// Code Yuna wrote: always a new file in one folder, never over an existing one, and never run.
function saveCode(name: string, text: string): WinHostReply {
	try {
		const folder = join(app.getPath('documents'), 'Yuna Code');
		mkdirSync(folder, { recursive: true });
		const dot = name.lastIndexOf('.');
		for (let n = 1; n < 1000; n++) {
			const file = n === 1 ? name : `${name.slice(0, dot)}-${n}${name.slice(dot)}`;
			try {
				writeFileSync(join(folder, file), text, { flag: 'wx' });
				return { ok: true, result: { name: file, path: join(folder, file) } };
			} catch (error) {
				if ((error as NodeJS.ErrnoException).code !== 'EEXIST') throw error;
			}
		}
	} catch {
		/* said below */
	}
	return { ok: false, error: "I couldn't save that in Documents." };
}

async function saveDocument(made: { name: string; format: 'docx' | 'pdf' | 'md'; title: string; text: string }): Promise<WinHostReply> {
	let printer: BrowserWindow | null = null;
	try {
		let data: Buffer | string;
		if (made.format === 'pdf') {
			printer = new BrowserWindow({ show: false, webPreferences: { javascript: false, sandbox: true } });
			await printer.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html(made.title, made.text))}`);
			data = await printer.webContents.printToPDF({ pageSize: 'A4' });
		} else data = made.format === 'docx' ? docx(made.title, made.text) : `# ${made.title}\n\n${made.text}\n`;
		const folder = join(app.getPath('documents'), 'Yuna');
		mkdirSync(folder, { recursive: true });
		for (let n = 1; n < 1000; n++) {
			const file = `${made.name}${n === 1 ? '' : `-${n}`}.${made.format}`;
			try {
				writeFileSync(join(folder, file), data, { flag: 'wx' });
				return { ok: true, result: { name: file, path: join(folder, file) } };
			} catch (error) {
				if ((error as NodeJS.ErrnoException).code !== 'EEXIST') throw error;
			}
		}
	} catch {
		/* said below */
	} finally {
		printer?.destroy();
	}
	return { ok: false, error: "I couldn't save that document." };
}

// Before a file is attached to a website: it exists, it's the owner's own, and it isn't a key or password store.
function checkUpload(path: string): WinHostReply {
	try {
		const asked = resolve(path);
		const real = realpathSync.native(asked);
		const info = statSync(real);
		if (!info.isFile()) return { ok: false, error: "That isn't a file." };
		const env = pathEnv(app.getPath('home'), app.getPath('userData'));
		const refusal = checkUploadPath(asked, info.size, env) ?? checkUploadPath(real, info.size, env);
		if (refusal) return { ok: false, error: refusal };
		return { ok: true, result: { name: basename(real), size: info.size } };
	} catch {
		return { ok: false, error: "I couldn't find that file." };
	}
}

function sayHelloToAgent(): void {
	if (!winhost?.ready || agent?.state !== 'connected') return;
	agent.send({ type: 'desktop_hello', text: winhost.version, result: { commands: Object.keys(DESKTOP_COMMANDS) } });
	if (lastWindows) sendWindows(lastWindows);
}

// Live window list for the agent's awareness of the desktop. Yuna's own windows are left out; nothing is logged.
let lastWindows: Record<string, unknown> | null = null;
function sendWindows(state: Record<string, unknown>): void {
	lastWindows = state;
	if (agent?.state !== 'connected' || !settings.allowDesktop) return;
	const own = new Set(ourPids());
	const windows = (Array.isArray(state.windows) ? state.windows : []).filter((w: { pid?: number }) => !own.has(Number(w.pid)));
	agent.send({ type: 'desktop_windows', result: { windows, foreground: state.foreground ?? 0 } });
}

function startWinHost(): void {
	const executable = findWinHost(app.getAppPath(), process.resourcesPath);
	if (!executable) {
		status.windows = 'unavailable';
		log('winhost not found: Windows actions are unavailable (build apps/desktop/native/winhost)');
		sendStatus();
		return;
	}
	winhost = new WinHost(executable, () => settings.blockedApps);
	winhost.on('log', (message: string) => log(message));
	winhost.on('ready', (version: string) => {
		log(`winhost ${version} ready`);
		if (winhostOutdated(version)) log('winhost is older than this app: rebuild it (npm run build:winhost). Newer Windows actions will fail.');
		status.windows = 'ready';
		sendStatus();
		sayHelloToAgent();
	});
	winhost.on('event', (message: Record<string, unknown>) => {
		if (message.event === 'windows') sendWindows(message);
	});
	winhost.on('down', () => {
		status.windows = 'starting';
		sendStatus();
	});
	winhost.start();
}

function connectAgent(): void {
	const env = readEnvFile();
	const token = env.YUNA_LOCAL_TOKEN || process.env.YUNA_LOCAL_TOKEN || '';
	if (!token) {
		status.connection = 'unauthorized';
		status.agentDetail = 'No local token found in Yuna’s settings file (%APPDATA%\\Yuna\\.env). Restart Yuna to create it.';
		sendStatus();
		return;
	}
	agent = new AgentConnection(token);
	agent.on('state', (state, detail) => {
		if (state !== status.connection) log(`agent ${state}${detail ? ` (${detail})` : ''}`);
		if (state !== 'connected') media?.close('share'); // no agent, nothing is watching: the indicator goes too
		status.connection = state;
		status.agentDetail = detail;
		sendStatus();
		if (state === 'connected') sayHelloToAgent(); // every (re)connection: the agent forgets the shell when it drops
	});
	agent.on('event', onAgentEvent);
	agent.on('rejected', (kind: string, issues: string) => log(`agent event ${kind} rejected by contract: ${issues}`));
	agent.start();
}

// ---------------------------------------------------------------- managed browser

async function browserRunning(): Promise<boolean> {
	try {
		const response = await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`, { signal: AbortSignal.timeout(800) });
		return response.ok;
	} catch {
		return false;
	}
}

function browserExecutable(): string | undefined {
	const candidates = [
		join(process.env.ProgramFiles || '', 'Google/Chrome/Application/chrome.exe'),
		join(process.env['ProgramFiles(x86)'] || '', 'Google/Chrome/Application/chrome.exe'),
		join(process.env.LOCALAPPDATA || '', 'Google/Chrome/Application/chrome.exe'),
		join(process.env['ProgramFiles(x86)'] || '', 'Microsoft/Edge/Application/msedge.exe'),
	];
	return candidates.find((file) => existsSync(file));
}

// A clearly separate profile: Yuna never copies or attaches to your personal browser profile.
const browserProfile = () => join(app.getPath('appData'), 'Yuna', 'Yuna Managed Browser');

/**
 * Starts the managed browser: DevTools on loopback only, its own profile. In the background (at startup) it opens no
 * window until Yuna or the owner opens a page. Returns whether it came up.
 */
async function launchBrowser(url: string, background: boolean): Promise<'started' | 'missing' | 'failed'> {
	const executable = browserExecutable();
	if (!executable) return 'missing';
	const profile = browserProfile();
	mkdirSync(profile, { recursive: true });
	const child = spawn(
		executable,
		// --disable-backgrounding-occluded-windows: covered (not minimised) windows keep rendering, so clicks still land.
		[`--remote-debugging-port=${CDP_PORT}`, '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--disable-backgrounding-occluded-windows', ...(background ? ['--no-startup-window'] : [url])],
		{ detached: true, stdio: 'ignore' },
	);
	child.unref();
	for (let i = 0; i < 40 && !(await browserRunning()); i++) await new Promise((r) => setTimeout(r, 250));
	const running = await browserRunning();
	status.browser = running ? 'running' : 'stopped';
	sendStatus();
	return running ? 'started' : 'failed';
}

/** Closes the managed browser gracefully over its loopback DevTools socket (Chrome saves its session as usual). */
async function closeBrowser(): Promise<void> {
	const version = (await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`, { signal: AbortSignal.timeout(1500) })).json()) as { webSocketDebuggerUrl?: string };
	const url = version.webSocketDebuggerUrl || '';
	if (!/^ws:\/\/127\.0\.0\.1:\d+\/devtools\/browser\//.test(url)) throw new Error('unexpected DevTools address');
	await new Promise<void>((done) => {
		const socket = new WebSocket(url);
		const timer = setTimeout(() => (socket.terminate(), done()), 5000);
		socket.on('open', () => socket.send(JSON.stringify({ id: 1, method: 'Browser.close' })));
		socket.on('close', () => (clearTimeout(timer), done()));
		socket.on('error', () => (clearTimeout(timer), done()));
	});
	status.browser = 'stopped';
	sendStatus();
}

/** Makes sure the managed browser runs (for Yuna's own tasks); opens no extra window when it already does. */
async function openManagedBrowser(url = 'about:blank'): Promise<void> {
	if (await browserRunning()) {
		status.browser = 'running';
		sendStatus();
		return;
	}
	if ((await launchBrowser(url, false)) === 'missing') capsule?.webContents.send('yuna:local-notice', { kind: 'error', message: 'I need Chrome or Edge installed to open the Yuna browser.' });
}

/** The owner asked to see the browser (tray, home): a window, also when it runs in the background. */
async function showManagedBrowser(): Promise<void> {
	const executable = browserExecutable();
	if (!(await browserRunning()) || !executable) return openManagedBrowser('about:blank');
	// Same profile: Chrome hands this to the running instance, which opens a window.
	spawn(executable, [`--user-data-dir=${browserProfile()}`, 'about:blank'], { detached: true, stdio: 'ignore' }).unref();
}

// ---------------------------------------------------------------- hotkey, tray, home window

function registerHotkey(): void {
	globalShortcut.unregisterAll();
	// Stop everything from any app: what she is saying, doing, magnifying and drawing.
	try {
		globalShortcut.register('Control+Alt+X', () => cancelEverything('keyboard'));
	} catch {
		log('Ctrl+Alt+X is taken by another app');
	}
	const wanted = [settings.hotkey, ...FALLBACK_HOTKEYS.filter((h) => h !== settings.hotkey)];
	for (const accelerator of wanted) {
		let ok = false;
		try {
			ok = globalShortcut.register(accelerator, () => void onHotkey());
		} catch {
			ok = false;
		}
		if (ok) {
			status.hotkey = {
				accelerator,
				registered: true,
				detail: accelerator === settings.hotkey ? '' : `${settings.hotkey} is taken by another app, so Yuna uses ${accelerator}.`,
			};
			log(`shortcut ${accelerator} registered${accelerator === settings.hotkey ? '' : ` (fallback; ${settings.hotkey} was taken)`}`);
			sendStatus();
			return;
		}
	}
	log('shortcut: none could be registered');
	status.hotkey = { accelerator: '', registered: false, detail: 'No shortcut could be registered. Use the tray icon, or pick another shortcut in Settings.' };
	sendStatus();
}

function trayIcon() {
	return nativeImage.createFromPath(join(RENDERER, 'yuna-mark-32.png')).resize({ width: 16, height: 16 });
}

function updateTray(): void {
	if (!tray) return;
	const mic = status.micMuted ? ' · microphone muted' : settings.ambientWake ? ' · listening for “Hey Yuna”' : '';
	tray.setToolTip(`Yuna — ${status.connection === 'connected' ? (status.mode === 'gemini' ? 'Gemini' : 'local mode') : status.connection}${mic}`);
	tray.setContextMenu(
		Menu.buildFromTemplate([
			{ label: 'Open Yuna', click: () => openHome() },
			{ label: `Talk to Yuna${status.hotkey.accelerator ? `  (${status.hotkey.accelerator.replace('Control', 'Ctrl')})` : ''}`, click: () => void activate('tray') },
			{ label: 'Hide Yuna', enabled: !!capsule?.isVisible(), click: () => dismiss() },
			{ label: 'Cancel what Yuna is doing', click: () => cancelEverything('tray') },
			{
				label: 'Mute Yuna’s voice',
				type: 'checkbox',
				checked: settings.speechMuted,
				click: (item) => updateSettings({ speechMuted: item.checked }),
			},
			{ type: 'separator' },
			{
				label: 'Mute microphone',
				type: 'checkbox',
				checked: status.micMuted,
				click: (item) => setMicMuted(item.checked),
			},
			{
				label: 'Listen for “Hey Yuna”',
				type: 'checkbox',
				checked: settings.ambientWake,
				enabled: !status.micMuted,
				click: (item) => updateSettings({ ambientWake: item.checked }),
			},
			{
				label: 'Voice only (no capsule)',
				type: 'checkbox',
				checked: settings.invisible,
				click: (item) => updateSettings({ invisible: item.checked }),
			},
			{ label: 'Today widget', type: 'checkbox', checked: settings.widgetShown, click: (item) => showWidget(item.checked) },
			{ type: 'separator' },
			{ label: 'Open the Yuna browser', click: () => void showManagedBrowser() },
			{ label: 'Settings…', click: () => openHome('general') },
			{ label: 'Activity…', click: () => openHome('activity') },
			{ type: 'separator' },
			{ label: 'Quit Yuna', click: () => app.quit() },
		]),
	);
}

function setMicMuted(muted: boolean, from = 'the tray'): void {
	status.micMuted = muted;
	log(`microphone ${muted ? 'muted' : 'unmuted'} from ${from}`);
	sendStatus(); // the capsule closes the microphone at once (the Windows mic indicator goes off)
}

function cancelEverything(from: string): void {
	zoomWindow?.close();
	stage?.close();
	log(`cancel from the ${from}`);
	agent?.send({ type: 'control', control: 'stop' });
	if (capsule && !capsule.isDestroyed()) capsule.webContents.send('yuna:cancel');
}

// ---------------------------------------------------------------- home window

const HOME_THEME = {
	dark: { background: '#080808', overlay: { color: '#080808', symbolColor: '#F5F3EE', height: 52 } },
	light: { background: '#F5F3EE', overlay: { color: '#F5F3EE', symbolColor: '#141414', height: 52 } },
};
const homeTheme = () => HOME_THEME[nativeTheme.shouldUseDarkColors ? 'dark' : 'light'];

/** Opens (or focuses) Yuna's home. `section` is a settings tab ('general', 'voice', …) or a page section ('overview', 'activity'). */
function openHome(section?: string): void {
	if (homeWindow && !homeWindow.isDestroyed()) {
		if (section) homeWindow.webContents.send('yuna:settings-tab', section);
		if (homeWindow.isMinimized()) homeWindow.restore();
		homeWindow.show();
		homeWindow.focus();
		return;
	}
	const area = screen.getPrimaryDisplay().workArea;
	homeWindow = new BrowserWindow({
		width: Math.min(1360, area.width - 80),
		height: Math.min(880, area.height - 60),
		minWidth: 820,
		minHeight: 580,
		show: false,
		title: 'Yuna',
		icon: join(RENDERER, 'yuna-mark-256.png'),
		backgroundColor: homeTheme().background,
		titleBarStyle: 'hidden',
		titleBarOverlay: homeTheme().overlay, // native Windows caption buttons over Yuna's own navigation bar
		autoHideMenuBar: true,
		webPreferences: { ...secureWebPreferences, backgroundThrottling: true }, // animations sleep while minimised
	});
	homeWindow.loadFile(join(RENDERER, 'home.html'), { hash: section ?? '' });
	homeWindow.once('ready-to-show', () => homeWindow?.show());
	for (const name of ['show', 'hide', 'minimize', 'restore'] as const) homeWindow.on(name as 'show', syncMirror);
	homeWindow.on('closed', () => {
		homeWindow = null; // closing the window never stops Yuna: she stays in the tray
		syncMirror();
	});
}

// The capsule streams its live waveform levels only while the home window is open and visible.
let mirroring = false;
function syncMirror(): void {
	const want = !!homeWindow && !homeWindow.isDestroyed() && homeWindow.isVisible() && !homeWindow.isMinimized();
	if (want === mirroring) return;
	mirroring = want;
	if (capsule && !capsule.isDestroyed()) capsule.webContents.send('yuna:mirror', want);
}

function applyLoginItem(): void {
	try {
		// Development builds start Electron with this folder; packaged builds start Yuna.exe. Both start quietly in the tray.
		const args = app.isPackaged ? ['--hidden'] : [app.getAppPath(), '--hidden'];
		app.setLoginItemSettings({ openAtLogin: settings.launchAtLogin, path: process.execPath, args });
		log(`launch at login ${settings.launchAtLogin ? 'on' : 'off'}`);
	} catch (error) {
		log(`launch at login could not be changed: ${String(error).slice(0, 80)}`);
	}
}

function loginItemEnabled(): boolean {
	const args = app.isPackaged ? ['--hidden'] : [app.getAppPath(), '--hidden'];
	try {
		return app.getLoginItemSettings({ path: process.execPath, args }).openAtLogin;
	} catch {
		return false;
	}
}

const SECRET = /(AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{16,}|(?:token|key|secret|password)=\S+)/gi;
function logTail(lines = 120): string[] {
	try {
		const text = readFileSync(logFile(), 'utf8');
		// The log never holds words, audio or keys by design; redact anything key-shaped anyway.
		return text.trimEnd().split(/\r?\n/).slice(-lines).map((line) => line.replace(SECRET, '[redacted]'));
	} catch {
		return [];
	}
}

function updateSettings(patch: Partial<Settings>): Settings {
	const hotkeyChanged = patch.hotkey !== undefined && patch.hotkey !== settings.hotkey;
	settings = { ...settings, ...patch };
	if (hotkeyChanged) registerHotkey();
	if (patch.edge && patch.capsuleX === undefined) settings = { ...settings, capsuleX: null, capsuleY: null, capsuleAlign: 'center' }; // an edge chosen by name replaces a dragged spot
	if (patch.edge || patch.capsuleSize || patch.capsuleX !== undefined) {
		capsule?.webContents.setZoomFactor(capsuleZoom());
		positionCapsule();
	}
	if (patch.widgetShown !== undefined) syncWidget();
	if (widget && !widget.isDestroyed()) {
		if (patch.widgetOnTop !== undefined) widget.setAlwaysOnTop(settings.widgetOnTop);
		if (patch.hideFromCapture !== undefined) widget.setContentProtection(settings.hideFromCapture);
	}
	if (patch.launchAtLogin !== undefined) applyLoginItem();
	if (patch.theme) {
		nativeTheme.themeSource = settings.theme;
		if (homeWindow && !homeWindow.isDestroyed()) {
			homeWindow.setTitleBarOverlay(homeTheme().overlay);
			homeWindow.setBackgroundColor(homeTheme().background);
		}
	}
	if (patch.invisible === true && capsule?.isVisible()) capsule.hide();
	if (patch.hideFromCapture !== undefined) {
		settings.hideFromCapture = patch.hideFromCapture !== false; // anything but an explicit false keeps protection on
		for (const window of [capsule, ...overlays.values()]) if (window && !window.isDestroyed()) window.setContentProtection(settings.hideFromCapture);
		log(`screen-capture protection ${settings.hideFromCapture ? 'on' : 'off'}`);
		media?.protect(settings.hideFromCapture);
	}
	if (patch.allowCamera === false) media?.close('camera'); // switching it off ends it at once
	if (patch.allowScreen === false) {
		media?.close('share');
		zoomWindow?.close();
	}
	if (patch.blockedApps && winhost?.ready) {
		lastWindows = null; // its titles may be from before
		void winhost.call('windows.list').then((now) => now.ok && now.result && sendWindows(now.result));
	}
	if (patch.hideFromCapture !== undefined && orb && !orb.isDestroyed()) orb.setContentProtection(settings.hideFromCapture);
	saveSettings();
	broadcast('yuna:settings', settings);
	updateTray();
	refreshOrb();
	return settings;
}

// ---------------------------------------------------------------- IPC (validated)

function fromOurWindow(sender: Electron.WebContents): boolean {
	return [capsule, homeWindow, ...overlays.values(), previewWindow].some((w) => w && !w.isDestroyed() && w.webContents.id === sender.id);
}

// The widget is not one of the above: it can read the day and tick things off, and nothing else.
function fromWidget(sender: Electron.WebContents): boolean {
	return !!widget && !widget.isDestroyed() && widget.webContents.id === sender.id;
}

function fromHome(sender: Electron.WebContents): boolean {
	return !!homeWindow && !homeWindow.isDestroyed() && homeWindow.webContents.id === sender.id;
}

function registerIpc(): void {
	ipcMain.handle('yuna:command', (event, raw) => {
		if (!fromOurWindow(event.sender)) return false;
		const parsed = RendererCommand.safeParse(raw);
		if (!parsed.success) return false;
		const command = parsed.data;
		// Decisions are logged with where they came from (never the words or values themselves).
		const where = fromHome(event.sender) ? 'the home window' : 'the capsule';
		if (command.type === 'approval') log(`approval ${command.approve ? 'granted' : 'denied'} from ${where} (${command.input_mode})`);
		if (command.type === 'control' && ['stop', 'pause', 'continue'].includes(command.control)) log(`${command.control} from ${where}`);
		return agent?.send(command) ?? false;
	});
	ipcMain.handle('yuna:voice', async (event, kind: unknown, wav: unknown, meta: unknown) => {
		if (!fromOurWindow(event.sender) || !(wav instanceof ArrayBuffer || wav instanceof Uint8Array) || (wav as ArrayBuffer).byteLength > 8_000_000) return null;
		if (status.micMuted) return { error: 'The microphone is muted.' };
		const body = Buffer.from(wav as ArrayBuffer);
		try {
			if (kind === 'wake' || kind === 'wake-test') {
				const test = kind === 'wake-test'; // calibration: report only, never activate or run a command
				// defer: a command said with the wake phrase ("Hey Yuna, open Spotify") is handed to the capsule, which
				// sends it to the voice session it opens (Gemini Live) or to the agent: it runs exactly once.
				const result = (await agent?.post('/v1/voice/wake', body, 'audio/wav', `?allow_bare=${settings.allowBareYuna || status.asleep}&test=${test}&defer=true`)) as { wake?: boolean; command?: string } | undefined;
				if (result?.wake && !test) await activate('wake', { command: (result.command || '').trim() });
				return result ?? null;
			}
			if (kind === 'ptt') log(`push-to-talk audio ${Math.round(body.byteLength / 1024)} KB`);
			if (kind === 'ptt') return (await agent?.post('/v1/voice/ptt', body, 'audio/wav', `?verbatim=${settings.verbatimDictation}`)) ?? null;
			return (await agent?.post('/v1/voice/utterance', body, 'audio/wav', `?overlap=${echoOverlap(meta).toFixed(2)}`)) ?? null;
		} catch {
			return { error: 'Local speech recognition is not reachable.' };
		}
	});
	// Yuna's own offline voice: one sentence in, a WAV out. null means "use the Windows voice instead" (still loading, or not installed).
	ipcMain.handle('yuna:speak', async (event, text: unknown, voice: unknown, speed: unknown) => {
		if (!fromOurWindow(event.sender) || typeof text !== 'string' || !text.trim() || text.length > 600) return null;
		try {
			return await agent?.bytes('/v1/voice/speak', { text, voice: typeof voice === 'string' ? voice.slice(0, 40) : '', speed: typeof speed === 'number' ? speed : 1 });
		} catch {
			return null;
		}
	});
	ipcMain.handle('yuna:voice:local', async (event, warm: unknown) => {
		if (!fromOurWindow(event.sender)) return null;
		try {
			return await agent?.request(warm === true ? '/v1/voice/local?warm=true' : '/v1/voice/local');
		} catch {
			return null;
		}
	});
	ipcMain.handle('yuna:settings:get', () => settings);
	ipcMain.handle('yuna:settings:set', (event, patch: unknown) => {
		if (!fromOurWindow(event.sender) || typeof patch !== 'object' || patch === null) return settings;
		const allowed = Object.fromEntries(Object.entries(patch).filter(([key]) => key in defaultSettings && (!(key.startsWith('allow') || key === 'blockedApps') || fromHome(event.sender)))); // permissions change only in the home window
		return updateSettings(validSettings(allowed));
	});
	ipcMain.handle('yuna:status', () => status);
	ipcMain.on('yuna:capsule:interactive', (event, interactive: unknown) => {
		if (capsule && event.sender.id === capsule.webContents.id) capsule.setIgnoreMouseEvents(!interactive, { forward: true });
	});
	ipcMain.on('yuna:capsule:drag', (event, phase: unknown, bar: unknown) => {
		if (capsule && event.sender.id === capsule.webContents.id) dragCapsule(phase, bar);
	});
	ipcMain.on('yuna:capsule:hide', (event) => {
		if (capsule && event.sender.id === capsule.webContents.id) capsule.hide();
	});
	ipcMain.on('yuna:capsule:sleep', (event) => {
		if (capsule && event.sender.id === capsule.webContents.id) setAsleep(true);
	});
	ipcMain.on('yuna:capsule:show', (event) => {
		if (capsule && event.sender.id === capsule.webContents.id && !capsule.isVisible() && !settings.invisible) {
			positionCapsule();
			capsule.showInactive(); // never steals focus
		}
	});
	ipcMain.on('yuna:overlay:idle', (event) => {
		for (const window of overlays.values()) if (!window.isDestroyed() && window.webContents.id === event.sender.id) window.hide();
	});
	ipcMain.on('yuna:capsule:focus', (event) => {
		if (capsule && event.sender.id === capsule.webContents.id) capsule.focus();
	});
	ipcMain.on('yuna:open-settings', (_event, tab: unknown) => openHome(typeof tab === 'string' ? tab : 'general'));
	// Shared live state: the capsule reports, the home window listens.
	ipcMain.on('yuna:assistant-state', (event, state: unknown) => {
		if (!capsule || event.sender.id !== capsule.webContents.id || !state || typeof state !== 'object') return;
		const s = state as Partial<AssistantState>;
		assistant = {
			interaction: (['idle', 'listening', 'hearing', 'transcribing', 'speaking'] as const).find((i) => i === s.interaction) ?? 'idle',
			micOn: !!s.micOn,
			busyLabel: typeof s.busyLabel === 'string' ? s.busyLabel.slice(0, 120) : null,
			caption: String(s.caption ?? '').slice(0, 600),
			transcript: String(s.transcript ?? '').slice(0, 600),
			reply: String(s.reply ?? '').slice(0, 1200),
			shown: !!s.shown,
		};
		if (homeWindow && !homeWindow.isDestroyed()) homeWindow.webContents.send('yuna:assistant', assistant);
		refreshOrb();
	});
	ipcMain.on('yuna:levels', (event, levels: unknown) => {
		if (!capsule || event.sender.id !== capsule.webContents.id || !Array.isArray(levels) || !mirroring) return;
		homeWindow?.webContents.send('yuna:levels', levels.slice(0, 32).map((v) => Math.max(0, Math.min(1, Number(v) || 0))));
	});
	ipcMain.handle('yuna:assistant:get', (event) => (fromOurWindow(event.sender) ? { state: assistant, task: lastTask } : null));
	// Home window controls. Hiding is never cancelling; Stop, Mute and Quit are separate on purpose.
	ipcMain.on('yuna:talk', (event) => {
		if (fromHome(event.sender)) void activate('home');
	});
	ipcMain.on('yuna:hide-assistant', (event) => {
		if (fromHome(event.sender)) dismiss();
	});
	ipcMain.on('yuna:cancel-all', (event) => {
		if (fromHome(event.sender)) cancelEverything('home window');
	});
	ipcMain.on('yuna:mute', (event, muted: unknown) => {
		if (fromHome(event.sender) && typeof muted === 'boolean') setMicMuted(muted, 'the home window');
	});
	ipcMain.on('yuna:quit', (event) => {
		if (fromHome(event.sender)) app.quit();
	});
	ipcMain.handle('yuna:apps', async (event) => {
		if (!fromHome(event.sender) || !winhost?.ready) return [];
		return (await winhost.call('apps.programs', { exclude_pids: ourPids() })).result?.apps ?? [];
	});
	ipcMain.handle('yuna:log-tail', (event) => (fromHome(event.sender) ? logTail() : []));
	ipcMain.handle('yuna:app-info', (event): AppInfo | null =>
		fromOurWindow(event.sender)
			? {
					version: app.getVersion(),
					electron: process.versions.electron,
					chrome: process.versions.chrome,
					node: process.versions.node,
					packaged: app.isPackaged,
					loginItem: loginItemEnabled(),
					logFile: logFile(),
					settingsFile: settingsFile(),
				}
			: null,
	);
	ipcMain.on('yuna:open-browser', () => void showManagedBrowser());
	ipcMain.on('yuna:diag', (event, message: unknown) => {
		if (capsule && event.sender.id === capsule.webContents.id && typeof message === 'string') log(`capsule: ${message.replace(/[^\w .:=()/-]/g, '').slice(0, 120)}`);
	});
	ipcMain.handle('yuna:agent', async (event, method: unknown, path: unknown, body: unknown) => {
		if (typeof method !== 'string' || typeof path !== 'string') return { error: 'refused' };
		const origin = fromHome(event.sender) ? 'home' : fromOurWindow(event.sender) ? 'window' : fromWidget(event.sender) ? 'widget' : 'other';
		if (!agentRouteAllowed(method, path, origin)) return { error: 'refused' };
		try {
			return await agent?.request(path, method, body);
		} catch (error) {
			return { error: String(error) };
		}
	});
}

// ---------------------------------------------------------------- startup: Docker, Yuna's services, Ollama, model

const MODEL_NAME = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,120}$/;
let supervisor: Supervisor | null = null;

/** Runs a program with no window and hands over each output line as it arrives. Never through a shell. */
function runStreaming(cmd: string, args: string[], onLine: (line: string) => void, timeoutMs = 60_000): Promise<RunResult> {
	return new Promise((done) => {
		let stderr = '';
		const child = spawn(cmd, args, { windowsHide: true, shell: false });
		const timer = setTimeout(() => child.kill(), timeoutMs);
		const lines = (keep: boolean) => {
			let rest = '';
			return (data: Buffer) => {
				const text = rest + data.toString('utf8');
				const parts = text.split(/\r?\n/);
				rest = parts.pop() ?? '';
				for (const line of parts) {
					onLine(line);
					if (keep) stderr = (stderr + line + '\n').slice(-4000);
				}
			};
		};
		child.stdout?.on('data', lines(false));
		child.stderr?.on('data', lines(true));
		child.on('error', (error) => {
			clearTimeout(timer);
			done({ code: -1, stdout: '', stderr: String(error) });
		});
		child.on('close', (code) => {
			clearTimeout(timer);
			done({ code: code ?? -1, stdout: '', stderr });
		});
	});
}

/** Runs a program with no window and collects its output. Never through a shell. */
function runHidden(cmd: string, args: string[], timeoutMs = 60_000): Promise<RunResult> {
	return new Promise((done) => {
		let stdout = '';
		let stderr = '';
		const child = spawn(cmd, args, { windowsHide: true, shell: false });
		const timer = setTimeout(() => child.kill(), timeoutMs);
		child.stdout?.on('data', (data) => (stdout += data));
		child.stderr?.on('data', (data) => (stderr += data));
		child.on('error', (error) => {
			clearTimeout(timer);
			done({ code: -1, stdout, stderr: String(error) });
		});
		child.on('close', (code) => {
			clearTimeout(timer);
			done({ code: code ?? -1, stdout, stderr });
		});
	});
}

const supervisorDeps: SupervisorDeps = {
	env: process.env,
	exists: existsSync,
	run: runHidden,
	runStreaming,
	browserUp: browserRunning,
	startBrowser: () => launchBrowser('about:blank', true),
	closeBrowser,
	spawn: (cmd, args, env) => {
		const child = spawn(cmd, args, { windowsHide: true, shell: false, stdio: 'ignore', env: { ...process.env, ...env } });
		return {
			pid: child.pid ?? 0,
			// ollama serve starts runner processes that hold GPU memory: end the whole tree, and only this one.
			kill: () => {
				if (child.pid && child.exitCode === null) spawn('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, shell: false });
			},
			onExit: (callback) => child.on('exit', callback),
		};
	},
	launch: (path) => {
		const child = spawn(path, [], { detached: true, stdio: 'ignore', windowsHide: true, shell: false });
		child.unref();
	},
	fetchJson: async (url, init) => {
		const response = await fetch(url, {
			method: init?.method ?? 'GET',
			headers: { 'content-type': 'application/json' },
			body: init?.body === undefined ? undefined : JSON.stringify(init.body),
			signal: AbortSignal.timeout(init?.timeoutMs ?? 5000),
		});
		if (!response.ok) throw new Error(`${response.status} ${(await response.text()).slice(0, 160)}`);
		return response.json();
	},
	agentStatus: async () => {
		try {
			return ((await agent?.request('/v1/ai/status')) as Awaited<ReturnType<SupervisorDeps['agentStatus']>>) ?? null;
		} catch {
			return null;
		}
	},
	sleep: (ms) => new Promise((r) => setTimeout(r, ms)),
	now: () => Date.now(),
};

function startSupervisor(): void {
	// The installed app ships a hash of its service sources; compose labels the images it builds with it.
	const versionFile = join(STACK_ROOT, 'STACK_VERSION');
	const stackVersion = app.isPackaged && existsSync(versionFile) ? readFileSync(versionFile, 'utf8').trim() : '';
	if (stackVersion) process.env.YUNA_STACK_VERSION = stackVersion;
	const home = join(process.env.LOCALAPPDATA || join(app.getPath('home'), 'AppData', 'Local'), 'Yuna');
	const native = new NativeEngine(supervisorDeps, {
		home,
		stackRoot: STACK_ROOT,
		dataDir: join(app.getPath('userData'), 'data'),
		env: readEnvFile,
		version: stackVersion,
		readText: (path) => readFileSync(path, 'utf8'),
		writeText: (path, text) => writeFileSync(path, text, 'utf8'),
		graphicsMb: async () => (await gpuInfo())?.totalMb ?? 0,
	});
	// YUNA_ENGINE=docker keeps the old containers; everything else about Yuna is the same.
	const engine = readEnvFile().YUNA_ENGINE === 'docker' ? undefined : native;
	supervisor = new Supervisor(supervisorDeps, { repoRoot: STACK_ROOT, envFile: process.env.YUNA_ENV_FILE, stackVersion, native: engine, browserOnDemand: true });
	supervisor.on('stages', (stages: StartupStage[]) => {
		broadcast('yuna:startup', stages);
		const changed = stages.find((stage) => stage.state === 'error' || stage.state === 'action');
		if (changed) log(`startup ${changed.id}: ${changed.state} (${changed.action ?? ''})`);
	});
	void supervisor.start().then(() => log(`startup ${supervisor?.ready ? 'ready' : 'waiting on the owner'}`));
}

async function gpuInfo(): Promise<{ name: string; totalMb: number; usedMb: number } | null> {
	const result = await runHidden('nvidia-smi', ['--query-gpu=name,memory.total,memory.used', '--format=csv,noheader,nounits'], 8000);
	if (result.code !== 0) return null;
	const [name, total, used] = result.stdout.split(/\r?\n/)[0].split(',').map((part) => part.trim());
	return name ? { name, totalMb: Number(total) || 0, usedMb: Number(used) || 0 } : null;
}

function registerStartupIpc(): void {
	ipcMain.handle('yuna:startup:get', (event) => (fromOurWindow(event.sender) ? (supervisor?.stages ?? []) : []));
	ipcMain.handle('yuna:startup:retry', async (event) => {
		if (!fromOurWindow(event.sender) || !supervisor) return false;
		await supervisor.retry();
		return supervisor.ready;
	});
	ipcMain.handle('yuna:startup:install', async (event, what: unknown) => {
		if (!fromHome(event.sender)) return { ok: false };
		if (what === 'services') {
			if (!supervisor) return { ok: false };
			log('setting up Yuna’s services (owner pressed Set up)');
			await supervisor.setUpServices();
			log(`services setup ${supervisor.stages.find((stage) => stage.id === 'services')?.state}`);
			return { ok: supervisor.stages.find((stage) => stage.id === 'services')?.state === 'ready' };
		}
		if (what === 'browser') {
			await shell.openExternal('https://www.google.com/chrome/');
			return { ok: true, opened: true };
		}
		if (what === 'docker') {
			await shell.openExternal('https://www.docker.com/products/docker-desktop/');
			return { ok: true, opened: true };
		}
		if (what !== 'ollama') return { ok: false };
		log('installing Ollama (owner pressed Install)');
		const result = await runHidden('winget', ['install', '--id', 'Ollama.Ollama', '--exact', '--silent', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity'], 900_000);
		log(`Ollama install exit ${result.code}`);
		if (result.code === 0) void supervisor?.retry();
		return { ok: result.code === 0, detail: result.code === 0 ? '' : result.stdout.split(/\r?\n/).filter(Boolean).pop()?.slice(0, 200) };
	});
	ipcMain.handle('yuna:gpu', (event) => (fromHome(event.sender) ? gpuInfo() : null));
	ipcMain.handle('yuna:ai:pull', async (event, model: unknown) => {
		if (!fromHome(event.sender) || typeof model !== 'string' || !MODEL_NAME.test(model) || !agent) return { ok: false, error: 'refused' };
		log(`model download started by the owner: ${model}`);
		let last: Record<string, unknown> = {};
		try {
			await agent.stream('/v1/ai/models/pull', { model }, (line) => {
				last = line;
				homeWindow?.webContents.send('yuna:ai:pull-progress', { model, ...line });
			});
		} catch (error) {
			return { ok: false, error: String(error) };
		}
		const ok = last.status === 'success';
		if (ok) void supervisor?.retry();
		return { ok, error: ok ? '' : String(last.error || last.status || 'download stopped') };
	});
}

// ---------------------------------------------------------------- preview (development only, no model calls)

let previewWindow: BrowserWindow | null = null;

async function runPreview(): Promise<void> {
	previewWindow = new BrowserWindow({ width: 1180, height: 900, title: 'Yuna — component preview (not live)', backgroundColor: '#F7F6F2', webPreferences: secureWebPreferences });
	await previewWindow.loadFile(join(RENDERER, 'preview.html'));
	if (!CAPTURE) return;
	const out = resolve(app.getAppPath(), 'screenshots');
	mkdirSync(out, { recursive: true });
	previewWindow.setContentSize(520, 640);
	for (const theme of ['light', 'dark']) {
		for (const state of PREVIEW_STATES) {
			await previewWindow.loadFile(join(RENDERER, 'preview.html'), { query: { state, theme, capture: '1' } });
			await new Promise((r) => setTimeout(r, 700)); // let entrance motion settle
			const image = await previewWindow.webContents.capturePage();
			writeFileSync(join(out, `${theme}-${state}.png`), image.toPNG());
		}
	}
	console.log(`captured ${PREVIEW_STATES.length * 2} states to ${out}`);
	app.quit();
}

// ---------------------------------------------------------------- lifecycle

app.on('web-contents-created', (_event, contents) => {
	contents.setWindowOpenHandler(({ url }) => {
		if (/^https?:\/\//.test(url)) void shell.openExternal(url);
		return { action: 'deny' };
	});
	contents.on('will-navigate', (event, url) => {
		if (!url.startsWith('file://')) event.preventDefault(); // Yuna's own windows never load remote content
	});
});

// Launching Yuna again opens its home window; `--settings[=tab]` opens it at that settings section.
app.on('second-instance', (_event, argv) => {
	// `Yuna.exe --quit` (scripts, the uninstaller): quit the running Yuna cleanly, stopping only what she started.
	if (argv.includes('--quit')) {
		log('quit requested by a second launch (--quit)');
		app.quit();
		return;
	}
	const flag = argv.find((arg) => arg.startsWith('--settings'));
	openHome(flag ? flag.split('=')[1] || 'general' : undefined);
});

app.whenReady().then(async () => {
	loadSettings();
	nativeTheme.themeSource = settings.theme;
	// Microphone only for Yuna's own local pages, video only for the camera window; everything else is refused.
	media = new MediaWindows({
		renderer: RENDERER,
		webPreferences: secureWebPreferences,
		protect: () => settings.hideFromCapture,
		paths: () => pathEnv(app.getPath('home'), app.getPath('userData')),
		say: (words) => void agent?.send({ type: 'utterance', text: words, input_mode: 'keyboard' }),
	});
	session.defaultSession.setPermissionRequestHandler((contents, permission, callback, details) => {
		const video = !!(details as { mediaTypes?: string[] }).mediaTypes?.includes('video');
		// The lens's picture of the screen: Electron asks for it as 'display-capture' and checks it as 'media'. Video only.
		if (zoomWindow?.owns(contents)) return callback(settings.allowScreen && ((permission as string) === 'display-capture' || (permission === 'media' && video)));
		callback(permission === 'media' && mediaAllowed(contents.getURL(), video, !!media?.isCamera(contents)) && (!video || settings.allowCamera));
	});
	session.defaultSession.setPermissionCheckHandler((contents, permission, origin, details) => {
		const video = details.mediaType === 'video';
		if (zoomWindow?.owns(contents)) return settings.allowScreen && permission === 'media' && details.mediaType !== 'audio';
		return permission === 'media' && mediaAllowed(origin || '', video, !!media?.isCamera(contents)) && (!video || settings.allowCamera);
	});
	stage = new Stage({ webPreferences: secureWebPreferences, pointerPage: join(RENDERER, 'pointer.html'), boardPage: join(RENDERER, 'board.html') });
	zoomWindow = new ZoomWindow({ webPreferences: secureWebPreferences, page: join(RENDERER, 'zoom.html'), log });
	registerIpc();
	registerStartupIpc();
	if (PREVIEW) {
		await runPreview();
		return;
	}
	log(`start v${app.getVersion()} electron ${process.versions.electron}; displays: ${screen.getAllDisplays().map((d) => `${d.id} ${d.bounds.width}x${d.bounds.height}@${d.bounds.x},${d.bounds.y} scale ${d.scaleFactor}`).join('; ')}`);
	createCapsule();
	createOrb();
	registerOrbIpc();
	registerWidgetIpc();
	syncWidget();
	capsule?.on('show', updateTray);
	capsule?.on('hide', updateTray);
	startWinHost();
	tray = new Tray(trayIcon());
	tray.on('click', () => void activate('tray'));
	registerHotkey();
	prepareLocalEnv();
	connectAgent();
	startSupervisor();
	updateTray();
	status.browser = (await browserRunning()) ? 'running' : 'stopped';
	log(`managed browser ${status.browser}`);
	sendStatus();
	const settingsFlag = process.argv.find((arg) => arg.startsWith('--settings'));
	const quiet = process.argv.includes('--hidden') || settings.startMinimized; // login launches start in the tray
	if (settingsFlag) openHome(settingsFlag.split('=')[1] || 'general');
	else if (!quiet) openHome();

	screen.on('display-added', rebuildOverlays);
	screen.on('display-removed', rebuildOverlays);
	screen.on('display-metrics-changed', rebuildOverlays);
	powerMonitor.on('suspend', () => {
		capsule?.webContents.send('yuna:power', 'suspend'); // releases the microphone
		agent?.send({ type: 'control', control: 'pause' });
	});
	powerMonitor.on('resume', () => {
		capsule?.webContents.send('yuna:power', 'resume');
		agent?.stop();
		connectAgent();
	});
});

/**
 * Safety net: Electron's native shutdown sometimes stalls after Yuna has cleaned up (seen 12-06 in about half of the
 * quits after 30 s or more of running; the main thread is blocked, so no timer in this process would run). That left a
 * windowless Yuna with its GPU, network and audio helpers, holding the single-instance lock so Yuna couldn't be started
 * again. Started just before the final quit, a small hidden watchdog checks 6 s later and, only if this very process is
 * still running (same PID *and* same start time, so never an unrelated program), ends it and notes it in the log. On a
 * normal exit the watchdog closes together with Yuna and does nothing.
 */
function startQuitWatchdog(): void {
	const started = new Date(Date.now() - process.uptime() * 1000).toISOString();
	const quote = (text: string) => `'${text.replace(/'/g, "''")}'`;
	const watchdog = [
		'Start-Sleep -Seconds 6',
		`$p = Get-Process -Id ${process.pid} -ErrorAction SilentlyContinue`,
		`if ($p -and [math]::Abs(($p.StartTime.ToUniversalTime() - [datetime]::Parse(${quote(started)}).ToUniversalTime()).TotalSeconds) -lt 5) {`,
		`  Add-Content -LiteralPath ${quote(logFile())} -Value ((Get-Date).ToUniversalTime().ToString('o') + ' quit: shutdown stalled; the watchdog ended Yuna')`,
		// Yuna's helper processes (GPU, network, audio) exit with her. This watchdog does too (Node puts the processes it
		// starts in a job that closes with Yuna), which is why the log line comes first.
		`  Stop-Process -Id ${process.pid} -Force -ErrorAction SilentlyContinue`,
		'}',
	].join('\n');
	// Not detached: a PowerShell started without a console never runs its command (measured).
	const child = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-Command', watchdog], { windowsHide: true, shell: false, stdio: 'ignore' });
	child.on('error', (error) => log(`quit: watchdog didn't start: ${String(error).slice(0, 120)}`));
	child.unref();
}

let servicesStopped = false;
app.on('before-quit', (event) => {
	quitting = true;
	media?.closeAll();
	// Stop any running task cleanly: no new browser action starts after Yuna exits.
	agent?.send({ type: 'control', control: 'stop' });
	if (supervisor && !servicesStopped) {
		// Stop what Yuna started (her own Ollama, her services if she brought them up), then quit for real.
		event.preventDefault();
		servicesStopped = true;
		log(`quit: stopping what Yuna started (ollama: ${supervisor.startedOllama}, services: ${supervisor.startedServices}, browser: ${supervisor.startedBrowser})`);
		void Promise.race([supervisor.stop(), new Promise((r) => setTimeout(r, 20_000))]).finally(() => {
			log('quit: done');
			// Close the agent connection before Electron's own teardown starts (bisecting the startup steps tied the
			// intermittent shutdown stall to it; this alone didn't cure it, hence the watchdog).
			agent?.stop();
			agent = null;
			startQuitWatchdog();
			app.quit();
		});
	}
});
app.on('will-quit', () => {
	log('quit: will-quit');
	globalShortcut.unregisterAll();
	winhost?.stop();
	agent?.stop();
	tray?.destroy();
});
app.on('window-all-closed', () => {
	if (PREVIEW) app.quit();
});
app.on('quit', (_event, code) => log(`quit: exiting (${code})`));
