"""Readable documents: an article from a web page, a Wikipedia article, or a local file (TXT, Markdown, EPUB, PDF,
Word, PowerPoint, Excel).

Everything becomes `Document(title, chapters=[Chapter(title, paragraphs)])`. Only text that was really extracted is
kept; a PDF with no text layer (a scan) is reported as such, never guessed. Parsing runs in the agent; the file bytes
come from the desktop shell (File access permission), and nothing here sends them anywhere.
"""

from __future__ import annotations

import hashlib
import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from html.parser import HTMLParser
from xml.etree import ElementTree

MAX_UNPACKED = 60 * 1024 * 1024  # an EPUB or Office file whose contents add up to more is refused unread (zip bombs)
MAX_ROWS = 2000  # per worksheet: more than anyone will listen to
MAX_PARAGRAPH = 1200  # a very long paragraph is split at sentence ends so speech and progress stay granular


class DocumentError(ValueError):
	pass


@dataclass
class Chapter:
	title: str
	paragraphs: list[str] = field(default_factory=list)


@dataclass
class Document:
	doc_id: str
	title: str
	source: str  # "web" | "wikipedia" | "file"
	location: str  # URL, article title, or file path
	chapters: list[Chapter]

	def text(self, chapter: int) -> str:
		return "\n\n".join(self.chapters[chapter].paragraphs) if 0 <= chapter < len(self.chapters) else ""


def doc_id_for(source: str, location: str) -> str:
	return f"{source}_{hashlib.sha256(location.encode('utf-8', 'replace')).hexdigest()[:16]}"


def _split_long(text: str) -> list[str]:
	text = re.sub(r"\s+", " ", text).strip()
	if len(text) <= MAX_PARAGRAPH:
		return [text] if text else []
	out, current = [], ""
	for sentence in re.split(r"(?<=[.!?।])\s+", text):
		if current and len(current) + len(sentence) > MAX_PARAGRAPH:
			out.append(current)
			current = sentence
		else:
			current = f"{current} {sentence}".strip()
	if current:
		out.append(current)
	return out


def _chapters(chapters: list[Chapter]) -> list[Chapter]:
	cleaned = []
	for chapter in chapters:
		paragraphs = [part for paragraph in chapter.paragraphs for part in _split_long(paragraph)]
		if paragraphs:
			cleaned.append(Chapter(chapter.title.strip() or f"Part {len(cleaned) + 1}", paragraphs))
	return cleaned


# ---------------------------------------------------------------- plain text and Markdown


def _plain(title: str, text: str) -> list[Chapter]:
	blocks = [re.sub(r"\s*\n\s*", " ", block).strip() for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n"))]
	return [Chapter(title, [b for b in blocks if b])]


def _markdown_inline(line: str) -> str:
	line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)  # images
	line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)  # links -> their text
	line = re.sub(r"`{1,3}([^`]*)`{1,3}", r"\1", line)
	line = re.sub(r"(\*\*|__|\*|_|~~)(.+?)\1", r"\2", line)
	return line.strip()


def _markdown(title: str, text: str) -> list[Chapter]:
	chapters = [Chapter(title, [])]
	paragraph: list[str] = []
	in_code = False

	def flush():
		if paragraph:
			chapters[-1].paragraphs.append(" ".join(paragraph))
			paragraph.clear()

	for raw in text.replace("\r\n", "\n").split("\n"):
		if raw.strip().startswith("```"):
			flush()
			in_code = not in_code
			continue
		if in_code:
			continue  # code isn't read aloud
		heading = re.match(r"^(#{1,6})\s+(.*)$", raw)
		item = re.match(r"^\s*([-*+]|\d+[.)])\s+(.*)$", raw)
		if heading:
			flush()
			chapters.append(Chapter(_markdown_inline(heading.group(2)), []))
		elif item:
			flush()
			chapters[-1].paragraphs.append(_markdown_inline(item.group(2)))
		elif not raw.strip():
			flush()
		else:
			paragraph.append(_markdown_inline(raw))
	flush()
	return [c for c in chapters if c.paragraphs]


# ---------------------------------------------------------------- HTML (EPUB chapters)


