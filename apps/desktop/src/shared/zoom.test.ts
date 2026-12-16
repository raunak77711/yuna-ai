import assert from 'node:assert/strict';
import test from 'node:test';
import { around, panelFor, sectionBox, SECTIONS } from './zoom.ts';

const screen = { width: 1920, height: 1080 };

test('six sections, numbered left to right then top to bottom', () => {
	assert.deepEqual(sectionBox(1920, 1080, '1'), { x: 0, y: 0, width: 640, height: 540 });
	assert.deepEqual(sectionBox(1920, 1080, '3'), { x: 1280, y: 0, width: 640, height: 540 });
	assert.deepEqual(sectionBox(1920, 1080, '4'), { x: 0, y: 540, width: 640, height: 540 });
	assert.deepEqual(sectionBox(1920, 1080, 'middle'), { x: 640, y: 270, width: 640, height: 540 });
});

test('the panel magnifies, stays on the screen and shows only what is on the screen', () => {
	for (const section of SECTIONS) {
		const { dest, source } = panelFor(sectionBox(1920, 1080, section), screen, 200);
		assert.ok(dest.width / source.width >= 1.5 - 1e-9, `${section} is magnified`);
		for (const box of [dest, source]) assert.ok(box.x >= 0 && box.y >= 0 && box.x + box.width <= 1920 + 1e-6 && box.y + box.height <= 1080 + 1e-6, `${section} on screen`);
	}
});

test('a small target in a corner is enlarged by the asked level without leaving the screen', () => {
	const { dest, source } = panelFor({ x: 1900, y: 0, width: 20, height: 20 }, screen, 300);
	assert.equal(Math.round(dest.width / source.width), 3);
	assert.equal(source.x + source.width, 1920);
	assert.equal(source.y, 0);
});

test('the lens never reads past an edge', () => {
	assert.deepEqual(around(0, 1080, 200, 100, screen), { x: 0, y: 980, width: 200, height: 100 });
});
