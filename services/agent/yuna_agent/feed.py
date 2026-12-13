""""Keep scrolling": one loop that moves a short-video feed (or a long page) until told otherwise.

It advances the way the site itself does: its snap-scrolling container, else the arrow key its player listens to, else
its own next button, and checks that a different video is really showing. Each move is authorised like any other action
under one page task, so Stop, a new page action, a different request, leaving the feed or hiding the tab all end it.
It only ever moves: it never likes, comments, follows, subscribes or shares.
"""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import urlsplit

from .browser.cdp import CDPDisconnected, CDPError
from .browser.session import BrowserUnavailable
from .contracts import TERMINAL_STATUSES, ActionKind

log = logging.getLogger("yuna.feed")

INTERVAL, FASTEST, SLOWEST = 10.0, 3.0, 60.0


def same_feed(start: str, now: str) -> bool:
	"""Still in the feed the user asked for: the same site, and the same section of it."""
	a, b = urlsplit(start), urlsplit(now)
	if (a.scheme, a.netloc) != (b.scheme, b.netloc):
		return False
	first = a.path.strip("/").split("/")[0]
	# TikTok's "for you" page becomes /@someone/video/… as it plays; every address there is still the feed.
	if not first or "tiktok." in a.netloc:
		return True
	return b.path.strip("/").split("/")[0] == first


class FeedSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant
		self.interval = INTERVAL
		self.paused = False
		self.video = True  # False: a long page scrolled a screen at a time
		self.moves = 0
		self._loop: asyncio.Task | None = None
		self._record = None  # the page task whose generation every move carries
		self._url = ""
		self._kick = asyncio.Event()

	@property
	def browser(self):
		return self.a.browse.pages.browser

	@property
	def running(self) -> bool:
		return self._loop is not None and not self._loop.done() and self._owned()

	def _owned(self) -> bool:
		record = self._record
		return record is not None and self.a.controller.page_task is record and record.status not in TERMINAL_STATUSES

	def halt(self) -> bool:
		"""End the loop now, without a word (Stop, or another request took over)."""
		was = self.running
		if self._loop is not None:
			self._loop.cancel()
			self._loop = None
		if was:
			self.a.controller.end_page_task()
		self._record = None
		self.paused = False
		return was

	def pause_quietly(self) -> None:
		if self.running:
			self.paused = True

	async def start(self) -> dict:
		if self.running:
			return await self.control("resume")
		target = await self.a.browse._target()
		url = target.get("url", "")
		if not url.startswith(("http://", "https://")):
			return {"ok": False, "say": "There's no web page open to scroll."}
		if self.a.controller.gate.capability_missing(url, "scroll"):
			return {"ok": False, "say": "You've blocked this site, so I won't scroll it."}
		info = await self.browser.feed(target["targetId"])
		self.video = bool(info.get("current"))
		self.moves, self.paused, self.interval = 0, False, INTERVAL if self.video else 6.0
		self._url = url
		self._record = self.a.controller.new_page_task(target["targetId"], url, "keep scrolling")
		self._loop = asyncio.create_task(self._run(self._record))
		what = "I'll move to a new video every" if self.video else "I'll scroll down every"
		return {"ok": True, "say": f"{what} {self.interval:.0f} seconds. Say pause, faster, slower, next, or stop."}

	async def _run(self, record) -> None:
		failures = 0
		try:
			while self._record is record and self._owned():
				if await self._wait(record):  # "next" or "previous" restarted the clock
					continue
				if self._record is not record or not self._owned():
					return
				if self.paused:
					continue
				if not await self._still_here(record):
					return
				moved = await self._advance(record, 1)
				if moved:
					failures = 0
					continue
				failures += 1
				if not self.video or failures >= 2:
					self._end("That's the bottom of the page." if not self.video else "I couldn't get to the next video, so I stopped scrolling.")
					return
		except asyncio.CancelledError:
			raise
		except (BrowserUnavailable, CDPError, CDPDisconnected, asyncio.TimeoutError, OSError) as error:
			log.info("scrolling stopped: %s", error)
			if self._record is record:
				self._end("I lost the page, so I stopped scrolling.")

	async def _wait(self, record) -> bool:
		"""Sleep for the current interval (longer while paused). True if the clock was restarted by hand."""
		self._kick.clear()
		waited = 0.0
		while waited < self.interval:
			try:
				await asyncio.wait_for(self._kick.wait(), 0.1)
				return True
			except asyncio.TimeoutError:
				pass
			if self._record is not record or not self._owned():
				return False
			if not self.paused:
				waited += 0.1
		return False

	async def _still_here(self, record) -> bool:
		if not same_feed(self._url, await self.browser.current_url(record.target_id)):
			self._end("")  # the user went somewhere else: that was their choice, no announcement
			return False
		if not await self.browser.is_visible(record.target_id):
			self._end("I stopped scrolling because that tab isn't showing.")
			return False
		return True

	def _end(self, say: str) -> None:
		self._record = None
		self.a.controller.end_page_task()
		if say:
			self.a.say(say, "result")

	async def _advance(self, record, direction: int) -> bool:
		"""One step in the feed. True only when something different is showing."""
		controller = self.a.controller
		if not self.video:
			before = (await self.browser.page_map(record.target_id))["scroll"]
			if not (await controller.act(record, ActionKind.scroll, "", str(direction))).ok:
				return False
			await asyncio.sleep(0.7)
			self.moves += 1
			return (await self.browser.page_map(record.target_id))["scroll"]["y"] != before["y"]
		info = await self.browser.feed(record.target_id)
		before = (info.get("current") or {}).get("key")
		button = info.get("next_id" if direction > 0 else "previous_id")
		steps = []
		if info.get("scroller_id"):
			steps.append((ActionKind.scroll, info["scroller_id"], str(direction)))
		steps.append((ActionKind.key, "", "arrow_down" if direction > 0 else "arrow_up"))
		if button and not controller.gate.capability_missing(self._url, "click"):
			steps.append((ActionKind.click, button, None))
		for kind, element, value in steps:
			if not self._owned():
				return False
			if not (await controller.act(record, kind, element, value)).ok:
				continue
			for _ in range(10):
				await asyncio.sleep(0.2)
				after = (await self.browser.feed(record.target_id)).get("current") or {}
				if after.get("key") and after["key"] != before:
					self.moves += 1
					return True
		return False

	async def control(self, action: str) -> dict:
		if action == "start":
			return await self.start()
		if not self.running:
			if action in ("next", "previous"):
				return await self._once(1 if action == "next" else -1)
			return {"ok": False, "say": "I'm not scrolling right now. Say keep scrolling to start."}
		if action == "stop":
			self.halt()
			return {"ok": True, "say": "Stopped scrolling."}
		if action == "pause":
			self.paused = True
			return {"ok": True, "say": "Paused."}
		if action == "resume":
			self.paused = False
			return {"ok": True, "say": "Scrolling again."}
		if action in ("faster", "slower"):
			factor = 0.6 if action == "faster" else 1.6
			self.interval = min(SLOWEST, max(FASTEST, self.interval * factor))
			self.paused = False
			return {"ok": True, "say": f"{action.title()}: every {self.interval:.0f} seconds."}
		moved = await self._advance(self._record, 1 if action == "next" else -1)
		self._kick.set()
		return {"ok": moved, "say": "" if moved else "I couldn't move there."}

	async def _once(self, direction: int) -> dict:
		"""'Next video' without an ongoing scroll: one step."""
		target = await self.a.browse._target()
		url = target.get("url", "")
		if not (await self.browser.feed(target["targetId"])).get("current"):
			return {"ok": False, "say": "I don't see a video feed here."}
		self.video, self._url = True, url
		self._record = self.a.controller.new_page_task(target["targetId"], url, "next video")
		moved = await self._advance(self._record, direction)
		self._record = None
		return {"ok": moved, "say": "" if moved else "I couldn't move there."}
