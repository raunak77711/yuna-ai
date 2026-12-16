"""Yuna's own settings by voice, and how much she may do without asking.

The desktop app owns the settings. This asks it to change one and reports the value it answers with, so "done" always
means the app has it. Switching a permission on, or asking less often, needs a yes; a page or a model can't do it alone.
"""

from __future__ import annotations

import re

ON = re.compile(r"^(?:on|yes|enable|enabled|start|true)$")
# key -> what to call it; yes/no settings
SWITCHES = {
	"captions": "Captions", "cursorCaptions": "Captions by the mouse", "sounds": "Sounds", "highContrast": "High contrast", "ambientWake": "The wake word", "verbatimDictation": "Exact dictation",
	"launchAtLogin": "Starting with Windows", "startMinimized": "Starting quietly in the tray", "hideFromCapture": "Hiding Yuna from screenshots",
	"allowFiles": "File access", "allowScreen": "Screen access", "allowCamera": "Camera access", "allowDesktop": "Windows actions", "reducedMotion": "Less motion",
}
PERMISSIONS = {"allowFiles", "allowScreen", "allowCamera", "allowDesktop"}  # switched on only after a yes to being asked
LESS_PRIVATE = {("ambientWake", True): "Listen for Hey Yuna all the time?", ("hideFromCapture", False): "Let Yuna's windows show in screenshots and recordings?"}
CHOICES = {
	"theme": ("The theme", ["dark", "light", "system"]), "capsuleSize": ("Yuna's size", ["compact", "regular", "large"]), "edge": ("Yuna's place", ["top", "bottom", "left", "right"]),
	"speech": ("Speech", ["voice", "screen-reader", "off"]), "restingState": ("When idle", ["tiny", "hidden"]),
}
STEPS = {  # key -> (name, step, lowest, highest)
	"speechRate": ("Speaking speed", 0.15, 0.6, 2.5), "textScale": ("Text size", 0.15, 0.9, 1.6), "volume": ("Yuna's volume", 0.15, 0.0, 1.0),
	"followUpSeconds": ("How long I listen after answering", 4, 0, 60), "endOfSpeechMs": ("How long a pause I wait for", 250, 400, 3000),
}
PROFILES = {
	"standard": "I ask before acting on a new website, moving files, reading the clipboard or turning on the camera.",
	"trusted": "I stop asking about new websites, moving files and new folders. I still ask before anything is sent, posted, bought, uploaded or recycled, and before the clipboard and the camera.",
	"hands-free": "I also stop asking before the camera, the Recycle Bin and closing all windows. I still ask before anything is sent, posted, bought or uploaded.",
}
# What each profile answers by itself. Never in here: sending, posting, buying, uploading, forgetting a sign-in, reading
# the clipboard (it may hold a password), or clicking something only seen in a picture (nobody can say what it does).
GRANTS = {
	"standard": set(),
	"trusted": {"site", "file_move", "folder_create", "reminder_delete"},
}
GRANTS["hands-free"] = GRANTS["trusted"] | {"camera", "file_recycle", "close_all"}


def standing_grant(profile: str, kind: str) -> bool:
	"""Whether the owner's chosen profile already answers this question. Anything not listed is always asked."""
	return kind in GRANTS.get(profile, set())


