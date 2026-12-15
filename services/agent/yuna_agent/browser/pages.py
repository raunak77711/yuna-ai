"""Page-level tools on the Yuna browser (its own managed profile, never the owner's): tabs, scrolling, finding text,
the page's structure, and the main article. All reading is done with fixed scripts below; nothing a page contains is ever
executed as an instruction, and nothing here clicks, submits or types.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from urllib.parse import urlparse

from .cdp import CDPError
from .session import BrowserSession

# Main-content extraction, in the spirit of reader modes: drop chrome (nav, header, footer, aside, ads, cookie banners,
# share bars, comments), pick the container with the most paragraph text, and return its headings and paragraphs.
ARTICLE_JS = r"""
(() => {
  const junk = /(^|[\s_-])(nav|menu|header|footer|sidebar|aside|advert|ads?|sponsor|promo|cookie|consent|banner|share|social|comment|related|recommend|newsletter|subscribe|breadcrumb|popup|modal)([\s_-]|$)/i;
  const hidden = (el) => { const s = getComputedStyle(el); return s.display === 'none' || s.visibility === 'hidden'; };
  const skip = (el) => el.closest('nav,header,footer,aside,form,[role=navigation],[role=banner],[role=contentinfo],[role=complementary],[aria-hidden=true]')
      || [...ancestors(el)].some((a) => junk.test(a.id || '') || junk.test(typeof a.className === 'string' ? a.className : ''));
  function* ancestors(el) { for (let a = el; a && a !== document.body; a = a.parentElement) yield a; }
  const score = new Map();
  for (const p of document.querySelectorAll('p')) {
    const text = p.innerText.trim();
    if (text.length < 40 || hidden(p) || skip(p)) continue;
    const parent = p.parentElement; if (!parent) continue;
    score.set(parent, (score.get(parent) || 0) + text.length);
    const grand = parent.parentElement; if (grand) score.set(grand, (score.get(grand) || 0) + text.length / 2);
  }
  const preferred = document.querySelector('article, main, [role=main]');
  let best = null, bestScore = 0;
  for (const [el, s] of score) if (s > bestScore) { best = el; bestScore = s; }
  if (preferred && (!best || preferred.contains(best)) && (score.get(preferred) || 0) * 3 >= bestScore) best = preferred;
  if (!best) return { title: document.title, blocks: [], url: location.href };
  const blocks = [];
  for (const el of best.querySelectorAll('h1,h2,h3,h4,p,li,blockquote,pre')) {
    if (hidden(el) || skip(el)) continue;
    if (el.tagName === 'LI' && el.closest('p')) continue;
    const text = el.innerText.replace(/\s+/g, ' ').trim();
    if (!text) continue;
    if (/^H[1-4]$/.test(el.tagName)) blocks.push({ type: 'h', text });
    else if (text.length >= 25 || el.tagName === 'LI') blocks.push({ type: 'p', text });
  }
  const h1 = document.querySelector('h1');
  return { title: (h1 && h1.innerText.trim()) || document.title, blocks: blocks.slice(0, 1500), url: location.href };
})()
"""

# What's on the page, by role and accessible name: for "what can I do here" and for choosing an element by name rather
# than by guessing coordinates.
STRUCTURE_JS = r"""
(() => {
  const name = (el) => (el.getAttribute('aria-label') || el.innerText || el.value || el.title || el.placeholder || el.alt || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const visible = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const pick = (selector, max) => [...document.querySelectorAll(selector)].filter(visible).map(name).filter(Boolean).slice(0, max);
  return {
    title: document.title, url: location.href,
    headings: pick('h1,h2,h3', 12),
    buttons: pick('button,[role=button],input[type=submit],input[type=button]', 25),
    links: pick('a[href]', 25),
    inputs: [...document.querySelectorAll('input:not([type=hidden]),textarea,select')].filter(visible).map((el) => {
      const label = (el.labels && el.labels[0] && el.labels[0].innerText) || el.getAttribute('aria-label') || el.placeholder || el.name || '';
      return { label: label.replace(/\s+/g, ' ').trim().slice(0, 60), type: el.type || el.tagName.toLowerCase() };
    }).slice(0, 25),
    forms: document.forms.length,
  };
})()
"""

VISIBLE_TEXT_JS = r"""
(() => {
  const out = []; const h = innerHeight;
  for (const el of document.querySelectorAll('h1,h2,h3,p,li,td,blockquote,figcaption,label,button,a')) {
    const r = el.getBoundingClientRect();
    if (r.bottom < 0 || r.top > h || r.height === 0) continue;
    if (el.closest('nav,footer,[aria-hidden=true]')) continue;
    if ([...el.children].some((c) => /^(P|LI|H1|H2|H3)$/.test(c.tagName))) continue;
    const t = el.innerText.replace(/\s+/g, ' ').trim(); if (t) out.push(t);
  }
  return [...new Set(out)].join('\n').slice(0, 8000);
})()
"""


class BrowserPages:
	def __init__(self, browser: BrowserSession) -> None:
		self.browser = browser

	async def tabs(self) -> list[dict]:
		targets = await self.browser.page_targets()
		return [{"number": i + 1, "id": t["targetId"], "title": t.get("title", "")[:120], "url": t.get("url", "")} for i, t in enumerate(targets)]

	def _window(self, target_id: str):
		"""The window side of surfaces.py when the target is a window rather than a tab, else None."""
		return self.browser.windows if str(target_id).startswith("win:") else None

	async def current(self, preferred: str | None = None) -> dict | None:
		targets = await self.browser.page_targets()
		if preferred and any(t["targetId"] == preferred for t in targets):
			return next(t for t in targets if t["targetId"] == preferred)
		return await self.browser.focused_target()

	async def open(self, url: str, reuse: str | None = None, timeout: float = 20) -> str:
		"""Open a web page (http/https only) in the Yuna browser, bring it to the front and wait until it has loaded."""
		if urlparse(url).scheme not in ("http", "https"):
			raise ValueError("only web pages can be opened")
		targets = await self.browser.page_targets()
		if reuse and any(t["targetId"] == reuse for t in targets):
			target_id = reuse
			session = await self.browser._session(target_id)
			await self.browser.cdp.send("Page.navigate", {"url": url}, session_id=session)
		else:
			target_id = await self.browser.open_url(url)
		await self.browser.cdp.send("Target.activateTarget", {"targetId": target_id})
		await self.wait_loaded(target_id, timeout)
		return target_id

	async def wait_loaded(self, target_id: str, timeout: float = 20) -> bool:
		deadline = time.monotonic() + timeout
		await asyncio.sleep(0.3)
		if windows := self._window(target_id):
			last = None
			while time.monotonic() < deadline:  # a window is ready when two looks agree
				look = (await windows.look(target_id)).signature
				if look == last:
					return True
				last = look
				await asyncio.sleep(0.25)
			return False
		while time.monotonic() < deadline:
			try:
				if await self.browser.evaluate(target_id, "document.readyState", timeout=3) == "complete":
					return True
			except (CDPError, asyncio.TimeoutError):
				pass
			await asyncio.sleep(0.25)
		return False

	async def activate(self, target_id: str) -> None:
		if windows := self._window(target_id):
			await windows.desktop.call("windows.focus", hwnd=int(target_id[4:]))
			return
		await self.browser.cdp.send("Target.activateTarget", {"targetId": target_id})

	async def close(self, target_id: str) -> bool:
		if windows := self._window(target_id):
			before = await windows.look(target_id)
			await windows.press_key(target_id, "close_tab")
			await asyncio.sleep(0.4)
			try:
				return (await windows.look(target_id)).signature != before.signature
			except CDPError:
				return True  # it was the last tab, so the window closed with it
		await self.browser.ensure_connected()
		result = await self.browser.cdp.send("Target.closeTarget", {"targetId": target_id})
		await asyncio.sleep(0.2)
		still_open = any(t["targetId"] == target_id for t in await self.browser.page_targets())
		return bool(result.get("success", True)) and not still_open

	async def scroll(self, target_id: str, direction: str) -> dict:
		if windows := self._window(target_id):
			await windows.press_key(target_id, {"down": "page_down", "up": "page_up", "top": "document_start", "bottom": "document_end"}[direction])
			return {}
		amount = {"down": "innerHeight*0.85", "up": "-innerHeight*0.85", "top": "-document.body.scrollHeight", "bottom": "document.body.scrollHeight"}[direction]
		return await self.browser.evaluate(target_id, f"(() => {{ const before = scrollY; scrollBy({{top: {amount}, behavior: 'instant'}}); return {{before, after: scrollY, height: document.body.scrollHeight}}; }})()")

	async def find(self, target_id: str, text: str) -> dict:
		if windows := self._window(target_id):
			body = " ".join((await windows.look(target_id)).texts).lower()
			return {"count": body.count(text.lower()), "highlighted": False}
		needle = json.dumps(text[:200])
		return await self.browser.evaluate(
			target_id,
			f"(() => {{ const n = {needle}.toLowerCase(); const body = document.body.innerText.toLowerCase(); let count = 0, i = -1;"
			f" while ((i = body.indexOf(n, i + 1)) !== -1 && count < 999) count++;"
			f" const found = count > 0 && window.find({needle}, false, false, true); return {{count, highlighted: !!found}}; }})()",
		)

	async def structure(self, target_id: str) -> dict:
		if windows := self._window(target_id):
			page = await windows.page_map(target_id)
			return {"title": page["title"], "url": page["url"], "headings": page["headings"], "buttons": [e["name"] for e in page["elements"] if e["role"] == "button"], "inputs": [{"label": e["name"], "type": e.get("type", "")} for e in page["elements"] if e["role"] in ("textbox", "combobox")], "forms": 0}
		return await self.browser.evaluate(target_id, STRUCTURE_JS, timeout=8)

	async def article(self, target_id: str) -> dict:
		if windows := self._window(target_id):
			return await windows.text_blocks(target_id)
		return await self.browser.evaluate(target_id, ARTICLE_JS, timeout=10)

	async def visible_text(self, target_id: str) -> str:
		if windows := self._window(target_id):
			look = await windows.look(target_id)
			return "\n".join(dict.fromkeys(e["name"] for e in look.elements if e["role"] in ("text", "link", "button") and e["name"] and not e.get("offscreen")))[:8000]
		return str(await self.browser.evaluate(target_id, VISIBLE_TEXT_JS, timeout=6) or "")


def host(url: str) -> str:
	return re.sub(r"^www\.", "", urlparse(url).hostname or "")
