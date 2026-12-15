"""Tasks, habits and focus mode, by voice. No model is involved: the words are parsed here.

Everything is kept in the encrypted settings row `organizer`, and every change sends the whole of "today" (timers, focus,
tasks, habits) to the desktop, so the widget and the home window always show the same thing.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .contracts import EventType, new_id
from .desktop import DesktopError, DesktopUnavailable
from .reminders import CLOCK, DAY, EVERY, PART, PM_PARTS, WEEKDAYS, _clock, _first, next_occurrence, spoken_recurrence, spoken_time
from .timers import DURATION, seconds, spoken

log = logging.getLogger("yuna.organizer")

PRIORITY = re.compile(r"(?:,| and)?(?: with| at| as)?(?: an?)?[ ,]*\b(?P<p>high|top|urgent|important|normal|medium|low)(?:[- ]priority| importance)\b|\b(?P<u>urgent(?:ly)?|asap)\b")
RANK = {"high": 0, "normal": 1, "low": 2}
DISTRACTIONS = {"whatsapp.root", "whatsapp", "discord", "telegram", "instagram", "tiktok", "steam", "steamwebhelper", "messenger", "facebook", "snapchat", "epicgameslauncher", "netflix"}
STOP_WORDS = {"the", "my", "a", "an", "task", "tasks", "habit", "for", "today", "to", "session", "todo", "of", "and", "i", "it", "do"}


def _words(text: str) -> set[str]:
	return set(re.findall(r"\w+", text.lower())) - STOP_WORDS


def parse_task(said: str, now: datetime) -> dict:
	"""'finish the report by friday at 5 pm high priority' -> title, priority, due, all_day, repeat."""
	rest, priority = said.strip().rstrip(".!?"), "normal"
	if (m := PRIORITY.search(rest)) is not None:
		word = m.group("p") or "high"
		priority = "high" if word in ("high", "top", "urgent", "important") or m.group("u") else "low" if word == "low" else "normal"
		rest = rest[: m.start()] + " " + rest[m.end() :]
	low, repeat, part = rest.lower(), "", ""

	def cut(m: re.Match) -> None:
		nonlocal rest, low
		start = re.search(r"(?:\s*\b(?:by|on|due|before|until|at|for|every)\s*)*$", low[: m.start()]).start()
		rest = rest[:start] + " " + rest[m.end() :]
		low = rest.lower()

	if (m := re.search(r"\bevery month\b|\bmonthly\b", low)) is not None:
		repeat = "monthly"
		cut(m)
	elif (m := EVERY.search(low) or re.search(r"\bweekly\b|\bevery week\b", low)) is not None:
		what = (m.groupdict().get("what") or "").strip()
		repeat = f"weekly:{WEEKDAYS.index(what)}" if what in WEEKDAYS else "weekdays" if what == "weekday" else f"weekly:{now.weekday()}" if "week" in m.group(0) and not what else "daily"
		part = what if what in ("morning", "evening", "night") else ""
		cut(m)
	day = ""
	if (m := DAY.search(low)) is not None:
		day = m.group("day").removeprefix("on ")
		cut(m)
	elif (m := re.search(r"\bnext week\b", low)) is not None:
		day = "next week"
		cut(m)
	clock = None
	for m in CLOCK.finditer(low):
		# a bare number is only a time after "at"/"by": "read 2 chapters" has none
		if m.group("ap") or m.group("word") or re.match(r"(?:at|by) ", m.group(0)):
			clock = _clock(m)
			cut(m)
			break
	if (m := PART.search(low)) is not None and (day or clock or repeat):
		part = m.group("part")
		cut(m)
	title = re.sub(r"\s+", " ", rest).strip(" ,.-")
	title = re.sub(r"^(?:to|that i (?:need|have) to|called|named) ", "", title, flags=re.I).strip()
	due, all_day = None, False
	if clock is not None:
		hour = clock.hour
		if not clock.exact:
			pm = clock.meridiem == "pm" or (not clock.meridiem and (part in PM_PARTS or day == "tonight" or (part != "morning" and 1 <= hour <= 7)))
			hour = hour % 12 + (12 if pm else 0)
		due = _first(now, "today" if day in ("tonight", "next week") else day, "" if repeat == "monthly" else repeat, hour, clock.minute)
	elif day or repeat:
		all_day = True
		base = now.replace(hour=23, minute=59, second=0, microsecond=0)
		if day == "tomorrow":
			base += timedelta(days=1)
		elif day in WEEKDAYS:
			base += timedelta(days=(WEEKDAYS.index(day) - now.weekday()) % 7)
		elif repeat and repeat != "monthly":
			base = next_occurrence(base - timedelta(days=1), repeat, now)
		due = base
	if due is not None and day == "next week":
		due += timedelta(days=7)
	return {"title": title[:1].upper() + title[1:200], "priority": priority, "due": due.timestamp() if due else None, "all_day": all_day, "repeat": repeat}


def streak(days: list[str], today: date) -> int:
	"""Days in a row up to today; today not being done yet doesn't break it."""
	done, at, count = set(days), today, 0
	if at.isoformat() not in done:
		at -= timedelta(days=1)
	while at.isoformat() in done:
		count, at = count + 1, at - timedelta(days=1)
	return count


