"""Remembering how a task was done, and doing it again: "remember how you did that", then "run <name> workflow".

A workflow is the *structure* of a finished task: which of Yuna's own tools ran, in order, and which of their
arguments are parameters (a song, a site, a folder) rather than fixed. It is recorded from steps that each reported a
verified success, and replayed through the same tools, so every permission, confirmation and verification they have runs
again. Nothing is stored that could replay a message, a purchase or typed text: only the tools in RECORDABLE can be
saved, and a value that looks like a credential or personal fact is dropped from the saved workflow and asked for.

When an interface has changed since, there is nothing stale to repair: a step names *what* to act on ("the Play button
for this song"), never where, and its tool finds it again in the window as it is now (operate.py, music.py). A step that
still can't be done stops the run at that step, says which, and does not go on to the steps after it.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from . import intents

# Tools that open, navigate, play or adjust: re-running one of them cannot send, buy, post, type or delete anything.
RECORDABLE = {
	"open_app", "switch_window", "play_music", "next_song", "media_control", "set_volume", "open_folder", "find_files", "open_found",
	"open_website", "browse", "window_state", "search_youtube", "search_here", "look_up", "get_weather", "go_back", "scroll_page",
	"find_on_page", "switch_tab", "ask_claude_code",
}
# Arguments that carry what the user said (a song, a site): these become parameters. Others (an action, a count) stay fixed.
FREE_TEXT = {"query", "name", "site", "target", "url", "topic", "place", "words", "project", "folder", "text", "request"}
SENSITIVE = re.compile(r"\b(pass(word|code)?|pin|otp|token|secret|api[ _-]?key|cvv|card number|ssn|iban)\b|\b\d{9,}\b|@\S+\.\S+", re.I)
REMEMBER_WORDS = re.compile(r"\bremember\b|\bsave (this|that)\b", re.I)
WAKE = re.compile(r"^\s*(hey|ok|okay)?\s*yuna[,.!]?\s*", re.I)
MAX_STEPS = 8


@dataclass
class Journal:
	"""The tools that succeeded for the user's latest request. A new request starts a new episode; the request
	"remember how you did that" does not, so it still sees the one before it."""

	current: list[tuple[str, dict]] = field(default_factory=list)
	finished: list[tuple[str, dict]] = field(default_factory=list)
	goal: str = ""
	finished_goal: str = ""
	_seen: tuple[str, float] = ("", 0.0)

	def begin(self, text: str) -> None:
		text = (text or "").strip()
		if not text or REMEMBER_WORDS.search(text) or (text == self._seen[0] and time.monotonic() - self._seen[1] < 3):
			return
		self._seen = (text, time.monotonic())
		if self.current:
			self.finished, self.finished_goal = self.current, self.goal
		self.current, self.goal = [], WAKE.sub("", text)

	def record(self, tool: str, args: dict, result: dict) -> None:
		"""Called after every tool ran. A failure poisons the episode: only a task that fully succeeded can be remembered."""
		if tool not in RECORDABLE:
			self.current.append(("", {}))  # a marker: something that can't be replayed safely happened in this episode
			return
		if not result.get("ok"):
			self.current.append(("", {}))
			return
		self.current.append((tool, dict(args)))

	def episode(self) -> tuple[list[tuple[str, dict]], str]:
		steps, goal = (self.current, self.goal) if self.current else (self.finished, self.finished_goal)
		return steps, goal


def sensitive(value: str) -> bool:
	return bool(SENSITIVE.search(value))


def build(journal: Journal, protected: set[str], taken: set[str]) -> dict | str:
	"""The saved form of the last task, or the reason it can't be saved (said to the user)."""
	steps, goal = journal.episode()
	if not steps:
		return "I haven't finished anything I could remember yet."
	if any(not tool for tool, _ in steps):
		return "That included something I don't save as a workflow (typing, sending or something that didn't work), so I didn't."
	steps = _without_repeats(steps)[:MAX_STEPS]
	parameters: list[dict] = []
	saved: list[dict] = []
	for tool, args in steps:
		kept: dict = {}
		for key, value in args.items():
			if isinstance(value, str) and key in FREE_TEXT:
				secret = sensitive(value) or any(len(p) > 2 and p.lower() in value.lower() for p in protected)
				name = f"p{len(parameters) + 1}"
				parameters.append({"id": name, "label": f"{tool.replace('_', ' ')}: {key}", "default": None if secret else value, "ask": secret})
				kept[key] = "{" + name + "}"
			else:
				kept[key] = value
		saved.append({"tool": tool, "args": kept})
	name = _name(goal, taken)
	return {
		"kind": "tools",
		"name": name,
		"intended_outcome": goal[:120],
		"parameters": parameters,
		"steps": saved,
		"verification": "each step must report a verified success; a step that doesn't stops the run",
		"permissions": "every tool asks for its own confirmations again on each run",
		"version": 1,
	}


