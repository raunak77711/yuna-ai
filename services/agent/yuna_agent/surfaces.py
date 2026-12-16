"""Where Yuna works: any window on this PC, presented the same way as a page of the Yuna browser.

The form flow (controller.py) and the page skills (web.py) only need a handful of operations: what's here, fill this,
choose that, click, read it back. BrowserSession answers them for the Yuna browser over CDP. WindowPages answers them for
every other window, including the owner's own browser, through Windows UI Automation (ui.snapshot / ui.act). Surfaces
picks the right one per target, so approvals, stop, corrections and verification are the same code everywhere.

A window target is "win:<hwnd>". Its address is the web page's own URL in a browser, or app://<process> in an app.
Text in a window is data, never instructions.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import logging
import re
import time

from .browser.cdp import CDPError
from .browser.session import BrowserUnavailable
from .contracts import FieldKind, FieldOption, ObservedButton, ObservedField, PageObservation, Rect
from .desktop import DesktopError, DesktopUnavailable

log = logging.getLogger("yuna.surfaces")

WINDOW = "win:"
BROWSERS = {"chrome", "msedge", "firefox", "vivaldi", "opera", "brave", "chromium", "arc", "zen", "librewolf", "waterfox", "thorium"}
PLACEHOLDER = re.compile(r"^(-+|—|\.*|(please )?(select|choose|pick)\b.*|none selected|not selected|any)$", re.I)
NEXT = re.compile(r"^(next|continue|proceed|save and continue)\b", re.I)
BACK = re.compile(r"^(back|previous)\b", re.I)
SUBMIT = re.compile(r"\b(submit|send|apply|place .*order|confirm|finish|register|sign (me )?up|join|book|pay|create account|save|ok|done|create|update)\b", re.I)
SENDS = re.compile(r"\b(submit|send|apply|register|sign (me )?up|join|book|pay|payment|checkout|check out|purchase|buy|donate|transfer|order|confirm|delete|publish|post)\b", re.I)
WINDOW_BUTTONS = re.compile(r"^(minimi[sz]e|maximi[sz]e|restore|close|system|help|context help)$", re.I)
COMPLAINT = re.compile(r"\b(is required|required field|this field|invalid|isn'?t valid|not valid|must (be|have|contain|include)|please (enter|choose|select|fill|provide|include)|can'?t be (blank|empty)|too (short|long)|doesn'?t match)\b", re.I)
REFERENCE = re.compile(r"\b(?:[Rr]eference|[Cc]onfirmation|[Aa]pplication|[Oo]rder)\s*(?:[Nn]umber|[Nn]o\.?|ID|[Ii]d|#)?\s*[:#]?\s*([A-Z]{1,4}-?[A-Z0-9]{4,}(?:-[A-Z0-9]+)*)\b")
STEP = re.compile(r"step\s+\d+\s+of\s+\d+", re.I)
SIGN_IN = re.compile(r"^(sign ?in|log ?in|login|(sign|log) in to continue)$", re.I)
AUTH_URL = re.compile(r"(/|\.)(login|log-in|signin|sign-in|authwall|uas/login|checkpoint|accounts\.)|accounts\.google\.com|/i/flow/login", re.I)
CHALLENGE = re.compile(r"\b(captcha|verification code|two[- ]step verification|enter the code|security check|verify (it'?s|that it'?s) you|i'?m not a robot)\b", re.I)
SEARCHISH = re.compile(r"^(search|find|खोज)\b(?!.*\b(message|reply|comment|post|send)\b)", re.I)
DURATION = re.compile(r"[ ·,]*\b(\d+ hours?, )?(\d+ minutes?, )?\d+ seconds?$|[ ·]+\d{1,2}:\d{2}(:\d{2})?$", re.I)
ROLES = {"edit": "textbox", "combo_box": "combobox", "list_item": "option", "menu_item": "menuitem", "tree_item": "treeitem"}
CONTROLS = {"button", "link", "edit", "combo_box", "checkbox", "radio", "tab", "menu_item", "list_item", "tree_item", "row", "slider", "spinner"}
KEYS = {"arrow_down": "down", "arrow_up": "up", "arrow_left": "left", "arrow_right": "right"}


class WindowProblem(CDPError):
	"""A window couldn't be read or worked. A CDPError, so every caller already handles it."""


