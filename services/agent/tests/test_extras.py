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
	("send the email", "send_email_draft"),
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
