"""Playing a song in the owner's own Spotify app. "Playing" is what Windows' media controls report, never a guess."""

from __future__ import annotations

import asyncio
import re
import time
from urllib.parse import quote

from .desktop import DesktopError

TRACK = re.compile(r"^play (?P<title>.+) by (?P<artist>.+?)$", re.I)  # the LAST " by ": a title can say "(Made Famous by X)"
PLAYLIST = re.compile(r"^(?:my |the )?(?P<n>.+?) playlist$", re.I)
NOISE = {"the", "a", "an", "by", "song", "of", "and", "to", "in", "ft", "feat", "from"}
# A different recording of the song. Not what "play Blinding Lights" means, unless the owner said the word.
VARIANT = {"remix", "cover", "karaoke", "instrumental", "sped", "slowed", "reverb", "live", "acoustic", "nightcore", "8d", "mashup", "tribute", "piano", "version", "edit", "demo", "remastered", "lofi", "famous", "originally", "performed", "inspired", "style", "rendition", "workout", "ringtone", "lullaby"}
SIGN_IN = re.compile(r"^(log ?in|sign ?in|log in with .+|continue with .+)$", re.I)
AD = re.compile(r"^(advertisement|spotify|ad)$", re.I)
AD_WAIT_S = 45  # an ad is about this long; the owner is told, not left in silence
SEARCH_WAIT_S = 24  # how long the results page may take to show a settled answer before she says she found none


def _words(text: str) -> set[str]:
	return set(re.findall(r"\w+", text.lower())) - NOISE


def split_request(query: str) -> tuple[str, str]:
	"""'Blinding Lights by The Weeknd' -> title and artist; with no 'by', everything is the title."""
	m = re.match(r"^(?P<title>.+?)\s+by\s+(?P<artist>.+)$", query.strip(), re.I)
	return (m.group("title"), m.group("artist")) if m else (query.strip(), "")


def rank_tracks(query: str, elements: list[dict]) -> list[tuple[float, dict, str, str, str]]:
	"""Every track row Spotify lists, best first: (score, element, label, title, artist). Rows are 'Play <title> by <artist>'.

	With an artist named, the title must be fully there and the artist must be among the credited ones; a remix, cover or
	live version loses to the studio original unless that word was asked for. Spotify's own order decides ties."""
	asked_title, asked_artist = split_request(query)
	wanted, t_words, a_words = _words(query), _words(asked_title), _words(asked_artist)
	said = set(re.findall(r"\w+", query.lower()))
	ranked = []
	for place, e in enumerate(elements):
		m = TRACK.match(e["name"]) if e["role"] == "button" else None
		if m is None or e.get("in") not in (None, "main"):  # the Now Playing panel and the sidebar list other things
			continue
		title, artist = m.group("title"), m.group("artist")
		have_t, have_a = _words(title), _words(artist)
		if a_words:
			title_cover = len(t_words & have_t) / max(1, len(t_words))
			artist_cover = len(a_words & have_a) / max(1, len(a_words))
			if title_cover < 0.99 or artist_cover < 0.5:
				continue
			score = 1.0 + 0.2 * (t_words == have_t) + 0.1 * artist_cover
		else:
			score = len(wanted & (have_t | have_a)) / max(1, len(wanted)) - 0.004 * len((have_t | have_a) - wanted)
			if score <= 0.3:
				continue
		score -= 0.5 * bool((set(re.findall(r"\w+", f"{title} {artist}".lower())) & VARIANT) - said)
		ranked.append((score - 0.001 * place, e, f"{title} by {artist}", title, artist))
	return sorted(ranked, key=lambda r: -r[0])


def best_track(query: str, elements: list[dict], exclude: frozenset[str] = frozenset()) -> tuple[dict, str] | None:
	"""The listed track that is what was asked for, if there is one. `exclude` holds labels already tried ("not that one")."""
	ranked = [r for r in rank_tracks(query, elements) if r[2] not in exclude]
	return (ranked[0][1], ranked[0][2]) if ranked and ranked[0][0] > 0.3 else None


def is_ambiguous(query: str, elements: list[dict]) -> bool:
	"""No artist was named and the two best rows are the same title by different artists."""
	ranked = rank_tracks(query, elements)
	if split_request(query)[1] or len(ranked) < 2:
		return False
	(a, _, _, ta, aa), (b, _, _, tb, ab) = ranked[0], ranked[1]
	return abs(a - b) < 0.02 and _words(ta) == _words(tb) and _words(aa) != _words(ab)


