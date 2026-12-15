"""Yuna must never obey her own voice.

On laptop speakers, what Yuna says can reach the microphone and come back as a transcript. The browser's echo
cancellation removes most of it, not all. This guard remembers what Yuna said in the last few seconds and recognises a
transcript that is only an echo of it.

Two cases, kept apart on purpose:
  * The capsule reports how much of the utterance was recorded while Yuna's voice was playing (`overlap`). Heard over
    her own voice, a transcript made only of her recent words, in her order, is an echo, however short: "Say submit to
    send it" must never come back as the owner's "submit".
  * Recorded in silence, a short answer that repeats her words is the owner answering ("Spring or autumn?" "Spring."),
    so only a long, near-verbatim repeat right after she spoke is treated as an echo (a late echo from the room or a
    shell that could not report the overlap).
"""

from __future__ import annotations

import re
import time
from collections import deque
from collections.abc import Callable

WORD = re.compile(r"[\w\u0900-\u0963\u0966-\u097f]+", re.UNICODE)  # Devanagari letters and marks, not the danda
SPOKEN_WINDOW_S = 25.0  # how long a sentence Yuna said can still come back from the room
SILENT_WINDOW_S = 8.0  # without overlap, only a repeat this soon after she spoke counts
SILENT_MIN_WORDS = 6
SILENT_MIN_SHARE = 0.85


def words(text: str) -> list[str]:
	return WORD.findall(text.lower())


def _in_order_share(heard: list[str], said: list[str]) -> float:
	"""The share of heard words found in `said`, in the same order (a subsequence match), tolerant of a dropped word."""
	if not heard:
		return 0.0
	position, found = 0, 0
	for word in heard:
		try:
			position = said.index(word, position) + 1
			found += 1
		except ValueError:
			continue
	return found / len(heard)


class EchoGuard:
	def __init__(self, clock: Callable[[], float] = time.monotonic, capacity: int = 24) -> None:
		self._clock = clock
		self._said: deque[tuple[float, list[str]]] = deque(maxlen=capacity)

	def said(self, text: str) -> None:
		spoken = words(text)
		if spoken:
			self._said.append((self._clock(), spoken))

	def observe(self, event) -> None:
		"""An EventBus tap: every sentence Yuna speaks passes through a `say` event (or Live's own transcript)."""
		kind = getattr(event.event_type, "value", event.event_type)
		payload = event.payload or {}
		if kind == "say":
			self.said(str(payload.get("text", "")))
		elif kind == "transcript" and payload.get("role") == "yuna":  # Gemini Live's words in Yuna's voice
			self.said(str(payload.get("text", "")))

	def _recent(self, window: float) -> list[list[str]]:
		now = self._clock()
		return [spoken for at, spoken in self._said if now - at <= window]

	def is_echo(self, transcript: str, overlap: float = 0.0) -> bool:
		heard = words(transcript)
		if not heard:
			return False
		if overlap > 0:
			# Heard while she was talking: her words in her order are hers. One stray word is allowed in longer phrases.
			need = 1.0 if len(heard) <= 3 else 0.8
			return any(_in_order_share(heard, spoken) >= need for spoken in self._recent(SPOKEN_WINDOW_S))
		if len(heard) < SILENT_MIN_WORDS:
			return False
		return any(_in_order_share(heard, spoken) >= SILENT_MIN_SHARE for spoken in self._recent(SILENT_WINDOW_S))
