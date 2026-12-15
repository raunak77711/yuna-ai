"""Local models through Ollama, running natively on the Windows host (GPU), reached from this container at OLLAMA_URL.

Nothing here falls back to a cloud model: a failed call raises ProviderError (or returns None for structured output that
doesn't parse), and the caller says so honestly. Model weights are only ever downloaded through `pull`, which the agent
calls only when the owner pressed Download.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from collections.abc import AsyncIterator

import httpx
from pydantic import BaseModel, ValidationError

log = logging.getLogger("yuna.ollama")


CONTEXT = 4096  # tokens; fixed, so a model is loaded once and never reloaded for a different size


def is_remote(model: dict) -> bool:
	"""Ollama also lists models it runs on ollama.com. Those would send the owner's words and screen off this PC."""
	return bool(model.get("remote_host") or model.get("remote_model") or (model.get("details") or {}).get("remote_host") or re.search(r"[:-]cloud$", model.get("name", "")))


class ProviderError(RuntimeError):
	pass


class OllamaProvider:
	def __init__(self, base_url: str, timeout_s: float, client: httpx.AsyncClient | None = None) -> None:
		self.base_url = base_url.rstrip("/")
		self.timeout_s = timeout_s
		self.keep_alive = "30m"  # how long a model stays on the graphics card after its last use (brain.py: light mode)
		self.client = client or httpx.AsyncClient(base_url=self.base_url, timeout=httpx.Timeout(timeout_s, connect=3))

	async def _post(self, path: str, body: dict, timeout: float | None = None) -> dict:
		try:
			response = await self.client.post(path, json=body, timeout=timeout or self.timeout_s)
		except httpx.TimeoutException as error:
			raise ProviderError("The local model took too long to answer.") from error
		except httpx.HTTPError as error:
			raise ProviderError(f"Couldn't reach Ollama: {type(error).__name__}") from error
		if response.status_code >= 400:
			try:
				detail = response.json().get("error", "")
			except ValueError:
				detail = response.text[:200]
			raise ProviderError(f"Ollama refused the request: {detail or response.status_code}")
		return response.json()

	async def _chat(self, model: str, prompt: str, images: list[bytes] | None, options: dict, format: dict | None = None) -> str:
		message: dict = {"role": "user", "content": prompt}
		if images:
			message["images"] = [base64.b64encode(image).decode() for image in images]
		body: dict = {"model": model, "messages": [message], "stream": False, "options": {"num_ctx": CONTEXT, **options}, "think": False, "keep_alive": self.keep_alive}
		if format is not None:
			body["format"] = format
		reply = await self._post("/api/chat", body)
		return (reply.get("message") or {}).get("content", "")

	async def structured(self, model: str, prompt: str, schema: type[BaseModel], images: list[bytes] | None = None) -> BaseModel | None:
		content = await self._chat(model, prompt, images, {"temperature": 0}, format=schema.model_json_schema())
		try:
			return schema.model_validate_json(content)
		except (ValidationError, ValueError):
			log.info("%s returned output that doesn't match %s", model, schema.__name__)
			return None

	async def json(self, model: str, prompt: str, format: dict) -> dict | None:
		content = await self._chat(model, prompt, None, {"temperature": 0, "num_predict": 500}, format=format)
		try:
			found = json.loads(content)
		except ValueError:
			log.info("%s returned something that isn't JSON", model)
			return None
		return found if isinstance(found, dict) else None

	async def text(self, model: str, prompt: str, max_tokens: int, temperature: float) -> str:
		content = await self._chat(model, prompt, None, {"temperature": temperature, "num_predict": max_tokens})
		return content.strip()

	async def see(self, model: str, prompt: str, image: bytes) -> str:
		content = await self._chat(model, prompt, [image], {"temperature": 0.2, "num_predict": 300})
		return content.strip()

	async def status(self) -> dict:
		try:
			version = (await self.client.get("/api/version", timeout=3)).json().get("version", "")
			every = (await self.client.get("/api/tags", timeout=5)).json().get("models", [])
			tags = [model for model in every if not is_remote(model)]
			loaded = (await self.client.get("/api/ps", timeout=5)).json().get("models", [])
		except (httpx.HTTPError, ValueError) as error:
			return {"ok": False, "version": "", "installed": [], "sizes": {}, "loaded": [], "detail": f"Can't reach Ollama at {self.base_url} ({type(error).__name__})."}
		return {
			"ok": True,
			"version": version,
			"installed": [model["name"] for model in tags],
			"remote": [model["name"] for model in every if is_remote(model)],  # never used: "local" means this PC
			# What each model can do ("vision", "tools", "embedding"…); left out when this Ollama version doesn't say.
			"capabilities": {model["name"]: model["capabilities"] for model in tags if model.get("capabilities")},
			"sizes": {model["name"]: model.get("size", 0) for model in tags},
			"loaded": [{"name": model["name"], "size_vram": model.get("size_vram", 0)} for model in loaded],
			"detail": "",
		}

	async def warm(self, model: str) -> None:
		await self._post("/api/generate", {"model": model, "keep_alive": self.keep_alive, "options": {"num_ctx": CONTEXT}}, timeout=max(self.timeout_s, 120))

	async def unload(self, model: str) -> None:
		await self._post("/api/generate", {"model": model, "keep_alive": 0})

	async def delete(self, model: str) -> None:
		try:
			response = await self.client.request("DELETE", "/api/delete", json={"model": model}, timeout=30)
		except httpx.HTTPError as error:
			raise ProviderError(f"Couldn't reach Ollama: {type(error).__name__}") from error
		if response.status_code >= 400:
			raise ProviderError(f"Ollama couldn't delete {model}.")

	async def pull(self, model: str) -> AsyncIterator[dict]:
		"""Download a model, yielding Ollama's progress lines. Only called when the owner pressed Download."""
		try:
			async with self.client.stream("POST", "/api/pull", json={"model": model, "stream": True}, timeout=None) as response:
				if response.status_code >= 400:
					await response.aread()
					raise ProviderError(f"Ollama couldn't download {model}: {response.text[:200]}")
				async for line in response.aiter_lines():
					if line.strip():
						yield json.loads(line)
		except httpx.HTTPError as error:
			raise ProviderError(f"Download interrupted: {type(error).__name__}") from error
