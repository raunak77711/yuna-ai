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
	"notify",  # a Windows notification (reminders)
	"files.check_upload",  # may this file be handed to a website? (shell: File access, protected places; reads nothing)
	"image.save",  # save a picture of a web page to Pictures\\Screenshots
	"screen.capture",  # one window or the screen as an image, to look at; nothing is saved
	"screen.share",  # show / update / remove the "Yuna is watching your screen" indicator
	"camera",  # the webcam window: open, capture, retake, save, close
}


class DesktopUnavailable(RuntimeError):
	pass


class DesktopError(RuntimeError):
	pass


class DesktopBridge:
	def __init__(self, bus: EventBus) -> None:
		self.bus = bus
		self._pending: dict[str, asyncio.Future] = {}
		self.version = ""
		self.ready_at = 0.0
		self.context: dict = {}  # foreground window when Yuna was opened: {hwnd, title, process}

	@property
	def available(self) -> bool:
		return bool(self.version)

	def hello(self, version: str) -> None:
		self.version = version or "unknown"
		self.ready_at = time.time()
		log.info("windows layer ready (winhost %s)", self.version)

	def gone(self) -> None:
		self.version = ""
		for future in self._pending.values():
			if not future.done():
				future.set_exception(DesktopUnavailable("The desktop app disconnected."))
		self._pending.clear()

	async def call(self, cmd: str, timeout: float = 12.0, **args) -> dict:
		if cmd not in COMMANDS:
			raise DesktopError(f"not allowed: {cmd}")
		if not self.available:
			raise DesktopUnavailable("The Yuna desktop app isn't connected, so I can't control Windows right now.")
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
