"""Ordered event stream from the controller to every connected shell.

A reconnecting shell resumes from its last sequence number. Replayed events are observations only: nothing a client
receives here can start, repeat or authorize an action.
"""

from __future__ import annotations

import asyncio
import itertools
from collections import deque
from collections.abc import Awaitable, Callable

from .contracts import Event, EventType, new_id

Subscriber = Callable[[Event], Awaitable[None]]


class EventBus:
	def __init__(self, history_size: int = 300) -> None:
		self.session_id = new_id("ses")
		self._sequence = itertools.count(1)
		self._history: deque[Event] = deque(maxlen=history_size)
		self._subscribers: dict[int, asyncio.Queue[Event]] = {}
		self._next_subscriber = itertools.count(1)
		# Synchronous observers inside the agent (the echo guard): they see every event and can never change one.
		self.taps: list[Callable[[Event], None]] = []

	def emit(self, event_type: EventType, payload: dict | None = None, **fields) -> Event:
		event = Event(event_type=event_type, payload=payload or {}, session_id=self.session_id, **fields)
		event.sequence = next(self._sequence)
		# Bulky transient events (audio) are not kept for replay, and neither are desktop requests: a reconnecting shell
		# must never run a Windows action twice.
		if event_type not in (EventType.live_audio, EventType.desktop_request):
			self._history.append(event)
		for tap in self.taps:
			try:
				tap(event)
			except Exception:  # an observer's bug must never stop an event reaching the shell
				pass
		for queue in self._subscribers.values():
			if queue.full():
				# A slow client must not grow memory without bound: drop its oldest event, it can resync.
				try:
					queue.get_nowait()
				except asyncio.QueueEmpty:
					pass
			queue.put_nowait(event)
		return event

	def subscribe(self, last_sequence: int | None = None) -> tuple[int, asyncio.Queue[Event]]:
		subscriber_id = next(self._next_subscriber)
		queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=500)
		if last_sequence is not None:
			for event in self._history:
				if event.sequence > last_sequence:
					queue.put_nowait(event)
		self._subscribers[subscriber_id] = queue
		return subscriber_id, queue

	def unsubscribe(self, subscriber_id: int) -> None:
		self._subscribers.pop(subscriber_id, None)

	@property
	def history(self) -> list[Event]:
		return list(self._history)
