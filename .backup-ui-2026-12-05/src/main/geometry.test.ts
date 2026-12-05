import assert from 'node:assert/strict';
import { test } from 'node:test';
import { normalisedBoxToScreen, viewportToScreen } from './geometry.ts';

const restored = { screen_x: 100, screen_y: 50, outer_width: 1216, outer_height: 900, inner_width: 1200, inner_height: 780, device_pixel_ratio: 1 };

test('frame estimate for a restored window at 100% scale', () => {
	const m = viewportToScreen({ x: 10, y: 20, width: 300, height: 40 }, restored, 1);
	assert.equal(m.method, 'frame');
	assert.deepEqual(m.origin, { x: 108, y: 162 }); // 8px invisible border; top = 50 + 900 - 780 - 8
	assert.deepEqual(m.rect, { x: 118, y: 182, width: 300, height: 40 });
});

test('maximized window: negative screen origin from invisible borders', () => {
	const m = viewportToScreen({ x: 0, y: 0, width: 10, height: 10 }, { ...restored, screen_x: -8, screen_y: -8, outer_width: 1936, inner_width: 1920, outer_height: 1056, inner_height: 960 }, 1);
	assert.equal(m.origin.x, 0);
});

test('display scale 150% with page zoom 100%: CSS px equal DIPs', () => {
	const m = viewportToScreen({ x: 100, y: 100, width: 50, height: 50 }, { ...restored, device_pixel_ratio: 1.5 }, 1.5);
	assert.equal(m.zoom, 1);
	assert.equal(m.rect.width, 50);
});

test('page zoom 125% scales the rect', () => {
	const m = viewportToScreen({ x: 0, y: 0, width: 100, height: 20 }, { ...restored, device_pixel_ratio: 1.25, inner_width: 960 }, 1);
	assert.equal(m.zoom, 1.25);
	assert.equal(m.rect.width, 125);
});

test('a real mouse event gives the exact origin', () => {
	const m = viewportToScreen({ x: 10, y: 10, width: 1, height: 1 }, { ...restored, last_mouse: [400, 300, 290, 130] }, 1);
	assert.equal(m.method, 'mouse');
	assert.deepEqual(m.origin, { x: 110, y: 170 });
});

test('a mouse sample from another window is ignored', () => {
	const m = viewportToScreen({ x: 0, y: 0, width: 1, height: 1 }, { ...restored, last_mouse: [5000, 5000, 1, 1] }, 1);
	assert.equal(m.method, 'frame');
});

test('monitor left of primary (negative x) maps Gemini boxes', () => {
	const r = normalisedBoxToScreen([100, 500, 200, 600], { x: -1920, y: 0, width: 1920, height: 1080 });
	assert.deepEqual(r, { x: -960, y: 108, width: 192, height: 108 });
});
