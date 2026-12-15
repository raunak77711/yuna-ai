"""Brain: which provider handles each job. Local only must never touch Gemini; Hybrid uses Gemini only for the jobs the
owner switched on; nothing falls back from one provider to the other."""

import pytest

from yuna_agent.brain import Brain
from yuna_agent.config import Settings
from yuna_agent.contracts import FieldKind, TaskField
from yuna_agent.ollama import ProviderError
from yuna_agent.prompts import Correction, LocalBox, Plan, PlanStep
from yuna_agent.store import Store

PLAN = Plan(mode="assistant", steps=[PlanStep(tool="set_volume", args_json='{"level": 30}')], reply="")


class FakeOllama:
	def __init__(self, installed=("qwen3:8b", "qwen2.5vl:7b"), fail=False, structured_result=PLAN):
		self.installed = list(installed)
		self.fail = fail
		self.structured_result = structured_result
		self.calls: list[tuple] = []

	async def status(self):
		return {"ok": True, "version": "test", "installed": self.installed, "sizes": {}, "loaded": [], "detail": ""}

	async def structured(self, model, prompt, schema, images=None):
		self.calls.append(("structured", model, schema.__name__, bool(images)))
		if self.fail:
			raise ProviderError("The local model took too long to answer.")
		return self.structured_result if isinstance(self.structured_result, schema) else None

	async def text(self, model, prompt, max_tokens, temperature):
		self.calls.append(("text", model))
		if self.fail:
			raise ProviderError("The local model took too long to answer.")
		return "local answer"


class TrapGemini:
	"""Any use is a test failure: it records the call and raises."""

	available = True

	def __init__(self):
		self.calls: list[str] = []

	def __getattr__(self, name):
		async def trap(*args, **kwargs):
			self.calls.append(name)
			raise AssertionError(f"Gemini.{name} was called")

		return trap


class OkGemini:
	available = True
	reasoning_model = "gemini-test"

	def __init__(self):
		self.calls: list[str] = []

	async def plan(self, *args, **kwargs):
		self.calls.append("plan")
		return {"mode": "conversation", "steps": [], "reply": "from gemini"}

	async def answer(self, *args, **kwargs):
		self.calls.append("answer")
		return "gemini answer"

	async def locate(self, *args, **kwargs):
		self.calls.append("locate")
		return {"found": True, "label": "Save", "box_2d": [1, 2, 3, 4], "confidence": 0.9}

	async def rewrite(self, *args, **kwargs):
		self.calls.append("rewrite")
		return "gemini rewrite"


def settings(monkeypatch, **env) -> Settings:
	for name in ("YUNA_AI_MODE", "YUNA_MODEL_MAIN", "YUNA_MODEL_FAST", "YUNA_MODEL_VISION"):
		monkeypatch.delenv(name, raising=False)
	monkeypatch.setenv("YUNA_MODEL_MAIN", "qwen3:8b")
	monkeypatch.setenv("YUNA_MODEL_VISION", "qwen2.5vl:7b")
	for key, value in env.items():
		monkeypatch.setenv(key, value)
	return Settings()


async def make(monkeypatch, tmp_path, ollama=None, gemini=None, consent=None, **env) -> Brain:
	brain = Brain(settings(monkeypatch, **env), Store(str(tmp_path), ""), ollama or FakeOllama(), gemini or TrapGemini(), consent=consent)
	await brain.refresh()
	return brain


FIELDS = [TaskField(field_id="f1", label="Intake", kind=FieldKind.select, required=True)]


async def test_brain_local_never_touches_gemini(monkeypatch, tmp_path):
	gemini = TrapGemini()
	ollama = FakeOllama(structured_result=PLAN)
	brain = await make(monkeypatch, tmp_path, ollama=ollama, gemini=gemini)
	assert brain.config()["mode"] == "local"
	assert await brain.plan("set volume to 30", "ctx", "tools") == PLAN.model_dump()
	assert await brain.answer("what's the time in Tokyo?", "page text", "idle") == "local answer"
	assert await brain.rewrite("hi", "formal") == "local answer"
	assert await brain.draft("email", "ask for leave", "Ales") == "local answer"
	await brain.resolve_correction("make it spring", FIELDS)
	await brain.locate(b"png", "Save button")
	assert await brain.music_search("sade pearls") is None
	assert await brain.transcribe(b"wav") is None
	assert gemini.calls == []
	assert {call[1] for call in ollama.calls} == {"qwen3:8b", "qwen2.5vl:7b"}


