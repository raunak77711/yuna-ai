"""Tasks, habits, focus mode, Spotify, messages, code and the magnifier: words to actions, and what each one refuses."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from test_windows import rig, said, until  # noqa: F401 - rig is a fixture
from yuna_agent.assistant import route_locally
from yuna_agent.messages import MessageSkill
from yuna_agent.music import SpotifySkill, best_track
from yuna_agent.organizer import parse_task, streak
from yuna_agent.writing import split_code

NOW = datetime(2026, 12, 15, 14, 0, tzinfo=ZoneInfo("Asia/Kathmandu"))  # a Tuesday


@pytest.mark.parametrize("words,title,due,priority,repeat", [
	("buy milk", "Buy milk", None, "normal", ""),
	("finish the report by friday high priority", "Finish the report", "2026-12-18 23:59", "high", ""),
	("call mum tomorrow at 5 pm", "Call mum", "2026-12-16 17:00", "normal", ""),
	("read 2 chapters", "Read 2 chapters", None, "normal", ""),
	("water the plants every monday", "Water the plants", "2026-12-21 23:59", "normal", "weekly:0"),
	("pay rent every month", "Pay rent", "2026-12-15 23:59", "normal", "monthly"),
	("submit homework tonight at 9 urgent", "Submit homework", "2026-12-15 21:00", "high", ""),
	("take vitamins every day at 8 am", "Take vitamins", "2026-12-16 08:00", "normal", "daily"),
])
def test_a_spoken_task_is_understood(words, title, due, priority, repeat):
	task = parse_task(words, NOW)
	assert (task["title"], task["priority"], task["repeat"]) == (title, priority, repeat)
	assert (datetime.fromtimestamp(task["due"], NOW.tzinfo).strftime("%Y-%m-%d %H:%M") if task["due"] else None) == due


@pytest.mark.parametrize("words,expected", [
	("add a task to finish the report by friday", ("add_task", {"task": "finish the report by friday"})),
	("add milk to my to-do list", ("add_task", {"task": "milk"})),
	("what are my tasks", ("list_tasks", {"when": ""})),
	("what's due today", ("list_tasks", {"when": "today"})),
	("mark my study session complete", ("complete", {"which": "study session"})),
	("Mark the report done", ("complete", {"which": "report"})),
	("i finished the report", ("complete", {"which": "report"})),
	("make the report high priority", ("change_task", {"which": "report", "priority": "high"})),
	("track reading every day", ("add_habit", {"name": "reading"})),
	("create a morning routine with stretching, water and journal", ("add_habit", {"name": "stretching, water and journal", "routine": "morning"})),
	("how are my habits", ("habit_status", {})),
	("what's my reading streak", ("habit_status", {"which": "reading"})),
	("focus for 45 minutes on maths", ("focus", {"duration": "45 minutes", "on": "maths"})),
	("start focus mode", ("focus", {})),
	("end focus mode", ("end_focus", {})),
	("what's my day like", ("brief", {})),
	("play despacito on spotify", ("play_music", {"query": "despacito", "app": "spotify"})),
	("open spotify and play Blinding Lights", ("play_music", {"query": "Blinding Lights", "app": "spotify"})),
	("always play music on spotify", ("set_music_app", {"which": "spotify"})),
	("send a message to Raunak on WhatsApp saying I'm on my way", ("send_message", {"to": "Raunak", "text": "I'm on my way", "app": "whatsapp"})),
	("message Sita on discord: hello there", ("send_message", {"to": "Sita", "text": "hello there", "app": "discord"})),
	("text Raunak saying see you at 5", ("send_message", {"to": "Raunak", "text": "see you at 5"})),
	("write a python script that renames my photos", ("write_code", {"request": "write a python script that renames my photos"})),
	("magnify the cursor", ("magnifier", {"action": "on", "view": "cursor"})),
	("turn on the magnifier at 300 percent", ("magnifier", {"action": "on", "level": 300.0})),
	("zoom into the active control", ("magnifier", {"action": "on", "follow": "focus"})),
	("turn off the magnifier", ("magnifier", {"action": "off"})),
	("invert colours", ("magnifier", {"action": "invert"})),
	("show my widget", ("widget", {"show": True})),
	# neighbours that must keep their old meaning
	("set a 5 minute tea timer", ("set_timer", {"duration": "5 minute", "name": "tea"})),
	("write an email to sita@example.com saying hello", ("write_email", {"request": "write an email to sita@example.com saying hello"})),
	("zoom in", ("shortcut", {"name": "zoom_in"})),
	("type: message Raunak on whatsapp hi", ("type_text", {"text": "message Raunak on whatsapp hi"})),
	("play despacito", ("play_music", {"query": "despacito"})),
])
def test_words_route_without_a_model(words, expected):
	assert route_locally(words) == expected


def test_streaks():
	today = date(2026, 12, 15)
	days = [(today - timedelta(days=n)).isoformat() for n in (1, 2, 3, 5)]
	assert streak(days, today) == 3  # today isn't over: still alive
	assert streak([*days, today.isoformat()], today) == 4
	assert streak([], today) == 0


async def test_tasks_and_habits_from_start_to_done(rig):  # noqa: F811
	controller, assistant, _, bus = rig
	organizer = assistant.organizer
	organizer.clock = lambda: datetime.now(organizer.tz)
	await controller.utterance("add a task to finish the report by friday high priority")
	await controller.utterance("add a task to water the plants every day")
	assert "Finish the report, due Friday, high priority" in " ".join(said(bus))
	assert (await organizer.complete("water plants"))["say"].startswith("Done: Water the plants. Next one is")
	assert (await organizer.complete("the report"))["ok"]
	assert [t["title"] for t in organizer._open()] == ["Water the plants"]  # the repeating one came back for next time
	assert not (await organizer.complete("something else"))["ok"]
	await organizer.delete_task("plants")
	assert (await organizer.restore_task())["ok"]
	await organizer.add_habit("stretching, water and journal", "morning")
	await organizer.add_habit("Study session")
	assert (await organizer.complete("study session"))["say"] == "Study session done."
	assert (await organizer.complete("morning routine"))["say"] == "Morning routine done."
	assert all(h["done"] for h in organizer.today()["habits"])
	organizer._data = None  # as after a restart
	assert len(organizer.today()["habits"]) == 4 and len(organizer._open()) == 1


async def test_focus_puts_chat_apps_away_once_and_ends_by_itself(rig):  # noqa: F811
	_, assistant, desktop, bus = rig
	organizer, minimised = assistant.organizer, []

	async def put_away(window):
		if window["process"] != "Discord":
			return False
		minimised.append(window["hwnd"])
		return True

	organizer._put_away = put_away
	assert "25 minutes" in (await organizer.focus())["say"]
	chat = {"hwnd": 900, "process": "Discord"}
	await organizer.guard(chat)
	await organizer.guard(chat)  # opened again on purpose: left alone
	assert minimised == [900]
	organizer.data["focus"].update(started=organizer.data["focus"]["started"] - 1500, ends=organizer.data["focus"]["started"] + 0.2)
	organizer._wake()
	await until(lambda: "Focus time is over" in " ".join(said(bus)), 3)
	assert organizer.today()["focus"] is None and organizer.today()["focus_minutes"] == 25


async def test_the_widget_acts_on_one_item_by_its_id_and_can_undo(rig):  # noqa: F811
	_, assistant, _, _ = rig
	organizer = assistant.organizer
	await organizer.by_hand("add_task", text="buy milk tomorrow")
	await organizer.by_hand("add_task", text="buy milk powder")
	await organizer.by_hand("add_habit", text="Reading")
	tasks, habit = organizer.today()["tasks"], organizer.today()["habits"][0]
	milk = next(t for t in tasks if t["title"] == "Buy milk")
	assert (await organizer.by_hand("done", milk["id"]))["ok"] and [t["title"] for t in organizer.today()["tasks"]] == ["Buy milk powder"]
	assert (await organizer.by_hand("undo", milk["id"]))["ok"] and len(organizer.today()["tasks"]) == 2
	await organizer.by_hand("done", habit["id"])
	assert organizer.today()["habits"][0]["done"] and organizer.today()["habits"][0]["streak"] == 1
	await organizer.by_hand("undo", habit["id"])
	assert not organizer.today()["habits"][0]["done"]
	await assistant.timers.set_timer("5 minutes", "tea")
	assert (await organizer.by_hand("cancel_timer", assistant.timers.timers[0]["id"]))["ok"] and assistant.timers.timers == []
	assert not (await organizer.by_hand("done", "todo_gone"))["ok"] and not (await organizer.by_hand("format_disk", milk["id"]))["ok"]


class Phone:
	"""A chat app as its window reads: a search box, people, and the open chat's message box."""

	available = True
	after_typing = None

	def __init__(self, open_chat="Sita", people=("Raunak Shrestha",), arrives=True):
		self.open_chat, self.people, self.arrives = open_chat, people, arrives
		self.search, self.box, self.sent, self.calls = "", "", [], []

	async def call(self, cmd, timeout=0, **a):
		self.calls.append((cmd, a))
		if cmd == "windows.list":
			return {"windows": [{"hwnd": 7, "process": "WhatsApp.Root", "title": "WhatsApp"}]}
		if cmd == "windows.focus":
			return {"focused": True}
		if cmd == "ui.snapshot":
			e = [{"ref": "search", "role": "edit", "name": "Search or start a new chat", "y": 10}]
			e += [{"ref": f"p{i}", "role": "row", "name": f"{p} 10:53 PM hey", "y": 60 * (i + 1)} for i, p in enumerate(self.people) if self.search and p.lower().startswith(self.search.lower())]
			if self.search:
				e += [{"ref": "h", "role": "row", "name": "Messages", "y": 600}, {"ref": "old", "role": "row", "name": f"{self.search} 11/10/2026 an old message", "y": 640}]
			e += [{"ref": "box", "role": "edit", "name": f"Type a message to {self.open_chat}", "value": self.box, "y": 900}] + [{"ref": "m", "role": "text", "name": t, "y": 500} for t in self.sent]
			return {"elements": e + ([{"ref": "send", "role": "button", "name": "Send", "y": 900}] if self.box else [])}
		if cmd == "ui.act":
			if a["ref"] == "search":
				self.search = a["value"]
			elif a["ref"].startswith("p"):
				self.open_chat = self.people[int(a["ref"][1:])]
			elif a["ref"] == "box":
				self.box = a["value"]
				if self.after_typing:
					self.after_typing(self)
				return {"verified": True}
			elif a["ref"] == "send":
				if self.arrives:
					self.sent.append(self.box)
				self.box = ""
			return {"done": True}
		return {}


