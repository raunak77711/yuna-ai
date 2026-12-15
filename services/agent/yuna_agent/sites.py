"""Which websites Yuna may use, and for what. Asked once per site, remembered until the owner revokes it.

Looking (opening, reading, inspecting, scrolling) is covered by the request itself: no prompt, unless the owner blocked
the site. Acting (clicking, typing, uploading, submitting) needs a grant for that exact host, unless it is one of the
configured allowed domains. A grant never replaces approval: posting, sending, buying, deleting and uploading still ask
for that one action, every time.
"""

from __future__ import annotations

from urllib.parse import urlsplit

LOOK = ("navigate", "read", "inspect", "scroll")
ACT = ("click", "fill", "upload", "submit")
CAPABILITIES = LOOK + ACT
BLOCKED = "blocked"


def site_host(url: str) -> str:
	"""The host a grant is stored under. Subdomains are separate sites: trusting mail.example.com says nothing about
	example.com."""
	host = (urlsplit(url if "://" in url else f"https://{url}").hostname or "").lower().rstrip(".")
	return host.removeprefix("www.")


class SiteAccess:
	def __init__(self, store) -> None:
		self.store = store
		self._session: dict[str, set[str]] = {}  # allowed by the owner's permission mode, not by a yes: never saved

	def capabilities(self, url: str) -> set[str]:
		host = site_host(url)
		return set(self.store.site_capabilities(host)) if host else set()

	def blocked(self, url: str) -> bool:
		return BLOCKED in self.capabilities(url)

	def allows(self, url: str, capability: str) -> bool:
		granted = self.capabilities(url)
		if BLOCKED in granted:
			return False
		return capability in LOOK or capability in granted or capability in self._session.get(site_host(url), ())

	def grant_session(self, url: str, capabilities: list[str]) -> None:
		if host := site_host(url):
			self._session.setdefault(host, set()).update(set(capabilities) & {"click", "fill"})

	def forget_session(self) -> None:
		self._session.clear()

	def grant(self, url: str, capabilities: list[str] | tuple[str, ...]) -> None:
		unknown = set(capabilities) - set(CAPABILITIES)
		if unknown:
			raise ValueError(f"unknown capability {', '.join(sorted(unknown))}")
		host = site_host(url)
		if host:
			self.store.set_site_capabilities(host, sorted((self.capabilities(url) - {BLOCKED}) | set(capabilities)))

	def block(self, url: str) -> None:
		if host := site_host(url):
			self._session.pop(host, None)
			self.store.set_site_capabilities(host, [BLOCKED])

	def revoke(self, url: str) -> bool:
		self._session.pop(site_host(url), None)
		return self.store.delete_site(site_host(url))

	def list(self) -> list[dict]:
		return self.store.sites()
