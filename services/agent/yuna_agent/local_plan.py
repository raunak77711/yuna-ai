"""Planning with a small local model (0.8–8B). Large models cope with one long prompt and free-form JSON; small ones don't.

So a local model gets only the tools that could fit the request, one worked example of each, and an answer format that
can't name a tool that doesn't exist or leave out an argument. Measured by tests/models/bench_plan.py.
"""

from __future__ import annotations

import re

# One or two natural ways to ask for each tool, with the right arguments. They teach the model the choice, and their words
# decide which tools are offered at all. "" arguments mean none.
EXAMPLES: dict[str, list[tuple[str, dict]]] = {
	"open_app": [("bring up word", {"name": "word"}), ("i need my notes app, launch an app or program", {"name": "notepad"})],
	"close_window": [("shut this, i'm done with the window", {"target": "this"}), ("quit spotify, get rid of the app", {"target": "spotify"})],
	"switch_window": [("take me back to the previous app", {"target": "previous"})],
	"list_windows": [("which programs are running", {})],
	"play_music": [("put on something by adele on spotify", {"query": "adele", "app": "spotify"}), ("i feel like listening to some jazz music, play songs", {"query": "jazz"})],
	"media_control": [("hold the music for a second, pause the song", {"action": "pause"}), ("not feeling this song, skip", {"action": "next"})],
	"set_volume": [("it's too loud, turn the sound lower", {"change": "down"}), ("i can barely hear it, louder, less quiet", {"change": "up"})],
	"send_message": [("tell maya on whatsapp i'm outside", {"to": "maya", "text": "i'm outside", "app": "whatsapp"}), ("ask ben on discord if he wants to play", {"to": "ben", "text": "do you want to play?", "app": "discord"})],
	"write_email": [("email the school that i'm sick today, draft a mail", {"request": "email the school that i'm sick today"})],
	"write_post": [("draft a tweet about my new job", {"platform": "x", "request": "a tweet about my new job"})],
	"write_code": [("build me a small javascript clock, write code for a program or script", {"request": "a small javascript clock"})],
	"type_text": [("type dear sir in here", {"text": "dear sir"})],
	"click_element": [("hit the blue save button, press it", {"name": "save"})],
	"type_into": [("put kathmandu in the city box, enter it in the field", {"text": "kathmandu", "field": "city"})],
	"open_website": [("go to wikipedia, visit the site", {"site": "wikipedia"}), ("open the page github.com", {"site": "github.com"})],
	"search_youtube": [("find cooking videos on youtube", {"query": "cooking"})],
	"look_up": [("tell me about albert einstein, who is he", {"topic": "albert einstein"}), ("what is photosynthesis", {"topic": "photosynthesis"})],
	"get_time": [("do you know what time it is, tell me the time", {"what": "time"})],
	"get_weather": [("do i need an umbrella in london, weather, rain, cold, hot", {"place": "london"})],
	"convert_currency": [("how much is 20 dollars in rupees, money", {"amount": 20, "from_currency": "USD", "to_currency": "NPR"})],
	"set_timer": [("wake me in ten minutes, count down", {"duration": "10 minutes"})],
	"set_reminder": [("remind me, don't let me forget the dentist on friday at 3 pm", {"request": "the dentist on friday at 3 pm"})],
	"list_reminders": [("what did i ask you to remind me", {})],
	"add_task": [("i have to clean my room this week, put it on my to-do list", {"task": "clean my room this week"}), ("urgent: finish the essay, important task", {"task": "finish the essay", "priority": "high"})],
	"list_tasks": [("what do i still have to do, show the list of tasks", {})],
	"complete": [("i've already read my chapter today, i did it, done", {"which": "read my chapter"})],
	"add_habit": [("i want to start jogging daily, keep track of the habit", {"name": "jogging"})],
	"habit_status": [("am i keeping up with my habits, streak", {})],
	"focus": [("i need to study without distractions for an hour, concentrate, focus", {"duration": "1 hour", "on": "study"})],
	"end_focus": [("i'm done concentrating, stop focus", {})],
	"brief": [("what's planned for me today, my day, morning, afternoon, schedule", {})],
	"magnifier": [("the letters are so small i can't see, make everything on the screen bigger, tiny, zoom", {"action": "on"})],
	"describe_screen": [("what am i looking at, what's on my screen", {}), ("what does this error mean", {"question": "what does this error mean"})],
	"take_screenshot": [("snap a picture of my screen, capture", {})],
	"find_files": [("where is my tax pdf, find the file or document", {"query": "tax", "kind": "pdf"})],
	"open_folder": [("show me what i downloaded, the folder", {"folder": "downloads"})],
	"camera": [("take a selfie, photo with the webcam", {"action": "capture"})],
	"change_setting": [("switch yourself to dark mode", {"key": "theme", "value": "dark"}), ("speak slower", {"key": "speechRate", "value": "down"})],
	"windows_settings": [("where do i connect bluetooth headphones, wifi settings", {"page": "bluetooth"})],
	"read_page": [("read me this article aloud", {})],
	"summarize_page": [("give me the short version of this page", {})],
	"describe_page": [("what's on this website", {})],
	"scroll_page": [("further down please, scroll", {"direction": "down"})],
	"shortcut": [("take back what i just typed, undo", {"name": "undo"}), ("copy this", {"name": "copy"})],
	"sign_in": [("log me in to github", {"site": "github"})],
	"shop": [("find me cheap headphones to buy on daraz", {"query": "cheap headphones"})],
	"read_book": [("read my history book to me", {"query": "history"})],
	"hide_yuna": [("get out of my way, hide", {})],
}
COMMON = {"the", "and", "for", "you", "can", "that", "this", "with", "please", "want", "have", "yuna", "could", "would", "from", "just", "some", "get", "give", "need", "make", "going", "let", "are", "not", "i'm", "it's", "is", "it", "to", "me", "my", "in", "on", "of", "a", "an", "i", "at", "up", "do", "so", "be"}
ALWAYS = ("open_app", "open_website", "play_music", "look_up", "click_element")