class _Blocks(HTMLParser):
	"""Collects headings and paragraph-like blocks; skips script, style, nav, header, footer, aside."""

	SKIP = {"script", "style", "nav", "header", "footer", "aside", "noscript", "svg", "head", "form", "button"}
	BLOCK = {"p", "li", "blockquote", "dd", "dt", "pre", "div", "section", "article", "td", "figcaption", "br"}
	HEADING = {"h1", "h2", "h3", "h4", "h5", "h6"}

	def __init__(self) -> None:
		super().__init__(convert_charrefs=True)
		self.blocks: list[tuple[str, str]] = []
		self._skip = 0
		self._buffer: list[str] = []
		self._kind = "p"

	def _flush(self) -> None:
		text = re.sub(r"\s+", " ", "".join(self._buffer)).strip()
		if text:
			self.blocks.append((self._kind, text))
		self._buffer = []
		self._kind = "p"

	def handle_starttag(self, tag, attrs):
		if tag in self.SKIP:
			self._skip += 1
		elif tag in self.HEADING:
			self._flush()
			self._kind = "h"
		elif tag in self.BLOCK:
			self._flush()

	def handle_endtag(self, tag):
		if tag in self.SKIP:
			self._skip = max(0, self._skip - 1)
		elif tag in self.HEADING or tag in self.BLOCK:
			self._flush()

	def handle_data(self, data):
		if not self._skip:
			self._buffer.append(data)

	def close(self):
		super().close()
		self._flush()


def html_blocks(markup: str) -> list[tuple[str, str]]:
	parser = _Blocks()
	parser.feed(markup)
	parser.close()
	return parser.blocks


def _safe_xml(raw: bytes) -> ElementTree.Element:
	"""EPUB and Office files hold untrusted XML. Entity and DOCTYPE declarations (entity expansion, external entities) are
	refused outright: real files don't need them."""
	if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
		raise ElementTree.ParseError("declarations are not allowed")
	return ElementTree.fromstring(raw)


def _epub(name: str, data: bytes) -> tuple[str, list[Chapter]]:
	try:
		archive = zipfile.ZipFile(io.BytesIO(data))
		# zipfile never yields more than an entry's declared size, so the declared sizes bound what can be unpacked.
		if sum(info.file_size for info in archive.infolist()) > MAX_UNPACKED:
			raise DocumentError("That EPUB is too large to read.")
		container = _safe_xml(archive.read("META-INF/container.xml"))
		rootfile = next(el.get("full-path") for el in container.iter() if el.tag.endswith("rootfile"))
		opf = _safe_xml(archive.read(rootfile))
	except (zipfile.BadZipFile, KeyError, StopIteration, ElementTree.ParseError) as error:
		raise DocumentError("That EPUB file looks damaged, so I couldn't open it.") from error
	base = posixpath.dirname(rootfile)
	title = next((el.text for el in opf.iter() if el.tag.endswith("}title") and el.text), name)
	manifest = {el.get("id"): el.get("href") for el in opf.iter() if el.tag.endswith("}item")}
	spine = [el.get("idref") for el in opf.iter() if el.tag.endswith("}itemref")]
	chapters: list[Chapter] = []
	read: set[str] = set()
	unpacked = 0
	for idref in spine[:2000]:
		href = manifest.get(idref)
		if not href:
			continue
		path = posixpath.normpath(posixpath.join(base, href))
		if path in read:
			continue  # a spine that lists one file many times reads it once
		read.add(path)
		try:
			raw = archive.read(path)
		except KeyError:
			continue
		unpacked += len(raw)
		if unpacked > MAX_UNPACKED:
			raise DocumentError("That EPUB is too large to read.")
		markup = raw.decode("utf-8", "replace")
		blocks = html_blocks(markup)
		heading = next((text for kind, text in blocks if kind == "h"), "")
		paragraphs = [text for kind, text in blocks if not (kind == "h" and text == heading)]
		if paragraphs:
			chapters.append(Chapter(heading or f"Chapter {len(chapters) + 1}", paragraphs))
	return title.strip(), chapters


