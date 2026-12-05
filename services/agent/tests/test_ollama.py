"""OllamaProvider against a scripted Ollama HTTP API (no real server, no model weights)."""

import base64
import json

import httpx
import pytest
from pydantic import BaseModel

from yuna_agent.ollama import OllamaProvider, ProviderError


class Pick(BaseModel):
	tool: str
	confident: bool


def provider(handler) -> tuple[OllamaProvider, list[httpx.Request]]:
	seen: list[httpx.Request] = []

	def record(request: httpx.Request) -> httpx.Response:
		seen.append(request)
		return handler(request)

	client = httpx.AsyncClient(base_url="http://ollama.test", transport=httpx.MockTransport(record))
	return OllamaProvider("http://ollama.test", timeout_s=5, client=client), seen


def chat_reply(content: str) -> httpx.Response:
	return httpx.Response(200, json={"message": {"role": "assistant", "content": content}, "done": True})


async def test_ollama_structured_parses_schema():
	ollama, seen = provider(lambda r: chat_reply('{"tool": "set_volume", "confident": true}'))
	result = await ollama.structured("qwen3:8b", "turn it up", Pick)
	assert result == Pick(tool="set_volume", confident=True)
	body = json.loads(seen[0].content)
	assert seen[0].url.path == "/api/chat"
	assert body["model"] == "qwen3:8b" and body["stream"] is False
	assert body["format"] == Pick.model_json_schema()
	assert body["options"]["temperature"] == 0


async def test_ollama_plan_malformed_json():
	ollama, _ = provider(lambda r: chat_reply("Sure! I'll set the volume."))
	assert await ollama.structured("qwen3:8b", "turn it up", Pick) is None


async def test_ollama_timeout_raises_provider_error():
	def slow(request):
		raise httpx.ReadTimeout("slow", request=request)

	ollama, _ = provider(slow)
	with pytest.raises(ProviderError):
		await ollama.text("qwen3:8b", "hello", max_tokens=50, temperature=0.3)


async def test_ollama_http_error_raises_provider_error():
	ollama, _ = provider(lambda r: httpx.Response(404, json={"error": "model 'x' not found"}))
	with pytest.raises(ProviderError, match="not found"):
		await ollama.text("x", "hello", max_tokens=50, temperature=0.3)


async def test_ollama_status_lists_installed_and_loaded():
	def api(request):
		return {
			"/api/version": httpx.Response(200, json={"version": "0.13.0"}),
			"/api/tags": httpx.Response(200, json={"models": [{"name": "qwen3:8b", "size": 5_200_000_000}, {"name": "nomic-embed-text:latest", "size": 274_000_000}]}),
			"/api/ps": httpx.Response(200, json={"models": [{"name": "qwen3:8b", "size_vram": 5_900_000_000}]}),
		}[request.url.path]

	ollama, _ = provider(api)
	status = await ollama.status()
	assert status["ok"] is True and status["version"] == "0.13.0"
	assert status["installed"] == ["qwen3:8b", "nomic-embed-text:latest"]
	assert status["loaded"] == [{"name": "qwen3:8b", "size_vram": 5_900_000_000}]


async def test_ollama_status_when_unreachable():
	def down(request):
		raise httpx.ConnectError("refused", request=request)

	ollama, _ = provider(down)
	status = await ollama.status()
	assert status["ok"] is False and status["installed"] == [] and "reach" in status["detail"]


async def test_ollama_locate_sends_base64_image():
	ollama, seen = provider(lambda r: chat_reply('{"tool": "x", "confident": false}'))
	png = b"\x89PNG fake"
	await ollama.structured("qwen2.5vl:7b", "find the Save button", Pick, images=[png])
	body = json.loads(seen[0].content)
	assert body["messages"][0]["images"] == [base64.b64encode(png).decode()]


async def test_ollama_unload_sets_keep_alive_zero():
	ollama, seen = provider(lambda r: httpx.Response(200, json={"done": True}))
	await ollama.unload("qwen3:8b")
	body = json.loads(seen[0].content)
	assert seen[0].url.path == "/api/generate" and body == {"model": "qwen3:8b", "keep_alive": 0}


async def test_ollama_pull_streams_progress():
	lines = b'{"status":"pulling manifest"}\n{"status":"downloading","total":100,"completed":40}\n{"status":"success"}\n'
	ollama, seen = provider(lambda r: httpx.Response(200, content=lines))
	events = [event async for event in ollama.pull("qwen3:8b")]
	assert [e["status"] for e in events] == ["pulling manifest", "downloading", "success"]
	assert json.loads(seen[0].content) == {"model": "qwen3:8b", "stream": True}
