"""The agent's view of the Windows desktop.

The agent runs in Docker and can't touch Windows itself. It asks the desktop shell, which runs the request through
yuna-winhost (a typed helper; see apps/desktop/native/winhost) and answers with the outcome. Requests are events that
are never replayed, carry a single-use id, and time out; the shell checks each one against its own allowlist too.
"""

from __future__ import annotations

import asyncio
import logging
import time

from .contracts import EventType, new_id
from .events import EventBus

log = logging.getLogger("yuna.desktop")

# The only operations the agent may request. The shell enforces the same list with its own schema.
COMMANDS = {
	"apps.list",
	"apps.launch",
	"windows.list",
	"windows.focus",
	"windows.previous",
	"foreground",
	"volume.get",
	"volume.set",
	"volume.step",
	"volume.mute",
	"media.status",
	"media.control",
	"open.uri",
	"vscode.claude",
	"open.path",
	"open.known_folder",
	"files.find",
	"text.type",
	"text.selection",
	"uia.find",
	"ocr.read",  # Windows.Media.Ocr on this PC: text and positions in one window
	"keys.press",
	"screenshot",
	"zoom",  # Yuna's own glass lens, drawn by the shell; no picture reaches the agent
	"ui.hide",
	"ui.show",
	"browser.open",  # (re)open the Yuna managed browser; the shell owns launching it
	"document.read",  # the bytes of one TXT/MD/EPUB/PDF file to read aloud (shell: File access, size cap, safe paths)
	"files.info",  # does this path exist; file or folder; size; item count (nothing changes)
	"files.move",  # move/rename one file or folder (shell + helper refuse protected locations); never overwrites
	"files.create_folder",
	"files.recycle",  # to the Recycle Bin only; there is no permanent delete anywhere
	"clipboard.read",  # only after the owner said yes to that one read
	"windows.state",  # minimise / maximise / restore one window
	"files.check_upload",  # may this file be handed to a website? (shell: File access, protected places; reads nothing)
	"image.save",  # save a picture of a web page to Pictures\\Screenshots
	"screen.capture",  # one window or the screen as an image, to look at; nothing is saved
	"screen.share",  # show / update / remove the "Yuna is watching your screen" indicator
	"camera",  # the webcam window: open, capture, retake, save, close
	"windows.close",  # ask one window to close, as its X does; reports a "save changes?" question, never discards
	"ui.snapshot",  # the controls and text of one window (UI Automation), each with a short reference
	"ui.act",  # one action on one reference: click, set, check, select, focus, read; verified
	"keys.chord",  # a named shortcut from a fixed list (copy, undo, new tab, snap left…)
	"mouse",  # pointer moves and clicks; grounded ones carry the window they were aimed at (expect_hwnd/expect_rect)
	"screen.grab",  # one window as seen, with its screen rectangle, DPI and picture scale, for grounded visual actions
	"magnifier",  # Windows' own Magnifier: on/off, level, view, inverted colours
	"code.save",  # a new source file in Documents\\Yuna Code; never overwrites, never runs
	"widget",  # show or hide the today widget
	"doc.save",  # a new Word, PDF or text file in Documents\\Yuna; never overwrites
	"cursor",  # Yuna's own pointer on screen: shows where, never moves the owner's mouse or clicks
	"board",  # her drawing board window; drawings are shown as pictures
	"permission.grant",  # switch one permission on, only after the owner answered yes to being asked
	"settings.get",  # Yuna's own settings, owned by the desktop app
	"settings.set",  # change one; answers with the value it really has now
	"browsers.info",  # the owner's default browser and the installed ones
	"browsers.open",  # a web address in the owner's own browser and profile
	"accounts.list",  # saved sign-ins by site and account name; a password is never returned by any command
	"accounts.save",
	"accounts.forget",
	"accounts.fill",  # Windows writes the saved password into the page itself
}


# How the shell's refusals start (desktop.ts permissionRefusal) and the switch each one is about.
REFUSALS = {"Camera access is off": "allowCamera", "Screen access is off": "allowScreen", "File access is off": "allowFiles", "Windows actions are off": "allowDesktop"}


class DesktopUnavailable(RuntimeError):
	pass


class DesktopError(RuntimeError):
	pass