def _listed(names: list[str]) -> str:
	return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}" if names else ""


class OrganizerSkill:
	def __init__(self, assistant, timezone: str = "Asia/Kathmandu") -> None:
		self.a = assistant
		self.tz = ZoneInfo(timezone)
		self.clock = lambda: datetime.now(self.tz)
		self._data: dict | None = None
		self._alarm: asyncio.Task | None = None
		self._nudged: set[int] = set()

	# ---- storage

	@property
	def data(self) -> dict:
		if self._data is None:
			read = getattr(self.a.store, "setting", None)
			self._data = {"tasks": [], "habits": [], "focus": None, "focus_log": [], **((read("organizer", private=True) if read else None) or {})}
		return self._data

	def _save(self) -> None:
		write = getattr(self.a.store, "set_setting", None)
		if write:
			write("organizer", self.data, private=True)
		self.publish()
		self._wake()

	def today(self) -> dict:
		now = self.clock()
		open_tasks = self._open()
		return {
			"now": time.time(),
			"timers": [{k: t[k] for k in ("id", "name", "total", "ends")} for t in self.a.timers.timers],
			"focus": self.data["focus"],
			"focus_minutes": sum(f["minutes"] for f in self.data["focus_log"] if f["day"] == now.date().isoformat()),
			"tasks": open_tasks,
			"done_today": [t for t in self.data["tasks"] if t.get("done_at") and datetime.fromtimestamp(t["done_at"], self.tz).date() == now.date()],
			"habits": [{"id": h["id"], "name": h["name"], "routine": h.get("routine", ""), "done": now.date().isoformat() in h["days"], "streak": streak(h["days"], now.date()), "week": [(now.date() - timedelta(days=6 - i)).isoformat() in h["days"] for i in range(7)]} for h in self.data["habits"]],
		}

	def publish(self) -> None:
		self.a.bus.emit(EventType.today, self.today(), source="assistant")

	def start(self) -> None:
		self._wake()

	def _wake(self) -> None:
		if self._alarm is not None:
			self._alarm.cancel()
		self._alarm = asyncio.create_task(self._run()) if self.data["focus"] or any(self._rings(t) for t in self._open()) else None

	@staticmethod
	def _rings(task: dict) -> bool:
		return bool(task["due"]) and not task["all_day"] and not task.get("told")

	async def _run(self) -> None:
		"""Sleeps until the next thing that is due: a task with a time, or the end of focus mode."""
		while True:
			focus = self.data["focus"]
			times = [t["due"] for t in self._open() if self._rings(t)] + ([focus["ends"]] if focus else [])
			if not times:
				return
			wait = min(times) - time.time()
			if wait > 0:
				await asyncio.sleep(min(wait, 3600))
				continue
			if not getattr(self.a.desktop, "available", True):
				await asyncio.sleep(2)
				continue
			if focus and focus["ends"] <= time.time():
				self._finish_focus(completed=True)
				continue
			for task in self._open():
				if self._rings(task) and task["due"] <= time.time():
					task["told"] = True
					self.a.bus.emit(EventType.reminder, {"reminder_id": task["id"], "text": task["title"], "late": time.time() - task["due"] > 120, "kind": "task"}, source="assistant")
					self.a.say(f"Task due: {task['title']}.", "info", private=True)
			write = getattr(self.a.store, "set_setting", None)
			if write:
				write("organizer", self.data, private=True)
			self.publish()

	# ---- tasks

	def _open(self) -> list[dict]:
		return sorted((t for t in self.data["tasks"] if not t.get("done_at")), key=lambda t: (RANK[t["priority"]] if not t["due"] or t["due"] > time.time() + 86400 else -1, t["due"] or 9e12, RANK[t["priority"]]))

	def _due(self, task: dict) -> str:
		if not task["due"]:
			return ""
		now, due = self.clock(), datetime.fromtimestamp(task["due"], self.tz)
		said = spoken_time(due, now)
		if due < now and due.date() != now.date():
			return "overdue"
		return re.sub(r" at [\d: ]+(?:AM|PM)$", "", said) if task["all_day"] else said

	def _describe(self, task: dict) -> str:
		extra = [x for x in (self._due(task), "high priority" if task["priority"] == "high" else "") if x]
		return task["title"] + (f" ({', '.join(extra)})" if extra else "")

	@staticmethod
	def _match(items: list[dict], which: str, key: str) -> list[dict]:
		wanted = _words(which)
		exact = [i for i in items if i[key].lower() == which.strip().lower()]
		if exact or not wanted:
			return exact
		whole = [i for i in items if wanted <= _words(i[key])]
		return whole or [i for i in items if _words(i[key]) and _words(i[key]) <= wanted]

	async def add_task(self, task: str, priority: str = "", due: str = "") -> dict:
		parsed = parse_task(f"{task} {due}".strip(), self.clock())
		if not parsed["title"]:
			return {"ok": False, "say": "What's the task?"}
		if priority in RANK:
			parsed["priority"] = priority
		item = {"id": new_id("todo"), **parsed, "created": time.time(), "done_at": None}
		self.data["tasks"].append(item)
		self._save()
		extra = [x for x in (f"due {self._due(item)}" if item["due"] else "", "high priority" if item["priority"] == "high" else "", "every month" if item["repeat"] == "monthly" else spoken_recurrence(item["repeat"]) if item["repeat"] else "") if x]
		return {"ok": True, "say": f"Added: {item['title']}{', ' + ', '.join(extra) if extra else ''}."}

	async def list_tasks(self, when: str = "") -> dict:
		tasks, now = self._open(), self.clock()
		if when in ("today", "tomorrow", "overdue"):
			day = now.date() + timedelta(days=when == "tomorrow")
			tasks = [t for t in tasks if t["due"] and (datetime.fromtimestamp(t["due"], self.tz).date() == day if when == "tomorrow" else datetime.fromtimestamp(t["due"], self.tz).date() <= day if when == "today" else self._due(t) == "overdue")]
		elif when == "high":
			tasks = [t for t in tasks if t["priority"] == "high"]
		where = {"today": " due today", "tomorrow": " due tomorrow", "overdue": " overdue", "high": " with high priority"}.get(when, "")
		if not tasks:
			return {"ok": True, "say": f"You have no tasks{where}."}
		more = f", and {len(tasks) - 5} more" if len(tasks) > 5 else ""
		return {"ok": True, "private": True, "say": f"{len(tasks)} task{'s' if len(tasks) != 1 else ''}{where}: {'; '.join(self._describe(t) for t in tasks[:5])}{more}."}

	def _one(self, which: str) -> dict:
		found = self._match(self._open(), which, "title")
		if len(found) == 1:
			return found[0]
		if not found:
			raise LookupError(f"I don't have a task like “{which}”.")
		raise LookupError(f"{len(found)} tasks match: {_listed([t['title'] for t in found[:4]])}. Which one?")

	def _finish_task(self, task: dict) -> str:
		if not task["repeat"]:
			task["done_at"] = time.time()
			return ""
		self.data["tasks"].append({**task, "id": new_id("todo"), "repeat": "", "done_at": time.time()})
		due, now = datetime.fromtimestamp(task["due"], self.tz), self.clock()
		if task["repeat"] == "monthly":
			following = due
			while following <= now or following == due:
				year, month = following.year + following.month // 12, following.month % 12 + 1
				last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
				following = following.replace(year=year, month=month, day=min(due.day, last))
		else:
			following = next_occurrence(due, task["repeat"], max(now, due))
		task.update(due=following.timestamp(), told=False)
		return f" Next one is {self._due(task)}."

	async def complete(self, which: str) -> dict:
		"""'Mark my study session complete': a habit (or a whole routine) of that name, else a task."""
		habits = [h for h in self.data["habits"] if h.get("routine") and _words(h["routine"]) and _words(h["routine"]) == _words(which) - {"routine"}] or self._match(self.data["habits"], which, "name")
		if habits and (len(habits) == 1 or habits[0].get("routine")):
			day = self.clock().date()
			for habit in habits:
				if day.isoformat() not in habit["days"]:
					habit["days"] = [*habit["days"][-730:], day.isoformat()]
			self._save()
			runs = streak(habits[0]["days"], day)
			name = f"{habits[0]['routine'].capitalize()} routine" if len(habits) > 1 else habits[0]["name"]
			return {"ok": True, "private": True, "say": f"{name} done.{f' That is {runs} days in a row.' if runs > 1 else ''}"}
		try:
			task = self._one(which)
		except LookupError as error:
			return {"ok": False, "private": True, "say": str(error)}
		following = self._finish_task(task)
		self._trim()
		self._save()
		left = len([t for t in self._open()])
		return {"ok": True, "private": True, "say": f"Done: {task['title']}.{following or (f' {left} left.' if left else ' That was the last one.')}"}

	def _trim(self) -> None:
		done = [t for t in self.data["tasks"] if t.get("done_at")]
		for old in done[:-200]:
			self.data["tasks"].remove(old)

	async def change_task(self, which: str, priority: str = "", due: str = "") -> dict:
		try:
			task = self._one(which)
		except LookupError as error:
			return {"ok": False, "private": True, "say": str(error)}
		if priority in RANK:
			task["priority"] = priority
		if due:
			parsed = parse_task(due, self.clock())
			if not parsed["due"]:
				return {"ok": False, "say": "When should it be due?"}
			task.update(due=parsed["due"], all_day=parsed["all_day"], told=False)
		self._save()
		return {"ok": True, "private": True, "say": f"{task['title']} is {f'due {self._due(task)}' if due else task['priority'] + ' priority'} now."}

	async def delete_task(self, which: str) -> dict:
		try:
			task = self._one(which)
		except LookupError as error:
			return {"ok": False, "private": True, "say": str(error)}
		self.data["tasks"].remove(task)
		self._last_deleted = task
		self._save()
		return {"ok": True, "private": True, "say": f"Removed {task['title']}. Say “bring that task back” if that was a mistake."}

	_last_deleted: dict | None = None

	async def restore_task(self) -> dict:
		if self._last_deleted is None:
			return {"ok": False, "say": "There's no removed task to bring back."}
		task, self._last_deleted = self._last_deleted, None
		self.data["tasks"].append(task)
		self._save()
		return {"ok": True, "private": True, "say": f"{task['title']} is back."}

	# ---- by hand, from the widget or the home window: the item is named by its id, never guessed

	async def by_hand(self, op: str, item: str = "", text: str = "") -> dict:
		if op == "add_task":
			return await self.add_task(text[:300])
		if op == "add_habit":
			return await self.add_habit(text[:60])
		if op == "end_focus":
			return await self.end_focus()
		if op == "focus":
			return await self.focus()
		if op == "cancel_timer":
			return {"ok": self.a.timers.drop(item), "say": ""}
		task = next((t for t in self.data["tasks"] if t["id"] == item), None)
		habit = next((h for h in self.data["habits"] if h["id"] == item), None)
		if op == "done" and task and not task.get("done_at"):
			self._finish_task(task)
			self._trim()
		elif op == "undo" and task and task.get("done_at"):
			task["done_at"] = None
		elif op in ("done", "undo") and habit:
			day = self.clock().date().isoformat()
			habit["days"] = [d for d in habit["days"] if d != day][-730:] + ([day] if op == "done" else [])
		elif op == "delete_task" and task:
			self.data["tasks"].remove(task)
			self._last_deleted = task
		elif op == "restore_task" and self._last_deleted:
			return await self.restore_task()
		elif op == "remove_habit" and habit:
			self.data["habits"].remove(habit)
		else:
			return {"ok": False, "say": "That isn't in the list any more."}
		self._save()
		return {"ok": True, "say": ""}

	# ---- habits

	async def add_habit(self, name: str, routine: str = "") -> dict:
		names = [n.strip(" .") for n in re.split(r",| and (?=\w)", name) if n.strip(" .")] if routine else [name.strip(" .")]
		names = [n[:1].upper() + n[1:60] for n in names if not any(h["name"].lower() == n.lower() for h in self.data["habits"])]
		if not names:
			return {"ok": True, "say": "I'm already tracking that."}
		self.data["habits"] += [{"id": new_id("habit"), "name": n, "routine": routine.strip().lower(), "days": [], "created": time.time()} for n in names]
		self._save()
		return {"ok": True, "say": f"Your {routine} routine is {_listed([n.lower() for n in names])}." if routine else f"I'll track {names[0].lower()} every day. Tell me when it's done."}

	async def habit_status(self, which: str = "") -> dict:
		habits = self._match(self.data["habits"], which, "name") if which else self.data["habits"]
		if not habits:
			return {"ok": not which, "say": f"I'm not tracking {which}." if which else "You have no habits yet. Say “track reading every day” to start one."}
		today = self.clock().date()
		if which:
			runs, done = streak(habits[0]["days"], today), today.isoformat() in habits[0]["days"]
			return {"ok": True, "private": True, "say": f"{habits[0]['name']}: {runs} day{'s' if runs != 1 else ''} in a row, {'done' if done else 'not done yet'} today."}
		done = [h["name"] for h in habits if today.isoformat() in h["days"]]
		left = [h["name"] for h in habits if today.isoformat() not in h["days"]]
		return {"ok": True, "private": True, "say": f"{f'Done today: {_listed(done)}. ' if done else ''}{f'Still to do: {_listed(left)}.' if left else 'All of them. Well done.'}"}

	async def remove_habit(self, which: str) -> dict:
		found = self._match(self.data["habits"], which, "name")
		if len(found) != 1:
			return {"ok": False, "private": True, "say": f"I'm not tracking {which}." if not found else f"Which one: {_listed([h['name'] for h in found])}?"}
		if self.a.confirmations is None or not await self.a.confirmations.ask("reminder_delete", f"Stop tracking {found[0]['name']} and delete its history?", [("Habit", found[0]["name"]), ("Days done", str(len(found[0]["days"])))]):
			return {"ok": False, "say": "Okay, I kept it.", "refused": True}
		self.data["habits"].remove(found[0])
		self._save()
		return {"ok": True, "private": True, "say": f"I stopped tracking {found[0]['name'].lower()}."}

	# ---- focus mode

	async def focus(self, duration: str = "", on: str = "") -> dict:
		total = seconds(duration) if duration else 25 * 60
		if not 60 <= total <= 8 * 3600:
			return {"ok": False, "say": "For how long? Between a minute and eight hours."}
		self.data["focus"] = {"on": on.strip()[:80], "started": time.time(), "ends": time.time() + total, "total": total}
		self._nudged.clear()
		self._save()
		away = []
		for window in getattr(self.a.desktop, "recent_windows", list)():
			if await self._put_away(window):
				away.append(window["process"].split(".")[0])
		return {"ok": True, "say": f"Focus mode for {spoken(total)}{f' on {on.strip()}' if on.strip() else ''}.{f' I put {_listed(sorted(set(away)))} away.' if away else ''}"}

	async def _put_away(self, window: dict) -> bool:
		if window.get("process", "").lower() not in DISTRACTIONS or window.get("minimized"):
			return False
		try:
			await self.a.desktop.call("windows.state", hwnd=window["hwnd"], state="minimize")
			return True
		except (DesktopError, DesktopUnavailable):
			return False

	async def guard(self, window: dict | None) -> None:
		"""A distracting app came to the front during focus: put away once. Opening it again means the owner wants it."""
		focus = self.data["focus"]
		if focus and window and window.get("hwnd") not in self._nudged and await self._put_away(window):
			self._nudged.add(window["hwnd"])
			self.a.say(f"You're focusing, {spoken(focus['ends'] - time.time())} left. Open it again if you need it.", "info")

	def _finish_focus(self, completed: bool) -> int:
		focus, self.data["focus"] = self.data["focus"], None
		minutes = round((min(time.time(), focus["ends"]) - focus["started"]) / 60)
		self.data["focus_log"] = [*self.data["focus_log"][-400:], {"day": self.clock().date().isoformat(), "minutes": minutes, "on": focus["on"]}]
		if completed:
			what = f"Focus time is over. {spoken(minutes * 60).capitalize()}{' on ' + focus['on'] if focus['on'] else ''}. Take a short break."
			self.a.bus.emit(EventType.reminder, {"reminder_id": new_id("focus"), "text": what, "late": False, "kind": "timer"}, source="assistant")
			self.a.say(what, "info", private=True)
		self._save()
		return minutes

	async def end_focus(self) -> dict:
		if not self.data["focus"]:
			return {"ok": False, "say": "Focus mode isn't on."}
		minutes = self._finish_focus(completed=False)
		return {"ok": True, "say": f"Focus mode is off. You did {spoken(minutes * 60) if minutes else 'less than a minute'}."}

	async def focus_status(self) -> dict:
		focus, done = self.data["focus"], self.today()["focus_minutes"]
		if not focus:
			return {"ok": True, "say": f"Focus mode is off.{f' You focused for {spoken(done * 60)} today.' if done else ''}"}
		return {"ok": True, "private": True, "say": f"{spoken(focus['ends'] - time.time())} of focus left{' on ' + focus['on'] if focus['on'] else ''}."}

	async def brief(self) -> dict:
		"""'What's my day like?' Only what the owner has asked Yuna to keep."""
		now, parts = self.clock(), []
		due = [t for t in self._open() if t["due"] and datetime.fromtimestamp(t["due"], self.tz).date() <= now.date()]
		if due:
			parts.append(f"{len(due)} task{'s' if len(due) != 1 else ''} due: {_listed([t['title'] for t in due[:4]])}")
		reminders = [r for r in self.a.store.reminders() if datetime.fromtimestamp(r["due_at"] / 1000, self.tz).date() == now.date()]
		if reminders:
			parts.append("reminders: " + "; ".join(f"{r['text']} {spoken_time(datetime.fromtimestamp(r['due_at'] / 1000, self.tz), now)}" for r in reminders[:4]))
		left = [h["name"] for h in self.data["habits"] if now.date().isoformat() not in h["days"]]
		if left:
			parts.append(f"habits left: {_listed(left)}")
		if not parts:
			other = len(self._open())
			return {"ok": True, "say": f"Nothing is due today.{f' You have {other} open tasks with no date for today.' if other else ''}"}
		return {"ok": True, "private": True, "say": "Today: " + ". ".join(p[:1].upper() + p[1:] for p in parts) + "."}


