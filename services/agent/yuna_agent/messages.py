"""Sending a chat message in the owner's own WhatsApp or Discord app.

The chat that is really open is read back from the app (its message box names the person), the exact text and that name
are shown for a yes, and the message only counts as sent once the app shows it. Nothing is ever sent to a guess.
"""

from __future__ import annotations

import asyncio
import difflib
import re
import time
from dataclasses import dataclass

from .desktop import DesktopError

INVISIBLE = re.compile(r"[​-‏‪-‮⁦-⁩﻿￼]")


@dataclass(frozen=True)
class ChatApp:
	name: str
	process: str
	launch: str
	search: re.Pattern
	composer: re.Pattern
	send: re.Pattern | None  # None: Enter sends
	switcher: str = ""  # a shortcut that opens the search box


APPS = {
	"whatsapp": ChatApp("WhatsApp", "whatsapp.root", "whatsapp", re.compile(r"^search( or start a new chat)?", re.I), re.compile(r"^type a message to (?P<to>.+)$", re.I), re.compile(r"^send$", re.I)),
	"discord": ChatApp("Discord", "discord", "discord", re.compile(r"quick switcher|where would you like to go", re.I), re.compile(r"^message (?P<to>[@#].+)$", re.I), None, "quick_switcher"),
}


def plain(text: str) -> str:
	return re.sub(r"\s+", " ", INVISIBLE.sub("", text or "")).strip()


# A chat row reads "Name 10:53 PM last message": the name ends where the time, date or unread count starts.
AFTER_NAME = re.compile(r"\s+(?:\d{1,2}[:.]\d{2}\b|\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}|yesterday\b|today\b|(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|\d+ unread\b).*$", re.I | re.S)


def who(row: str) -> str:
	return AFTER_NAME.sub("", plain(row)).strip()


def sounds_like(name: str) -> str:
	"""How a name sounds, roughly: the spellings speech recognition swaps for one another, made the same."""
	s = name.lower()
	for old, new in (("au", "o"), ("ou", "o"), ("aw", "o"), ("ow", "o"), ("ee", "i"), ("oo", "u"), ("ph", "f"), ("sh", "s"), ("th", "t"), ("bh", "b"), ("v", "b"), ("w", "b")):
		s = s.replace(old, new)
	return re.sub(r"(.)\1+", r"\1", re.sub(r"[^\w]", "", s))


def closest(said: str, names: list[str]) -> str:
	"""The one name that sounds like what was said, or nothing when none or several do. The first name alone counts."""
	wanted = sounds_like(said)
	score = {n: max(difflib.SequenceMatcher(None, wanted, sounds_like(part)).ratio() for part in (n, n.split()[0])) for n in dict.fromkeys(names) if n.split()}
	best = sorted(score, key=score.get, reverse=True)
	if not wanted or not best or score[best[0]] < 0.75 or len(best) > 1 and score[best[0]] - score[best[1]] < 0.08:
		return ""
	return best[0]


class MessageSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant
		self.patience = 12.0

	async def _look(self, hwnd: int) -> list[dict]:
		try:
			return (await self.a.desktop.call("ui.snapshot", timeout=20, hwnd=hwnd)).get("elements", [])
		except DesktopError:
			return []  # still loading: the caller keeps looking until its own limit

	async def _until(self, hwnd: int, found, seconds: float | None = None):
		deadline = time.monotonic() + (seconds or self.patience)
		while True:
			result = found(await self._look(hwnd))
			if result or time.monotonic() > deadline:
				return result
			await asyncio.sleep(0.35)

	async def _window(self, app: ChatApp) -> dict | None:
		async def find() -> dict | None:
			windows = (await self.a.desktop.call("windows.list")).get("windows", [])
			return next((w for w in windows if w["process"].lower() == app.process), None)

		window = await find()
		if window is None:
			opened = await self.a.open_app(app.launch)
			if not opened["ok"]:
				return None
			for _ in range(30):
				if (window := await find()) is not None:
					break
				await asyncio.sleep(0.4)
		elif not (await self.a.desktop.call("windows.focus", hwnd=window["hwnd"])).get("focused"):
			return None
		return window

	@staticmethod
	def _composer(app: ChatApp, elements: list[dict]) -> tuple[dict, str] | None:
		for e in elements:
			if e["role"] == "edit" and (m := app.composer.match(plain(e["name"]))):
				return e, m.group("to").strip()
		return None

	async def _search_box(self, app: ChatApp, hwnd: int) -> dict | None:
		"""The chat list's search box. It isn't on screen while the app is still loading, when another tab or a panel is
		in front, or in a narrow window that shows only the open chat, so each of those is undone in turn."""
		def search(elements: list[dict]):
			return next((e for e in elements if e["role"] in ("edit", "combo_box") and app.search.search(plain(e["name"]))), None)

		if box := await self._until(hwnd, search):
			return box
		await self.a.desktop.call("keys.press", key="escape", hwnd=hwnd)  # a picture, a panel or a menu on top
		tab = next((e for e in await self._look(hwnd) if e["role"] in ("button", "tab_item", "list_item") and re.match(r"chats\b", plain(e["name"]), re.I)), None)
		if tab is not None:
			await self.a.desktop.call("ui.act", timeout=20, ref=tab["ref"], action="click")
		if box := await self._until(hwnd, search, self.patience / 3):
			return box
		try:
			await self.a.desktop.call("windows.state", hwnd=hwnd, state="maximize")  # wide enough to show the list
		except DesktopError:
			pass  # it was already as large as it gets
		return await self._until(hwnd, search, self.patience)

	async def _why_no_search(self, app: ChatApp, hwnd: int) -> str:
		elements = await self._look(hwnd)
		if any(re.search(r"link a device|scan (the )?qr|log in with phone|welcome back!|^log ?in$", plain(e["name"]), re.I) for e in elements):
			return f"{app.name} is showing its sign-in screen. Link it to your phone once, then ask me again."
		if len(elements) < 15:
			return f"{app.name} is still loading. Ask me again in a moment."
		return f"{app.name} is open and looks signed in, but I couldn't get to its chat list. Open the chat list there and ask me again."

	async def _open_chat(self, app: ChatApp, hwnd: int, to: str) -> tuple[str, str]:
		"""Opens the chat for `to`. Returns (the name the app shows, '') or ('', why not)."""
		wanted = plain(to).lower()
		here = self._composer(app, await self._look(hwnd))
		if here and here[1].lower().lstrip("@#") == wanted:
			return here[1], ""
		if app.switcher:
			await self.a.desktop.call("keys.chord", name=app.switcher, hwnd=hwnd)
		box = await self._search_box(app, hwnd)
		if box is None:
			return "", await self._why_no_search(app, hwnd)
		await self.a.desktop.call("ui.act", timeout=20, ref=box["ref"], action="set", value=to)

		def matches(elements: list[dict]) -> list[dict]:
			rows: list[dict] = []
			# Below "Messages" the app lists old messages that contain the word, not people.
			people_end = min((e["y"] for e in elements if e["role"] in ("row", "text") and plain(e["name"]).lower() == "messages"), default=1e9)
			for e in elements:
				if e["y"] >= people_end:
					continue
				name = plain(e["name"]).lower()
				if e["role"] in ("row", "list_item", "button", "tree_item") and name.startswith(wanted) and (len(name) == len(wanted) or not name[len(wanted)].isalnum()) and not name.endswith("chat filter"):
					if all(abs(e["y"] - r["y"]) > 24 for r in rows):  # a row and the button inside it are one person
						rows.append(e)
			return rows

		await asyncio.sleep(0.9)  # the list filters as you type: give the first answer time to settle
		rows = await self._until(hwnd, matches, 6)
		if not rows:
			await self.a.desktop.call("keys.press", key="escape", hwnd=hwnd)
			# Perhaps the name was heard a little differently ("Ronak" for Raunak): compare with the chats on the list.
			# The send question then shows the name the app really shows.
			await asyncio.sleep(0.5)
			listed = [who(e["name"]) for e in await self._look(hwnd) if e["role"] in ("row", "list_item") and AFTER_NAME.search(plain(e["name"]))]
			meant = closest(to, listed)
			if meant and plain(meant).lower() != wanted:
				return await self._open_chat(app, hwnd, meant)
			return "", f"I don't see anyone called {to} in {app.name}."
		exact = [r for r in rows if who(r["name"]).lower().lstrip("@#") == wanted]
		row = rows[0] if len(rows) == 1 else exact[0] if len(exact) == 1 else None
		if row is None:  # never a guess between two people
			await self.a.desktop.call("keys.press", key="escape", hwnd=hwnd)
			names = list(dict.fromkeys(who(r["name"])[:40] for r in rows))
			if len(names) == 1:
				return "", f"More than one chat in {app.name} is called {names[0]}. Open the right one yourself, then ask me again."
			return "", f"{app.name} shows more than one: {', '.join(names[:4])}. Tell me the full name."
		await self.a.desktop.call("ui.act", timeout=20, ref=row["ref"], action="click")

		def opened(elements: list[dict]):
			found = self._composer(app, elements)
			return found if found and wanted in found[1].lower() else None

		chat = await self._until(hwnd, opened, 8)
		return (chat[1], "") if chat else ("", f"I opened {to} in {app.name}, but I can't tell for sure that it's the right chat, so I stopped.")

	async def send_message(self, to: str, text: str, app: str = "whatsapp") -> dict:
		chat_app = APPS.get(app.strip().lower().replace(" ", ""))
		text = text.strip()
		if chat_app is None:
			return {"ok": False, "say": "I can send messages in WhatsApp and Discord."}
		if not to.strip():
			return {"ok": False, "say": "Who is it for, and what should it say?"}
		if not text:
			return {"ok": False, "say": f"What should the message to {to.strip()} say?"}
		async with self.a.busy(f"Opening the chat in {chat_app.name}"):
			window = await self._window(chat_app)
			if window is None:
				return {"ok": False, "say": f"{chat_app.name} isn't open and I couldn't start it."}
			name, problem = await self._open_chat(chat_app, window["hwnd"], to)
		if problem:
			return {"ok": False, "private": True, "say": problem}
		found = self._composer(chat_app, await self._look(window["hwnd"]))
		draft = plain(found[0].get("value", "")) if found else ""
		if draft and draft.lower() not in plain(found[0]["name"]).lower() and not draft.lower().startswith("type a message"):
			return {"ok": False, "private": True, "say": f"There's an unsent draft to {name} already. Send or clear it first, so I don't write over it."}
		if self.a.confirmations is None or not await self.a.confirmations.ask("message", f"Send this to {name} on {chat_app.name}: “{text}”?", [("To", name), ("App", chat_app.name), ("Message", text)], danger=True):
			return {"ok": False, "say": "Okay, I didn't send it.", "refused": True}
		# The yes was for this person: look again, and only go on if the same chat is still open.
		await self.a.desktop.call("windows.focus", hwnd=window["hwnd"])
		found = self._composer(chat_app, await self._look(window["hwnd"]))
		if found is None or found[1] != name:
			return {"ok": False, "say": f"The chat changed, so I didn't send anything to {name}."}
		before = sum(plain(text) in plain(e["name"]) for e in await self._look(window["hwnd"]) if e["role"] != "edit")
		typed = await self.a.desktop.call("ui.act", timeout=20, ref=found[0]["ref"], action="set", value=text)
		if not typed.get("verified"):
			return {"ok": False, "say": "The text didn't go in correctly, so I didn't send it. Please check the message box."}
		# The last look before it goes: the same person, and exactly the words that were approved, in one snapshot.
		def ready(elements: list[dict]):
			now = self._composer(chat_app, elements)
			if now is None or now[1] != name:
				return "changed"
			if plain(now[0].get("value", "")) != plain(text)[:300].strip():
				return None
			if chat_app.send is None:
				return now[0] if now[0].get("focused") else None
			return next((e for e in elements if e["role"] == "button" and chat_app.send.match(plain(e["name"]))), None)

		go = await self._until(window["hwnd"], ready, 4)
		if go == "changed":
			return {"ok": False, "say": f"The chat changed while I was typing, so I didn't send anything to {name}. Please check the message box."}
		if go is None:
			return {"ok": False, "say": "I typed it, but I couldn't check it was ready to go, so I didn't send it. Press Enter to send it."}
		if chat_app.send is not None:
			await self.a.desktop.call("ui.act", timeout=20, ref=go["ref"], action="click")
		else:
			await self.a.desktop.call("keys.press", key="enter", hwnd=window["hwnd"])

		def arrived(elements: list[dict]) -> bool:
			return sum(plain(text) in plain(e["name"]) for e in elements if e["role"] != "edit") > before

		if await self._until(window["hwnd"], arrived, 8):
			return {"ok": True, "private": True, "say": f"Sent to {name}."}
		return {"ok": False, "say": f"I pressed send, but I don't see the message in the chat with {name} yet. Please check."}


