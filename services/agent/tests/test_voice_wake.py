"""The wake-word and push-to-talk endpoints: what each may start, over a scripted recogniser."""

import time

import pytest

from test_voice_safety import AUTH, client_hearing
from yuna_agent import app as agent_app


def post(client, path, **params):
	return client.post(path, params=params, content=b"RIFF....", headers={**AUTH, "content-type": "audio/wav"}).json()


def eventually(condition, seconds=2.0):
	"""The command is started as a background task, so give it a moment instead of racing the response."""
	deadline = time.monotonic() + seconds
	while time.monotonic() < deadline:
		if condition():
			return True
		time.sleep(0.02)
	return condition()


def test_the_wake_phrase_alone_wakes_her_and_starts_nothing(monkeypatch):
	client, said, ran = client_hearing(monkeypatch, text="Hey Yuna")
	answer = post(client, "/v1/voice/wake")
	assert answer["wake"] is True and answer["command"] == ""
	time.sleep(0.1)
	assert ran == []


def test_the_wake_phrase_with_a_command_in_one_breath_runs_that_command(monkeypatch):
	client, _, ran = client_hearing(monkeypatch, text="Hey Yuna, open Spotify")
	answer = post(client, "/v1/voice/wake")
	assert answer["wake"] is True and answer["command"] == "open Spotify"
	assert eventually(lambda: ran == ["open Spotify"])


def test_the_microphone_test_and_the_live_handoff_hear_the_command_but_do_not_run_it(monkeypatch):
	for mode in ("test", "defer"):
		client, _, ran = client_hearing(monkeypatch, text="Hey Yuna, open Spotify")
		answer = post(client, "/v1/voice/wake", **{mode: "true"})
		assert answer["wake"] is True and answer["command"] == "open Spotify"
		time.sleep(0.1)
		assert ran == [], mode


def test_a_shaky_consequential_command_after_the_wake_phrase_is_not_run(monkeypatch):
	client, _, ran = client_hearing(monkeypatch, text="Hey Yuna, send the email to Asha", avg_logprob=-0.9)
	answer = post(client, "/v1/voice/wake")
	assert answer["wake"] is True  # she woke...
	time.sleep(0.1)
	assert ran == []  # ...but did not act on a guess


def test_speech_without_the_wake_phrase_does_not_wake_her(monkeypatch):
	for words in ("open Spotify please", "hey you there", "Thanks for watching"):
		client, _, ran = client_hearing(monkeypatch, text=words)
		assert post(client, "/v1/voice/wake")["wake"] is False, words
		assert ran == []


def test_the_bare_name_wakes_her_only_when_that_is_switched_on(monkeypatch):
	client, _, _ = client_hearing(monkeypatch, text="Yuna")
	assert post(client, "/v1/voice/wake")["wake"] is False
	assert post(client, "/v1/voice/wake", allow_bare="true")["wake"] is True


def test_a_wake_recording_whisper_is_unsure_about_is_ignored(monkeypatch):
	client, _, ran = client_hearing(monkeypatch, text="Hey Yuna, open Spotify", no_speech_prob=0.9)
	assert post(client, "/v1/voice/wake")["wake"] is False and ran == []


# ---------------------------------------------------------------------------------------------- push to talk


@pytest.fixture(autouse=True)
def local_only(monkeypatch):
	"""No cloud recogniser: push-to-talk falls back to the local Whisper this module scripts."""
	async def nothing(body, vocabulary):
		return None

	monkeypatch.setattr(agent_app.brain, "transcribe", nothing)
	monkeypatch.setattr(agent_app.assistant.context, "foreground", {})  # nothing editable in front: it is a command, not dictation


def test_push_to_talk_runs_clear_speech_as_a_command(monkeypatch):
	client, _, ran = client_hearing(monkeypatch, text="open the downloads folder")
	answer = post(client, "/v1/voice/ptt")
	assert answer["accepted"] is True and answer["mode"] == "assistant" and answer["text"] == "open the downloads folder"
	assert eventually(lambda: ran == ["open the downloads folder"])


def test_push_to_talk_does_not_act_on_a_shaky_consequential_request_and_says_what_it_heard(monkeypatch):
	client, said, ran = client_hearing(monkeypatch, text="delete my resume", avg_logprob=-0.9)
	answer = post(client, "/v1/voice/ptt")
	assert answer == {"accepted": False, "reason": "unsure"}
	time.sleep(0.1)
	assert ran == [] and "delete my resume" in said[0] and "Say it again" in said[0]


def test_push_to_talk_ignores_noise_and_silence(monkeypatch):
	client, _, ran = client_hearing(monkeypatch, text="Thanks for watching", no_speech_prob=0.6)
	assert post(client, "/v1/voice/ptt")["accepted"] is False
	client, _, ran = client_hearing(monkeypatch, text="")
	assert post(client, "/v1/voice/ptt")["accepted"] is False and ran == []
