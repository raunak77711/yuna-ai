"""Tasks, habits, focus mode, Spotify, messages, code and the magnifier: words to actions, and what each one refuses."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from test_windows import rig, said, until  # noqa: F401 - rig is a fixture
from yuna_agent.assistant import route_locally
from yuna_agent.messages import MessageSkill
from yuna_agent.music import TRACK, SpotifySkill, best_track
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


# ---- Spotify: the exact song, played and verified -------------------------------------------------------------------

def _rows(*names):
	return [{"ref": f"r.{i}", "role": "button", "name": n, "x": 100, "y": 100 + 60 * i, "w": 40, "h": 40, "page": True} for i, n in enumerate(names, 1)]


def test_the_requested_artist_must_be_the_one_credited():
	from yuna_agent.music import best_track, rank_tracks
	rows = _rows("Play Blinding Lights by Glass Animals", "Play Blinding Lights (Remix) by The Weeknd, Rosalía", "Play Blinding Lights by The Weeknd")
	assert best_track("Blinding Lights by The Weeknd", rows)[1] == "Blinding Lights by The Weeknd"
	assert [r[3] for r in rank_tracks("Blinding Lights by The Weeknd", rows)] == ["Blinding Lights", "Blinding Lights (Remix)"]  # the other artist is out


def test_a_cover_that_names_the_original_artist_in_its_title_is_not_the_original():
	from yuna_agent.music import best_track
	rows = _rows("Play Blinding Lights (Made Famous by The Weeknd) by Hits Selection", "Play Blinding Lights by The Weeknd")
	assert best_track("Blinding Lights by The Weeknd", rows)[1] == "Blinding Lights by The Weeknd"
	assert best_track("Blinding Lights by The Weeknd", rows[:1]) is None  # artist 'Hits Selection' is not The Weeknd


def test_only_the_results_page_is_read_not_the_now_playing_panel_or_sidebar():
	from yuna_agent.music import best_track
	panel = {"ref": "p", "role": "button", "name": "Play Blinding Lights by The Weeknd", "in": "aside"}
	assert best_track("Blinding Lights by The Weeknd", [panel]) is None
	assert best_track("Blinding Lights by The Weeknd", [{**panel, "in": "main"}]) is not None


def test_a_remix_wins_only_when_it_was_asked_for():
	from yuna_agent.music import best_track
	rows = _rows("Play Levitating (Remix) by Dua Lipa", "Play Levitating by Dua Lipa")
	assert best_track("levitating by dua lipa", rows)[1] == "Levitating by Dua Lipa"
	assert best_track("levitating remix by dua lipa", rows)[1] == "Levitating (Remix) by Dua Lipa"


def test_the_same_title_by_two_artists_is_ambiguous_only_when_no_artist_was_named():
	from yuna_agent.music import is_ambiguous
	rows = _rows("Play Stay by Rihanna", "Play Stay by The Kid LAROI, Justin Bieber")
	assert is_ambiguous("stay", rows)
	assert not is_ambiguous("stay by rihanna", rows)


def test_a_sign_in_page_is_recognised_and_a_signed_in_one_is_not():
	from yuna_agent.music import needs_sign_in
	assert needs_sign_in([{"role": "button", "name": "Log in"}, {"role": "button", "name": "Sign up"}])
	assert not needs_sign_in([{"role": "button", "name": "Log in"}, {"role": "edit", "name": "What do you want to play?"}])


def test_ads_are_not_the_song_and_only_the_song_counts():
	from yuna_agent.music import is_ad, playing_matches
	assert is_ad({"status": "playing", "title": "Advertisement", "artist": ""}, "Blinding Lights")
	assert is_ad({"status": "playing", "title": "Get Premium", "artist": "Spotify"}, "Blinding Lights")
	assert not is_ad({"status": "playing", "title": "Blinding Lights", "artist": "The Weeknd"}, "Blinding Lights")
	assert not playing_matches("Blinding Lights", "The Weeknd", {"status": "playing", "title": "Blinding Lights", "artist": "Glass Animals"})
	assert not playing_matches("Blinding Lights", "The Weeknd", {"status": "paused", "title": "Blinding Lights", "artist": "The Weeknd"})
	assert playing_matches("Blinding Lights", "The Weeknd", {"status": "playing", "title": "Blinding Lights", "artist": "The Weeknd"})


class FakeSpotify:
	"""Windows' media session says what Spotify is doing; a click only changes it when `starts` says so."""

	available = True

	def __init__(self, rows, starts="invoke", session=None):
		self.rows, self.starts, self.calls = rows, starts, []
		self.state = session or {"status": "paused", "title": "Old", "app": "Spotify.exe", "artist": ""}

	async def call(self, cmd, timeout=0, **a):
		self.calls.append((cmd, a))
		if cmd == "windows.list":
			return {"windows": [{"hwnd": 5, "process": "Spotify", "title": "Spotify"}]}
		if cmd == "media.status":
			return {"sessions": [dict(self.state)]}
		if cmd == "ui.snapshot":
			return {"elements": self.rows}
		if cmd == "ui.act" and self.starts == "invoke":
			row = next((r for r in self.rows if r["ref"] == a.get("ref")), None)
			title, artist = TRACK.match(row["name"]).group("title", "artist") if row and TRACK.match(row["name"]) else ("Blinding Lights", "The Weeknd")
			self.state.update(status="playing", title=title, artist=artist)
		if cmd == "media.control" and a.get("action") == "next":
			self.state.update(status="playing", title="Save Your Tears", artist="The Weeknd")
		if cmd == "mouse" and a.get("action") == "click" and self.starts == "pointer":
			self.state.update(status="playing", title="Blinding Lights", artist="The Weeknd")
		if cmd == "screen.grab":
			return {"hwnd": 5, "rect": {"x": 0, "y": 0, "w": 1920, "h": 1080}, "dpi": 96, "scale": 1.0, "width": 1920, "height": 1080, "foreground": True, "covered": False, "thumb": "AAAA"}
		return {}