CHAT = r"(?P<a>whatsapp|discord)"
TELL = r"(?:send(?: an?)?(?: (?:message|text|msg|dm))?|message|msg|text|dm|tell)"


# "send hi to mom on whatsapp": the words come first. "send a message to mom on whatsapp": there are none yet.
SAY_TO = re.compile(rf"^send (?P<text>.+?) to (?P<to>[\w .'-]{{2,40}}?) (?:on|in|via|using) {CHAT}$")
NO_WORDS = re.compile(rf"^(?:(?:send )?(?:a |an )?(?:message|text|msg|dm)(?: to)?|message|text) (?P<to>[\w .'-]{{2,40}}?) (?:on|in|via|using) {CHAT}$")
EMPTY = ("a message", "message", "a text", "an message", "text", "msg", "a msg")


def _message(m: re.Match) -> tuple[str, dict] | None:
	g = m.groupdict()
	to = (g.get("to") or "").strip()
	text = (g.get("text") or "").strip(" \"“”")
	text = "" if text.lower() in EMPTY else re.sub(r"^(?:an? )?(?:message|text|msg) saying(?: that)? ", "", text, flags=re.I)
	if not to or to in ("me", "you", "us", "claude", "yuna", "it", "this", "that") or re.search(r"e-?mail|post|tweet", m.string.split(" saying ")[0].split(":")[0]):
		return None
	return "send_message", {"to": to, "text": text, **({"app": g["a"]} if g.get("a") else {})}


ROUTES = [
	(SAY_TO, _message),
	(NO_WORDS, _message),
	(re.compile(rf"^{TELL} (?:to )?(?P<to>[\w .'-]{{2,40}}?) (?:on|in|via|using) {CHAT}(?: that| saying(?: that)?| and say|:|,)? (?P<text>.+)$"), _message),
	(re.compile(rf"^(?:send|open) (?:an? )?{CHAT}(?: message| msg| and (?:message|text|tell))? (?:to )?(?P<to>[\w .'-]{{2,40}}?)(?: saying(?: that)?| that says|:| that)(?P<text> .+)$"), _message),
	(re.compile(r"^(?:send (?:an? )?(?:message|text|msg) to|message|msg|text) (?P<to>[\w .'-]{2,40}?)(?:(?: saying(?: that)?| that says| and say):?|:)(?P<text> .+)$"), _message),
]
