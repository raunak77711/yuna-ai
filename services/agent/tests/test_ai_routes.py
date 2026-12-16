"""The agent's AI surface: settings routes, local-mode wiring and the per-transfer cloud consent."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from fakes import FakeBrowser
from yuna_agent import app as agent_app
from yuna_agent.assistant import Assistant
from yuna_agent.brain import CloudConsent
from yuna_agent.config import Settings
from yuna_agent.contracts import ClientCommand, EventType
from yuna_agent.controller import Controller
from yuna_agent.desktop import DesktopBridge
from yuna_agent.events import EventBus
from yuna_agent.permissions import PermissionGate
from yuna_agent.store import Store

AUTH = {"Authorization": "Bearer test-token"}


class FakeOllama:
	def __init__(self):
		self.pulled: list[str] = []

	async def status(self):
		return {"ok": True, "version": "t", "installed": ["qwen3:8b"], "sizes": {"qwen3:8b": 5}, "loaded": [], "detail": ""}

	async def pull(self, model):
		self.pulled.append(model)
		for event in ({"status": "pulling manifest"}, {"status": "downloading", "total": 10, "completed": 5}, {"status": "success"}):
			yield event

	async def unload(self, model):
		self.unloaded = model

	async def delete(self, model):
		self.deleted = model


@pytest.fixture
def client(monkeypatch):
	fake = FakeOllama()
	monkeypatch.setattr(agent_app.brain, "ollama", fake)
	agent_app.store.set_ai_config({})
	return TestClient(agent_app.app, base_url="http://127.0.0.1:8765"), fake


def test_ai_status_route_requires_token(client):
	http, _ = client
	assert http.get("/v1/ai/status").status_code == 401
	status = http.get("/v1/ai/status", headers=AUTH).json()
	assert status["mode"] == "local" and "roles" in status


def test_ai_config_roundtrip(client):
	http, _ = client
	reply = http.put("/v1/ai/config", headers=AUTH, json={"mode": "hybrid", "gemini_roles": ["main"], "models": {"main": "qwen3:8b"}})
	assert reply.status_code == 200
	status = http.get("/v1/ai/status", headers=AUTH).json()
	assert status["mode"] == "hybrid" and status["gemini_roles"] == ["main"] and status["models"]["main"] == "qwen3:8b"
	assert http.get("/v1/diagnostics", headers=AUTH).json()["mode"] == "hybrid"


def test_ai_config_rejects_bad_values(client):
	http, _ = client
	assert http.put("/v1/ai/config", headers=AUTH, json={"mode": "cloud"}).status_code == 400
	assert http.put("/v1/ai/config", headers=AUTH, json={"models": {"main": "x; rm"}}).status_code == 400


def test_pull_route_streams_progress(client):
	http, fake = client
	reply = http.post("/v1/ai/models/pull", headers=AUTH, json={"model": "qwen3:8b"})
	lines = [line for line in reply.text.splitlines() if line]
	assert reply.status_code == 200 and fake.pulled == ["qwen3:8b"]
	assert '"success"' in lines[-1]
	assert http.post("/v1/ai/models/pull", headers=AUTH, json={"model": "bad name!"}).status_code == 400


def test_models_route_lists_installed(client):
	http, _ = client
	models = http.get("/v1/ai/models", headers=AUTH).json()
	assert models["installed"] == ["qwen3:8b"]


class FakeBrain:
	available = True
	unavailable_reason = ""

	def __init__(self):
		self.calls: list[str] = []

	async def plan(self, utterance, context, catalogue, push_to_talk=False, tools=None):
		self.calls.append("plan")
		return {"mode": "conversation", "steps": [], "reply": "Local reply."}

	async def rewrite(self, text, instruction):
		self.calls.append("rewrite")
		return "Rewritten locally."

	async def answer(self, question, page_context, task_status):
		self.calls.append("answer")
		return "Local answer."


async def test_assistant_plans_with_the_brain(tmp_path):
	bus = EventBus()
	brain = FakeBrain()
	assistant = Assistant(bus, controller=None, desktop=DesktopBridge(bus), brain=brain, store=Store(str(tmp_path), ""), browser=None)
	_, queue = bus.subscribe()
	assert await assistant.handle("tell me something interesting about owls") is True
	assert brain.calls == ["plan"]
	said = []
	while not queue.empty():
		event = queue.get_nowait()
		if event.event_type == EventType.say:
			said.append(event.payload["text"])
	assert said == ["Local reply."]


async def test_play_a_song_and_lower_the_volume_runs_both_steps_in_order(tmp_path):
	"""'Open Spotify, play a song and reduce the volume': the fast path must not take half of it."""
	class Sequencing(FakeBrain):
		async def plan(self, utterance, context, catalogue, push_to_talk=False, tools=None):
			self.calls.append("plan")
			return {"mode": "actions", "steps": [
				{"tool": "play_music", "args_json": '{"query": "blinding lights by the weeknd", "app": "spotify"}'},
				{"tool": "set_volume", "args_json": '{"change": "down"}'},
			]}

	bus = EventBus()
	brain = Sequencing()
	assistant = Assistant(bus, controller=None, desktop=DesktopBridge(bus), brain=brain, store=Store(str(tmp_path), ""), browser=None)
	ran = []

	async def record(name, args, **more):
		ran.append((name, args))
		return {"ok": True}

	assistant.run_tool = record
	assert await assistant.handle("play blinding lights by the weeknd on spotify and turn the volume down") is True
	assert brain.calls == ["plan"]  # not answered by a single fast route
	assert [name for name, _ in ran] == ["play_music", "set_volume"]
	assert ran[0][1]["query"] == "blinding lights by the weeknd" and ran[1][1] == {"change": "down"}


async def test_open_request_local_mode_uses_brain(tmp_path):
	bus = EventBus()
	settings = Settings(local_token="t", allowed_domains=["localhost"], data_dir=str(tmp_path))
	brain = FakeBrain()
	controller = Controller(bus, FakeBrowser([[]]), PermissionGate(["localhost"]), Store(str(tmp_path), ""), settings, brain)
	_, queue = bus.subscribe()
	await controller.open_request("why is the sky blue?", None)
	said = []
	while not queue.empty():
		event = queue.get_nowait()
		if event.event_type == EventType.say:
			said.append(event.payload["text"])
	assert brain.calls == ["answer"] and said[-1] == "Local answer."


async def test_open_request_says_why_when_no_local_model(tmp_path):
	bus = EventBus()
	settings = Settings(local_token="t", allowed_domains=["localhost"], data_dir=str(tmp_path))
	brain = FakeBrain()
	brain.available = False
	brain.unavailable_reason = "The local model qwen3:8b isn't downloaded yet. Download it in Settings → AI."
	controller = Controller(bus, FakeBrowser([[]]), PermissionGate(["localhost"]), Store(str(tmp_path), ""), settings, brain)
	_, queue = bus.subscribe()
	await controller.open_request("why is the sky blue?", None)
	said = []
	while not queue.empty():
		event = queue.get_nowait()
		if event.event_type == EventType.say:
			said.append(event.payload["text"])
	assert brain.calls == [] and "isn't downloaded" in said[-1] and "Gemini" not in said[-1]


async def test_cloud_consent_button_and_timeout():
	bus = EventBus()
	consent = CloudConsent(bus, ttl_s=0.2)
	_, queue = bus.subscribe()
	asking = asyncio.create_task(consent.ask("screenshot", "Send a screenshot to Gemini?"))
	await asyncio.sleep(0.01)
	event = next(e for e in iter_events(queue) if e.event_type == EventType.cloud_consent)
	assert consent.resolve(event.payload["consent_id"], True) is True
	assert await asking is True
	assert await consent.ask("page_text", "Send page text?") is False  # nobody answered: no


async def test_cloud_consent_spoken_yes_resolves(tmp_path):
	bus = EventBus()
	settings = Settings(local_token="t", allowed_domains=["localhost"], data_dir=str(tmp_path))
	controller = Controller(bus, FakeBrowser([[]]), PermissionGate(["localhost"]), Store(str(tmp_path), ""), settings, FakeBrain())
	controller.consents = CloudConsent(bus, ttl_s=2)
	asking = asyncio.create_task(controller.consents.ask("screenshot", "Send a screenshot to Gemini?"))
	await asyncio.sleep(0.01)
	await controller.utterance("yes", "voice")
	assert await asking is True
	asking = asyncio.create_task(controller.consents.ask("screenshot", "Send a screenshot to Gemini?"))
	await asyncio.sleep(0.01)
	await controller.stop()
	assert await asking is False  # stop answers every pending question with no


async def test_cloud_consent_cancelled_task_stays_cancelled():
	bus = EventBus()
	consent = CloudConsent(bus, ttl_s=5)
	_, queue = bus.subscribe()
	asking = asyncio.create_task(consent.ask("screenshot", "Send a screenshot to Gemini?"))
	await asyncio.sleep(0.01)
	asking.cancel()
	with pytest.raises(asyncio.CancelledError):
		await asking
	states = [e.payload["state"] for e in iter_events(queue) if e.event_type == EventType.cloud_consent]
	assert states == ["pending", "denied"]  # the card still closes
	assert consent.pending is False


def test_cloud_consent_command_is_accepted():
	command = ClientCommand.model_validate({"type": "cloud_consent", "consent_id": "consent_1", "approve": True})
	assert command.consent_id == "consent_1"


def iter_events(queue):
	while not queue.empty():
		yield queue.get_nowait()


def test_switching_voice_off_closes_an_open_live_session(client, monkeypatch):
	http, _ = client

	class OpenLive:
		session = object()
		stopped = False

		async def stop(self, keep_handle=False):
			self.stopped = True

	live = OpenLive()
	monkeypatch.setattr(agent_app, "live_session", live)
	monkeypatch.setattr(agent_app.gemini, "available", True)
	http.put("/v1/ai/config", headers=AUTH, json={"mode": "hybrid", "gemini_roles": ["main", "voice"]})
	assert live.stopped is False  # voice is still allowed: the session stays
	http.put("/v1/ai/config", headers=AUTH, json={"mode": "local"})
	assert live.stopped is True and agent_app.live_session is None


def test_reminder_routes_create_edit_and_delete(client, monkeypatch, tmp_path):
	import base64

	http, _ = client
	monkeypatch.setattr(agent_app, "store", Store(str(tmp_path), base64.urlsafe_b64encode(b"k" * 32).decode()))
	for r in http.get("/v1/reminders", headers=AUTH).json()["reminders"]:
		http.delete(f"/v1/reminders/{r['reminder_id']}", headers=AUTH)
	assert http.post("/v1/reminders", json={"text": "x", "due_at": 1}).status_code == 401
	made = http.post("/v1/reminders", headers=AUTH, json={"text": "stretch", "due_at": 1_900_000_000_000, "recurrence": "daily"}).json()
	assert made["text"] == "stretch" and made["recurrence"] == "daily"
	edited = http.put(f"/v1/reminders/{made['reminder_id']}", headers=AUTH, json={"text": "stretch well"}).json()
	assert edited["text"] == "stretch well" and edited["due_at"] == 1_900_000_000_000
	listing = http.get("/v1/reminders", headers=AUTH).json()
	assert [r["text"] for r in listing["reminders"]] == ["stretch well"] and listing["timezone"]
	for bad in ({"text": "", "due_at": 5}, {"text": "a", "due_at": "soon"}, {"text": "a", "due_at": 5, "recurrence": "hourly"}):
		assert http.post("/v1/reminders", headers=AUTH, json=bad).status_code == 400
	assert http.delete(f"/v1/reminders/{made['reminder_id']}", headers=AUTH).json() == {"ok": True}
	assert http.delete(f"/v1/reminders/{made['reminder_id']}", headers=AUTH).status_code == 404


def test_audit_route_lists_what_ran_and_at_which_level(client, monkeypatch, tmp_path):
	http, _ = client
	store = Store(str(tmp_path), None)
	store.record_audit("recycle_file", "destructive", "number=1", "done")
	monkeypatch.setattr(agent_app, "store", store)
	assert http.get("/v1/audit").status_code == 401
	entries = http.get("/v1/audit", headers=AUTH).json()
	assert [(e["tool"], e["permission"], e["summary"], e["outcome"]) for e in entries] == [("recycle_file", "destructive", "number=1", "done")]
	assert http.get("/v1/audit?limit=0", headers=AUTH).status_code == 422


def test_renaming_a_workflow_keeps_names_unique_and_sayable(client):
	http, _ = client
	one = agent_app.store.save_workflow("rename me", {"name": "rename me", "steps": []})
	two = agent_app.store.save_workflow("taken name", {"name": "taken name", "steps": []})
	try:
		url = f"/v1/workflows/{one}"
		assert http.put(url, json={"name": "x"}).status_code == 401
		assert http.put(url, headers=AUTH, json={"name": " Morning  music "}).json() == {"ok": True, "name": "Morning music"}
		assert http.put(url, headers=AUTH, json={"name": "morning music"}).json()["ok"]  # its own name, other capitals
		for bad in ({"name": "Taken Name"}, {"name": ""}, {"name": 5}, {}, [], "x"):
			reply = http.put(url, headers=AUTH, json=bad).json()
			assert reply["error"] and not reply["ok"], bad
		assert http.put("/v1/workflows/wf_000000000000", headers=AUTH, json={"name": "anything"}).status_code == 404
	finally:
		agent_app.store.delete_workflow(one)
		agent_app.store.delete_workflow(two)


KEY = "TESTONLY-not-a-real-key_0123456789"


@pytest.fixture
def key_client(client, monkeypatch):
	http, _ = client
	checks = []

	async def check():
		checks.append(agent_app.gemini.keys[0][1] if agent_app.gemini.keys else "")
		return agent_app.gemini.status

	monkeypatch.setattr(agent_app.gemini, "startup_check", check)
	yield http, checks
	http.delete("/v1/ai/key", headers=AUTH)


def test_a_gemini_key_is_sealed_used_first_and_never_given_back(key_client):
	http, checks = key_client
	assert http.put("/v1/ai/key", json={"key": KEY}).status_code == 401
	reply = http.put("/v1/ai/key", headers=AUTH, json={"key": f" {KEY}\n"})
	assert reply.json()["ok"] and reply.json()["gemini"]["saved_key"] and KEY not in reply.text
	assert checks == []  # Local only: Google isn't contacted, not even to check it
	assert agent_app.gemini.keys[0][1] == KEY and agent_app.store.setting("gemini_key", private=True) == KEY
	stored = agent_app.store._db.execute("SELECT value FROM app_settings WHERE key='gemini_key'").fetchone()[0]
	assert KEY not in stored
	for path in ("/v1/diagnostics", "/v1/export", "/v1/ai/status"):
		assert KEY not in http.get(path, headers=AUTH).text, path
	assert http.get("/v1/ai/key", headers=AUTH).status_code == 405
	assert KEY not in agent_app.gemini._scrub(f"bad key {KEY}")
	gone = http.delete("/v1/ai/key", headers=AUTH).json()
	assert gone["ok"] and not gone["gemini"]["saved_key"] and agent_app.gemini.keys == agent_app.settings.gemini_keys


def test_a_gemini_key_is_checked_at_once_in_hybrid_and_nonsense_changes_nothing(key_client):
	http, checks = key_client
	http.put("/v1/ai/config", headers=AUTH, json={"mode": "hybrid"})
	checks.clear()
	assert http.put("/v1/ai/key", headers=AUTH, json={"key": KEY}).json()["ok"] and checks == [KEY]
	for bad in ({"key": ""}, {"key": "short"}, {"key": "a b" * 10}, {"key": 5}, {}, []):
		reply = http.put("/v1/ai/key", headers=AUTH, json=bad).json()
		assert not reply["ok"] and reply["error"], bad
	assert agent_app.gemini.saved_key == KEY
	agent_app.store.set_ai_config({})


def test_a_saved_key_is_there_after_a_restart(tmp_path):
	"""Two real starts of the service, in their own processes: one saves the key, the next finds it."""
	import os
	import subprocess
	import sys

	script = """
import sys
from fastapi.testclient import TestClient
from yuna_agent import app as a
with TestClient(a.app, base_url="http://127.0.0.1:8765") as http:
	if sys.argv[1] == "save":
		assert http.put("/v1/ai/key", headers={"Authorization": "Bearer test-token"}, json={"key": sys.argv[2]}).json()["ok"]
	print("same" if a.gemini.saved_key == sys.argv[2] else "different")
"""
	env = {**os.environ, "YUNA_DATA_DIR": str(tmp_path), "YUNA_AI_MODE": "local"}
	for step in ("save", "check"):
		done = subprocess.run([sys.executable, "-c", script, step, KEY], env=env, capture_output=True, text=True, timeout=60)
		assert done.stdout.strip() == "same", (step, done.stderr[-2000:])
