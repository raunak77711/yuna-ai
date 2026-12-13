"""Browser session manager and the single browser executor.

Owns the CDP connection to the managed Chrome the desktop shell launches on the host, tab targeting, observation and
the low-level operations. Only the controller calls the mutating methods, and only after PermissionGate.authorize().
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import socket
import time
from pathlib import Path

import httpx

from ..contracts import ObservedButton, ObservedField, PageMetrics, PageObservation, Rect
from .cdp import CDPConnection, CDPDisconnected, CDPError

log = logging.getLogger("yuna.browser")
EXTRACT_JS = (Path(__file__).parent / "extract.js").read_text(encoding="utf-8")
MAP_JS = EXTRACT_JS + "\n;" + (Path(__file__).parent / "pagemap.js").read_text(encoding="utf-8")
# Keys Yuna can press on a page: name -> (key, code, Windows virtual key code, text it types).
KEYS = {
	"enter": ("Enter", "Enter", 13, "\r"), "tab": ("Tab", "Tab", 9, ""), "shift_tab": ("Tab", "Tab", 9, ""),
	"escape": ("Escape", "Escape", 27, ""), "arrow_down": ("ArrowDown", "ArrowDown", 40, ""), "arrow_up": ("ArrowUp", "ArrowUp", 38, ""),
	"arrow_left": ("ArrowLeft", "ArrowLeft", 37, ""), "arrow_right": ("ArrowRight", "ArrowRight", 39, ""),
	"page_down": ("PageDown", "PageDown", 34, ""), "page_up": ("PageUp", "PageUp", 33, ""), "space": (" ", "Space", 32, " "),
}
AX_ROLES = {"button", "link", "textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "tab", "menuitem", "heading", "option"}


class PageHidden(CDPError):
	"""The target tab isn't showing. Nothing was sent to the page."""


class BrowserUnavailable(RuntimeError):
	pass


def _ipv4(host: str) -> str:
	# host.docker.internal also resolves to an IPv6 address that Chrome's loopback-only port does not answer on.
	# Chrome also rejects DevTools requests whose Host header is a name other than localhost, so connect by IP.
	try:
		return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
	except socket.gaierror:
		return host


