"""The desktop assistant layer: routing (English, Nepali, romanized Nepali), the agent<->shell desktop contract, stop and
supersede semantics, Nepali approval grounding, and YouTube result choice. Deterministic: a scripted shell, no network."""

from __future__ import annotations

import asyncio
import base64

import pytest

from yuna_agent import intents
from yuna_agent.assistant import Assistant, detect_language, route_locally
from yuna_agent.contracts import EventType
from yuna_agent.desktop import DesktopBridge, DesktopError, DesktopUnavailable
from yuna_agent.events import EventBus
from yuna_agent.media import pick, score
from yuna_agent.store import Store

KEY = base64.urlsafe_b64encode(b"k" * 32).decode()


# ---------------------------------------------------------------------------------------------- local routing

@pytest.mark.parametrize(
	"said, tool, args",
	[
		("Turn the volume down to 30 percent.", "set_volume", {"level": 30}),
		("Set the volume to 45", "set_volume", {"level": 45}),
		("Volume अलि कम गर न।", "set_volume", {"change": "down"}),
		("अलि volume घटाऊ न।", "set_volume", {"change": "down"}),
		("Volume kam kara na.", "set_volume", {"change": "down"}),
		("volume badhau", "set_volume", {"change": "up"}),
		("Mute", "set_volume", {"change": "mute"}),
		("Pause the music.", "media_control", {"action": "pause"}),
		("Pause it", "media_control", {"action": "pause"}),
		("Next song", "media_control", {"action": "next"}),
		("अर्को गीत", "media_control", {"action": "next"}),
		("Play Blinding Lights", "play_music", {"query": "blinding lights"}),
		("Play Pearls by Sade on YouTube", "play_music", {"query": "pearls by sade"}),
		("Hey Yuna, open Spotify.", "open_app", {"name": "spotify"}),
		("Spotify खोल।", "open_app", {"name": "spotify"}),
		("Open Downloads.", "open_folder", {"folder": "downloads"}),
		("Take a screenshot.", "take_screenshot", {}),
		("Switch to the previous application.", "switch_window", {"target": "previous"}),
		("Hide Yuna", "hide_yuna", {}),
		("What's the weather in Pokhara today?", "get_weather", {"place": "pokhara"}),
		("आज Kathmandu को weather कस्तो छ?", "get_weather", {"place": "kathmandu"}),
	],
)
def test_common_commands_route_without_a_model(said, tool, args):
	assert route_locally(said) == (tool, args)


@pytest.mark.parametrize("said", ["त्यो होइन, अर्को वाला खोल।", "tyo hoina arko wala", "That's not it", "Not that one"])
def test_not_that_one_asks_for_another_result(said):
	assert route_locally(said)[0] in ("_alternative_song",)


@pytest.mark.parametrize(
	"said",
	[
		"VS Code खोल अनि हाम्रो project run गर।",  # compound: the planner sequences it
		"Chrome खोलेर आजको news देखाऊ।",
		"Open VS Code and then load our Yuna project",
		"यो email लाई professional English मा लेखिदेऊ।",  # rewrite: needs the model
		"Fill this form using my profile.",  # forms stay with the controller
		"What is this website for?",
	],
)
def test_compound_and_open_requests_are_left_to_the_planner(said):
	assert route_locally(said) is None


@pytest.mark.parametrize(
	"said",
	[
		"play blinding lights and turn the volume down",  # one route would play OR change the volume, and drop the other
		"open youtube and search for cats",  # would try to open an app called 'youtube and search for cats'
		"open chrome and open notepad",
		"close notepad and open chrome",
		"volume down and pause the music",
		"open notepad and play music",
		"open spotify and play blinding lights and turn the volume down",
		"mute the sound and pause",
	],
)
def test_two_commands_joined_by_and_are_left_to_the_planner(said):
	assert route_locally(said) is None


@pytest.mark.parametrize(
	"said, tool",
	[
		("open spotify and play blinding lights by the weeknd", "play_music"),  # one command: Spotify, then that song
		("can you open spotify and play blinding lights", "play_music"),
		("play rock and roll", "play_music"),  # 'and' inside a title
		("play black and white", "play_music"),
		("set a timer for 5 minutes and 30 seconds", "set_timer"),
		("remind me to call mom and send the report at 5", "set_reminder"),  # the verb belongs to the reminder's own words
	],
)
def test_a_single_command_that_contains_and_stays_one_route(said, tool):
	assert route_locally(said)[0] == tool


