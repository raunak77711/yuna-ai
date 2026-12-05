"""Reading aloud: one document at a time, chapter by chapter.

The agent holds the document and the position; the capsule speaks the chapter's paragraphs with the local voice and
reports each one it finished (`progress`). The position is saved locally after every paragraph, so "continue reading"
works after a restart. Pause, resume, skip, back and stop are plain events; nothing here calls a model.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .contracts import EventType
from .documents import Document

log = logging.getLogger("yuna.reading")

MAX_SENT = 400  # paragraphs per chapter window sent to the capsule; longer chapters continue in the next window


@dataclass
class Session:
	doc: Document
	chapter: int
	index: int
	paused: bool = False
	sent: tuple[int, int] = (-1, -1)  # (chapter, offset) of the paragraphs the capsule holds


class Reader:
	def __init__(self, bus, store) -> None:
		self.bus = bus
		self.store = store
		self.active: Session | None = None
		self.documents: dict[str, Document] = {}  # this run's parsed documents, so "continue" needs no re-download

	# ---- starting

	def start(self, doc: Document, chapter: int | None = None, index: int | None = None) -> str:
		"""Read `doc` from the given place, or from where it was left last time, or from the start."""
		self.documents[doc.doc_id] = doc
		saved = self.store.reading(doc.doc_id)
		if chapter is None and saved and not saved["finished"]:
			chapter, index = saved["chapter"], saved["paragraph"]
		chapter = min(max(chapter or 0, 0), len(doc.chapters) - 1)
		index = min(max(index or 0, 0), len(doc.chapters[chapter].paragraphs) - 1)
		self.active = Session(doc, chapter, index)
		self._save()
		self._send_window()
		resumed = saved is not None and not saved["finished"] and (chapter, index) != (0, 0)
		return f"{'Continuing' if resumed else 'Reading'} {doc.title}" + (f", {doc.chapters[chapter].title}" if len(doc.chapters) > 1 else "") + "."

	def _send_window(self) -> None:
		session = self.active
		if session is None:
			return
		paragraphs = session.doc.chapters[session.chapter].paragraphs
		offset = (session.index // MAX_SENT) * MAX_SENT
		session.sent = (session.chapter, offset)
		title = session.doc.title if len(session.doc.chapters) == 1 else f"{session.doc.title} · {session.doc.chapters[session.chapter].title}"
		self._emit(
			{
				"action": "start",
				"doc_id": session.doc.doc_id,
				"title": title,
				"paragraphs": paragraphs[offset : offset + MAX_SENT],
				"offset": offset,
				"index": session.index,
				"total": len(paragraphs),
			}
		)

	# ---- what the capsule reports

	def progress(self, doc_id: str, index: int, state: str) -> None:
		session = self.active
		if session is None or session.doc.doc_id != doc_id:
			return  # a report from an older reading
		paragraphs = session.doc.chapters[session.chapter].paragraphs
		if state == "interrupted":
			session.paused = True
			return
		if index != session.index:
			index = max(index, session.index)  # reports can only move forward
		session.index = index + 1
		if session.index < len(paragraphs):
			self._save()
			if session.index % MAX_SENT == 0:
				self._send_window()  # the next window of a very long chapter
			return
		# The chapter is done.
		if session.chapter + 1 < len(session.doc.chapters):
			finished_title = session.doc.chapters[session.chapter].title
			session.chapter += 1
			session.index = 0
			session.paused = True
			self._save()
			self._say(f"That's the end of {finished_title}. Say continue reading for {session.doc.chapters[session.chapter].title}.")
			self._emit({"action": "pause", "doc_id": doc_id})
		else:
			self.store.save_reading(session.doc.doc_id, session.doc.title, session.doc.source, session.doc.location, session.chapter, len(paragraphs) - 1, finished=True)
			self._say(f"That's the end of {session.doc.title}.")
			self._emit({"action": "stop", "doc_id": doc_id})
			self.active = None

	# ---- controls (voice or the reading card)

	def pause(self) -> bool:
		if self.active is None:
			return False
		self.active.paused = True
		self._emit({"action": "pause", "doc_id": self.active.doc.doc_id})
		return True

	def resume(self) -> bool:
		session = self.active
		if session is None:
			return False
		session.paused = False
		if session.sent != (session.chapter, (session.index // MAX_SENT) * MAX_SENT):
			self._send_window()  # a new chapter (or window) starts: send its paragraphs
		else:
			self._emit({"action": "resume", "doc_id": session.doc.doc_id, "index": session.index})
		return True

	def skip(self) -> bool:
		return self._seek(+1)

	def back(self) -> bool:
		return self._seek(-1)

	def _seek(self, delta: int) -> bool:
		session = self.active
		if session is None:
			return False
		paragraphs = session.doc.chapters[session.chapter].paragraphs
		session.index = min(max(session.index + delta, 0), len(paragraphs) - 1)
		session.paused = False
		self._save()
		self._emit({"action": "seek", "doc_id": session.doc.doc_id, "index": session.index})
		return True

	def next_chapter(self) -> bool:
		session = self.active
		if session is None or session.chapter + 1 >= len(session.doc.chapters):
			return False
		session.chapter += 1
		session.index = 0
		session.paused = False
		self._save()
		self._send_window()
		return True

	def continue_reading(self) -> str | None:
		"""'Continue reading': resume the open reading, or None when the caller must reopen the last saved document."""
		if self.active is not None:
			self.resume()
			return f"Continuing {self.active.doc.title}."
		return None

	def stop(self) -> bool:
		session = self.active
		if session is None:
			return False
		self._save()
		self._emit({"action": "stop", "doc_id": session.doc.doc_id})
		self.active = None
		return True

	# ---- for questions about what's being read

	def chapter_text(self) -> str:
		session = self.active
		return session.doc.text(session.chapter) if session else ""

	def describe(self) -> str:
		session = self.active
		if session is None:
			return "I'm not reading anything."
		paragraphs = session.doc.chapters[session.chapter].paragraphs
		where = f"{session.doc.chapters[session.chapter].title}, " if len(session.doc.chapters) > 1 else ""
		return f"Reading {session.doc.title}: {where}paragraph {min(session.index + 1, len(paragraphs))} of {len(paragraphs)}{' (paused)' if session.paused else ''}."

	# ---- internals

	def _save(self) -> None:
		session = self.active
		if session is not None:
			self.store.save_reading(session.doc.doc_id, session.doc.title, session.doc.source, session.doc.location, session.chapter, session.index)

	def _emit(self, payload: dict) -> None:
		self.bus.emit(EventType.reading, payload, source="assistant")

	def _say(self, text: str) -> None:
		self.bus.emit(EventType.say, {"text": text, "kind": "info"}, source="assistant")
