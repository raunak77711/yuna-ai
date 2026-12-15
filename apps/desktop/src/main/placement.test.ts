import assert from 'node:assert/strict';
import test from 'node:test';
import { cornerAt, spotFor, windowAt } from './placement.ts';

const area = { x: 0, y: 0, width: 1920, height: 1040 };
const size = { width: 460, height: 620 };
const bar = (x: number, y: number) => ({ x, y, width: 240, height: 52 });
const inside = (w: { x: number; y: number }, edge: string, align: string, b: { width: number; height: number }) => ({
	x: align === 'start' ? w.x + 12 : align === 'end' ? w.x + size.width - 12 - b.width : w.x + size.width / 2 - b.width / 2,
	y: edge === 'top' ? w.y + 12 : w.y + size.height - 12 - b.height,
});

test('the bar comes back exactly where it was let go, in any part of the screen', () => {
	for (const [x, y] of [[0, 0], [1680, 0], [0, 988], [1680, 988], [840, 500], [840, 560], [100, 300], [1500, 700]]) {
		const b = bar(x, y);
		const spot = spotFor(b, area);
		assert.deepEqual(inside(windowAt(spot, size, area, 12), spot.edge, spot.capsuleAlign, b), { x, y }, `${x},${y}`);
	}
});

test('cards open towards the free side', () => {
	assert.equal(spotFor(bar(800, 20), area).edge, 'top');
	assert.equal(spotFor(bar(800, 900), area).edge, 'bottom');
	assert.equal(spotFor(bar(1600, 20), area).capsuleAlign, 'end');
});

test('a spot on a monitor that is gone moves onto one that exists', () => {
	const spot = spotFor(bar(3000, 1500), { x: 1920, y: 0, width: 2560, height: 1600 });
	const w = windowAt(spot, size, area, 12);
	assert.ok(w.x >= -12 && w.x + size.width <= 1932 && w.y + size.height <= 1052);
	assert.deepEqual(cornerAt(5000, -900, { width: 300, height: 400 }, area), { x: 1620, y: 0 });
});