class OptionSkill:
	"""change_setting, permission_profile and windows_settings."""

	def __init__(self, assistant) -> None:
		self.a = assistant

	async def _set(self, key: str, value) -> dict:
		return (await self.a.desktop.call("settings.set", key=key, value=value)).get("value")

	async def change_setting(self, key: str, value: str) -> dict:
		value = str(value).strip().lower()
		if key in SWITCHES:
			on = bool(ON.match(value))
			name = SWITCHES[key]
			if key in PERMISSIONS and on:
				if (await self.a.desktop.call("settings.get")).get("settings", {}).get(key) is True:
					return {"ok": True, "say": f"{name} is already on."}
				if not await self.a.permit(key):
					return {"ok": False, "say": "Okay, I left it off.", "refused": True}
				await self.a.desktop.call("permission.grant", key=key)
				return {"ok": True, "say": f"{name} is on now."}
			if (question := LESS_PRIVATE.get((key, on))) and not await self._yes(question, name):
				return {"ok": False, "say": "Okay, I left it as it was.", "refused": True}
			now = await self._set(key, ("on" if on else "system") if key == "reducedMotion" else on)
			is_on = now == "on" if key == "reducedMotion" else bool(now)
			return {"ok": is_on == on, "say": f"{name} is {'on' if is_on else 'off'}."}
		if key in CHOICES:
			name, choices = CHOICES[key]
			if value not in choices:
				return {"ok": False, "say": f"{name} can be {', '.join(choices[:-1])} or {choices[-1]}."}
			now = await self._set(key, value)
			return {"ok": now == value, "say": f"{name} is {now} now."}
		if key in STEPS:
			name, step, low, high = STEPS[key]
			current = float((await self.a.desktop.call("settings.get")).get("settings", {}).get(key) or low)
			wanted = {"up": current + step, "down": current - step, "highest": high, "lowest": low}.get(value)
			if wanted is None:
				try:
					wanted = float(value)
				except ValueError:
					return {"ok": False, "say": f"Say {name.lower()} up or down."}
			wanted = round(min(high, max(low, wanted)), 2)
			if wanted == round(current, 2) and value in ("up", "down"):
				return {"ok": True, "say": f"{name} is already at its {'highest' if value == 'up' else 'lowest'}."}
			now = await self._set(key, wanted)
			return {"ok": abs(float(now) - wanted) < 0.01, "say": {"up": {"speechRate": "Faster now.", "textScale": "Text is bigger now."}, "down": {"speechRate": "Slower now.", "textScale": "Text is smaller now."}}.get(value, {}).get(key, f"{name} is changed.")}
		return {"ok": False, "say": "I don't have a setting like that."}

	async def _yes(self, title: str, detail: str) -> bool:
		return self.a.confirmations is not None and await self.a.confirmations.ask("setting", title, [("Setting", detail)], danger=True)

	async def windows_settings(self, page: str) -> dict:
		name = WINDOWS_PAGES.get(page.strip().lower())
		if name is None:
			return {"ok": False, "say": f"I don't know a Windows settings page for {page}."}
		await self.a.desktop.call("open.uri", timeout=20, uri=f"ms-settings:{name}")
		return {"ok": True, "say": f"Windows {page.strip().lower()} settings are open." if name else "Windows settings are open."}

	# ---- how much to ask

	def profile(self) -> str:
		read = getattr(self.a.store, "setting", None)
		chosen = (read("permission_profile") if read else None) or "standard"
		return chosen if chosen in PROFILES else "standard"

	def use_profile(self, name: str) -> None:
		self.a.store.set_setting("permission_profile", name)
		sites = getattr(getattr(self.a.controller, "gate", None), "sites", None)
		if sites is not None:
			sites.forget_session()  # what the old mode allowed by itself ends with it

	async def permission_profile(self, name: str = "") -> dict:
		name = name.strip().lower().replace("hands free", "hands-free")
		if not name:
			return {"ok": True, "say": f"You're in {self.profile()} mode. {PROFILES[self.profile()]}"}
		if name not in PROFILES:
			return {"ok": False, "say": "The modes are standard, trusted and hands-free."}
		if name != "standard" and name != self.profile():
			if self.a.confirmations is None or not await self.a.confirmations.ask("permission_profile", f"Switch to {name} mode? {PROFILES[name]}", [("Mode", name), ("What changes", PROFILES[name])], danger=True):
				return {"ok": False, "say": f"Okay, still in {self.profile()} mode.", "refused": True}
		self.use_profile(name)
		return {"ok": self.profile() == name, "say": f"{name.capitalize()} mode. {PROFILES[name] if name == 'standard' else ''}".strip()}


def _switch(key: str, words: str):
	return (re.compile(rf"^(?:turn|switch) (?P<v>on|off) (?:the |my |your )?(?:{words})$|^(?:turn|switch) (?:the |my |your )?(?:{words}) (?P<v2>on|off)$|^(?P<v3>enable|disable|start|stop) (?:the |my |your )?(?:{words})$"),
		lambda m: ("change_setting", {"key": key, "value": "on" if (m.group("v") or m.group("v2") or m.group("v3")) in ("on", "enable", "start") else "off"}))


def _say(key: str, value: str, pattern: str):
	return (re.compile(rf"^(?:{pattern})$"), lambda m: ("change_setting", {"key": key, "value": value or m.group("v").replace("medium", "regular").replace("normal", "regular").replace("small", "compact")}))