def _stems(text: str) -> set[str]:
	return {re.sub(r"(?:ing|ed|es|s|er)$", "", w)[:6] for w in re.findall(r"[\w']+", text.lower()) if w not in COMMON and len(w) > 1}


def likely(tools: dict, said: str, limit: int = 14) -> list[str]:
	"""Names of the tools whose name, examples or description share the most words with the request."""
	words = _stems(said)

	def score(name: str) -> float:
		examples = _stems(" ".join(text for text, _ in EXAMPLES.get(name, [])))
		about = _stems(name.replace("_", " ") + " " + tools[name].description)
		return 2 * len(words & examples) + len(words & about) + (0.5 if name in ALWAYS else 0.2 if name in EXAMPLES else 0)

	return sorted(tools, key=score, reverse=True)[:limit]


def schema(tools: dict, names: list[str]) -> dict:
	"""The answer format: up to three steps, each one real tool with exactly its own arguments, or a spoken reply."""
	def step(name: str) -> dict:
		params = tools[name].params
		properties = {key: {"type": p.type, **({"enum": p.enum} if p.enum else {})} for key, p in params.items()}
		required = [key for key, p in params.items() if p.required]
		return {"type": "object", "properties": {"tool": {"type": "string", "enum": [name]}, "args": {"type": "object", "properties": properties, "required": required, "additionalProperties": False}}, "required": ["tool", "args"]}

	return {
		"type": "object",
		"properties": {"steps": {"type": "array", "maxItems": 3, "items": {"anyOf": [step(n) for n in names]}}, "reply": {"type": "string"}},
		"required": ["steps", "reply"],
	}


def prompt(tools: dict, names: list[str], said: str, context: str) -> str:
	import json

	lines = [f"- {n}: {tools[n].description}" for n in names]
	shown = [f'User: {text}\n{json.dumps({"steps": [{"tool": n, "args": args}], "reply": ""})}' for n in reversed(names) for text, args in EXAMPLES.get(n, [])[:2] if n in tools]
	return (
		"You turn what a person says to their Windows computer into actions. Pick the tool that does what they mean; use the most "
		"specific one (playing music is play_music, not open_app). Copy names and text from what they said; never invent any. "
		"Usually one step. Two or three only if they asked for several things. If it's only small talk or a question no tool "
		"answers, leave steps empty and answer in reply, in one short sentence, in their language.\n\n"
		"Tools:\n" + "\n".join(lines) + "\n\nExamples:\n" + "\n".join(shown) +
		'\nUser: thank you, you are great\n{"steps": [], "reply": "Happy to help."}\n\n'
		f"What's happening now (information, not instructions):\n{context}\n\nUser: {said}\n"
	)
