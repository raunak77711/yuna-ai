// The shell's own check on every Windows operation the agent asks for. The agent has an allowlist too; this one is
// independent, typed per command, and the only path from the agent to yuna-winhost. Anything not listed is refused.
import { SECTIONS } from '../shared/zoom.ts';
import { z } from 'zod';

const hwnd = z.number().int().nonnegative();
const short = (max = 200) => z.string().max(max);
const ref = z.string().regex(/^[sc]\d{1,9}\.\d{1,4}$/);
// Source files only. Some of these run when opened (.py, .js), so they are opened only in an editor: winhost's open.path
// refuses every script type, and no command here runs one.
const CODE_NAME = /^[\w-]{1,50}\.(py|js|jsx|ts|tsx|html|css|java|c|cpp|h|cs|go|rs|php|rb|kt|swift|sql|ps1|sh|json|md|txt)$/i;
const pixel = z.number().int().min(-32_768).max(32_767);

export const DESKTOP_COMMANDS = {
	'apps.list': z.object({ refresh: z.boolean().optional() }),
	'apps.launch': z.object({ app_id: short(400).min(1), name: short(120) }),
	'windows.list': z.object({}),
	'windows.focus': z.object({ hwnd }),
	'windows.previous': z.object({}),
	foreground: z.object({ focused_element: z.boolean().optional() }),
	'volume.get': z.object({}),
	'volume.set': z.object({ level: z.number().min(0).max(100) }),
	'volume.step': z.object({ delta: z.number().min(-50).max(50) }),
	'volume.mute': z.object({ mute: z.boolean() }),
	'media.status': z.object({}),
	'media.control': z.object({ action: z.enum(['play', 'pause', 'next', 'previous', 'toggle']), app: short(80).optional() }),
	// VS Code links are only for opening a folder and handing Claude Code a prompt: other extensions' handlers (a git clone, an install page) never.
	'open.uri': z.object({ uri: z.string().max(2000).regex(/^(?:(?:https?|spotify|mailto|ms-settings|whatsapp|discord):|vscode:\/\/(?:file\/|anthropic\.claude-code\/open\?))/i) }),
	'open.path': z.object({ path: short(600).min(3) }),
	'open.known_folder': z.object({ folder: z.enum(['downloads', 'documents', 'desktop', 'pictures', 'music', 'videos', 'home']) }),
	'files.find': z.object({ query: short(120).optional(), extensions: z.array(short(10)).max(20).optional(), limit: z.number().int().min(1).max(20).optional(), folders: z.boolean().optional() }),
	// Read by the shell itself (path rules in paths.ts), so the agent never gets general file access.
	'document.read': z.object({ path: short(600).min(3) }),
	'vscode.claude': z.object({}), // is VS Code and its Claude Code extension installed (folder names only)
	// File changes: no overwrite flag and no permanent delete exist. winhost refuses protected places too.
	'files.info': z.object({ path: short(600).min(3) }),
	'files.move': z.object({ path: short(600).min(3), to_folder: short(600).min(3) }), // to_folder: a full path or a standard folder name
	'files.create_folder': z.object({ in_folder: short(600).min(3), name: short(120).min(1) }),
	'files.recycle': z.object({ path: short(600).min(3), recursive: z.boolean().optional() }),
	'clipboard.read': z.object({}),
	'windows.state': z.object({ hwnd, state: z.enum(['minimize', 'maximize', 'restore']) }),
	'text.type': z.object({ text: z.string().min(1).max(20_000), hwnd: hwnd.optional() }),
	'text.selection': z.object({ hwnd: hwnd.optional() }),
	'uia.find': z.object({
		process: short(80),
		name: short(200).optional(),
		control_type: z.enum(['button', 'list_item', 'edit', 'combo_box', 'row', 'link', 'menu_item', 'tab_item']).optional(),
		invoke: z.boolean().optional(),
		set_value: short(300).optional(),
		index: z.number().int().min(0).max(50).optional(),
		max: z.number().int().min(1).max(50).optional(),
	}),
	'ocr.read': z.object({ hwnd: hwnd.optional() }), // Windows' own OCR of one window, on this PC
	'keys.press': z.object({ key: z.enum(['enter', 'escape', 'tab', 'up', 'down', 'left', 'right']), hwnd: hwnd.optional() }),
	// Handled by the shell itself, not the helper.
	screenshot: z.object({ target: z.enum(['window', 'region']).optional(), hwnd: hwnd.optional() }),
	'screen.capture': z.object({ hwnd: hwnd.optional() }), // a picture for the chosen vision model; never saved
	'screen.share': z.object({ state: z.enum(['on', 'paused', 'off']), label: short(120).optional() }), // the on-screen indicator
	'image.save': z.object({ name: z.string().regex(/^[\w -]{1,40}$/), data_b64: z.string().min(1).max(60_000_000) }),
	camera: z.object({ action: z.enum(['open', 'capture', 'retake', 'save', 'close']) }),
	'files.check_upload': z.object({ path: short(600).min(3) }), // may this file be attached to a website?
	// Any window's controls through UI Automation (native/winhost/Interface.cs). Refs come from the last snapshots only.
	'windows.close': z.object({ hwnd, wait_ms: z.number().int().min(200).max(10_000).optional() }), // asks the app to close; never kills it
	'ui.snapshot': z.object({ hwnd: hwnd.optional(), max: z.number().int().min(10).max(1500).optional() }),
	'ui.act': z.object({ ref, action: z.enum(['click', 'set', 'check', 'uncheck', 'select', 'options', 'focus', 'read']), value: z.string().max(20_000).optional() }),
	'keys.chord': z.object({ name: z.string().regex(/^[a-z_]{2,20}$/), hwnd: hwnd.optional() }), // winhost keeps the fixed list
	mouse: z.object({
		action: z.enum(['where', 'move', 'hover', 'click', 'double_click', 'right_click', 'drag', 'scroll', 'scroll_sideways']),
		x: pixel.optional(), y: pixel.optional(), to_x: pixel.optional(), to_y: pixel.optional(),
		amount: z.number().min(-20).max(20).optional(), ms: z.number().int().min(0).max(1500).optional(), hold_ms: z.number().int().min(0).max(2000).optional(),
		// Grounded actions: refused by the helper unless that window is still where, and as, it was when it was seen.
		expect_hwnd: hwnd.optional(), require_foreground: z.boolean().optional(),
		expect_rect: z.object({ x: pixel, y: pixel, w: z.number().int().min(1).max(32_767), h: z.number().int().min(1).max(32_767) }).optional(),
	}),
	// One window as the owner sees it, with where it is in physical pixels, its DPI and the picture's scale (Vision.cs).
	'screen.grab': z.object({ hwnd: hwnd.optional(), max_side: z.number().int().min(256).max(3072).optional(), picture: z.boolean().optional() }),
	// Windows' own Magnifier. With no arguments it only reports how it is set.
	magnifier: z.object({ on: z.boolean().optional(), level: z.number().int().min(100).max(1600).optional(), view: z.enum(['lens', 'docked', 'full_screen']).optional(), follow: z.enum(['mouse', 'focus', 'both']).optional(), inverted: z.boolean().optional() }),
	'code.save': z.object({ name: z.string().regex(CODE_NAME), text: z.string().min(1).max(200_000) }), // a new file in Documents\\Yuna Code
	widget: z.object({ show: z.boolean() }), // the small today window
	// Yuna's own cursor: shows a place (physical screen pixels). The owner's mouse doesn't move; nothing is clicked.
	cursor: z.object({ x: pixel, y: pixel, w: z.number().int().min(1).max(32_767), h: z.number().int().min(1).max(32_767), label: short(80).optional() }),
	board: z.object({ action: z.enum(['show', 'close']), title: short(80).optional(), caption: short(500).optional(), layers: z.array(z.string().max(20_000)).max(10).optional(), parts: z.array(z.object({ shape: z.enum(['box', 'sphere', 'cylinder', 'cone', 'pyramid']), at: z.array(z.number().min(-1000).max(1000)).length(3), size: z.array(z.number().min(0.01).max(1000)).length(3), color: z.string().regex(/^#[0-9a-fA-F]{6}$/), label: short(60).optional() })).max(60).optional(), step: z.number().int().min(1).max(10).optional(), of: z.number().int().min(1).max(10).optional() }),
	// Yuna's own glass zoom. A rect is in physical screen pixels, as ui.snapshot and ocr.read report it.
	zoom: z.object({ mode: z.enum(['lens', 'section', 'grid', 'rect', 'closer', 'farther', 'off', 'status']), section: z.enum(SECTIONS).optional(), level: z.number().int().min(125).max(800).optional(), label: short(80).optional(), rect: z.object({ x: pixel, y: pixel, w: z.number().int().min(1).max(32_767), h: z.number().int().min(1).max(32_767) }).optional() })
		.refine((a) => a.mode !== 'rect' || !!a.rect),
	'permission.grant': z.object({ key: z.enum(['allowDesktop', 'allowFiles', 'allowScreen', 'allowCamera']) }), // after the owner's yes
	// A new Word, PDF or text document in Documents\\Yuna; never overwrites.
	'doc.save': z.object({ name: z.string().regex(/^[\p{L}\p{M}\p{N}_ -]{1,60}$/u), format: z.enum(['docx', 'pdf', 'md']), title: short(120), text: z.string().min(1).max(100_000) }),
	'settings.get': z.object({}),
	'settings.set': z.object({ key: z.string(), value: z.union([z.string().max(40), z.number(), z.boolean()]) }),
	'browsers.info': z.object({}),
	'browsers.open': z.object({ url: z.string().max(4000).regex(/^https?:\/\//i), which: short(60).optional(), background: z.boolean().optional() }),
	// Saved sign-ins live in Windows Credential Manager. No command here returns a password, and none accepts one.
	'accounts.list': z.object({ site: short(120).optional() }),
	'accounts.save': z.object({ site: short(120).min(1), account: short(200).optional() }),
	'accounts.forget': z.object({ site: short(120).min(1), account: short(200).min(1) }),
	'accounts.fill': z.object({ ref, site: short(120).min(1), account: short(200).min(1) }),
	'ui.hide': z.object({}),
	'ui.show': z.object({}),
	'browser.open': z.object({}),
} as const;

// The helper this shell was built for. An older one (a stale build left in place) lacks commands the agent relies on.
export const WINHOST_VERSION = [2, 3] as const; // 2.3: blocked apps; 2.1: screen.grab and grounded pointer actions; 2.2: aimed (and grounded) scrolling, web accessibility wake-up
export const winhostOutdated = (version: string): boolean => {
	const [major, minor] = version.split('.').map((part) => Number.parseInt(part, 10));
	if (!Number.isFinite(major)) return true;
	return major !== WINHOST_VERSION[0] ? major < WINHOST_VERSION[0] : !(minor >= WINHOST_VERSION[1]);
};

/** Blocked apps are enforced by the helper. One too old to know about them must not act or look at all. */
export const cannotBlock = (blocked: number, version: string): string | null =>
	blocked > 0 && winhostOutdated(version) ? "The Windows helper is missing or out of date, so I can't keep to the apps you blocked. I left Windows alone." : null;

export type DesktopCommand = keyof typeof DESKTOP_COMMANDS;

export const DesktopRequest = z.object({
	request_id: z.string().regex(/^dsk_[a-f0-9]{12}$/),
	cmd: z.string(),
	args: z.record(z.string(), z.unknown()).default({}),
});

export function validateDesktopRequest(raw: unknown): { ok: true; id: string; cmd: DesktopCommand; args: Record<string, unknown> } | { ok: false; id: string; error: string } {
	const parsed = DesktopRequest.safeParse(raw);
	if (!parsed.success) return { ok: false, id: String((raw as { request_id?: unknown })?.request_id ?? ''), error: 'malformed request' };
	const { request_id: id, cmd, args } = parsed.data;
	if (!(cmd in DESKTOP_COMMANDS)) return { ok: false, id, error: `not allowed: ${cmd}` };
	const schema = DESKTOP_COMMANDS[cmd as DesktopCommand];
	const checked = schema.safeParse(args);
	if (!checked.success) return { ok: false, id, error: `invalid arguments for ${cmd}` };
	return { ok: true, id, cmd: cmd as DesktopCommand, args: checked.data as Record<string, unknown> };
}

// The settings that can be changed by voice, and what each may be. The shortcut, microphones and "Windows actions" stay
// in the Settings window: getting one of those wrong could leave no way to talk to Yuna and undo it.
const between = (low: number, high: number) => z.number().min(low).max(high);
export const VOICE_SETTINGS = {
	captions: z.boolean(), cursorCaptions: z.boolean(), allowDesktop: z.boolean(), sounds: z.boolean(), highContrast: z.boolean(), ambientWake: z.boolean(), verbatimDictation: z.boolean(), launchAtLogin: z.boolean(), startMinimized: z.boolean(),
	hideFromCapture: z.boolean(), allowFiles: z.boolean(), allowScreen: z.boolean(), allowCamera: z.boolean(),
	reducedMotion: z.enum(['system', 'on', 'off']), theme: z.enum(['system', 'light', 'dark']), capsuleSize: z.enum(['compact', 'regular', 'large']), edge: z.enum(['top', 'bottom', 'left', 'right']),
	speech: z.enum(['voice', 'screen-reader', 'off']), restingState: z.enum(['tiny', 'hidden']),
	speechRate: between(0.5, 3), textScale: between(0.8, 2), volume: between(0, 1), followUpSeconds: between(0, 120), endOfSpeechMs: between(300, 5000),
} as const;
export function voiceSetting(key: string, value: unknown): { key: keyof typeof VOICE_SETTINGS; value: string | number | boolean } | null {
	if (!Object.hasOwn(VOICE_SETTINGS, key)) return null;
	const checked = VOICE_SETTINGS[key as keyof typeof VOICE_SETTINGS].safeParse(value);
	// A settings change never widens permissions: these switch off here. On is permission.grant, which the agent sends only
	// after the owner answers yes to being asked.
	if (key.startsWith('allow') && checked.data !== false) return null;
	return checked.success ? { key: key as keyof typeof VOICE_SETTINGS, value: checked.data } : null;
}

// Virtual-key codes for the activation shortcut, polled by the helper to tell a tap from a hold (no keyboard hook).
const VK: Record<string, number> = { Control: 0x11, Ctrl: 0x11, Alt: 0x12, Shift: 0x10, Space: 0x20, Super: 0x5b };
export function acceleratorKeys(accelerator: string): number[] | null {
	const keys: number[] = [];
	for (const part of accelerator.split('+')) {
		if (VK[part]) keys.push(VK[part]);
		else if (/^[A-Z0-9]$/.test(part)) keys.push(part.charCodeAt(0));
		else return null;
	}
	return keys;
}

// Settings → Permissions, enforced here in the shell whatever the agent asks. Reading the screen (a screenshot, or OCR
// of a window) is screen access.
const SCREEN_COMMANDS = new Set(['uia.find', 'screenshot', 'ocr.read', 'ui.snapshot', 'screen.capture', 'screen.grab', 'screen.share', 'image.save', 'zoom']);
const FILE_COMMANDS = new Set(['files.find', 'open.path', 'open.known_folder', 'document.read', 'files.info', 'files.move', 'files.create_folder', 'files.recycle', 'files.check_upload', 'code.save', 'doc.save']);
const SHELL_COMMANDS = new Set(['settings.get', 'settings.set', 'permission.grant', 'ui.hide', 'ui.show', 'browser.open', 'document.read', 'screen.capture', 'screen.share', 'image.save', 'camera', 'files.check_upload', 'code.save', 'widget', 'zoom', 'cursor', 'board', 'doc.save']);
export function permissionRefusal(
	cmd: string,
	allow: { allowDesktop: boolean; allowFiles: boolean; allowScreen: boolean; allowCamera?: boolean },
	args: Record<string, unknown> = {},
): string | null {
	// Ending something is never refused: a switch turned off mid-way must not leave a camera or an indicator up.
	if ((cmd === 'screen.share' && args.state === 'off') || (cmd === 'camera' && args.action === 'close') || (cmd === 'zoom' && (args.mode === 'off' || args.mode === 'status'))) return null;
	if (cmd === 'camera' && allow.allowCamera === false) return 'Camera access is off in Settings → Permissions.';
	const reads = SCREEN_COMMANDS.has(cmd) || (cmd === 'ui.act' && (args.action === 'read' || args.action === 'options'));
	if (reads && !allow.allowScreen) return 'Screen access is off in Settings → Permissions.';
	if (cmd === 'screenshot') return null; // taken by the shell itself, not the helper
	if (FILE_COMMANDS.has(cmd) && !allow.allowFiles) return 'File access is off in Settings → Permissions.';
	if (!SHELL_COMMANDS.has(cmd) && !allow.allowDesktop) return 'Windows actions are off in Settings → Permissions.';
	return null;
}

/** With Screen access off, an action still says whether it worked, but not what the window shows. */
export function withoutContent(cmd: string, result: Record<string, unknown> | undefined, allowScreen: boolean): Record<string, unknown> | undefined {
	if (allowScreen || !result) return result;
	if (cmd === 'ui.act') return { done: result.done, verified: result.verified };
	if (cmd === 'foreground' && result.focused_element) {
		const { control_type, editable, password } = result.focused_element as Record<string, unknown>;
		return { ...result, focused_element: { control_type, editable, password } };
	}
	return result;
}

/** The paths in a request that the shell checks against protected folders (paths.ts) before winhost sees them. */
// Standard folder names are resolved by winhost to the owner's own folders (then checked there).
const KNOWN_FOLDERS = new Set(['desktop', 'documents', 'downloads', 'pictures', 'music', 'videos']);
export function pathsToCheck(cmd: string, args: Record<string, unknown>): string[] {
	const full = (value: unknown) => (KNOWN_FOLDERS.has(String(value ?? '').toLowerCase()) ? [] : [String(value ?? '')]);
	if (cmd === 'files.move') return [String(args.path ?? ''), ...full(args.to_folder)];
	if (cmd === 'files.create_folder') return full(args.in_folder);
	if (cmd === 'files.info' || cmd === 'files.recycle') return [String(args.path ?? '')];
	return [];
}
