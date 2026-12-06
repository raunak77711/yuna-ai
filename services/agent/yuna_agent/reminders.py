"""Reminders: understanding when, and delivering on time.

`parse_reminder` turns "remind me tomorrow at 10 am to submit the report" into text + a time in the owner's time zone,
or into a question when the time is ambiguous ("at 5": morning or evening?) or missing. It never guesses. The
scheduler fires due reminders only while the desktop app is connected, so a reminder that came due while Yuna was off
is delivered (marked late) when she starts. Repeating reminders move to their next future time; missed repeats are
skipped, not replayed one by one.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .contracts import EventType

log = logging.getLogger("yuna.reminders")

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45, "forty-five": 45}
TRIGGER = re.compile(r"\b(?:remind me|set (?:a |me a )?reminder(?: for me)?|create (?:a )?reminder|add (?:a )?reminder)\b")
RELATIVE = re.compile(r"\bin (?P<n>\d+|half an?|an?|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty[ -]five) (?P<unit>minutes?|mins?|hours?|hrs?|days?)\b|\bin half an hour\b")
EVERY = re.compile(r"\bevery (?P<what>day|morning|evening|night|weekday|" + "|".join(WEEKDAYS) + r")\b|\bdaily\b")
DAY = re.compile(r"\b(?P<day>today|tonight|tomorrow|(?:on )?(?:" + "|".join(WEEKDAYS) + r"))\b")
PART = re.compile(r"\b(?:in the |this |tomorrow )?(?P<part>morning|afternoon|evening|night)\b")
CLOCK = re.compile(r"\b(?:at |for |by )?(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>a\.?m\.?|p\.?m\.?)(?=\W|$)|\b(?:at |for |by )(?P<h2>\d{1,2})(?::(?P<m2>\d{2}))?\b|\b(?:at |for |by )?(?P<word>noon|midday|midnight)\b")
PM_PARTS = {"afternoon", "evening", "night"}


@dataclass
class Parsed:
	text: str
	due: datetime
	recurrence: str = ""  # "", "daily", "weekdays" or "weekly:<0-6>" (Monday = 0)


@dataclass
class Ask:
	question: str
	utterance: str
	missing: str  # "meridiem", "time", "when" or "text"
	hour: int = 0


@dataclass
class _Clock:
	hour: int
	minute: int
	meridiem: str = ""  # "am", "pm" or "" (unknown)
	exact: bool = False  # 24-hour, noon or midnight: needs no am/pm


def _number(word: str) -> float:
	if word.startswith("half"):
		return 0.5
	return float(word) if word.isdigit() else float(NUMBER_WORDS.get(word, 1))


def _clean(text: str) -> str:
	text = text.lower().strip().rstrip(".!?")
	return re.sub(r"\s+", " ", text)


def parse_reminder(utterance: str, now: datetime, pending: Ask | None = None) -> Parsed | Ask:
	if pending is not None:
		answer = _clean(utterance)
		if pending.missing == "meridiem":
			if re.search(r"\b(morning|am|a\.m)\b", answer):
				return _parse(pending.utterance, now, force="am")
			if re.search(r"\b(afternoon|evening|night|tonight|pm|p\.m)\b", answer):
				return _parse(pending.utterance, now, force="pm")
		if pending.missing == "text":
			answer = re.sub(r"^(to|about|that) ", "", answer)
			return _parse(f"{pending.utterance} to {answer}", now)
		return _parse(f"{pending.utterance} {answer}", now)
	return _parse(utterance, now)


def _parse(utterance: str, now: datetime, force: str = "") -> Parsed | Ask:
	said = _clean(utterance)
	rest = TRIGGER.sub(" ", said)
	delta = None
	if (m := RELATIVE.search(rest)) is not None:
		amount = 0.5 if m.group(0) == "in half an hour" else _number(m.group("n"))
		unit = "hours" if m.group(0) == "in half an hour" else m.group("unit")
		delta = timedelta(minutes=amount) if unit.startswith("min") else timedelta(hours=amount) if unit.startswith(("hour", "hr")) else timedelta(days=amount)
		rest = rest.replace(m.group(0), " ")
	recurrence, every_part = "", ""
	if (m := EVERY.search(rest)) is not None:
		what = m.group("what") or "day"
		if what in WEEKDAYS:
			recurrence = f"weekly:{WEEKDAYS.index(what)}"
		elif what == "weekday":
			recurrence = "weekdays"
		else:
			recurrence, every_part = "daily", (what if what != "day" else "")
		rest = rest.replace(m.group(0), " ")
	day = ""
	if (m := DAY.search(rest)) is not None:
		day = m.group("day").removeprefix("on ")
		rest = rest[: m.start()] + " " + rest[m.end() :]
	part = every_part or ("night" if day == "tonight" else "")
	if (m := PART.search(rest)) is not None:
		part = m.group("part")
		rest = rest[: m.start()] + " " + rest[m.end() :]
	clock = None
	if (m := CLOCK.search(rest)) is not None:
		clock = _clock(m)
		rest = rest[: m.start()] + " " + rest[m.end() :]
	text = re.sub(r"\s+", " ", rest).strip(" ,")
	text = re.sub(r"^(?:please |me )?(?:to |about |that |for )", "", text).strip(" ,")
	text = re.sub(r"^(?:i (?:have|need) to |i should )", "", text).strip(" ,")

	if not text:
		return Ask("What should I remind you about?", said, "text")
	if delta is not None:
		return Parsed(text, (now + delta).replace(second=0, microsecond=0), "")
	if clock is None:
		if day or recurrence:
			when = {"tonight": "tonight", "today": "today", "tomorrow": "tomorrow"}.get(day, f"on {day.title()}" if day else "")
			return Ask(f"What time {when}?".replace("  ", " ").replace(" ?", "?"), said, "time")
		return Ask("When should I remind you? For example, in 30 minutes, or tomorrow at 10 AM.", said, "when")
	meridiem = force or clock.meridiem or ("pm" if part in PM_PARTS else "am" if part == "morning" else "")
	hour = clock.hour
	if not clock.exact:
		if not meridiem:
			return Ask(f"Is that {hour} in the morning or {hour} in the evening?", said, "meridiem", hour)
		hour = hour % 12 + (12 if meridiem == "pm" else 0)
	due = _first(now, day, recurrence, hour, clock.minute)
	return Parsed(text, due, recurrence)


def _clock(m: re.Match) -> _Clock:
	if m.group("word"):
		return _Clock(0 if m.group("word") == "midnight" else 12, 0, exact=True)
	hour = int(m.group("h") or m.group("h2"))
	minute_text = m.group("m") or m.group("m2")
	minute = int(minute_text or 0)
	ap = (m.group("ap") or "").replace(".", "")
	exact = not ap and (hour >= 13 or hour == 0 or bool(m.group("h2") and m.group("h2").startswith("0") and minute_text))
	return _Clock(min(hour, 23), min(minute, 59), ap, exact)


def _first(now: datetime, day: str, recurrence: str, hour: int, minute: int) -> datetime:
	today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
	if recurrence:
		start = today - timedelta(days=1)
		return next_occurrence(start, recurrence, now)
	if day == "tomorrow":
		return today + timedelta(days=1)
	if day in WEEKDAYS:
		ahead = (WEEKDAYS.index(day) - now.weekday()) % 7
		due = today + timedelta(days=ahead)
		return due if due > now else due + timedelta(days=7)
	return today if today > now else today + timedelta(days=1)


def next_occurrence(due: datetime, recurrence: str, after: datetime) -> datetime:
	"""The first time strictly after `after` on which a repeating reminder (last due at `due`) falls."""
	candidate = due
	for _ in range(800):
		candidate = candidate + timedelta(days=1)
		if candidate <= after:
			continue
		if recurrence == "daily":
			return candidate
		if recurrence == "weekdays" and candidate.weekday() < 5:
			return candidate
		if recurrence.startswith("weekly:") and candidate.weekday() == int(recurrence.split(":")[1]):
			return candidate
	raise ValueError(f"unknown recurrence {recurrence}")


def spoken_time(due: datetime, now: datetime) -> str:
	clock = due.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
	days = (due.date() - now.date()).days
	if days == 0:
		return f"today at {clock}"
	if days == 1:
		return f"tomorrow at {clock}"
	if 1 < days < 7:
		return f"{due.strftime('%A')} at {clock}"
	return f"{due.strftime('%A')} {due.day} {due.strftime('%B')} at {clock}"


def spoken_recurrence(recurrence: str) -> str:
	if recurrence == "daily":
		return "every day"
	if recurrence == "weekdays":
		return "every weekday"
	if recurrence.startswith("weekly:"):
		return "every " + WEEKDAYS[int(recurrence.split(":")[1])].title()
	return ""


# ---------------------------------------------------------------- the scheduler


@dataclass
class ReminderScheduler:
	"""Fires due reminders: an event for the shell (Windows notification + spoken), then marks them done or moves a repeat
	to its next time. Only while the shell is connected; otherwise they wait and are delivered late, once."""

	store: object
	bus: object
	desktop: object
	timezone: str = "Asia/Kathmandu"
	interval_s: float = 10.0
	_task: asyncio.Task | None = field(default=None, repr=False)

	@property
	def tz(self) -> ZoneInfo:
		return ZoneInfo(self.timezone)

	def now(self) -> datetime:
		return datetime.now(self.tz)

	def start(self) -> None:
		if self._task is None or self._task.done():
			self._task = asyncio.create_task(self._run())

	async def stop(self) -> None:
		if self._task is not None:
			self._task.cancel()
			try:
				await self._task
			except asyncio.CancelledError:
				pass

	async def _run(self) -> None:
		while True:
			try:
				self.tick()
			except Exception:  # noqa: BLE001 - one bad row must not stop every later reminder
				log.exception("reminder tick failed")
			await asyncio.sleep(self.interval_s)

	def tick(self, now_ms: int | None = None) -> list[dict]:
		if not getattr(self.desktop, "available", False):
			return []  # nobody to show it to: it stays due and is delivered when Yuna's window is back
		now_ms = now_ms or int(time.time() * 1000)
		fired = []
		for reminder in self.store.due_reminders(now_ms):
			late = now_ms - reminder["due_at"] > 2 * 60_000
			self.bus.emit(EventType.reminder, {"reminder_id": reminder["reminder_id"], "text": reminder["text"], "due_at": reminder["due_at"], "late": late}, source="assistant")
			said = f"Reminder{' (from earlier)' if late else ''}: {reminder['text']}."
			self.bus.emit(EventType.say, {"text": said, "kind": "info"}, source="assistant")
			if reminder["recurrence"]:
				tz = ZoneInfo(reminder["timezone"] or self.timezone)
				due = datetime.fromtimestamp(reminder["due_at"] / 1000, tz)
				following = next_occurrence(due, reminder["recurrence"], datetime.fromtimestamp(now_ms / 1000, tz))
				self.store.update_reminder(reminder["reminder_id"], due_at=int(following.timestamp() * 1000), last_fired_at=now_ms)
			else:
				self.store.update_reminder(reminder["reminder_id"], status="done", last_fired_at=now_ms)
			fired.append(reminder)
		return fired


# ---------------------------------------------------------------- voice: set, list, delete


class ReminderSkill:
	PENDING_TTL_S = 120

	def __init__(self, assistant, timezone: str = "Asia/Kathmandu") -> None:
		self.a = assistant
		self.timezone = timezone
		self.clock = lambda: datetime.now(ZoneInfo(self.timezone))
		self.pending: Ask | None = None  # a question Yuna asked about a reminder ("morning or evening?")
		self._pending_at = 0.0

	def _ms(self, due: datetime) -> int:
		return int(due.timestamp() * 1000)

	def _local(self, due_ms: int) -> datetime:
		return datetime.fromtimestamp(due_ms / 1000, ZoneInfo(self.timezone))

	def awaiting_answer(self) -> bool:
		if self.pending and time.monotonic() - self._pending_at > self.PENDING_TTL_S:
			self.pending = None
		return self.pending is not None

	async def set_reminder(self, request: str, answer: bool = False) -> dict:
		now = self.clock()
		parsed = parse_reminder(request, now, pending=self.pending if answer else None)
		if isinstance(parsed, Ask):
			self.pending, self._pending_at = parsed, time.monotonic()
			return {"ok": True, "say": parsed.question, "question": True}
		self.pending = None
		saved = self.a.store.add_reminder(parsed.text, self._ms(parsed.due), parsed.recurrence, self.timezone)  # read back
		when = spoken_time(self._local(saved["due_at"]), now)
		repeat = spoken_recurrence(saved["recurrence"])
		return {"ok": True, "say": f"OK, I'll remind you {when}{', then ' + repeat if repeat else ''}: {saved['text']}.", "reminder_id": saved["reminder_id"]}

	def drop_question(self) -> None:
		self.pending = None

	def _describe(self, reminder: dict, now: datetime) -> str:
		repeat = spoken_recurrence(reminder["recurrence"])
		return f"{reminder['text']}, {spoken_time(self._local(reminder['due_at']), now)}" + (f" ({repeat})" if repeat else "")

	async def list_reminders(self) -> dict:
		reminders = self.a.store.reminders()
		now = self.clock()
		if not reminders:
			return {"ok": True, "say": "You have no reminders.", "reminders": []}
		shown = "; ".join(self._describe(r, now) for r in reminders[:5])
		more = f" And {len(reminders) - 5} more in Settings → Reminders." if len(reminders) > 5 else ""
		count = f"{len(reminders)} reminder{'s' if len(reminders) != 1 else ''}"
		return {"ok": True, "say": f"You have {count}: {shown}.{more}", "reminders": [{"text": r["text"], "due_at": r["due_at"]} for r in reminders]}

	async def delete_reminder(self, which: str) -> dict:
		reminders = self.a.store.reminders()
		which = which.strip().lower()
		if which in ("all", "all of them", "every", "everything", "my reminders", "reminders", ""):
			chosen = reminders
		else:
			words = set(re.findall(r"\w+", which)) - {"the", "my", "reminder", "about", "to", "for"}
			chosen = [r for r in reminders if words and words <= set(re.findall(r"\w+", r["text"].lower()))]
		if not chosen:
			return {"ok": False, "say": "I don't have a reminder like that." if reminders else "You have no reminders."}
		if len(chosen) > 1 and which not in ("all", "all of them", "every", "everything", "my reminders", "reminders", ""):
			return {"ok": False, "say": f"{len(chosen)} reminders match. Say which one, or say delete all reminders."}
		now = self.clock()
		title = f"Delete the reminder “{self._describe(chosen[0], now)}”?" if len(chosen) == 1 else f"Delete all {len(chosen)} reminders?"
		confirmations = self.a.confirmations
		if confirmations is None or not await confirmations.ask("reminder_delete", title, [("Reminder", r["text"]) for r in chosen[:5]]):
			return {"ok": False, "say": "OK, I kept them." if len(chosen) > 1 else "OK, I kept it."}
		gone = [r for r in chosen if self.a.store.delete_reminder(r["reminder_id"])]
		left = {r["reminder_id"] for r in self.a.store.reminders()}
		if any(r["reminder_id"] in left for r in gone):
			return {"ok": False, "say": "Something went wrong; the reminder is still there."}
		return {"ok": True, "say": "Deleted." if len(gone) == 1 else f"Deleted {len(gone)} reminders."}