@pytest.fixture
def messenger(rig):  # noqa: F811
	_, assistant, _, _ = rig

	def make(phone, yes=True, before_yes=None):
		skill, asked = MessageSkill(assistant), []
		skill.patience = 0.5

		async def ask(kind, title, details, danger=False):
			asked.append(title)
			if before_yes:
				before_yes()
			return yes

		assistant.confirmations.ask = ask
		assistant.desktop = phone
		return skill, asked

	return make


async def test_a_message_goes_to_the_person_the_app_names_after_a_yes(messenger):
	phone = Phone()
	skill, asked = messenger(phone)
	result = await skill.send_message("raunak", "hello")
	assert result["ok"] and phone.sent == ["hello"]
	assert asked == ["Send this to Raunak Shrestha on WhatsApp: “hello”?"]


async def test_no_message_without_a_yes_a_match_or_the_same_chat(messenger):
	phone = Phone()
	skill, _ = messenger(phone, yes=False)
	assert (await skill.send_message("raunak", "hello"))["refused"] and phone.sent == [] and phone.box == ""
	skill, asked = messenger(Phone(people=("Raunaksha",)))
	assert not (await skill.send_message("raunak", "hello"))["ok"] and asked == []  # a longer name is a different person
	phone = Phone()
	skill, _ = messenger(phone, before_yes=lambda: setattr(phone, "open_chat", "Sita"))
	assert "chat changed" in (await skill.send_message("raunak", "hello"))["say"] and phone.sent == []


