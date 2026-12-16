"""Yuna's own cursor, her drawing board, the Camera app with a countdown, inboxes and signing out."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re

import httpx

from .desktop import DesktopError
from .nexus import USER_AGENT
from .screen_find import ocr_match

log = logging.getLogger("yuna.extras")

INBOXES = {
	"instagram": "https://www.instagram.com/direct/inbox/", "facebook": "https://www.facebook.com/messages/", "messenger": "https://www.facebook.com/messages/",
	"linkedin": "https://www.linkedin.com/messaging/", "x": "https://x.com/messages", "twitter": "https://x.com/messages", "gmail": "https://mail.google.com/mail/",
}
SIGN_OUT = {
	"instagram": "https://www.instagram.com/accounts/logout/", "google": "https://accounts.google.com/Logout", "gmail": "https://accounts.google.com/Logout",
	"youtube": "https://accounts.google.com/Logout", "linkedin": "https://www.linkedin.com/m/logout/", "github": "https://github.com/logout", "x": "https://x.com/logout", "twitter": "https://x.com/logout",
}
SIGN_OUT_BUTTON = re.compile(r"^(?:log ?out|sign ?out)$", re.I)
SIGNED_OUT_PAGE = re.compile(r"^(?:log ?in|sign ?in)$", re.I)
SHUTTER = re.compile(r"^(?:take photo|take a photo|capture photo)\b", re.I)
PHOTO_MODE = re.compile(r"(?:switch to|change to) photo mode|^photo mode$", re.I)


def _polygon(points: list[tuple[float, float]]) -> str:
	return '<polygon points="' + " ".join(f"{x:.0f},{y:.0f}" for x, y in points) + '"/>'


def _ring(count: int, outer: float, inner: float = 0) -> list[tuple[float, float]]:
	total = count * 2 if inner else count
	return [(500 + (inner if inner and i % 2 else outer) * math.sin(2 * math.pi * i / total), 350 - (inner if inner and i % 2 else outer) * math.cos(2 * math.pi * i / total)) for i in range(total)]


SOLIDS = {"cube": ("box", [2, 2, 2]), "box": ("box", [3, 2, 2]), "sphere": ("sphere", [2, 2, 2]), "ball": ("sphere", [2, 2, 2]), "cylinder": ("cylinder", [2, 3, 2]), "cone": ("cone", [2, 3, 2]), "pyramid": ("pyramid", [2, 2, 2])}
THREE_D = re.compile(r"\b3[ -]?d\b|\bthree[ -]dimensional\b", re.I)
COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
WIKI = "https://en.wikipedia.org/w/api.php"
MAX_RESEARCH = 2

SHAPES = {
	"circle": '<circle cx="500" cy="350" r="220"/>',
	"square": '<rect x="300" y="150" width="400" height="400"/>',
	"rectangle": '<rect x="220" y="200" width="560" height="300"/>',
	"triangle": _polygon([(500, 120), (760, 560), (240, 560)]),
	"pentagon": _polygon(_ring(5, 230)),
	"hexagon": _polygon(_ring(6, 230)),
	"star": _polygon(_ring(5, 250, 105)),
	"heart": '<path d="M500 560 C200 370 260 130 400 160 C470 175 500 230 500 250 C500 230 530 175 600 160 C740 130 800 370 500 560 Z"/>',
}


def parse_scene(text: str) -> tuple[str, list[dict]] | None:
	"""The model's {title, steps:[{say, svg}]}. The drawing is only ever shown as a picture, so it can't run anything."""
	start, end = text.find("{"), text.rfind("}")
	if start < 0 or end <= start:
		return None
	try:
		scene = json.loads(text[start : end + 1])
		steps = [{"say": str(s.get("say", ""))[:500], "svg": str(s.get("svg", ""))[:20_000]} for s in scene["steps"] if isinstance(s, dict)]
	except (ValueError, KeyError, TypeError, AttributeError):
		return None
	steps = [s for s in steps if s["say"] or s["svg"]][:10]
	return (str(scene.get("title", ""))[:80], steps) if steps else None


def parse_model(text: str) -> tuple[str, str, list[dict]] | None:
	"""The model's {title, say, parts}: only known shapes with sensible numbers reach the screen."""
	start, end = text.find("{"), text.rfind("}")
	if start < 0 or end <= start:
		return None
	try:
		scene = json.loads(text[start : end + 1])
		raw = list(scene["parts"])
	except (ValueError, KeyError, TypeError):
		return None
	parts = []
	for p in raw[:60]:
		try:
			at = [max(-1000.0, min(1000.0, float(v))) for v in p["at"]]
			size = [max(0.01, min(1000.0, abs(float(v)))) for v in p["size"]]
			shape, colour = p["shape"], str(p.get("color", ""))
		except (ValueError, KeyError, TypeError, AttributeError):
			continue
		if shape in ("box", "sphere", "cylinder", "cone", "pyramid") and len(at) == len(size) == 3:
			parts.append({"shape": shape, "at": at, "size": size, "color": colour if COLOUR.match(colour) else "#d9c7a3", **({"label": str(p["label"])[:60]} if p.get("label") else {})})
	return (str(scene.get("title", ""))[:80], str(scene.get("say", ""))[:500], parts) if parts else None