# ---------------------------------------------------------------- Word, PowerPoint, Excel (zipped XML; no extra library)


def _office(data: bytes, kind: str) -> zipfile.ZipFile:
	try:
		archive = zipfile.ZipFile(io.BytesIO(data))
	except zipfile.BadZipFile as error:
		# A password-protected Office file is not a zip at all.
		raise DocumentError(f"That {kind} file is damaged or password-protected, so I couldn't open it.") from error
	if sum(info.file_size for info in archive.infolist()) > MAX_UNPACKED:
		raise DocumentError(f"That {kind} file is too large to read.")
	return archive


def _part(archive: zipfile.ZipFile, path: str) -> ElementTree.Element | None:
	try:
		return _safe_xml(archive.read(path))
	except KeyError:
		return None


def _tag(element: ElementTree.Element) -> str:
	return element.tag.rsplit("}", 1)[-1]


def _attr(element: ElementTree.Element, name: str) -> str:
	return next((value for key, value in element.attrib.items() if key.rsplit("}", 1)[-1] == name), "")


def _run_text(paragraph: ElementTree.Element) -> str:
	pieces = []
	for element in paragraph.iter():
		if _tag(element) == "t" and element.text:
			pieces.append(element.text)
		elif _tag(element) in ("tab", "br"):
			pieces.append(" ")
	return re.sub(r"\s+", " ", "".join(pieces)).strip()


def _linked(archive: zipfile.ZipFile, part: str) -> dict[str, str]:
	"""Relationship id -> path inside the archive, for `part`."""
	folder, name = posixpath.split(part)
	rels = _part(archive, posixpath.join(folder, "_rels", f"{name}.rels"))
	if rels is None:
		return {}
	out = {}
	for relation in rels:
		target = relation.get("Target", "")
		out[relation.get("Id", "")] = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
	return out


def _docx(name: str, data: bytes) -> list[Chapter]:
	body = _part(_office(data, "Word"), "word/document.xml")
	if body is None:
		raise DocumentError("That Word file looks damaged, so I couldn't open it.")
	chapters = [Chapter(name)]
	for paragraph in (element for element in body.iter() if _tag(element) == "p"):
		text = _run_text(paragraph)
		if not text:
			continue
		heading = any(_tag(el) == "pStyle" and re.match(r"(?i)(heading ?[12]|title)$", _attr(el, "val")) for el in paragraph.iter())
		if heading:
			chapters.append(Chapter(text))
		else:
			chapters[-1].paragraphs.append(text)
	return chapters


def _pptx(data: bytes) -> list[Chapter]:
	archive = _office(data, "PowerPoint")
	presentation = _part(archive, "ppt/presentation.xml")
	if presentation is None:
		raise DocumentError("That PowerPoint file looks damaged, so I couldn't open it.")
	links = _linked(archive, "ppt/presentation.xml")
	chapters = []
	# The order slides are shown in, which need not be the order of their file names.
	for number, entry in enumerate((el for el in presentation.iter() if _tag(el) == "sldId"), 1):
		relation = next((value for key, value in entry.attrib.items() if key.endswith("}id")), "")
		slide = _part(archive, links.get(relation, ""))
		if slide is None:
			continue
		lines = [text for element in slide.iter() if _tag(element) == "p" and (text := _run_text(element))]
		if lines:
			chapters.append(Chapter(f"Slide {number}: {lines[0][:60]}", lines))
	return chapters


