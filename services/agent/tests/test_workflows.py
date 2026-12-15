"""Remembering how a task was done and doing it again: verified steps only, parameters not values, nothing sensitive."""

from test_windows import rig, said, until  # noqa: F401 - rig is a fixture

from yuna_agent import intents, workflows
from yuna_agent.workflows import Journal, build, fill

OK = {"ok": True, "say": "Done."}
BAD = {"ok": False, "say": "No."}


def journal_with(goal, *steps):
	journal = Journal()
	journal.begin(goal)
	for tool, args, result in steps:
		journal.record(tool, args, result)
	return journal


def test_a_finished_task_becomes_steps_with_parameters_not_values():
	journal = journal_with("Hey Yuna, open Spotify and play Blinding Lights by The Weeknd", ("open_app", {"name": "Spotify"}, OK), ("play_music", {"query": "Blinding Lights by The Weeknd", "app": "spotify"}, OK))
	body = build(journal, set(), set())
	assert body["kind"] == "tools" and body["name"] == "open spotify play blinding lights"
	assert [s["tool"] for s in body["steps"]] == ["open_app", "play_music"]
	assert body["steps"][1]["args"] == {"query": "{p2}", "app": "spotify"}  # the song is a parameter; the app choice stays fixed
	assert [p["default"] for p in body["parameters"]] == ["Spotify", "Blinding Lights by The Weeknd"]


def test_a_task_with_a_failed_step_is_not_remembered():
	journal = journal_with("play it", ("open_app", {"name": "Spotify"}, OK), ("play_music", {"query": "x"}, BAD))
	assert "didn't" in build(journal, set(), set()) or "don't save" in build(journal, set(), set())


def test_typing_and_sending_can_never_be_saved():
	for tool, args in (("type_text", {"text": "hello"}), ("send_message", {"to": "a", "text": "b"}), ("add_to_cart", {}), ("recycle_file", {"number": 1}), ("publish_post", {"text": "x"})):
		assert isinstance(build(journal_with("do it", (tool, args, OK)), set(), set()), str), tool


def test_values_that_look_like_credentials_or_personal_facts_are_asked_for_not_stored():
	journal = journal_with("search", ("search_youtube", {"query": "my password is hunter22"}, OK), ("open_website", {"site": "asha.rai@example.com"}, OK))
	body = build(journal, set(), set())
	assert [p["default"] for p in body["parameters"]] == [None, None] and all(p["ask"] for p in body["parameters"])
	assert "hunter22" not in str(body) and "example.com" not in str(body)
	journal = journal_with("open", ("open_folder", {"name": "Asha Rai taxes"}, OK))
	body = build(journal, {"Asha Rai"}, set())  # a fact from the owner's profile
	assert body["parameters"][0]["default"] is None and "Asha" not in str(body)


def test_remember_does_not_start_a_new_episode_but_the_next_request_does():
	journal = journal_with("open notepad", ("open_app", {"name": "Notepad"}, OK))
	journal.begin("remember how you did that")
	assert journal.episode()[0] == [("open_app", {"name": "Notepad"})]
	journal.begin("what's the weather")
	assert journal.episode()[0] == [("open_app", {"name": "Notepad"})]  # still the last finished task: the weather request ran nothing
	journal.record("get_weather", {"place": "Pokhara"}, OK)
	assert journal.episode()[0] == [("get_weather", {"place": "Pokhara"})]


def test_a_value_after_with_replaces_the_object_of_the_last_action():
	one = build(journal_with("play a song", ("play_music", {"query": "Blinding Lights"}, OK)), set(), set())
	assert fill(one, "Despacito")[0] == [("play_music", {"query": "Despacito"})]
	assert fill(one)[0] == [("play_music", {"query": "Blinding Lights"})]
	two = build(journal_with("both", ("open_app", {"name": "Spotify"}, OK), ("play_music", {"query": "x"}, OK)), set(), set())
	assert fill(two, "Despacito")[0] == [("open_app", {"name": "Spotify"}), ("play_music", {"query": "Despacito"})]  # "with X" is the last action's object
	assert "nothing to change" in fill(build(journal_with("quiet", ("media_control", {"action": "pause"}, OK)), set(), set()), "x")[1]


def test_a_secret_given_at_run_time_is_refused_not_passed_on():
	one = build(journal_with("play", ("play_music", {"query": "Blinding Lights"}, OK)), set(), set())
	assert "password" in fill(one, "my password 12345678901")[1]


def test_run_workflow_is_understood_with_and_without_a_value():
	assert intents.classify("run play a song workflow with Despacito", question_pending=False, approval_pending=False).slots == {"name": "play a song", "value": "Despacito"}
	assert intents.classify("run my morning workflow", question_pending=False, approval_pending=False).slots == {"name": "morning", "value": ""}


async def test_remember_then_run_repeats_each_step_once_and_stops_at_the_first_that_fails(rig):  # noqa: F811
	controller, assistant, _, bus = rig
	calls = []

	async def opener(name):
		calls.append(("open_app", name))
		return {"ok": True, "say": f"Opened {name}."}

	async def player(query, app=""):
		calls.append(("play_music", query))
		return {"ok": query != "broken", "say": f"Playing {query}." if query != "broken" else "Spotify didn't start it."}

	assistant.tools["open_app"].handler = opener
	assistant.tools["play_music"].handler = player
	await controller.utterance("open spotify and play despacito")
	await assistant.run_tool("open_app", {"name": "Spotify"})
	await assistant.run_tool("play_music", {"query": "Despacito", "app": "spotify"})
	await until(lambda: ("play_music", "Despacito") in calls)
	await controller.utterance("remember how you did that")
	saved = controller.store.workflows()
	assert len(saved) == 1 and saved[0]["body"]["kind"] == "tools"
	calls.clear()
	before = saved[0]["success_count"]  # saving counts as the first success
	await controller.utterance("run open spotify play despacito workflow with Blinding Lights")
	assert calls == [("open_app", "Spotify"), ("play_music", "Blinding Lights")]
	assert controller.store.workflows()[0]["success_count"] == before + 1
	calls.clear()
	await controller.utterance("run open spotify play despacito workflow with broken")
	assert calls == [("open_app", "Spotify"), ("play_music", "broken")]  # no retry of the failed step
	assert any("stopped at step 2 of 2" in line for line in said(bus))
	assert controller.store.workflows()[0]["success_count"] == before + 1  # a failed run is not a success
