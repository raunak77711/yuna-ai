"""Matching what the user named ("the Save button") against text Windows OCR read from a window. Local and exact:
it only points at text that is really there, and leaves anything else to the vision model."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

FILLER = {"the", "a", "an", "button", "link", "field", "box", "icon", "menu", "tab", "option", "text", "where", "is", "my", "that", "this", "on", "screen"}
MIN_SCORE = 0.75


def _words(text: str) -> list[str]:
	return [w for w in re.findall(r"[\w']+", text.lower()) if w not in FILLER]


def ocr_match(query: str, lines: list[dict]) -> dict | None:
	"""The OCR line that best matches the query, or None if nothing is close enough."""
	wanted = " ".join(_words(query))
	if not wanted:
		return None
	best, best_score = None, 0.0
	for line in lines:
		words = _words(str(line.get("text", "")))
		if not words:
			continue
		# Compare against every run of words as long as the query, so "Save changes" is found inside a longer line.
		size = max(1, len(wanted.split()))
		spans = [" ".join(words[i : i + size]) for i in range(max(1, len(words) - size + 1))]
		score = max(SequenceMatcher(None, wanted, span).ratio() for span in spans)
		if score > best_score or (score == best_score and best is not None and len(words) < len(_words(best["text"]))):
			best, best_score = line, score
	return best if best is not None and best_score >= MIN_SCORE else None