class BrowserSession:
	def __init__(self, host: str, port: int) -> None:
		self.host = host
		self.port = port
		self.cdp = CDPConnection()
		self._sessions: dict[str, str] = {}  # target id -> CDP session id
		self._connect_lock = asyncio.Lock()
		self.execution_lock = asyncio.Lock()  # exactly one mutation in flight across the whole browser
		self._page_revisions: dict[str, int] = {}
		self.browser_version = ""

	# ---- connection ----

	async def ensure_connected(self) -> None:
		if self.cdp.connected:
			return
		async with self._connect_lock:
			if self.cdp.connected:
				return
			address = _ipv4(self.host)
			try:
				async with httpx.AsyncClient(timeout=2.5) as client:
					response = await client.get(f"http://{address}:{self.port}/json/version")
					info = response.json()
			except Exception as error:
				raise BrowserUnavailable(
					"The Yuna browser isn't running. Open it from the Yuna menu, then try again."
				) from error
			ws_path = info["webSocketDebuggerUrl"].split("/devtools/", 1)[1]
			self.cdp = CDPConnection()
			await self.cdp.connect(f"ws://{address}:{self.port}/devtools/{ws_path}")
			self.cdp.on_event(self._on_event)
			self._sessions.clear()
			self.browser_version = info.get("Browser", "")
			log.info("connected to %s", self.browser_version)

	def _on_event(self, method: str, params: dict, session_id: str | None) -> None:
		if method == "Target.detachedFromTarget":
			for target_id, known_session in list(self._sessions.items()):
				if known_session == params.get("sessionId"):
					self._sessions.pop(target_id, None)
		elif method == "Page.frameNavigated" and session_id and not params.get("frame", {}).get("parentId"):
			for target_id, known_session in self._sessions.items():
				if known_session == session_id:
					self._page_revisions[target_id] = self._page_revisions.get(target_id, 0) + 1

	async def status(self) -> dict:
		try:
			await self.ensure_connected()
			return {"connected": True, "browser": self.browser_version}
		except BrowserUnavailable as error:
			return {"connected": False, "detail": str(error)}

	async def _session(self, target_id: str) -> str:
		await self.ensure_connected()
		if target_id in self._sessions:
			return self._sessions[target_id]
		result = await self.cdp.send("Target.attachToTarget", {"targetId": target_id, "flatten": True})
		session_id = result["sessionId"]
		self._sessions[target_id] = session_id
		await self.cdp.send("Page.enable", session_id=session_id)
		await self.cdp.send("Runtime.enable", session_id=session_id)
		return session_id

	# ---- targeting ----

	async def page_targets(self) -> list[dict]:
		await self.ensure_connected()
		result = await self.cdp.send("Target.getTargets")
		return [
			target
			for target in result.get("targetInfos", [])
			if target.get("type") == "page" and not target.get("url", "").startswith(("devtools://", "chrome-extension://"))
		]

	async def focused_target(self) -> dict | None:
		"""The tab the user is looking at: focused if any window has focus, else a visible one."""
		targets = await self.page_targets()
		visible = None
		for target in targets:
			try:
				state = await self.evaluate(target["targetId"], "[document.visibilityState, document.hasFocus()]", timeout=1.5)
			except (CDPError, asyncio.TimeoutError):
				continue
			if state and state[1]:
				return target
			if state and state[0] == "visible" and visible is None:
				visible = target
		return visible or (targets[0] if targets else None)

	async def open_url(self, url: str) -> str:
		await self.ensure_connected()
		result = await self.cdp.send("Target.createTarget", {"url": url})
		return result["targetId"]

	# ---- reading ----

	async def evaluate(self, target_id: str, expression: str, timeout: float = 8) -> object:
		session_id = await self._session(target_id)
		result = await self.cdp.send(
			"Runtime.evaluate",
			{"expression": expression, "returnByValue": True, "awaitPromise": True},
			session_id=session_id,
			timeout=timeout,
		)
		if "exceptionDetails" in result:
			raise CDPError(result["exceptionDetails"].get("exception", {}).get("description", "page script failed")[:300])
		return result.get("result", {}).get("value")

	async def _call(self, target_id: str, call: str, timeout: float = 8) -> object:
		return await self.evaluate(target_id, f"{EXTRACT_JS}\n;{call}", timeout=timeout)

	async def observe(self, target_id: str) -> PageObservation:
		raw = await self._call(target_id, "window.__yunaExtract()")
		if not isinstance(raw, dict):
			raise CDPError("page did not return an observation")
		metrics = raw.get("metrics")
		return PageObservation(
			target_id=target_id,
			url=raw["url"],
			title=raw.get("title", ""),
			page_revision=self._page_revisions.setdefault(target_id, 1),
			heading=raw.get("heading", ""),
			step_label=raw.get("step_label", ""),
			fields=[ObservedField(**field) for field in raw.get("fields", [])],
			buttons=[ObservedButton(**button) for button in raw.get("buttons", [])],
			errors=raw.get("errors", []),
			review_text=raw.get("review_text", ""),
			receipt_text=raw.get("receipt_text", ""),
			receipt_reference=raw.get("receipt_reference", ""),
			metrics=PageMetrics(**metrics) if metrics else None,
			user_edits=raw.get("user_edits", []),
		)

	async def current_url(self, target_id: str) -> str:
		return str(await self.evaluate(target_id, "location.href", timeout=4) or "")

	async def page_map(self, target_id: str) -> dict:
		"""The semantic map of the page as it is now (pagemap.js)."""
		raw = await self.evaluate(target_id, f"{MAP_JS}\n;window.__yunaMap()", timeout=10)
		if not isinstance(raw, dict):
			raise CDPError("page did not return a map")
		return raw

	async def shows(self, target_id: str, text: str) -> bool:
		"""Whether the text is on the page outside editable boxes (so a draft still being typed doesn't count)."""
		return bool(await self.evaluate(target_id, f"{MAP_JS}\n;window.__yunaShows({json.dumps(text)})", timeout=8))

	async def feed(self, target_id: str) -> dict:
		raw = await self.evaluate(target_id, f"{MAP_JS}\n;window.__yunaFeed()", timeout=8)
		return raw if isinstance(raw, dict) else {}

	async def accessibility(self, target_id: str) -> list[dict]:
		"""Chrome's own accessibility tree (what a screen reader gets), trimmed to named controls and headings. It sees
		into shadow roots and naming rules the DOM script can miss. Elements are addressed as "ax:<backend node id>"."""
		session_id = await self._session(target_id)
		result = await self.cdp.send("Accessibility.getFullAXTree", {}, session_id=session_id, timeout=10)
		nodes = []
		for node in result.get("nodes", []):
			role = str(node.get("role", {}).get("value", ""))
			name = str(node.get("name", {}).get("value", "") or "").strip()
			backend = node.get("backendDOMNodeId")
			if node.get("ignored") or role not in AX_ROLES or not name or backend is None:
				continue
			nodes.append({"id": f"ax:{backend}", "role": role, "name": name[:120]})
			if len(nodes) >= 600:
				break
		return nodes

	async def bounds(self, target_id: str, element_id: str) -> Rect | None:
		if element_id.startswith("ax:"):
			return await self._ax_bounds(target_id, int(element_id[3:]))
		if element_id.startswith("point:"):
			x, y = (float(part) for part in element_id[6:].split(","))
			return Rect(x=x - 1, y=y - 1, width=2, height=2)
		rect = await self._call(target_id, f"window.__yunaBounds({json.dumps(element_id)})")
		return Rect(**rect) if isinstance(rect, dict) else None

	async def _ax_bounds(self, target_id: str, backend_id: int) -> Rect | None:
		session_id = await self._session(target_id)
		try:
			await self.cdp.send("DOM.scrollIntoViewIfNeeded", {"backendNodeId": backend_id}, session_id=session_id, timeout=4)
			quads = (await self.cdp.send("DOM.getContentQuads", {"backendNodeId": backend_id}, session_id=session_id, timeout=4)).get("quads") or []
		except CDPError:
			return None
		if not quads:
			return None
		xs, ys = quads[0][0::2], quads[0][1::2]
		return Rect(x=min(xs), y=min(ys), width=max(xs) - min(xs), height=max(ys) - min(ys))

	async def _object_id(self, target_id: str, element_id: str) -> str:
		session_id = await self._session(target_id)
		result = await self.cdp.send(
			"Runtime.evaluate",
			{"expression": f"{MAP_JS}\n;window.__yunaElement({json.dumps(element_id)})", "returnByValue": False},
			session_id=session_id,
		)
		object_id = result.get("result", {}).get("objectId")
		if not object_id:
			raise CDPError("that control is no longer on the page")
		return object_id

	async def find(self, target_id: str, query: str) -> dict | None:
		found = await self._call(target_id, f"window.__yunaFind({json.dumps(query)})")
		return found if isinstance(found, dict) else None

	async def metrics(self, target_id: str) -> PageMetrics | None:
		raw = await self._call(
			target_id,
			"({screen_x: screenX, screen_y: screenY, outer_width: outerWidth, outer_height: outerHeight, inner_width: innerWidth,"
			" inner_height: innerHeight, device_pixel_ratio: devicePixelRatio, last_mouse: window.__yunaLastMouse})",
			timeout=3,
		)
		return PageMetrics(**raw) if isinstance(raw, dict) else None

	async def read_value(self, target_id: str, element_id: str) -> str:
		expression = f"""(() => {{ const e = window.__yunaElement({json.dumps(element_id)}); if (!e) return null;
			if (e.tagName === 'SELECT') {{ const o = e.selectedOptions[0]; return o && o.value !== '' ? o.textContent.replace(/\\s+/g,' ').trim() : ''; }}
			if (e.type === 'checkbox' || e.type === 'radio') return e.checked ? 'checked' : '';
			return e.value; }})()"""
		value = await self._call(target_id, expression)
		if value is None:
			raise CDPError("field is no longer on the page")
		return str(value)

	# ---- mutations (callers hold execution_lock and have passed the permission gate) ----

	async def _acting(self, target_id: str, on: bool) -> None:
		await self.evaluate(target_id, f"window.__yunaActing = {'true' if on else 'false'}", timeout=3)

	async def fill_text(self, target_id: str, element_id: str, value: str) -> None:
		session_id = await self._session(target_id)
		await self._acting(target_id, True)
		try:
			await self._call(
				target_id,
				f"""(() => {{ const e = window.__yunaElement({json.dumps(element_id)}); if (!e) throw new Error('field gone');
				e.scrollIntoView({{block: 'center', behavior: 'instant'}}); e.focus();
				const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value').set; setter.call(e, '');
				e.dispatchEvent(new Event('input', {{bubbles: true}})); }})()""",
			)
			# insertText produces real input events, so framework-controlled inputs (React, Vue) see the change.
			await self.cdp.send("Input.insertText", {"text": value}, session_id=session_id)
			await self._call(
				target_id,
				f"""(() => {{ const e = window.__yunaElement({json.dumps(element_id)});
				e.dispatchEvent(new Event('change', {{bubbles: true}})); e.blur(); }})()""",
			)
		finally:
			await self._acting(target_id, False)

	async def set_value(self, target_id: str, element_id: str, value: str) -> None:
		"""For inputs that ignore typed text (date, time, range): assign through the native setter, then notify."""
		await self._acting(target_id, True)
		try:
			await self._call(
				target_id,
				f"""(() => {{ const e = window.__yunaElement({json.dumps(element_id)}); if (!e) throw new Error('field gone');
				e.scrollIntoView({{block: 'center', behavior: 'instant'}}); e.focus();
				Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value').set.call(e, {json.dumps(value)});
				e.dispatchEvent(new Event('input', {{bubbles: true}})); e.dispatchEvent(new Event('change', {{bubbles: true}})); e.blur(); }})()""",
			)
		finally:
			await self._acting(target_id, False)

	async def select_option(self, target_id: str, element_id: str, option_value: str) -> None:
		await self._acting(target_id, True)
		try:
			await self._call(
				target_id,
				f"""(() => {{ const e = window.__yunaElement({json.dumps(element_id)}); if (!e) throw new Error('field gone');
				e.scrollIntoView({{block: 'center', behavior: 'instant'}}); e.value = {json.dumps(option_value)};
				e.dispatchEvent(new Event('input', {{bubbles: true}})); e.dispatchEvent(new Event('change', {{bubbles: true}})); }})()""",
			)
		finally:
			await self._acting(target_id, False)

	async def set_checked(self, target_id: str, element_id: str, checked: bool) -> None:
		await self._acting(target_id, True)
		try:
			await self._call(
				target_id,
				f"""(() => {{ const e = window.__yunaElement({json.dumps(element_id)}); if (!e) throw new Error('field gone');
				e.scrollIntoView({{block: 'center', behavior: 'instant'}}); if (e.checked !== {json.dumps(checked)}) e.click(); }})()""",
			)
		finally:
			await self._acting(target_id, False)

	async def type_into(self, target_id: str, element_id: str, value: str, replace: bool = True) -> None:
		"""Type into any editor a person could type in (input, textarea, contenteditable), with real input events. Password
		fields are refused: credentials are typed by the user, never by Yuna."""
		session_id = await self._session(target_id)
		await self._acting(target_id, True)
		try:
			if element_id.startswith("ax:"):
				await self.cdp.send("DOM.focus", {"backendNodeId": int(element_id[3:])}, session_id=session_id)
			else:
				await self._call(
					target_id,
					f"""(() => {{ const e = window.__yunaElement({json.dumps(element_id)}); if (!e) throw new Error('field gone');
					if ((e.getAttribute('type') || '').toLowerCase() === 'password') throw new Error('password field');
					e.scrollIntoView({{block: 'center', behavior: 'instant'}}); e.focus();
					if ({json.dumps(replace)}) {{
						if (e.isContentEditable) {{ const r = document.createRange(); r.selectNodeContents(e); const s = getSelection(); s.removeAllRanges(); s.addRange(r); document.execCommand('delete'); }}
						else if ('value' in e) {{ const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value').set; set.call(e, ''); e.dispatchEvent(new Event('input', {{bubbles: true}})); }}
					}} }})()""",
				)
			await self.cdp.send("Input.insertText", {"text": value}, session_id=session_id)
		finally:
			await self._acting(target_id, False)

	async def read_text(self, target_id: str, element_id: str) -> str:
		"""What an editor currently holds, as the page shows it (never a password)."""
		value = await self._call(
			target_id,
			f"""(() => {{ const e = window.__yunaElement({json.dumps(element_id)}); if (!e) return null;
			if ((e.getAttribute('type') || '').toLowerCase() === 'password') return '';
			return e.isContentEditable ? e.innerText : ('value' in e ? e.value : e.innerText); }})()""",
		)
		if value is None:
			raise CDPError("field is no longer on the page")
		return str(value)

	async def press_key(self, target_id: str, key: str) -> None:
		name, code, virtual, text = KEYS[key]
		session_id = await self._session(target_id)
		event = {"key": name, "code": code, "windowsVirtualKeyCode": virtual, "nativeVirtualKeyCode": virtual, "modifiers": 8 if key == "shift_tab" else 0}
		await self._acting(target_id, True)
		try:
			down = {"type": "keyDown", "text": text, **event} if text else {"type": "rawKeyDown", **event}
			await self.cdp.send("Input.dispatchKeyEvent", down, session_id=session_id, timeout=5)
			await self.cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", **event}, session_id=session_id, timeout=5)
		finally:
			try:
				await self._acting(target_id, False)
			except (CDPError, asyncio.TimeoutError):
				pass  # the key navigated away

	async def scroll_element(self, target_id: str, element_id: str, screens: int) -> None:
		"""Move a scrolling container (or the page) by whole screens of that container: how feeds advance."""
		await self._call(
			target_id,
			f"""(() => {{ const e = {json.dumps(element_id)} ? window.__yunaElement({json.dumps(element_id)}) : null;
			const box = e || document.scrollingElement; box.scrollBy({{top: box.clientHeight * {int(screens)}, behavior: 'smooth'}}); }})()""",
		)

	async def set_files(self, target_id: str, element_id: str, paths: list[str]) -> None:
		"""Attach local files to a file input, as the file picker would. The paths are on the PC running the browser."""
		object_id = await self._object_id(target_id, element_id)
		session_id = await self._session(target_id)
		await self.cdp.send("DOM.setFileInputFiles", {"files": paths, "objectId": object_id}, session_id=session_id, timeout=15)

	async def navigate(self, target_id: str, url: str) -> None:
		session_id = await self._session(target_id)
		await self.cdp.send("Page.navigate", {"url": url}, session_id=session_id)

	async def go_back(self, target_id: str) -> bool:
		session_id = await self._session(target_id)
		history = await self.cdp.send("Page.getNavigationHistory", {}, session_id=session_id)
		index = history.get("currentIndex", 0)
		if index <= 0:
			return False
		await self.cdp.send("Page.navigateToHistoryEntry", {"entryId": history["entries"][index - 1]["id"]}, session_id=session_id)
		return True

	async def capture(self, target_id: str, full_page: bool = False) -> bytes:
		"""A PNG of what the tab shows, or of the whole page from top to bottom (bounded height)."""
		session_id = await self._session(target_id)
		params: dict = {"format": "png"}
		if full_page:
			metrics = await self.cdp.send("Page.getLayoutMetrics", {}, session_id=session_id)
			size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
			params.update(captureBeyondViewport=True, clip={"x": 0, "y": 0, "width": size.get("width", 1280), "height": min(size.get("height", 720), 12000), "scale": 1})
		result = await self.cdp.send("Page.captureScreenshot", params, session_id=session_id, timeout=30)
		return base64.b64decode(result.get("data", ""))

	async def is_visible(self, target_id: str) -> bool:
		"""False when the tab isn't showing: window minimised, or another tab in front. Chrome renders no frames for
		a hidden page, so a trusted mouse event sent to it never completes."""
		return await self.evaluate(target_id, "document.visibilityState", timeout=2) == "visible"

	async def click(self, target_id: str, element_id: str) -> None:
		"""A real (trusted) mouse click at the element's centre, after scrolling it into view."""
		session_id = await self._session(target_id)
		if not await self.is_visible(target_id):
			raise PageHidden("the page isn't visible, so it can't be clicked")
		rect = await self.bounds(target_id, element_id)
		if rect is None:
			raise CDPError("button is no longer on the page")
		x, y = rect.x + rect.width / 2, rect.y + rect.height / 2
		await self._acting(target_id, True)
		try:
			event = {"x": x, "y": y, "button": "left", "clickCount": 1}
			try:
				await self.cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", **event}, session_id=session_id, timeout=5)
			finally:
				# Never leave the button held down in the page, even if the press didn't confirm in time.
				await self.cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", **event}, session_id=session_id, timeout=5)
		finally:
			try:
				await self._acting(target_id, False)
			except (CDPError, asyncio.TimeoutError):
				pass  # the click navigated away; the new document starts with __yunaActing unset

	async def wait_for_change(self, target_id: str, previous_url: str, previous_heading: str, timeout: float = 10) -> PageObservation | None:
		"""After a navigation-causing click: wait until the page shows something new, bounded by timeout."""
		deadline = time.monotonic() + timeout
		while time.monotonic() < deadline:
			await asyncio.sleep(0.15)
			try:
				ready = await self.evaluate(target_id, "document.readyState", timeout=2)
				if ready != "complete":
					continue
				observation = await self.observe(target_id)
			except (CDPError, CDPDisconnected, asyncio.TimeoutError):
				continue
			if observation.url != previous_url or observation.heading != previous_heading or observation.receipt_reference:
				return observation
		return None

	async def close(self) -> None:
		await self.cdp.close()

