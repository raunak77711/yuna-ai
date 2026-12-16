// Where Yuna's zoom looks and where it is drawn. All values are device-independent pixels on one display.

export interface Box { x: number; y: number; width: number; height: number }
export const SECTIONS = ['1', '2', '3', '4', '5', '6', 'middle', 'top', 'bottom', 'left', 'right'] as const;
export type Section = (typeof SECTIONS)[number];

export interface ZoomState {
	mode: 'lens' | 'view' | 'grid';
	level: number; // percent
	source: string; // Electron's desktop capture id for this display
	screen: { width: number; height: number; scale: number };
	view?: Box; // 'view': the part to magnify
	label?: string;
}

/** The screen cut in six, numbered left to right, top to bottom. Every named place is one such cell. */
export function sectionBox(width: number, height: number, section: Section): Box {
	const w = width / 3;
	const h = height / 2;
	const at = (column: number, row: number): Box => ({ x: column * w, y: row * h, width: w, height: h });
	const centred = (x: number, y: number): Box => ({ x, y, width: w, height: h });
	if (section === 'middle') return centred(w, h / 2);
	if (section === 'left') return centred(0, h / 2);
	if (section === 'right') return centred(2 * w, h / 2);
	if (section === 'top') return at(1, 0);
	if (section === 'bottom') return at(1, 1);
	const index = Number(section) - 1;
	return at(index % 3, Math.floor(index / 3));
}

const within = (value: number, low: number, high: number) => Math.min(Math.max(value, low), Math.max(low, high));

/** The glass panel for a chosen part of the screen (centred on the screen), and what it shows. */
export function panelFor(view: Box, screen: { width: number; height: number }, level: number): { dest: Box; source: Box } {
	const max = { width: screen.width * 0.9, height: screen.height * 0.86 };
	// A small target such as one search box keeps its surroundings.
	const want = { width: Math.max(view.width, 320), height: Math.max(view.height, 120) };
	const fit = Math.min(max.width / want.width, max.height / want.height);
	// The whole part if it fits magnified; otherwise its middle, never less than one and a half times.
	const scale = within(fit, Math.min(1.5, level / 100), level / 100);
	const size = { width: Math.min(want.width * scale, max.width), height: Math.min(want.height * scale, max.height) };
	const dest = { x: (screen.width - size.width) / 2, y: (screen.height - size.height) / 2, ...size };
	return { dest, source: around(view.x + view.width / 2, view.y + view.height / 2, size.width / scale, size.height / scale, screen) };
}

/** A rectangle of this size centred on a point, kept on the screen. */
export function around(cx: number, cy: number, width: number, height: number, screen: { width: number; height: number }): Box {
	return { x: within(cx - width / 2, 0, screen.width - width), y: within(cy - height / 2, 0, screen.height - height), width, height };
}

export const LENS = { width: 520, height: 320 };
