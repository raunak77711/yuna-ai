"""Yes/no for actions outside a form: moving a file to the Recycle Bin, adding to a cart, reading the clipboard.

The card shows exactly what will happen (the details); the owner answers with its buttons or a spoken yes/no. No
answer within `ttl_s`, any other reply, Stop, or a closed session all mean no. Nothing here runs the action: callers do,
and only after `ask` returned True. This is the same contract as phase 1's cloud consent, for local actions.
"""

from __future__ import annotations

import asyncio
import logging

from .contracts import EventType, new_id

log = logging.getLogger("yuna.confirm")


class Confirmations:
	def __init__(self, bus, ttl_s: float = 120) -> None:
		self.bus = bus
		self.ttl_s = ttl_s
		self._pending: dict[str, asyncio.Future] = {}
		self.standing = lambda kind: False  # what the owner already allowed (options.py: trusted and hands-free modes)

	@property
	def pending(self) -> bool:
		return bool(self._pending)

	async def ask(self, kind: str, title: str, details: list[tuple[str, str]], danger: bool = False) -> bool:
		if self.standing(kind):
			log.info("%s: allowed by the owner's permission mode", kind)
			return True
		confirm_id = new_id("confirm")
		future: asyncio.Future = asyncio.get_running_loop().create_future()
		self._pending[confirm_id] = future
		payload = {"confirm_id": confirm_id, "kind": kind, "title": title, "details": [[str(k), str(v)] for k, v in details], "danger": danger, "state": "pending", "ttl_s": self.ttl_s}
		self.bus.emit(EventType.confirm, payload, source="assistant")
		self.bus.emit(EventType.say, {"text": title, "kind": "approval"}, source="assistant")
		granted = False
		try:
			granted = bool(await asyncio.wait_for(future, self.ttl_s))
		except asyncio.TimeoutError:
			pass
		finally:
			self._pending.pop(confirm_id, None)
			self.bus.emit(EventType.confirm, {"confirm_id": confirm_id, "kind": kind, "state": "granted" if granted else "denied"}, source="assistant")
			log.info("confirmation %s for %s: %s", confirm_id, kind, "granted" if granted else "denied")
		return granted

	@property
	def latest(self) -> str | None:
		"""The question a bare yes or no would answer."""
		return next(reversed(self._pending), None) if self._pending else None

	def resolve(self, confirm_id: str, approve: bool) -> bool:
		future = self._pending.get(confirm_id)
		if future is None or future.done():
			return False
		future.set_result(bool(approve))
		return True

	def resolve_latest(self, approve: bool) -> bool:
		if not self._pending:
			return False
		return self.resolve(list(self._pending)[-1], approve)

	def deny_all(self) -> None:
		for confirm_id in list(self._pending):
			self.resolve(confirm_id, False)
