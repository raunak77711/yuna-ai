// Turns a plain draft into a Word or web page file. First line: the title; "#" lines: headings; "-" or "*": bullets.
import { crc32 } from 'node:zlib';

export interface Block {
	kind: 'title' | 'heading' | 'bullet' | 'text';
	text: string;
}

export function blocks(title: string, text: string): Block[] {
	const made: Block[] = [{ kind: 'title', text: title }];
	for (const line of text.split(/\r?\n/)) {
		const clean = line.replace(/\*\*(.+?)\*\*/g, '$1').trim();
		if (!clean) continue;
		const heading = clean.match(/^#{1,6}\s+(.*)$/);
		const bullet = clean.match(/^[-*•]\s+(.*)$/);
		const block: Block = heading ? { kind: 'heading', text: heading[1] } : bullet ? { kind: 'bullet', text: bullet[1] } : { kind: 'text', text: clean };
		if (made.length === 1 && block.text.toLowerCase() === title.toLowerCase()) continue; // the title, said twice
		made.push(block);
	}
	return made;
}

// XML 1.0 has no place for most control characters: one of them would make Word refuse the whole file.
const xml = (value: string) => value.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f￾￿]/g, '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** A zip with its files stored, not compressed: all a .docx needs. */
function zip(files: Array<[string, string]>): Buffer {
	const parts: Buffer[] = [];
	const directory: Buffer[] = [];
	let offset = 0;
	for (const [name, content] of files) {
		const path = Buffer.from(name);
		const data = Buffer.from(content, 'utf8');
		const sum = crc32(data);
		const local = Buffer.alloc(30);
		local.writeUInt32LE(0x04034b50, 0);
		local.writeUInt16LE(20, 4);
		local.writeUInt16LE(0x0800, 6); // names are UTF-8
		local.writeUInt16LE(0x21, 12); // 1 January 1980
		local.writeUInt32LE(sum, 14);
		local.writeUInt32LE(data.length, 18);
		local.writeUInt32LE(data.length, 22);
		local.writeUInt16LE(path.length, 26);
		const entry = Buffer.alloc(46);
		entry.writeUInt32LE(0x02014b50, 0);
		entry.writeUInt16LE(20, 4);
		entry.writeUInt16LE(20, 6);
		entry.writeUInt16LE(0x0800, 8);
		entry.writeUInt16LE(0x21, 14);
		entry.writeUInt32LE(sum, 16);
		entry.writeUInt32LE(data.length, 20);
		entry.writeUInt32LE(data.length, 24);
		entry.writeUInt16LE(path.length, 28);
		entry.writeUInt32LE(offset, 42);
		parts.push(local, path, data);
		directory.push(entry, path);
		offset += local.length + path.length + data.length;
	}
	const listed = Buffer.concat(directory);
	const end = Buffer.alloc(22);
	end.writeUInt32LE(0x06054b50, 0);
	end.writeUInt16LE(files.length, 8);
	end.writeUInt16LE(files.length, 10);
	end.writeUInt32LE(listed.length, 12);
	end.writeUInt32LE(offset, 16);
	return Buffer.concat([...parts, listed, end]);
}

const SIZE = { title: 40, heading: 30, bullet: 22, text: 22 }; // half points

export function docx(title: string, text: string): Buffer {
	const body = blocks(title, text)
		.map((b) => `<w:p><w:pPr><w:spacing w:after="160"/>${b.kind === 'bullet' ? '<w:ind w:left="720" w:hanging="360"/>' : ''}</w:pPr><w:r><w:rPr>${b.kind === 'title' || b.kind === 'heading' ? '<w:b/>' : ''}<w:sz w:val="${SIZE[b.kind]}"/><w:szCs w:val="${SIZE[b.kind]}"/></w:rPr><w:t xml:space="preserve">${xml((b.kind === 'bullet' ? '•  ' : '') + b.text)}</w:t></w:r></w:p>`)
		.join('');
	return zip([
		['[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'],
		['_rels/.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'],
		['word/document.xml', `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${body}</w:body></w:document>`],
	]);
}

/** The same draft as a page, for printing to PDF. Every word is escaped; the window that loads it runs no script. */
export function html(title: string, text: string): string {
	const body = blocks(title, text)
		.map((b) => (b.kind === 'title' ? `<h1>${xml(b.text)}</h1>` : b.kind === 'heading' ? `<h2>${xml(b.text)}</h2>` : b.kind === 'bullet' ? `<li>${xml(b.text)}</li>` : `<p>${xml(b.text)}</p>`))
		.join('\n');
	return `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>${xml(title)}</title><style>body{font:12pt/1.6 'Segoe UI','Nirmala UI',sans-serif;color:#111}h1{font-size:22pt}h2{font-size:15pt}li{margin-left:1em}</style>${body}`;
}