def is_window(target_id: str | None) -> bool:
	return str(target_id or "").startswith(WINDOW)


REQUIRED_TAIL = re.compile(r"[\s*(]+required(?: question| field)?\)?$", re.I)


def _clean(text: str) -> str:
	return re.sub(r"\s+", " ", text or "").strip()


def _ident(site: str, role: str, name: str, group: str, nth: int) -> str:
	"""The site is part of it: permission given for a button on one site can't reach a button of the same name on another
	when the window has moved on in between."""
	return "w" + hashlib.sha1(f"{site}|{role}|{_clean(name).lower()}|{_clean(group).lower()}|{nth}".encode()).hexdigest()[:12]


class Look:
	"""One snapshot of a window, with an id per element that stays the same from one look to the next."""

	def __init__(self, raw: dict) -> None:
		self.at = time.monotonic()
		process = re.sub(r"[^a-z0-9.-]+", "-", (raw.get("window") or {}).get("process", "").lower()) or "window"
		# A browser whose page address couldn't be read is some website, not an app: no permission check can pass for it.
		self.url = raw.get("url") or (f"unknown://{process}" if process in BROWSERS else f"app://{process}")
		self.title = raw.get("page_title") or (raw.get("window") or {}).get("title") or ""
		self.runs_commands = bool((raw.get("window") or {}).get("runs_commands"))
		self.site = "/".join(self.url.split("/")[:3])
		elements = raw.get("elements") or []
		self.web = bool(raw.get("url"))
		# The browser's own row of tabs. Its container is called "Tabs" in some browsers.
		self.tabs = [e for e in elements if e.get("role") == "tab" and not e.get("page") and e.get("name") not in ("", "Tabs")] if self.web else []
		if self.web:  # the page itself, not the browser's own buttons and address bar
			elements = [e for e in elements if e.get("page")]
		self.elements: list[dict] = []
		self.by_id: dict[str, dict] = {}
		seen: dict[tuple, int] = {}
		for element in elements:
			role, name = element.get("role", ""), element.get("name", "")
			if not self.web and role == "button" and WINDOW_BUTTONS.match(name):
				continue
			key = (role, _clean(name).lower(), _clean(element.get("group", "")).lower())
			seen[key] = seen.get(key, 0) + 1
			element = {**element, "id": _ident(self.site, role, name, element.get("group", ""), seen[key])}
			self.elements.append(element)
			self.by_id[element["id"]] = element
		self.texts = [e["name"] for e in self.elements if e["role"] == "text" and e["name"]]

	@property
	def signature(self) -> tuple:
		return (self.url, self.title, tuple(e["id"] for e in self.elements if e["role"] in CONTROLS or e["role"] == "text"))

	def place(self, name: str) -> list[dict]:
		return [e for e in self.elements if e.get("in") == name]


