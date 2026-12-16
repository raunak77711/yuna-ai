"""Yuna's glass zoom by voice: a lens that follows the mouse, six numbered sections, and "magnify the search box"."""

from __future__ import annotations

import re

from .desktop import DesktopError
from .screen_find import ocr_match

PLACES = {
	"1": "1", "one": "1", "2": "2", "two": "2", "3": "3", "three": "3", "4": "4", "four": "4", "5": "5", "five": "5", "6": "6", "six": "6",
	"middle": "middle", "center": "middle", "centre": "middle",
	"top left": "1", "upper left": "1", "top": "top", "top middle": "top", "top center": "top", "top centre": "top", "top right": "3", "upper right": "3",
	"bottom left": "4", "lower left": "4", "bottom": "bottom", "bottom middle": "bottom", "bottom center": "bottom", "bottom centre": "bottom", "bottom right": "6", "lower right": "6",
	"left": "left", "left side": "left", "right": "right", "right side": "right",
}
HERE = {"", "this", "that", "it", "here", "there", "this here", "what i'm pointing at", "the cursor", "my cursor", "the mouse", "my mouse", "the pointer", "the screen", "my screen"}


class ZoomSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant

	async def _zoom(self, **args) -> dict:
		return await self.a.desktop.call("zoom", timeout=15, **args)

	async def zoom(self, action: str = "on", section: str = "", target: str = "", level: float = 0) -> dict:
		extra = {"level": max(125, min(800, round(level * 100 if level <= 8 else level)))} if level else {}
		place = PLACES.get(re.sub(r"^(?:the )?|(?: (?:section|part|area|corner|box))$", "", str(section).strip().lower()))
		if action == "off":
			await self._zoom(mode="off")
			return {"ok": True, "say": "Zoom is closed."}
		if action in ("closer", "farther"):
			now = await self._zoom(mode=action)
			return {"ok": True, "say": f"Zoom is at {now['level']} percent."}
		if action == "sections":
			await self._zoom(mode="grid")
			return {"ok": True, "say": "Say a section from 1 to 6, or middle."}
		if section:
			if place is None:
				return {"ok": False, "say": "Say a section from 1 to 6, or middle, top, bottom, left or right."}
			await self._zoom(mode="section", section=place, **extra)
			return {"ok": True, "say": f"Zoomed on {'section ' + place if place.isdigit() else 'the ' + place}."}
		wanted = re.sub(r"\s+", " ", target.strip().lower())
		if wanted in HERE:
			await self._zoom(mode="lens", **extra)
			return {"ok": True, "say": "The lens is following your mouse."}
		return await self._find(target.strip(), extra)

	async def _find(self, target: str, extra: dict) -> dict:
		"""Where the named thing is in the window the user is in: a control by its name, else words read off it."""
		now = getattr(self.a.desktop, "current_window", None)
		window = dict((now() if now else None) or self.a.context.foreground or {})
		hwnd = {"hwnd": int(window["hwnd"])} if window.get("hwnd") else {}
		found = None
		try:
			if hwnd:
				seen = await self.a.desktop.call("ui.snapshot", timeout=20, **hwnd)
				named = [{**e, "text": e["name"]} for e in seen.get("elements", []) if e.get("name") and e.get("w", 0) > 0 and e.get("h", 0) > 0]
				found = ocr_match(target, named)
			if found is None:
				found = ocr_match(target, (await self.a.desktop.call("ocr.read", timeout=15, **hwnd)).get("lines") or [])
		except DesktopError as error:
			return {"ok": False, "say": str(error)}
		if found is None:
			await self._zoom(mode="grid")
			return {"ok": False, "say": f"I couldn't find {target} on this window. Pick a section from 1 to 6, or middle."}
		await self._zoom(mode="rect", rect={key: int(found[key]) for key in ("x", "y", "w", "h")}, label=target[:80], **extra)
		return {"ok": True, "say": f"Here is {target}."}


_WHERE = r"(?:top (?:left|right|middle|cent(?:er|re))|upper (?:left|right)|bottom (?:left|right|middle|cent(?:er|re))|lower (?:left|right)|middle|cent(?:er|re)|top|bottom|left(?: side)?|right(?: side)?)"
_N = r"(?:[1-6]|one|two|three|four|five|six)"
_PLACE = r"(?:place|put|move|show)(?: the)? (?:zoom|lens|magnifier)"
_VERB = r"(?:magnify|enlarge|zoom(?: in)?(?: on| into| to| at)?)"


def _section(m: re.Match) -> tuple[str, dict]:
	return ("zoom", {"action": "on", "section": m.group("s")})


ROUTES = [
	(re.compile(r"^(?:stop|close|end|exit|hide|turn off)(?: the)? (?:zoom(?:ing)?|lens|sections)$|^turn (?:the )?zoom off$|^(?:stop|no more) magnifying$"), lambda m: ("zoom", {"action": "off"})),
	(re.compile(rf"^(?:show(?: me)?(?: the)? (?:zoom )?(?:sections|grid)|{_PLACE}|where can you zoom|zoom (?:sections|grid))$"), lambda m: ("zoom", {"action": "sections"})),
	(re.compile(rf"^(?:(?:{_PLACE}|{_VERB})(?: (?:in|on|at|to))?(?: the)? )?section (?:number )?(?P<s>{_N})$"), _section),
	(re.compile(rf"^(?:{_PLACE}|{_VERB})(?: (?:in|on|at|to))?(?: the)? (?P<s>{_WHERE})(?: (?:section|part|area|corner|of (?:the |my )?screen))?$"), _section),
	(re.compile(r"^(?:in )?(?:the )?(?P<s>middle|top left|top right|bottom left|bottom right)(?: section| corner)?$"), _section),
	(re.compile(r"^(?:magnify|zoom(?: in)? (?:more|closer)|more zoom)$"), lambda m: ("zoom", {"action": "closer" if m.group(0) != "magnify" else "on"})),
	(re.compile(r"^(?:zoom (?:in )?less|less zoom)$"), lambda m: ("zoom", {"action": "farther"})),
	(re.compile(r"^(?:(?:magnify|enlarge) (?:this|that|it|here)|zoom (?:in )?here|(?:show|open|turn on)(?: the)? (?:zoom )?lens)$"), lambda m: ("zoom", {"action": "on"})),
	(re.compile(r"^(?:magnify|enlarge|zoom (?:in )?(?:on|into))(?: the| that| my)? (?P<t>(?!magnif)[\w' ]{2,60})$"), lambda m: ("zoom", {"action": "on", "target": m.group("t")})),
]