@pytest.mark.parametrize(
	"said, tool, args",
	[
		("put on starboy", "play_music", {"query": "starboy"}),
		("put on blinding lights by the weeknd", "play_music", {"query": "blinding lights by the weeknd"}),
		("throw on some coldplay", "play_music", {"query": "some coldplay"}),
		("i want to listen to shape of you", "play_music", {"query": "shape of you"}),
		("i wanna hear despacito", "play_music", {"query": "despacito"}),
		("let's listen to believer", "play_music", {"query": "believer"}),
		("skip this", "media_control", {"action": "next"}),
		("skip this song", "media_control", {"action": "next"}),
		("skip it", "media_control", {"action": "next"}),
	],
)
def test_everyday_ways_to_ask_for_a_song_or_a_skip_route_without_a_model(said, tool, args):
	assert route_locally(said) == (tool, args)


@pytest.mark.parametrize("said", ["put on my jacket", "put on a timer for ten minutes", "put on the lights", "listen to me", "i want to listen to this", "skip this paragraph", "i want to hear a joke", "i wanna hear the weather", "hear me out", "listen to the news"])
def test_put_on_and_listen_to_are_not_always_music(said):
	routed = route_locally(said)
	assert routed is None or routed[0] != "play_music", routed


def test_language_detection():
	assert detect_language("Open Spotify") == "en"
	assert detect_language("स्पोटिफाई खोल") == "ne"
	assert detect_language("Spotify खोल") == "mixed"
	assert detect_language("volume kam gara na") == "ne"


def test_nepali_control_words():
	assert intents.classify("रोक", question_pending=False, approval_pending=False).kind == "stop"
	assert intents.classify("हुन्छ, submit गर", question_pending=False, approval_pending=True).kind == "approve"
	assert intents.classify("हो।", question_pending=False, approval_pending=True).kind == "approve"
	assert intents.classify("होइन", question_pending=False, approval_pending=True).kind == "deny"
	assert intents.WAKE.search("ए युना, Spotify खोल")
	assert intents.strip_wake("ए युना, Spotify खोल") == "Spotify खोल"


# ---------------------------------------------------------------------------------------------- the shell contract

class FakeShell:
	"""Answers desktop_request events the way the Electron shell + yuna-winhost would."""

	def __init__(self, bus: EventBus, bridge: DesktopBridge, answers: dict, delay: float = 0.0) -> None:
		self.bus, self.bridge, self.answers, self.delay = bus, bridge, answers, delay
		self.requests: list[tuple[str, dict]] = []
		self._id, self.queue = bus.subscribe()
		self.task = asyncio.create_task(self.run())

	async def run(self):
		while True:
			event = await self.queue.get()
			if event.event_type != EventType.desktop_request:
				continue
			payload = event.payload
			self.requests.append((payload["cmd"], payload["args"]))
			answer = self.answers.get(payload["cmd"], {"ok": True, "result": {}})
			if callable(answer):
				answer = answer(payload["args"])
			if self.delay:
				await asyncio.sleep(self.delay)
			self.bridge.resolve(payload["request_id"], answer.get("ok", True), answer.get("result"), answer.get("error"))


def make(tmp_path, answers, delay=0.0):
	bus = EventBus()
	bridge = DesktopBridge(bus)
	bridge.hello("test")
	store = Store(str(tmp_path), KEY)
	assistant = Assistant(bus, controller=None, desktop=bridge, brain=None, store=store, browser=None)
	shell = FakeShell(bus, bridge, answers, delay)
	_, said = bus.subscribe()
	return assistant, shell, bus, said


def spoken(queue) -> list[str]:
	out = []
	while not queue.empty():
		event = queue.get_nowait()
		if event.event_type == EventType.say:
			out.append(event.payload["text"])
	return out


async def test_volume_is_reported_from_what_windows_says(tmp_path):
	assistant, shell, _, said = make(tmp_path, {"volume.set": {"result": {"before": {"level": 80, "muted": False}, "after": {"level": 30, "muted": False}}}})
	result = await assistant.run_tool("set_volume", {"level": 30})
	assert result["ok"] and result["level"] == 30
	assert shell.requests == [("volume.set", {"level": 30.0})]
	assert spoken(said) == ["Volume 30 percent."]


