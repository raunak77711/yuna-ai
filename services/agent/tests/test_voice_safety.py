"""What a local transcript may and may not start: unsure audio never sends, buys, posts or deletes, and noise is never a command."""

import httpx
from fastapi.testclient import TestClient

from yuna_agent import app as agent_app

AUTH = {"Authorization": "Bearer test-token"}


def client_hearing(monkeypatch, **heard):
	said, ran = [], []

	async def handler(request: httpx.Request):
		return httpx.Response(200, json={"text": "", "no_speech_prob": 0.05, "avg_logprob": -0.2, "latency_ms": 5, "model": "t", **heard})

	async def run(text, mode="voice"):
		ran.append(text)

	monkeypatch.setattr(agent_app, "stt_client", httpx.AsyncClient(base_url="http://stt", transport=httpx.MockTransport(handler)))
	monkeypatch.setattr(agent_app.controller, "utterance", run)
	monkeypatch.setattr(agent_app.assistant, "say", lambda text, kind="result", private=False: said.append(text))
	return TestClient(agent_app.app, base_url="http://127.0.0.1:8765"), said, ran


def utter(client):
	return client.post("/v1/voice/utterance", content=b"RIFF....", headers={**AUTH, "content-type": "audio/wav"}).json()


def test_clear_audio_runs_even_a_consequential_command_which_then_asks_for_approval_itself(monkeypatch):
	client, said, ran = client_hearing(monkeypatch, text="send the email to Asha")
	assert utter(client)["accepted"] is True
	assert said == []  # the controller is what asks before anything is sent; this gate only concerns doubt about what was said


def test_unsure_audio_does_not_start_something_that_sends_buys_posts_or_deletes(monkeypatch):
	for words in ("send the email to Asha", "delete my resume", "buy it now", "post this on LinkedIn"):
		client, said, ran = client_hearing(monkeypatch, text=words, avg_logprob=-0.9)
		answer = utter(client)
		assert answer["accepted"] is False and answer["reason"] == "unsure", words
		assert ran == [] and "Say it again" in said[0] and words in said[0]


def test_unsure_audio_is_still_fine_for_a_harmless_request(monkeypatch):
	client, said, ran = client_hearing(monkeypatch, text="what's the weather", avg_logprob=-0.9)
	assert utter(client)["accepted"] is True and said == []


def test_noise_that_whisper_turns_into_a_video_ending_is_not_a_command(monkeypatch):
	for text in ("Please subscribe", "See you next time", "Thanks for listening"):
		client, _, ran = client_hearing(monkeypatch, text=text, no_speech_prob=0.5)
		assert utter(client)["accepted"] is False and ran == [], text