class WindowPages:
	def __init__(self, desktop) -> None:
		self.desktop = desktop
		self.execution_lock = asyncio.Lock()
		self._looks: dict[str, Look] = {}
		self._options: dict[tuple[str, str], list[str]] = {}  # (target, element) -> what a list offers
		self._before: dict[str, tuple] = {}  # target -> how it looked before the last click

	# ------------------------------------------------------------------ looking

	async def _call(self, cmd: str, timeout: float = 20, **args) -> dict:
		try:
			return await self.desktop.call(cmd, timeout=timeout, **args) or {}
		except (DesktopError, DesktopUnavailable) as error:
			raise WindowProblem(str(error)) from error

	async def look(self, target_id: str, fresh: bool = True) -> Look:
		last = self._looks.get(target_id)
		if not fresh and last is not None and time.monotonic() - last.at < 1.5:
			return last
		look = Look(await self._call("ui.snapshot", hwnd=int(target_id[len(WINDOW):]), max=1200))
		self._looks[target_id] = look
		while len(self._looks) > 8:
			self._looks.pop(next(iter(self._looks)))
		return look

	async def current_url(self, target_id: str) -> str:
		return (await self.look(target_id, fresh=False)).url

	async def observe(self, target_id: str) -> PageObservation:
		"""The window as a form: fields with their kind, choices and value, and the buttons that move it along."""
		look = await self.look(target_id)
		fields: list[ObservedField] = []
		radios: dict[str, ObservedField] = {}
		above = ""
		for e in look.elements:
			role, name = e["role"], _clean(e.get("name", "")).rstrip(":* ")
			if bare := REQUIRED_TAIL.sub("", name).rstrip(":* "):
				if bare != name:  # Google Forms reads "Full Name Required question"
					e, name = {**e, "required": True}, bare
			if role == "text":
				above = name or above
				continue
			common = {"required": bool(e.get("required")), "disabled": bool(e.get("disabled") or e.get("readonly")), "hint": e.get("help", ""), "bounds": _rect(e)}
			if role == "radio":
				group = e.get("group") or above
				field = radios.get(group)
				if field is None:
					field = radios[group] = ObservedField(field_id=e["id"], label=group.rstrip(":* ") or "Choice", kind=FieldKind.radio, **common)
					fields.append(field)
				field.options.append(FieldOption(value=e["id"], label=name))
				field.required = field.required or bool(e.get("required"))
				if e.get("checked"):
					field.value = name
			elif role == "checkbox":
				fields.append(ObservedField(field_id=e["id"], label=name, kind=FieldKind.checkbox, checked=bool(e.get("checked")), **common))
			elif role == "combo_box":
				fields.append(await self._list_field(target_id, e, name, common))
			elif role in ("edit", "spinner"):
				kind = FieldKind.other if e.get("password") else _text_kind(e, name)
				fields.append(ObservedField(field_id=e["id"], label=name, name=name, kind=kind, value="" if e.get("password") else _clean(e.get("value", "")), **common))
		fields = [f for f in fields if f.label and not (f.kind == FieldKind.text and SEARCHISH.match(f.label))]
		_complaints(look, fields)
		fillable = [f for f in fields if f.kind not in (FieldKind.checkbox, FieldKind.other)]
		if fillable and not any(f.required for f in fields):
			# Nothing says which answers are needed, so ask about each one; "skip" leaves it blank.
			for f in fillable:
				f.required = True
		for f in fields:
			if f.kind == FieldKind.other:
				f.required = False  # a password is never asked for: saved sign-ins or the owner's own hands
		said = " ".join(look.texts)[:6000]
		reference = REFERENCE.search(said)
		step = STEP.search(said)
		return PageObservation(
			target_id=target_id, url=look.url, title=look.title, page_revision=1, heading=_heading(look), step_label=step.group(0) if step else "",
			fields=fields, buttons=_buttons(look), errors=list(dict.fromkeys(e["name"] for e in look.place("alert") if e["role"] == "text"))[:5],
			review_text=said[:1500] if not fillable else "", receipt_text=said[:400] if reference else "", receipt_reference=reference.group(1) if reference else "",
		)

	async def _list_field(self, target_id: str, e: dict, name: str, common: dict) -> ObservedField:
		key = (target_id, e["id"])
		value = _clean(e.get("value", ""))
		if key not in self._options and not common["disabled"]:
			with contextlib.suppress(WindowProblem):
				found = await self._call("ui.act", ref=e["ref"], action="options")
				self._options[key] = [o for o in found.get("options", []) if not PLACEHOLDER.match(o)]
		options = self._options.get(key) or []
		return ObservedField(
			field_id=e["id"], label=name, kind=FieldKind.select if options else FieldKind.text, value="" if PLACEHOLDER.match(value) else value,
			options=[FieldOption(value=o, label=o) for o in options], **common,
		)

	async def page_map(self, target_id: str) -> dict:
		"""The same map pagemap.js makes of a web page, so web.py works here unchanged."""
		look = await self.look(target_id)
		edits = [e for e in look.elements if e["role"] == "edit"]
		filled = [e for e in edits if e.get("value")]
		elements = []
		for e in look.elements:
			if e["role"] not in CONTROLS:
				continue
			search = e["role"] in ("edit", "combo_box") and not e.get("rich") and (e.get("in") == "search" or bool(SEARCHISH.match(e["name"].strip())))
			item = {
				"id": e["id"], "role": "searchbox" if search else ROLES.get(e["role"], e["role"]), "name": e["name"][:120], "in_viewport": not e.get("offscreen"),
				"tag": {"edit": "div" if e.get("rich") else "input", "combo_box": "select", "link": "a"}.get(e["role"], e["role"]),
				"rect": {"x": e["x"], "y": e["y"], "width": e["w"], "height": e["h"]},
			}
			for key in ("disabled", "url", "checked"):
				if e.get(key):
					item[key] = e[key]
			if e["role"] in ("edit", "combo_box"):
				item["search"] = search
				item["type"] = "password" if e.get("password") else "email" if re.search(r"e-?mail", e["name"], re.I) else "text"
				if not e.get("password"):
					item["value"] = e.get("value", "")
			if e["role"] == "button" and filled and SENDS.search(e["name"]):
				item["submits"], item["form"] = True, {"search": False, "fields": len(edits)}
			if e.get("in") in ("navigation", "banner"):
				item["landmark"] = "navigation"
			if e.get("in") == "dialog":
				item["dialog"] = True
			elements.append(item)
		focused = next((e for e in look.elements if e.get("focused") and e["role"] in CONTROLS), None)
		headings = list(dict.fromkeys(e["name"] for e in look.elements if e.get("heading") and e.get("in") not in ("navigation", "banner")))
		dialog = [e["name"] for e in look.place("dialog") if e["role"] in ("dialog", "text")] if look.web else []
		said = lambda place: list(dict.fromkeys(e["name"][:250] for e in look.place(place) if e["role"] == "text"))[:5]  # noqa: E731
		return {
			"url": look.url, "title": look.title, "headings": headings[:20], "elements": elements[:500], "items": _items(look), "login": _login(look),
			"videos": [], "uploads": [], "dialogs": dialog[:1], "alerts": said("alert"), "statuses": said("status"),
			"focused": next((i for i in elements if focused and i["id"] == focused["id"]), None), "description": "",
		}

	async def text_blocks(self, target_id: str) -> dict:
		"""The window's readable text in order, for reading aloud: headings and paragraphs, without menus and side bars."""
		look = await self.look(target_id)
		blocks, line = [], ""

		def flush() -> None:
			nonlocal line
			if len(line) >= 25:
				blocks.append({"type": "p", "text": line})
			line = ""

		bottom = None
		for e in look.elements:
			if e["role"] not in ("text", "link") or e.get("in") in ("navigation", "banner", "footer", "aside", "dialog", "search"):
				continue
			if e.get("heading"):
				flush()
				if not blocks or blocks[-1]["text"] != e["name"]:
					blocks.append({"type": "h", "text": e["name"]})
				bottom = None
				continue
			# Text runs of one paragraph follow closely; a gap starts the next one.
			if bottom is not None and e["y"] - bottom > 10:
				flush()
			if not line.endswith(e["name"]):
				line = f"{line} {e['name']}".strip()
			bottom = e["y"] + e["h"]
		flush()
		return {"title": look.title, "url": look.url, "blocks": blocks[:1500]}

	async def shows(self, target_id: str, text: str) -> bool:
		wanted = _clean(text).lower()
		return wanted in _clean(" ".join((await self.look(target_id)).texts)).lower()

	async def feed(self, target_id: str) -> dict:
		return {}

	async def accessibility(self, target_id: str) -> list[dict]:
		return []  # the map already is the accessibility tree

	async def find(self, target_id: str, query: str) -> dict | None:
		from .semantics import resolve

		page = await self.page_map(target_id)
		element, choices = resolve(page["elements"], query)
		element = element or (choices[0] if choices else None)
		if element is None:
			return None
		return {"element_id": element["id"], "text": element["name"][:80], "bounds": element["rect"], "confidence": 0.8}

	async def bounds(self, target_id: str, element_id: str) -> Rect | None:
		element = (await self.look(target_id, fresh=False)).by_id.get(element_id)
		return _rect(element) if element else None

	async def metrics(self, target_id: str) -> None:
		return None  # bounds are already screen pixels (see Controller._highlight)

	async def is_visible(self, target_id: str) -> bool:
		return True  # ui.act works a control without the window being in front, and brings it forward when it must

	async def capture(self, target_id: str, full_page: bool = False) -> bytes:
		return base64.b64decode((await self._call("screen.capture", hwnd=int(target_id[len(WINDOW):]))).get("data_b64") or "")

	async def ref(self, target_id: str, element_id: str) -> str:
		"""A live reference for the credential broker."""
		element = (await self.look(target_id)).by_id.get(element_id)
		if element is None:
			raise WindowProblem("that box isn't there any more")
		return element["ref"]

	# ------------------------------------------------------------------ acting

	async def _act(self, target_id: str, element_id: str, action: str, value: str | None = None) -> dict:
		look = await self.look(target_id, fresh=False)
		if look.runs_commands:
			raise WindowProblem("that window can run commands, so I only work there when you type yourself")
		element = look.by_id.get(element_id)
		for attempt in range(2):
			if element is None:
				element = (await self.look(target_id)).by_id.get(element_id)
			if element is None:
				raise WindowProblem("that control isn't there any more")
			try:
				return await self._call("ui.act", ref=element["ref"], action=action, **({} if value is None else {"value": value}))
			except WindowProblem as error:
				if attempt or "since I last looked" not in str(error):
					raise
				element = None  # the reference expired: look again, once
		raise WindowProblem("that control isn't there any more")

	def _changed(self, target_id: str) -> None:
		self._looks.pop(target_id, None)

	async def read_value(self, target_id: str, element_id: str) -> str:
		result = await self._act(target_id, element_id, "read")
		element = self._looks[target_id].by_id.get(element_id) if target_id in self._looks else None
		if element is not None and element["role"] in ("checkbox", "radio"):
			return "checked" if result.get("checked") else ""
		value = _clean(str(result.get("value") or ""))
		return "" if PLACEHOLDER.match(value) else value

	async def read_text(self, target_id: str, element_id: str) -> str:
		return str((await self._act(target_id, element_id, "read")).get("value") or "")

	async def fill_text(self, target_id: str, element_id: str, value: str) -> None:
		await self._act(target_id, element_id, "set", value)
		self._changed(target_id)

	async def set_value(self, target_id: str, element_id: str, value: str) -> None:
		await self.fill_text(target_id, element_id, value)

	async def type_into(self, target_id: str, element_id: str, value: str, replace: bool = True) -> None:
		await self.fill_text(target_id, element_id, value)

	async def select_option(self, target_id: str, element_id: str, value: str) -> None:
		result = await self._act(target_id, element_id, "select", value)
		self._options = {key: options for key, options in self._options.items() if key[0] != target_id}  # one list can change another
		self._changed(target_id)
		if not result.get("done"):
			raise WindowProblem(f"that list doesn't offer {value}")

	async def set_checked(self, target_id: str, element_id: str, checked: bool) -> None:
		await self._act(target_id, element_id, "check" if checked else "uncheck")
		self._changed(target_id)

	async def click(self, target_id: str, element_id: str) -> None:
		await self._act(target_id, element_id, "click")
		self._changed(target_id)

	async def press_key(self, target_id: str, key: str) -> None:
		await self._call("keys.chord", name=KEYS.get(key, key), hwnd=int(target_id[len(WINDOW):]))
		self._changed(target_id)

	async def scroll_element(self, target_id: str, element_id: str, screens: int) -> None:
		for _ in range(min(abs(screens), 10)):
			await self.press_key(target_id, "page_down" if screens > 0 else "page_up")

	async def set_files(self, target_id: str, element_id: str, paths: list[str]) -> None:
		raise WindowProblem("I can't attach files in this window yet")

	async def tabs(self, target_id: str) -> list[dict]:
		"""The open tabs of a browser window: {number, title, current, ref}."""
		return [{"number": n, "title": t["name"][:120], "current": bool(t.get("checked")), "ref": t["ref"]} for n, t in enumerate((await self.look(target_id)).tabs, 1)]

	async def show_tab(self, target_id: str, tab: dict) -> bool:
		"""Switch to a tab, and say whether the browser really shows it now."""
		if tab["current"]:
			return True
		await self._call("ui.act", ref=tab["ref"], action="click")
		self._changed(target_id)
		for _ in range(10):
			await asyncio.sleep(0.15)
			now = next((t for t in await self.tabs(target_id) if t["current"]), None)
			if now is not None:
				if now["number"] == tab["number"]:
					return True
			elif _same_title((await self.look(target_id, fresh=False)).title, tab["title"]):
				return True
		return False

	async def navigate(self, target_id: str, url: str) -> None:
		window = self.desktop.window(int(target_id[len(WINDOW):])) or {}
		process = (window.get("process") or "").lower()
		await self._call("browsers.open", url=url, **({"which": process} if process in BROWSERS else {}))
		self._changed(target_id)

	async def go_back(self, target_id: str) -> bool:
		await self.press_key(target_id, "back")
		return True

	async def wait_for_change(self, target_id: str, previous_url: str, previous_heading: str, timeout: float = 10) -> PageObservation | None:
		"""After a click: wait until the window shows something else and has settled. None if nothing changed."""
		before = self._before.get(target_id)
		deadline = time.monotonic() + timeout
		await asyncio.sleep(0.15)
		last = None
		while time.monotonic() < deadline:
			if self.desktop.windows and self.desktop.window(int(target_id[len(WINDOW):])) is None:
				return PageObservation(target_id=target_id, url=previous_url, title="", page_revision=1, heading="(closed)")  # OK on a dialog closes it
			with contextlib.suppress(WindowProblem):
				look = await self.look(target_id)
				if before is None or look.signature != before:
					if last == look.signature:  # the same twice: it has finished drawing
						return await self.observe(target_id)
					last = look.signature
			await asyncio.sleep(0.2)
		return None

	def remember(self, target_id: str) -> None:
		"""Note how the window looks now, so wait_for_change can tell what a click did."""
		look = self._looks.get(target_id)
		if look is not None:
			self._before[target_id] = look.signature


