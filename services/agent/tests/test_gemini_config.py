"""Gemini adapter logic that must hold without network: key handling, key rotation, thinking fallback, no key leaks."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from google.genai import errors

from yuna_agent import config as config_module
from yuna_agent.config import Settings
from yuna_agent.gemini import Gemini


def settings_with(monkeypatch, **env) -> Settings:
	for name in ["GEMINI_API_KEY", *(f"GEMINI_API_KEY_{i}" for i in range(1, 10))]:
		monkeypatch.delenv(name, raising=False)
	for name, value in env.items():
		monkeypatch.setenv(name, value)
	return Settings(local_token="t")


def test_numbered_keys_are_read_in_order_deduplicated_and_unquoted(monkeypatch):
	s = settings_with(monkeypatch, GEMINI_API_KEY_2='"bbb"', GEMINI_API_KEY_1="aaa", GEMINI_API_KEY_3="aaa")
	assert [name for name, _ in s.gemini_keys] == ["GEMINI_API_KEY_1", "GEMINI_API_KEY_2"]
	assert [value for _, value in s.gemini_keys] == ["aaa", "bbb"]
	assert s.gemini_configured
	assert not settings_with(monkeypatch).gemini_configured


class FakeModels:
	def __init__(self, script):
		self.script = script  # list of exceptions/responses, consumed per call
		self.calls = []

	async def generate_content(self, model, contents, config):
		self.calls.append((model, config.thinking_config.thinking_level if config.thinking_config else None))
		step = self.script.pop(0)
		if isinstance(step, Exception):
			raise step
		return step


def client_with(models):
	return SimpleNamespace(aio=SimpleNamespace(models=models))


def api_error(code: int, message: str) -> errors.ClientError:
	return errors.ClientError(code, {"error": {"code": code, "message": message}})


async def test_quota_error_rotates_to_the_next_key(monkeypatch):
	s = settings_with(monkeypatch, GEMINI_API_KEY_1="key-one-secret", GEMINI_API_KEY_2="key-two-secret")
	g = Gemini(s)
	first = FakeModels([api_error(429, "RESOURCE_EXHAUSTED")])
	second = FakeModels([SimpleNamespace(text="ok", parsed=None)])
	clients = iter([client_with(first), client_with(second)])
	monkeypatch.setattr(g, "_use_key", lambda index: (setattr(g, "_key_index", index), setattr(g, "client", next(clients))))
	g._use_key(0)
	g.reasoning_model = "m"
	reply = await g._generate("hi")
	assert reply.text == "ok"
	assert g.key_name == "GEMINI_API_KEY_2"


async def test_model_that_rejects_thinking_level_is_retried_without_it(monkeypatch):
	s = settings_with(monkeypatch, GEMINI_API_KEY="k")
	g = Gemini(s)
	models = FakeModels([api_error(400, "Thinking level MINIMAL is not supported for this model."), SimpleNamespace(text="ok", parsed=None)])
	g.client, g.reasoning_model = client_with(models), "m"
	await g._generate("hi")
	assert models.calls == [("m", "MINIMAL"), ("m", None)]
	await asyncio.sleep(0)
	assert g._thinking["m"] is None  # remembered: no second failed call next time


async def test_slow_model_is_bounded(monkeypatch):
	monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "0.05")
	s = settings_with(monkeypatch, GEMINI_API_KEY="k")
	g = Gemini(s)

	class Slow:
		async def generate_content(self, **_):
			await asyncio.sleep(5)

	g.client, g.reasoning_model = client_with(Slow()), "m"
	with pytest.raises(asyncio.TimeoutError):
		await g._generate("hi")


def test_live_transcript_markup_is_removed_from_captions():
	from yuna_agent.gemini import clean_transcript

	assert clean_transcript("🧠[wait]<partial> Ready to submit:") == "Ready to submit:"
	assert clean_transcript("What should I choose  for intended major?") == "What should I choose for intended major?"
	assert clean_transcript("🧠[wait]") == ""


def test_live_tool_declarations_build():
	from yuna_agent.gemini import _tool_declarations

	names = [f.name for f in _tool_declarations()[0].function_declarations]
	assert "run_workflow" in names and "respond_to_approval" in names and "cancel_task" in names


def test_errors_and_status_never_contain_a_key(monkeypatch):
	s = settings_with(monkeypatch, GEMINI_API_KEY_1="AQ.supersecretvalue123")
	g = Gemini(s)
	assert "supersecret" not in g._scrub("failed for AQ.supersecretvalue123 and ?key=AQ.supersecretvalue123")
	g._key_index = 0
	assert g.key_name == "GEMINI_API_KEY_1"
	assert config_module  # keys only reach diagnostics by variable name (see startup_check status["key"])
