"""Phase 6: reminders. Times are understood in the owner's time zone; an ambiguous time is asked about, never guessed."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from yuna_agent.reminders import Ask, Parsed, next_occurrence, parse_reminder, spoken_time

KTM = ZoneInfo("Asia/Kathmandu")
NOW = datetime(2026, 12, 2, 14, 30, tzinfo=KTM)  # a Wednesday, 2:30 PM


def at(day, hour, minute=0):
	return datetime(2026, 12, day, hour, minute, tzinfo=KTM)


@pytest.mark.parametrize(
	("said", "text", "due", "recurrence"),
	[
		("remind me to call mom in 30 minutes", "call mom", at(2, 15, 0), ""),
		("remind me in 2 hours to take the medicine", "take the medicine", at(2, 16, 30), ""),
		("in an hour remind me to stretch", "stretch", at(2, 15, 30), ""),
		("remind me tomorrow at 10 am to submit the report", "submit the report", at(3, 10), ""),
		("remind me to pay rent tomorrow at 9:15 pm", "pay rent", at(3, 21, 15), ""),
		("remind me at 5 pm to leave", "leave", at(2, 17), ""),
		("remind me at 1 pm to eat", "eat", at(3, 13), ""),  # already past today: the next 1 PM
		("remind me at 17:45 to check the oven", "check the oven", at(2, 17, 45), ""),
		("remind me on friday at 3 pm to call the bank", "call the bank", at(4, 15), ""),
		("remind me tonight at 8 to water the plants", "water the plants", at(2, 20), ""),
		("remind me tomorrow morning at 7 to run", "run", at(3, 7), ""),
		("remind me at noon to have lunch", "have lunch", at(3, 12), ""),
		("remind me every monday at 9 am to send the report", "send the report", at(7, 9), "weekly:0"),
		("remind me every day at 8 pm to read", "read", at(2, 20), "daily"),
		("remind me every weekday at 7:30 am to wake up", "wake up", at(3, 7, 30), "weekdays"),
		("set a reminder for 6 pm to call dad", "call dad", at(2, 18), ""),
		("remind me about the meeting at 4 pm", "the meeting", at(2, 16), ""),
	],
)
def test_understood_reminders(said, text, due, recurrence):
	parsed = parse_reminder(said, NOW)
	assert isinstance(parsed, Parsed), parsed
	assert (parsed.text, parsed.due, parsed.recurrence) == (text, due, recurrence)


@pytest.mark.parametrize(
	("said", "question"),
	[
		("remind me at 5 to leave", "morning or"),  # 5 AM or 5 PM?
		("remind me every day at 8 to read", "morning or"),
		("remind me tomorrow to call the bank", "what time"),
		("remind me on friday to pay", "what time"),
		("remind me to call mom", "when"),
		("remind me in 30 minutes", "what should"),
	],
)
def test_ambiguous_reminders_are_asked_about(said, question):
	parsed = parse_reminder(said, NOW)
	assert isinstance(parsed, Ask), parsed
	assert question in parsed.question.lower()


def test_an_answer_completes_the_question():
	asked = parse_reminder("remind me at 5 to leave", NOW)
	done = parse_reminder("in the evening", NOW, pending=asked)
	assert isinstance(done, Parsed) and (done.text, done.due) == ("leave", at(2, 17))
	asked = parse_reminder("remind me tomorrow to call the bank", NOW)
	done = parse_reminder("10 am", NOW, pending=asked)
	assert isinstance(done, Parsed) and (done.text, done.due) == ("call the bank", at(3, 10))
	asked = parse_reminder("remind me to call mom", NOW)
	done = parse_reminder("in 10 minutes", NOW, pending=asked)
	assert isinstance(done, Parsed) and done.due == at(2, 14, 40)


def test_recurrence_moves_to_the_next_future_occurrence():
	assert next_occurrence(at(2, 20), "daily", at(2, 20, 1)) == at(3, 20)
	assert next_occurrence(at(2, 20), "daily", at(5, 9)) == at(5, 20)  # missed days are skipped, not replayed
	assert next_occurrence(at(7, 9), "weekly:0", at(7, 9)) == at(14, 9)
	assert next_occurrence(at(4, 7), "weekdays", at(4, 7)) == at(7, 7)  # Friday -> Monday


def test_spoken_time_is_relative_to_today():
	assert spoken_time(at(2, 17), NOW) == "today at 5 PM"
	assert spoken_time(at(3, 9, 15), NOW) == "tomorrow at 9:15 AM"
	assert spoken_time(at(4, 15), NOW) == "Friday at 3 PM"
	assert spoken_time(at(20, 12), NOW) == "Sunday 20 December at 12 PM"


# ---------------------------------------------------------------- through the assistant and the scheduler

from test_assistant import KEY, FakeShell  # noqa: E402
from yuna_agent.assistant import Assistant, route_locally  # noqa: E402
from yuna_agent.contracts import EventType  # noqa: E402
from yuna_agent.desktop import DesktopBridge  # noqa: E402
from yuna_agent.events import EventBus  # noqa: E402
from yuna_agent.reminders import ReminderScheduler  # noqa: E402
from yuna_agent.store import Store  # noqa: E402


class Yes:
	def __init__(self, answer=True):
		self.answer = answer
		self.asked: list[str] = []

	async def ask(self, kind, title, details, danger=False):
		self.asked.append(title)
		return self.answer


def make(tmp_path, now=NOW):
	bus = EventBus()
	bridge = DesktopBridge(bus)
	bridge.hello("test")
	store = Store(str(tmp_path), KEY)
	assistant = Assistant(bus, controller=None, desktop=bridge, brain=None, store=store, browser=None)
	assistant.reminders.clock = lambda: now
	assistant.confirmations = Yes()
	FakeShell(bus, bridge, {})
	_, queue = bus.subscribe()
	return assistant, store, bus, bridge, queue


@pytest.mark.parametrize(
	("said", "tool"),
	[
		("Remind me to call mom in 30 minutes", "set_reminder"),
		("in an hour remind me to stretch", "set_reminder"),
		("set a reminder for 6 pm to call dad", "set_reminder"),
		("what are my reminders", "list_reminders"),
		("do I have any reminders", "list_reminders"),
		("delete the reminder about rent", "delete_reminder"),
		("cancel my reminders", "delete_reminder"),
	],
)
def test_reminder_phrases_route_locally(said, tool):
	assert route_locally(said)[0] == tool


async def test_set_reminder_is_saved_sealed_and_read_back(tmp_path):
	assistant, store, *_ = make(tmp_path)
	result = await assistant.run_tool("set_reminder", {"request": "remind me at 5 pm to leave"})
	assert result["ok"] and result["say"] == "OK, I'll remind you today at 5 PM: leave."
	saved = store.reminders()[0]
	assert saved["text"] == "leave" and saved["due_at"] == int(at(2, 17).timestamp() * 1000) and saved["timezone"] == "Asia/Kathmandu"
	raw = store._db.execute("SELECT text FROM reminders").fetchone()[0]
	assert b"leave" not in bytes(raw)  # sealed at rest


async def test_ambiguous_time_is_asked_then_the_answer_sets_it(tmp_path):
	assistant, store, *_ = make(tmp_path)
	asked = await assistant.run_tool("set_reminder", {"request": "remind me at 5 to leave"})
	assert "morning or" in asked["say"] and store.reminders() == []
	await assistant.handle("in the evening")
	assert store.reminders()[0]["due_at"] == int(at(2, 17).timestamp() * 1000)


async def test_another_command_drops_the_question(tmp_path):
	assistant, store, *_ = make(tmp_path)
	await assistant.run_tool("set_reminder", {"request": "remind me tomorrow to call the bank"})
	await assistant.handle("never mind")
	assert assistant.reminders.pending is None and store.reminders() == []


async def test_list_and_delete_by_voice(tmp_path):
	assistant, store, *_ = make(tmp_path)
	await assistant.run_tool("set_reminder", {"request": "remind me at 5 pm to leave"})
	await assistant.run_tool("set_reminder", {"request": "remind me tomorrow at 9 am to pay rent"})
	listed = await assistant.run_tool("list_reminders", {})
	assert listed["say"] == "You have 2 reminders: leave, today at 5 PM; pay rent, tomorrow at 9 AM."
	deleted = await assistant.run_tool("delete_reminder", {"which": "rent"})
	assert deleted["ok"] and [r["text"] for r in store.reminders()] == ["leave"]
	assert "pay rent" in assistant.confirmations.asked[0]


async def test_delete_needs_a_yes(tmp_path):
	assistant, store, *_ = make(tmp_path)
	await assistant.run_tool("set_reminder", {"request": "remind me at 5 pm to leave"})
	assistant.confirmations = Yes(False)
	result = await assistant.run_tool("delete_reminder", {"which": "all"})
	assert result["ok"] is False and len(store.reminders()) == 1


async def test_scheduler_fires_once_and_repeats_move_on(tmp_path):
	assistant, store, bus, bridge, queue = make(tmp_path)
	await assistant.run_tool("set_reminder", {"request": "remind me at 5 pm to leave"})
	await assistant.run_tool("set_reminder", {"request": "remind me every day at 8 pm to read"})
	scheduler = ReminderScheduler(store, bus, bridge, "Asia/Kathmandu")
	while not queue.empty():
		queue.get_nowait()
	five = int(at(2, 17, 0).timestamp() * 1000)
	assert [r["text"] for r in scheduler.tick(five)] == ["leave"]
	assert scheduler.tick(five + 1000) == []  # fired once
	events = []
	while not queue.empty():
		events.append(queue.get_nowait())
	assert any(e.event_type == EventType.reminder and e.payload["text"] == "leave" and not e.payload["late"] for e in events)
	assert any(e.event_type == EventType.say and "leave" in e.payload["text"] for e in events)
	nine = int(at(2, 21).timestamp() * 1000)
	assert [r["text"] for r in scheduler.tick(nine)] == ["read"]
	assert store.reminders()[0]["due_at"] == int(at(3, 20).timestamp() * 1000)


async def test_missed_reminders_wait_for_the_app_and_arrive_late(tmp_path):
	assistant, store, bus, bridge, queue = make(tmp_path)
	await assistant.run_tool("set_reminder", {"request": "remind me at 5 pm to leave"})
	class Shell:
		available = False

	shell = Shell()
	scheduler = ReminderScheduler(store, bus, shell, "Asia/Kathmandu")
	late = int(at(2, 19).timestamp() * 1000)
	assert scheduler.tick(late) == []
	shell.available = True
	while not queue.empty():
		queue.get_nowait()
	assert [r["text"] for r in scheduler.tick(late)] == ["leave"]
	events = []
	while not queue.empty():
		events.append(queue.get_nowait())
	assert any(e.event_type == EventType.reminder and e.payload["late"] for e in events)


async def test_audit_records_argument_names_not_what_was_said(tmp_path):
	assistant, store, *_ = make(tmp_path)
	await assistant.run_tool("set_reminder", {"request": "remind me at 5 pm to see Dr Sharma about my tests"})
	await assistant.run_tool("delete_reminder", {"which": "sharma"})
	for entry in store.audit():
		assert "sharma" not in entry["summary"].lower() and "tests" not in entry["summary"]
	assert {e["summary"] for e in store.audit()} == {"request", "which"}