async def test_a_refused_desktop_action_is_reported_not_claimed(tmp_path):
	assistant, _, _, said = make(tmp_path, {"windows.previous": {"ok": False, "error": "There's no other window to switch to."}})
	result = await assistant.run_tool("switch_window", {"target": "previous"})
	assert not result["ok"]
	assert "no other window" in result["detail"]


async def test_unknown_commands_never_reach_the_shell(tmp_path):
	bridge = DesktopBridge(EventBus())
	bridge.hello("test")
	with pytest.raises(DesktopError):
		await bridge.call("shell.run", command="del *")


async def test_no_shell_means_an_honest_answer(tmp_path):
	bridge = DesktopBridge(EventBus())
	with pytest.raises(DesktopUnavailable):
		await bridge.call("volume.get")


async def test_desktop_requests_are_never_replayed_to_a_reconnecting_shell(tmp_path):
	assistant, shell, bus, _ = make(tmp_path, {"volume.get": {"result": {"level": 50, "muted": False}}})
	await assistant.run_tool("set_volume", {})
	_, replay = bus.subscribe(last_sequence=0)
	kinds = []
	while not replay.empty():
		kinds.append(replay.get_nowait().event_type)
	assert EventType.desktop_request not in kinds


async def test_late_or_unknown_results_are_ignored(tmp_path):
	bus = EventBus()
	bridge = DesktopBridge(bus)
	bridge.hello("test")
	bridge.resolve("dsk_unknown", True, {"x": 1}, None)  # nothing pending: no effect, no error
	with pytest.raises(DesktopError):
		await bridge.call("volume.get", timeout=0.05)  # no shell answers: bounded, not hanging


async def test_stop_cancels_a_running_slow_action_and_nothing_is_announced(tmp_path):
	launched = asyncio.Event()

	def slow_launch(args):
		launched.set()
		return {"result": {"launched": True, "window": {"title": "Spotify"}}}

	assistant, shell, _, said = make(tmp_path, {"apps.list": {"result": {"apps": [{"name": "Spotify", "app_id": "C:\\Spotify.exe"}]}}, "apps.launch": slow_launch}, delay=0.3)
	result = await assistant.run_tool("open_app", {"name": "Spotify"})
	assert result["started"]
	await asyncio.sleep(0.05)
	assert assistant.cancel_all()
	await asyncio.sleep(0.8)
	assert not any("open" in text.lower() for text in spoken(said))


async def test_a_newer_music_request_supersedes_the_older_one(tmp_path):
	assistant, _, _, said = make(tmp_path, {})
	order = []

	async def slow(query):
		order.append(f"start {query}")
		await asyncio.sleep(0.3)
		order.append(f"done {query}")
		return {"ok": True, "say": f"Playing {query}."}

	assistant.tools["play_music"].handler = slow
	await assistant.run_tool("play_music", {"query": "first"})
	await asyncio.sleep(0.05)
	await assistant.run_tool("play_music", {"query": "second"})
	await asyncio.sleep(0.5)
	assert "done first" not in order and "done second" in order
	assert spoken(said) == ["Playing second."]


async def test_typing_goes_to_the_window_the_user_was_in_and_never_into_passwords(tmp_path):
	answers = {
		"foreground": {"result": {"hwnd": 77, "title": "Untitled - Notepad", "process": "Notepad", "focused_element": {"editable": True, "password": False}}},
		"text.type": lambda args: {"result": {"typed": len(args["text"]), "window": {"title": "Untitled - Notepad"}}},
	}
	assistant, shell, _, _ = make(tmp_path, answers)
	await assistant.capture_foreground()
	result = await assistant.run_tool("type_text", {"text": "Dear Professor,\nI can't attend tomorrow."})
	assert result["ok"]
	assert shell.requests[-1] == ("text.type", {"text": "Dear Professor,\nI can't attend tomorrow.", "hwnd": 77})
	assistant.context.foreground["password"] = True
	refused = await assistant.run_tool("type_text", {"text": "secret"})
	assert not refused["ok"]
	assert [r for r in shell.requests if r[0] == "text.type"] == [shell.requests[-1]]  # nothing new was typed