WINDOWS_PAGES = {
	"bluetooth": "bluetooth", "wifi": "network-wifi", "wi-fi": "network-wifi", "network": "network-status", "internet": "network-status", "display": "display", "screen": "display", "sound": "sound",
	"notification": "notifications", "notifications": "notifications", "battery": "batterysaver", "power": "powersleep", "storage": "storagesense", "printer": "printers", "printers": "printers",
	"mouse": "mousetouchpad", "keyboard": "easeofaccess-keyboard", "accessibility": "easeofaccess-display", "language": "regionlanguage", "time": "dateandtime", "date": "dateandtime",
	"update": "windowsupdate", "windows update": "windowsupdate", "apps": "appsfeatures", "default apps": "defaultapps", "camera": "privacy-webcam", "microphone": "privacy-microphone", "night light": "nightlight",
	"background": "personalization-background", "wallpaper": "personalization-background", "vpn": "network-vpn", "windows": "", "privacy": "privacy",
}
ROUTES = [
	_switch("cursorCaptions", "captions by (?:my |the )?(?:mouse|cursor|pointer)|mouse captions"), _switch("captions", "captions|subtitles"), _switch("sounds", "yuna sounds|sound effects|your sounds"), _switch("highContrast", "high contrast(?: mode)?"),
	_switch("ambientWake", "wake word|hey yuna|always listening|wake phrase|listening for hey yuna"), _switch("verbatimDictation", "exact dictation|word for word dictation"),
	_switch("launchAtLogin", "start(?:ing)? with windows|launch at login|start(?:ing)? at login"), _switch("reducedMotion", "reduced motion|less motion"),
	_switch("allowFiles", "file access"), _switch("allowScreen", "screen access"), _switch("allowCamera", "camera access"),
	_say("theme", "", r"(?:use|switch to|turn on|change to|make it|set(?: the)? theme to|change(?: the)? theme to)(?: the)? (?P<v>dark|light|system)(?: mode| theme)?"),
	_say("speechRate", "up", r"(?:speak|talk|read)(?: a (?:bit|little))? faster|speed up your (?:voice|speech)"), _say("speechRate", "down", r"(?:speak|talk|read)(?: a (?:bit|little))? slower|(?:speak|talk|read)(?: more)? slowly|slow down your (?:voice|speech)"),
	_say("textScale", "up", r"(?:make )?(?:your|yuna'?s?|the caption) text (?:bigger|larger)|bigger captions"), _say("textScale", "down", r"(?:make )?(?:your|yuna'?s?|the caption) text smaller|smaller captions"),
	_say("volume", "up", r"(?:speak|talk)(?: a (?:bit|little))? (?:louder|up)"), _say("volume", "down", r"(?:speak|talk)(?: a (?:bit|little))? (?:quieter|softer|more quietly)"),
	_say("capsuleSize", "", r"(?:make|set) (?:yourself|yuna|your window)(?: to)? (?P<v>compact|small|regular|medium|normal|large)"),
	_say("edge", "", r"(?:move|go|sit)(?: yourself)? to the (?P<v>top|bottom|left|right)(?: edge| side)?(?: of the screen)?"),
	_say("endOfSpeechMs", "up", r"wait longer (?:for me|before answering|when i pause)|give me more time(?: to (?:speak|talk|finish))?|don'?t cut me off"), _say("endOfSpeechMs", "down", r"(?:answer|reply|respond) (?:faster|sooner|quicker)"),
	_say("speech", "screen-reader", r"(?:use|speak (?:with|through)) my screen reader"), _say("speech", "voice", r"use your own voice"),
	(re.compile(r"^(?:switch to|use|turn on|go (?:in)?to|enable)(?: the)? (?P<p>standard|trusted|hands[- ]free)(?: (?:mode|permissions?|profile))?(?: full access)?$"), lambda m: ("permission_profile", {"name": m.group("p").replace(" ", "-")})),
	(re.compile(r"^(?:what|which)(?: permission)? (?:mode|profile) (?:is (?:this|on)|am i in|are you in)$|^what can you do without asking$"), lambda m: ("permission_profile", {})),
	(re.compile(rf"^(?:open|show)(?: me)?(?: the| my)? (?P<w>{'|'.join(sorted(WINDOWS_PAGES, key=len, reverse=True))}) settings$"), lambda m: ("windows_settings", {"page": m.group("w")})),
]