def file_name(topic: str) -> str:
	return " ".join(re.findall(r"[^\W_]+(?:['’][^\W_]+)?", topic.replace("'", "").replace("’", "")))[:50].strip() or "Document"


class ExtraSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant
		self.pace = 1.0  # tests set 0
		self.researching: dict[str, asyncio.Task] = {}  # topic -> its background task

	async def _sleep(self, seconds: float) -> None:
		await asyncio.sleep(seconds * self.pace)

	# ---------------------------------------------------------------- her own cursor

	async def point_at(self, target: str) -> dict:
		"""Yuna's cursor flies to the thing and boxes it. The owner's mouse doesn't move and nothing is clicked."""
		target = target.strip()
		window = dict(self.a.desktop.current_window() or self.a.context.foreground or {})
		hwnd = {"hwnd": int(window["hwnd"])} if window.get("hwnd") else {}
		found = None
		try:
			if hwnd:
				seen = await self.a.desktop.call("ui.snapshot", timeout=20, **hwnd)
				found = ocr_match(target, [{**e, "text": e["name"]} for e in seen.get("elements", []) if e.get("name") and e.get("w", 0) > 0 and e.get("h", 0) > 0])
			if found is None:
				found = ocr_match(target, (await self.a.desktop.call("ocr.read", timeout=15, **hwnd)).get("lines") or [])
		except DesktopError as error:
			return {"ok": False, "say": str(error)}
		if found is None:
			return {"ok": False, "say": f"I can't see {target} in this window."}
		await self.a.desktop.call("cursor", label=target[:80], **{key: int(found[key]) for key in ("x", "y", "w", "h")})
		return {"ok": True, "say": f"Here's {target}. I'm pointing at it."}

	# ---------------------------------------------------------------- the drawing board

	async def draw(self, request: str) -> dict:
		"""Draws and explains, one step at a time: plain shapes by itself, anything else written by the chosen model."""
		request = request.strip()
		bare = re.sub(r"^(?:(?:please )?draw(?: me)?|show me) (?:a |an )?", "", request.lower()).rstrip(".?!")
		if bare in SHAPES:
			return await self._show(bare.title(), [{"say": f"Here is a {bare}.", "svg": SHAPES[bare]}])
		if THREE_D.search(request):
			return await self._model(request)
		brain = self.a.brain
		if not (brain and brain.available):
			return {"ok": False, "say": "To draw that I need a model. Choose one in Settings → AI models."}
		async with self.a.busy("Drawing it"):
			text = await brain.draft("drawing", request, "")
		scene = parse_scene(text or "")
		if scene is None:
			return {"ok": False, "say": "I couldn't draw that properly. Try asking in a simpler way."}
		return await self._show(*scene)

	async def _show(self, title: str, steps: list[dict]) -> dict:
		layers: list[str] = []
		for number, step in enumerate(steps, 1):
			layers.append(step["svg"])
			await self.a.desktop.call("board", action="show", title=title, caption=step["say"], layers=layers, step=number, of=len(steps))
			if step["say"]:
				self.a.say(step["say"], "info", private=True)  # said as written, in step with the drawing
			if number < len(steps):
				await self._sleep(1.5 + len(step["say"]) / 14)
		return {"ok": True, "say": ""}

	async def _model(self, request: str) -> dict:
		"""A 3D model to turn with the mouse: single solids by itself, anything built of parts from the chosen model."""
		bare = re.sub(r"^(?:(?:please )?(?:draw|show|make|build|create)(?: me)? )?(?:a |an )?", "", THREE_D.sub("", request.lower())).replace("model of", "")
		bare = " ".join(w for w in bare.rstrip(".?!").split() if w not in ("a", "an", "model"))
		if bare in SOLIDS:
			shape, size = SOLIDS[bare]
			scene = (bare.title(), f"Here is a {bare} in 3D. Drag it to turn it.", [{"shape": shape, "at": [0, 0, 0], "size": size, "color": "#d9c7a3"}])
		else:
			brain = self.a.brain
			if not (brain and brain.available):
				return {"ok": False, "say": "To build that I need a model. Choose one in Settings → AI models."}
			async with self.a.busy("Building the model"):
				scene = parse_model(await brain.draft("model3d", request, "") or "")
			if scene is None:
				return {"ok": False, "say": "I couldn't build that. Try naming something simpler."}
		title, said, parts = scene
		await self.a.desktop.call("board", action="show", title=title, caption=said, parts=parts, step=1, of=1)
		return {"ok": True, "say": said or f"Here is {title}. Drag it to turn it."}

	# ---------------------------------------------------------------- Word and PDF files

	async def _save(self, topic: str, format: str, text: str) -> dict:
		lines = text.strip().split("\n", 1)
		title = lines[0].lstrip("# ").strip()[:120] or topic[:120]
		body = lines[1].strip() if len(lines) > 1 else text.strip()
		saved = await self.a.desktop.call("doc.save", timeout=30, name=file_name(topic), format=format, title=title, text=body[:100_000])
		return saved

	async def write_document(self, request: str, format: str = "docx") -> dict:
		format = {"word": "docx", "doc": "docx", "markdown": "md", "text": "md"}.get(format.lower(), format.lower())
		if format not in ("docx", "pdf", "md"):
			format = "docx"
		brain = self.a.brain
		if not (brain and brain.available):
			return {"ok": False, "say": "Writing a document needs a model. Choose one in Settings → AI models."}
		async with self.a.busy("Writing the document"):
			text = await brain.draft("document", request, "")
		if not (text or "").strip():
			return {"ok": False, "say": "I couldn't write it just now, so nothing was saved."}
		saved = await self._save(request, format, text)
		await self.a.desktop.call("open.path", path=saved["path"])
		return {"ok": True, "say": f"I saved {saved['name']} in Documents, Yuna, and opened it.", "path": saved["path"]}

	# ---------------------------------------------------------------- research in the background

	async def research(self, topic: str) -> dict:
		topic = topic.strip().rstrip(".?!")
		brain = self.a.brain
		if not topic:
			return {"ok": False, "say": "What should I research?"}
		if not (brain and brain.available):
			return {"ok": False, "say": "Research needs a model. Choose one in Settings → AI models."}
		self.researching = {name: task for name, task in self.researching.items() if not task.done()}
		if topic in self.researching:
			return {"ok": True, "say": f"I'm still working on {topic}."}
		if len(self.researching) >= MAX_RESEARCH:
			return {"ok": False, "say": "I'm already researching two things. Wait for one, or say stop research."}
		self.researching[topic] = asyncio.create_task(self._research(topic))
		return {"ok": True, "say": f"I'll research {topic} in the background and tell you when it's ready. You can keep using me."}

	async def _research(self, topic: str) -> None:
		try:
			report, sources = await self.a.brain.research(topic)
			if not report and not sources:
				sources = await self._wikipedia(topic)
				if not sources:
					self.a.say(f"I couldn't find anything to read about {topic}.", "error")
					return
				material = "\n\n".join(f"{title} ({url}):\n{text}" for title, url, text in sources)
				report = await self.a.brain.draft("report", f"Topic: {topic}\n\nSources:\n{material}", "")
				sources = [(title, url, "") for title, url, _ in sources]
			if not report:
				self.a.say(f"I couldn't finish the research on {topic}.", "error")
				return
			listed = "\n".join(f"- {title}: {url}" for title, url, _ in sources)
			saved = await self._save(topic, "docx", f"{report}\n\n## Sources\n{listed}" if listed else report)
			self.a.say(f"Your research on {topic} is ready. It's {saved['name']} in Documents, Yuna.", "result")
		except asyncio.CancelledError:
			raise
		except DesktopError as error:
			self.a.say(str(error), "error")
		except Exception as error:  # a background job must never take the assistant down
			log.warning("research failed: %s", type(error).__name__)  # never the message: it can quote the request URL
			self.a.say(f"Something went wrong while researching {topic}.", "error")

	async def _wikipedia(self, topic: str) -> list[tuple[str, str, str]]:
		async with httpx.AsyncClient(timeout=10, headers={"User-Agent": USER_AGENT}) as client:
			found = (await client.get(WIKI, params={"action": "query", "list": "search", "srsearch": topic, "srlimit": 3, "format": "json"})).json()
			pages = []
			for hit in found.get("query", {}).get("search", []):
				title = hit["title"]
				page = (await client.get(WIKI, params={"action": "query", "prop": "extracts", "explaintext": 1, "titles": title, "format": "json"})).json()
				text = next(iter(page.get("query", {}).get("pages", {}).values()), {}).get("extract", "")
				if text:
					pages.append((title, "https://en.wikipedia.org/wiki/" + title.replace(" ", "_"), text[:3500]))
		return pages

	async def research_status(self) -> dict:
		running = [name for name, task in self.researching.items() if not task.done()]
		return {"ok": True, "say": f"I'm researching {' and '.join(running)}." if running else "I'm not researching anything right now."}

	def stop_research(self) -> bool:
		running = [task for task in self.researching.values() if not task.done()]
		for task in running:
			task.cancel()
		self.researching.clear()
		return bool(running)

	async def stop_researching(self) -> dict:
		return {"ok": True, "say": "I stopped the research." if self.stop_research() else "I'm not researching anything."}

	async def close_board(self) -> dict:
		await self.a.desktop.call("board", action="close")
		return {"ok": True, "say": "Closed the board."}

	# ---------------------------------------------------------------- the Camera app

	async def camera_photo(self) -> dict:
		"""The Windows Camera app: opened, counted down 3, 2, 1, and its own shutter pressed."""
		if (await self.a.desktop.call("settings.get")).get("settings", {}).get("allowCamera") is False:
			if not await self.a.permit("allowCamera"):
				return {"ok": False, "say": "Okay, I won't use the camera.", "refused": True}
			await self.a.desktop.call("permission.grant", key="allowCamera")
		if self.a.confirmations is None or not await self.a.confirmations.ask("camera", "Shall I open the Camera app and take a photo?", [("App", "Camera")]):
			return {"ok": False, "say": "Okay, no photo.", "refused": True}
		opened = await self.a.open_app("camera")
		if not opened["ok"]:
			return opened
		shutter = None
		for _ in range(30):
			window = next((w for w in (await self.a.desktop.call("windows.list")).get("windows", []) if w["title"].strip().lower() == "camera"), None)
			if window:
				elements = (await self.a.desktop.call("ui.snapshot", timeout=20, hwnd=window["hwnd"])).get("elements", [])
				shutter = next((e for e in elements if e["role"] == "button" and SHUTTER.match(e["name"])), None)
				if shutter:
					break
				if mode := next((e for e in elements if PHOTO_MODE.search(e["name"])), None):
					await self.a.desktop.call("ui.act", ref=mode["ref"], action="click")
			await self._sleep(0.4)
		if shutter is None:
			return {"ok": False, "say": "The Camera app is open, but I can't find its photo button."}
		for number in ("3", "2", "1"):
			self.a.say(number, "info", private=True)
			await self._sleep(1.1)
		await self.a.desktop.call("ui.act", timeout=20, ref=shutter["ref"], action="click")
		return {"ok": True, "say": "Click! I pressed the shutter. The photo is in Pictures, Camera Roll."}

	# ---------------------------------------------------------------- inboxes and signing out

	async def open_chats(self, site: str) -> dict:
		url = INBOXES.get(site.strip().lower())
		if url is None:
			return {"ok": False, "say": f"I can open chats on Instagram, Facebook, LinkedIn, X or Gmail, not {site}."}
		opened = await self.a.open_website(url)
		return {**opened, "say": f"Opened your {site.title()} chats."} if opened.get("ok") else opened

	async def sign_out(self, site: str) -> dict:
		name = site.strip().lower()
		url = SIGN_OUT.get(name)
		if url is None:
			return {"ok": False, "say": f"I don't know how to sign out of {site}. Open it and say click log out."}
		if self.a.confirmations is None or not await self.a.confirmations.ask("sign_out", f"Sign you out of {site.title()}?", [("Site", site.title())], danger=True):
			return {"ok": False, "say": "Okay, you're still signed in.", "refused": True}
		opened = await self.a.open_website(url)
		if not opened.get("ok"):
			return opened
		pressed = False
		for _ in range(12):
			await self._sleep(0.7)
			window = self.a.desktop.current_window()
			if not window:
				continue
			elements = (await self.a.desktop.call("ui.snapshot", timeout=20, hwnd=window["hwnd"])).get("elements", [])
			button = next((e for e in elements if e["role"] in ("button", "link") and SIGN_OUT_BUTTON.match(e["name"].strip())), None)
			if button and not pressed:
				await self.a.desktop.call("ui.act", timeout=20, ref=button["ref"], action="click")
				pressed = True
			elif any(e["role"] in ("button", "link") and SIGNED_OUT_PAGE.match(e["name"].strip()) for e in elements):
				return {"ok": True, "say": f"You're signed out of {site.title()}."}
		return {"ok": False, "say": f"I opened {site.title()}'s sign-out page, but I can't tell that it worked. Please check."}