async def test_yuna_own_window_is_never_the_typing_target(tmp_path):
	answers = {"foreground": {"result": {"hwnd": 5, "title": "Yuna", "process": "electron", "focused_element": {"editable": True}}}}
	assistant, _, _, _ = make(tmp_path, answers)
	assistant.context.foreground = {"hwnd": 77, "process": "Notepad"}
	await assistant.capture_foreground()
	assert assistant.context.foreground["hwnd"] == 77


async def test_app_matching_skips_uninstallers_and_prefers_exact_names(tmp_path):
	apps = [
		{"name": "Uninstall Spotify", "app_id": "u"},
		{"name": "Visual Studio Code", "app_id": "Microsoft.VisualStudioCode"},
		{"name": "Visual Studio Installer", "app_id": "vsi"},
		{"name": "Spotify", "app_id": "C:\\Spotify.exe"},
	]
	assistant, _, _, _ = make(tmp_path, {"apps.list": {"result": {"apps": apps}}})
	assert (await assistant.find_app("Spotify"))["app_id"] == "C:\\Spotify.exe"
	assert (await assistant.find_app("vs code"))["app_id"] == "Microsoft.VisualStudioCode"
	assert await assistant.find_app("photoshop") is None


async def test_preferences_are_opt_in_encrypted_and_deletable(tmp_path):
	assistant, _, _, _ = make(tmp_path, {})
	await assistant.run_tool("remember", {"key": "favourite_song", "value": "Pearls by Sade"})
	assert assistant.store.preferences()["favourite_song"]["value"] == "Pearls by Sade"
	raw = assistant.store._db.execute("SELECT value FROM preferences").fetchone()[0]
	assert b"Pearls" not in raw  # encrypted at rest
	await assistant.run_tool("forget", {"key": "favourite_song"})
	assert assistant.store.preferences() == {}


# ---------------------------------------------------------------------------------------------- YouTube choice

def test_youtube_choice_prefers_the_real_song_over_covers_and_requires_a_match():
	results = [
		{"title": "Pearls - Sade (Karaoke Version)", "channel": "Sing King", "url": "a"},
		{"title": "Sade - Pearls (Audio)", "channel": "Sade", "url": "b"},
		{"title": "Pearls (slowed + reverb)", "channel": "x", "url": "c"},
	]
	assert pick("Sade Pearls", results)["url"] == "b"
	assert pick("Pearls karaoke", results)["url"] == "a"  # asked for it explicitly
	assert pick("Bohemian Rhapsody", results) is None  # no clear match: say so, don't play something random
	assert score("blinding lights", {"title": "The Weeknd - Blinding Lights (Official Video)", "channel": "TheWeekndVEVO"}) > 1


# ---------------------------------------------------------------------------------------------- failures and recovery

async def test_a_failure_is_always_said_out_loud(tmp_path):
	assistant, _, _, said = make(tmp_path, {})

	async def broken():
		raise KeyError("bug")

	assistant.tools["take_screenshot"].handler = broken
	result = await assistant.run_tool("take_screenshot", {})
	assert not result["ok"]
	lines = spoken(said)
	assert lines and "went wrong" in lines[0]


async def test_music_reopens_a_closed_yuna_browser_once(tmp_path):
	from yuna_agent.browser.session import BrowserUnavailable

	assistant, shell, _, said = make(tmp_path, {"browser.open": {"result": {"running": True}}})
	calls = []

	async def play(query, exclude=None):
		calls.append(query)
		if len(calls) == 1:
			raise BrowserUnavailable("The Yuna browser isn't running.")
		return {"ok": True, "title": "Sade - Pearls (Audio)", "choice": {"url": "u"}}

	assistant.youtube.play = play
	result = await assistant.play_music("Pearls Sade")
	assert result["ok"] and calls == ["Pearls Sade", "Pearls Sade"]
	assert ("browser.open", {}) in shell.requests


async def test_bare_pause_without_a_form_controls_the_music(tmp_path):
	from fakes import FakeBrowser, text  # conftest puts tests on the path
	from yuna_agent.config import Settings
	from yuna_agent.controller import Controller
	from yuna_agent.permissions import PermissionGate

	assistant, shell, bus, _ = make(tmp_path, {"media.control": {"result": {"accepted": True, "after": {"status": "paused", "title": "Pearls"}}}})
	settings = Settings(local_token="t", allowed_domains=["localhost"], data_dir=str(tmp_path))
	controller = Controller(bus, FakeBrowser([[text("f1", "First name")]]), PermissionGate(["localhost"]), assistant.store, settings)
	controller.assistant = assistant

	async def no_tab(action):
		return {"ok": False, "reason": "no_tab"}

	assistant.youtube.control = no_tab
	await controller.utterance("Pause the music.", "keyboard")
	assert ("media.control", {"action": "pause"}) in shell.requests


