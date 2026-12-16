"""Windows' Magnifier by voice: on, off, closer, the view, what it follows, and inverted colours."""

from __future__ import annotations

import re

from .timers import NUMBERS

VIEWS = {"lens": "lens", "cursor": "lens", "mouse": "lens", "pointer": "lens", "strip": "docked", "docked": "docked", "top": "docked", "screen": "full_screen", "full screen": "full_screen", "everything": "full_screen"}


class MagnifierSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant

	async def magnify(self, action: str, level: float = 0, view: str = "", follow: str = "", windows: bool = False) -> dict:
		"""What "magnify" means: Yuna's glass lens. Windows' Magnifier only when it is named, or for what the lens
		can't do (the whole screen, following typing, inverted colours)."""
		glass = action in ("on", "off", "closer", "farther") and not windows and follow not in ("focus", "both") and view not in ("screen", "full screen", "full_screen", "everything", "strip", "docked", "top")
		if not glass:
			return await self.magnifier(action, level, view, follow)
		if action == "off" and (await self.a.desktop.call("magnifier"))["on"]:
			await self.magnifier("off")
		percent = level * 100 if 0 < level <= 16 else level
		return await self.a.zoom.zoom(action, level=percent)

	async def magnifier(self, action: str, level: float = 0, view: str = "", follow: str = "") -> dict:
		call = self.a.desktop.call
		now = await call("magnifier")
		if action == "off":
			after = await call("magnifier", on=False)
			return {"ok": not after["on"], "say": "Magnifier is off." if not after["on"] else "Magnifier didn't close. Press Windows and Escape."}
		change: dict = {"on": True}
		if action in ("closer", "farther"):
			change["level"] = now["level"] + (100 if action == "closer" else -100)
		elif action in ("invert", "normal_colours"):
			change["inverted"] = action == "invert"
		if level:
			change["level"] = level * 100 if level <= 16 else level
		elif action == "on" and now["level"] < 150:
			change["level"] = 200
		if "level" in change:
			change["level"] = max(100, min(1600, round(change["level"])))
		if view in VIEWS:
			change["view"] = VIEWS[view]
		if follow:
			change["follow"] = follow
		after = await call("magnifier", timeout=15, **change)
		if not after["on"]:
			return {"ok": False, "say": "Windows Magnifier didn't start."}
		if any(after[key] != value for key, value in change.items() if key in ("inverted", "view")) or "level" in change and after["level"] != change["level"]:
			return {"ok": False, "say": "Magnifier is on, but it didn't take that change."}
		said = {"invert": "Colours are inverted.", "normal_colours": "Colours are back to normal."}.get(action)
		return {"ok": True, "say": said or f"Magnifier is at {after['level']} percent{', as a lens around the cursor' if change.get('view') == 'lens' else ''}."}


def _level(m: re.Match) -> dict:
	words = m.groupdict()
	word = (words.get("n") or words.get("n2") or words.get("n3") or "").strip()
	number = float(word) if re.fullmatch(r"[\d.]+", word) else float(NUMBERS.get(word, 0))
	return {"level": number} if number else {}


M = r"(?:the |windows |screen )*magnif(?:ier|y|ying glass|ication)"
BY = r"(?: (?:to|by|at) (?P<n>[\d.]+|two|three|four|five|six|eight|ten) ?(?:%|percent|times|x)?)?"
def _named(m: re.Match) -> dict:
	return {"windows": True} if "windows" in m.string.lower() else {}


ROUTES = [
	(re.compile(rf"^(?:turn off|close|stop|quit|exit|hide|end) {M}$|^turn {M} off$|^stop magnifying$"), lambda m: ("magnifier", {**_named(m), "action": "off"})),
	(re.compile(rf"^(?:magnify|zoom in(?:to)?|enlarge)(?: on| in on)?(?: around| at)? (?:the |my )?(?P<v>cursor|mouse|pointer|screen|full screen|everything){BY}$"), lambda m: ("magnifier", {**_named(m), "action": "on", "view": m.group("v"), **_level(m)})),
	(re.compile(r"^(?:magnify|zoom in(?:to)?|enlarge)(?: on| in on)? (?:the |this |my )?(?:active |current |focused )?(?:control|field|box|button|selection|selected (?:text|region|area)|what i(?:'m| am) typing)$|^(?:make )?(?:the )?magnifier (?:to )?follow (?:my )?(?:typing|keyboard|focus)$"), lambda m: ("magnifier", {**_named(m), "action": "on", "follow": "focus"})),
	(re.compile(r"^(?:make )?(?:the )?magnifier (?:to )?follow (?:the |my )?(?:mouse|cursor)$"), lambda m: ("magnifier", {**_named(m), "action": "on", "follow": "mouse"})),
	(re.compile(rf"^(?:turn on|open|start|use|show) {M}(?: as a (?P<v>lens|strip))?{BY}$|^turn {M} on$|^(?!magnify$){M}(?: on)?$|^(?!magnify$)(?:set )?{M}{BY.replace("<n>", "<n3>")}$"), lambda m: ("magnifier", {**_named(m), "action": "on", **({"view": m.group("v")} if m.group("v") else {}), **_level(m)})),
	(re.compile(rf"^(?:increase|more) {M}$|^(?:a bit )?more magnification$"), lambda m: ("magnifier", {**_named(m), "action": "closer"})),
	(re.compile(rf"^(?:reduce|decrease|less) {M}$"), lambda m: ("magnifier", {**_named(m), "action": "farther"})),
	(re.compile(r"^invert (?:the )?(?:screen |my )?colou?rs$|^(?:turn on )?inverted colou?rs$|^high contrast magnifier$"), lambda m: ("magnifier", {**_named(m), "action": "invert"})),
	(re.compile(r"^(?:normal|turn off inverted|stop inverting(?: the)?|reset(?: the)?) colou?rs$"), lambda m: ("magnifier", {**_named(m), "action": "normal_colours"})),
]