SITES = r"(?P<s>instagram|facebook|messenger|linkedin|x|twitter|gmail|google|youtube|github)"
CHATS = r"(?:chats?|messages|dms?|inbox)"

FORMAT = r"(?P<f>word|pdf)"
ROUTES = [
	(re.compile(rf"^(?:please )?(?:write|make|create|prepare)(?: me)? (?:a |an )?{FORMAT}(?: (?:document|doc|file|report))? (?:about|on|for) (?P<t>.+)$"), lambda m: ("write_document", {"request": m.group("t"), "format": m.group("f")})),
	(re.compile(r"^(?:please )?(?:write|make|create|prepare)(?: me)? (?:a |an )?(?:document|report|doc) (?:about|on|for) (?P<t>.+?)(?: (?:as|in) (?:a )?(?P<f>word|pdf)(?: (?:file|document))?)?$"), lambda m: ("write_document", {"request": m.group("t"), "format": m.group("f") or "word"})),
	(re.compile(r"^(?:please )?(?:research|do (?:some )?research (?:on|about)|look into) (?P<t>.{3,200})$"), lambda m: ("research", {"topic": m.group("t")})),
	(re.compile(r"^what are you (?:researching|working on)$|^how is (?:the|my) research(?: going)?$"), lambda m: ("research_status", {})),
	(re.compile(r"^(?:stop|cancel)(?: the| my)? research(?:ing)?$"), lambda m: ("stop_research", {})),
	(re.compile(r"^(?:show|make|build|create)(?: me)? (?:a |an )?(?:3[ -]?d|three[ -]dimensional)\b.+$"), lambda m: ("draw", {"request": m.string})),
	(re.compile(rf"^(?:open|show|go to|check)(?: me)?(?: my| the)? {CHATS} (?:in|on|of) {SITES}$|^(?:open|show|check)(?: my)? (?P<s2>instagram|facebook|linkedin|twitter|x) {CHATS}$"), lambda m: ("open_chats", {"site": m.group("s") or m.group("s2")})),
	(re.compile(rf"^(?:log|sign) ?(?:me )?out (?:of|from) (?:my )?{SITES}(?: account)?$|^(?:log|sign) ?out (?:my )?(?P<s2>instagram|linkedin|github|google|gmail|x|twitter)(?: account)?$"), lambda m: ("sign_out", {"site": m.group("s") or m.group("s2")})),
	(re.compile(r"^(?:point (?:at|to)|show me where)(?: the)? (?P<t>(?!(?:mouse|cursor|pointer)\b)[\w' ]{2,60}?)(?: is| are)?$|^where(?:'s| is) the (?P<t2>[\w' ]{2,40}?) (?:button|box|field|menu|icon|tab|option|link)$"), lambda m: ("point_at", {"target": m.group("t") or m.group("t2")})),
	(re.compile(r"^(?:close|hide|clear)(?: the)? (?:drawing(?: board)?|board|whiteboard)$"), lambda m: ("close_board", {})),
	(re.compile(r"^(?:please )?(?:draw|sketch)\b.+$|^explain .+ (?:with|using) (?:a )?(?:drawing|diagram|pictures?|shapes)$|^.+\bdraw (?:it )?for me\b.*$"), lambda m: ("draw", {"request": m.string})),
	(re.compile(r"^(?:take|click|capture)(?: a| my)? (?:photo|picture|selfie) (?:with|in|using|on) (?:the )?camera(?: app)?$|^open (?:the )?camera app and (?:take|click)(?: a| my)? (?:photo|picture|selfie)$|^(?:photo|selfie) with (?:a )?(?:countdown|timer)$"), lambda m: ("camera_photo", {})),
]