def _date_styles(archive: zipfile.ZipFile) -> set[int]:
	"""The cell style numbers whose numbers are really dates."""
	styles = _part(archive, "xl/styles.xml")
	if styles is None:
		return set()
	custom = {
		_attr(el, "numFmtId") for el in styles.iter()
		if _tag(el) == "numFmt" and re.search(r"[ymdh]", re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", _attr(el, "formatCode")), re.I)
	}
	dated = {str(n) for n in (*range(14, 23), *range(27, 37), *range(45, 48))} | custom
	cells = next((el for el in styles if _tag(el) == "cellXfs"), None)
	return {index for index, xf in enumerate(cells if cells is not None else []) if _attr(xf, "numFmtId") in dated}


def _cell(cell: ElementTree.Element, shared: list[str], dates: set[int]) -> str:
	kind = cell.get("t", "n")
	if kind == "inlineStr":
		return _run_text(cell)
	value = next((el.text or "" for el in cell if _tag(el) == "v"), "")
	if not value:
		return ""
	if kind == "s":
		return shared[int(value)] if value.isdigit() and int(value) < len(shared) else ""
	if kind == "b":
		return "yes" if value == "1" else "no"
	if kind == "n" and int(cell.get("s", "0") or 0) in dates:
		try:
			moment = datetime(1899, 12, 30) + timedelta(days=float(value))
		except (ValueError, OverflowError):
			return value
		return moment.strftime("%d %B %Y" if moment.time() == datetime.min.time() else "%d %B %Y %H:%M")
	if kind == "n":
		try:
			number = float(value)
		except ValueError:
			return value
		return str(int(number)) if number.is_integer() and abs(number) < 1e15 else f"{number:.10g}"
	return value


def _xlsx(data: bytes) -> list[Chapter]:
	"""Each sheet is a chapter and each row one line, with the column letter before each value so gaps aren't lost.
	A formula is read as the value the spreadsheet last calculated; nothing is recalculated here."""
	archive = _office(data, "Excel")
	workbook = _part(archive, "xl/workbook.xml")
	if workbook is None:
		raise DocumentError("That Excel file looks damaged, so I couldn't open it.")
	table = _part(archive, "xl/sharedStrings.xml")
	shared = [_run_text(item) for item in table if _tag(item) == "si"] if table is not None else []
	dates, links = _date_styles(archive), _linked(archive, "xl/workbook.xml")
	chapters = []
	for sheet in (el for el in workbook.iter() if _tag(el) == "sheet"):
		relation = next((value for key, value in sheet.attrib.items() if key.endswith("}id")), "")
		content = _part(archive, links.get(relation, ""))
		if content is None:
			continue
		lines = []
		for row in (el for el in content.iter() if _tag(el) == "row"):
			values = [
				f"{re.sub(r'[0-9]', '', cell.get('r', ''))} {text}".strip()
				for cell in row if _tag(cell) == "c" and (text := _cell(cell, shared, dates))
			]
			if values:
				lines.append(f"Row {row.get('r', len(lines) + 1)}: {'; '.join(values)}.")
			if len(lines) >= MAX_ROWS:
				lines.append(f"The sheet is longer than this; I stop after {MAX_ROWS} rows.")
				break
		if lines:
			chapters.append(Chapter(sheet.get("name") or f"Sheet {len(chapters) + 1}", lines))
	return chapters


# ---------------------------------------------------------------- PDF


def _pdf(name: str, data: bytes) -> list[Chapter]:
	try:
		from pypdf import PdfReader

		reader = PdfReader(io.BytesIO(data))
		if reader.is_encrypted:
			raise DocumentError("That PDF is password-protected, so I can't read it.")
		pages = [page.extract_text() or "" for page in reader.pages]
	except DocumentError:
		raise
	except Exception as error:  # noqa: BLE001 - pypdf raises many kinds for damaged files
		raise DocumentError("That PDF looks damaged, so I couldn't read it.") from error
	if not any(page.strip() for page in pages):
		raise DocumentError("That PDF has no readable text (it may be a scan). I won't guess what it says.")
	chapters = []
	step = 5  # a "chapter" is 5 pages when the PDF has no usable outline
	for start in range(0, len(pages), step):
		text = "\n\n".join(pages[start : start + step])
		paragraphs = [re.sub(r"\s*\n\s*", " ", block).strip() for block in re.split(r"\n\s*\n|(?<=[.!?])\n", text)]
		end = min(start + step, len(pages))
		chapters.append(Chapter(f"Pages {start + 1}–{end}" if end > start + 1 else f"Page {start + 1}", [p for p in paragraphs if p]))
	return chapters


# ---------------------------------------------------------------- entry points

READABLE = {".txt", ".md", ".markdown", ".epub", ".pdf", ".docx", ".pptx", ".xlsx"}


def parse_document(name: str, data: bytes, location: str = "") -> Document:
	stem, extension = posixpath.splitext(name.replace("\\", "/").rsplit("/", 1)[-1])
	extension = extension.lower()
	if extension not in READABLE:
		raise DocumentError("I can read PDF, Word, PowerPoint, Excel, EPUB, text and Markdown files.")
	title = stem
	if extension == ".epub":
		title, chapters = _epub(stem, data)
	elif extension == ".pdf":
		chapters = _pdf(stem, data)
	elif extension in (".docx", ".pptx", ".xlsx"):
		try:
			chapters = _docx(stem, data) if extension == ".docx" else _pptx(data) if extension == ".pptx" else _xlsx(data)
		except DocumentError:
			raise
		except (ElementTree.ParseError, zipfile.BadZipFile, KeyError, ValueError, OSError) as error:
			raise DocumentError("That file looks damaged, so I couldn't read it.") from error
	else:
		text = data.decode("utf-8-sig", "replace")
		chapters = _markdown(stem, text) if extension in (".md", ".markdown") else _plain(stem, text)
	chapters = _chapters(chapters)
	if not chapters:
		raise DocumentError("I didn't find any readable text in that file.")
	location = location or name
	return Document(doc_id_for("file", location), title or stem, "file", location, chapters)


SKIPPED_SECTIONS = {"see also", "references", "external links", "further reading", "notes", "bibliography", "sources", "citations", "footnotes"}


def parse_wikipedia_extract(title: str, extract: str) -> Document:
	chapters = [Chapter("Introduction", [])]
	skipping = False
	for block in re.split(r"\n\s*\n|\n(?===)", extract.replace("\r\n", "\n")):
		block = block.strip()
		if not block:
			continue
		heading = re.match(r"^(={2,6})\s*(.+?)\s*\1\s*(.*)$", block, re.S)
		if heading:
			name = heading.group(2).strip()
			skipping = name.lower() in SKIPPED_SECTIONS
			if not skipping:
				chapters.append(Chapter(name, []))
			block = heading.group(3).strip()
			if not block or skipping:
				continue
		if skipping:
			continue
		chapters[-1].paragraphs.extend(line.strip() for line in block.split("\n") if line.strip())
	chapters = _chapters(chapters)
	if not chapters:
		raise DocumentError(f"Wikipedia returned no text for {title}.")
	return Document(doc_id_for("wikipedia", title.lower()), title, "wikipedia", title, chapters)


def from_html_blocks(title: str, url: str, blocks: list[dict]) -> Document:
	"""An article extracted from a page in the Yuna browser (browser/article.js): headings start new chapters."""
	chapters = [Chapter(title, [])]
	for block in blocks:
		text = re.sub(r"\s+", " ", str(block.get("text", ""))).strip()
		if not text:
			continue
		if block.get("type") == "h":
			chapters.append(Chapter(text, []))
		else:
			chapters[-1].paragraphs.append(text)
	chapters = _chapters(chapters)
	if not chapters:
		raise DocumentError("I couldn't find an article on this page.")
	return Document(doc_id_for("web", url.split("#")[0]), title, "web", url, chapters)


STOPWORDS = set("the a an of to in on at for and or is are was were be by with what who why how when where which this that it its from as about me tell does do did".split())


def relevant_excerpt(question: str, paragraphs: list[str], budget: int = 9000) -> str:
	"""What fits of a long text for a question, for a local model with a small context: the whole text when it fits,
	otherwise the paragraphs sharing the most words with the question, kept in their original order."""
	whole = "\n\n".join(paragraphs)
	if len(whole) <= budget:
		return whole
	words = {w for w in re.findall(r"[\w']+", question.lower()) if w not in STOPWORDS and len(w) > 2}
	scored = sorted(range(len(paragraphs)), key=lambda i: (-len(words & set(re.findall(r"[\w']+", paragraphs[i].lower()))), i))
	chosen, used = [], 0
	for i in scored:
		cost = len(paragraphs[i]) + 2
		if used + cost > budget:
			continue
		chosen.append(i)
		used += cost
	return "\n\n".join(paragraphs[i] for i in sorted(chosen))