LIST = r"(?:(?:my |the )?(?:to[- ]?do|task|tasks)(?: list)?)"
P = r"(?P<p>high|normal|low)"
ROUTES = [
	(re.compile(rf"^(?:start |turn on |enter |begin |go into )?(?:a |an )?(?:(?P<d>{DURATION}) )?(?:focus(?: mode| session| time)?|pomodoro)(?: for (?P<d2>{DURATION}))?(?: (?:on|to|for) (?P<on>(?!mode).+?))?(?: for (?P<d3>{DURATION}))?$"),
		lambda m: ("focus", {k: v for k, v in (("duration", m.group("d") or m.group("d2") or m.group("d3")), ("on", m.group("on"))) if v})),
	(re.compile(r"^(?:end|stop|turn off|exit|leave|cancel|quit)(?: the| my)? (?:focus(?: mode| session)?|focusing|pomodoro)$"), lambda m: ("end_focus", {})),
	(re.compile(r"^(?:how (?:long|much)(?: time| focus(?: time)?)?(?: is)? left (?:in|of|on) (?:my )?focus(?: mode| session)?|(?:is )?focus(?: mode)? (?:on|status)|how (?:long|much) did i focus(?: today)?)$"), lambda m: ("focus_status", {})),
	(re.compile(r"^(?:what'?s|how'?s|what is|how is|how does) (?:on )?my day(?: look(?:ing)?)?(?: like)?(?: today)?$|^(?:brief me|daily brief(?:ing)?|what do i have(?: to do)? today|good morning)$"), lambda m: ("brief", {})),
	# tasks
	(re.compile(r"^(?:add|create|make|new|set)(?: me)?(?: an?| the| new)*(?P<q> (?:high|low|normal|urgent)(?:[- ]priority)?)? (?:task|to[- ]?do)(?: item)?(?::|,| to| called| named| for)? (?P<task>.+)$"),
		lambda m: ("add_task", {"task": m.group("task"), **({"priority": m.group("q").split("-")[0].split()[0].replace("urgent", "high")} if m.group("q") else {})})),
	(re.compile(rf"^(?:add|put) (?P<task>.+?) (?:to|on|in) {LIST}(?P<rest> .+)?$"), lambda m: ("add_task", {"task": m.group("task") + (m.group("rest") or "")})),
	(re.compile(rf"^(?:what(?:'s| is| are)|show|read|list|tell me)(?: me)?(?: on| in)?(?: all)? (?:my |the )(?:open )?(?:to[- ]?do(?:s| list)?|tasks?(?: list)?)(?: (?:for|due) (?P<w>today|tomorrow))?$|^what(?:'s| is) due (?P<w2>today|tomorrow)$|^(?:what(?:'s| is)|which tasks are) (?P<w3>overdue)$|^(?:what are )?(?:my )?(?P<w4>high) priority tasks$"),
		lambda m: ("list_tasks", {"when": m.group("w") or m.group("w2") or m.group("w3") or m.group("w4") or ""})),
	(re.compile(r"^(?:mark|check off|tick off|complete|finish)(?: off)? (?:the |my )?(?P<t>.+?)(?: (?:task|habit))?(?: (?:as )?(?:complete|completed|done|finished))?(?: for today)?$"), lambda m: ("complete", {"which": m.group("t")}) if re.match(r"mark\b.*(?:done|complete|completed|finished)|check off|tick off|complete |finish ", m.string) else None),
	(re.compile(r"^i(?:'ve| have)? (?:just )?(?:finished|completed|did|done) (?:the |my )?(?P<t>.+?)(?: task| habit)?(?: (?:for )?today)?$"), lambda m: ("complete", {"which": m.group("t")})),
	(re.compile(rf"^(?:make|set|mark) (?:the )?(?P<t>.+?)(?: task)?(?: to| as)? {P}[- ]priority$"), lambda m: ("change_task", {"which": m.group("t"), "priority": m.group("p")})),
	(re.compile(r"^(?:move|push|postpone|reschedule) (?:the )?(?P<t>.+?) task (?:to|until|till) (?P<d>.+)$"), lambda m: ("change_task", {"which": m.group("t"), "due": m.group("d")})),
	(re.compile(r"^(?:delete|remove|cancel) (?:the |my )?(?P<t>.+?) task$|^(?:delete|remove|cancel) (?:the |my )?task (?P<t2>.+)$|^(?:remove|take) (?P<t3>.+?) (?:from|off) (?:my |the )?(?:to[- ]?do|task)s?(?: list)?$"), lambda m: ("delete_task", {"which": m.group("t") or m.group("t2") or m.group("t3")})),
	(re.compile(r"^(?:bring|get) (?:that|the) task back$|^restore (?:that|the) task$"), lambda m: ("restore_task", {})),
	# habits
	(re.compile(r"^(?:create|make|add|set up|start)(?: me)? (?:a |my )?(?P<r>\w+) routine(?: with| of|:) (?P<h>.+)$"), lambda m: ("add_habit", {"name": m.group("h"), "routine": m.group("r")})),
	(re.compile(r"^(?:start )?track(?:ing)? (?:my )?(?P<h>.+?)(?: (?:as a habit|every ?day|daily))$|^(?:add|create|start|make)(?: me)?(?: a| the)?(?: new| daily)* habit(?::| to| of| called| for)? (?P<h2>.+?)(?: every ?day| daily)?$"), lambda m: ("add_habit", {"name": m.group("h") or m.group("h2")})),
	(re.compile(r"^(?:how are|what are|show|read|list|check)(?: me)? my habits(?: (?:going|doing|today))?$|^(?:what|which) habits (?:are )?(?:left|do i have(?: left)?)(?: today)?$"), lambda m: ("habit_status", {})),
	(re.compile(r"^(?:what(?:'s| is)|how long is) my (?P<h>.+?) streak$"), lambda m: ("habit_status", {"which": m.group("h")})),
	(re.compile(r"^(?:stop tracking|delete|remove)(?: the| my)? (?P<h>.+?) habit$|^stop tracking (?:my )?(?P<h2>.+)$"), lambda m: ("remove_habit", {"which": m.group("h") or m.group("h2")})),
]
