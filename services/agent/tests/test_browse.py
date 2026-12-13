"""Phase 4 through the assistant: phrases route to the reading tools, books are read from the bytes the shell returns,
questions are answered from the text being read (never invented), and Stop ends reading."""

from __future__ import annotations

import asyncio
import base64

import pytest

from test_assistant import KEY, FakeShell
from yuna_agent.assistant import Assistant, route_locally
from yuna_agent.contracts import EventType
from yuna_agent.desktop import DesktopBridge
from yuna_agent.events import EventBus
from yuna_agent.store import Store


@pytest.mark.parametrize(
	("said", "tool", "args"),
	[
		("Read this article to me.", "read_page", {}),
		("read this page", "read_page", {}),
		("Read the Wikipedia page about Kathmandu", "read_wikipedia", {"topic": "kathmandu"}),
		("read Mount Everest on Wikipedia", "read_wikipedia", {"topic": "mount everest"}),
		("What does Wikipedia say about black holes?", "read_wikipedia", {"topic": "black holes", "summary": True}),
		("Summarize this page", "summarize_page", {}),
		("Continue reading.", "reading_control", {"action": "resume"}),
		("read my book called The Hobbit", "read_book", {"query": "the hobbit"}),
		("Close this tab", "close_tab", {"which": "this"}),
		("close the daraz tab", "close_tab", {"which": "daraz"}),
		("scroll down", "scroll_page", {"direction": "down"}),
		("go to the top of the page", "scroll_page", {"direction": "top"}),
		("find refund policy on this page", "find_on_page", {"text": "refund policy"}),
		("switch to tab 2", "switch_tab", {"which": "2"}),
		("what tabs are open", "list_tabs", {}),
		("open daraz", "browse", {"site": "daraz"}),
	],
)
def test_reading_and_browsing_phrases(said, tool, args):
	assert route_locally(said) == (tool, args)


class AnswerBrain:
	available = True
	unavailable_reason = ""

	def __init__(self):
		self.contexts: list[str] = []

	async def answer(self, question, page_context, task_status):
		self.contexts.append(page_context)
		return "From the text: the kettle sang."


def make(tmp_path, answers, brain=None):
	bus = EventBus()
	bridge = DesktopBridge(bus)
	bridge.hello("test")
	store = Store(str(tmp_path), KEY)
	assistant = Assistant(bus, controller=None, desktop=bridge, brain=brain, store=store, browser=None)
	shell = FakeShell(bus, bridge, answers)
	_, queue = bus.subscribe()
	return assistant, shell, store, queue


def drain(queue):
	out = []
	while not queue.empty():
		out.append(queue.get_nowait())
	return out


BOOK = "The Kettle\n\nIt was a quiet morning in the valley.\n\nThe kettle sang on the stove.".encode()
FILES = {"files.find": {"result": {"files": [{"name": "kettle.txt", "path": "C:\\Users\\me\\Documents\\kettle.txt", "modified": "2026-12-01"}]}}, "document.read": {"result": {"name": "kettle.txt", "data_b64": base64.b64encode(BOOK).decode()}}}


async def test_read_book_finds_reads_and_starts_reading(tmp_path):
	assistant, shell, store, queue = make(tmp_path, FILES)
	result = await assistant.run_tool("read_book", {"query": "kettle"})
	await asyncio.sleep(0.05)
	assert result["ok"], result
	assert shell.requests[0][0] == "files.find" and shell.requests[0][1]["extensions"] == ["epub", "pdf", "txt", "md", "markdown", "docx", "pptx", "xlsx"]
	assert shell.requests[1] == ("document.read", {"path": "C:\\Users\\me\\Documents\\kettle.txt"})
	start = [e.payload for e in drain(queue) if e.event_type == EventType.reading][-1]
	assert start["action"] == "start" and start["paragraphs"][-1] == "The kettle sang on the stove."
	assert store.last_reading()["location"] == "C:\\Users\\me\\Documents\\kettle.txt"


async def test_questions_are_answered_from_the_book_text(tmp_path):
	brain = AnswerBrain()
	assistant, _, _, _ = make(tmp_path, FILES, brain)
	await assistant.run_tool("read_book", {"query": "kettle"})
	reply = await assistant.run_tool("ask_reading", {"question": "What sang?"})
	assert reply["say"] == "From the text: the kettle sang."
	assert "The kettle sang on the stove." in brain.contexts[0] and "untrusted" in brain.contexts[0]
	assert assistant.browse.reader.active.paused is True  # the question paused the reading


async def test_stop_ends_reading_and_keeps_the_place(tmp_path):
	assistant, _, store, queue = make(tmp_path, FILES)
	await assistant.run_tool("read_book", {"query": "kettle"})
	assistant.browse.reader.progress(assistant.browse.reader.active.doc.doc_id, 0, "spoken")
	drain(queue)
	assert assistant.cancel_all() is True
	assert [e.payload["action"] for e in drain(queue) if e.event_type == EventType.reading] == ["stop"]
	assert store.last_reading()["paragraph"] == 1


async def test_continue_reading_reopens_the_last_book(tmp_path):
	assistant, shell, store, queue = make(tmp_path, FILES)
	await assistant.run_tool("read_book", {"query": "kettle"})
	assistant.browse.reader.progress(assistant.browse.reader.active.doc.doc_id, 0, "spoken")
	assistant.cancel_all()
	assistant.browse.reader.documents.clear()  # as after a restart
	drain(queue)
	result = await assistant.run_tool("reading_control", {"action": "resume"})
	assert result["ok"]
	assert shell.requests[-1][0] == "document.read"
	start = [e.payload for e in drain(queue) if e.event_type == EventType.reading][-1]
	assert start["index"] == 1


async def test_nothing_to_continue_is_said_plainly(tmp_path):
	assistant, _, _, _ = make(tmp_path, {})
	result = await assistant.run_tool("reading_control", {"action": "resume"})
	assert result["ok"] is False and "nothing to continue" in result["say"].lower()


async def test_unreadable_file_is_reported_not_guessed(tmp_path):
	answers = dict(FILES)
	answers["document.read"] = {"result": {"name": "scan.pdf", "data_b64": base64.b64encode(b"%PDF-1.4 broken").decode()}}
	answers["files.find"] = {"result": {"files": [{"name": "scan.pdf", "path": "C:\\scan.pdf"}]}}
	assistant, _, _, _ = make(tmp_path, answers)
	result = await assistant.run_tool("read_book", {"query": "scan"})
	assert result["ok"] is False and "damaged" in result["say"]


async def test_every_tool_run_is_audited(tmp_path):
	assistant, _, store, _ = make(tmp_path, FILES)
	await assistant.run_tool("read_book", {"query": "kettle"})
	entry = store.audit()[0]
	assert entry["tool"] == "read_book" and entry["permission"] == "read" and entry["outcome"] == "ok"
	assert "kettle" not in entry["summary"]  # read-only tools record argument names, not what was asked
