"""Windows on the desktop: which one is meant, closing it (and passing on "save changes?"), everyday shortcuts, the
mouse, and opening websites in the owner's own browser.

"This" is the window the owner is working in, from the live window list (desktop.py); Yuna's own windows never count.
Closing asks the app, exactly as its X does: unsaved work is always the owner's decision.
"""

from __future__ import annotations

import asyncio
import re
import time
from urllib.parse import quote_plus

from . import intents
from .browser.pages import host
from .desktop import DesktopError
from .media import pick
from .semantics import resolve, risk_of
from .surfaces import BROWSERS, WINDOW, WindowProblem

THIS = re.compile(r"^(?:this|it|that|this one|that one|current|the current one|window|this window|that window|यो|त्यो|yo|tyo)$", re.I)
OTHER = re.compile(r"^(?:the )?(?:other|previous|last)(?: one| window| app)?$|^(?:अर्को|arko)$", re.I)
ALL = re.compile(r"^(?:all|everything|all (?:the |my )?(?:windows|apps)|every window)$", re.I)
NAMES = {
	"file explorer": "explorer", "explorer": "explorer", "files": "explorer", "folder": "explorer", "vs code": "code", "vscode": "code", "visual studio code": "code",
	"word": "winword", "powerpoint": "powerpnt", "google chrome": "chrome", "edge": "msedge", "microsoft edge": "msedge", "teams": "ms-teams", "calculator": "calculatorapp",
	"settings": "systemsettings",
}
SHORTCUTS = {
	"copy": "Copied.", "cut": "Cut.", "paste": "Pasted.", "undo": "Undone.", "redo": "Redone.", "select_all": "Everything is selected.", "save": "I pressed save.",
	"new_tab": "New tab.", "next_tab": "", "previous_tab": "", "reopen_tab": "Reopened the last tab.", "refresh": "Refreshing.", "zoom_in": "Zoomed in.", "zoom_out": "Zoomed out.",
	"zoom_reset": "Zoom is back to normal.", "full_screen": "", "show_desktop": "Here's your desktop.", "task_view": "", "start_menu": "", "snap_left": "Moved to the left half.",
	"snap_right": "Moved to the right half.", "backspace": "", "delete_word": "", "find": "Type what you want to find.", "print": "The print window is opening.", "bold": "", "italic": "", "underline": "",
	"document_start": "", "document_end": "", "home": "", "end": "", "quick_settings": "", "notifications": "",
}
ANSWERS = (
	("save", re.compile(r"^(?:yes|yeah|save|save it|save (?:the )?changes|yes save(?: it)?|please save|हो|सेभ गर)$"), re.compile(r"^(?:save|yes)$", re.I)),
	("discard", re.compile(r"^(?:no|don'?t save(?: it)?|do not save|discard(?: it| changes)?|no don'?t save|without saving|close without saving|होइन)$"), re.compile(r"^(?:don.?t save|no|discard|close without saving)$", re.I)),
	("cancel", re.compile(r"^(?:cancel|go back|keep it open|leave it(?: open)?|never ?mind|stop)$"), re.compile(r"^(?:cancel|stay)$", re.I)),
)


def label(window: dict) -> str:
	"""What to call a window aloud: the document and app if the title has both, else the title."""
	title = re.sub(r"\s+", " ", window.get("title") or "").strip()
	parts = [p.strip() for p in re.split(r" [-–—] ", title) if p.strip()]
	if len(parts) > 2:
		title = f"{parts[0]}, {parts[-1]}"
	return title[:70] or window.get("process") or "that window"


class WindowSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant
		self.question: dict | None = None  # a "save changes?" box an app is showing: {text, hwnd, buttons, closing, at}

	# ------------------------------------------------------------------ which window

	async def _windows(self) -> list[dict]:
		desktop = self.a.desktop
		if not getattr(desktop, "windows", None):
			found = await desktop.call("windows.list")
			desktop.update_windows(found.get("windows", []), int(found.get("foreground") or 0))
		return desktop.recent_windows()

	async def find(self, target: str) -> dict | None:
		windows = await self._every_window()
		wanted = intents.clean(target).removeprefix("the ").removeprefix("my ").strip()
		if not wanted or THIS.match(wanted):
			return self.a.desktop.current_window()
		if OTHER.match(wanted):
			current = self.a.desktop.current_window()
			return next((w for w in windows if current is None or w["hwnd"] != current["hwnd"]), None)
		wanted = re.sub(r" (?:window|app|application|program)$", "", wanted)
		if wanted in ("browser", "web browser"):
			return next((w for w in windows if w["process"].lower() in BROWSERS), None)
		process = NAMES.get(wanted, wanted).replace(" ", "")
		exact = next((w for w in windows if w["process"].lower() == process), None)
		words = set(wanted.split())
		return exact or next((w for w in windows if wanted in w["title"].lower() or process in w["process"].lower()), None) or next(
			(w for w in windows if words <= set(re.findall(r"\w+", w["title"].lower()))), None)

	async def _every_window(self) -> list[dict]:
		"""Recently used first, then the rest. A minimized window that hasn't been used lately isn't "recent", but it is
		open: it can be listed and asked for by name."""
		windows = await self._windows()
		return [*windows, *(w for w in getattr(self.a.desktop, "windows", []) if w not in windows)]

	async def list_windows(self) -> dict:
		windows = await self._every_window()
		if not windows:
			return {"ok": True, "say": "Nothing is open."}
		current = self.a.desktop.current_window()
		names = [label(w) for w in windows[:10]]
		first = f"You're in {label(current)}. " if current else ""
		others = [n for n, w in zip(names, windows, strict=False) if current is None or w["hwnd"] != current["hwnd"]]
		return {"ok": True, "private": True, "say": f"{first}{'Also open: ' + '; '.join(others) + '.' if others else 'Nothing else is open.'}"}

	# ------------------------------------------------------------------ closing

	async def close_window(self, target: str = "this") -> dict:
		if ALL.match(intents.clean(target)):
			return await self._close_all()
		window = await self.find(target)
		if window is None:
			return {"ok": False, "say": f"I don't see {target} open." if not THIS.match(intents.clean(target)) else "I don't see a window to close."}
		return await self._close(window)

	async def _close(self, window: dict) -> dict:
		result = await self.a.desktop.call("windows.close", hwnd=window["hwnd"])
		name = label(window)
		if result.get("closed"):
			return {"ok": True, "private": True, "say": f"Closed {name}."}
		question = result.get("question")
		if question:
			self.question = {**question, "closing": window, "at": time.monotonic()}
			choices = [b["name"] for b in question.get("buttons", [])]
			said = question.get("text") or f"{name} wants an answer before it closes"
			return {"ok": False, "private": True, "say": f"{said.rstrip('.')}. Say {', or '.join(c.lower() for c in choices[:3])}.", "detail": "the app is asking about unsaved work"}
		return {"ok": False, "private": True, "say": f"{name} didn't close. It may be busy or waiting for you."}

	async def _close_all(self) -> dict:
		windows = await self._windows()
		if not windows:
			return {"ok": True, "say": "Nothing is open."}
		if self.a.confirmations is None or not await self.a.confirmations.ask("close_all", f"Close all {len(windows)} windows?", [("Windows", "; ".join(label(w) for w in windows[:10]))]):
			return {"ok": False, "say": "Okay, I left everything open.", "refused": True}
		closed = 0
		for window in windows:
			result = await self._close(window)
			if not result["ok"]:
				return {**result, "say": f"I closed {closed}. {result['say']}"}
			closed += 1
		return {"ok": True, "say": f"Closed all {closed}."}

	async def answer(self, text: str) -> bool:
		"""'Save' / 'don't save' / 'cancel' while an app is asking. False if the words are about something else."""
		question, said = self.question, intents.clean(intents.strip_wake(text))
		if question is None or time.monotonic() - question["at"] > 120:
			self.question = None
			return False
		for kind, spoken, button in ANSWERS:
			if not spoken.match(said):
				continue
			press = next((b for b in question["buttons"] if button.match(b["name"])), None)
			if press is None:
				return False
			self.question = None
			try:
				await self.a.desktop.call("ui.act", ref=press["ref"], action="click")
			except DesktopError as error:
				self.a.say(f"I couldn't press {press['name']}: {error}", "error")
				return True
			if kind == "cancel":
				self.a.say("Okay, it's still open.")
				return True
			name = label(question["closing"])
			for _ in range(20):
				await asyncio.sleep(0.15)
				found = await self.a.desktop.call("windows.list")
				if all(w["hwnd"] != question["closing"]["hwnd"] for w in found.get("windows", [])):
					self.a.say(f"{'Saved and closed' if kind == 'save' else 'Closed without saving'} {name}.", private=True)
					return True
			self.a.say(f"I pressed {press['name']}, but {name} is still open. It may be asking where to save.", "error", private=True)
			return True
		return False

	# ------------------------------------------------------------------ shortcuts and the mouse

	async def shortcut(self, name: str) -> dict:
		if name not in SHORTCUTS:
			return {"ok": False, "say": "I don't have a shortcut for that."}
		window = self.a.desktop.current_window()
		anywhere = name in ("show_desktop", "task_view", "start_menu", "quick_settings", "notifications")
		await self.a.desktop.call("keys.chord", name=name, **({"hwnd": window["hwnd"]} if window and not anywhere else {}))
		return {"ok": True, "say": SHORTCUTS[name]}

	async def mouse(self, action: str, name: str = "") -> dict:
		if action == "click" and name:
			return await self.a.web.click_element(name)  # the same checks and approval as any other click
		if not name:
			if action == "double_click":
				return {"ok": False, "say": "Double-click what?"}
			if action == "scroll_up" or action == "scroll_down":
				await self.a.desktop.call("mouse", action="scroll", amount=5 if action == "scroll_up" else -5)
				return {"ok": True, "say": ""}
			if action == "click":
				return {"ok": False, "say": "Click what?"}
			await self.a.desktop.call("mouse", action=action)
			return {"ok": True, "say": ""}
		target = await self.a.surfaces.window_target() if self.a.surfaces else None
		if target is None:
			return {"ok": False, "say": "I can only point at things in an open window."}
		page = await self.a.surfaces.page_map(target["targetId"])
		element, choices = resolve(page["elements"], name)
		if element is None and choices and action == "double_click":
			return {"ok": False, "private": True, "say": f"There's more than one: {', '.join(c['name'] for c in choices[:4])}. Which one?"}
		element = element or (choices[0] if choices else None)
		if element is None:
			# Not among the window's own controls: read it, then look at it, and act only on what is really there.
			return await self.a.web._click_in_window(target, page, name, action)
		if action == "double_click":
			if risk_of(element, page["elements"]):
				return await self.a.web.click_element(element["name"])  # it would send, buy or delete: that needs approval
			if not await self.a.controller.allow_site(page["url"], "click"):
				return {"ok": False, "say": "Okay, I won't click there.", "refused": True}
			# The question may have taken a while: look again, and only act on the same control on the same page.
			now = await self.a.surfaces.page_map(target["targetId"])
			element = next((e for e in now["elements"] if e["id"] == element["id"]), None)
			if element is None or risk_of(element, now["elements"]) or (await self.a.surfaces.windows.look(target["targetId"])).runs_commands:
				return {"ok": False, "say": "That changed in the meantime, so I didn't click."}
		rect = element["rect"]
		await self.a.desktop.call("windows.focus", hwnd=target["window"]["hwnd"])
		await self.a.desktop.call("mouse", action=action, x=int(rect["x"] + rect["width"] / 2), y=int(rect["y"] + rect["height"] / 2))
		return {"ok": True, "private": True, "say": f"{ {'move': 'The mouse is on', 'double_click': 'Double-clicked', 'right_click': 'Right-clicked'}.get(action, 'Clicked')} {element['name']}."}

	# ------------------------------------------------------------------ the owner's own browser

	def preference(self) -> str:
		"""'own' (the default): websites open in the owner's default browser. 'yuna': the separate Yuna browser. Or a browser's name."""
		read = getattr(self.a.store, "setting", None)
		return str((read("browser") if read else None) or "own")

	def uses_own_browser(self) -> bool:
		return getattr(self.a, "surfaces", None) is not None and self.a.desktop.available and self.preference() != "yuna"

	async def open_in_browser(self, url: str, which: str = "", background: bool = False) -> dict:
		chosen = which or ("" if self.preference() == "own" else self.preference())
		result = await self.a.desktop.call("browsers.open", timeout=25, url=url, **({"which": chosen} if chosen else {}), background=background)
		name = (result.get("browser") or {}).get("name") or "your browser"
		self.a.browse.tab = None  # "this page" is now the one in that browser
		window = result.get("window") or {}
		if window.get("hwnd") and not background:
			desktop = self.a.desktop
			desktop.update_windows([window, *(w for w in desktop.windows if w["hwnd"] != window["hwnd"])], window["hwnd"])
		where = f"{host(url)} in {name}"
		if background:
			return {"ok": True, "say": f"Opened {where}, in the background.", "url": url, "window": window}
		if not result.get("visible"):
			return {"ok": False, "say": f"I asked {name} to open {host(url)}, but I don't see its window yet.", "url": url}
		return {"ok": True, "say": f"Opened {where}." if result.get("foreground") else f"Opened {where}, but Windows kept it behind another window.", "url": url, "window": window}

	async def set_browser(self, which: str) -> dict:
		wanted = intents.clean(which).removeprefix("my ").removeprefix("the ")
		if wanted in ("default", "default browser", "own", "own browser", "usual browser", "normal browser"):
			self.a.store.set_setting("browser", "own")
			name = ((await self.a.desktop.call("browsers.info")).get("default") or {}).get("name", "your default browser")
			return {"ok": True, "say": f"Websites will open in {name}."}
		if "yuna" in wanted:
			self.a.store.set_setting("browser", "yuna")
			return {"ok": True, "say": "Websites will open in the separate Yuna browser."}
		installed = (await self.a.desktop.call("browsers.info")).get("installed", [])
		match = next((b for b in installed if wanted.removesuffix(" browser") in (b["id"], b["name"].lower()) or wanted.removesuffix(" browser") in b["name"].lower()), None)
		if match is None:
			return {"ok": False, "say": f"{which} isn't installed. You have {', '.join(b['name'] for b in installed)}."}
		self.a.store.set_setting("browser", match["id"])
		return {"ok": True, "say": f"Websites will open in {match['name']}."}

	async def play_on_youtube(self, query: str, exclude: set[str] | None = None) -> dict:
		"""Find and play it in the owner's own browser. 'Playing' is what Windows' media controls report, not a guess."""
		opened = await self.open_in_browser(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
		window = opened.get("window") or {}
		if not opened["ok"] or not window.get("hwnd"):
			return {"ok": False, "reason": "no_window", "detail": opened["say"]}
		target_id, pages, results = f"{WINDOW}{window['hwnd']}", self.a.surfaces.windows, []
		deadline = time.monotonic() + 14
		while time.monotonic() < deadline and not results:
			await asyncio.sleep(0.4)
			try:
				page = await pages.page_map(target_id)
			except WindowProblem:
				continue
			if "consent." in page["url"]:
				return {"ok": False, "reason": "consent", "detail": "YouTube is asking about cookies. Please answer it once."}
			if "/results" not in page["url"]:
				continue
			results = [
				{**i, "channel": i["author"], "url": i["url"].split("&")[0]} for i in page["items"]
				if "/watch?v=" in i["url"] and not i["title"].startswith("Mix ") and i["url"].split("&")[0] not in (exclude or set())
			]
		choice = pick(query, results)
		if choice is None:
			return {"ok": False, "reason": "no_match", "detail": f"YouTube didn't list a clear match for “{query}”."}
		before = await self._media()
		await pages.click(target_id, choice["id"])
		words = {w for w in re.findall(r"\w+", choice["title"].lower()) if len(w) > 2}
		deadline = time.monotonic() + 15
		now: dict = {}
		while time.monotonic() < deadline:
			await asyncio.sleep(0.4)
			now = await self._media()
			title = str(now.get("title") or "").lower()
			if now.get("status") == "playing" and (words & set(re.findall(r"\w+", title))) and title != str(before.get("title") or "").lower() or (
				now.get("status") == "playing" and words and words <= set(re.findall(r"\w+", title))):
				return {"ok": True, "playing": True, "title": now.get("title") or choice["title"], "choice": choice}
		return {"ok": False, "reason": "not_playing", "detail": f"I opened {choice['title']}, but it hasn't started playing. There may be an ad first.", "choice": choice, "title": choice["title"]}

	async def _media(self) -> dict:
		try:
			status = await self.a.desktop.call("media.status")
		except DesktopError:
			return {}
		sessions = status.get("sessions") or []
		return next((s for s in sessions if s.get("status") == "playing"), status.get("current") or (sessions[0] if sessions else status)) or {}
