"""Signing in with a saved account. The password never comes here: Windows Credential Manager holds it, and yuna-winhost
writes it straight into the page's own password box after checking the page's real address (native/winhost/Credentials.cs).
This side only knows which sites have a saved sign-in, the account name of each, and what the owner calls it ("work").

Codes, passkeys, CAPTCHAs and security checks are always the owner's to do.
"""

from __future__ import annotations

import asyncio
import re
import time

from . import intents
from .browser.cdp import CDPError
from .browser.pages import host
from .contracts import ActionKind
from .surfaces import is_window

USERNAME = re.compile(r"e-?mail|user ?name|user id|phone|login|account|identifier", re.I)
ENTER = re.compile(r"^(sign ?in|log ?in|login|continue|next|submit)$", re.I)


def same_site(page: str, saved: str) -> bool:
	return page == saved or page.endswith("." + saved)


class AccountSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant

	def _book(self) -> dict:
		"""{site: {"preferred": account, "names": {nickname: account}}} — encrypted at rest."""
		return self.a.store.setting("accounts", private=True) or {}

	async def saved(self, site: str = "") -> list[dict]:
		return (await self.a.desktop.call("accounts.list", **({"site": site} if site else {}))).get("accounts", [])

	# ------------------------------------------------------------------ managing them by voice

	async def list_accounts(self) -> dict:
		accounts = await self.saved()
		if not accounts:
			return {"ok": True, "say": "You have no saved sign-ins. Open a website and say save my sign-in for this site."}
		return {"ok": True, "private": True, "say": f"Saved sign-ins: {'; '.join(a['account'] + ' on ' + a['site'] for a in accounts[:10])}."}

	async def save_account(self, site: str = "", nickname: str = "") -> dict:
		where = await self._site(site)
		if not where:
			return {"ok": False, "say": "Which website is it for?"}
		self.a.say(f"Windows will ask for your name and password for {where}. Type them there; I never see the password.", "info")
		result = await self.a.desktop.call("accounts.save", timeout=185, site=where)
		if not result.get("saved"):
			return {"ok": False, "say": "Nothing was saved."}
		if nickname:
			self._name(where, nickname, result["account"])
		return {"ok": True, "private": True, "say": f"Saved. I can sign you in to {where} as {result['account']}."}

	async def forget_account(self, site: str = "", account: str = "") -> dict:
		where = await self._site(site)
		chosen, ask = await self._choose(where, account)
		if chosen is None:
			return {"ok": False, "private": True, "say": ask or f"I have no saved sign-in for {where or 'that site'}."}
		if self.a.confirmations is None or not await self.a.confirmations.ask("forget_account", f"Forget the saved sign-in for {chosen['site']}?", [("Account", chosen["account"])]):
			return {"ok": False, "say": "Okay, I kept it.", "refused": True}
		await self.a.desktop.call("accounts.forget", site=chosen["site"], account=chosen["account"])
		return {"ok": True, "say": f"Forgotten. Windows no longer holds that password for me."}

	async def name_account(self, nickname: str, account: str = "", site: str = "") -> dict:
		where = await self._site(site)
		chosen, ask = await self._choose(where, account)
		if chosen is None:
			return {"ok": False, "private": True, "say": ask or f"I have no saved sign-in for {where or 'that site'}."}
		self._name(chosen["site"], nickname, chosen["account"])
		return {"ok": True, "private": True, "say": f"Okay. {chosen['account']} is your {nickname} account on {chosen['site']}."}

	def _name(self, site: str, nickname: str, account: str) -> None:
		book = self._book()
		book.setdefault(site, {}).setdefault("names", {})[intents.clean(nickname).removesuffix(" account")] = account
		self.a.store.set_setting("accounts", book, private=True)

	async def _site(self, site: str) -> str:
		from .web import site_url

		if site and not re.match(r"^(?:this|here|this site|this website|this page|it)$", site.strip(), re.I):
			return host(site_url(site) or f"https://{site.strip().lower()}")
		target = await self.a.surfaces.current_target() if self.a.surfaces else None
		url = (target or {}).get("url", "")
		return host(url) if url.startswith("http") else ""

	async def _choose(self, site: str, account: str = "") -> tuple[dict | None, str]:
		"""(the sign-in to use, "") or (None, what to ask)."""
		accounts = await self.saved(site) if site else []
		if not accounts:
			return None, ""
		book = next((entry for saved, entry in self._book().items() if same_site(site, saved)), {})
		if account:
			said = intents.clean(account).removeprefix("my ").removesuffix(" account").strip()
			wanted = (book.get("names") or {}).get(said, said)
			found = [a for a in accounts if a["account"].lower() == wanted.lower()] or [a for a in accounts if wanted.lower() in a["account"].lower()]
			return (found[0], "") if len(found) == 1 else (None, f"I don't have a {account} sign-in for {site}. I have {', '.join(a['account'] for a in accounts)}.")
		if len(accounts) == 1:
			return accounts[0], ""
		preferred = next((a for a in accounts if a["account"] == book.get("preferred")), None)
		if preferred:
			return preferred, ""
		return None, f"You have {len(accounts)} sign-ins for {site}: {', '.join(a['account'] for a in accounts)}. Say sign in as, and which one."

	# ------------------------------------------------------------------ signing in

	async def sign_in(self, target: dict, page: dict, account: str = "") -> dict | None:
		"""Use a saved sign-in on the page in front. None: there isn't one, so the owner signs in themselves."""
		target_id, site = target["targetId"], host(page["url"])
		if not is_window(target_id) or not site or not self.a.desktop.available:
			return None  # the broker works on windows; the Yuna browser keeps its own sign-ins
		chosen, ask = await self._choose(site, account)
		if chosen is None:
			return {"ok": False, "private": True, "say": ask} if ask else None
		controller, pages = self.a.controller, self.a.surfaces.windows
		task = controller.new_page_task(target_id, page["url"], f"sign in to {site}")
		if not await controller.allow_site(page["url"], "click"):
			return {"ok": False, "say": "Okay, I won't sign in there.", "refused": True}
		self.a.say(f"Signing in to {site}.", "progress")
		filled, pressed = False, False
		deadline = time.monotonic() + 25
		while time.monotonic() < deadline and not filled:
			page = await pages.page_map(target_id)
			if not same_site(host(page["url"]), chosen["site"]):
				return {"ok": False, "say": f"The page moved to {host(page['url'])}, so I stopped. I only use that sign-in on {chosen['site']}."}
			boxes = [e for e in page["elements"] if e["role"] in ("textbox", "combobox") and not e.get("disabled")]
			password = next((e for e in boxes if e.get("type") == "password"), None)
			name = next((e for e in boxes if e.get("type") != "password" and USERNAME.search(e["name"])), None)
			if name is not None and not pressed and name.get("value", "").strip() != chosen["account"]:
				result = await controller.act(task, ActionKind.fill, name["id"], chosen["account"])
				if not result.ok:
					return self._stopped(result)
			if password is not None:
				await self.a.desktop.call("accounts.fill", ref=await pages.ref(target_id, password["id"]), site=chosen["site"], account=chosen["account"])
				filled = True
			elif name is None or pressed:
				await asyncio.sleep(0.4)  # between the name step and the password step
				continue
			if not await self._press(task, page["elements"]):
				return {"ok": False, "say": "I filled in your sign-in, but I can't find the sign-in button. Press it, and you're in."} if filled else None
			pressed = True
			await asyncio.sleep(0.5)
		if not filled:
			return {"ok": False, "say": f"{site} didn't show a password box, so it may want a passkey or a code. That part is yours."}
		return await self._arrived(target_id, site, chosen)

	def _stopped(self, result) -> dict:
		stopped = result.detail.startswith(("superseded", "task is cancelled"))
		return {"ok": False, "say": "" if stopped else f"I couldn't fill in your account name: {result.detail}."}

	async def _press(self, task, elements: list[dict]) -> bool:
		buttons = [e for e in elements if e["role"] == "button" and ENTER.match(e["name"]) and not e.get("disabled")]
		if not buttons:
			return False
		button = sorted(buttons, key=lambda e: e.get("landmark") == "navigation")[0]
		return (await self.a.controller.act(task, ActionKind.click, button["id"])).ok

	async def _arrived(self, target_id: str, site: str, chosen: dict) -> dict:
		pages, controller = self.a.surfaces.windows, self.a.controller
		deadline = time.monotonic() + 12
		page: dict = {}
		while time.monotonic() < deadline:
			await asyncio.sleep(0.4)
			try:
				page = await pages.page_map(target_id)
			except CDPError:
				continue
			if page["alerts"] and page["login"]["wall"]:
				return {"ok": False, "private": True, "say": f"{site} says: {page['alerts'][0]}. I won't try again on my own."}
			if page["login"]["challenge"]:
				break
			if not page["login"]["wall"]:
				book = self._book()
				book.setdefault(chosen["site"], {}).setdefault("preferred", chosen["account"])
				self.a.store.set_setting("accounts", book, private=True)
				return {"ok": True, "private": True, "say": f"You're signed in to {site} as {chosen['account']}."}
		if page.get("login", {}).get("challenge"):
			self.a.say(f"{site} wants a code or a check that it's you. That part is yours; I'll carry on when you're in.", "question")
			outcome = await controller.wait_for_sign_in(goal="sign in", site=site, target_id=target_id, url=page["url"], signed_in=lambda: self.a.web._signed_in(target_id), timeout=300)
			return {"ok": outcome == "signed_in", "say": {"signed_in": "You're signed in.", "timeout": "I stopped waiting."}.get(outcome, "")}
		return {"ok": False, "say": f"{site} is still showing the sign-in page, so the sign-in may not have been accepted. I won't try again on my own."}