async def test_spotify_plays_the_exact_song_and_names_it(rig):  # noqa: F811
	_, assistant, _, _ = rig
	player = assistant.desktop = FakeSpotify(_rows("Play Blinding Lights by Glass Animals", "Play Blinding Lights by The Weeknd"))
	result = await SpotifySkill(assistant).play("Blinding Lights by The Weeknd")
	assert result["ok"] and result["say"] == "Playing Blinding Lights by The Weeknd."
	clicked = [a["ref"] for cmd, a in player.calls if cmd == "ui.act"]
	assert clicked == ["r.2"]  # the Weeknd's row, not the first one


async def test_spotify_moves_the_pointer_onto_the_row_when_its_control_does_nothing(rig):  # noqa: F811
	_, assistant, _, _ = rig
	player = assistant.desktop = FakeSpotify(_rows("Play Blinding Lights by The Weeknd"), starts="pointer")
	skill = SpotifySkill(assistant)
	real, skill._confirm = skill._confirm, lambda t, a, b, wait=9, playlist=False: real(t, a, b, wait=0.8, playlist=playlist)
	result = await skill.play("Blinding Lights by The Weeknd")
	assert result["ok"]
	moves = [a["action"] for cmd, a in player.calls if cmd == "mouse"]
	assert moves == ["hover", "click"]  # hover first: the play button only shows while the pointer is on the row
	assert all(a.get("expect_hwnd") == 5 for cmd, a in player.calls if cmd == "mouse")  # grounded in the window as it was seen


async def test_spotify_does_not_claim_playing_when_nothing_started(rig):  # noqa: F811
	_, assistant, _, _ = rig
	player = assistant.desktop = FakeSpotify(_rows("Play Blinding Lights by The Weeknd"), starts="never")
	skill = SpotifySkill(assistant)
	real, skill._confirm = skill._confirm, lambda t, a, b, wait=9, playlist=False: real(t, a, b, wait=0.8, playlist=playlist)
	result = await skill.play("Blinding Lights by The Weeknd")
	assert not result["ok"] and "hasn't started" in result["say"]
	assert [a["action"] for cmd, a in player.calls if cmd == "mouse"] == ["hover", "click"]  # one grounded attempt, then it stops


async def test_spotify_signed_out_is_reported_not_worked_around(rig):  # noqa: F811
	_, assistant, _, _ = rig
	player = assistant.desktop = FakeSpotify([{"ref": "a", "role": "button", "name": "Log in"}, {"ref": "b", "role": "button", "name": "Sign up"}])
	result = await SpotifySkill(assistant).play("Blinding Lights by The Weeknd")
	assert not result["ok"] and "sign in" in result["say"]
	assert not [1 for cmd, _ in player.calls if cmd in ("ui.act", "mouse", "keys.type")]  # no typing, no clicking


async def test_spotify_says_an_ad_is_first_and_waits_for_the_song(rig):  # noqa: F811
	_, assistant, _, said = rig
	player = assistant.desktop = FakeSpotify(_rows("Play Blinding Lights by The Weeknd"), starts="never", session={"status": "playing", "title": "Advertisement", "artist": "", "app": "Spotify.exe"})
	skill = SpotifySkill(assistant)
	original = player.call

	async def later(cmd, timeout=0, **a):
		if cmd == "media.status" and len([c for c, _ in player.calls if c == "media.status"]) > 5:
			player.state.update(status="playing", title="Blinding Lights", artist="The Weeknd")  # the ad ended
		return await original(cmd, timeout, **a)

	player.call = later
	result = await skill.play("Blinding Lights by The Weeknd")
	assert result["ok"] and "Blinding Lights" in result["say"]


async def test_not_that_one_stays_on_spotify_and_plays_a_different_recording(rig):  # noqa: F811
	_, assistant, _, _ = rig
	player = assistant.desktop = FakeSpotify(_rows("Play Blinding Lights by The Weeknd", "Play Blinding Lights - Live by The Weeknd"))
	first = await assistant.play_music("Blinding Lights by The Weeknd", "spotify")
	assert first["ok"] and assistant.context.last_music["app"] == "spotify" and assistant.context.last_music["labels"] == ["Blinding Lights by The Weeknd"]
	second = await assistant.next_song(alternative=True)
	assert second["ok"] and "Live" in second["say"]
	assert [a["ref"] for cmd, a in player.calls if cmd == "ui.act"] == ["r.1", "r.2"]  # a different row, in Spotify, not YouTube
	third = await assistant.next_song(alternative=True)
	assert not third["ok"] and "another match" in third["say"]  # nothing else is a match: said, not guessed


async def test_next_on_spotify_says_the_new_song_only_when_windows_reports_it(rig):  # noqa: F811
	_, assistant, _, _ = rig
	player = assistant.desktop = FakeSpotify(_rows("Play Blinding Lights by The Weeknd"))
	await assistant.play_music("Blinding Lights by The Weeknd", "spotify")
	result = await assistant.next_song()
	assert result["ok"] and result["say"] == "Next up: Save Your Tears by The Weeknd."
	assert ("media.control", {"action": "next", "app": "spotify"}) in player.calls
	player.call, real = player.call, player.call

	async def stuck(cmd, timeout=0, **a):
		return {} if cmd == "media.control" else await real(cmd, timeout, **a)

	player.call = stuck
	player.state.update(title="Save Your Tears")
	assert "hasn't moved" in (await assistant.next_song())["say"]
