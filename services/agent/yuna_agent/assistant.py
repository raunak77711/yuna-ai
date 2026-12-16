"""Yuna's assistant layer: one tool registry and one execution router for everything that isn't a form.

Every way of asking (Gemini Live tool calls, push-to-talk, typed commands, the local fast path) ends in `run_tool`, so a
tool behaves the same however it was requested. The router prefers the most deterministic method:
  1. native OS APIs (volume, media sessions, window focus, Start-menu launch)  -> yuna-winhost
  2. verified external APIs (weather, currency, encyclopedia)                 -> nexus
  3. semantic accessibility (selected text, focused field)                    -> yuna-winhost UI Automation
  4. browser DOM automation (YouTube, forms)                                   -> the Yuna browser over CDP
  5. screenshot understanding                                                  -> local OCR, then the vision model (where_is)

Rules: nothing is reported as done unless a result says so; no tool runs shell commands; nothing is sent, bought or
deleted (Yuna drafts, the user sends); a new action of the same kind supersedes the old one, and "stop" cancels it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from . import intents, local_plan, routes
from .workflows import Journal
from .contracts import EventType
from .feed import FeedSkill
from .operate import Operator
from .screen import ScreenSkill
from .web import SITE_NAMES, SITE_URLS, Refused, WebSkill, site_url
from .browse import BrowseSkill
from .files import FileSkill
from .reminders import ReminderSkill
from .shopping import ShoppingSkill, shopping_followup
from .writing import WritingSkill
from .accounts import AccountSkill
from .options import PROFILES, STEPS, SWITCHES, WINDOWS_PAGES, CHOICES, OptionSkill
from .timers import TimerSkill
from .organizer import OrganizerSkill
from .magnify import VIEWS, MagnifierSkill
from .zoom import ZoomSkill
from .messages import APPS as CHAT_APPS, MessageSkill
from .music import SpotifySkill
from .windows import SHORTCUTS, WindowSkill
from .extras import ExtraSkill
from .gitpush import PushSkill
from .surfaces import Surfaces
from .browser.session import BrowserUnavailable
from .desktop import DesktopBridge, DesktopError, DesktopUnavailable
from .media import YouTube
from .nexus import Nexus
from .vocabulary import recognition_prompt

PERMISSION_NAMES = {"allowCamera": "the camera", "allowScreen": "screen access", "allowFiles": "your files", "allowDesktop": "Windows actions"}
log = logging.getLogger("yuna.assistant")

KNOWN_FOLDERS = {
	"downloads": "downloads", "download": "downloads", "डाउनलोड": "downloads",
	"documents": "documents", "document folder": "documents", "my documents": "documents",
	"desktop": "desktop", "pictures": "pictures", "photos": "pictures", "music folder": "music", "videos": "videos", "home folder": "home",
}
APP_ALIASES = {
	"vs code": "visual studio code", "vscode": "visual studio code", "code": "visual studio code", "भीएस कोड": "visual studio code",
	"chrome": "google chrome", "word": "word", "excel": "excel", "powerpoint": "powerpoint", "whatsapp": "whatsapp",
	"notepad": "notepad", "file explorer": "file explorer", "explorer": "file explorer", "settings": "settings",
	"calculator": "calculator", "teams": "microsoft teams", "outlook": "outlook", "edge": "microsoft edge",
	"spotify": "spotify", "स्पोटिफाई": "spotify", "क्रोम": "google chrome", "युट्युब": "youtube",
}
FILE_KINDS = {
	"presentation": ["pptx", "ppt", "key", "odp"], "slides": ["pptx", "ppt", "key", "odp"], "deck": ["pptx", "ppt", "key"],
	"document": ["docx", "doc", "pdf", "odt", "rtf", "txt", "md"], "pdf": ["pdf"], "spreadsheet": ["xlsx", "xls", "csv", "ods"],
	"photo": ["jpg", "jpeg", "png", "heic", "webp"], "image": ["jpg", "jpeg", "png", "webp", "gif"], "video": ["mp4", "mov", "mkv", "avi"],
	"song": ["mp3", "m4a", "flac", "wav"], "code": ["py", "ts", "tsx", "js", "cs", "java", "go", "rs"],
}
# What people call a kind of file, as the FILE_KINDS name that searches for it.
KIND_WORDS = {
	"pdf": "pdf", "pdfs": "pdf", "document": "document", "documents": "document", "doc": "document", "docs": "document",
	"spreadsheet": "spreadsheet", "spreadsheets": "spreadsheet", "presentation": "presentation", "presentations": "presentation",
	"slides": "slides", "deck": "deck", "photo": "photo", "photos": "photo", "picture": "photo", "pictures": "photo",
	"image": "image", "images": "image", "video": "video", "videos": "video", "song": "song", "songs": "song",
}
KIND_NOUNS = "|".join(sorted(KIND_WORDS, key=len, reverse=True))
FILE_NOUNS = rf"(?:{KIND_NOUNS}|files?|folders?)"
LEADING_WORDS = {"my", "the", "a", "an", "that", "this", "those", "these", "some", "all", "any", "of", "me", "latest", "newest", "recent", "last", "new", "most"}
# "where is my cursor" is a question about the screen, not a file.
NOT_FILES = re.compile(r"\b(cursor|mouse|pointer|focus|keyboard|screen|window|tab|taskbar|start menu|volume|wifi|bluetooth|battery)\b")


def file_request(phrase: str) -> dict:
	"""'the latest invoice pdf' -> {"query": "invoice", "kind": "pdf"}; 'my project folder' -> {"query": "project", "folders": True}.
	Only the arguments that were said are returned; find_files already lists the newest first."""
	words = phrase.split()
	while words and words[0] in LEADING_WORDS:
		words.pop(0)
	args: dict = {}
	while words and (words[-1] in KIND_WORDS or words[-1] in ("file", "files", "folder", "folders")):
		last = words.pop()
		if last in KIND_WORDS:
			args.setdefault("kind", KIND_WORDS[last])
		elif last.startswith("folder"):
			args["folders"] = True
	query = " ".join(words).strip()
	return ({"query": query} if query else {}) | args


def looks_like_a_file_request(phrase: str) -> bool:
	"""An unknown 'app' name that is really 'my resume', 'the latest pdf' or 'that spreadsheet'."""
	words = phrase.split()
	return bool(words) and (words[0] in ("my", "that", "this", "those", "last", "latest", "newest", "recent") or words[-1] in KIND_WORDS or words[-1] in ("file", "files", "folder"))


# The most selected text she reads (and so rewrites) at once; a longer selection is refused, never half-replaced.
SELECTION_LIMIT = 6000
# Said on their own while Yuna is scrolling, these don't end the scroll; any other request does.
SCROLL_SAFE = {
	"feed_control", "keep_scrolling", "describe_video", "describe_page", "describe_screen", "set_volume", "media_control",
	"where_am_i", "list_elements", "take_screenshot", "hide_yuna",
}
RISKY_BUTTON = re.compile(r"\b(send|delete|remove|buy|pay|purchase|order|checkout|submit|post|publish|transfer|unsubscribe|uninstall)\b", re.I)


@dataclass
class Param:
	type: str  # string | number | boolean
	description: str
	required: bool = True
	enum: list[str] | None = None


@dataclass
class Tool:
	name: str
	description: str
	params: dict[str, Param]
	handler: Callable[..., Awaitable[dict]]
	slow: bool = False  # runs in the background; the verified outcome is announced when it's known
	lane: str = ""  # a new action in the same lane supersedes the running one
	# read: looks, opens or plays; change: writes text, moves things, drafts; destructive: recycles, buys, reads private
	# data. Change and destructive tools ask for a confirmation inside the tool (confirm.py) before acting.
	permission: str = "read"
	# Argument values safe to write to the audit log (a site, a folder kind, a count). Everything else is recorded by
	# name only, so a new tool can't leak what the user said by default.
	audit_values: tuple[str, ...] = ()


@dataclass
class Context:
	"""Short-term memory for follow-ups ("pause it", "the other one", "open the first one")."""

	history: deque = field(default_factory=lambda: deque(maxlen=12))
	last_files: list[dict] = field(default_factory=list)
	last_music: dict = field(default_factory=dict)  # query, results, index, title
	last_app: str = ""
	last_list: str = ""  # "files" or "page": what "open the second one" refers to
	foreground: dict = field(default_factory=dict)  # the window the user was in when Yuna opened
	language: str = "en"


class Assistant:
	def __init__(self, bus, controller, desktop: DesktopBridge, brain, store, browser) -> None:
		self.bus = bus
		self.controller = controller
		self.desktop = desktop
		self.brain = brain  # local model by default; Gemini only for jobs the owner switched on (brain.py)
		self.store = store
		self.surfaces = browser if isinstance(browser, Surfaces) else None  # every window, not only the Yuna browser
		self.youtube = YouTube(browser)
		self.nexus = Nexus()
		self.context = Context()
		desktop.permit = self.permit
		self._asking: dict[str, asyncio.Task] = {}  # one question per switch, however many actions are waiting on it
		self.confirmations = None  # set by app: yes/no before files, carts, clipboard (confirm.py)
		self.generation = 0
		self._lanes: dict[str, asyncio.Task] = {}
		self._apps: list[dict] = []
		self._apps_at = 0.0
		self.windows = WindowSkill(self)
		self.operator = Operator(self)  # grounded visual actions in any window: OCR, then sight; verified (operate.py)
		self.journal = Journal()  # what succeeded for the latest request, so it can be remembered (workflows.py)
		self.accounts = AccountSkill(self)
		self.timers = TimerSkill(self)
		self.options = OptionSkill(self)
		self.extras = ExtraSkill(self)
		self.pushes = PushSkill(self)
		self.organizer = OrganizerSkill(self, getattr(getattr(controller, 'settings', None), 'timezone', 'Asia/Kathmandu'))
		self.magnify = MagnifierSkill(self)
		self.zoom = ZoomSkill(self)
		self.messages = MessageSkill(self)
		self.spotify = SpotifySkill(self)
		self.browse = BrowseSkill(self)
		self.web = WebSkill(self)
		self.feed = FeedSkill(self)
		self.screen = ScreenSkill(self)
		self.writing = WritingSkill(self)
		self.shopping = ShoppingSkill(self)
		self.files = FileSkill(self)
		self.reminders = ReminderSkill(self, getattr(getattr(controller, 'settings', None), 'timezone', 'Asia/Kathmandu'))
		self.timezone = getattr(getattr(controller, 'settings', None), 'timezone', 'Asia/Kathmandu')
		self.clock = lambda: datetime.now(ZoneInfo(self.timezone))  # replaced in tests
		self.tools: dict[str, Tool] = {tool.name: tool for tool in self._build_tools()}

	# ------------------------------------------------------------------ speaking

	def say(self, text: str, kind: str = "result", private: bool = False) -> None:
		"""Captioned and spoken: by Gemini Live when a voice session is open (it rephrases in the user's language),
		otherwise by the shell's local voice. `private` words (read from a page or the screen) are spoken by the shell
		only: they are never relayed to a cloud voice, and are kept out of the planner's conversation history."""
		self.context.history.append(("yuna", "(read something from the screen aloud)" if private else text))
		self.bus.emit(EventType.say, {"text": text, "kind": kind, **({"private": True} if private else {})}, source="assistant")

	@contextlib.asynccontextmanager
	async def busy(self, label: str):
		token = f"busy_{time.monotonic_ns()}"
		self.bus.emit(EventType.busy, {"id": token, "label": label, "active": True}, source="assistant")
		try:
			yield
		finally:
			self.bus.emit(EventType.busy, {"id": token, "label": label, "active": False}, source="assistant")

	# ------------------------------------------------------------------ cancellation

	def cancel_all(self) -> bool:
		"""'Stop': every running assistant action ends now; nothing it planned runs afterwards."""
		self.generation += 1
		running = [task for task in self._lanes.values() if not task.done()]
		for task in running:
			task.cancel()
		self._lanes.clear()
		reading = self.browse.reader.stop()  # "stop" also ends reading aloud (the position is kept)
		scrolling = self.feed.halt()
		self.screen.halt()  # and screen watching and the camera
		self.web.choices = []
		researching = self.extras.stop_research()
		return bool(running) or reading or scrolling or researching

	def _start_in_lane(self, lane: str, coroutine: Awaitable) -> asyncio.Task:
		previous = self._lanes.get(lane)
		if previous and not previous.done():
			previous.cancel()  # the newer instruction wins; the outdated one stops where it is
		task = asyncio.create_task(coroutine)
		self._lanes[lane] = task
		return task

	# ------------------------------------------------------------------ where the user was

	async def capture_foreground(self) -> dict:
		"""Called the moment Yuna opens, before anything of Yuna's could take focus: remember the user's window and
		whether a text field is focused there (decides dictation vs. command, and where typed text goes)."""
		try:
			info = await self.desktop.call("foreground", timeout=3, focused_element=True)
		except (DesktopError, DesktopUnavailable):
			return self.context.foreground
		if (info.get("process") or "").lower() in ("electron", "yuna"):
			return self.context.foreground  # Yuna's own window: keep the previous target
		element = info.get("focused_element") or {}
		self.context.foreground = {
			"hwnd": info.get("hwnd", 0),
			"title": info.get("title", ""),
			"process": info.get("process", ""),
			"editable": bool(element.get("editable")),
			"password": bool(element.get("password")),
			"at": time.time(),
		}
		return self.context.foreground

	def follow(self, window: dict | None) -> None:
		"""The owner moved to another window (a live event): "here" moves with them, also when Yuna wasn't opened by key."""
		if window and window.get("hwnd") != self.context.foreground.get("hwnd"):
			self.context.foreground = {"hwnd": window["hwnd"], "title": window.get("title", ""), "process": window.get("process", ""), "editable": False, "password": False, "at": time.time()}
		elif window:
			self.context.foreground["title"] = window.get("title", "")

	async def permit(self, key: str) -> bool:
		"""“I don't have permission for that. May I do it from now on?” True only on the owner's own yes."""
		if self.confirmations is None:
			return False
		task = self._asking.get(key)
		if task is None or task.done():
			name = PERMISSION_NAMES[key]
			task = self._asking[key] = asyncio.ensure_future(self.confirmations.ask(
				"permission", f"I don't have permission to use {name}. Will you permit me to do this from now on?",
				[("Permission", name), ("If you say yes", "It stays on until you say turn it off, or switch it off in Settings")], danger=True))
		return await asyncio.shield(task)

	def capture_foreground_soon(self) -> None:
		self._start_in_lane("foreground", self.capture_foreground())

	# ------------------------------------------------------------------ the router

	async def run_tool(self, name: str, args: dict[str, Any], announce: bool = True) -> dict:
		"""Run one tool. Slow tools start in the background and return at once with `started`; their verified result
		is announced with `say`. Fast tools return their result (and announce it when `announce`)."""
		tool = self.tools.get(name)
		if tool is None:
			return {"ok": False, "detail": f"unknown tool {name}"}
		args = {key: value for key, value in (args or {}).items() if key in tool.params}
		missing = [key for key, param in tool.params.items() if param.required and args.get(key) in (None, "")]
		if missing:
			return {"ok": False, "detail": f"missing {', '.join(missing)}"}
		generation = self.generation
		log.info("tool %s", name)
		if name not in SCROLL_SAFE:
			self.feed.halt()  # a different request replaces the scrolling

		async def execute() -> dict:
			try:
				result = await tool.handler(**args)
			except asyncio.CancelledError:
				raise
			except (DesktopUnavailable, DesktopError, BrowserUnavailable, Refused) as error:
				result = {"ok": False, "detail": str(error), "say": str(error)}  # an honest reason, always said
			except Exception as error:  # a tool bug must never take the assistant down
				log.exception("tool %s failed", name)
				result = {"ok": False, "detail": type(error).__name__, "say": "Something went wrong on my side, so I stopped. Nothing else was changed."}
			self._audit(tool, args, result)
			self.journal.record(name, args, result)
			if generation != self.generation:
				return {"ok": False, "detail": "cancelled"}
			if announce and result.get("say"):
				self.say(result["say"], "result" if result.get("ok") else "error", private=bool(result.get("private")))
			return result

		if tool.slow:
			self._start_in_lane(tool.lane or name, execute())
			return {"ok": True, "started": True, "detail": "Working on it; the verified result will be announced."}
		if tool.lane:
			task = self._start_in_lane(tool.lane, execute())
			try:
				return await task
			except asyncio.CancelledError:
				return {"ok": False, "detail": "superseded"}
		return await execute()

	async def run_step(self, name: str, args: dict[str, Any]) -> dict:
		"""One tool of a saved workflow, run to its verified end (not in the background) so the next step can depend on it."""
		tool = self.tools.get(name)
		if tool is None:
			return {"ok": False, "say": f"I don't have the {name} tool any more."}
		args = {key: value for key, value in (args or {}).items() if key in tool.params}
		try:
			result = await tool.handler(**args)
		except (DesktopUnavailable, DesktopError, BrowserUnavailable, Refused) as error:
			result = {"ok": False, "say": str(error)}
		except Exception:  # a tool bug must never take the assistant down
			log.exception("workflow step %s failed", name)
			result = {"ok": False, "say": "Something went wrong on my side, so I stopped."}
		self._audit(tool, args, result)
		return result

	def _audit(self, tool: Tool, args: dict, result: dict) -> None:
		"""One audit line per tool run (Settings → Activity): which tool, its permission level, the outcome, and argument
		names. Values only for arguments the tool marks safe (audit_values); never typed text or personal values."""
		summary = ", ".join(f"{k}={str(args[k])[:120]}" if k in tool.audit_values else k for k in sorted(args)) or "-"
		outcome = "cancelled" if result.get("detail") in ("cancelled", "superseded") else ("ok" if result.get("ok") else "refused" if result.get("refused") else "failed")
		try:
			self.store.record_audit(tool.name, tool.permission, summary or "-", outcome, str(result.get("detail", ""))[:200])
		except Exception:  # noqa: BLE001 - auditing must never break the action itself
			log.warning("audit write failed for %s", tool.name)

	# ------------------------------------------------------------------ handling an utterance without Live

	async def handle(self, text: str, source: str = "voice") -> bool:
		"""Local fast path, then the planner (local model, or Gemini if switched on). Returns False if this isn't an assistant request (forms etc.)."""
		self.context.history.append(("user", text))
		self.context.language = detect_language(text)
		routed = route_locally(text)
		if self.shopping.active and (followup := shopping_followup(text)) is not None:
			await self.run_tool(*followup)  # "open the second one", "add it to my cart": only mean this while shopping
			return True
		if self.reminders.awaiting_answer():
			# The last thing Yuna asked was about a reminder: this is the answer, unless it's clearly something else.
			if routed is None or routed[0] == "set_reminder":
				if re.match(r"^\W*(never ?mind|cancel|forget it|no|stop)\b", intents.clean(text)):
					self.reminders.drop_question()
					self.say("OK, no reminder.", "result")
					return True
				await self.run_tool("set_reminder", {"request": text, "answer": routed is None})
				return True
			self.reminders.drop_question()
		if routed:
			name, args = routed
			if name == "_alternative_song":
				name, args = "next_song", {"alternative": True}  # through the runner: announced, cancellable, one lane
			await self.run_tool(name, args)
			return True
		if not (self.brain and self.brain.available):
			return False
		plan = await self.brain.plan(text, self.planning_context(), self.tool_catalogue(), tools=self.tools)
		if plan is None:
			return False
		if plan.get("mode") == "form":
			return False
		if plan.get("reply") and not plan.get("steps"):
			self.say(plan["reply"], "result")
			return True
		for step in redundant_browser_steps_removed(plan.get("steps", []))[:4]:
			try:
				args = json.loads(step.get("args_json") or "{}")
			except json.JSONDecodeError:
				args = {}
			await self.run_tool(step.get("tool", ""), args)
		if plan.get("reply") and not plan.get("steps"):
			self.say(plan["reply"])
		return True

	def planning_context(self) -> str:
		ctx = self.context
		open_windows = getattr(self.desktop, "recent_windows", list)()[:8]
		prefs = {}
		with contextlib.suppress(Exception):
			prefs = {k: v["value"] for k, v in self.store.preferences().items()}
		parts = [
			f"Now: {datetime.now().strftime('%A %d %B %Y, %H:%M')} (Nepal time if the host is in Nepal).",
			f"Foreground window: {ctx.foreground.get('process', '?')} — {ctx.foreground.get('title', '')[:80]}"
			+ (" (a text field is focused)" if ctx.foreground.get("editable") else ""),
			f"Other open windows: {[w['process'] for w in open_windows[1:]]}",
			f"Last music: {ctx.last_music.get('title', 'none')}",
			f"Last files found: {[f['name'] for f in ctx.last_files[:5]]}",
			f"Remembered preferences (user-approved): {prefs or 'none'}",
			f"Reading aloud: {self.browse.reader.describe()}" + (f" Last read: {self.browse.last_document.title}." if self.browse.last_document else ""),
			"Recent conversation: " + " | ".join(f"{who}: {what[:120]}" for who, what in list(ctx.history)[-6:]),
		]
		return "\n".join(parts)

	def recognition_prompt(self) -> str:
		"""Names Whisper should expect next: the open question's choices, the song, apps on this PC, files just found."""
		task = getattr(self.controller, "task", None)
		question = getattr(task, "question", None) if task is not None and task.status in ("needs_input", "needs_approval") else None
		return recognition_prompt(
			choices=list(getattr(question, "choices", None) or []),
			music=str(self.context.last_music.get("title") or ""),
			apps=[a.get("name", "") for a in self._apps],
			files=[f.get("name", "") for f in self.context.last_files[:5]],
		)

	def tool_catalogue(self, about: str = "") -> str:
		"""Every tool, or only the likely ones for `about` (a small local model answers faster and better from a short list)."""
		tools = [self.tools[n] for n in local_plan.likely(self.tools, about, 20)] if about else list(self.tools.values())
		lines = []
		for tool in tools:
			params = ", ".join(f"{k}:{p.type}{'' if p.required else '?'}" + (f" one of {p.enum}" if p.enum else "") for k, p in tool.params.items())
			lines.append(f"- {tool.name}({params}): {tool.description}")
		return "\n".join(lines)

	# ------------------------------------------------------------------ tools

	def _build_tools(self) -> list[Tool]:
		S, N, B = "string", "number", "boolean"
		b = self.browse
		w = self.writing
		r = self.reminders
		shop = self.shopping
		f = self.files
		web = self.web
		o = self.organizer
		page = {"permission": "change", "slow": True}
		return [
			Tool("open_app", "Open or bring forward an installed Windows app by name (Spotify, VS Code, Word, WhatsApp, Notepad…).", {"name": Param(S, "App name as the user said it")}, self.open_app, slow=True, lane="app"),
			Tool("switch_window", "Switch to another open window: 'previous' for the last app, or part of an app/window name.", {"target": Param(S, "'previous' or an app/window name")}, self.switch_window),
			Tool("close_window", "Close a window, as its X button does: 'this', 'the other one', an app or title, or 'all'. The app still asks about unsaved work.", {"target": Param(S, "'this', 'other', 'all', or an app/window name", required=False)}, self.windows.close_window, lane="window", permission="change"),
			Tool("list_windows", "Say which windows are open and which one the user is in.", {}, self.windows.list_windows),
			Tool("shortcut", "Do an everyday keyboard action in the current window.", {"name": Param(S, "which", enum=sorted(SHORTCUTS))}, self.windows.shortcut, permission="change", audit_values=("name",)),
			Tool("mouse", "Move the mouse to something, double-click or right-click it, or scroll.", {"action": Param(S, "action", enum=["move", "click", "double_click", "right_click", "scroll_up", "scroll_down"]), "name": Param(S, "what to point at, by name", required=False)}, self.windows.mouse, permission="change", audit_values=("action",)),
			Tool("set_browser", "Choose where websites open: 'default' (the user's own default browser), a browser's name, or 'yuna' for the separate Yuna browser.", {"which": Param(S, "default, firefox, chrome, edge, vivaldi…, or yuna")}, self.windows.set_browser, permission="change", audit_values=("which",)),
			Tool("list_accounts", "Say which websites have a saved sign-in (names only, never passwords).", {}, self.accounts.list_accounts),
			Tool("save_account", "Save a sign-in for a website: Windows itself asks for the name and password. Never ask the user to say a password.", {"site": Param(S, "website, if not the current one", required=False), "nickname": Param(S, "what the user calls it, e.g. work", required=False)}, self.accounts.save_account, slow=True, permission="change", audit_values=("site",)),
			Tool("forget_account", "Forget a saved sign-in, after a yes.", {"site": Param(S, "website", required=False), "account": Param(S, "which account", required=False)}, self.accounts.forget_account, permission="destructive", audit_values=("site",)),
			Tool("name_account", "Give a saved sign-in a nickname, e.g. 'work' or 'personal'.", {"nickname": Param(S, "the nickname"), "account": Param(S, "which account", required=False), "site": Param(S, "website", required=False)}, self.accounts.name_account, permission="change"),
			Tool("play_music", "Find a song, artist, playlist or video on Spotify or YouTube and play it (verified).", {"app": Param(S, "only if the user named it", required=False, enum=["spotify", "youtube"]), "query": Param(S, "Song and/or artist, e.g. 'Pearls Sade'")}, self.play_music, slow=True, lane="music"),
			Tool("next_song", "Play a different song: alternative=true picks another result for the last request ('not that one'), false skips to YouTube's next.", {"alternative": Param(B, "true for another result of the same search", required=False)}, self.next_song, slow=True, lane="music"),
			Tool("media_control", "Pause, resume, skip or go back in whatever is playing.", {"action": Param(S, "media action", enum=["pause", "resume", "next", "previous"])}, self.media_control, lane="music"),
			Tool("set_volume", "Change the system volume: an exact level, or a relative change.", {"level": Param(N, "0-100 exact level", required=False), "change": Param(S, "relative change", required=False, enum=["up", "down", "up_a_lot", "down_a_lot", "mute", "unmute"]), "amount": Param(N, "how many percent for up or down, when a number was said", required=False)}, self.set_volume),
			Tool("open_folder", "Open a standard folder in File Explorer.", {"folder": Param(S, "folder", enum=["downloads", "documents", "desktop", "pictures", "music", "videos", "home"])}, self.open_folder),
			Tool("find_files", "Find the user's files by name words and/or kind, newest first.", {"query": Param(S, "words in the file name", required=False), "kind": Param(S, "kind of file", required=False, enum=list(FILE_KINDS)), "folders": Param(B, "look for folders (projects) instead of files", required=False)}, self.find_files, lane="files"),
			Tool("open_found", "Open one of the files or folders from the last find_files result (1 = first).", {"number": Param(N, "1-based position in the last results"), "with_app": Param(S, "'vscode' to open a folder/project in VS Code", required=False)}, self.open_found),
			Tool("open_website", "Open a website in the user's own browser: a URL, or a known site (news, youtube, gmail, github, linkedin…).", {"site": Param(S, "URL or site name"), "browser": Param(S, "a browser the user named, e.g. firefox; 'yuna' for the Yuna browser", required=False), "background": Param(B, "true to open it without bringing it to the front", required=False)}, self.open_website, lane="browser"),
			Tool("take_screenshot", "Save a picture to Pictures\\Screenshots: the screen, one window, the web page, the whole web page, or a region to crop.", {"target": Param(S, "what to capture", required=False, enum=["screen", "window", "page", "full_page", "region"])}, self.screen.screenshot),
			Tool("type_text", "Type text into the app the user was in (dictation, drafts). Never presses Enter or sends anything.", {"text": Param(S, "The exact final text to type")}, self.type_text, lane="typing", permission="change"),
			Tool("rewrite_selection", "Rewrite the text the user has selected, as instructed (e.g. 'professional English'), replacing it.", {"instruction": Param(S, "How to rewrite it")}, self.rewrite_selection, lane="typing", permission="change"),
			Tool("read_selection", "Read the text the user has selected (to summarise, translate or answer about it).", {}, self.read_selection),
			Tool("get_time", "Say the current time, date or day of the week.", {"what": Param(S, "what to say", required=False, enum=["time", "date", "day"])}, self.get_time),
			Tool("get_weather", "Current weather and today's forecast for a place (default Kathmandu).", {"place": Param(S, "City or place", required=False)}, self.get_weather),
			Tool("convert_currency", "Convert money between currencies with today's rate (NPR supported).", {"amount": Param(N, "Amount"), "from_currency": Param(S, "ISO code like USD"), "to_currency": Param(S, "ISO code like NPR")}, self.convert_currency),
			Tool("look_up", "A short encyclopedia summary of a topic (Wikipedia).", {"topic": Param(S, "Topic")}, self.look_up),
			Tool("remember", "Remember a preference the user explicitly asked you to remember.", {"key": Param(S, "what kind", enum=sorted(self.store.PREFERENCE_KEYS)), "value": Param(S, "The value")}, self.remember, permission="change"),
			Tool("forget", "Forget a remembered preference.", {"key": Param(S, "what kind", enum=sorted(self.store.PREFERENCE_KEYS))}, self.forget, permission="change"),
			Tool("hide_yuna", "Hide Yuna's on-screen capsule (Yuna keeps running and listening if wake is on).", {}, self.hide_yuna),
			# ---- the Yuna browser and reading (browse.py)
			Tool("browse", "Open a web page: a URL or a site name (wikipedia, daraz, x, linkedin, gmail).", {"site": Param(S, "URL or site name")}, b.browse, lane="browser"),
			Tool("list_tabs", "List the tabs open in the Yuna browser.", {}, b.list_tabs),
			Tool("switch_tab", "Bring a Yuna-browser tab to the front: its number or words from its title.", {"which": Param(S, "tab number or title words")}, b.switch_tab),
			Tool("close_tab", "Close a tab in the user's own browser (or the Yuna browser): 'this' for the current one, a number, or title words.", {"which": Param(S, "'this', a number, or title words", required=False)}, b.close_tab),
			Tool("scroll_page", "Scroll the current Yuna-browser page.", {"direction": Param(S, "direction", enum=["down", "up", "top", "bottom"])}, b.scroll_page),
			Tool("find_on_page", "Find and highlight text on the current page.", {"text": Param(S, "text to find")}, b.find_on_page),
			Tool("describe_page", "Say what's on the current page: title, sections, buttons and fields.", {}, web.overview),
			# ---- operating any page (web.py): what's on it, then acting on it by number or name
			Tool("list_content", "Read out the videos, results, posts or articles on the current page, numbered in page order. more=true reads the next ones.", {"more": Param(B, "true to continue from where the last list ended", required=False)}, web.list_content, slow=True),
			Tool("item_details", "Tell more about one numbered item from the list (title, creator, details).", {"number": Param(N, "1-based position; -1 for the last")}, web.item_details),
			Tool("open_item", "Open a numbered item from the last list on the page (or the last found file).", {"number": Param(N, "1-based position; -1 for the last", required=False)}, self.open_item, lane="page", **page),
			Tool("describe_video", "Say what the video in view is about and who made it, from the page's own text.", {"question": Param(S, "the user's question", required=False)}, web.describe_video, slow=True),
			Tool("go_back", "Go back to the previous page in the Yuna browser.", {}, web.go_back, lane="page"),
			Tool("click_element", "Click a button, link or control on the current page, by its name as the user said it. Anything that sends, posts, buys or deletes is shown for approval first.", {"name": Param(S, "what to click, e.g. 'sign in' or 'the download button'")}, web.click_element, lane="page", **page),
			Tool("type_into", "Type the user's words into a box on the current page. Never a password; never sends.", {"text": Param(S, "exactly what to type"), "field": Param(S, "which box, e.g. 'search' or 'comment'", required=False), "submit": Param(B, "true to press Enter in a search box", required=False)}, web.type_into, lane="page", **page),
			Tool("search_here", "Search the current website using its own search box.", {"query": Param(S, "what to search for")}, web.search_here, lane="page", **page),
			Tool("search_youtube", "Search YouTube in the Yuna browser and read out the results.", {"query": Param(S, "what to search for")}, self.search_youtube, slow=True),
			Tool("press_key", "Press a key on the page to move around or activate.", {"key": Param(S, "key", enum=["enter", "tab", "shift_tab", "escape", "space", "arrow_down", "arrow_up", "arrow_left", "arrow_right", "page_down", "page_up"])}, web.press_key, lane="page", **page),
			Tool("list_elements", "List the page's buttons, links, headings or fields.", {"kind": Param(S, "which", enum=["buttons", "links", "headings", "fields"])}, web.list_elements),
			Tool("where_am_i", "Say which page is open and what has the focus.", {}, web.where_am_i),
			Tool("keep_scrolling", "Keep moving through a short-video feed (Shorts, TikTok) or a long page until told to stop. Never likes, follows or comments.", {}, self.feed.start),
			Tool("feed_control", "Steer the scrolling: pause, resume, faster, slower, next, previous or stop.", {"action": Param(S, "action", enum=["start", "pause", "resume", "faster", "slower", "next", "previous", "stop"])}, self.feed.control),
			Tool("sign_in", "Sign in to a website with a saved sign-in, or wait while the user types their own password. Never ask for a password.", {"site": Param(S, "website, if not the current one", required=False), "account": Param(S, "which account, e.g. 'work' or an email, if the user said", required=False)}, web.sign_in, slow=True, permission="change"),
			Tool("publish_post", "Publish a post on LinkedIn, X or the open page. Shows the exact text and waits for a yes before pressing Post.", {"text": Param(S, "the exact post text; empty publishes the last draft", required=False), "platform": Param(S, "where", required=False, enum=["linkedin", "x"])}, web.publish_post, slow=True, permission="destructive"),
			Tool("upload_file", "Attach one of the user's files to the upload control on the current page, after a yes that names the file and website. Does not submit.", {"query": Param(S, "words from the file name", required=False), "kind": Param(S, "kind of file", required=False, enum=["photo", "pdf", "document", "presentation", "spreadsheet", "video", "screenshot", "invoice", "image"]), "number": Param(N, "1-based position in the last found files", required=False), "field": Param(S, "which upload box", required=False)}, web.upload_file, slow=True, permission="destructive"),
			Tool("forget_site", "Remove Yuna's saved permission to act on a website.", {"site": Param(S, "website")}, web.forget_site, permission="change", audit_values=("site",)),
			Tool("list_sites", "Say which websites Yuna is allowed to act on.", {}, web.list_sites),
			# ---- seeing the screen, and the camera (screen.py)
			Tool("describe_screen", "Say what's on the screen or answer a question about it (an error, what to do next).", {"question": Param(S, "the user's question", required=False)}, self.screen.describe, slow=True),
			Tool("screen_share", "Live screen mode with a visible indicator: start, pause, resume or stop watching a window.", {"action": Param(S, "action", enum=["start", "pause", "resume", "stop"]), "target": Param(S, "app or window name, when starting", required=False)}, self.screen.share, audit_values=("action",)),
			Tool("camera", "The webcam: open (asks first), capture a photo, retake, save it, or close.", {"action": Param(S, "action", enum=["open", "capture", "retake", "save", "close"])}, self.screen.camera, slow=True, lane="camera", permission="destructive", audit_values=("action",)),
			Tool("read_page", "Read the current page's main article aloud (menus and ads removed).", {}, b.read_page, lane="reading"),
			Tool("summarize_page", "Summarise the current page in a few sentences.", {}, b.summarize_page),
			Tool("ask_page", "Answer a question about the current page from its text.", {"question": Param(S, "the question")}, b.ask_page),
			Tool("read_wikipedia", "Open a Wikipedia article and read it aloud section by section, or just say its summary.", {"topic": Param(S, "article topic"), "summary": Param(B, "true for a short summary only", required=False)}, b.read_wikipedia, lane="reading"),
			Tool("read_book", "Find one of the user's books or documents (PDF, Word, PowerPoint, Excel, EPUB, TXT, Markdown) by name and read it aloud from where they left off.", {"query": Param(S, "words from the file name")}, b.read_book, lane="reading"),
			Tool("reading_control", "Control reading aloud: pause, resume (continue reading, also a book read before), skip a paragraph, go back, next chapter, stop, or say where we are.", {"action": Param(S, "action", enum=["pause", "resume", "skip", "back", "next_chapter", "stop", "where"])}, b.reading_control),
			Tool("ask_reading", "Answer a question about the article, chapter or book being read (or just read).", {"question": Param(S, "the question")}, b.ask_reading),
			Tool("write_email", "Draft an email from the user's request and open it ready to send (Gmail in the Yuna browser, or the default mail app). Never sends.", {"request": Param(S, "what the email should say, in the user's words"), "to": Param(S, "email addresses the user said", required=False), "subject": Param(S, "subject if the user gave one", required=False), "via": Param(S, "where to open it", required=False, enum=["gmail", "mail_app"])}, w.write_email, lane="writing", permission="change"),
			Tool("write_post", "Draft a post for X or LinkedIn from the user's request and open the composer with it filled in. Never posts.", {"platform": Param(S, "where", enum=["x", "linkedin"]), "request": Param(S, "what the post should say, in the user's words")}, w.write_post, lane="writing", permission="change"),
			Tool("improve_post", "Make the last post draft better and open it again. Offer this after drafting.", {"how": Param(S, "what to change, if said", required=False)}, w.improve_post, lane="writing", permission="change"),
			Tool("point_at", "Point Yuna's own cursor at a button, box or words on screen, to show the user where it is. Clicks nothing.", {"target": Param(S, "what to point at, by name")}, self.extras.point_at, permission="read"),
			Tool("draw", "Draw on Yuna's board and explain step by step: shapes, diagrams, how something works, maths, pictures, or a 3D model (say 3D in the request). Use whenever asked to draw or explain visually.", {"request": Param(S, "what to draw or explain, in the user's words")}, self.extras.draw, slow=True, lane="drawing"),
			Tool("write_document", "Write a Word, PDF or text document about something, save it in Documents and open it.", {"request": Param(S, "what it should be about"), "format": Param(S, "file type", required=False, enum=["word", "pdf", "text"])}, self.extras.write_document, slow=True, lane="writing", permission="change"),
			Tool("research", "Research a topic in the background and save a report. The user can keep talking meanwhile.", {"topic": Param(S, "what to research")}, self.extras.research),
			Tool("research_status", "Say what is being researched.", {}, self.extras.research_status),
			Tool("stop_research", "Stop background research.", {}, self.extras.stop_researching),
			Tool("push_project", "Push a project folder to GitHub: shows what will be committed and where it goes, asks, then commits and pushes. Use for 'push it' or 'push my project'. Never open a terminal or ask Claude Code for this.", {"folder": Param(S, "the folder's name as the user said it")}, self.pushes.push_project, slow=True, lane="push", permission="change"),
			Tool("close_board", "Close the drawing board.", {}, self.extras.close_board, lane="drawing"),
			Tool("camera_photo", "Open the Windows Camera app, count down 3 2 1 and take a photo.", {}, self.extras.camera_photo, slow=True, lane="camera", permission="destructive"),
			Tool("open_chats", "Open the chats/inbox of Instagram, Facebook, LinkedIn, X or Gmail.", {"site": Param(S, "which site")}, self.extras.open_chats, lane="page"),
			Tool("sign_out", "Sign the user out of a website, after a yes.", {"site": Param(S, "which site")}, self.extras.sign_out, slow=True, lane="page", permission="destructive"),
			Tool("open_draft_again", "Open the last email or post draft again (after signing in, say).", {}, w.open_draft_again, lane="writing", permission="change"),
			Tool("ask_claude_code", "Open Claude Code in VS Code with a request filled in for the user to send (optionally in a named project folder). Never sends or accepts changes.", {"prompt": Param(S, "the request for Claude, in the user's words"), "project": Param(S, "project folder name, if the user named one", required=False)}, w.ask_claude_code, permission="change"),
			Tool("move_file", "Move one of the last found files or folders (1 = first) to Desktop, Documents, Downloads, Pictures, Music or Videos, after the user confirms the exact path.", {"to_folder": Param(S, "destination", enum=["desktop", "documents", "downloads", "pictures", "music", "videos"]), "number": Param(N, "1-based position in the last results", required=False)}, f.move_file, permission="change", audit_values=("to_folder", "number")),
			Tool("create_folder", "Create a new folder in a standard folder, after the user confirms.", {"name": Param(S, "the new folder's name"), "in_folder": Param(S, "where", enum=["desktop", "documents", "downloads", "pictures", "music", "videos"], required=False)}, f.create_folder, permission="change", audit_values=("in_folder",)),
			Tool("recycle_file", "Move one of the last found files or folders to the Recycle Bin (never deletes permanently), after the user confirms; a folder with things in it needs a second yes.", {"number": Param(N, "1-based position in the last results", required=False)}, f.recycle_file, permission="destructive", audit_values=("number",)),
			Tool("read_clipboard", "Read the text on the user's clipboard aloud, after they say yes.", {}, f.read_clipboard, permission="destructive"),
			Tool("window_state", "Minimise, maximise or restore the window the user was in.", {"state": Param(S, "what to do", enum=["minimize", "maximize", "restore"])}, f.window_state, permission="change", audit_values=("state",)),
			Tool("shop", "Search Daraz (daraz.com.np) in the Yuna browser, read the listings and say the top picks within the user's budget.", {"query": Param(S, "what to buy and any budget, in the user's words, e.g. 'headphones under 3000'")}, shop.shop, lane="shopping"),
			Tool("open_product", "Open one of the Daraz results (1 = first).", {"number": Param(N, "1-based position in the results")}, shop.open_product, lane="shopping", audit_values=("number",)),
			Tool("compare_products", "Compare Daraz results by price, rating and reviews.", {"numbers": Param(S, "1-based positions to compare, e.g. '1, 2'")}, shop.compare_products, audit_values=("numbers",)),
			Tool("add_to_cart", "Add the open Daraz product (or result number N) to the cart after the user confirms. Never checks out or pays.", {"number": Param(N, "result number, if not the open product", required=False)}, shop.add_to_cart, lane="shopping", permission="destructive", audit_values=("number",)),
			Tool("stop_shopping", "Stop shopping: cancel the search and close the shopping tab.", {}, shop.stop_shopping),
			Tool("set_reminder", "Set a reminder from what the user said (when + what). Ambiguous times are asked back, never guessed.", {"request": Param(S, "the user's words, e.g. 'remind me tomorrow at 10 am to call the bank'"), "answer": Param(B, "true when the words answer Yuna's last question about a reminder", required=False)}, r.set_reminder, permission="change"),
			Tool("remember_answers", "Keep the answers the user just gave in a form, so later forms don't ask again.", {}, self._remember_answers, permission="change"),
			Tool("set_timer", "Start a countdown timer. Several can run at once.", {"duration": Param(S, "how long, e.g. '10 minutes'"), "name": Param(S, "what it's for, if said", required=False)}, self.timers.set_timer),
			Tool("timer_status", "Say how long is left on the running timers, or one of them.", {"which": Param(S, "its name, if said", required=False)}, self.timers.timer_status),
			Tool("cancel_timer", "Cancel a running timer by name, or 'all'.", {"which": Param(S, "its name, or 'all'", required=False)}, self.timers.cancel_timer),
			Tool("change_timer", "Add time to a running timer, or take some off.", {"duration": Param(S, "how much"), "which": Param(S, "its name, if said", required=False), "less": Param(B, "true to take time off", required=False)}, self.timers.change_timer),
			Tool("send_message", "Write names in English letters. Send a WhatsApp or Discord message to someone. Shows the exact text and person and waits for a yes.", {"to": Param(S, "the person's or channel's name"), "text": Param(S, "exactly what to send; empty if the user didn't say", required=False), "app": Param(S, "which app", required=False, enum=sorted(CHAT_APPS))}, self.messages.send_message, slow=True, lane="message", permission="change", audit_values=("app",)),
			Tool("set_music_app", "Choose where songs play by default.", {"which": Param(S, "app", enum=["spotify", "youtube"])}, self.spotify.set_music_app, audit_values=("which",)),
			Tool("write_code", "Write a program or script into a new file and open it. Never runs it.", {"request": Param(S, "what it should do, and the language if said")}, w.write_code, slow=True, lane="writing", permission="change"),
			Tool("add_task", "Add a task to the user's to-do list.", {"task": Param(S, "the task, with any date, repeat or priority the user said"), "priority": Param(S, "priority", required=False, enum=["high", "normal", "low"]), "due": Param(S, "when it's due, if not in the task", required=False)}, o.add_task, permission="change"),
			Tool("list_tasks", "Say the user's open tasks.", {"when": Param(S, "which", required=False, enum=["today", "tomorrow", "overdue", "high"])}, o.list_tasks, audit_values=("when",)),
			Tool("complete", "Mark a task or a daily habit as done.", {"which": Param(S, "its name")}, o.complete, permission="change"),
			Tool("change_task", "Change a task's priority or due date.", {"which": Param(S, "the task"), "priority": Param(S, "priority", required=False, enum=["high", "normal", "low"]), "due": Param(S, "new date", required=False)}, o.change_task, permission="change"),
			Tool("delete_task", "Remove a task.", {"which": Param(S, "the task")}, o.delete_task, permission="change"),
			Tool("restore_task", "Bring back the task that was just removed.", {}, o.restore_task, permission="change"),
			Tool("add_habit", "Track a daily habit, or a named routine of several.", {"name": Param(S, "the habit; for a routine, its parts separated by commas"), "routine": Param(S, "the routine's name, e.g. morning", required=False)}, o.add_habit, permission="change"),
			Tool("habit_status", "Say which habits are done today, or one habit's streak.", {"which": Param(S, "one habit", required=False)}, o.habit_status),
			Tool("remove_habit", "Stop tracking a habit, after a yes.", {"which": Param(S, "the habit")}, o.remove_habit, permission="destructive"),
			Tool("focus", "Start focus mode: a countdown that puts chat and game apps away.", {"duration": Param(S, "how long, default 25 minutes", required=False), "on": Param(S, "what the user is working on", required=False)}, o.focus, audit_values=("duration",)),
			Tool("end_focus", "End focus mode.", {}, o.end_focus),
			Tool("focus_status", "Say how much focus time is left.", {}, o.focus_status),
			Tool("brief", "Say what's on today: tasks due, reminders and habits left.", {}, o.brief),
			Tool("magnifier", "Magnify the screen with Yuna's glass lens: on, off, closer, farther. windows=true only when the user says Windows Magnifier by name. To enlarge one named thing or a part of the screen, use zoom.", {"action": Param(S, "what to do", enum=["on", "off", "closer", "farther", "invert", "normal_colours"]), "level": Param(N, "percent, 100-1600", required=False), "view": Param(S, "view", required=False, enum=sorted(VIEWS)), "windows": Param(B, "the user named Windows Magnifier", required=False), "follow": Param(S, "what it follows", required=False, enum=["mouse", "focus", "both"])}, self.magnify.magnify, audit_values=("action", "level", "view", "follow")),
			Tool("zoom", "Yuna's glass zoom lens, the way to magnify for someone who can't see something well. action on with no section or target: a lens following the mouse. section: that part of the screen ('1'-'6' of a 3x2 grid, or middle, top, bottom, left, right). target: find that thing in the current window and enlarge it, e.g. 'search box'. sections: show the numbered grid so the user can choose.", {"action": Param(S, "what to do", enum=["on", "off", "sections", "closer", "farther"]), "section": Param(S, "1-6, middle, top, bottom, left or right", required=False), "target": Param(S, "the thing on screen to enlarge, in the user's words", required=False), "level": Param(N, "percent, 125-800", required=False)}, self.zoom.zoom, audit_values=("action", "section", "level")),
			Tool("widget", "Show or hide the small today widget (timers, focus, tasks, habits).", {"show": Param(B, "show it")}, self.widget, audit_values=("show",)),
			Tool("change_setting", "Change one of Yuna's own settings.", {"key": Param(S, "which setting", enum=[*SWITCHES, *CHOICES, *STEPS]), "value": Param(S, "'on'/'off', one of its choices, or 'up'/'down'")}, self.options.change_setting, permission="change", audit_values=("key", "value")),
			Tool("permission_profile", "Say or change how much Yuna may do without asking. Less asking needs a yes.", {"name": Param(S, "mode; empty to just say it", required=False, enum=list(PROFILES))}, self.options.permission_profile, permission="change", audit_values=("name",)),
			Tool("windows_settings", "Open a page of Windows Settings.", {"page": Param(S, "which page", enum=list(WINDOWS_PAGES))}, self.options.windows_settings),
			Tool("list_reminders", "Say the user's upcoming reminders.", {}, r.list_reminders),
			Tool("delete_reminder", "Delete a reminder (words from it) or 'all', after the user confirms.", {"which": Param(S, "words from the reminder, or 'all'")}, r.delete_reminder, permission="change"),
		]

	# ---- apps and windows

	async def _catalogue(self) -> list[dict]:
		if not self._apps or time.time() - self._apps_at > 600:
			result = await self.desktop.call("apps.list")
			self._apps = result.get("apps", [])
			self._apps_at = time.time()
		return self._apps

	async def find_app(self, name: str) -> dict | None:
		wanted = intents.clean(name)
		wanted = APP_ALIASES.get(wanted, wanted)
		apps = await self._catalogue()
		risky = re.compile(r"\b(uninstall\w*|remov\w+|restor\w+|reset\w*|backup\w*|repair\w*|private browsing|recover\w*)\b", re.I)  # whole word families: "Uninstaller", "Removal Tool", "Recovery Drive"
		scored = []
		for app in apps:
			label = intents.clean(app["name"])
			if risky.search(label):
				continue
			if label == wanted:
				score = 3.0
			elif label.startswith(wanted) or wanted in label.split(" "):
				score = 2.0
			elif wanted in label:
				score = 1.5
			else:
				words = set(wanted.split())
				score = len(words & set(label.split())) / max(1, len(words))
			if score >= 1.0:
				scored.append((score, -len(label), app))
		scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
		return scored[0][2] if scored else None

	async def _remember_answers(self) -> dict:
		return self.controller.remember_answers()

	async def widget(self, show: bool = True) -> dict:
		await self.desktop.call("widget", show=bool(show))
		self.organizer.publish()
		return {"ok": True, "say": "Here it is. Drag it anywhere." if show else "Hidden."}

	async def open_app(self, name: str) -> dict:
		wanted = intents.clean(name)
		if wanted in ("browser", "the browser", "yuna browser", "the yuna browser", "ब्राउजर"):
			if "yuna" not in wanted and self.windows.uses_own_browser():
				mine = ((await self.desktop.call("browsers.info")).get("default") or {}).get("name") or ""
				if mine and intents.clean(mine) != wanted:
					return await self.open_app(mine)
			await self.desktop.call("browser.open", timeout=20)
			return {"ok": True, "say": "The Yuna browser is open."}
		if SITE_NAMES.get(wanted, wanted) in SITE_URLS:
			return await self.open_website(wanted)
		folder = KNOWN_FOLDERS.get(intents.clean(name))
		if folder:
			return await self.open_folder(folder)
		app = await self.find_app(name)
		bare = " ".join(w for w in wanted.split() if w not in ("my", "the", "that", "this"))
		if app is None and bare and bare != wanted:
			app = await self.find_app(bare)  # "my calculator" is the Calculator app
		if app is None and re.match(r"^[\w-]+(\.[\w-]+)+$", wanted):
			return await self.open_website(wanted)
		if app is None and looks_like_a_file_request(wanted):
			return await self.find_files(**file_request(wanted))  # "open my resume": no such app, so look for the file
		if app is None:
			return {"ok": False, "say": f"I couldn't find an app called {name} on this computer."}
		async with self.busy(f"Opening {app['name']}"):
			result = await self.desktop.call("apps.launch", timeout=20, app_id=app["app_id"], name=app["name"])
		self.context.last_app = app["name"]
		if result.get("already_running"):
			return {"ok": True, "say": f"{app['name']} is already open; I brought it forward." if result.get("focused") else f"{app['name']} is open, but Windows wouldn't let me bring it to the front.", "app": app["name"]}
		if result.get("launched"):
			return {"ok": True, "say": f"{app['name']} is open.", "app": app["name"], "window": result.get("window", {}).get("title")}
		return {"ok": False, "say": f"I started {app['name']}, but no window appeared yet.", "detail": result.get("detail")}

	async def switch_window(self, target: str) -> dict:
		target_clean = intents.clean(target)
		if target_clean in ("previous", "last", "back", "the previous one", "अघिल्लो", "पहिलेको"):
			result = await self.desktop.call("windows.previous")
		else:
			windows = (await self.desktop.call("windows.list")).get("windows", [])
			alias = APP_ALIASES.get(target_clean, target_clean)
			match = next((w for w in windows if alias in w["title"].lower() or alias in w["process"].lower() or target_clean in w["title"].lower()), None)
			if match is None:
				return {"ok": False, "say": f"I don't see a window for {target}."}
			result = await self.desktop.call("windows.focus", hwnd=match["hwnd"])
		window = result.get("window", {})
		if not result.get("focused"):
			return {"ok": False, "say": "Windows didn't let me switch just then."}
		return {"ok": True, "say": f"Switched to {short_title(window)}.", "window": window.get("title")}

	# ---- music

	async def _with_browser(self, call: Callable[[], Awaitable[dict]]) -> dict:
		"""YouTube plays in the Yuna browser. If it was closed, the desktop app reopens it (its own profile, never the
		user's) and Yuna tries once more."""
		try:
			return await call()
		except BrowserUnavailable:
			if not self.desktop.available:
				raise
			self.say("Opening the Yuna browser first.", "progress")
			opened = await self.desktop.call("browser.open", timeout=20)
			if not opened.get("running"):
				raise
			return await call()

	async def play_music(self, query: str, app: str = "") -> dict:
		if app == "spotify" or (app != "youtube" and not query.lower().rstrip().endswith("youtube") and self.spotify.preferred()):
			result = await self.spotify.play(query)
			# "Not that one" and "next" must stay on Spotify: remember where this played and which recording.
			self.context.last_music = {"query": query, "title": result.get("title", ""), "choice": {}, "skipped": [], "app": "spotify", "labels": [result["label"]] if result.get("label") else []}
			return result
		# Lookarounds, not \b: \b misfires next to Devanagari vowel signs.
		query = re.sub(r"(?:^|(?<=\s))(?:on youtube|in youtube|youtube\s*(?:मा|ma|maa)|the song|song|गीत|गाना)(?=$|\s|[,.।!?])", "", query, flags=re.I)
		query = re.sub(r"\s{2,}", " ", query).strip(" ,.।") or query
		# "हुन्छ हुन्छ, त्यो गीत बजाउन एकचोटि" (OK OK, play that song once): acknowledgements and "once/again" are not
		# part of the title, and "that one" means the last song.
		query = re.sub(r"^(?:(?:हुन्छ|ठिक छ|ठीक छ|ok|okay|huncha|hunchha|thik cha|ल|la|please)[\s,।!]*)+", "", query, flags=re.I)
		query = re.sub(r"[\s,]*(?:एकचोटि|एक चोटि|फेरि|ekchoti|ek choti|pheri|feri|once|again|one more time)$", "", query, flags=re.I).strip(" ,.।")
		if re.fullmatch(r"(?:त्यो|यो|tyo|yo|that|that one|it|this|this one|same|उही|uhi)?", query.strip().lower()):
			last = self.context.last_music.get("query")
			if not last:
				return {"ok": False, "say": "Which song should I play?"}
			query = last
		self.say(f"Looking for {query} on YouTube.", "progress")  # captioned; Live already acknowledged aloud
		async with self.busy("Finding it on YouTube"):
			search = query
			# A Nepali speaker's song and artist names come back phonetically spelled ("Seed by Pearls", "साडेको परोस").
			spoken_nepali = self.context.language in ("ne", "mixed") or DEVANAGARI.search(query) or ROMAN_NEPALI.search(query)
			if spoken_nepali and self.brain and self.brain.available:
				search = await self.brain.music_search(query) or query  # -> "Sade Pearls"
			result = await self._play(search)
			query = search
		self.context.last_music = {"query": query, "title": result.get("title", ""), "choice": result.get("choice") or {}, "skipped": []}
		return self._music_outcome(result)

	async def _play(self, query: str, exclude: set[str] | None = None) -> dict:
		if self.windows.uses_own_browser():
			return await self.windows.play_on_youtube(query, exclude)
		return await self._with_browser(lambda: self.youtube.play(query, exclude=exclude) if exclude else self.youtube.play(query))

	def _music_outcome(self, result: dict) -> dict:
		if result.get("ok"):
			self.context.last_music["title"] = result.get("title", "")
			return {"ok": True, "say": f"Playing {result.get('title')}.", "title": result.get("title"), "verified": "the video is playing"}
		if result.get("reason") == "no_match":
			return {"ok": False, "say": f"{result.get('detail')} Want me to try different words?"}
		return {"ok": False, "say": result.get("detail") or "It didn't start playing."}

	async def next_song(self, alternative: bool = False) -> dict:
		last = self.context.last_music
		if last.get("app") == "spotify" and last.get("query"):
			if not alternative:
				return await self.spotify.skip()
			async with self.busy("Finding another one"):
				result = await self.spotify.play(last["query"], frozenset(last.get("labels", [])))
			if result.get("label"):
				last.setdefault("labels", []).append(result["label"])
			if result.get("ok"):
				last["title"] = result.get("title", "")
			return result
		if alternative and last.get("query"):
			skip = {last.get("choice", {}).get("url"), *last.get("skipped", [])} - {None}
			async with self.busy("Finding another one"):
				result = await self._play(last["query"], skip)
			if result.get("choice"):
				last.setdefault("skipped", []).append(last.get("choice", {}).get("url"))
				last["choice"] = result["choice"]
			return self._music_outcome(result)
		try:
			outcome = await self.youtube.control("next")
		except BrowserUnavailable:
			outcome = {"ok": False}
		if outcome.get("ok"):
			return {"ok": True, "say": f"Next up: {outcome.get('title')}.", "title": outcome.get("title")}
		return await self.media_control("next")

	async def media_control(self, action: str) -> dict:
		# Yuna's own YouTube tab first (verified from the video element), then any app's Windows media session.
		try:
			outcome = await self.youtube.control(action)
		except BrowserUnavailable:
			outcome = {"ok": False, "reason": "no_browser"}
		if outcome.get("ok"):
			if action == "pause":
				return {"ok": outcome.get("paused") is True, "say": "Paused." if outcome.get("paused") else "It didn't pause.", "title": outcome.get("title")}
			if action in ("resume", "play"):
				return {"ok": outcome.get("paused") is False, "say": "Playing again." if outcome.get("paused") is False else "It didn't start again."}
			return {"ok": True, "say": f"Now playing {outcome.get('title')}.", "title": outcome.get("title")}
		windows_action = {"resume": "play"}.get(action, action)
		result = await self.desktop.call("media.control", action=windows_action)
		after = result.get("after") or {}
		status = after.get("status", "")
		if action == "pause":
			ok = status == "paused"
		elif action in ("resume", "play"):
			ok = status == "playing"
		else:
			ok = bool(result.get("accepted"))
		if not ok and not after:
			return {"ok": False, "say": "Nothing seems to be playing."}
		label = f"{after.get('title')}" if after.get("title") else ""
		words = {"pause": "Paused", "resume": "Playing", "play": "Playing", "next": "Skipped", "previous": "Went back"}[action]
		return {"ok": ok, "say": f"{words}{' ' + label if label and action != 'pause' else ''}." if ok else f"I sent {action}, but the app still reports {status or 'no change'}.", "app": after.get("app")}

	# ---- volume

	async def set_volume(self, level: float | None = None, change: str | None = None, amount: float | None = None) -> dict:
		if change in ("mute", "unmute"):
			result = await self.desktop.call("volume.mute", mute=change == "mute")
			after = result["after"]
			return {"ok": after["muted"] == (change == "mute"), "say": "Muted." if after["muted"] else f"Unmuted, volume {after['level']} percent.", "level": after["level"]}
		if level is not None:
			result = await self.desktop.call("volume.set", level=max(0, min(100, float(level))))
		elif change:
			delta = {"up": 10, "down": -10, "up_a_lot": 25, "down_a_lot": -25}.get(change, 0)
			if amount and change in ("up", "down"):
				delta = max(1, min(100, int(amount))) * (1 if change == "up" else -1)
			result = await self.desktop.call("volume.step", delta=delta)
		else:
			current = await self.desktop.call("volume.get")
			return {"ok": True, "say": f"Volume is at {current['level']} percent.", "level": current["level"]}
		after = result["after"]
		return {"ok": True, "say": f"Volume {after['level']} percent.", "level": after["level"], "before": result["before"]["level"]}

	# ---- files and folders

	async def open_folder(self, folder: str) -> dict:
		result = await self.desktop.call("open.known_folder", folder=folder)
		return {"ok": True, "say": f"Opened {folder.capitalize()}.", "path": result.get("opened")}

	async def find_files(self, query: str = "", kind: str = "", folders: bool = False) -> dict:
		extensions = FILE_KINDS.get(kind, []) if kind else []
		async with self.busy("Searching your files"):
			result = await self.desktop.call("files.find", timeout=15, query=query, extensions=extensions, limit=6, folders=bool(folders))
		files = result.get("files", [])
		self.context.last_files = files
		self.context.last_list = "files"
		if not files:
			return {"ok": True, "say": f"I didn't find any {kind or 'file'}{' matching ' + query if query else ''} in your folders.", "files": []}
		first = files[0]
		when = first.get("modified", "")[:10]
		more = f" I found {len(files)} in all." if len(files) > 1 else ""
		return {"ok": True, "say": f"The newest is {first['name']}, from {when}.{more} Say open it to open it.", "files": [{"name": f["name"], "modified": f.get("modified", "")[:10]} for f in files]}

	async def open_found(self, number: float = 1, with_app: str = "") -> dict:
		files = self.context.last_files
		index = int(number) - 1
		if not files or not 0 <= index < len(files):
			return {"ok": False, "say": "I don't have a file list to open from. Ask me to find it first."}
		item = files[index]
		if with_app == "vscode":
			path = item["path"].replace("\\", "/")
			await self.desktop.call("open.uri", uri=f"vscode://file/{path}")
			return {"ok": True, "say": f"Opened {item['name']} in VS Code."}
		result = await self.desktop.call("open.path", path=item["path"])
		return {"ok": True, "say": f"Opened {item['name']}.", "kind": result.get("kind")}

	async def open_website(self, site: str, browser: str = "", background: bool = False) -> dict:
		"""The owner's own browser and profile, unless they chose the Yuna browser (windows.py)."""
		url = site_url(site) or f"https://www.google.com/search?q={quote_plus(site.strip())}"
		named = intents.clean(browser).removesuffix(" browser")
		return await self.browse.browse(url, which="" if named in ("yuna", "default", "my", "own") else named, background=bool(background), yuna=named == "yuna")

	async def search_youtube(self, query: str) -> dict:
		opened = await self.browse.browse(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
		if not opened.get("ok"):
			return opened
		return await self.web.list_content()

	async def open_item(self, number: float = 0) -> dict:
		if self.context.last_list == "files" and self.context.last_files and not self.web.choices:
			return await self.open_found(int(number) or 1)
		return await self.web.open_item(number)

	# ---- text

	async def type_text(self, text: str) -> dict:
		hwnd = self.context.foreground.get("hwnd", 0)
		if self.context.foreground.get("password"):
			return {"ok": False, "say": "That's a password field, so I won't type there."}
		result = await self.desktop.call("text.type", timeout=30, text=text, hwnd=hwnd)
		window = result.get("window", {})
		if result.get("verified") is False:
			return {"ok": False, "say": f"I typed it, but {short_title(window)} doesn't show it. Click where it should go, then ask me again."}
		return {"ok": True, "say": f"Typed it into {short_title(window)}. I haven't sent anything.", "typed_chars": result.get("typed")}

	async def read_selection(self) -> dict:
		result = await self.desktop.call("text.selection", hwnd=self.context.foreground.get("hwnd", 0))
		text = result.get("text", "")
		return {"ok": bool(text), "text": text[:SELECTION_LIMIT], "truncated": len(text) > SELECTION_LIMIT, "say": "" if text else "Nothing is selected."}

	async def rewrite_selection(self, instruction: str) -> dict:
		if self.context.foreground.get("password"):
			return {"ok": False, "say": "That's a password field, so I won't touch it."}
		selection = await self.read_selection()
		if not selection.get("ok"):
			return {"ok": False, "say": "Select the text first, then ask me again."}
		if selection.get("truncated"):
			# Typing replaces the whole selection, so rewriting only the part that was read would delete the rest.
			return {"ok": False, "say": f"That's more than {SELECTION_LIMIT:,} characters, too much to rewrite in one go. Select a shorter part, and your text stays as it is."}
		if not (self.brain and self.brain.available):
			return {"ok": False, "say": getattr(self.brain, "unavailable_reason", "") or "Rewriting needs a local model."}
		async with self.busy("Rewriting"):
			rewritten = await self.brain.rewrite(selection["text"], instruction)
		if not rewritten:
			return {"ok": False, "say": "I couldn't rewrite that just now. Your text is unchanged."}
		result = await self.desktop.call("text.type", timeout=30, text=rewritten, hwnd=self.context.foreground.get("hwnd", 0))
		if result.get("verified") is False:
			return {"ok": False, "say": f"I tried to replace it, but {short_title(result.get('window', {}))} doesn't show the new text. Check it, and press Ctrl+Z if it needs undoing."}
		return {"ok": True, "say": "Rewritten. Press Ctrl+Z if you want the original back.", "chars": len(rewritten)}

	# ---- knowledge

	async def get_time(self, what: str = "") -> dict:
		"""The clock on this computer, in the owner's time zone. No network, so it works offline."""
		now = self.clock()
		hour = now.hour % 12 or 12
		clock = f"{hour}:{now.minute:02d} {'AM' if now.hour < 12 else 'PM'}"
		day = now.strftime("%A")
		date = f"{day}, {now.strftime('%B')} {now.day}"
		say = {"time": f"It's {clock}.", "date": f"Today is {date}.", "day": f"It's {day}."}.get(what, f"It's {clock} on {date}.")
		return {"ok": True, "say": say, "time": clock, "date": date}

	async def get_weather(self, place: str = "Kathmandu") -> dict:
		async with self.busy("Checking the weather"):
			w = await self.nexus.weather(place or "Kathmandu")
		if not w.get("ok"):
			return {"ok": False, "say": w.get("detail")}
		return {**w, "say": f"In {w['place']} it's {round(w['temperature_c'])} degrees and {w['conditions']}, today between {round(w['today_min_c'])} and {round(w['today_max_c'])}."}

	async def convert_currency(self, amount: float, from_currency: str, to_currency: str) -> dict:
		c = await self.nexus.convert(float(amount), from_currency, to_currency)
		if not c.get("ok"):
			return {"ok": False, "say": c.get("detail")}
		return {**c, "say": f"{c['amount']:g} {c['from']} is about {c['result']:,} {c['to']}, at the {c['rate_date']} rate."}

	async def look_up(self, topic: str) -> dict:
		result = await self.nexus.encyclopedia(topic)
		if not result.get("ok"):
			return {"ok": False, "say": result.get("detail")}
		first = re.split(r"(?<=[.!?])\s", result["summary"])[:2]
		return {**result, "say": " ".join(first)}

	# ---- memory and UI

	async def remember(self, key: str, value: str) -> dict:
		self.store.set_preference(key, value)
		return {"ok": True, "say": "I'll remember that. You can see or delete it in Settings, Memory."}

	async def forget(self, key: str) -> dict:
		self.store.delete_preference(key)
		return {"ok": True, "say": "Forgotten."}

	async def hide_yuna(self) -> dict:
		await self.desktop.call("ui.hide")
		return {"ok": True, "say": ""}


BROWSERISH = re.compile(r"^(?:browser|the browser|chrome|google chrome|edge|microsoft edge|youtube|youtube\.com|https?://(?:www\.)?youtube\.com/?)$", re.I)


def redundant_browser_steps_removed(steps: list[dict]) -> list[dict]:
	"""'Open the browser and play Pearls in it' is one intent: play_music opens the Yuna browser itself. Opening YouTube
	or a browser as an extra step would put a second copy in the user's own browser."""
	if not any(step.get("tool") in ("play_music", "next_song") for step in steps):
		return steps
	kept = []
	for step in steps:
		try:
			args = json.loads(step.get("args_json") or "{}")
		except json.JSONDecodeError:
			args = {}
		target = str(args.get("site") or args.get("name") or "").strip()
		if step.get("tool") in ("open_website", "open_app") and BROWSERISH.match(target):
			continue
		kept.append(step)
	return kept


def short_title(window: dict) -> str:
	title = (window.get("title") or "").split(" - ")[-1].strip() or window.get("process") or "that window"
	return title[:40]


# ---------------------------------------------------------------------------------------------- local fast path

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
ROMAN_NEPALI = re.compile(r"\b(garnu|gara|garnus|khola|kholdeu|bajau|bajaideu|ghatau|badhau|kati|cha|chha|hola|ma|lai|ani|ra|hoina|arko|tyo|yo|malai|mero)\b", re.I)


# Scripts a Nepali/English speaker never dictates: a transcript in one of these is a recognition error.
OTHER_SCRIPT = re.compile(r"[ঀ-෿Ѐ-ӿ؀-ۿ]")  # Bengali..Sinhala, Cyrillic, Arabic


def needs_second_opinion(text: str, editable: bool) -> bool:
	"""Whether a push-to-talk transcript should be re-read by the general model: wrong script, or a short Nepali command
	the local router can't place (a misheard loanword). Dictation into a text field keeps the exact first transcript."""
	if OTHER_SCRIPT.search(text):
		return True
	return not editable and bool(DEVANAGARI.search(text)) and route_locally(text) is None and len(text.split()) <= 10


def detect_language(text: str) -> str:
	devanagari = bool(DEVANAGARI.search(text))
	latin = bool(re.search(r"[A-Za-z]{3,}", text))
	if devanagari and latin:
		return "mixed"
	if devanagari or ROMAN_NEPALI.search(text):
		return "ne"
	return "en"


NUMBER = r"(?P<n>\d{1,3})\s*(%|percent|प्रतिशत)?"
ORDINAL_WORDS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}

def _step(word: str, n: str | None = None, size: str | None = None) -> tuple[str, dict]:
	"""'lower the volume a bit' / 'volume up by 10' / 'a lot louder': which way, and how far when it was said."""
	way = "up" if word in ("raise", "increase", "boost", "turn up", "bring up", "crank up", "up", "louder") else "down"
	if n and int(n) > 0:
		return "set_volume", {"change": way, "amount": int(n)}
	return "set_volume", {"change": way + ("_a_lot" if size in ("lot", "much") else "")}


VOLUME_LEVELS = {"max": 100, "maximum": 100, "full": 100, "half": 50}
VOLUME_WORD = r"(?:volume|sound|audio)"

PATTERNS: list[tuple[re.Pattern, Callable[[re.Match], tuple[str, dict]]]] = [
	# volume: the exact phrasings first, so a bare number, 'max' or 'by 10' is never read as a plain up or down
	(re.compile(rf"^(?:the )?{VOLUME_WORD}(?: level)? (?:at |of )?(?P<n>\d{{1,3}})\s*(?:%|percent)?$|^(?P<n2>\d{{1,3}})\s*(?:%|percent) {VOLUME_WORD}$"), lambda m: ("set_volume", {"level": min(100, int(m.group("n") or m.group("n2")))})),
	(re.compile(rf"^(?P<w>max(?:imum)?|full|half) {VOLUME_WORD}$|^(?:turn |put |set |crank )?(?:the )?(?:{VOLUME_WORD}|it)(?: up)? (?:to |at )?(?:all the way |the )?(?P<w2>max(?:imum)?|full|half)(?: up)?$"), lambda m: ("set_volume", {"level": VOLUME_LEVELS[m.group("w") or m.group("w2")]})),
	(re.compile(rf"^(?:turn|switch)(?: the)? {VOLUME_WORD} (?P<s>off|on)$|^(?:turn|switch) (?P<s2>off|on)(?: the)? {VOLUME_WORD}$|^{VOLUME_WORD} (?P<s3>off|on)$"), lambda m: ("set_volume", {"change": "mute" if (m.group("s") or m.group("s2") or m.group("s3")) == "off" else "unmute"})),
	(re.compile(rf"^(?P<v>lower|reduce|decrease|drop|turn down|bring down|raise|increase|boost|turn up|bring up|crank up)(?: the)? {VOLUME_WORD}(?: (?:by )?(?P<n>\d{{1,2}})\s*(?:%|percent)?| a (?P<s>bit|little|lot))?$"), lambda m: _step(m.group("v"), m.group("n"), m.group("s"))),
	(re.compile(rf"^(?:the )?{VOLUME_WORD} (?P<v>up|down)(?: (?:by )?(?P<n>\d{{1,2}})\s*(?:%|percent)?| a (?P<s>bit|little|lot))?$"), lambda m: _step(m.group("v"), m.group("n"), m.group("s"))),
	(re.compile(r"^(?:a (?:bit|little) |slightly )?(?P<v>quieter|softer|louder)$|^(?P<s>much|a lot|way) (?P<v2>quieter|softer|louder)$"), lambda m: _step("louder" if "louder" in (m.group("v") or m.group("v2")) else "down", None, "much" if m.group("s") else None)),
	(re.compile(r"^(?:it'?s |that'?s |this is )?(?:too|so|really) (?:loud|noisy)$"), lambda m: ("set_volume", {"change": "down"})),
	(re.compile(r"^(?:it'?s |that'?s |this is )?too (?:quiet|soft|low)$|^i can'?t hear (?:you|it|that|anything)$|^(?:can you )?speak up$"), lambda m: ("set_volume", {"change": "up"})),
	(re.compile(rf"^what(?:'?s| is)(?: the)?(?: current)? {VOLUME_WORD}(?: level)?$|^how loud is it$|^{VOLUME_WORD}(?: level)?$"), lambda m: ("set_volume", {})),
	(re.compile(r"\b(volume|sound|आवाज|भोल्युम)\b.*\bto\s+" + NUMBER), lambda m: ("set_volume", {"level": int(m.group("n"))})),
	(re.compile(r"\b(set|make|put)\b.*\b(volume|sound)\b.*?" + NUMBER), lambda m: ("set_volume", {"level": int(m.group("n"))})),
	(re.compile(r"(volume|sound|आवाज|भोल्युम).*?" + NUMBER + r".*(मा|गर|बनाऊ)"), lambda m: ("set_volume", {"level": int(m.group("n"))})),
	(re.compile(r"\b(unmute)\b|अनम्युट"), lambda m: ("set_volume", {"change": "unmute"})),
	(re.compile(r"^(mute|मुट|म्युट)\b|\bmute (the )?(sound|volume|audio)\b|(आवाज|volume).*(बन्द|म्युट) ?गर"), lambda m: ("set_volume", {"change": "mute"})),
	(re.compile(r"(volume|sound|आवाज|भोल्युम|it).*(down|lower|quieter|decrease|reduce|घटाऊ|घटाउ|घटा|कम ?गर|कम|ghatau|ghataideu|kam gara|kam kara|kam garideu)|(turn|bring) (it |the volume |the sound )?down|(घटाऊ|कम गर).*(volume|आवाज)"), lambda m: ("set_volume", {"change": "down_a_lot" if re.search(r"a lot|धेरै|much", m.string) else "down"})),
	(re.compile(r"(volume|sound|आवाज|भोल्युम|it).*(up|louder|higher|increase|raise|बढाऊ|बढाउ|बढा|ठूलो ?गर|badhau|badhaideu|thulo gara)|(turn|crank) (it |the volume |the sound )?up|(बढाऊ|ठूलो गर).*(volume|आवाज)"), lambda m: ("set_volume", {"change": "up_a_lot" if re.search(r"a lot|धेरै|much", m.string) else "up"})),
	# media
	(re.compile(r"^(that'?s not it|not that( one)?|wrong song|another one|play (a )?different (one|song))\b|(त्यो|tyo) (होइन|हैन|hoina|haina).*(अर्को|अर्कै|arko|arkai)"), lambda m: ("_alternative_song", {})),
	(re.compile(r"^(next|skip)( this| it| that)?( song| track| one| video)?$|^(play )?(the )?next (song|track|video)\b|(अर्को|arko) (गीत|गाना|song|gana|geet)|skip गर"), lambda m: ("media_control", {"action": "next"})),
	(re.compile(r"^previous( song| track)?$|^go back (a )?(song|track)$|^(play )?(the )?previous (song|track)\b|अघिल्लो (गीत|गाना)"), lambda m: ("media_control", {"action": "previous"})),
	(re.compile(r"^(pause|stop)( the| this)? (music|song|video|playback)\b|^pause( it)?$|(गीत|गाना|music|song|भिडियो).*(रोक|pause|पज|बन्द)"), lambda m: ("media_control", {"action": "pause"})),
	(re.compile(r"^(resume|unpause|continue)( the)? (music|song|video|playback)\b|^(play|resume) (it )?again$|^resume$|(गीत|गाना|music).*(फेरि|चलाऊ|resume)"), lambda m: ("media_control", {"action": "resume"})),
	(re.compile(r"^play (?P<q>(?!it\b|again\b|the next\b|next\b|previous\b).+?)(?: on youtube| in youtube)?$"), lambda m: ("play_music", {"query": m.group("q")})),
	(re.compile(r"^(?P<q>.+?)\s+(बजाऊ|बजाउ|बजाइदेऊ|बजाइदिनु|bajau|bajaideu|play गर)"), lambda m: ("play_music", {"query": m.group("q")})),
	# the Yuna browser and reading
	(re.compile(r"^(read|read out|read aloud)( me)? (this|the) (article|page|story|post|blog)( to me| aloud| out loud)?$|^read (this|it) (to me|aloud|out loud)$"), lambda m: ("read_page", {})),
	(re.compile(r"^read (me )?(the )?wikipedia (page|article|entry) (on|about|for) (?P<t>.+)$|^read (me )?(?P<t2>.+?) (on|from) wikipedia$"), lambda m: ("read_wikipedia", {"topic": m.group("t") or m.group("t2")})),
	(re.compile(r"^(what does wikipedia say about|wikipedia summary (of|for)|summari[sz]e the wikipedia (page|article) (on|about|for)) (?P<t>.+)$"), lambda m: ("read_wikipedia", {"topic": m.group("t"), "summary": True})),
	(re.compile(r"^(summari[sz]e|give me a summary of) (this|the) (page|article)$|^what('s| is) this (page|article) about$"), lambda m: ("summarize_page", {})),
	(re.compile(r"^(continue|keep|resume) reading\b|^read on$|^continue (my|the) book$"), lambda m: ("reading_control", {"action": "resume"})),
	(re.compile(r"^(read|open and read|start reading) (me )?(my |the )?(book|document|pdf|epub|file|novel|text file|word document|spreadsheet|presentation|slides) (called |named |titled )?(?P<q>.+)$"), lambda m: ("read_book", {"query": m.group("q")})),
	(re.compile(r"^(close|shut) (this|that|the current|the) tab$"), lambda m: ("close_tab", {"which": "this"})),
	(re.compile(r"^close the (?P<w>.+?) tab$"), lambda m: ("close_tab", {"which": m.group("w")})),
	(re.compile(r"^scroll (?P<d>down|up)( a bit| more)?$|^(scroll|go|jump) to the (?P<d2>top|bottom)( of the page)?$"), lambda m: ("scroll_page", {"direction": m.group("d") or m.group("d2")})),
	(re.compile(r"^(find|search for|look for) (?P<t>.+?) (on|in) (this|the) page$|^search (this|the) page for (?P<t2>.+)$"), lambda m: ("find_on_page", {"text": m.group("t") or m.group("t2")})),
	(re.compile(r"^(switch|go) to tab (?P<n>\d+)$|^(switch|go) to the (?P<w>.+?) tab$"), lambda m: ("switch_tab", {"which": m.group("n") or m.group("w")})),
	(re.compile(r"^(what|which) tabs (are|do i have) open$|^list (the |my )?tabs$"), lambda m: ("list_tabs", {})),
	(re.compile(r"^what('s| is) on (this|the) page$|^what can i do (here|on this page)$"), lambda m: ("describe_page", {})),
	(re.compile(r"^open (?P<s>wikipedia|daraz|x|twitter|linkedin|gmail)( in the yuna browser)?$"), lambda m: ("browse", {"site": m.group("s")})),
	# shopping on Daraz (the cart only after a yes; never checkout or payment)
	(re.compile(r"^(never ?mind|forget it|cancel)\b.*\b(shop|shopping|buy|buying)\b|^(stop|cancel|quit) (the )?shopping\b|^i don'?t want to (shop|buy)"), lambda m: ("stop_shopping", {})),
	(re.compile(r"^search daraz for (?P<q>.+)$"), lambda m: ("shop", {"query": m.group("q")})),
	(re.compile(r"^(?:find|search|look|shop|get|buy)(?: me)?(?: for)? (?P<q>.+?) (?:on|from|in) daraz(?P<tail>.*)$"), lambda m: ("shop", {"query": (m.group("q") + m.group("tail")).strip()})),
	# reminders
	(re.compile(r"^(what are|list|show|read|tell me) (me )?(my |all )?(my )?reminders\b|^what reminders do i have|^do i have any reminders"), lambda m: ("list_reminders", {})),
	(re.compile(r"^(delete|remove|cancel|clear) (all )?(of )?(my |the )?reminders?(?: (?:about|for|to) (?P<w>.+))?$"), lambda m: ("delete_reminder", {"which": m.group("w") or ("all" if re.search(r"reminders\b", m.string) else "")})),
	(re.compile(r"^(delete|remove|cancel) (my |the )(?P<w>.+?) reminder$"), lambda m: ("delete_reminder", {"which": m.group("w")})),
	(re.compile(r"\bremind me\b|^(set|create|add) (a |me a )?reminder\b"), lambda m: ("set_reminder", {"request": m.string})),
	# files, clipboard and windows (each change needs a yes; recycling is never permanent)
	(re.compile(r"^(?:move|put) (?:it|this|that|that file|this file|the (?P<n>first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th) one) (?:in)?to (?:the )?recycle bin$|^(?:delete|recycle|trash|bin) (?:it|this|that|that file|this file|the file|the (?P<n2>first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th) one)$"), lambda m: ("recycle_file", {"number": ORDINAL_WORDS.get(m.group("n") or m.group("n2") or "first", 1)})),
	(re.compile(r"^(?:move|put) (?:it|this|that|that file|this file|the file|the (?P<n>first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th) one) (?:in)?to (?:my |the )?(?P<f>desktop|documents|downloads|pictures|music|videos)(?: folder)?$"), lambda m: ("move_file", {"number": ORDINAL_WORDS.get(m.group("n") or "first", 1), "to_folder": m.group("f")})),
	(re.compile(r"^(?:create|make)(?: me)? (?:a )?(?:new )?folder (?:called|named) (?P<name>.+?) (?:on|in) (?:my |the )?(?P<f>desktop|documents|downloads|pictures|music|videos)(?: folder)?$"), lambda m: ("create_folder", {"name": m.group("name"), "in_folder": m.group("f")})),
	(re.compile(r"^(?:read|show|tell me)(?: me)? (?:what'?s on )?(?:my |the )?clipboard$|^what'?s (?:on|in) (?:my |the )?clipboard$"), lambda m: ("read_clipboard", {})),
	(re.compile(r"^(?P<s>minimi[sz]e|maximi[sz]e|restore) (?:it|this|that|this one|that one|this window|the window|that window)$"), lambda m: ("window_state", {"state": {"minimise": "minimize", "maximise": "maximize"}.get(m.group("s"), m.group("s"))})),
	# finding files by voice (read-only; opening one is a second, spoken step)
	(re.compile(rf"^(?:find|locate|look for|where(?:'?s| is| are))(?: me)? (?P<p>(?:[\w'.-]+ )*?{FILE_NOUNS})$"), lambda m: _file_route(m.group("p"))),
	(re.compile(rf"^(?:find|locate|look for|where(?:'?s| is| are))(?: me)? (?:my|our) (?P<p>.+)$"), lambda m: _file_route(m.group("p"))),
	(re.compile(rf"^(?:find|locate|look for|search for)(?: me)? (?:(?:my|the|a|an|some|all) )*(?P<n>{FILE_NOUNS})\s+(?:about|named|called|titled|with|for|on|containing)\s+(?!(?:this|the) (?:page|screen|site|website)\b)(?P<q>.+)$"), lambda m: ("find_files", file_request(m.group("n")) | ({"query": re.sub(r"^(?:the|a|an) ", "", m.group("q"))})) ),
	# writing into apps (drafts only; nothing is sent or posted)
	(re.compile(r"^(?:open )?(?:the )?(?P<proj>[\w .-]+?) (?:project|folder)? ?in (?:vs ?code|visual studio code) and (?:ask|tell) claude(?: code)? (?:to )?(?P<p>.+)$"), lambda m: ("ask_claude_code", {"prompt": m.group("p"), "project": m.group("proj").strip()})),
	(re.compile(r"^(?:open (?:vs ?code|visual studio code) and )?(?:ask|tell) claude(?: code)?(?: in (?:vs ?code|visual studio code))? (?:to )?(?P<p>.+)$"), lambda m: ("ask_claude_code", {"prompt": m.group("p")})),
	(re.compile(r"^(write|draft|compose|make)( me)? (a |an )?(tweet|post (on|for) (x|twitter)|x post)\b"), lambda m: ("write_post", {"platform": "x", "request": m.string})),
	(re.compile(r"^(write|draft|compose|make)( me)? (a |an )?(linkedin post|post (on|for) linkedin)\b"), lambda m: ("write_post", {"platform": "linkedin", "request": m.string})),
	(re.compile(r"^(write|draft|compose|prepare|send)( me)? (an? )?(e-?mail|mail)\b|^e-?mail \S+@\S+"), lambda m: ("write_email", {"request": m.string, **({"via": "mail_app"} if re.search(r"\b(outlook|mail app|default mail)\b", m.string) else {})})),
	# windows and apps ("close" on its own hides Yuna; a tab, the camera and a file have their own lines above)
	(re.compile(r"^(?:close|quit|exit|shut) (?P<w>.+)$"), lambda m: routes.close_target(m.group("w"))),
	(re.compile(r"^(?:यो|त्यो|yo|tyo)(?: window| app)? ?(?:बन्द गर|बन्द गरिदेऊ|banda gara|banda gardeu)$"), lambda m: ("close_window", {"target": "this"})),
	(re.compile(r"^(?P<w>[\w .+'-]{2,30}) (?:बन्द गर|बन्द गरिदेऊ|banda gara|banda gardeu)$"), lambda m: ("close_window", {"target": m.group("w")})),
	(re.compile(r"\b(switch|go) (back )?to (the )?(previous|last) (app|application|window|one)\b|अघिल्लो (app|window|एप)"), lambda m: ("switch_window", {"target": "previous"})),
	(re.compile(r"^(?:alt[ -]?tab|switch (?:windows|apps?|applications?)|(?:go to |switch to )?(?:the )?next (?:window|app|application))$"), lambda m: ("switch_window", {"target": "previous"})),
	(re.compile(r"^(?:switch to|jump to|bring up|bring|focus|show me)(?: the)? (?P<t>[\w .+'-]{2,30}?)(?: window| app| application)?(?: to the front| forward)?$"), lambda m: _window_route(m.group("t"))),
	(re.compile(r"^(take|grab) a screenshot\b|^screenshot\b|screenshot (लेऊ|लिनु|खिच)"), lambda m: ("take_screenshot", {})),
	(re.compile(r"^(hide|dismiss)( yourself| yuna)?$|^go away$|^(yuna )?(लुक|लुकाऊ)"), lambda m: ("hide_yuna", {})),
	(re.compile(r"^open (my |the )?(?P<f>downloads?|documents|desktop|pictures|photos|videos|music folder|home folder)( folder)?$|(?P<f2>downloads?|डाउनलोड) (folder )?(खोल|kholdeu|khola)"), lambda m: ("open_folder", {"folder": KNOWN_FOLDERS.get((m.group("f") or m.group("f2") or "downloads").lower(), "downloads")})),
	(re.compile(r"^(open|launch|start) (?P<app>[\w .+'-]{2,40})$"), lambda m: ("open_app", {"name": m.group("app")})),
	(re.compile(r"^(?P<app>[\w .+'-]{2,30}|[ऀ-ॿ ]{2,30})\s+(खोल|खोलिदेऊ|खोल्नुहोस्|khol|khola|kholdeu|kholnus|open गर)$"), lambda m: ("open_app", {"name": m.group("app")})),
	# the clock (answered from this computer, no network)
	(re.compile(r"^what(?:'?s| is)(?: the)?(?: current)? time(?: (?:now|right now))?$|^what time is it(?: (?:now|right now))?$|^(?:tell me |do you have )?the time(?: please)?$|^(?:tell me )?the current time$|(?:अहिले|ahile) (?:कति|kati) (?:बज्यो|bajyo)|^(?:कति|kati) (?:बज्यो|bajyo)$"), lambda m: ("get_time", {"what": "time"})),
	(re.compile(r"^what(?:'?s| is)(?: the)?(?: today'?s)? date(?: today)?$|^what(?:'?s| is) today'?s date$|^(?:tell me )?(?:today'?s|the) date$"), lambda m: ("get_time", {"what": "date"})),
	(re.compile(r"^what day is (?:it|today)(?: today)?$|^which day is (?:it|today)$|^what(?:'?s| is) today$|^what day of the week is it$|आज कुन दिन"), lambda m: ("get_time", {"what": "day"})),
	# knowledge
	(re.compile(r"\bweather\b.*\b(in|at|for) (?P<p>[\w .'-]+?)(\?|$| today| now)|(?P<p2>[\wऀ-ॿ]+)\s*(को|ko) (weather|मौसम)"), lambda m: ("get_weather", {"place": (m.group("p") or m.group("p2") or "Kathmandu").strip()})),
	(re.compile(r"^(what'?s|how'?s|what is) the weather( like)?( today| now)?\??$|^(आज(को)? )?(weather|मौसम) (कस्तो|kasto)"), lambda m: ("get_weather", {"place": "Kathmandu"})),
]


# "switch to dark mode" is a setting, not a window; Yuna would only say there is no such window.
NOT_WINDOWS = re.compile(r"\b(mode|theme|account|user|profile|language|channel|playlist|tab|tabs|page|slide|line|next|previous|last|back|full ?screen|me|it|this|that|them)\b|^\d+$")


def _window_route(target: str) -> tuple[str, dict] | None:
	return None if NOT_WINDOWS.search(target) else ("switch_window", {"target": target})


def _file_route(phrase: str) -> tuple[str, dict] | None:
	if NOT_FILES.search(phrase):
		return None
	return "find_files", file_request(phrase)


COMPOUND = re.compile(r"\b(and then|then)\b| अनि | ani | kholera |खोलेर|kholera|र (?=\S+ (बजाऊ|खोल|गर))", re.I)


# Commands that carry the user's own words (to post, type or search for). Those words are never read as commands.
OWN_WORDS = ("type_text", "publish_post", "type_into", "search_youtube", "search_here")


def carries_own_words(text: str) -> bool:
	routed = route_locally(text)
	return routed is not None and routed[0] in OWN_WORDS


def route_locally(text: str) -> tuple[str, dict] | None:
	"""Instant, model-free understanding of common single commands in English, Nepali and mixed speech. Compound
	requests ("open VS Code and run the project") go to the planner, which can sequence steps."""
	original = intents.strip_wake(text).strip()
	cleaned = intents.clean(original)
	# Words to be typed or posted are one piece, however many "and then"s they contain, and are never trimmed.
	verbatim = bool(re.match(r"^(please\s+)?(post|publish|type|dictate)\b", cleaned))
	if not verbatim and COMPOUND.search(f" {cleaned} "):
		return None
	routed = _route(original, cleaned, verbatim)
	if routed and not verbatim and _drops_a_command(routed, cleaned):
		return None
	return routed


# "<command> and <another command>": one route would do half of it, or swallow the rest into an app or target name.
NEW_COMMAND = re.compile(
	r"(?:,\s*|\s+)(?:and|plus|also)\s+(?:then\s+)?(?:please\s+)?(?P<verb>open|close|play|pause|resume|stop|search|find|turn|set|mute|unmute|volume|lower|raise|increase|decrease|skip|next|launch|start|switch|minimi[sz]e|maximi[sz]e|scroll|click|press|take|read|show|save|send|write|type|remind|look)\b",
	re.I,
)
# Arguments that are the user's own words: a verb inside them belongs to the request itself ("remind me to … and send …").
FREE_TEXT_ARGS = {"prompt", "text", "request", "question", "topic", "summary", "nickname"}


def _drops_a_command(routed: tuple[str, dict], cleaned: str) -> bool:
	"""A second command follows an 'and' that this single route does not account for, so it belongs to the planner."""
	name, args = routed
	if name in OWN_WORDS or FREE_TEXT_ARGS & args.keys():
		return False
	found = list(NEW_COMMAND.finditer(cleaned))
	if name == "play_music" and args.get("app") and found and re.match(r"(?:(?:please|can you|could you|yuna|ok|okay|hey)\s+)*(open|launch|start)\b", cleaned) and found[0].group("verb").lower() == "play":
		found = found[1:]  # "open Spotify and play X" is one command: that song, in that app
	return bool(found)


def _route(original: str, cleaned: str, verbatim: bool) -> tuple[str, dict] | None:
	"""The first pattern that understands a single command, or None."""
	cleaned = re.sub(r"^(please|can you|could you|yuna|ok|okay|hey)\s+", "", cleaned)
	if not verbatim:
		cleaned = re.sub(r"\s+(please|na|न|है|hai|for me)$", "", cleaned)
	cleaned = re.sub(r"^(अलि|ali|a bit|a little)\s+", "", cleaned)
	for pattern, build in routes.PATTERNS:
		match = pattern.search(cleaned)
		built = build(match) if match else None
		if built is not None:
			name, args = built
			return name, routes.restore_case(args, original, match)
	for pattern, build in PATTERNS:
		match = pattern.search(cleaned)
		built = build(match) if match else None
		if built is not None:
			return built
	return None