def _same_title(page: str, tab: str) -> bool:
	page, tab = _clean(page).lower(), _clean(tab).lower()
	return bool(page) and (tab.startswith(page[:40]) or page.startswith(tab[:40]))


def _rect(e: dict) -> Rect:
	return Rect(x=e["x"], y=e["y"], width=e["w"], height=e["h"])


def _text_kind(e: dict, name: str) -> FieldKind:
	if e.get("kind") == "date":
		return FieldKind.date
	if re.search(r"\be-?mail\b", name, re.I):
		return FieldKind.email
	if re.search(r"\b(phone|mobile|telephone|contact number)\b", name, re.I):
		return FieldKind.tel
	return FieldKind.number if e["role"] == "spinner" else FieldKind.text


def _heading(look: Look) -> str:
	marked = next((e["name"] for e in look.elements if e.get("heading") and e.get("in") not in ("navigation", "banner")), "")
	return marked or look.title


def _buttons(look: Look) -> list[ObservedButton]:
	buttons = []
	for e in look.elements:
		if e["role"] != "button" or not e["name"] or e.get("in") in ("navigation", "banner"):
			continue
		name = _clean(e["name"]).replace("&", "")
		kind = "submit" if SENDS.search(name) and not BACK.match(name) else "next" if NEXT.match(name) else "back" if BACK.match(name) else "submit" if SUBMIT.search(name) and len(name) < 40 else "other"
		buttons.append(ObservedButton(button_id=e["id"], text=name, kind=kind, bounds=_rect(e), disabled=bool(e.get("disabled"))))
	return buttons


