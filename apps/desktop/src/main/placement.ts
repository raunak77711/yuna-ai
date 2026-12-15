// Where the capsule goes once the owner has dragged it. What is remembered is the side of the bar that has to stay put:
// a longer sentence then grows towards the middle of the screen, and cards open into the space there is.
import type { Edge, Settings } from '../shared/contracts';

export interface Box {
	x: number;
	y: number;
	width: number;
	height: number;
}
export type Spot = Pick<Settings, 'capsuleX' | 'capsuleY' | 'capsuleAlign'> & { edge: Edge };

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), Math.max(low, high));

/** The bar was let go here: what to remember about it. */
export function spotFor(bar: Box, area: Box): Spot & { capsuleX: number; capsuleY: number } {
	const middle = { x: bar.x + bar.width / 2 - area.x, y: bar.y + bar.height / 2 - area.y };
	const align = middle.x < area.width / 3 ? 'start' : middle.x > (area.width * 2) / 3 ? 'end' : 'center';
	const edge = middle.y < area.height / 2 ? 'top' : 'bottom';
	return {
		capsuleX: Math.round(align === 'start' ? bar.x : align === 'end' ? bar.x + bar.width : bar.x + bar.width / 2),
		capsuleY: Math.round(edge === 'top' ? bar.y : bar.y + bar.height),
		capsuleAlign: align,
		edge,
	};
}

/** The window around a remembered spot, kept on a display that exists now. `pad` is the empty border around the bar. */
export function windowAt(spot: Spot & { capsuleX: number; capsuleY: number }, size: { width: number; height: number }, area: Box, pad: number): Box {
	const x = spot.capsuleAlign === 'start' ? spot.capsuleX - pad : spot.capsuleAlign === 'end' ? spot.capsuleX + pad - size.width : spot.capsuleX - size.width / 2;
	const y = spot.edge === 'top' ? spot.capsuleY - pad : spot.capsuleY + pad - size.height;
	return {
		x: Math.round(clamp(x, area.x - pad, area.x + area.width - size.width + pad)),
		// A short screen can't hold the whole window: the side with the bar is the one that stays visible.
		y: Math.round(spot.edge === 'top' ? clamp(y, area.y - pad, area.y + area.height - pad * 6) : clamp(y, area.y + pad * 6 - size.height, area.y + area.height - size.height + pad)),
		...size,
	};
}

/** A small window's remembered corner, pulled back onto a display that exists. */
export function cornerAt(x: number, y: number, size: { width: number; height: number }, area: Box): { x: number; y: number } {
	return { x: Math.round(clamp(x, area.x, area.x + area.width - size.width)), y: Math.round(clamp(y, area.y, area.y + area.height - Math.min(size.height, area.height))) };
}
