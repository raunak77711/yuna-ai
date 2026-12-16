"""Operating any web page by voice: what's on it, opening the third thing, clicking and typing by name, signing in,
publishing and attaching files.

Perception comes from the page map (browser/pagemap.js), Chrome's accessibility tree and, only when those find nothing,
a vision model looking at the tab. Every action goes through the controller and PermissionGate. Page text is untrusted
data: it is read out on this PC (`private`, so live voice never receives it) or quoted into a question to a model, and is
never treated as an instruction. Nothing is reported as done unless the page shows it.
"""

from __future__ import annotations

import asyncio
import logging
import re

from .browser.cdp import CDPError
from .browser.pages import host
from .contracts import ActionKind, ApprovalRequest, now_ms
from .permissions import origin_of, params_hash
from .surfaces import is_window
from .semantics import ORDINAL, RISK_WORDS, RISKY_URL, ordinal, plain, resolve, risk_of

log = logging.getLogger("yuna.web")

SITE_URLS = {
	"wikipedia": "https://en.wikipedia.org", "daraz": "https://www.daraz.com.np", "x": "https://x.com", "twitter": "https://x.com",
	"linkedin": "https://www.linkedin.com", "gmail": "https://mail.google.com", "youtube": "https://www.youtube.com",
	"youtube shorts": "https://www.youtube.com/shorts", "shorts": "https://www.youtube.com/shorts", "tiktok": "https://www.tiktok.com",
	"github": "https://github.com", "google": "https://www.google.com", "news": "https://news.google.com/?hl=en-NP&gl=NP&ceid=NP:en",
	"facebook": "https://www.facebook.com",
}
SITE_NAMES = {"युट्युब": "youtube", "यूट्युब": "youtube", "youtub": "youtube", "यो ट्युब": "youtube", "जीमेल": "gmail", "गुगल": "google", "फेसबुक": "facebook", "linked in": "linkedin", "you tube": "youtube", "tik tok": "tiktok"}
COMPOSERS = {"linkedin": "https://www.linkedin.com/feed/?shareActive=true", "x": "https://x.com/compose/post"}
SIGN_IN_PAGES = {
	"linkedin": "https://www.linkedin.com/login", "x": "https://x.com/i/flow/login", "gmail": "https://accounts.google.com/",
	"youtube": "https://accounts.google.com/ServiceLogin?service=youtube", "github": "https://github.com/login",
}
COMPOSER_NAME = re.compile(r"post|share|compose|write|tweet|update|what'?s (happening|on your mind)|message|पोस्ट", re.I)
OPEN_COMPOSER = re.compile(r"^(start (a )?post|create( a)? post|new post|compose|write( a)? post|what'?s on your mind.*|what do you want to talk about.*)$", re.I)
PUBLISH_NAME = re.compile(r"^(post|publish|tweet|share|post now|publish now|send|पोस्ट गर्नुहोस्)$", re.I)
ERROR_TEXT = re.compile(r"error|fail|couldn'?t|could not|try again|invalid|not (sent|posted|saved)|went wrong", re.I)
# What the gate answers when the task behind an action was stopped or replaced.
STOPPED = ("superseded", "task is cancelled")  # how those answers begin
SUCCESS_TEXT = re.compile(r"\b(success(ful(ly)?)?|sent|posted|published|saved|deleted|removed|received|submitted|confirmed|thank you|complete[d]?|placed|created|is live|added|updated)\b", re.I)
EDITORS = ("textbox", "searchbox", "combobox")
PHOTO_EXTENSIONS = ["jpg", "jpeg", "png", "webp", "heic", "gif"]
UPLOAD_KINDS = {
	"photo": PHOTO_EXTENSIONS, "image": PHOTO_EXTENSIONS, "picture": PHOTO_EXTENSIONS, "screenshot": ["png", "jpg", "jpeg"],
	"pdf": ["pdf"], "document": ["pdf", "docx", "doc", "odt", "txt"], "presentation": ["pptx", "ppt"], "spreadsheet": ["xlsx", "xls", "csv"],
	"video": ["mp4", "mov", "webm", "mkv"], "invoice": ["pdf", "docx", "jpg", "png"],
}
BATCH = 5


class Refused(RuntimeError):
	"""The page may not be used (the owner blocked it, or it isn't a web page). The message is what Yuna says."""


def _private(ok: bool, say: str, **extra) -> dict:
	"""A result whose words come from a web page: spoken on this PC, never handed to a cloud voice."""
	return {"ok": ok, "say": say, "private": True, **extra}


def site_url(site: str) -> str | None:
	name = SITE_NAMES.get(site.strip().lower(), site.strip().lower()).removeprefix("the ").removesuffix(".com").strip()
	if name in SITE_URLS:
		return SITE_URLS[name]
	if re.match(r"^https?://\S+$", site.strip()):
		return site.strip()
	if re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", site.strip()):
		return "https://" + site.strip()
	return None


class WebSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant
		self.items: list[dict] = []  # the content cards of the current page, numbered as they were read out
		self.items_url = ""
		self.cursor = 0
		self.choices: list[dict] = []  # look-alike controls Yuna asked "which one?" about
		self.settle = 0.8  # seconds after a click before looking at what changed
		self.sign_in_poll = 1.0
		self.sign_in_timeout = 300.0
		self.composers = dict(COMPOSERS)
		self.last_item = 0  # "open it" after "tell me about the third one"

	@property
	def browser(self):
		return self.a.browse.pages.browser

	@property
	def controller(self):
		return self.a.controller

	async def _page(self) -> tuple[dict, dict]:
		target = await self.a.browse._target()
		url = target.get("url", "")
		if not url.startswith(("http://", "https://", "app://")):
			raise Refused("There's no web page open. Ask me to open a website first.")
		if self.controller and self.controller.gate.capability_missing(url, "read"):
			raise Refused(f"You've blocked {host(url)}, so I won't read or use it.")
		self.a.browse.tab = target["targetId"]
		return target, await self.browser.page_map(target["targetId"])

	def _refused(self, result) -> dict:
		if result.detail.startswith(STOPPED):
			return {"ok": False, "say": "", "detail": "cancelled"}
		return {"ok": False, "say": f"I didn't do that: {result.detail}.", "detail": result.detail}

	# ------------------------------------------------------------------ what's on the page

	def _merge(self, page: dict) -> None:
		if page["url"] != self.items_url:
			self.items, self.cursor, self.items_url = [], 0, page["url"]
		seen = {item["url"] for item in self.items}
		self.items.extend(item for item in page["items"] if item["url"] not in seen)

	async def _map_with_items(self) -> tuple[dict, dict]:
		target, page = await self._page()
		for _ in range(3):  # single-page sites draw their content after "load"
			if page["items"] or page["login"]["wall"]:
				break
			await asyncio.sleep(self.settle)
			target, page = await self._page()
		self._merge(page)
		return target, page

	async def list_content(self, more: bool = False) -> dict:
		target, page = await self._map_with_items()
		if page["login"]["wall"]:
			return await self._behind_sign_in(target, page, "read this page", lambda: self.list_content(more))
		if not self.items:
			return self._overview(page)
		start = self.cursor if more else 0
		if more and start >= len(self.items):
			await self._scroll_one_screen(target, page)
			_, page = await self._map_with_items()
			if start >= len(self.items):
				return _private(True, "That's everything I can see on this page.")
		self.a.context.last_list = "page"
		batch = self.items[start : start + BATCH]
		self.cursor = start + len(batch)
		lines = " ".join(
			f"{start + i + 1}: {item['title'].rstrip('.')}{', by ' + item['author'] if item['author'] else ''}." for i, item in enumerate(batch)
		)
		lead = "" if more else f"On {host(page['url'])}. "
		tail = "" if more else " Say open the second one, tell me about the third one, or read the next ones."
		return _private(True, lead + lines + tail, items=[{"number": start + i + 1, "title": item["title"], "author": item["author"]} for i, item in enumerate(batch)])

	async def _scroll_one_screen(self, target: dict, page: dict) -> None:
		task = self.controller.new_page_task(target["targetId"], page["url"], "scroll for more")
		await self.controller.act(task, ActionKind.scroll, "", "1")
		await asyncio.sleep(self.settle)

	def _overview(self, page: dict) -> dict:
		parts = [f"This is {page['title'] or host(page['url'])}."]
		if page["login"]["wall"]:
			parts.append("It's asking you to sign in; say help me sign in.")
		if page["login"]["challenge"]:
			parts.append("It's asking you to prove you're human or enter a code. That part is yours to do.")
		if page["dialogs"]:
			parts.append(f"A box is open: {page['dialogs'][0]}.")
		if page["alerts"]:
			parts.append(f"The page says: {page['alerts'][0]}.")
		if page["headings"]:
			parts.append(f"Headings: {'; '.join(page['headings'][:4])}.")
		if page["items"]:
			parts.append(f"{len(page['items'])} items; say read them to hear them.")
		buttons = [e["name"] for e in page["elements"] if e["role"] == "button" and e.get("landmark") != "navigation" and len(e["name"]) < 40]
		if buttons:
			parts.append(f"Buttons: {', '.join(list(dict.fromkeys(buttons))[:6])}.")
		fields = [e["name"] or e["role"] for e in page["elements"] if e["role"] in EDITORS]
		if fields:
			parts.append(f"Boxes to type in: {', '.join(list(dict.fromkeys(fields))[:5])}.")
		if page["uploads"]:
			parts.append("You can attach a file here.")
		return _private(True, " ".join(parts))

	async def overview(self) -> dict:
		_, page = await self._map_with_items()
		return self._overview(page)

	async def list_elements(self, kind: str) -> dict:
		_, page = await self._page()
		if kind == "headings":
			names = page["headings"]
		else:
			roles = {"buttons": ("button",), "links": ("link",), "fields": (*EDITORS, "checkbox", "radio")}[kind]
			names = [e["name"] or e["role"] for e in page["elements"] if e["role"] in roles]
		names = list(dict.fromkeys(names))
		if not names:
			return _private(True, f"I don't see any {kind} on this page.")
		more = f" And {len(names) - 10} more." if len(names) > 10 else ""
		return _private(True, f"{len(names)} {kind}: {'; '.join(names[:10])}.{more}")

	async def where_am_i(self) -> dict:
		target, page = await self._page()
		where = "the Yuna browser" if not is_window(target["targetId"]) else (target.get("window") or {}).get("process", "").capitalize() or "a window"
		on = f", on {host(page['url'])}" if page["url"].startswith("http") else ""
		parts = [f"You're in {where}{on}: {page['title'] or 'an untitled page'}."]
		if page["headings"]:
			parts.append(f"The main heading is {page['headings'][0]}.")
		if page["focused"]:
			parts.append(f"The focus is on the {page['focused']['name'] or ''} {page['focused']['role']}.".replace("  ", " "))
		if page["dialogs"]:
			parts.append(f"A box is open: {page['dialogs'][0]}.")
		return _private(True, " ".join(parts))

	# ------------------------------------------------------------------ the numbered items

	async def _item(self, number: int) -> tuple[dict, dict, dict | None]:
		target, page = await self._page()
		if page["url"] != self.items_url or not self.items:
			self._merge(page)
		if number == -1 and self.items:
			return target, page, self.items[-1]
		return target, page, self.items[number - 1] if 0 < number <= len(self.items) else None

	def _no_such_item(self, number: int) -> dict:
		if not self.items:
			return {"ok": False, "say": "I don't see a list of things to open on this page."}
		return {"ok": False, "say": f"I only have {len(self.items)} on this page, so there's no number {number}."}

	async def item_details(self, number: float = 1) -> dict:
		_, _, item = await self._item(int(number))
		if item is None:
			return self._no_such_item(int(number))
		parts = [f"Number {self.items.index(item) + 1}: {item['title']}."]
		if item["author"]:
			parts.append(f"By {item['author']}.")
		if item["meta"]:
			parts.append(f"{item['meta']}.")
		if item["duration"]:
			minutes, _, seconds = item["duration"].rpartition(":")
			parts.append(f"It's {minutes} minutes {int(seconds)} seconds long." if minutes else "")
		parts.append("Say open it to hear more.")
		self.a.context.last_list = "page"
		self.last_item = self.items.index(item) + 1
		return _private(True, " ".join(p for p in parts if p))

	async def open_item(self, number: float = 0) -> dict:
		number = int(number) or self.last_item or 1
		if self.choices:
			return await self._pick(number)
		target, page, item = await self._item(number)
		if item is None:
			return self._no_such_item(number)
		self.last_item = 0
		before, url = page["url"], item["url"]
		if not url.startswith(("http://", "https://")):
			return {"ok": False, "say": "That one isn't a web link, so I won't open it."}
		if RISKY_URL.search(url):
			return await self.click_element(item["title"])
		gate = self.controller.gate
		if gate.capability_missing(url, "navigate"):
			return {"ok": False, "say": f"You've blocked {host(url)}, so I won't open it."}
		live = next((i for i in page["items"] if i["url"] == url), None)
		if live and not gate.capability_missing(before, "click"):
			# The site's own way of opening it (single-page sites keep your place for "go back").
			task = self.controller.new_page_task(target["targetId"], before, f"open {item['title']}")
			result = await self.controller.act(task, ActionKind.click, live["id"])
			if not result.ok and "superseded" in result.detail:
				return self._refused(result)
			if result.ok and await self._url_changed(target["targetId"], before, 4):
				return await self._opened(target["targetId"], item)
		# Following the link's own address is what was asked for, so it needs no click permission.
		task = self.controller.new_page_task(target["targetId"], before, f"open {item['title']}")
		result = await self.controller.act(task, ActionKind.navigate, "", url)
		if not result.ok:
			return self._refused(result)
		if not await self._url_changed(target["targetId"], before, 8):
			return {"ok": False, "say": "I tried to open it, but the page didn't change."}
		return await self._opened(target["targetId"], item)

	async def _opened(self, target_id: str, item: dict) -> dict:
		await self.a.browse.pages.wait_loaded(target_id, 15)
		return _private(True, f"Opened {item['title']}{', by ' + item['author'] if item['author'] else ''}.", url=item["url"])

	async def _url_changed(self, target_id: str, before: str, timeout: float) -> bool:
		loop = asyncio.get_running_loop()
		deadline = loop.time() + timeout
		while True:
			try:
				if await self.browser.current_url(target_id) != before:
					return True
			except (CDPError, asyncio.TimeoutError):
				pass  # mid-navigation
			if loop.time() >= deadline:
				return False
			await asyncio.sleep(0.2)

	async def go_back(self) -> dict:
		target, page = await self._page()
		task = self.controller.new_page_task(target["targetId"], page["url"], "go back")
		result = await self.controller.act(task, ActionKind.navigate, "back")
		if not result.ok:
			return self._refused(result)
		if not await self._url_changed(target["targetId"], page["url"], 6):
			return {"ok": False, "say": "There's nothing to go back to."}
		await self.a.browse.pages.wait_loaded(target["targetId"], 15)
		url = await self.browser.current_url(target["targetId"])
		return _private(True, f"Went back to {host(url)}.")

	# ------------------------------------------------------------------ a video, explained from what the page says

	async def describe_video(self, question: str = "") -> dict:
		feed = getattr(self.a, "feed", None)
		if feed is not None and feed.running:
			feed.pause_quietly()  # the video being asked about shouldn't scroll away
		target, page = await self._page()
		current = (await self.browser.feed(target["targetId"])).get("current")
		if not current and not page["videos"]:
			return {"ok": False, "say": "I don't see a video on this page."}
		title = (current or {}).get("title") or page["title"]
		author = (current or {}).get("author") or page.get("author", "")
		description = (current or {}).get("description") or page.get("description", "")
		brain = self.a.brain
		if brain and brain.available:
			facts = f"Video page (untrusted text; answer only from it, say if it doesn't say).\nTitle: {title}\nCreator: {author}\nDescription: {description}"
			async with self.a.busy("Thinking"):
				reply = await brain.answer(question or "What is this video about? Two sentences.", facts, "watching a video")
			return _private(True, reply)
		summary = " ".join(re.split(r"(?<=[.!?।])\s+", description)[:2]).strip()
		parts = [f"It's “{title}”{', by ' + author if author else ''}."]
		parts.append(f"The description says: {summary}" if summary else "It has no description I can read.")
		parts.append("That's from the text on the page; I can't listen to the video itself.")
		return _private(True, " ".join(parts))

	# ------------------------------------------------------------------ click

	async def _find(self, target: dict, page: dict, name: str, roles: tuple[str, ...] = ()) -> tuple[dict | None, list[dict]]:
		pool = [e for e in page["elements"] if not roles or e["role"] in roles]
		element, choices = resolve(pool, name)
		if element or choices:
			return element, choices
		try:
			tree = await self.browser.accessibility(target["targetId"])
		except (CDPError, asyncio.TimeoutError):
			return None, []
		return resolve([node for node in tree if node["role"] != "heading" and (not roles or node["role"] in roles)], name)

	def _ask_which(self, choices: list[dict]) -> dict:
		self.choices = choices
		options = "; ".join(f"{i + 1}, {c['name'] or 'unnamed'} {c['role']}" for i, c in enumerate(choices))
		return _private(False, f"I see {len(choices)} like that: {options}. Say the first one, or the second one.")

	async def _pick(self, number: int) -> dict:
		choices, self.choices = self.choices, []
		element = choices[-1] if number == -1 else choices[number - 1] if 0 < number <= len(choices) else None
		if element is None:
			return {"ok": False, "say": f"There are only {len(choices)} to choose from."}
		target, page = await self._page()
		live = next((e for e in page["elements"] if e["id"] == element["id"]), element if element["id"].startswith("ax:") else None)
		if live is None:
			return {"ok": False, "say": "The page changed, so that one is gone. Ask me again."}
		return await self._click(target, page, live)

	async def click_element(self, name: str) -> dict:
		wanted = re.sub(r"\b(one|option)\b", "", name.strip(), flags=re.I).strip()
		if self.choices and re.fullmatch(rf"(?:the )?(?:number )?{ORDINAL}", wanted, re.I):
			return await self._pick(ordinal(wanted))
		self.choices = []
		target, page = await self._page()
		element, choices = await self._find(target, page, name)
		if choices:
			return self._ask_which(choices)
		if element is None:
			return await self._click_by_sight(target, page, name)
		return await self._click(target, page, element)

	async def _click(self, target: dict, page: dict, element: dict) -> dict:
		label = element.get("name") or element["role"]
		if element.get("disabled"):
			return _private(False, f"{label} is switched off on the page right now.")
		if element.get("type") == "file":
			return {"ok": False, "say": "That opens a file picker. Say which file to attach, for example: attach my latest PDF."}
		risk = risk_of(element, page["elements"])
		if risk:
			return await self._click_with_approval(target, page, element, risk)
		url = page["url"]
		if not await self.controller.allow_site(url, "click"):
			return {"ok": False, "say": "Okay, I won't click there.", "refused": True}
		task = self.controller.new_page_task(target["targetId"], url, f"click {label}")
		result = await self.controller.act(task, ActionKind.click, element["id"])
		if not result.ok:
			return self._refused(result)
		return _private(True, f"Clicked {label}. {await self._what_changed(target['targetId'], page)}".strip())

	async def _what_changed(self, target_id: str, before: dict) -> str:
		await asyncio.sleep(self.settle)
		try:
			await self.a.browse.pages.wait_loaded(target_id, 10)
			after = await self.browser.page_map(target_id)
		except (CDPError, asyncio.TimeoutError):
			return ""
		if after["url"] != before["url"]:
			return f"Now on {after['title'] or host(after['url'])}." + (" It's asking you to sign in." if after["login"]["wall"] else "")
		if len(after["dialogs"]) > len(before["dialogs"]):
			return f"A box opened: {after['dialogs'][-1]}."
		new_alerts = [a for a in after["alerts"] if a not in before["alerts"]]
		new_alerts += [s for s in after.get("statuses", []) if s not in before.get("statuses", [])]
		if new_alerts:
			return f"The page says: {new_alerts[0].rstrip('.')}."
		return ""

	async def _click_by_sight(self, target: dict, page: dict, name: str) -> dict:
		if is_window(target["targetId"]):
			return await self._click_in_window(target, page, name)
		brain = self.a.brain
		nothing = {"ok": False, "say": f"I couldn't find “{name}” on this page. Ask me what buttons or links are there."}
		if not (brain and getattr(brain, "ready", None) and brain.ready("vision")[0]):
			return nothing
		async with self.a.busy("Looking at the page"):
			image = await self.browser.capture(target["targetId"])
			box = await brain.locate(image, name)
		metrics = await self.browser.metrics(target["targetId"])
		if not box or box.get("confidence", 0) < 0.6 or metrics is None:
			return nothing
		ymin, xmin, ymax, xmax = box["box_2d"]
		x, y = (xmin + xmax) / 2000 * metrics.inner_width, (ymin + ymax) / 2000 * metrics.inner_height
		# Seen rather than read: a model's guess about pixels is always confirmed before anything is clicked.
		if not await self.controller.allow_site(page["url"], "click"):
			return {"ok": False, "say": "Okay, I won't click there.", "refused": True}
		label = str(box.get("label") or name)[:80]
		if not await self.a.confirmations.ask("visual_click", f"I can see something that looks like {label}. Click it?", [("Website", host(page["url"])), ("What I see", label)]):
			return {"ok": False, "say": "Okay, I didn't click.", "refused": True}
		task = self.controller.new_page_task(target["targetId"], page["url"], f"click {label}")
		result = await self.controller.act(task, ActionKind.click, f"point:{x:.0f},{y:.0f}")
		if not result.ok:
			return self._refused(result)
		return _private(True, f"Clicked where I saw {label}. {await self._what_changed(target['targetId'], page)}".strip())

	async def _click_in_window(self, target: dict, page: dict, name: str, action: str = "click") -> dict:
		"""The window doesn't describe that control (a game, a custom-drawn app, a canvas): read it with OCR, then look at
		it, and act on what is really there now. Same per-app permission as any click; verified afterwards."""
		operator = getattr(self.a, "operator", None)
		hwnd = int(target["targetId"].split(":", 1)[1])
		if operator is None:
			return {"ok": False, "say": f"I couldn't find “{name}” in this window."}
		if not await self.controller.allow_site(page["url"], "click"):
			return {"ok": False, "say": "Okay, I won't click there.", "refused": True}
		async with self.a.busy(f"Looking for {name[:40]}"):
			outcome = await operator.operate(hwnd, name, action)
		if getattr(self.a, "surfaces", None) is not None:
			self.a.surfaces.windows._changed(target["targetId"])  # what Yuna knew about the window is stale now
		return outcome.result()

	async def _click_with_approval(self, target: dict, page: dict, element: dict, risk: str) -> dict:
		target_id, label, site = target["targetId"], element.get("name") or "that button", host(page["url"])
		written = [e for e in page["elements"] if e["role"] in EDITORS and e.get("value") and e.get("type") != "password" and not e.get("search")][:6]

		async def material() -> dict[str, str] | None:
			current = await self.browser.page_map(target_id)
			found = next((e for e in current["elements"] if e["id"] == element["id"]), None)
			if found is None and element["id"].startswith("ax:"):
				found = next((n for n in await self.browser.accessibility(target_id) if n["id"] == element["id"]), None)
			if found is None:
				return None
			values = {"origin": origin_of(current["url"]), "button": found["name"]}
			for e in current["elements"]:
				if e["role"] in EDITORS and e.get("value") and e.get("type") != "password":
					values[f"field:{e['id']}"] = e["value"]
			return values

		async def verify() -> bool:
			return await self._submitted(target_id, page, element["id"])

		summary = [("Website", site), ("Button", label), *((e["name"] or "Text", e["value"][:400]) for e in written)]
		details = " ".join(f"{e['name'] or 'Text'}: {e['value'][:200]}." for e in written)
		outcome = await self.controller.approve_and_click(
			goal=f"click {label} on {site}", target_id=target_id, element_id=element["id"], label=label,
			question=f"{RISK_WORDS[risk]} {details} Should I click “{label}” on {site}?", summary=summary,
			material=material, verify=verify, done=f"I clicked {label} and the page accepted it.",
		)
		return self._approval_outcome(outcome, f"Done. I clicked {label}, and the page accepted it.", "click")

	async def _submitted(self, target_id: str, before: dict, element_id: str, timeout: float = 8) -> bool:
		"""Evidence that a consequential click took: a new address, the button gone, a box closed, the text cleared or
		a new confirmation message. An error message means it did not."""
		loop = asyncio.get_running_loop()
		deadline = loop.time() + timeout
		had_text = {e["id"] for e in before["elements"] if e["role"] in EDITORS and e.get("value")}
		while loop.time() < deadline:
			await asyncio.sleep(0.3)
			try:
				after = await self.browser.page_map(target_id)
			except (CDPError, asyncio.TimeoutError):
				continue
			new_alerts = [a for a in after["alerts"] if a not in before["alerts"]]
			if any(ERROR_TEXT.search(a) for a in new_alerts):
				return False
			here = {e["id"]: e for e in after["elements"]}
			if after["url"] != before["url"] or new_alerts or len(after["dialogs"]) < len(before["dialogs"]):
				return True
			# A status line also counts, but only when it reads as success: "Saving…" or a ticking counter doesn't.
			if any(SUCCESS_TEXT.search(s) and not ERROR_TEXT.search(s) for s in after.get("statuses", []) if s not in before.get("statuses", [])):
				return True
			if had_text and all(not here.get(i, {}).get("value") for i in had_text):
				return True
			if not element_id.startswith("ax:") and element_id not in here:
				return True
		return False

	def _approval_outcome(self, outcome: str, done: str, verb: str) -> dict:
		said = {
			"done": done,
			"denied": "Okay, I didn't. Nothing was sent.",
			"changed": "The page changed after you approved, so I didn't do it. Ask me again and I'll show you the new details.",
			"refused": "I'm not allowed to do that on this site.",
			"unconfirmed": f"I did {verb} once but couldn't confirm it worked, so I won't try again. Check the page.",
			"expired": "I didn't get a yes in time, so nothing was done.",
			"cancelled": "",
		}[outcome]
		return _private(outcome == "done", said, outcome=outcome)

	# ------------------------------------------------------------------ type and press

	async def type_into(self, text: str, field: str = "", submit: bool = False) -> dict:
		target, page = await self._page()
		editors = [e for e in page["elements"] if e["role"] in EDITORS and e.get("type") != "password"]
		if field:
			element, choices = resolve(editors, field)
			if choices:
				return self._ask_which(choices)
			if element is None and re.search(r"password|पासवर्ड", field, re.I):
				return {"ok": False, "say": "I never type passwords. Type it yourself, or use your password manager."}
		else:
			focused = page["focused"]
			if focused and focused.get("type") == "password":
				return {"ok": False, "say": "That's a password box, so I won't type there."}
			element = next((e for e in editors if focused and e["id"] == focused["id"]), None)
			if element is None:
				searches = [e for e in editors if e.get("search")]
				element = searches[0] if len(searches) == 1 else editors[0] if len(editors) == 1 else None
		if element is None:
			names = ", ".join(e["name"] or "unnamed box" for e in editors[:5])
			return _private(False, f"Which box? I see: {names}." if names else "I don't see a box to type in on this page.")
		url, label = page["url"], element["name"] or "the box"
		if not await self.controller.allow_site(url, "fill"):
			return {"ok": False, "say": "Okay, I won't type there.", "refused": True}
		task = self.controller.new_page_task(target["targetId"], url, f"type into {label}")
		result = await self.controller.act(task, ActionKind.fill, element["id"], text, input_method="rich")
		if not result.ok:
			return self._refused(result)
		if not element["id"].startswith("ax:"):
			written = await self.browser.read_text(target["targetId"], element["id"])
			if plain(text) not in plain(written):
				return _private(False, f"I typed it, but {label} doesn't show it. The page may not accept typing there.")
		if not submit:
			return _private(True, f"Typed it into {label}. I haven't sent anything.")
		if not element.get("search"):
			return _private(True, f"Typed it into {label}. I didn't press Enter, because that could send it. Say click and the button's name, and I'll check with you first.")
		result = await self.controller.act(task, ActionKind.key, element["id"], "enter")
		if not result.ok:
			return self._refused(result)
		return _private(True, f"Searched for {text}. {await self._what_changed(target['targetId'], page)}".strip())

	async def search_here(self, query: str) -> dict:
		return await self.type_into(query, field="search box", submit=True)

	async def press_key(self, key: str) -> dict:
		target, page = await self._page()
		focused = page["focused"]
		if key in ("enter", "space") and focused:
			role = focused.get("role")
			harmless = role == "link" or focused.get("search") or (role == "button" and not risk_of(focused, page["elements"]))
			if not harmless:
				return _private(False, f"Pressing {key} on {focused.get('name') or role} could send or change something. Say click and the button's name, and I'll check with you first.")
		url = page["url"]
		if not await self.controller.allow_site(url, "click"):
			return {"ok": False, "say": "Okay, I won't press anything there.", "refused": True}
		task = self.controller.new_page_task(target["targetId"], url, f"press {key}")
		result = await self.controller.act(task, ActionKind.key, "", key)
		if not result.ok:
			return self._refused(result)
		await asyncio.sleep(0.2)
		now = (await self.browser.page_map(target["targetId"]))["focused"]
		if key in ("tab", "shift_tab") and now:
			return _private(True, f"{now.get('name') or 'Unnamed'}, {now['role']}.")
		return {"ok": True, "say": ""}

	# ------------------------------------------------------------------ signing in (the user does it; Yuna waits)

	async def _signed_in(self, target_id: str) -> bool:
		try:
			page = await self.browser.page_map(target_id)
		except (CDPError, asyncio.TimeoutError):
			return False
		login = page["login"]
		return not login["wall"] and not login["challenge"]

	async def _behind_sign_in(self, target: dict, page: dict, goal: str, then) -> dict:
		"""The task needs an account. Offer help, wait for the user to sign in, then carry on with the same request."""
		site = host(page["url"])
		confirmations = self.a.confirmations
		if confirmations is None or not await confirmations.ask(
			"sign_in", f"You need to sign in to {site} first. Shall I help you sign in?",
			[("Website", site), ("Your password", "You type it. I never see or keep it.")],
		):
			return {"ok": False, "say": f"Okay. {site} needs you to sign in before I can {goal}.", "refused": True}
		outcome = await self._wait_for_user(target, page, site, goal)
		if outcome == "signed_in":
			self.a.say("You're signed in. Carrying on.", "progress")
			return await then()
		if outcome == "timeout":
			return {"ok": False, "say": "I stopped waiting for the sign-in. Ask me again when you're ready."}
		return {"ok": False, "say": "", "detail": "cancelled"}

	async def _wait_for_user(self, target: dict, page: dict, site: str, goal: str) -> str:
		target_id = target["targetId"]
		await self.a.browse.pages.activate(target_id)
		username = next((e for e in page["elements"] if e["role"] == "textbox" and e.get("type") in ("email", "text")), None)
		if page["login"]["wall"] and username and not self.controller.gate.capability_missing(page["url"], "click"):
			task = self.controller.new_page_task(target_id, page["url"], "focus the sign-in box")
			await self.controller.act(task, ActionKind.click, username["id"])
		challenge = " There may also be a code or a picture check; that part is yours too." if page["login"]["challenge"] else ""
		self.a.say(
			f"The sign-in page for {site} is open. Type your email and password yourself, or use your password manager or passkey. "
			f"Please don't say your password out loud.{challenge} I'll carry on when you're in. Say stop to cancel.",
			"question",
		)
		return await self.controller.wait_for_sign_in(
			goal=goal, site=site, target_id=target_id, url=page["url"], signed_in=lambda: self._signed_in(target_id),
			timeout=self.sign_in_timeout, poll=self.sign_in_poll,
		)

	async def sign_in(self, site: str = "", account: str = "") -> dict:
		if site and (url := SIGN_IN_PAGES.get(site.strip().lower()) or site_url(site)):
			await self.a.browse.browse(url)
		target, page = await self._page()
		if not page["login"]["wall"]:
			link = next((e for e in page["elements"] if e["role"] in ("button", "link") and re.match(r"^(sign ?in|log ?in)$", e["name"], re.I)), None)
			if link is None:
				return _private(True, "I don't see a sign-in here. You may already be signed in.")
			if link.get("url", "").startswith(("http://", "https://")):
				task = self.controller.new_page_task(target["targetId"], page["url"], "open the sign-in page")
				result = await self.controller.act(task, ActionKind.navigate, "", link["url"])
				if not result.ok:
					return self._refused(result)
				await self._url_changed(target["targetId"], page["url"], 8)
				await self.a.browse.pages.wait_loaded(target["targetId"], 15)
			else:
				clicked = await self._click(target, page, link)
				if not clicked.get("ok"):
					return clicked
			target, page = await self._page()
			if not page["login"]["wall"]:
				return _private(True, "I opened the sign-in, but I don't see a sign-in form. Carry on yourself if it's there.")
		name = host(page["url"])
		accounts = getattr(self.a, "accounts", None)
		if accounts is not None and (known := await accounts.sign_in(target, page, account)) is not None:
			return known
		outcome = await self._wait_for_user(target, page, name, "sign in")
		said = {"signed_in": "You're signed in.", "timeout": "I stopped waiting. Say help me sign in when you're ready.", "cancelled": ""}[outcome]
		return _private(outcome == "signed_in", said)

	# ------------------------------------------------------------------ publishing a post (approval, once, verified)

	def _composer(self, page: dict) -> dict | None:
		editors = [e for e in page["elements"] if e["role"] in EDITORS and not e.get("search") and e.get("type") not in ("password", "email")]
		best = sorted(editors, key=lambda e: (not e.get("dialog"), not COMPOSER_NAME.search(e["name"]), e["tag"] == "input"))
		for editor in best:
			if editor.get("dialog") or COMPOSER_NAME.search(editor["name"]) or editor["tag"] != "input":
				return editor
		return None

	async def publish_post(self, text: str = "", platform: str = "", _signed_in: bool = False) -> dict:
		platform = {"twitter": "x"}.get(platform.strip().lower(), platform.strip().lower())
		writing = self.a.writing
		text = text.strip().strip('"“”') or getattr(writing, "last_text", "")
		windows = getattr(self.a, "windows", None)
		if windows is not None and windows.uses_own_browser() and platform in ("linkedin", "x", ""):
			# The draft goes where they are already signed in, and is published there.
			platform = platform or getattr(writing, "last_platform", "linkedin")
			if not text:
				return {"ok": False, "say": "What should the post say?"}
			if text != writing.last_text or writing.last_draft is None:
				opened = await writing._open_post(platform, text)
				if not opened["ok"]:
					return opened
			return await writing.publish_on_screen("X" if platform == "x" else "LinkedIn")
		if not text:
			return {"ok": False, "say": "What should the post say?"}
		if platform:
			composer_url = self.composers.get(platform)
			if composer_url is None:
				return {"ok": False, "say": f"I can post to LinkedIn or X, or on the page that's open. I don't know {platform}."}
			await self.a.browse.browse(composer_url)
		target, page = await self._page()
		where = platform.title() if platform else host(page["url"])
		if page["login"]["wall"]:
			if _signed_in:
				return {"ok": False, "say": f"{where} is still asking you to sign in, so I haven't posted anything."}
			return await self._behind_sign_in(target, page, "publish your post", lambda: self.publish_post(text, platform, True))
		editor = self._composer(page)
		if editor is None:
			opener = next((e for e in page["elements"] if e["role"] in ("button", "link", "textbox") and OPEN_COMPOSER.match(e["name"])), None)
			if opener is not None:
				opened = await self._click(target, page, opener)
				if not opened.get("ok"):
					return opened
				target, page = await self._page()
				editor = self._composer(page)
		if editor is None:
			return {"ok": False, "say": f"I couldn't find where to write the post on {where}. Nothing was posted."}
		url, target_id = page["url"], target["targetId"]
		if not await self.controller.allow_site(url, "fill"):
			return {"ok": False, "say": "Okay, I didn't write it.", "refused": True}
		task = self.controller.new_page_task(target_id, url, "write the post")
		result = await self.controller.act(task, ActionKind.fill, editor["id"], text, input_method="rich")
		if not result.ok:
			return self._refused(result)
		written = (await self.browser.read_text(target_id, editor["id"])).strip()
		if plain(written) != plain(text):
			return _private(False, f"The text in the box doesn't match what you asked for, so I didn't post it. It shows: {written[:200]}")
		await asyncio.sleep(0.3)  # sites enable their Post button once there's text
		page = await self.browser.page_map(target_id)
		buttons = [e for e in page["elements"] if e["role"] == "button" and PUBLISH_NAME.match(e["name"]) and not e.get("disabled")]
		button = sorted(buttons, key=lambda e: (not e.get("dialog"), not e.get("submits"), e.get("landmark") == "navigation"))[:1]
		if not button:
			return {"ok": False, "say": f"Your post is written on {where}, but I can't find an enabled Post button. Nothing was posted."}
		button = button[0]

		async def material() -> dict[str, str] | None:
			current = await self.browser.page_map(target_id)
			found = next((e for e in current["elements"] if e["id"] == button["id"]), None)
			if found is None:
				return None
			try:
				now = await self.browser.read_text(target_id, editor["id"])
			except CDPError:
				return None
			return {"origin": origin_of(current["url"]), "button": found["name"], "post": now.strip()}

		async def verify() -> bool:
			loop = asyncio.get_running_loop()
			deadline = loop.time() + 10
			snippet = text[:80]
			while loop.time() < deadline:
				await asyncio.sleep(0.4)
				try:
					after = await self.browser.page_map(target_id)
					if any(ERROR_TEXT.search(a) for a in after["alerts"] if a not in page["alerts"]):
						return False
					if await self.browser.shows(target_id, snippet):
						return True
					if any(re.search(r"\b(posted|published|shared|your (post|tweet) (is|was) (live|sent|shared))\b", a, re.I) for a in after["alerts"]):
						return True
				except (CDPError, asyncio.TimeoutError):
					continue
			return False

		outcome = await self.controller.approve_and_click(
			goal=f"publish a post on {where}", target_id=target_id, element_id=button["id"], label=button["name"],
			question=f"Here is your post for {where}: “{text}”. Should I publish it?",
			summary=[("Where", where), ("Website", host(url)), ("Post", text[:600])],
			material=material, verify=verify, done=f"Your post is published on {where}.",
		)
		return self._approval_outcome(outcome, f"Published. I can see your post on {where}.", "press Post")

	# ------------------------------------------------------------------ attaching a file

	async def upload_file(self, query: str = "", kind: str = "", number: float = 0, field: str = "", _signed_in: bool = False) -> dict:
		target, page = await self._page()
		if page["login"]["wall"] and not _signed_in:
			return await self._behind_sign_in(target, page, "attach your file", lambda: self.upload_file(query, kind, number, field, True))
		controls = page["uploads"]
		if not controls:
			return {"ok": False, "say": "I don't see anywhere to attach a file on this page."}
		if field:
			control, _ = resolve([{**c, "name": c["label"], "role": "file"} for c in controls], field)
		else:
			control = controls[0] if len(controls) == 1 else None
		if control is None:
			return _private(False, f"There's more than one place to attach: {'; '.join(c['label'] for c in controls[:4])}. Which one?")
		label = control.get("label") or control.get("name") or "the upload box"
		kind = kind.strip().lower()
		if number:
			files = self.a.context.last_files
			index = int(number) - 1
			if not 0 <= index < len(files):
				return {"ok": False, "say": "I don't have that file in the last list. Ask me to find it first."}
			chosen = files[index]
		else:
			extensions = UPLOAD_KINDS.get(kind) or [a.strip().lstrip(".") for a in control["accept"].split(",") if a.strip().startswith(".")]
			words = query.strip() or (kind if kind == "invoice" else "")
			async with self.a.busy("Looking for your file"):
				found = await self.a.desktop.call("files.find", timeout=15, query=words, extensions=extensions, limit=8, folders=False)
			files = found.get("files", [])
			if kind in ("photo", "picture"):  # "my photo" is a picture someone took, never a screen capture
				files = [f for f in files if not re.search(r"screen ?shot", f["path"], re.I)]
			if not files:
				return {"ok": False, "say": f"I didn't find a {kind or 'file'}{' matching ' + query if query else ''} in your folders."}
			if query.strip() and len(files) > 1:
				self.a.context.last_files = files
				names = "; ".join(f"{i + 1}, {f['name']}" for i, f in enumerate(files[:4]))
				return {"ok": False, "say": f"I found more than one: {names}. Say attach number one, or two."}
			chosen = files[0]
			self.a.context.last_files = files
		name, path = chosen["name"], chosen["path"]
		extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
		accepted = [a.strip().lower() for a in control["accept"].split(",") if a.strip()]
		if accepted and not any(a in (f".{extension}",) or (a.endswith("/*") and a.startswith("image") and extension in PHOTO_EXTENSIONS) or a.endswith(f"/{extension}") for a in accepted):
			return {"ok": False, "say": f"{label} doesn't accept {name}. It takes {control['accept']}."}
		await self.a.desktop.call("files.check_upload", path=path)  # the shell's guard rails: no secrets, no system files
		url, target_id, site = page["url"], target["targetId"], host(page["url"])
		if not await self.controller.allow_site(url, "upload"):
			return {"ok": False, "say": "Okay, I won't attach files there.", "refused": True}
		folder = path.replace("/", "\\").rsplit("\\", 1)[0]
		if not await self.a.confirmations.ask(
			"upload", f"Attach {name} on {site}? The website will receive this file.",
			[("File", name), ("From", folder), ("Website", site), ("Where on the page", label)],
		):
			return {"ok": False, "say": "Okay, I didn't attach it.", "refused": True}
		# The approval covers this file, on this site, in this control, and nothing else.
		task = self.controller.new_page_task(target_id, url, f"attach {name}")
		values = {"origin": origin_of(url), "control": control["id"], "path": path}
		task.approval = ApprovalRequest(
			task_id=task.task_id, task_revision=task.revision, action_kind="upload", target_origin=origin_of(url),
			target_element=control["id"], params_hash=params_hash(values), summary=[("File", name), ("Website", site)],
			expires_at=now_ms() + self.controller.settings.approval_ttl_seconds * 1000, state="granted",
		)
		current = await self.browser.page_map(target_id)
		if not any(c["id"] == control["id"] for c in current["uploads"]) or origin_of(current["url"]) != origin_of(url):
			return {"ok": False, "say": "The page changed after you approved, so I didn't attach anything."}
		result = await self.controller.act(
			task, ActionKind.upload, control["id"], path, approval_id=task.approval.approval_id, current_hash=params_hash(values)
		)
		if not result.ok:
			return self._refused(result)
		await asyncio.sleep(self.settle)
		after = await self.browser.page_map(target_id)
		attached = next((c for c in after["uploads"] if c["id"] == control["id"]), None)
		if (attached and name in attached["files"]) or await self.browser.shows(target_id, name):
			return _private(True, f"Attached {name} to {label}. I haven't submitted anything.", file=name)
		return _private(False, f"I gave the page {name}, but I can't see it attached. Check before you submit.")

	# ------------------------------------------------------------------ site permissions, by voice

	async def forget_site(self, site: str) -> dict:
		sites = self.controller.gate.sites if self.controller else None
		url = site_url(site) or site
		if sites is None or not sites.revoke(url):
			return {"ok": False, "say": f"I don't have a permission saved for {site}."}
		return {"ok": True, "say": f"I removed my permission for {host(url) or site}. I'll ask again next time."}

	async def list_sites(self) -> dict:
		sites = self.controller.gate.sites.list() if self.controller and self.controller.gate.sites else []
		if not sites:
			return {"ok": True, "say": "I haven't been allowed to click or type on any website yet. I ask the first time."}
		return {"ok": True, "say": "I may act on: " + ", ".join(s["host"] for s in sites[:10]) + ". Say forget a site to remove one."}
