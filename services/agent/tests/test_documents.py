"""Phase 4: turning articles, books and Wikipedia text into chapters of paragraphs to read aloud. Only text that was
really extracted is returned; nothing is invented to fill a gap."""

import io
import zipfile

import pytest

from yuna_agent.documents import DocumentError, from_html_blocks, parse_document, parse_wikipedia_extract


def epub_bytes() -> bytes:
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as z:
		z.writestr("mimetype", "application/epub+zip")
		z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
		z.writestr(
			"OEBPS/content.opf",
			'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>The Small Book</dc:title></metadata>'
			'<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/><item id="c2" href="text/ch2.xhtml" media-type="application/xhtml+xml"/><item id="css" href="s.css" media-type="text/css"/></manifest>'
			'<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>',
		)
		z.writestr("OEBPS/ch1.xhtml", "<html><head><title>x</title><style>p{}</style></head><body><h1>Chapter One</h1><p>It was a quiet morning.</p><p>The kettle sang.</p><script>evil()</script></body></html>")
		z.writestr("OEBPS/text/ch2.xhtml", "<html><body><h2>Chapter Two</h2><p>Night fell &amp; the lamps came on.</p></body></html>")
	return buffer.getvalue()


def pdf_bytes(pages: list[str]) -> bytes:
	"""A minimal valid PDF with one line of text per page (Helvetica)."""
	objects = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
	kids = []
	for index, text in enumerate(pages):
		page_obj = 3 + index * 2
		content_obj = page_obj + 1
		kids.append(f"{page_obj} 0 R")
		stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
		objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_obj} 0 R /Resources << /Font << /F1 {3 + len(pages) * 2} 0 R >> >> >>")
		objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
	objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>"
	objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
	out = io.BytesIO()
	out.write(b"%PDF-1.4\n")
	offsets = []
	for number, body in enumerate(objects, start=1):
		offsets.append(out.tell())
		out.write(f"{number} 0 obj\n{body}\nendobj\n".encode())
	xref = out.tell()
	out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
	for offset in offsets:
		out.write(f"{offset:010d} 00000 n \n".encode())
	out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
	return out.getvalue()


def test_text_file_paragraphs():
	doc = parse_document("notes.txt", "First line\nstill first paragraph.\n\nSecond paragraph.\n\n\n".encode())
	assert doc.title == "notes"
	assert [c.paragraphs for c in doc.chapters] == [["First line still first paragraph.", "Second paragraph."]]


def test_markdown_headings_make_chapters():
	doc = parse_document("guide.md", b"# Intro\nHello **there**.\n\n## Setup\n- one\n- two\n\nRun [it](http://x).\n")
	assert [c.title for c in doc.chapters] == ["Intro", "Setup"]
	assert doc.chapters[0].paragraphs == ["Hello there."]
	assert doc.chapters[1].paragraphs == ["one", "two", "Run it."]


def test_epub_chapters_in_spine_order_without_scripts():
	doc = parse_document("small.epub", epub_bytes())
	assert doc.title == "The Small Book"
	assert [c.title for c in doc.chapters] == ["Chapter One", "Chapter Two"]
	assert doc.chapters[0].paragraphs == ["It was a quiet morning.", "The kettle sang."]
	assert doc.chapters[1].paragraphs == ["Night fell & the lamps came on."]


def test_pdf_pages_become_readable_parts():
	doc = parse_document("paper.pdf", pdf_bytes(["Page one text", "Page two text"]))
	assert doc.chapters and "Page one text" in doc.chapters[0].paragraphs[0]
	assert any("Page two text" in p for c in doc.chapters for p in c.paragraphs)


def test_scanned_or_empty_pdf_says_so():
	with pytest.raises(DocumentError, match="no readable text"):
		parse_document("scan.pdf", pdf_bytes([""]))


def test_unsupported_and_broken_files_are_refused():
	with pytest.raises(DocumentError):
		parse_document("movie.mp4", b"\x00\x00")
	with pytest.raises(DocumentError):
		parse_document("broken.epub", b"not a zip")


def test_wikipedia_sections_become_chapters():
	extract = "Kathmandu is the capital.\nIt is in a valley.\n\n== History ==\nOld city.\n\n=== Malla era ===\nTemples.\n\n== See also ==\nLinks.\n\n== References ==\nx"
	doc = parse_wikipedia_extract("Kathmandu", extract)
	assert [c.title for c in doc.chapters] == ["Introduction", "History", "Malla era"]
	assert doc.chapters[0].paragraphs == ["Kathmandu is the capital.", "It is in a valley."]


def test_article_blocks_keep_headings_and_drop_empty():
	doc = from_html_blocks("Page", "https://example.com/a", [{"type": "h", "text": "Why it matters"}, {"type": "p", "text": "  Because.  "}, {"type": "p", "text": ""}, {"type": "p", "text": "More."}])
	assert [(c.title, c.paragraphs) for c in doc.chapters] == [("Why it matters", ["Because.", "More."])]  # the empty lead-in is dropped


def test_epub_with_entity_declarations_is_refused():
	data = epub_bytes().replace(b"", b"")
	buffer = io.BytesIO()
	with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(buffer, "w") as target:
		for item in source.infolist():
			body = source.read(item)
			if item.filename == "OEBPS/content.opf":
				body = b'<?xml version="1.0"?><!DOCTYPE p [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>' + body.split(b"?>", 1)[1]
			target.writestr(item, body)
	with pytest.raises(DocumentError, match="damaged"):
		parse_document("bomb.epub", buffer.getvalue())


def test_relevant_excerpt_keeps_matching_paragraphs_in_order_within_budget():
	from yuna_agent.documents import relevant_excerpt

	paragraphs = [f"Filler paragraph number {i} about nothing much." for i in range(200)]
	paragraphs[150] = "The Malla kings built Durbar Square in the seventeenth century."
	paragraphs[20] = "Kathmandu sits in a valley."
	excerpt = relevant_excerpt("Who built Durbar Square?", paragraphs, budget=600)
	assert "Malla kings built Durbar Square" in excerpt
	assert len(excerpt) <= 600
	short = ["One.", "Two."]
	assert relevant_excerpt("anything", short, budget=600) == "One.\n\nTwo."  # small texts are passed whole


def test_epub_that_unpacks_to_too_much_is_refused_before_reading():
	buffer = io.BytesIO()
	with zipfile.ZipFile(io.BytesIO(epub_bytes())) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
		for item in source.infolist():
			body = source.read(item)
			if item.filename == "OEBPS/ch1.xhtml":
				body = b"<html><body><p>" + b"a" * (70 * 1024 * 1024) + b"</p></body></html>"  # compresses to ~70 KB
			target.writestr(item, body, zipfile.ZIP_DEFLATED)
	data = buffer.getvalue()
	assert len(data) < 1024 * 1024
	with pytest.raises(DocumentError, match="too large"):
		parse_document("bomb.epub", data)


def test_epub_spine_repeating_one_entry_is_read_once():
	buffer = io.BytesIO()
	with zipfile.ZipFile(io.BytesIO(epub_bytes())) as source, zipfile.ZipFile(buffer, "w") as target:
		for item in source.infolist():
			body = source.read(item)
			if item.filename == "OEBPS/content.opf":
				body = body.replace(b'<itemref idref="c2"/>', b'<itemref idref="c2"/>' * 5000)
			target.writestr(item, body)
	doc = parse_document("loop.epub", buffer.getvalue())
	assert [c.title for c in doc.chapters] == ["Chapter One", "Chapter Two"]
