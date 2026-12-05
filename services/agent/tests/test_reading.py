"""Phase 4: reading aloud. The agent holds the document and the position; the capsule speaks paragraph by paragraph and
reports what it finished. Position is saved locally after every paragraph."""

from yuna_agent.contracts import EventType
from yuna_agent.documents import Chapter, Document
from yuna_agent.events import EventBus
from yuna_agent.reading import Reader
from yuna_agent.store import Store


def book() -> Document:
	return Document("file_abc", "The Small Book", "file", "C:\\Books\\small.epub", [Chapter("One", ["a1", "a2", "a3"]), Chapter("Two", ["b1", "b2"])])


def setup(tmp_path):
	bus = EventBus()
	_, queue = bus.subscribe()
	store = Store(str(tmp_path), "")
	return Reader(bus, store), store, queue


def events(queue, kind=EventType.reading):
	out = []
	while not queue.empty():
		event = queue.get_nowait()
		if event.event_type == kind:
			out.append(event.payload)
	return out


def said(queue):
	return [p["text"] for p in events(queue, EventType.say)]


def test_start_sends_the_chapter_and_saves_the_position(tmp_path):
	reader, store, queue = setup(tmp_path)
	reader.start(book())
	start = events(queue)[-1]
	assert start["action"] == "start" and start["paragraphs"] == ["a1", "a2", "a3"] and start["index"] == 0 and start["total"] == 3
	assert "One" in start["title"]
	reader.progress("file_abc", 0, "spoken")
	reader.progress("file_abc", 1, "spoken")
	assert store.reading("file_abc")["paragraph"] == 2


def test_continue_reading_resumes_where_it_stopped(tmp_path):
	reader, store, queue = setup(tmp_path)
	reader.start(book())
	reader.progress("file_abc", 0, "spoken")
	reader.stop()
	reader2, _, queue2 = Reader(EventBus(), store), None, None
	bus = reader2.bus
	_, queue2 = bus.subscribe()
	reader2.start(book())  # same document again: picks up at paragraph 2
	assert events(queue2)[-1]["index"] == 1


def test_end_of_chapter_waits_for_continue_then_reads_the_next(tmp_path):
	reader, store, queue = setup(tmp_path)
	reader.start(book())
	for i in range(3):
		reader.progress("file_abc", i, "spoken")
	assert any("end of One" in s for s in said(queue))
	assert store.reading("file_abc")["chapter"] == 1 and store.reading("file_abc")["paragraph"] == 0
	reader.continue_reading()
	start = events(queue)[-1]
	assert start["paragraphs"] == ["b1", "b2"] and "Two" in start["title"]


def test_end_of_book(tmp_path):
	reader, store, queue = setup(tmp_path)
	reader.start(book(), chapter=1, index=0)
	reader.progress("file_abc", 0, "spoken")
	reader.progress("file_abc", 1, "spoken")
	assert any("end of The Small Book" in s for s in said(queue))
	assert store.reading("file_abc")["finished"] is True
	assert reader.active is None


def test_pause_resume_skip_back_and_stop(tmp_path):
	reader, _, queue = setup(tmp_path)
	reader.start(book())
	events(queue)
	reader.pause()
	assert events(queue)[-1]["action"] == "pause"
	reader.resume()
	assert events(queue)[-1] == {"action": "resume", "doc_id": "file_abc", "index": 0}
	reader.skip()
	assert events(queue)[-1] == {"action": "seek", "doc_id": "file_abc", "index": 1}
	reader.back()
	assert events(queue)[-1]["index"] == 0
	reader.stop()
	assert events(queue)[-1]["action"] == "stop" and reader.active is None


def test_progress_for_another_document_is_ignored(tmp_path):
	reader, store, _ = setup(tmp_path)
	reader.start(book())
	reader.progress("file_other", 2, "spoken")
	assert store.reading("file_abc")["paragraph"] == 0


def test_interrupted_marks_paused_without_moving(tmp_path):
	reader, store, _ = setup(tmp_path)
	reader.start(book())
	reader.progress("file_abc", 1, "interrupted")
	assert reader.active.paused is True
	assert store.reading("file_abc")["paragraph"] == 0


def test_current_chapter_text_for_questions(tmp_path):
	reader, _, _ = setup(tmp_path)
	reader.start(book(), chapter=1)
	assert reader.chapter_text() == "b1\n\nb2"