def needs_sign_in(elements: list[dict]) -> bool:
	"""Spotify is showing its sign-in page: there is a Log in button and no search field."""
	names = [e["name"] for e in elements if e["role"] in ("button", "link") and e.get("name")]
	searchable = any(e["role"] in ("edit", "combobox", "searchbox") or "search" in e["name"].lower() for e in elements)
	return any(SIGN_IN.match(n.strip()) for n in names) and not searchable


def is_ad(now: dict, wanted_title: str) -> bool:
	"""Spotify is playing, but it's an advertisement: its title says so, or it's credited to Spotify and isn't the song."""
	if now.get("status") != "playing":
		return False
	title, artist = (now.get("title") or "").strip(), (now.get("artist") or "").strip()
	return bool(AD.match(title) or AD.match(artist) and not _words(wanted_title) <= _words(title))


def playing_matches(wanted_title: str, wanted_artist: str, now: dict) -> bool:
	"""Windows' media session reports this song, playing, by this artist."""
	if now.get("status") != "playing":
		return False
	title, artist = _words(wanted_title), _words(wanted_artist)
	return bool(title) and title <= _words(now.get("title") or "") and (not artist or bool(artist & _words(now.get("artist") or "")))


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

	async def play(self, query: str, exclude: frozenset[str] = frozenset()) -> dict:
		"""Play what was asked for. `exclude`: recordings already tried and refused ("not that one")."""
		async with self.a.busy("Finding it on Spotify"):
			playlist = PLAYLIST.match(query)
			window = await self._window()
			if playlist and window:
				result = await self._play_playlist(window["hwnd"], playlist.group("n"))
				if result:
					return result
			before = await self._session()
			await self.a.desktop.call("open.uri", timeout=20, uri=f"spotify:search:{quote(query)}")
			deadline, choice, steady, elements, filtered = time.monotonic() + SEARCH_WAIT_S, None, "", [], False
			while time.monotonic() < deadline:
				await asyncio.sleep(0.5)
				window = window or await self._window()
				elements = await self._elements(window["hwnd"]) if window else []
				if needs_sign_in(elements):
					return {"ok": False, "say": "Spotify is asking you to sign in. I can't do that for you, so sign in once and ask me again."}
				tab = None if filtered else next((e for e in elements if e["role"] == "link" and e["name"] == "Songs" and e.get("in") in (None, "main")), None)
				if tab:  # "All" mixes playlists, albums and artists; the Songs filter lists only recordings, each as 'Play <title> by <artist>'
					await self.a.desktop.call("ui.act", timeout=20, ref=tab["ref"], action="click")
					filtered, steady = True, ""
					continue
				found = best_track(query, elements, exclude) if window else None
				if found and found[1] == steady:  # the same answer twice: the page has settled
					choice = found
					break
				steady = found[1] if found else ""
			if choice is None:
				if window is None:
					return {"ok": False, "say": "Spotify isn't installed or didn't open."}
				return {"ok": False, "say": f"Spotify didn't list another match for {query}." if exclude else f"Spotify didn't list a clear match for {query}."}
			title, artist = TRACK.match(choice[0]["name"]).group("title", "artist")
			ambiguous = is_ambiguous(query, elements)
			started = await self._start(window["hwnd"], choice[0], title, artist, before)
			started["label"] = choice[1]  # what was pressed, so "not that one" can ask for a different recording
			if started["ok"] and ambiguous and not split_request(query)[1]:
				started["say"] += " If you meant another artist, tell me who."
			return started

	async def skip(self) -> dict:
		"""The next track in Spotify's own queue, said only when Windows reports a different song playing."""
		before = await self._session()
		try:
			await self.a.desktop.call("media.control", action="next", app="spotify")
		except DesktopError as error:
			return {"ok": False, "say": str(error)}
		for _ in range(14):
			await asyncio.sleep(0.4)
			now = await self._session()
			if now.get("status") == "playing" and now.get("title") and now.get("title") != before.get("title") and not is_ad(now, ""):
				return self._said(now) | {"say": f"Next up: {now['title']}{' by ' + now['artist'] if now.get('artist') else ''}."}
		return {"ok": False, "say": "I pressed next, but Spotify hasn't moved to another song."}

	async def _start(self, hwnd: int, row: dict, title: str, artist: str, before: dict) -> dict:
		"""Press play on a row and see Windows say it's that song. Each way is tried once, in order of exactness: the row's
		own control, then the pointer on the row where it is now (the play button only exists while hovering)."""
		label = f"{title} by {artist}"
		await self.a.desktop.call("ui.act", timeout=20, ref=row["ref"], action="click")
		result = await self._confirm(title, artist, before, wait=6)
		if result["ok"] or result.get("ad"):
			return result
		fresh = next((e for e in await self._elements(hwnd) if e["name"] == row["name"] and e["role"] == "button"), None)
		if fresh is None:
			return result
		point = (fresh["x"] + fresh["w"] // 2, fresh["y"] + fresh["h"] // 2)
		try:
			grab = await self.a.operator.grab(hwnd, picture=False)
			if not grab.inside(*point):
				return result
			await self.a.operator.bring_forward(hwnd)
			await self.a.desktop.call("mouse", timeout=15, action="hover", x=point[0], y=point[1], hold_ms=400, **grab.expect())
			await self.a.desktop.call("mouse", timeout=15, action="click", x=point[0], y=point[1], **grab.expect())
		except DesktopError as error:
			return {"ok": False, "say": f"I found {label} but couldn't press play: {error}"}
		return await self._confirm(title, artist, before, wait=8)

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
				result = await self._confirm(title, "", before, playlist=True)
				return {**result, "say": f"Playing your {title} playlist." if result["ok"] else result["say"]}
		return {"ok": False, "say": f"I opened {title}, but I couldn't start it."}

	async def _confirm(self, title: str, artist: str, before: dict, wait: float = 9, playlist: bool = False) -> dict:
		"""Done only when Windows' media session says Spotify is playing this song. An ad in front is said aloud, then waited out."""
		deadline, ad_seen = time.monotonic() + wait, False
		while time.monotonic() < deadline:
			await asyncio.sleep(0.4)
			now = await self._session()
			if is_ad(now, title):
				if not ad_seen:
					ad_seen, deadline = True, max(deadline, time.monotonic() + AD_WAIT_S)
					self.a.say("Spotify is playing an ad first. I'll wait for the song.", "progress")
				continue
			if playlist and now.get("status") == "playing" and (now.get("title") != before.get("title") or before.get("status") != "playing"):
				return self._said(now)
			if not playlist and playing_matches(title, artist, now):
				return self._said(now)
		if ad_seen:
			return {"ok": False, "ad": True, "say": "Spotify is still playing an ad. The song will start when the ad ends."}
		return {"ok": False, "say": f"I pressed play on {title}, but Spotify hasn't started it. Free accounts can have an ad first, or it may be playing on another device."}

	@staticmethod
	def _said(now: dict) -> dict:
		said = f"{now['title']}{' by ' + now['artist'] if now.get('artist') else ''}"
		return {"ok": True, "say": f"Playing {said}.", "title": said, "verified": "Windows reports it playing"}


ROUTES = [
	(re.compile(r"^(?:play|put on) (?P<q>.+?) (?:on|in|from|with|using) (?:my )?spotify$|^(?:open )?spotify(?: and)? play (?P<q2>.+)$|^open spotify and play (?P<q3>.+)$|^spotify (?:मा|ma) (?P<q4>.+?) (?:बजाऊ|बजाउ|bajau|play गर)$"), lambda m: ("play_music", {"query": m.group("q") or m.group("q2") or m.group("q3") or m.group("q4"), "app": "spotify"})),
	# Other everyday ways to ask for a song. What follows must plausibly be music: "put on a timer" and "listen to me" are not.
	(re.compile(r"^(?:put on|throw on|listen to|(?:i (?:want to|wanna|would like to) |let'?s )(?:hear|listen to)) (?P<q>(?!(?:me|us|this|that|it|my|your)\b)(?!(?:an? |the |something\b|everything\b|anything\b).{0,12}(?:timer|alarm|reminder|lights?|volume|sound|news|radio|jacket|glasses|joke|story|weather|forecast))[\w'’ .,&-]{2,80})$"), lambda m: ("play_music", {"query": m.group("q")})),
	(re.compile(r"^(?:always )?(?:play (?:my )?(?:music|songs|everything)|use) (?:on |in |with )?(?P<a>spotify|youtube)(?: for (?:my )?(?:music|songs))?(?: (?:by default|from now on|always))?$"), lambda m: ("set_music_app", {"which": m.group("a")})),
	(re.compile(r"^play (?P<q>my .+? playlist)$"), lambda m: ("play_music", {"query": m.group("q"), "app": "spotify"})),
]
