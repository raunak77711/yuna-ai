"""Pause and continue, said the way people say them: with a 'please' or an 'okay' in front, and never when the word is
only part of something else."""

import pytest

from yuna_agent import intents


def kind(said):
	return intents.classify(said, question_pending=False, approval_pending=False).kind


@pytest.mark.parametrize("said", ["pause", "wait", "hold on", "hang on", "one second", "wait a second", "please wait", "okay hold on", "uh, wait", "hey yuna, pause"])
def test_pause_in_the_ways_it_is_said(said):
	assert kind(said) == "pause", said


@pytest.mark.parametrize("said", ["continue", "resume", "go on", "carry on", "keep going", "please continue", "okay, continue", "ok go on", "uh keep going", "yuna resume"])
def test_continue_in_the_ways_it_is_said(said):
	assert kind(said) == "continue", said


@pytest.mark.parametrize("said", ["waiting room hours", "resumes are due friday", "continental breakfast", "pausing is not an option"])
def test_words_that_only_start_the_same_are_not_commands(said):
	assert kind(said) not in ("pause", "continue"), said


def test_stop_beats_pause_when_both_are_said():
	assert kind("wait, stop") == "stop"
	assert kind("please stop, hold on") == "stop"