class DesktopBridge:
	def __init__(self, bus: EventBus) -> None:
		self.bus = bus
		self._pending: dict[str, asyncio.Future] = {}
		self.version = ""
		self.permit = None  # asks the owner "may I do this from now on?"; True only on their yes
		self.ready_at = 0.0
		self.commands: set[str] | None = None  # what the connected shell can do; None = an older shell that didn't say
		# Desktop awareness, kept current by events from Windows: open windows front to back, and the order they were used.
		self.windows: list[dict] = []
		self._recent: list[int] = []

	@property
	def available(self) -> bool:
		return bool(self.version)

	def hello(self, version: str, commands: list[str] | None = None) -> None:
		self.version = version or "unknown"
		self.ready_at = time.time()
		self.commands = set(commands) if commands else None
		if missing := sorted(COMMANDS - self.commands) if self.commands else ["(the app didn't say what it can do)"]:
			log.warning("the desktop app is older than this agent; missing: %s", ", ".join(missing))
		log.info("windows layer ready (winhost %s)", self.version)

	@property
	def outdated(self) -> bool:
		"""The desktop app was built before this agent, so some actions can't work until it is rebuilt or updated."""
		return self.available and (self.commands is None or bool(COMMANDS - self.commands))

	# ------------------------------------------------------------------ what's open

	def update_windows(self, windows: list[dict], foreground: int) -> None:
		self.windows = [w for w in windows if w.get("hwnd")]
		open_now = {w["hwnd"] for w in self.windows}
		if foreground in open_now:
			self._recent = [foreground, *(h for h in self._recent if h != foreground)]
		self._recent = [h for h in self._recent if h in open_now]

	def window(self, hwnd: int) -> dict | None:
		return next((w for w in self.windows if w["hwnd"] == hwnd), None)

	def recent_windows(self) -> list[dict]:
		"""Most recently used first. Yuna's own windows are never in it, so the first is where the owner is working."""
		by_hwnd = {w["hwnd"]: w for w in self.windows}
		used = [by_hwnd[h] for h in self._recent if h in by_hwnd]
		return used + [w for w in self.windows if w["hwnd"] not in self._recent and not w.get("minimized")]

	def current_window(self) -> dict | None:
		return next(iter(w for w in self.recent_windows() if not w.get("minimized")), None)

	# ------------------------------------------------------------------ requests

	def gone(self) -> None:
		self.version = ""
		self.windows, self._recent = [], []
		for future in self._pending.values():
			if not future.done():
				future.set_exception(DesktopUnavailable("The desktop app disconnected."))
		self._pending.clear()

	async def call(self, cmd: str, timeout: float = 12.0, **args) -> dict:
		"""One Windows operation. If a switch in Settings → Permissions is off, the owner is asked for it once; on their
		yes it is switched on and the operation tried again."""
		try:
			return await self._call(cmd, timeout, **args)
		except DesktopError as error:
			key = next((key for start, key in REFUSALS.items() if str(error).startswith(start)), None)
			if key is None or self.permit is None or not await self.permit(key):
				raise
			await self._call("permission.grant", key=key)
			return await self._call(cmd, timeout, **args)

	async def _call(self, cmd: str, timeout: float = 12.0, **args) -> dict:
		if cmd not in COMMANDS:
			raise DesktopError(f"not allowed: {cmd}")
		if not self.available:
			raise DesktopUnavailable("The Yuna desktop app isn't connected, so I can't control Windows right now.")
		if self.commands is not None and cmd not in self.commands:
			raise DesktopError("The Yuna app on this PC is an older version that can't do that. Update or rebuild Yuna, then try again.")
		request_id = new_id("dsk")
		future: asyncio.Future = asyncio.get_running_loop().create_future()
		self._pending[request_id] = future
		started = time.perf_counter()
		self.bus.emit(EventType.desktop_request, {"request_id": request_id, "cmd": cmd, "args": args}, source="assistant")
		try:
			result = await asyncio.wait_for(future, timeout)
		except asyncio.TimeoutError as error:
			raise DesktopError(f"Windows didn't answer within {timeout:.0f} s.") from error
		finally:
			self._pending.pop(request_id, None)
		log.info("desktop %s %d ms", cmd, (time.perf_counter() - started) * 1000)
		return result

	def resolve(self, request_id: str, ok: bool, result: dict | None, error: str | None) -> None:
		future = self._pending.get(request_id or "")
		if future is None or future.done():
			return  # unknown, late or duplicate: ignored
		if ok:
			future.set_result(result or {})
		else:
			future.set_exception(DesktopError(error or "That didn't work."))
