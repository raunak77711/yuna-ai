// Maps a rectangle in a browser page's viewport (CSS pixels) to screen coordinates (Electron DIPs).
// Chrome reports window.screenX/outerWidth in screen DIPs and devicePixelRatio = page zoom × display scale.

export interface PageMetrics {
	screen_x: number;
	screen_y: number;
	outer_width: number;
	outer_height: number;
	inner_width: number;
	inner_height: number;
	device_pixel_ratio: number;
	last_mouse?: number[] | null; // [screenX, screenY, clientX, clientY] from a real mouse move
}

export interface Rect {
	x: number;
	y: number;
	width: number;
	height: number;
}

export interface Mapping {
	rect: Rect;
	origin: { x: number; y: number };
	zoom: number;
	method: 'mouse' | 'frame';
}

export function viewportToScreen(rect: Rect, metrics: PageMetrics, displayScale: number): Mapping {
	const zoom = metrics.device_pixel_ratio / (displayScale || 1);
	let origin: { x: number; y: number } | null = null;
	let method: Mapping['method'] = 'frame';
	const mouse = metrics.last_mouse;
	if (mouse && mouse.length === 4) {
		// Exact: a real mouse event told us where viewport (0,0) is on screen.
		const candidate = { x: mouse[0] - mouse[2] * zoom, y: mouse[1] - mouse[3] * zoom };
		const insideWindow =
			candidate.x >= metrics.screen_x - 1 &&
			candidate.x <= metrics.screen_x + metrics.outer_width &&
			candidate.y >= metrics.screen_y - 1 &&
			candidate.y <= metrics.screen_y + metrics.outer_height;
		if (insideWindow) {
			origin = candidate;
			method = 'mouse';
		}
	}
	if (!origin) {
		// Estimate from the window frame: equal invisible borders left/right/bottom, browser chrome on top.
		const border = Math.max(0, (metrics.outer_width - metrics.inner_width * zoom) / 2);
		origin = {
			x: metrics.screen_x + border,
			y: metrics.screen_y + metrics.outer_height - metrics.inner_height * zoom - border,
		};
	}
	return {
		rect: { x: origin.x + rect.x * zoom, y: origin.y + rect.y * zoom, width: rect.width * zoom, height: rect.height * zoom },
		origin,
		zoom,
		method,
	};
}

// Gemini's screen boxes: [ymin, xmin, ymax, xmax] normalised to 0..1000 over the captured display.
export function normalisedBoxToScreen(box: number[], display: Rect): Rect {
	const [ymin, xmin, ymax, xmax] = box;
	return {
		x: display.x + (xmin / 1000) * display.width,
		y: display.y + (ymin / 1000) * display.height,
		width: ((xmax - xmin) / 1000) * display.width,
		height: ((ymax - ymin) / 1000) * display.height,
	};
}

export function visibleOn(rect: Rect, area: Rect): boolean {
	return rect.x + rect.width > area.x && rect.y + rect.height > area.y && rect.x < area.x + area.width && rect.y < area.y + area.height;
}