async def test_two_people_with_the_same_start_are_never_guessed_between(messenger):
	phone = Phone(people=("Raunak Shrestha", "Raunak Work"))
	skill, asked = messenger(phone)
	result = await skill.send_message("raunak", "hello")
	assert "Raunak Shrestha, Raunak Work" in result["say"] and result["private"] and asked == [] and phone.open_chat == "Sita"
	phone = Phone(people=("Raunak", "Raunak"))
	skill, asked = messenger(phone)
	assert "More than one chat" in (await skill.send_message("raunak", "hello"))["say"] and asked == []
	phone = Phone(people=("Raunak Work", "Raunak"))  # the exact name is a choice, not a guess
	skill, asked = messenger(phone)
	assert (await skill.send_message("raunak", "hello"))["ok"] and asked == ["Send this to Raunak on WhatsApp: “hello”?"]


@pytest.mark.parametrize("change", [lambda p: setattr(p, "open_chat", "Sita"), lambda p: setattr(p, "box", "hello and more")])
async def test_what_was_approved_is_checked_again_right_before_sending(messenger, change):
	phone = Phone()
	phone.after_typing = change
	skill, _ = messenger(phone)
	assert not (await skill.send_message("raunak", "hello"))["ok"] and phone.sent == []


async def test_an_unsent_draft_is_kept_and_an_unseen_message_is_not_called_sent(messenger):
	phone = Phone(open_chat="Raunak")
	phone.box = "half written"
	skill, asked = messenger(phone)
	assert "unsent draft" in (await skill.send_message("Raunak", "hello"))["say"] and asked == []
	phone = Phone(arrives=False)
	skill, _ = messenger(phone)
	real, skill._until = skill._until, lambda h, f, s=None: real(h, f, 0.3)
	assert not (await skill.send_message("raunak", "hello"))["ok"]


