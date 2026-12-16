import asyncio

import pytest

from yuna_agent import extras, writing
from yuna_agent.routes import PATTERNS


def route(said: str):
	for pattern, build in PATTERNS:
		if (m := pattern.match(said)) and (made := build(m)):
			return made
	return None


@pytest.mark.parametrize("said, tool", [
	("open chats in instagram", "open_chats"),
	("open my instagram messages", "open_chats"),
	("log me out of instagram", "sign_out"),
	("show me where the search box is", "point_at"),
	("draw a triangle", "draw"),
	("explain how rain works with a drawing", "draw"),
	("open the camera app and take a photo", "camera_photo"),
	("improve the post", "improve_post"),
	("research solar panels", "research"),
	("write a pdf about rain", "write_document"),
	("make a report on bees as a word file", "write_document"),
	("show me a 3d model of a rocket", "draw"),
	("stop the research", "stop_research"),
	("post hi on linkedin", "publish_post"),
])
def test_phrases(said, tool):
	assert route(said)[0] == tool


def test_a_scene_is_read_out_of_a_chatty_answer():
	title, steps = extras.parse_scene('Sure!\n{"title": "Rain", "steps": [{"say": "Water rises.", "svg": "<circle r=\\"3\\"/>"}]}')
	assert title == "Rain" and steps[0]["say"] == "Water rises."
	assert extras.parse_scene("no drawing here") is None and extras.parse_scene('{"steps": []}') is None


@pytest.mark.parametrize("request_text, words", [
	("post hi on linkedin", "hi"),
	("write a linkedin post saying we are hiring", "we are hiring"),
	("write a linkedin post about my new job", ""),
	("post about the monsoon", ""),
])
def test_only_words_that_were_said_are_used_as_the_post(request_text, words):
	assert writing.said_words(request_text) == words


def test_a_request_with_no_subject_is_asked_about():
	assert writing.NO_SUBJECT.match("write a linkedin post")
	assert not writing.NO_SUBJECT.match("write a linkedin post about my job")


def test_a_required_marker_is_not_part_of_a_fields_name():
	from yuna_agent.surfaces import REQUIRED_TAIL

	for seen, label in (("Full Name Required question", "Full Name"), ("Email (required)", "Email"), ("Are you required to travel", "Are you required to travel")):
		assert REQUIRED_TAIL.sub("", seen).rstrip(":* ") == label


@pytest.mark.parametrize("before, after, approved", [("yes send it", "", False), ("", "yes", True), ("", "yes no don't", False), ("", "yes, हैन पर्दैन", False), ("", "ho, pardaina", False), ("", "yes rok", False), ("", "हो, हुन्छ", True), ("", "yes नपठाऊ", False), ("", "हो, हुँदैन", False), ("", "yes पर्ख", False), ("", "ho, hunna", False), ("", "yes, send it to nobody", False), ("", "yes please post it", True)])
async def test_only_words_said_after_a_question_answer_it(before, after, approved):
	from types import SimpleNamespace

	from yuna_agent.confirm import Confirmations
	from yuna_agent.events import EventBus
	from yuna_agent.gemini import LiveBridge

	confirmations = Confirmations(EventBus(), ttl_s=0.2)
	bridge = LiveBridge(SimpleNamespace(), SimpleNamespace(confirmations=confirmations), None)
	if before:
		bridge._hear(before)
		bridge._user_turn_text = before
	asking = asyncio.create_task(confirmations.ask("permission", "May I?", []))
	await asyncio.sleep(0)
	if after:
		bridge._hear(after)
	await bridge._dispatch("respond_to_approval", {"approve": "yes"})
	assert await asking is approved


@pytest.mark.parametrize("in_the_box, published", [("Hello everyone, we are hiring", True), ("Hello everyone, we are hiring AND SOMETHING ELSE", False)])
async def test_publishing_needs_the_whole_approved_text_in_the_box(in_the_box, published):
	from types import SimpleNamespace

	text, clicked = "Hello everyone, we are hiring", []

	async def call(cmd, timeout=12, **args):
		if cmd == "windows.list":
			return {"windows": [{"hwnd": 1, "title": "Feed | LinkedIn", "process": "vivaldi"}]}
		if cmd == "ui.snapshot":
			box = [{"ref": "s1.0", "role": "edit", "name": "Text editor", "x": 100, "y": 100, "w": 500, "h": 200}, {"ref": "s1.2", "role": "button", "name": "Post", "x": 10, "y": 700, "w": 90, "h": 40}]
			return {"elements": box + ([] if clicked else [{"ref": "s1.1", "role": "button", "name": "Post", "x": 540, "y": 340, "w": 60, "h": 30}])}
		if cmd == "ui.act" and args["action"] == "read":
			return {"value": in_the_box}
		if cmd == "ui.act":
			clicked.append(args["ref"])
		return {}

	async def yes(*a, **k):
		return True

	assistant = SimpleNamespace(browse=SimpleNamespace(pages=None), desktop=SimpleNamespace(call=call), confirmations=SimpleNamespace(ask=yes))
	skill = writing.WritingSkill(assistant)
	skill.last_text, skill.patience = text, 0.1
	result = await skill.publish_on_screen("LinkedIn")
	assert result["ok"] is published and clicked == (["s1.1"] if published else [])


def test_only_known_shapes_with_numbers_reach_the_model_view():
	title, _, parts = extras.parse_model('{"title": "Hut", "parts": [{"shape": "box", "at": [0,0,0], "size": [2,2,2], "color": "red"}, {"shape": "script", "at": [0,0,0], "size": [1,1,1]}, {"shape": "cone", "at": [0], "size": [1,1,1]}]}')
	assert title == "Hut" and len(parts) == 1 and parts[0]["color"] == "#d9c7a3"
	assert extras.parse_model("nothing") is None and extras.file_name("what's up / in \\ here?") == "whats up in here"
