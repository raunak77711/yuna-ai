"""What Whisper should expect to hear next, from what is actually on this PC and in this conversation.

Whisper takes a short text prompt as "what came before". A prompt made of the owner's real vocabulary (the choices of
the question Yuna just asked, the song that is playing, apps that are installed, files just found) makes those names far
likelier to come back spelled right. It never adds words to a transcript: a prompt only shifts which spelling wins.

The prompt is used for English decoding only. An English prompt pulls Nepali speech into English (services/stt), so a
Nepali utterance is decoded without one.
"""

from __future__ import annotations

import re

MAX_CHARS = 380  # Whisper keeps about 224 prompt tokens; stay well inside, and longer prompts slow every decode
COMMANDS = "Hey Yuna. Open Spotify. Play the next song. Turn the volume down. Stop."
SAFE = re.compile(r"[^\w\s'&.+\-]", re.UNICODE)


def _clean(name: str) -> str:
	name = SAFE.sub(" ", str(name)).strip()
	return re.sub(r"\s+", " ", name)[:48]


def _listed(names) -> str:
	kept = [n for n in (_clean(x) for x in names) if n]
	return ", ".join(dict.fromkeys(kept)) + "." if kept else ""


def recognition_prompt(*, choices: list[str] = (), music: str = "", apps: list[str] = (), files: list[str] = (), extra: list[str] = ()) -> str:
	"""A natural-sounding prompt: the most specific hints first, so they survive the length limit."""
	parts: list[str] = ["Yuna."]
	if listed := _listed(choices[:8]):
		parts.append(listed)
	if music:
		parts.append(f"Playing {_clean(music)}.")
	if listed := _listed(files[:5]):
		parts.append(listed)
	parts.extend(f"{_clean(e)}." for e in extra[:6] if _clean(e))
	parts.append(COMMANDS)
	app_list = _listed(apps[:40])
	if app_list:
		parts.append(app_list)
	prompt, used = "", 0
	for part in parts:
		if used + len(part) + 1 > MAX_CHARS:
			if app_list and part is app_list:  # the app list is long: keep as many names as fit
				room = MAX_CHARS - used - 2
				prompt += " " + part[:room].rsplit(",", 1)[0] + "."
			break
		prompt = f"{prompt} {part}" if prompt else part
		used = len(prompt)
	return prompt.strip()