async def test_not_that_one_runs_through_the_runner_and_is_announced(tmp_path):
	assistant, _, _, said = make(tmp_path, {})
	assistant.context.last_music = {"query": "pearls sade", "choice": {"url": "first"}, "skipped": []}
	seen = []

	async def play(query, exclude=None):
		seen.append(exclude)
		return {"ok": True, "title": "Sade - Pearls (Lyrics)", "choice": {"url": "second"}}

	assistant.youtube.play = play
	assert await assistant.handle("त्यो होइन, अर्को गीत")
	await asyncio.sleep(0.05)
	assert seen == [{"first"}]
	assert spoken(said)[-1] == "Playing Sade - Pearls (Lyrics)."


def test_push_to_talk_second_opinion_rules():
	from yuna_agent.assistant import needs_second_opinion

	assert needs_second_opinion("ভলিউমটা একটু কম করো না।", editable=False)  # Bengali script: a recognition error
	assert needs_second_opinion("ভলিউমটা একটু কম করো না।", editable=True)
	assert needs_second_opinion("भोलि अलि कम गर न।", editable=False)  # short Nepali command nothing understood
	assert not needs_second_opinion("सर, म भोलि कक्षामा आउन सक्दिन, माफ गर्नुहोस्।", editable=True)  # dictation: keep it
	assert not needs_second_opinion("Volume अलि कम गर न।", editable=False)  # already understood locally
	assert not needs_second_opinion("Who won the cricket match yesterday?", editable=False)  # English: plan directly


async def test_music_names_heard_in_nepali_are_respelled_for_youtube(tmp_path):
	assistant, _, _, _ = make(tmp_path, {})

	class FakeGemini:
		available = True

		async def music_search(self, query):
			return "Sade Pearls" if "साडे" in query else None

	assistant.brain = FakeGemini()
	searched = []

	async def play(query, exclude=None):
		searched.append(query)
		return {"ok": True, "title": "Sade - Pearls (Audio)", "choice": {"url": "u"}}

	assistant.youtube.play = play
	await assistant.play_music("YouTube मा साडेको परोस")
	await assistant.play_music("Blinding Lights on YouTube")
	assert searched == ["Sade Pearls", "Blinding Lights"]


async def test_that_song_means_the_last_song_and_acknowledgements_are_not_titles(tmp_path):
	assistant, _, _, _ = make(tmp_path, {})
	assistant.context.last_music = {"query": "Sade Pearls", "choice": {"url": "u"}, "skipped": []}
	searched = []

	async def play(query, exclude=None):
		searched.append(query)
		return {"ok": True, "title": "Sade - Pearls (Audio)", "choice": {"url": "u"}}

	assistant.youtube.play = play
	assert route_locally("हुन्छ हुन्छ त्यो गीत बजाउन एकचोटि।")[0] == "play_music"
	await assistant.run_tool(*route_locally("हुन्छ हुन्छ त्यो गीत बजाउन एकचोटि।"))
	await asyncio.sleep(0.05)
	assert searched == ["Sade Pearls"]


def test_play_requests_never_also_open_youtube_in_the_users_browser():
	from yuna_agent.assistant import redundant_browser_steps_removed

	steps = [
		{"tool": "open_website", "args_json": '{"site": "youtube"}'},
		{"tool": "play_music", "args_json": '{"query": "Seed by Pearls"}'},
	]
	assert [s["tool"] for s in redundant_browser_steps_removed(steps)] == ["play_music"]
	keep = [{"tool": "open_website", "args_json": '{"site": "news"}'}, {"tool": "play_music", "args_json": '{"query": "x"}'}]
	assert len(redundant_browser_steps_removed(keep)) == 2


def test_a_non_music_video_with_one_matching_word_is_not_played():
	results = [{"title": "22K Gold Seed Pearl Multi-Strand Necklace | J GPCH 5188", "channel": "Jewels", "url": "j"}]
	assert pick("Seed by Pearls", results) is None
	assert pick("Sade Pearls", [{"title": "Sade - Pearls (Audio)", "channel": "Sade", "url": "s"}])["url"] == "s"
