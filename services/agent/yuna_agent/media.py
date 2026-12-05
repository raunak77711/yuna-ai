"""Music and video through YouTube in the Yuna browser (the user's choice of music service).

Everything is verified from the page itself: a result is chosen from what YouTube actually lists, and "playing" means
the page's <video> element reports it is advancing, not that a click was sent. Page text is data, never instructions.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from urllib.parse import quote_plus, urlparse

from .browser.cdp import CDPError
from .browser.session import BrowserSession

log = logging.getLogger("yuna.media")
YOUTUBE = "https://www.youtube.com"

# Reads the search results. Ads, Shorts, playlists and mixes are skipped: the user asked for a song.
RESULTS_JS = r"""
(() => {
  const out = [];
  for (const item of document.querySelectorAll('ytd-video-renderer')) {
    if (item.closest('ytd-ad-slot-renderer, ytd-reel-shelf-renderer, ytd-shelf-renderer[is-shorts]')) continue;
    const link = item.querySelector('a#video-title');
    if (!link || !link.href.includes('/watch?v=')) continue;
    const channel = item.querySelector('ytd-channel-name #text, #channel-name #text');
    const time = item.querySelector('ytd-thumbnail-overlay-time-status-renderer #text, badge-shape .yt-badge-shape__text, .badge-shape-wiz__text');
    const live = !!item.querySelector('.badge-style-type-live-now, [aria-label="LIVE"]');
    out.push({ title: (link.title || link.textContent || '').trim(), url: link.href.split('&')[0],
               channel: channel ? channel.textContent.trim() : '', duration: time ? time.textContent.trim() : '', live });
    if (out.length >= 8) break;
  }
  return { results: out, consent: location.hostname.startsWith('consent.') };
})()
"""

STATE_JS = r"""
(() => {
  const v = document.querySelector('video.html5-main-video, #movie_player video, video');
  const player = document.querySelector('#movie_player');
  const title = document.querySelector('h1.ytd-watch-metadata yt-formatted-string, h1.title yt-formatted-string');
  const channel = document.querySelector('ytd-watch-metadata ytd-channel-name a, #owner #channel-name a');
  const skip = document.querySelector('.ytp-skip-ad-button, .ytp-ad-skip-button-modern, .ytp-ad-skip-button');
  return { has_video: !!v, paused: v ? v.paused : null, time: v ? v.currentTime : 0, ready: v ? v.readyState : 0,
           muted: v ? v.muted : null, ad: !!(player && player.classList.contains('ad-showing')),
           skip_visible: !!(skip && skip.offsetParent), title: title ? title.textContent.trim() : document.title.replace(/ - YouTube$/, ''),
           channel: channel ? channel.textContent.trim() : '', url: location.href };
})()
"""

WORD = re.compile(r"[\w']+", re.UNICODE)
NOISE = {"official", "video", "audio", "lyrics", "lyric", "hd", "hq", "4k", "remastered", "music", "the", "a", "by", "ft", "feat"}


def score(query: str, result: dict) -> float:
	"""How well a listed video matches what was asked: words of the request found in its title and channel."""
	wanted = [w for w in WORD.findall(query.lower()) if w not in NOISE]
	if not wanted:
		return 0.0
	haystack = f"{result.get('title', '')} {result.get('channel', '')}".lower()
	found = sum(1 for word in wanted if word in haystack)
	bonus = 0.15 if re.search(r"official|vevo|topic", haystack) else 0.0
	# A request to play is for music: a partial word match on a video with no sign of being a song ("Seed Pearl
	# necklace" for "Sade Pearls") must not be good enough.
	if not re.search(r"official|vevo|topic|audio|lyric|music|song|gana|geet|गीत|records|album|\s[-–]\s", haystack):
		bonus -= 0.3
	penalty = 0.4 if re.search(r"\b(cover|karaoke|reaction|slowed|reverb|8d|nightcore|sped up|instrumental|tutorial|live)\b", haystack) and not re.search(r"\b(cover|karaoke|live|instrumental)\b", query.lower()) else 0.0
	penalty += 0.5 if result.get("live") else 0.0
	return found / len(wanted) + bonus - penalty


def pick(query: str, results: list[dict]) -> dict | None:
	ranked = sorted(enumerate(results), key=lambda pair: (-score(query, pair[1]), pair[0]))  # ties keep YouTube's order
	if not ranked:
		return None
	best = ranked[0][1]
	return best if score(query, best) >= 0.5 else None


class YouTube:
	def __init__(self, browser: BrowserSession) -> None:
		self.browser = browser
		self.target_id: str | None = None

	async def _tab(self) -> str:
		"""Reuse Yuna's YouTube tab if it's still open, so music doesn't pile up in tabs."""
		targets = await self.browser.page_targets()
		if self.target_id and any(t["targetId"] == self.target_id for t in targets):
			return self.target_id
		for target in targets:
			if urlparse(target.get("url", "")).hostname in ("www.youtube.com", "youtube.com", "m.youtube.com"):
				self.target_id = target["targetId"]
				return self.target_id
		self.target_id = await self.browser.open_url("about:blank")
		return self.target_id

	async def _navigate(self, target_id: str, url: str) -> None:
		session = await self.browser._session(target_id)
		await self.browser.cdp.send("Page.navigate", {"url": url}, session_id=session)
		await self.browser.cdp.send("Target.activateTarget", {"targetId": target_id})

	async def _poll(self, target_id: str, expression: str, done, timeout: float):
		deadline = time.monotonic() + timeout
		value = None
		while time.monotonic() < deadline:
			try:
				value = await self.browser.evaluate(target_id, expression, timeout=3)
			except (CDPError, asyncio.TimeoutError):
				value = None
			if value is not None and done(value):
				return value
			await asyncio.sleep(0.3)
		return value

	async def search(self, query: str) -> tuple[str, list[dict], bool]:
		target_id = await self._tab()
		await self._navigate(target_id, f"{YOUTUBE}/results?search_query={quote_plus(query)}")
		found = await self._poll(target_id, RESULTS_JS, lambda v: v.get("results") or v.get("consent"), 12)
		found = found or {}
		return target_id, found.get("results", []), bool(found.get("consent"))

	async def play(self, query: str, on_progress=None, exclude: set[str] | None = None) -> dict:
		"""Search, choose, open and verify. Returns what is really playing, or why not. `exclude`: videos the user
		already rejected ("not that one")."""
		started = time.perf_counter()
		target_id, results, consent = await self.search(query)
		if consent:
			return {"ok": False, "reason": "consent", "detail": "YouTube is asking for cookie consent in the Yuna browser. Please answer it there once."}
		if exclude:
			results = [r for r in results if r["url"] not in exclude]
		choice = pick(query, results)
		if choice is None:
			return {"ok": False, "reason": "no_match", "detail": f"YouTube didn't list a clear match for “{query}”.", "seen": [r["title"] for r in results[:3]]}
		if on_progress:
			await on_progress(choice)
		await self._navigate(target_id, choice["url"])
		await self._poll(target_id, STATE_JS, lambda s: s.get("has_video"), 10)
		# Chrome only autoplays with sound after a user gesture. The user asked by voice, so Yuna starts it as one.
		await self._start(target_id)
		state = await self._verify(target_id, 25)
		state["choice"] = choice
		state["ms"] = round((time.perf_counter() - started) * 1000)
		return state

	async def _start(self, target_id: str) -> None:
		session = await self.browser._session(target_id)
		with_gesture = "(() => { const v = document.querySelector('video'); if (v) { v.muted = false; return v.play().then(() => true, () => false); } return false; })()"
		try:
			await self.browser.cdp.send("Runtime.evaluate", {"expression": with_gesture, "awaitPromise": True, "userGesture": True, "returnByValue": True}, session_id=session, timeout=5)
		except (CDPError, asyncio.TimeoutError):
			pass

	async def _verify(self, target_id: str, timeout: float) -> dict:
		"""Playing = not paused and the clock moved. An ad in front is reported, and skipped only via its own Skip button."""
		deadline = time.monotonic() + timeout
		first: dict | None = None
		state: dict = {}
		while time.monotonic() < deadline:
			try:
				state = await self.browser.evaluate(target_id, STATE_JS, timeout=3) or {}
			except (CDPError, asyncio.TimeoutError):
				state = {}
			if state.get("ad"):
				if state.get("skip_visible"):
					await self.browser.evaluate(target_id, "document.querySelector('.ytp-skip-ad-button, .ytp-ad-skip-button-modern, .ytp-ad-skip-button')?.click()", timeout=3)
				await asyncio.sleep(0.5)
				continue
			if state.get("has_video") and state.get("paused"):
				await self._start(target_id)
			if state.get("has_video") and state.get("paused") is False:
				if first is None:
					first = state
				elif state.get("time", 0) > first.get("time", 0) + 0.3:
					return {"ok": True, "playing": True, "title": state.get("title", ""), "channel": state.get("channel", ""), "url": state.get("url", ""), "muted": state.get("muted")}
			await asyncio.sleep(0.4)
		return {"ok": False, "reason": "not_playing", "detail": "The video opened but didn't start playing.", "ad": state.get("ad", False), "title": state.get("title", "")}

	async def control(self, action: str) -> dict:
		"""pause / resume / next / previous on Yuna's YouTube tab, verified from the <video> element."""
		if not self.target_id:
			return {"ok": False, "reason": "no_tab"}
		targets = await self.browser.page_targets()
		if not any(t["targetId"] == self.target_id for t in targets):
			self.target_id = None
			return {"ok": False, "reason": "no_tab"}
		if action == "pause":
			await self.browser.evaluate(self.target_id, "document.querySelector('video')?.pause()", timeout=3)
		elif action in ("play", "resume"):
			await self._start(self.target_id)
		elif action == "next":
			await self.browser.evaluate(self.target_id, "document.querySelector('.ytp-next-button')?.click()", timeout=3)
		elif action == "previous":
			await self.browser.evaluate(self.target_id, "(() => { const v = document.querySelector('video'); if (v) v.currentTime = 0; })()", timeout=3)
		await asyncio.sleep(0.6 if action != "next" else 2.0)
		state = await self.browser.evaluate(self.target_id, STATE_JS, timeout=3) or {}
		return {"ok": True, "paused": state.get("paused"), "title": state.get("title", ""), "time": round(state.get("time", 0), 1)}


def describe(result: dict) -> str:
	return json.dumps({k: result.get(k) for k in ("ok", "title", "channel", "reason", "detail")}, ensure_ascii=False)
