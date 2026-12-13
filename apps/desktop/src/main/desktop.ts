// The shell's own check on every Windows operation the agent asks for. The agent has an allowlist too; this one is
// independent, typed per command, and the only path from the agent to yuna-winhost. Anything not listed is refused.
import { z } from 'zod';

const hwnd = z.number().int().nonnegative();
const short = (max = 200) => z.string().max(max);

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
	'open.uri': z.object({ uri: z.string().max(2000).regex(/^(https?|spotify|mailto|ms-settings|vscode):/i) }),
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
	'ui.hide': z.object({}),
	'ui.show': z.object({}),
	'browser.open': z.object({}),
} as const;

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
const SCREEN_COMMANDS = new Set(['screenshot', 'ocr.read', 'screen.capture', 'screen.share', 'image.save']);
const FILE_COMMANDS = new Set(['files.find', 'open.path', 'open.known_folder', 'document.read', 'files.info', 'files.move', 'files.create_folder', 'files.recycle', 'files.check_upload']);
const SHELL_COMMANDS = new Set(['ui.hide', 'ui.show', 'browser.open', 'document.read', 'screen.capture', 'screen.share', 'image.save', 'camera', 'files.check_upload']);
export function permissionRefusal(
	cmd: string,
	allow: { allowDesktop: boolean; allowFiles: boolean; allowScreen: boolean; allowCamera?: boolean },
	args: Record<string, unknown> = {},
): string | null {
	// Ending something is never refused: a switch turned off mid-way must not leave a camera or an indicator up.
	if ((cmd === 'screen.share' && args.state === 'off') || (cmd === 'camera' && args.action === 'close')) return null;
	if (cmd === 'camera' && allow.allowCamera === false) return 'Camera access is off in Settings → Permissions.';
	if (SCREEN_COMMANDS.has(cmd) && !allow.allowScreen) return 'Screen access is off in Settings → Permissions.';
	if (cmd === 'screenshot') return null; // taken by the shell itself, not the helper
	if (FILE_COMMANDS.has(cmd) && !allow.allowFiles) return 'File access is off in Settings → Permissions.';
	if (!SHELL_COMMANDS.has(cmd) && !allow.allowDesktop) return 'Windows actions are off in Settings → Permissions.';
	return null;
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