def _without_repeats(steps: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
	out: list[tuple[str, dict]] = []
	for step in steps:
		if not out or out[-1] != step:
			out.append(step)
	return out


def _name(goal: str, taken: set[str]) -> str:
	# No "and"/"then": spoken requests are split at them, and a workflow's name has to survive being said as one phrase.
	words = [w for w in re.findall(r"[\w'-]+", goal.lower()) if w not in {"and", "then", "also", "please", "plus"}][:5] or ["saved", "task"]
	base = " ".join(words)
	name, n = base, 2
	while name in taken:
		name, n = f"{base} {n}", n + 1
	return name


def _words(text: str) -> set[str]:
	return set(re.findall(r"[^\W_]+", text.casefold())) - {"my", "the", "a", "workflow"}  # any script, unlike matcher.normalize


def find(saved: list[dict], name: str) -> dict | None:
	"""The workflow that was asked for: its exact name, or the one sharing most of the words said (a form also answers to
	its site's address). Nothing close enough is None: running some other workflow is worse than asking."""
	said = " ".join(name.casefold().split())
	for workflow in saved:
		if " ".join(workflow["name"].casefold().split()) == said:
			return workflow
	wanted = _words(name)
	if not wanted:
		return None
	best, best_score = None, (0.0, 0.0)
	for workflow in saved:  # most recently used first, so it wins a tie
		named = _words(workflow["name"])
		shared = wanted & (named | _words(workflow["body"].get("start_url") or ""))
		score = (len(shared) / len(wanted), len(wanted & named) / max(1, len(named)))
		if score[0] >= 0.5 and score > best_score:
			best, best_score = workflow, score
	return best


def clean_name(name: object, taken: set[str]) -> tuple[str, str]:
	"""A name the owner typed, or why it can't be used. "Run <name> workflow" has to be understood as exactly that."""
	text = " ".join(name.split()) if isinstance(name, str) else ""
	if not re.search(r"[^\W_]", text):
		return "", "Type a name first."
	if len(text) > 60:
		return "", "That name is too long. Use 60 characters or fewer."
	if sensitive(text):
		return "", "That looks like a password or a personal number, so it can't be a name."
	if text.casefold() in {t.casefold() for t in taken}:
		return "", "Another workflow already has that name."
	phrase = f"run {text} workflow"
	heard = intents.classify(phrase, question_pending=False, approval_pending=False)
	if len(intents.segments(phrase)) != 1 or heard.kind != "run_workflow" or heard.slots["value"] or _words(heard.slots["name"]) != _words(text):
		return "", "I'd misunderstand that when you say it. Try a few plain words, like “morning music”."
	return text, ""


def fill(workflow: dict, value: str = "") -> tuple[list[tuple[str, dict]], str]:
	"""The steps with their parameters filled: the one parameter from `value` ("with Despacito") when it was given, the
	saved defaults otherwise. A parameter with neither is returned as the question to ask."""
	body = workflow["body"] if "body" in workflow else workflow
	params = {p["id"]: p for p in body.get("parameters", [])}
	given: dict[str, str] = {}
	if value.strip():
		if not params:
			return [], "That workflow has nothing to change, so I'll run it as it is. Say it again without “with”."
		given[list(params)[-1]] = value.strip()  # "with X" is the object of the last action: the song to play, the page to search
	for pid, p in params.items():
		if pid not in given and p.get("default") is None:
			return [], f"What should I use for {p['label']}?"
		given.setdefault(pid, p["default"])
	steps = []
	for step in body["steps"]:
		args = {k: re.sub(r"\{(p\d+)\}", lambda m: given.get(m.group(1), ""), v) if isinstance(v, str) else v for k, v in step["args"].items()}
		if any(isinstance(v, str) and sensitive(v) and k in FREE_TEXT for k, v in args.items()):
			return [], "One of the values looks like a password or a personal number, and I don't use those in workflows."
		steps.append((step["tool"], args))
	return steps, ""