def test_the_closest_track_wins():
	rows = [{"role": "button", "name": n} for n in ("Play", "Play Blue Moon by takeo", "Play Blinding Lights by The Weeknd", "Play Blinding Lights (Cover) by Someone Else")]
	assert best_track("blinding lights the weeknd", rows)[1] == "Blinding Lights by The Weeknd"
	assert best_track("completely different", rows) is None


async def test_spotify_says_playing_only_when_windows_does(rig):  # noqa: F811
	_, assistant, _, _ = rig
	state = {"status": "paused", "title": "Old", "app": "Spotify.exe", "artist": ""}

	class Player:
		available, starts = True, True

		async def call(self, cmd, timeout=0, **a):
			if cmd == "windows.list":
				return {"windows": [{"hwnd": 5, "process": "Spotify", "title": "Spotify"}]}
			if cmd == "media.status":
				return {"sessions": [dict(state)]}
			if cmd == "ui.snapshot":
				return {"elements": [{"ref": "t", "role": "button", "name": "Play Blinding Lights by The Weeknd", "y": 1}]}
			if cmd == "ui.act" and self.starts:
				state.update(status="playing", title="Blinding Lights", artist="The Weeknd")
			return {}

	assistant.desktop = Player()
	assert (await SpotifySkill(assistant).play("blinding lights"))["say"] == "Playing Blinding Lights by The Weeknd."


def test_code_is_split_from_what_the_model_wraps_around_it():
	assert split_code("```python\n# rename_photos.py\nimport os\n```", "a python script") == ("rename_photos.py", "import os\n")
	assert split_code("Here you go:\n```js\nlet a = 1;\n```\nEnjoy!", "write a javascript counter") == ("counter.js", "let a = 1;\n")
	name, code = split_code("# ../../evil.py\nprint(1)", "write a python script that prints one")
	assert "/" not in name and name.endswith(".py")