async def test_brain_hybrid_uses_only_enabled_roles(monkeypatch, tmp_path):
	gemini = OkGemini()
	ollama = FakeOllama()
	brain = await make(monkeypatch, tmp_path, ollama=ollama, gemini=gemini)
	await brain.set_config({"mode": "hybrid", "gemini_roles": ["main"]})
	assert (await brain.plan("tell me a joke", "", ""))["reply"] == "from gemini"
	await brain.locate(b"png", "Save")  # vision isn't enabled for Gemini: stays local
	assert gemini.calls == ["plan"]
	assert ("structured", "qwen2.5vl:7b", "LocalBox", True) in ollama.calls


async def test_brain_ollama_failure_no_cloud_fallback(monkeypatch, tmp_path):
	gemini = TrapGemini()
	brain = await make(monkeypatch, tmp_path, ollama=FakeOllama(fail=True), gemini=gemini)
	await brain.set_config({"mode": "hybrid", "gemini_roles": ["vision"]})  # Gemini allowed for vision only
	assert await brain.plan("open spotify", "", "") is None
	reply = await brain.answer("why is the sky blue", "", "idle")
	assert "local model" in reply.lower()
	assert await brain.rewrite("hi", "formal") == ""
	assert await brain.draft("x", "about rain") == ""  # a failed local draft is not sent to Gemini instead
	assert gemini.calls == []


async def test_brain_missing_model_no_cloud(monkeypatch, tmp_path):
	gemini = TrapGemini()
	brain = await make(monkeypatch, tmp_path, ollama=FakeOllama(installed=()), gemini=gemini)
	assert brain.available is False
	assert brain.status["roles"]["main"]["ready"] is False
	assert "download" in brain.unavailable_reason.lower()
	assert "download" in (await brain.answer("hello", "", "idle")).lower()
	assert gemini.calls == []


async def test_brain_unset_model_is_not_ready(monkeypatch, tmp_path):
	brain = await make(monkeypatch, tmp_path, YUNA_MODEL_MAIN="")
	assert brain.available is False
	assert "choose" in brain.unavailable_reason.lower()


async def test_brain_cloud_consent_denied_sends_nothing(monkeypatch, tmp_path):
	asked: list[tuple[str, str]] = []

	async def deny(kind, summary):
		asked.append((kind, summary))
		return False

	gemini = OkGemini()
	brain = await make(monkeypatch, tmp_path, gemini=gemini, consent=deny)
	await brain.set_config({"mode": "hybrid", "gemini_roles": ["main", "vision"]})
	assert await brain.locate(b"png", "Save") is None
	reply = await brain.answer("summarise this page", "Private page text", "idle")
	assert "didn't send" in reply.lower()
	assert [kind for kind, _ in asked] == ["screenshot", "page_text"]
	assert gemini.calls == []


async def test_brain_cloud_consent_granted_sends(monkeypatch, tmp_path):
	async def allow(kind, summary):
		return True

	gemini = OkGemini()
	brain = await make(monkeypatch, tmp_path, gemini=gemini, consent=allow)
	await brain.set_config({"mode": "hybrid", "gemini_roles": ["main"]})
	assert await brain.answer("summarise this page", "Page text", "idle") == "gemini answer"
	assert await brain.answer("what's 2+2", "", "idle") == "gemini answer"  # no page content: the role switch is consent
	assert gemini.calls == ["answer", "answer"]


async def test_brain_no_consent_handler_means_no(monkeypatch, tmp_path):
	gemini = OkGemini()
	brain = await make(monkeypatch, tmp_path, gemini=gemini, consent=None)
	await brain.set_config({"mode": "hybrid", "gemini_roles": ["vision"]})
	assert await brain.locate(b"png", "Save") is None
	assert gemini.calls == []


async def test_brain_config_change_applies_live(monkeypatch, tmp_path):
	gemini = OkGemini()
	brain = await make(monkeypatch, tmp_path, gemini=gemini)
	await brain.set_config({"mode": "hybrid", "gemini_roles": ["main"]})
	await brain.plan("x", "", "")
	await brain.set_config({"mode": "local"})
	await brain.plan("x", "", "")
	assert gemini.calls == ["plan"]
	# and it survives a restart: a new Brain on the same store reads it back
	again = Brain(brain.settings, brain.store, FakeOllama(), TrapGemini())
	assert again.config()["mode"] == "local" and again.config()["gemini_roles"] == ["main"]