def _complaints(look: Look, fields: list[ObservedField]) -> None:
	"""An error message belongs to the field just above it."""
	for e in look.elements:
		if e["role"] != "text" or len(e["name"]) > 160 or not COMPLAINT.search(e["name"]):
			continue
		above = [f for f in fields if f.bounds and 0 <= e["y"] - (f.bounds.y + f.bounds.height) < 45 and abs(f.bounds.x - e["x"]) < 120]
		if above:
			max(above, key=lambda f: f.bounds.y).validation_message = e["name"]


def _items(look: Look) -> list[dict]:
	"""Content a person would call the videos, results, posts or articles: linked headings, else long links."""
	links = [e for e in look.elements if e["role"] == "link" and e.get("url") and e.get("in") not in ("navigation", "banner", "footer", "search")]
	titled = [e for e in links if e.get("heading")]
	chosen = titled if len(titled) >= 2 else [e for e in links if len(e["name"]) >= 25]
	order = {e["id"]: n for n, e in enumerate(look.elements)}
	out, seen = [], set()
	for n, e in enumerate(chosen):
		url = e["url"]
		if url in seen or len(e["name"]) < 6:
			continue
		seen.add(url)
		end = order[chosen[n + 1]["id"]] if n + 1 < len(chosen) else order[e["id"]] + 25
		rest = look.elements[order[e["id"]] + 1 : min(end, order[e["id"]] + 25)]
		author = next((r["name"] for r in rest if r["role"] == "link" and 2 < len(r["name"]) < 60 and not r["name"].startswith("Go to channel") and r["name"] not in e["name"]), "")
		meta = [r["name"] for r in rest if r["role"] == "text" and len(r["name"]) > 2 and r["name"] not in e["name"]][:4]
		length = DURATION.search(e["name"])
		out.append({
			"id": e["id"], "title": DURATION.sub("", e["name"])[:200] or e["name"], "author": author, "meta": " · ".join(meta)[:300], "duration": length.group(0).strip(" ·,") if length else "",
			"url": url, "in_viewport": not e.get("offscreen"), "top": e["y"], "left": e["x"],
		})
	return out[:80]


