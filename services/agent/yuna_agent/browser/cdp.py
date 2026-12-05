"""Minimal async Chrome DevTools Protocol client (flattened sessions over one browser WebSocket)."""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
from collections.abc import Callable
from typing import Any

import websockets

log = logging.getLogger("yuna.cdp")


class CDPError(RuntimeError):
	pass


class CDPDisconnected(CDPError):
	pass


class CDPConnection:
	def __init__(self) -> None:
		self._socket: Any = None
		self._ids = itertools.count(1)
		self._pending: dict[int, asyncio.Future] = {}
		self._reader: asyncio.Task | None = None
		self._listeners: list[Callable[[str, dict, str | None], None]] = []

	@property
	def connected(self) -> bool:
		return self._socket is not None and self._reader is not None and not self._reader.done()

	async def connect(self, ws_url: str) -> None:
		# max_size=None: screenshots and large DOM reads exceed the 1 MiB default.
		self._socket = await websockets.connect(ws_url, max_size=None, open_timeout=5, ping_interval=20)
		self._reader = asyncio.create_task(self._read_loop())

	def on_event(self, listener: Callable[[str, dict, str | None], None]) -> None:
		self._listeners.append(listener)

	async def _read_loop(self) -> None:
		try:
			async for raw in self._socket:
				message = json.loads(raw)
				if "id" in message:
					future = self._pending.pop(message["id"], None)
					if future and not future.done():
						if "error" in message:
							future.set_exception(CDPError(message["error"].get("message", "CDP error")))
						else:
							future.set_result(message.get("result", {}))
				else:
					for listener in self._listeners:
						try:
							listener(message.get("method", ""), message.get("params", {}), message.get("sessionId"))
						except Exception:  # a listener bug must not kill the connection
							log.exception("CDP listener failed")
		except websockets.ConnectionClosed:
			pass
		finally:
			for future in self._pending.values():
				if not future.done():
					future.set_exception(CDPDisconnected("browser connection closed"))
			self._pending.clear()

	async def send(self, method: str, params: dict | None = None, session_id: str | None = None, timeout: float = 10) -> dict:
		if not self.connected:
			raise CDPDisconnected("browser is not connected")
		message_id = next(self._ids)
		message: dict[str, Any] = {"id": message_id, "method": method, "params": params or {}}
		if session_id:
			message["sessionId"] = session_id
		future: asyncio.Future = asyncio.get_running_loop().create_future()
		self._pending[message_id] = future
		await self._socket.send(json.dumps(message))
		try:
			return await asyncio.wait_for(future, timeout)
		finally:
			self._pending.pop(message_id, None)

	async def close(self) -> None:
		if self._socket is not None:
			await self._socket.close()
		if self._reader is not None:
			self._reader.cancel()
		self._socket = None
