"""The immediate stop: said however a person interrupts, it ends the task at once and never waits for a model; and words
that only look like it ('don't stop', 'stopwatch') do not."""

import pytest

from yuna_agent import intents


def kind(said, question=False, approval=False):
	return intents.classify(said, question_pending=question, approval_pending=approval).kind


@pytest.mark.parametrize(
	"said",
	[
		"stop", "Stop!", "stop it", "stop that", "stop everything", "cancel", "cancel that", "never mind", "abort",
		"please stop", "okay stop", "okay, stop", "uh stop", "um, cancel that", "no stop", "no, cancel", "hey stop", "wait, stop", "just stop",
		"Hey Yuna, please stop", "yuna stop", "stop stop", "stop, stop",
		"enough", "that's enough", "okay enough", "enough already", "that is enough",
		"रोक", "रोक्नुहोस्", "ruka", "ruk", "ruknus", "roka",
	],
)
def test_every_natural_way_of_saying_stop_stops(said):
	assert kind(said) == "stop", said


@pytest.mark.parametrize("said", ["don't stop", "do not stop", "stopwatch", "keep going and don't stop", "bus stop near me", "enough money for a taxi", "that's not enough"])
def test_words_that_only_look_like_stop_do_not_stop_anything(said):
	assert kind(said) != "stop", said


def test_enough_is_an_answer_when_she_has_asked_something():
	assert kind("enough", question=True) != "stop"
	assert kind("that's enough", approval=True) != "stop"
	assert kind("stop", question=True, approval=True) == "stop"  # the real word always works


def test_stop_talking_mutes_her_voice_and_does_not_cancel_the_task():
	for said in ("stop talking", "please be quiet", "shut up"):
		assert kind(said) == "speech_mute", said
