"""Playing a song in the owner's own Spotify app. "Playing" is what Windows' media controls report, never a guess."""

from __future__ import annotations

import asyncio
import re
import time
from urllib.parse import quote

from .desktop import DesktopError

TRACK = re.compile(r"^play (?P<title>.+?) by (?P<artist>.+)$", re.I)
PLAYLIST = re.compile(r"^(?:my |the )?(?P<n>.+?) playlist$", re.I)
NOISE = {"the", "a", "an", "by", "song", "of", "and", "to", "in", "ft", "feat", "from"}


def _words(text: str) -> set[str]:
	return set(re.findall(r"\w+", text.lower())) - NOISE


def best_track(query: str, elements: list[dict]) -> tuple[dict, str] | None:
	"""The result that shares most words with what was asked; Spotify's own order decides ties."""
	wanted, best = _words(query), None
	for place, e in enumerate(elements):
		m = TRACK.match(e["name"]) if e["role"] == "button" else None
		if m is None:
			continue
		have = _words(f"{m.group('title')} {m.group('artist')}")
		score = len(wanted & have) / max(1, len(wanted)) - 0.004 * len(have - wanted) - 0.001 * place
		if best is None or score > best[0]:
			best = (score, e, f"{m.group('title')} by {m.group('artist')}")
	return (best[1], best[2]) if best and best[0] > 0.3 else None


class SpotifySkill:
	def __init__(self, assistant) -> None:
		self.a = assistant

	def preferred(self) -> bool:
		read = getattr(self.a.store, "setting", None)
		return bool(read) and read("music_app") == "spotify"

	async def set_music_app(self, which: str) -> dict:
		which = "spotify" if "spotify" in which.lower() else "youtube"
		self.a.store.set_setting("music_app", which)
		return {"ok": True, "say": f"Songs will play on {'Spotify' if which == 'spotify' else 'YouTube'}."}

	async def _session(self) -> dict:
		try:
			status = await self.a.desktop.call("media.status")
		except DesktopError:
			return {}
		return next((s for s in status.get("sessions") or [] if "spotify" in str(s.get("app", "")).lower()), {})

	async def _window(self) -> dict | None:
		windows = (await self.a.desktop.call("windows.list")).get("windows", [])
		return next((w for w in windows if w["process"].lower() == "spotify"), None)

	async def _elements(self, hwnd: int) -> list[dict]:
		try:
			return (await self.a.desktop.call("ui.snapshot", timeout=20, hwnd=hwnd, max=1200)).get("elements", [])
		except DesktopError:
			return []

	async def play(self, query: str) -> dict:
		async with self.a.busy("Finding it on Spotify"):
			playlist = PLAYLIST.match(query)
			window = await self._window()
			if playlist and window:
				result = await self._play_playlist(window["hwnd"], playlist.group("n"))
				if result:
					return result
			before = await self._session()
			await self.a.desktop.call("open.uri", timeout=20, uri=f"spotify:search:{quote(query)}")
			deadline, choice, steady = time.monotonic() + 18, None, ""
			while time.monotonic() < deadline:
				await asyncio.sleep(0.5)
				window = window or await self._window()
				found = best_track(query, await self._elements(window["hwnd"])) if window else None
				if found and found[1] == steady:  # the same answer twice: the page has settled
					choice = found
					break
				steady = found[1] if found else ""
			if choice is None:
				return {"ok": False, "say": "Spotify isn't installed or didn't open." if window is None else f"Spotify didn't list a clear match for {query}."}
			await self.a.desktop.call("ui.act", timeout=20, ref=choice[0]["ref"], action="click")
			return await self._confirm(choice[1], before)

	async def _play_playlist(self, hwnd: int, name: str) -> dict | None:
		wanted = _words(name)
		entry = next((e for e in await self._elements(hwnd) if e["role"] == "button" and " playlist •" in e["name"].lower() and wanted <= _words(e["name"].lower().split(" playlist •")[0])), None)
		if entry is None:
			return None
		title = re.split(r" playlist •", entry["name"], flags=re.I)[0]
		before = await self._session()
		await self.a.desktop.call("ui.act", timeout=20, ref=entry["ref"], action="click")
		for _ in range(16):
			await asyncio.sleep(0.4)
			play = next((e for e in await self._elements(hwnd) if e["role"] == "button" and e["name"].lower() == f"play {title.lower()}"), None)
			if play:
				await self.a.desktop.call("ui.act", timeout=20, ref=play["ref"], action="click")
				result = await self._confirm("", before)
				return {**result, "say": f"Playing your {title} playlist." if result["ok"] else result["say"]}
		return {"ok": False, "say": f"I opened {title}, but I couldn't start it."}

	async def _confirm(self, label: str, before: dict) -> dict:
		deadline, title = time.monotonic() + 9, _words(label.split(" by ")[0])
		while time.monotonic() < deadline:
			await asyncio.sleep(0.4)
			now = await self._session()
			if now.get("status") == "playing" and (title & _words(now.get("title") or "") if title else now.get("title") != before.get("title") or before.get("status") != "playing"):
				said = f"{now['title']}{' by ' + now['artist'] if now.get('artist') else ''}"
				return {"ok": True, "say": f"Playing {said}.", "title": said, "verified": "Windows reports it playing"}
		return {"ok": False, "say": f"I pressed play on {label or 'it'}, but Spotify hasn't started. Free accounts can have an ad first, or it may be playing on another device."}


ROUTES = [
	(re.compile(r"^(?:play|put on) (?P<q>.+?) (?:on|in|from|with|using) (?:my )?spotify$|^(?:open )?spotify(?: and)? play (?P<q2>.+)$|^open spotify and play (?P<q3>.+)$|^spotify (?:मा|ma) (?P<q4>.+?) (?:बजाऊ|बजाउ|bajau|play गर)$"), lambda m: ("play_music", {"query": m.group("q") or m.group("q2") or m.group("q3") or m.group("q4"), "app": "spotify"})),
	(re.compile(r"^(?:always )?(?:play (?:my )?(?:music|songs|everything)|use) (?:on |in |with )?(?P<a>spotify|youtube)(?: for (?:my )?(?:music|songs))?(?: (?:by default|from now on|always))?$"), lambda m: ("set_music_app", {"which": m.group("a")})),
	(re.compile(r"^play (?P<q>my .+? playlist)$"), lambda m: ("play_music", {"query": m.group("q"), "app": "spotify"})),
]