async def test_brain_rejects_unknown_config(monkeypatch, tmp_path):
	brain = await make(monkeypatch, tmp_path)
	with pytest.raises(ValueError):
		await brain.set_config({"mode": "cloud"})
	with pytest.raises(ValueError):
		await brain.set_config({"gemini_roles": ["embedding"]})
	with pytest.raises(ValueError):
		await brain.set_config({"models": {"main": "bad name; rm -rf"}})


async def test_brain_records_provenance(monkeypatch, tmp_path):
	brain = await make(monkeypatch, tmp_path)
	await brain.answer("hi", "", "idle")
	assert brain.last_provenance["provider"] == "local" and brain.last_provenance["model"] == "qwen3:8b"
	assert brain.last_provenance["ms"] >= 0


async def test_brain_fast_role_defaults_to_main_model(monkeypatch, tmp_path):
	ollama = FakeOllama(structured_result=Correction(field_label="Intake", value="Spring", confident=True))
	brain = await make(monkeypatch, tmp_path, ollama=ollama)
	assert await brain.resolve_correction("make it spring", FIELDS) == ("Intake", "Spring")
	assert ollama.calls[-1][1] == "qwen3:8b"


async def test_brain_locate_low_confidence_is_none(monkeypatch, tmp_path):
	ollama = FakeOllama(structured_result=LocalBox(found=False, label="", box=[]))
	brain = await make(monkeypatch, tmp_path, ollama=ollama)
	assert await brain.locate(b"png", "Save") is None


async def test_brain_voice_to_gemini_needs_its_own_switch(monkeypatch, tmp_path):
	class VoiceGemini(OkGemini):
		async def transcribe(self, *args, **kwargs):
			self.calls.append("transcribe")
			return {"text": "hi"}

	gemini = VoiceGemini()
	brain = await make(monkeypatch, tmp_path, gemini=gemini)
	await brain.set_config({"mode": "hybrid", "gemini_roles": ["main"]})
	assert await brain.transcribe(b"wav") is None and not brain.allows_cloud("voice")
	await brain.set_config({"gemini_roles": ["main", "voice"]})
	assert await brain.transcribe(b"wav") == {"text": "hi"} and brain.allows_cloud("voice")
	assert gemini.calls == ["transcribe"]

async def test_brain_rewrite_on_gemini_asks_before_sending_selected_text(monkeypatch, tmp_path):
	asked: list[str] = []

	async def deny(kind, summary):
		asked.append(kind)
		return False

	gemini = OkGemini()
	brain = await make(monkeypatch, tmp_path, gemini=gemini, consent=deny)
	await brain.set_config({"mode": "hybrid", "gemini_roles": ["main"]})
	assert await brain.rewrite("my private draft", "formal") == ""
	assert asked == ["selected_text"]
	assert gemini.calls == []


async def test_a_text_only_model_is_never_asked_to_look(monkeypatch, tmp_path):
	class Knows(FakeOllama):
		async def status(self):
			return {**await super().status(), "capabilities": {"qwen3:8b": ["completion"], "qwen3-vl:4b": ["completion", "vision"]}}

	brain = await make(monkeypatch, tmp_path, ollama=Knows(installed=["qwen3:8b"]))
	await brain.set_config({"models": {"vision": "qwen3:8b"}})
	assert not brain.ready("vision")[0] and "only reads text" in brain.ready("vision")[1]
	brain = await make(monkeypatch, tmp_path, ollama=Knows(installed=["qwen3:8b", "qwen3-vl:4b"], structured_result=LocalBox(found=True, label="Save", box=[100, 200, 300, 400])))
	await brain.set_config({"models": {"vision": "qwen3:8b"}})
	assert brain.model_for("vision") == "qwen3-vl:4b"
	assert (await brain.locate(b"png", "Save"))["box_2d"] == [200, 100, 400, 300]  # x-first from the model, y-first for callers


async def test_models_that_run_on_ollamas_servers_are_never_used_as_local():
	from yuna_agent.ollama import is_remote

	assert is_remote({"name": "qwen3-vl:235b-cloud"}) and is_remote({"name": "x", "remote_host": "https://ollama.com"}) and not is_remote({"name": "qwen3.5:2b"})
