"""Countdown timers: several at once, each with a name if the owner gives one. No model is involved.

Timers are kept in the database, so they survive a restart; one that ran out while Yuna was off is announced late, once.
A finished timer says so and repeats a few times until the owner answers ("stop", "thanks", "snooze").
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from .contracts import EventType, new_id

log = logging.getLogger("yuna.timers")

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90}
NUMBERS = {**{word: n for n, word in enumerate(ONES)}, **TENS, "a": 1, "an": 1, "couple": 2, "ek": 1, "dui": 2, "tin": 3, "char": 4, "panch": 5, "das": 10}
N = r"(?:\d+(?:\.\d+)?|half an?|(?:a )?couple(?: of)?|(?:twenty|thirty|forty|fifty)[ -](?:one|two|three|four|five|six|seven|eight|nine)|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) + r")"
UNIT = r"(?:hours?|hrs?|minutes?|mins?|seconds?|secs?|ghanta|घण्टा|मिनेट)"
PART = re.compile(rf"(?P<n>{N})[ -]?(?P<u>{UNIT})(?P<half> and a half)?")
DURATION = rf"{N}[ -]?{UNIT}(?: and a half)?(?:(?:,| and|, and)? {N}[ -]?{UNIT})*"
RING_AGAIN = (12.0, 15.0, 20.0, 30.0)  # seconds between repeats, then it goes quiet
DONE_WITH_IT = re.compile(r"^(?:stop|stop it|ok|okay|thanks?|thank you|got it|dismiss|done|quiet|enough|turn (?:it|that) off|stop the (?:timer|alarm)|भयो|पुग्यो|thik cha|bhayo)$")
SNOOZE = re.compile(rf"^(?:snooze|again|remind me again)(?:(?: it)?(?: for| in)? (?P<d>{DURATION}))?$")


def seconds(text: str) -> int:
	"""'1 hour 30 minutes', 'an hour and a half', 'twenty five minutes' -> seconds. 0 if there is no duration."""
	total = 0.0
	for m in PART.finditer(text.lower()):
		word = m.group("n").replace("-", " ")
		amount = 0.5 if word.startswith("half") else 2.0 if "couple" in word else float(word) if word[0].isdigit() else float(sum(NUMBERS.get(w, 0) for w in word.split()))
		amount += 0.5 if m.group("half") else 0
		total += amount * (3600 if m.group("u").startswith(("h", "gh", "घ")) else 60 if m.group("u").startswith(("m", "मि")) else 1)
	return round(total)


def spoken(total: float) -> str:
	total = max(0, round(total))
	hours, minutes, secs = total // 3600, total % 3600 // 60, total % 60
	if total >= 600:
		secs = 0  # nobody needs the seconds of a long one
	parts = [f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second")) if n]
	return " and ".join(parts[:2]) if parts else "no time"


class TimerSkill:
	def __init__(self, assistant, clock=time.time) -> None:
		self.a = assistant
		self.clock = clock
		self.ring_again = RING_AGAIN
		self.ringing: dict | None = None
		self._timers: list[dict] | None = None
		self._task: asyncio.Task | None = None

	# ---- what is running

	@property
	def timers(self) -> list[dict]:
		if self._timers is None:
			read = getattr(self.a.store, "setting", None)
			self._timers = list((read("timers", private=True) if read else None) or [])
		return self._timers

	def _save(self) -> None:
		self.timers.sort(key=lambda t: t["ends"])
		write = getattr(self.a.store, "set_setting", None)
		if write:
			write("timers", self.timers, private=True)
		self.a.organizer.publish()
		self._wake()

	def start(self) -> None:
		"""Pick up timers that were running when Yuna last stopped."""
		if self.timers:
			self._wake()

	def _wake(self) -> None:
		if self._task is not None:
			self._task.cancel()
		self._task = asyncio.create_task(self._run()) if self.timers else None

	async def _run(self) -> None:
		while self.timers:
			timer = self.timers[0]
			wait = timer["ends"] - self.clock()
			if wait > 0:
				await asyncio.sleep(min(wait, 3600))
				continue
			if not getattr(self.a.desktop, "available", True):
				await asyncio.sleep(1)  # nobody to tell yet: announced as soon as Yuna's window is back
				continue
			self.timers.remove(timer)
			write = getattr(self.a.store, "set_setting", None)
			if write:
				write("timers", self.timers, private=True)
			self.a.organizer.publish()
			asyncio.create_task(self._ring(timer, late=wait < -60))

	async def _ring(self, timer: dict, late: bool) -> None:
		self.ringing = timer
		what = f"{self._called(timer)} is done{' (it ended while I was off)' if late else ''}."
		self.a.bus.emit(EventType.reminder, {"reminder_id": timer["id"], "text": what, "late": late, "kind": "timer"}, source="assistant")
		self.a.say(what, "info")
		for pause in self.ring_again:
			await asyncio.sleep(pause)
			if self.ringing is not timer:
				return
			self.a.say(what, "info")
		if self.ringing is timer:
			self.ringing = None

	@staticmethod
	def _called(timer: dict) -> str:
		return f"Your {timer['name']} timer" if timer["name"] else f"Your {spoken(timer['total'])} timer"

	def _find(self, which: str) -> list[dict]:
		words = set(re.findall(r"\w+", which.lower())) - {"the", "my", "timer", "timers", "one", "that", "this", "it", "minute", "minutes"}
		return [t for t in self.timers if words <= set(re.findall(r"\w+", f"{t['name']} {spoken(t['total'])}".lower()))]

	# ---- by voice

	async def set_timer(self, duration: str, name: str = "") -> dict:
		total = seconds(duration)
		if not 0 < total <= 7 * 86400:
			return {"ok": False, "say": "For how long?"}
		name = re.sub(r"^(?:the|my|a|an) | timer$", "", name.strip().lower())[:60]
		self.timers.append({"id": new_id("tmr"), "name": name, "total": total, "ends": self.clock() + total})
		self._save()
		return {"ok": True, "say": f"{name.capitalize() + ' timer' if name else 'Timer'} set for {spoken(total)}."}

	async def timer_status(self, which: str = "") -> dict:
		if not self.timers:
			return {"ok": True, "say": "No timers are running."}
		found = self._find(which)
		if not found:
			return {"ok": False, "say": f"I don't have a {which} timer."}
		now = self.clock()
		left = "; ".join(f"{spoken(t['ends'] - now)} left{' on ' + t['name'] if t['name'] else '' if len(found) == 1 else ' on the ' + spoken(t['total']) + ' timer'}" for t in found[:6])
		return {"ok": True, "say": left[:1].upper() + left[1:] + "."}

	async def cancel_timer(self, which: str = "") -> dict:
		self.ringing = None if not which else self.ringing
		if not self.timers:
			return {"ok": False, "say": "No timers are running."}
		every = which.strip().lower() in ("all", "all of them", "every", "everything")
		found = list(self.timers) if every else self._find(which)
		if not found:
			return {"ok": False, "say": f"I don't have a {which} timer."}
		if len(found) > 1 and not every:
			return {"ok": False, "say": f"You have {len(found)} timers: {', '.join(t['name'] or spoken(t['total']) for t in found)}. Which one should I cancel?"}
		self._timers = [t for t in self.timers if t not in found]
		self._save()
		return {"ok": True, "say": f"Cancelled {'all ' + str(len(found)) + ' timers' if len(found) > 1 else self._called(found[0]).replace('Your', 'your', 1)}."}

	def drop(self, timer_id: str) -> bool:
		"""The ✕ on one timer."""
		kept = [t for t in self.timers if t["id"] != timer_id]
		found = len(kept) < len(self.timers)
		if found:
			self._timers = kept
			self._save()
		return found

	async def change_timer(self, duration: str, which: str = "", less: bool = False) -> dict:
		found = self._find(which)
		if len(found) != 1:
			return {"ok": False, "say": "Which timer?" if found else "No timer like that is running."}
		timer, amount = found[0], seconds(duration)
		timer["ends"] += -amount if less else amount
		self._save()
		return {"ok": True, "say": f"{spoken(timer['ends'] - self.clock())} left now."}

	async def answer(self, text: str) -> bool:
		"""'Stop' / 'thanks' / 'snooze for 5 minutes' while a timer is going off."""
		timer = self.ringing
		if timer is None:
			return False
		if DONE_WITH_IT.match(text):
			self.ringing = None
			self.a.bus.emit(EventType.ui, {"action": "stop_speech"}, source="assistant")
			return True
		if (m := SNOOZE.match(text)) is not None:
			self.ringing = None
			total = seconds(m.group("d") or "") or 300
			self.timers.append({**timer, "id": new_id("tmr"), "ends": self.clock() + total, "total": timer["total"]})
			self._save()
			self.a.say(f"Okay, again in {spoken(total)}.")
			return True
		return False


NAME = r"(?P<name>[\w '-]{2,40}?)"
VERB = r"(?:set|start|create|make|add|put)(?: me)?(?: up| on)?"
ROUTES = [
	(re.compile(rf"^(?P<v>add|take) (?P<d>{DURATION}) (?:more )?(?:to|on|off|from) (?:the |my )?(?:(?P<w>[\w '-]+?) )?timer$"), lambda m: ("change_timer", {"duration": m.group("d"), "which": m.group("w") or "", "less": m.group("v") == "take"})),
	(re.compile(rf"^(?:{VERB} )?(?:a |an |another |the )?(?:(?:new )?timer|countdown) (?:for|of) (?P<d>{DURATION})(?: (?:for|called|named)(?: the| my)? {NAME})?$"), lambda m: ("set_timer", _args(m))),
	(re.compile(rf"^(?:{VERB} )?(?:a |an |another )?(?P<d>{DURATION}) (?:{NAME} )?timer(?: (?:for|called|named)(?: the| my)? (?P<name2>[\w '-]{{2,40}}))?$"), lambda m: ("set_timer", _args(m))),
	(re.compile(rf"^{VERB} (?:a |an |another |the |my )?{NAME} timer (?:for|to|of) (?P<d>{DURATION})$"), lambda m: ("set_timer", _args(m))),
	(re.compile(rf"^time (?:me )?(?P<d>{DURATION})$|^(?P<d2>{DURATION})(?: ko| को) timer (?:lagau|lagaideu|set gara|लगाऊ)$"), lambda m: ("set_timer", {"duration": m.group("d") or m.group("d2")})),
	(re.compile(r"^(?:how (?:much time|long)(?: is| do i have)?(?: left| remaining)?|time left|what'?s left)(?: (?:on|for|of) (?:the |my )?(?:(?P<w>[\w '-]+?) )?timers?)$|^how (?:much time|long)(?: is)? left$|^(?:what|which|list|check)(?: my| the)? timers?(?: (?:do i have|are (?:running|on|set)))?$"), lambda m: ("timer_status", {"which": m.group("w") or ""})),
	(re.compile(r"^(?:cancel|stop|delete|remove|clear|turn off|end) (?:(?P<all>all)(?: of)?(?: the| my)? timers|(?:the |my |that )?(?:(?P<w>[\w '-]+?) )?timer)$"), lambda m: ("cancel_timer", {"which": "all" if m.group("all") else m.group("w") or ""})),
]
TOOLS = ("set_timer", "timer_status", "cancel_timer", "change_timer")


def _args(m: re.Match) -> dict:
	name = m.groupdict().get("name") or m.groupdict().get("name2") or ""
	return {"duration": m.group("d"), **({"name": name} if name else {})}
