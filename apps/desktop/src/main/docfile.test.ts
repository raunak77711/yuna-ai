import assert from 'node:assert/strict';
import { test } from 'node:test';
import { blocks, docx, html } from './docfile.ts';

test('a draft becomes a title, headings, bullets and paragraphs', () => {
	assert.deepEqual(blocks('Rain', '# Rain\n\n## Why\n- clouds\nIt falls.').map((b) => b.kind), ['title', 'heading', 'bullet', 'text']);
});

test('a Word file is a zip holding the escaped words', () => {
	const made = docx('A & B', 'x < y\u0001');
	assert.equal(made.readUInt32LE(0), 0x04034b50);
	const all = made.toString('utf8');
	assert.match(all, /word\/document\.xml/);
	assert.match(all, /A &amp; B/);
	assert.match(all, /x &lt; y</);
});

test('nothing in a draft becomes markup on the page', () => {
	assert.ok(!html('t', '<script>alert(1)</script>').includes('<script>'));
});