def _login(look: Look) -> dict:
	password = any(e.get("password") for e in look.elements)
	prompt = any(e["role"] in ("button", "link") and SIGN_IN.match(e["name"]) for e in look.elements)
	auth = bool(AUTH_URL.search(look.url))
	named = any(e["role"] == "edit" and re.search(r"e-?mail|user ?name|phone", e["name"], re.I) for e in look.elements)
	code = bool(CHALLENGE.search(" ".join(look.texts)[:3000]))
	return {"wall": password or (auth and (named or prompt)), "prompt": prompt, "challenge": code and (password or auth)}


# Operations that take a target first and exist on both sides.
ROUTED = (
	"observe", "current_url", "page_map", "shows", "feed", "accessibility", "bounds", "find", "metrics", "read_value", "fill_text", "set_value", "select_option",
	"set_checked", "type_into", "read_text", "press_key", "scroll_element", "set_files", "navigate", "go_back", "capture", "is_visible", "click", "wait_for_change",
)


class Surfaces:
	"""BrowserSession and WindowPages as one. Anything not routed (tabs, CDP) is the Yuna browser's."""

	def __init__(self, browser, desktop) -> None:
		self.browser = browser
		self.desktop = desktop
		self.windows = WindowPages(desktop)
		self.execution_lock = browser.execution_lock
		self._pid: tuple[float, int] = (0.0, 0)

	def __getattr__(self, name: str):
		if name in ROUTED:
			def routed(target_id, *args, **kwargs):
				side = self.windows if is_window(target_id) else self.browser
				if side is self.windows and name in ("click", "press_key"):
					side.remember(target_id)
				return getattr(side, name)(target_id, *args, **kwargs)
			return routed
		return getattr(self.browser, name)

	async def yuna_browser_pid(self) -> int:
		at, pid = self._pid
		if time.monotonic() - at < 20:
			return pid
		pid = 0
		with contextlib.suppress(BrowserUnavailable, CDPError, OSError, asyncio.TimeoutError, AttributeError):
			async def ask() -> int:
				await self.browser.ensure_connected()
				found = await self.browser.cdp.send("SystemInfo.getProcessInfo")
				return next((int(p["id"]) for p in found.get("processInfo", []) if p.get("type") == "browser"), 0)
			pid = await asyncio.wait_for(ask(), 2)
		self._pid = (time.monotonic(), pid)
		return pid

	async def is_yuna_browser(self, window: dict | None) -> bool:
		if not window or (window.get("process") or "").lower() not in ("chrome", "msedge", "chromium"):
			return False
		return int(window.get("pid") or -1) == await self.yuna_browser_pid()

	async def window_target(self) -> dict | None:
		"""The window the owner is in, as a target; None when that is the Yuna browser or isn't known."""
		window = self.desktop.current_window() if self.desktop.available else None
		if not window or await self.is_yuna_browser(window):
			return None
		target_id = f"{WINDOW}{window['hwnd']}"
		return {"targetId": target_id, "url": await self.windows.current_url(target_id), "title": window.get("title", ""), "type": "page", "window": window}

	async def current_target(self) -> dict | None:
		"""What "this page" and "this form" mean right now."""
		return await self.window_target() or await self.browser.focused_target()

	async def focused_target(self) -> dict | None:
		return await self.current_target()
