"""Doing one thing in any window: observe, reason, act, verify, recover.

The exact ways come first. A control the window describes itself (UI Automation, the page's DOM) is handled by the
callers (web.py, surfaces.py) before they come here. This module is the rest of the ladder for windows that don't
describe the control:

  text   Windows' own OCR reads the window; the words asked for are matched exactly. No model, nothing leaves the PC.
  sight  The vision model the owner chose looks at a picture of the window and points at the target (a picture goes
         to Gemini only after a yes to that one transfer; brain.py).

Each step is grounded: the point comes from a picture of the window taken just now, mapped with the window's real
geometry (grounding.py), and winhost refuses the click if that window moved, resized, lost the front or has something
else in the way. After acting, the window is looked at again: an action counts as done only if it visibly changed
something, and Yuna says plainly when it didn't.

Recovery is bounded. A refused click (the window moved, something covered it) is re-observed and retried once. A target
not found by text is looked for by sight. A click that went through is never repeated by this module, even if nothing
seemed to change: pressing again could undo it (play/pause) or do it twice (send).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field

from .desktop import DesktopError
from .grounding import Grab, changed_near, difference
from .screen_find import ocr_match

log = logging.getLogger("yuna.operate")

CONSEQUENTIAL = re.compile(r"\b(submit|send|post|publish|pay|payment|buy|purchase|order|checkout|check out|donate|transfer|delete|remove|erase|confirm|agree|accept|sign (me )?up|subscribe|unsubscribe|uninstall|reset|format)\b", re.I)
MIN_SIGHT_CONFIDENCE = 0.6
SURE_SIGHT_CONFIDENCE = 0.8
RETRYABLE = ("moved", "changed size", "isn't in front", "in the way", "since I looked")
ACTIONS = {"click", "double_click", "right_click", "hover", "move"}
SCROLL_STEPS = 2  # how many screens down it will look for something that isn't in view
SCROLL_NOTCHES = 5


@dataclass
class Target:
	how: str  # text | sight
	label: str
	point: tuple[int, int]
	grab: Grab
	confidence: float
	box: dict | None = None  # screen rectangle, for the highlight


@dataclass
class Outcome:
	ok: bool
	say: str
	how: str = ""
	acted: bool = False  # the pointer action really happened
	changed: bool = False  # and the window visibly changed afterwards
	label: str = ""
	attempts: list[str] = field(default_factory=list)

	def result(self) -> dict:
		return {"ok": self.ok, "say": self.say, "private": True, "how": self.how, "acted": self.acted, "changed": self.changed, "attempts": self.attempts}


def _words(text: str) -> set[str]:
	return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 1 and w not in {"the", "button", "icon", "link", "a", "an", "on", "of"}}


def agrees(asked: str, seen: str) -> bool:
	"""Whether what the model says it found is plausibly what was asked for (shares a meaningful word)."""
	return bool(_words(asked) & _words(seen))


class Operator:
	def __init__(self, assistant) -> None:
		self.a = assistant
		self.settle_s = 1.6  # how long a click has to visibly change the window
		self.poll_s = 0.2

	# ------------------------------------------------------------------ observe

	async def grab(self, hwnd: int, picture: bool = True, max_side: int = 1568) -> Grab:
		return Grab.from_result(await self.a.desktop.call("screen.grab", timeout=15, hwnd=hwnd, picture=picture, max_side=max_side))

	async def bring_forward(self, hwnd: int) -> None:
		try:
			await self.a.desktop.call("windows.focus", hwnd=hwnd)
		except DesktopError as error:
			log.info("couldn't bring %s forward: %s", hwnd, error)
		await asyncio.sleep(0.15)

	async def find_by_text(self, hwnd: int, name: str) -> Target | None:
		"""The words asked for, read by Windows OCR in the window as it is now."""
		grab = await self.grab(hwnd, picture=False)
		try:
			read = await self.a.desktop.call("ocr.read", timeout=15, hwnd=hwnd)
		except DesktopError as error:
			log.info("ocr unavailable: %s", error)
			return None
		line = ocr_match(name, read.get("lines") or [])
		if line is None:
			return None
		point = (int(line["x"] + line["w"] / 2), int(line["y"] + line["h"] / 2))
		if not grab.inside(*point):
			return None
		return Target("text", str(line["text"])[:80], point, grab, 0.9, {"x": line["x"], "y": line["y"], "width": line["w"], "height": line["h"]})

	async def find_by_sight(self, hwnd: int, name: str) -> Target | None:
		brain = self.a.brain
		if not (brain and getattr(brain, "ready", None) and brain.ready("vision")[0]):
			return None
		grab = await self.grab(hwnd)
		if grab.covered:
			await self.bring_forward(hwnd)
			grab = await self.grab(hwnd)
		box = await brain.locate(grab.png, name)
		if not box or float(box.get("confidence", 0)) < MIN_SIGHT_CONFIDENCE:
			return None
		point = grab.point_for_box(box.get("box_2d") or [])
		if point is None:
			log.info("vision box rejected for %r: %s", name, box.get("box_2d"))
			return None
		return Target("sight", str(box.get("label") or name)[:80], point, grab, float(box.get("confidence", 0)), grab.screen_box(box["box_2d"]))

	async def find_scrolling(self, hwnd: int, name: str) -> Target | None:
		"""Look for `name` in the window; if it isn't in view, scroll down a screen at a time (at most SCROLL_STEPS) and look
		again. If it was never found the window is scrolled back to where the owner had it."""
		target = await self.find_by_text(hwnd, name)
		scrolled = 0
		while target is None and scrolled < SCROLL_STEPS and await self._scroll(hwnd, -SCROLL_NOTCHES):
			scrolled += 1
			await asyncio.sleep(0.35)
			target = await self.find_by_text(hwnd, name)
		if target is None and scrolled:
			await self._scroll(hwnd, SCROLL_NOTCHES * scrolled)
		return target

	async def _scroll(self, hwnd: int, notches: int) -> bool:
		"""Scroll the window's middle, grounded in where the window is now. False if it refused (moved, covered)."""
		try:
			grab = await self.grab(hwnd, picture=False)
			await self.a.desktop.call("mouse", timeout=15, action="scroll", x=grab.x + grab.w // 2, y=grab.y + grab.h // 2, amount=notches, **grab.expect())
			return True
		except DesktopError as error:
			log.info("couldn't scroll %s: %s", hwnd, error)
			return False

	# ------------------------------------------------------------------ act and verify

	async def _point(self, target: Target, action: str) -> None:
		x, y = target.point
		await self.a.desktop.call("mouse", timeout=15, action=action, x=x, y=y, **target.grab.expect())

	async def _settled_change(self, before: Grab, point: tuple[int, int]) -> bool:
		"""Watch the window for a moment after acting. Changed = the thumbprint moved near the point or overall, the
		window moved, closed, or another window came to the front."""
		deadline = time.monotonic() + self.settle_s
		while time.monotonic() < deadline:
			await asyncio.sleep(self.poll_s)
			try:
				after = await self.grab(before.hwnd, picture=False)
			except DesktopError:
				return True  # it closed: something happened
			if not after.same_place(before) or not after.foreground:
				return True
			if difference(before.thumb, after.thumb) > 0.01 or changed_near(before.thumb, after.thumb, before, *point) > 0.12:
				return True
		return False

	async def _permitted(self, target: Target, asked: str, confirm: str) -> bool:
		"""Approval before a click found in the window rather than read from its controls.

		confirm: "always", "never" (the caller verifies a harmless outcome itself, e.g. that a song is playing), or
		"unsure" (ask when it looks consequential, or sight isn't sure, or what was seen doesn't match what was asked)."""
		consequential = bool(CONSEQUENTIAL.search(target.label) or CONSEQUENTIAL.search(asked))
		if confirm == "never" and not consequential:
			return True
		sure = target.how == "text" or (target.confidence >= SURE_SIGHT_CONFIDENCE and agrees(asked, target.label))
		if confirm == "unsure" and sure and not consequential:
			return True
		where = target.grab.title or target.grab.process or "this window"
		question = f"I can see {target.label} in {where}." + (" It looks like it sends or changes something." if consequential else "") + " Click it?"
		return await self.a.confirmations.ask("visual_click", question, [("Window", where[:80]), ("What I see", target.label), ("Found by", "reading the window" if target.how == "text" else "looking at it")], danger=consequential)

	async def operate(self, hwnd: int, name: str, action: str = "click", *, sight: bool = True, confirm: str = "unsure") -> Outcome:
		"""Find `name` in window `hwnd` and act on it, verified. The caller has already tried the window's own controls."""
		if action not in ACTIONS:
			return Outcome(False, "I can't do that with the pointer.")
		attempts: list[str] = []
		await self.bring_forward(hwnd)
		ladder = [("text", self.find_scrolling)] + ([("sight", self.find_by_sight)] if sight else [])
		for how, find in ladder:
			for attempt in range(2):  # a refused click is re-observed and tried once more
				target = await find(hwnd, name)
				if target is None:
					attempts.append(f"{how}: not found")
					break
				if not await self._permitted(target, name, confirm):
					return Outcome(False, "Okay, I didn't click.", how, attempts=[*attempts, f"{how}: declined"])
				self._highlight(target)
				try:
					await self._point(target, action)
				except DesktopError as error:
					reason = str(error)
					attempts.append(f"{how}: refused ({reason})")
					if attempt == 0 and any(word in reason for word in RETRYABLE):
						await self.bring_forward(hwnd)
						continue
					return Outcome(False, reason, how, label=target.label, attempts=attempts)
				attempts.append(f"{how}: {action}")
				if action in ("hover", "move"):
					return Outcome(True, "", how, acted=True, label=target.label, attempts=attempts)
				changed = await self._settled_change(target.grab, target.point)
				verb = {"click": "Clicked", "double_click": "Double-clicked", "right_click": "Right-clicked"}[action]
				if changed:
					return Outcome(True, f"{verb} {target.label}.", how, acted=True, changed=True, label=target.label, attempts=attempts)
				return Outcome(True, f"{verb} {target.label}, but nothing visibly changed in the window.", how, acted=True, label=target.label, attempts=attempts)
		seen = "I couldn't read it in the window" if not sight else "I couldn't find it by reading or looking at the window"
		return Outcome(False, f"{seen}, so I didn't click anything.", attempts=attempts)

	def _highlight(self, target: Target) -> None:
		"""Show the owner where Yuna is about to act (the overlay draws screen rectangles)."""
		controller = getattr(self.a, "controller", None)
		if controller is None or target.box is None:
			return
		try:
			from .contracts import EventType

			box = target.box  # physical screen pixels; the shell converts them for the monitor they are on
			controller._emit(EventType.highlight, {"screen_rect": {"x": int(box["x"]), "y": int(box["y"]), "w": int(box["width"]), "h": int(box["height"])}, "label": target.label, "style": "point"})
		except Exception:  # noqa: BLE001 - a highlight is a courtesy, never a reason to fail the action
			pass
