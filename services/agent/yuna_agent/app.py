"""HTTP + WebSocket surface of the agent service. Bound to loopback by docker-compose; every route but /health needs
the local token, and requests from web pages (an Origin header) or with a foreign Host header are refused."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import os
import re
import time

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import ValidationError

from . import intents, workflows
from .brain import MODEL_NAME, Brain, CloudConsent
from .assistant import OTHER_SCRIPT, Assistant, needs_second_opinion, route_locally
from .browser.session import BrowserSession
from .config import settings
from .contracts import ClientCommand, EventType
from .controller import Controller
from .desktop import DesktopBridge, DesktopError, DesktopUnavailable
from .surfaces import Surfaces
from .echo import EchoGuard
from .events import EventBus
from .gemini import Gemini, LiveBridge
from .nexus import registry as nexus_registry
from .ollama import OllamaProvider, ProviderError
from .confirm import Confirmations
from .operate import CONSEQUENTIAL
from .options import PROFILES, standing_grant
from .permissions import PermissionGate
from .sites import SiteAccess
from .reminders import ReminderScheduler
from .store import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Their INFO lines carry whole request URLs, and a URL can hold what the owner asked about.
for _name in ("httpx", "httpcore"):
	logging.getLogger(_name).setLevel(logging.WARNING)
log = logging.getLogger("yuna.app")

ALLOWED_HOSTS = re.compile(r"^(127\.0\.0\.1|localhost|agent|\[::1\])(:\d+)?$")
WAKE, BARE_WAKE = intents.WAKE, intents.BARE_WAKE
# What Whisper makes up from silence or noise (its training data is full of video endings): never a command.
WHISPER_HALLUCINATIONS = {
	"thank you", "thanks for watching", "you", "bye", "thank you for watching", "subtitles by", "please subscribe", "like and subscribe",
	"see you next time", "see you in the next video", "music", "subtitles by the amara org community", "thanks for listening",
}
SHAKY_LOGPROB, SHAKY_NO_SPEECH = -0.75, 0.35

bus = EventBus()
echo = EchoGuard()  # remembers what Yuna said, so her own voice coming back through the microphone is never obeyed
bus.taps.append(echo.observe)
bus.taps.append(lambda event: assistant.journal.begin(event.payload.get("text", "")) if event.event_type == EventType.transcript and event.payload.get("role") == "user" and event.payload.get("final") else None)  # Live and Whisper requests start an episode too
browser = BrowserSession(settings.browser_cdp_host, settings.browser_cdp_port)
store = Store(settings.data_dir, __import__("os").environ.get("YUNA_DATA_KEY", ""))
sites = SiteAccess(store)
gate = PermissionGate(settings.allowed_domains, sites)
gemini = Gemini(settings)
consents = CloudConsent(bus)
brain = Brain(settings, store, OllamaProvider(settings.ollama_url, settings.ollama_timeout_s), gemini, consent=consents.ask)
desktop = DesktopBridge(bus)
surfaces = Surfaces(browser, desktop)  # the Yuna browser, the owner's own browser and every app window, worked the same way
controller = Controller(bus, surfaces, gate, store, settings, brain)
controller.consents = consents
confirmations = Confirmations(bus)
controller.confirmations = confirmations
assistant = Assistant(bus, controller, desktop, brain, store, surfaces)
assistant.confirmations = confirmations
confirmations.standing = lambda kind: standing_grant(assistant.options.profile(), kind)
controller.assistant = assistant
reminder_scheduler = ReminderScheduler(store, bus, desktop, settings.timezone)
stt_client = httpx.AsyncClient(base_url=settings.stt_url, timeout=20, headers={"x-yuna-key": settings.stt_key})
started_at = time.time()
_background: set[asyncio.Task] = set()
live_session: LiveBridge | None = None  # the shell's current Gemini Live session (one shell at a time)


def spawn(coroutine) -> None:
	"""Fire-and-forget with a strong reference, so the task isn't garbage-collected mid-flight."""
	task = asyncio.create_task(coroutine)
	_background.add(task)
	task.add_done_callback(_background.discard)


GEMINI_KEY = "gemini_key"  # the store's name for the key typed in Settings (encrypted; never exported, returned or logged)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
	store.seed_demo_profile_if_empty()
	try:
		await gemini.set_saved_key(store.setting(GEMINI_KEY, private=True) or "")
	except Exception as error:  # unreadable (YUNA_DATA_KEY was changed): start without it rather than not at all
		log.warning("the saved Gemini key could not be read: %s", type(error).__name__)
	if brain.config()["mode"] == "hybrid":
		spawn(gemini.startup_check())  # Local only never contacts Google, not even to check a key
	spawn(_watch_models())
	assistant.timers.start()
	assistant.organizer.start()
	reminder_scheduler.start()  # due and missed reminders are delivered once the desktop app is connected
	yield
	await reminder_scheduler.stop()
	await browser.close()
	await stt_client.aclose()


app = FastAPI(title="Yuna agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def _authorized(token_header: str | None) -> bool:
	if not settings.local_token or not token_header:
		return False
	token = token_header.removeprefix("Bearer ").strip()
	return hmac.compare_digest(token.encode(), settings.local_token.encode())


@app.middleware("http")
async def guard(request: Request, call_next):
	if not ALLOWED_HOSTS.match(request.headers.get("host", "")):
		return JSONResponse({"error": "bad host"}, status_code=403)  # DNS-rebinding defence
	if request.url.path != "/health":
		if request.headers.get("origin"):
			return JSONResponse({"error": "web pages may not call Yuna"}, status_code=403)
		if not _authorized(request.headers.get("authorization")):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
	return await call_next(request)


@app.get("/health")
async def health():
	return {"ok": True, "engine": os.environ.get("YUNA_ENGINE", "docker"), "uptime_s": round(time.time() - started_at)}


@app.get("/v1/diagnostics")
async def diagnostics():
	stt = {"ok": False}
	with contextlib.suppress(Exception):
		stt = (await stt_client.get("/health", timeout=2)).json()
	return {
		"agent": {"ok": True, "session_id": bus.session_id, "uptime_s": round(time.time() - started_at)},
		"browser": await browser.status(),
		"gemini": {**gemini.status, "saved_key": bool(gemini.saved_key)},
		"stt": stt,
		"allowed_domains": settings.allowed_domains,
		"data_encryption": bool(store._aes),
		"mode": brain.config()["mode"],
		"ai": brain.status,
		"desktop": {"connected": desktop.available, "winhost": desktop.version or None, "outdated": desktop.outdated, "windows": len(desktop.windows), "tools": len(assistant.tools)},
		"live_voice": settings.gemini_live_voice,
	}


async def _watch_models() -> None:
	"""Keep per-job readiness current (Ollama started later, a model downloaded or removed) and tell the shell."""
	last = None
	while True:
		with contextlib.suppress(Exception):
			await brain.refresh()
			snapshot = json.dumps(brain.status, sort_keys=True)
			if snapshot != last:
				last = snapshot
				bus.emit(EventType.ai_status, brain.status, source="system")
		await asyncio.sleep(30)


@app.get("/v1/ai/status")
async def ai_status():
	return await brain.refresh()


@app.get("/v1/ai/models")
async def ai_models():
	return await brain.ollama.status()


async def _use_gemini_key(key: str) -> dict:
	store.set_setting(GEMINI_KEY, key, private=True)
	await gemini.set_saved_key(key)
	if live_session is not None:
		await live_session.stop()  # it was opened with the key before
	if brain.config()["mode"] == "hybrid":
		await gemini.startup_check()  # Local only never contacts Google, so there the key waits unchecked
	await brain.refresh()
	bus.emit(EventType.ai_status, brain.status, source="system")
	return {"ok": True, "gemini": {**gemini.status, "saved_key": bool(gemini.saved_key)}}


@app.put("/v1/ai/key")
async def save_gemini_key(request: Request):
	body = await request.json()
	key = body.get("key") if isinstance(body, dict) else None
	key = key.strip() if isinstance(key, str) else ""
	if not re.fullmatch(r"[A-Za-z0-9._-]{20,200}", key):
		return {"ok": False, "error": "That doesn't look like a Gemini key. Copy the whole key from Google AI Studio."}
	if not store._aes:
		return {"ok": False, "error": "Encryption isn't set up on this computer, so I won't store a key."}
	return await _use_gemini_key(key)


@app.delete("/v1/ai/key")
async def delete_gemini_key():
	return await _use_gemini_key("")


@app.put("/v1/ai/config")
async def ai_config(request: Request):
	try:
		config = await brain.set_config(dict(await request.json()))
	except (ValueError, TypeError) as error:
		raise HTTPException(400, str(error)) from error
	if config["mode"] == "hybrid" and not gemini.status.get("checked"):
		spawn(gemini.startup_check())
	await _close_live_unless_allowed()
	bus.emit(EventType.ai_status, brain.status, source="system")
	return brain.status


async def _close_live_unless_allowed() -> None:
	"""Switching the voice job off (or to Local only) ends an open Gemini Live session now, not at its next start."""
	global live_session
	if live_session is not None and not brain.allows_cloud("voice"):
		session, live_session = live_session, None
		with contextlib.suppress(Exception):
			await session.stop()
		bus.emit(EventType.live_state, {"state": "closed", "detail": "Voice conversation with Gemini was switched off."}, source="system")


def _model_name(body: dict) -> str:
	name = str(body.get("model", ""))
	if not MODEL_NAME.match(name):
		raise HTTPException(400, "invalid model name")
	return name


@app.post("/v1/ai/models/pull")
async def ai_pull(request: Request):
	"""Download a model. Only the Download button in Settings calls this; nothing downloads by itself."""
	model = _model_name(await request.json())
	log.info("model download requested by the owner: %s", model)

	async def progress():
		try:
			async for event in brain.ollama.pull(model):
				yield json.dumps(event) + "\n"
		except ProviderError as error:
			yield json.dumps({"status": "error", "error": str(error)}) + "\n"
		with contextlib.suppress(Exception):
			await brain.refresh()
			bus.emit(EventType.ai_status, brain.status, source="system")

	return StreamingResponse(progress(), media_type="application/x-ndjson")


@app.post("/v1/ai/models/unload")
async def ai_unload(request: Request):
	try:
		await brain.ollama.unload(_model_name(await request.json()))
	except ProviderError as error:
		raise HTTPException(503, str(error)) from error
	return {"ok": True}


@app.delete("/v1/ai/models/{name:path}")
async def ai_delete(name: str):
	if not MODEL_NAME.match(name):
		raise HTTPException(400, "invalid model name")
	try:
		await brain.ollama.delete(name)
	except ProviderError as error:
		raise HTTPException(503, str(error)) from error
	await brain.refresh()
	return {"ok": True}


@app.get("/v1/nexus")
async def nexus():
	return nexus_registry()


@app.get("/v1/preferences")
async def get_preferences():
	return store.preferences()


@app.put("/v1/preferences/{key}")
async def put_preference(key: str, request: Request):
	body = await request.json()
	try:
		store.set_preference(key, str(body["value"]), source="edited by you")
	except ValueError as error:
		raise HTTPException(400, str(error)) from error
	return {"ok": True}


@app.delete("/v1/preferences/{key}")
async def delete_preference(key: str):
	store.delete_preference(key)
	return {"ok": True}


RECURRENCES = {"", "daily", "weekdays", *(f"weekly:{d}" for d in range(7))}


def _reminder_fields(body: dict, partial: bool) -> dict:
	fields: dict = {}
	if "text" in body or not partial:
		text = str(body.get("text", "")).strip()
		if not 0 < len(text) <= 500:
			raise HTTPException(400, "a reminder needs text (up to 500 characters)")
		fields["text"] = text
	if "due_at" in body or not partial:
		due_at = body.get("due_at")
		if not isinstance(due_at, int) or isinstance(due_at, bool) or due_at <= 0:
			raise HTTPException(400, "due_at must be a time in milliseconds")
		fields["due_at"] = due_at
	if "recurrence" in body or not partial:
		recurrence = str(body.get("recurrence", ""))
		if recurrence not in RECURRENCES:
			raise HTTPException(400, "unknown repeat")
		fields["recurrence"] = recurrence
	return fields


@app.get("/v1/reminders")
async def get_reminders():
	return {"reminders": store.reminders(), "timezone": settings.timezone}


@app.post("/v1/reminders")
async def post_reminder(request: Request):
	fields = _reminder_fields(await request.json(), partial=False)
	try:
		return store.add_reminder(fields["text"], fields["due_at"], fields["recurrence"], settings.timezone)
	except RuntimeError as error:  # no data key: personal text is never stored unencrypted
		raise HTTPException(503, str(error)) from error


@app.put("/v1/reminders/{reminder_id}")
async def put_reminder(reminder_id: str, request: Request):
	if store.reminder(reminder_id) is None:
		raise HTTPException(404, "no such reminder")
	fields = _reminder_fields(await request.json(), partial=True)
	if "due_at" in fields:
		fields["status"] = "scheduled"  # moving a fired reminder to a new time schedules it again
	return store.update_reminder(reminder_id, **fields)


@app.delete("/v1/reminders/{reminder_id}")
async def delete_reminder(reminder_id: str):
	if not store.delete_reminder(reminder_id):
		raise HTTPException(404, "no such reminder")
	return {"ok": True}


@app.get("/v1/today")
async def get_today():
	"""Timers, focus, tasks and habits: what the widget and the home window show."""
	return assistant.organizer.today()


@app.post("/v1/organizer")
async def post_organizer(request: Request):
	body = await request.json()
	return await assistant.organizer.by_hand(str(body.get("op", "")), str(body.get("id", "")), str(body.get("text", "")))


@app.get("/v1/options")
async def get_options():
	return {"permission_profile": assistant.options.profile(), "profiles": PROFILES, "music_app": store.setting("music_app") or "youtube"}


@app.put("/v1/options")
async def put_options(request: Request):
	"""The owner's own choice in Yuna's window (the shell lets only that window reach this)."""
	body = await request.json()
	for key, allowed in (("permission_profile", PROFILES), ("music_app", ("youtube", "spotify"))):
		if key in body:
			if body[key] not in allowed:
				raise HTTPException(422, f"unknown {key}")
			if key == "permission_profile":
				assistant.options.use_profile(body[key])
			else:
				store.set_setting(key, body[key])
	return await get_options()


@app.get("/v1/accounts")
async def get_accounts():
	"""Saved sign-ins: website and account name. Windows Credential Manager has the passwords; nothing here can read them."""
	try:
		return {"accounts": await assistant.accounts.saved()}
	except (DesktopError, DesktopUnavailable):
		return {"accounts": []}


@app.post("/v1/accounts")
async def post_account(request: Request):
	"""Windows itself asks for the name and password; this answers at once."""
	site = str((await request.json()).get("site", ""))[:120]
	spawn(assistant.run_tool("save_account", {"site": site}, announce=True))
	return {"ok": True}


@app.post("/v1/accounts/forget")
async def forget_account(request: Request):
	body = await request.json()
	await desktop.call("accounts.forget", site=str(body.get("site", "")), account=str(body.get("account", "")))
	return {"ok": True}


@app.post("/v1/assistant/run")
async def assistant_run(request: Request):
	"""Run one assistant tool directly (diagnostics and the desktop e2e suite; the shell never exposes it to pages)."""
	body = await request.json()
	return await assistant.run_tool(str(body.get("tool", "")), dict(body.get("args") or {}), announce=bool(body.get("announce", True)))


@app.post("/v1/assistant/say")
async def assistant_say(request: Request):
	"""A typed or test utterance through the same path as finalized speech (local router, planner, form controller)."""
	body = await request.json()
	spawn(controller.utterance(str(body.get("text", ""))[:2000], "keyboard"))
	return {"accepted": True}


@app.get("/v1/voice/local")
async def local_voice_status(warm: bool = False):
	"""Whether Yuna's offline voice (Kokoro, in the speech service) is loaded, and the voices it offers. `warm` also starts loading it."""
	try:
		return (await (stt_client.post("/tts/warm", timeout=3) if warm else stt_client.get("/tts/status", timeout=3))).json()
	except (httpx.HTTPError, ValueError):
		return {"ready": False, "loading": False, "error": "The speech service isn't running.", "voices": []}


@app.post("/v1/voice/speak")
async def local_voice_speak(request: Request):
	"""One sentence in Yuna's local voice -> WAV. 503 while it loads, so the shell speaks with the Windows voice meanwhile."""
	try:
		body = await request.json()
		text, voice, speed = body.get("text", ""), body.get("voice", ""), float(body.get("speed", 1.0))
	except (ValueError, TypeError, AttributeError) as error:  # not JSON, not an object, or a speed that is not a number
		raise HTTPException(400, "send {text, voice?, speed?} as JSON") from error
	if not isinstance(text, str) or not isinstance(voice, str):
		raise HTTPException(400, "text and voice must be strings")
	text = text[:600]
	if not text.strip():
		raise HTTPException(400, "nothing to say")
	try:
		reply = await stt_client.post("/tts/speak", json={"text": text, "voice": voice[:40] or "af_bella", "speed": max(0.7, min(1.4, speed))}, timeout=60)
	except httpx.HTTPError as error:
		raise HTTPException(503, "The local voice isn't running.") from error
	if reply.status_code != 200:
		raise HTTPException(503, "The local voice isn't ready.")
	return Response(content=reply.content, media_type="audio/wav")


@app.post("/v1/diagnostics/gemini")
async def recheck_gemini():
	return await gemini.startup_check()


async def _transcribe(request: Request, prompt: str, role: str = "command") -> dict:
	body = await request.body()
	if not body or len(body) > 8_000_000:
		raise HTTPException(400, "audio missing or too large")
	try:
		response = await stt_client.post("/transcribe", content=body, params={"prompt": prompt, "role": role}, headers={"content-type": "audio/wav"})
		response.raise_for_status()
	except httpx.HTTPError as error:
		raise HTTPException(503, "Local speech recognition isn't running.") from error
	return response.json()


def _reliable(result: dict) -> tuple[bool, str]:
	text = (result.get("text") or "").strip()
	if not text:
		return False, "no speech"
	if result.get("no_speech_prob", 0) > 0.6:
		return False, "probably not speech"
	if result.get("avg_logprob", 0) < -1.1:
		return False, "unclear audio"
	if intents.clean(text) in WHISPER_HALLUCINATIONS and result.get("no_speech_prob", 0) > 0.2:
		return False, "probably not speech"
	return True, ""


def _shaky_but_consequential(result: dict, text: str) -> bool:
	"""A transcript Whisper was unsure of can be shown and answered, but it must not start something that sends, buys, posts,
	deletes or installs: a misheard word there is not a harmless mistake. Asked to say it again instead."""
	unsure = result.get("avg_logprob", 0) < SHAKY_LOGPROB or result.get("no_speech_prob", 0) > SHAKY_NO_SPEECH
	return unsure and bool(CONSEQUENTIAL.search(text))


@app.post("/v1/voice/utterance")
async def voice_utterance(request: Request, overlap: float = Query(0.0, ge=0.0, le=1.0)):
	"""Whisper fallback: a finalized utterance (WAV) -> text -> the controller, in one round trip.

	`overlap` is the share of the recording made while Yuna's own voice was playing (reported by the capsule)."""
	started = time.perf_counter()
	result = await _transcribe(request, assistant.recognition_prompt())
	ok, reason = _reliable(result)
	text = result.get("text", "").strip()
	if ok and echo.is_echo(text, overlap):
		ok, reason = False, "echo"  # Yuna hearing herself: never a command, never an answer
		log.info("dropped an utterance that repeated what Yuna just said (overlap %.2f)", overlap)
	if ok and _shaky_but_consequential(result, text):
		ok, reason = False, "unsure"
		assistant.say(f"I'm not sure I heard that right: “{text}”. Say it again so I don't do the wrong thing.", "info")
	if ok:
		bus.emit(EventType.transcript, {"role": "user", "text": text, "final": True}, source="stt")
		spawn(controller.utterance(text, "voice"))
	return {"accepted": ok, "reason": reason, "text": text if ok else "", "stt_ms": result.get("latency_ms"), "total_ms": round((time.perf_counter() - started) * 1000)}


@app.post("/v1/voice/ptt")
async def voice_ptt(request: Request, verbatim: bool = False):
	"""Push-to-talk (hold Ctrl+Space): one finished utterance -> accurate multilingual transcript -> dictation into the
	user's app, or a command (to Gemini Live when a voice session is open, else the local router/planner)."""
	started = time.perf_counter()
	body = await request.body()
	if not body or len(body) > 8_000_000:
		raise HTTPException(400, "audio missing or too large")
	vocabulary = [a["name"] for a in assistant._apps[:30]]
	transcript = await brain.transcribe(body, vocabulary)  # None unless the voice job is switched on for Gemini
	if transcript and brain.allows_cloud("voice") and transcript.get("text") and needs_second_opinion(transcript["text"], assistant.context.foreground.get("editable", False)):
		# Measured on Nepali and mixed clips: the fast recogniser is exact for dictation but can return another script
		# (Bengali) or mishear a loanword ("भोल्युम" -> "भोलि") in short commands, where the general model is right.
		second = await gemini.transcribe(body, vocabulary, models=[gemini.reasoning_model])
		if second and second.get("text") and (route_locally(second["text"]) or OTHER_SCRIPT.search(transcript["text"])):
			second["ms"] = (transcript.get("ms") or 0) + (second.get("ms") or 0)
			transcript = {**second, "model": f"{transcript['model']} -> {second['model']}"}
	if transcript is None or not transcript.get("text"):
		# Offline fallback: local Whisper (English model).
		result = await stt_client.post("/transcribe", content=body, params={"prompt": assistant.recognition_prompt(), "role": "command"}, headers={"content-type": "audio/wav"})
		whisper = result.json()
		ok, reason = _reliable(whisper)
		if ok and _shaky_but_consequential(whisper, whisper.get("text", "")):
			ok, reason = False, "unsure"
			assistant.say(f"I'm not sure I heard that right: “{whisper.get('text', '').strip()}”. Say it again so I don't do the wrong thing.", "info")
		if not ok:
			return {"accepted": False, "reason": reason}
		transcript = {"text": whisper.get("text", "").strip(), "model": "whisper " + str(whisper.get("model", "")), "ms": whisper.get("latency_ms")}
	text = transcript["text"].strip()
	if not text:
		return {"accepted": False, "reason": "no speech"}
	stt_ms = transcript.get("ms")
	foreground = assistant.context.foreground
	bus.emit(EventType.transcript, {"role": "user", "text": text, "final": True}, source="stt")
	mode = "assistant"
	starts_like_command = bool(intents.WAKE.match(text) or intents.BARE_WAKE.match(text) or intents.STOP.search(intents.clean(text)) or intents.STOP_NE.search(intents.clean(text)))
	if foreground.get("editable") and not starts_like_command and brain.available:
		if verbatim:
			mode = "dictation"
			spawn(assistant.run_tool("type_text", {"text": text}))
		else:
			plan = await brain.plan(text, assistant.planning_context(), assistant.tool_catalogue("" if brain.provider_for("main") == "gemini" else text + " type text"), push_to_talk=True)
			mode = (plan or {}).get("mode", "assistant")
			if plan is None:
				# Planning failed: held-to-talk into a text field with no command words is dictation. Type exactly what
				# was heard rather than lose the user's words.
				mode = "dictation"
				spawn(assistant.run_tool("type_text", {"text": text}))
			elif mode in ("dictation", "rewrite"):
				steps = plan.get("steps", [])[:2]
				for step in steps:
					with contextlib.suppress(json.JSONDecodeError):
						spawn(assistant.run_tool(step.get("tool", ""), json.loads(step.get("args_json") or "{}")))
				if mode == "dictation" and not any(step.get("tool") == "type_text" for step in steps):
					spawn(assistant.run_tool("type_text", {"text": text}))  # the plan forgot the words: type what was said
			elif plan and mode == "clarify" and plan.get("reply"):
				assistant.say(plan["reply"], "info")
	if mode not in ("dictation", "rewrite", "clarify"):
		if live_session is not None and live_session.session is not None:
			spawn(live_session.send_user_text(text))  # Live hears the user's own words and acts/speaks
		else:
			spawn(controller.utterance(text, "voice"))
	return {"accepted": True, "text": text, "mode": mode, "stt": transcript.get("model"), "stt_ms": stt_ms, "total_ms": round((time.perf_counter() - started) * 1000)}


@app.post("/v1/voice/wake")
async def voice_wake(request: Request, allow_bare: bool = False, test: bool = False, defer: bool = False):
	"""Local wake-phrase check on a short speech segment. Audio never leaves this machine."""
	# The small wake model answers "was that Hey Yuna?" fast; it runs on every speech segment while wake is on.
	result = await _transcribe(request, "Hey Yuna.", role="wake")
	ok, _ = _reliable(result)
	text = result.get("text", "").strip()
	match = WAKE.search(text) or (BARE_WAKE.search(text) if allow_bare else None)
	stt_ms = result.get("latency_ms") or 0
	if not ok or not match:
		return {"wake": False, "stt_ms": stt_ms}
	rest = text[match.end():].strip(" ,.!?")
	if len(rest.split()) >= 2:
		# "Hey Yuna, fill this form" in one breath. The wake model is too rough to act on: re-read the same audio
		# with the command model, and act only on what that one heard after the wake phrase.
		full = await _transcribe(request, "Hey " + assistant.recognition_prompt())
		stt_ms += full.get("latency_ms") or 0
		heard = full.get("text", "").strip()
		command_match = WAKE.search(heard) or BARE_WAKE.search(heard)
		rest = heard[command_match.end():].strip(" ,.!?") if command_match else heard
		if _reliable(full)[0] and len(rest.split()) >= 2 and not test and not defer and not _shaky_but_consequential(full, rest):
			# defer=true: the shell hands the command to the Gemini Live session it opens, in Yuna's own voice.
			bus.emit(EventType.transcript, {"role": "user", "text": rest, "final": True}, source="stt")
			spawn(controller.utterance(rest, "voice"))
	return {"wake": True, "command": rest, "stt_ms": stt_ms}


@app.post("/v1/screen")
async def screen(request: Request, query: str, display: str = "{}"):
	image = await request.body()
	if not image or len(image) > 12_000_000:
		raise HTTPException(400, "image missing or too large")
	spawn(controller.locate_on_screen(query, image, json.loads(display)))
	return {"accepted": True}


@app.get("/v1/profile")
async def get_profile():
	return store.profile()


@app.put("/v1/profile/{key}")
async def put_profile(key: str, request: Request):
	body = await request.json()
	store.set_profile_fact(key, str(body.get("label", key))[:80], str(body["value"])[:500], source="edited by you", review_status="approved")
	return {"ok": True}


@app.delete("/v1/profile/{key}")
async def delete_profile(key: str):
	store.delete_profile_fact(key)
	return {"ok": True}


@app.get("/v1/sites")
async def get_sites():
	"""Which websites Yuna may act on, as granted by the owner."""
	return {"sites": sites.list(), "always_allowed": settings.allowed_domains}


@app.delete("/v1/sites/{host}")
async def delete_site(host: str):
	if not sites.revoke(host):
		raise HTTPException(404, "no such site")
	return {"ok": True}


@app.put("/v1/sites/{host}/block")
async def block_site(host: str):
	if not re.match(r"^[\w.-]{1,253}$", host):
		raise HTTPException(400, "not a website name")
	sites.block(host)
	return {"ok": True}


@app.get("/v1/workflows")
async def get_workflows():
	return store.workflows()


@app.put("/v1/workflows/{workflow_id}")
async def rename_workflow(workflow_id: str, request: Request):
	"""Rename one. A name that can't be used is answered with the reason, which Settings shows beside the box."""
	body = await request.json()
	saved = store.workflows()
	if all(wf["workflow_id"] != workflow_id for wf in saved):
		raise HTTPException(404, "no such workflow")
	name, problem = workflows.clean_name(body.get("name") if isinstance(body, dict) else None, {wf["name"] for wf in saved if wf["workflow_id"] != workflow_id})
	if problem:
		return {"ok": False, "error": problem}
	store.rename_workflow(workflow_id, name)
	return {"ok": True, "name": name}


@app.delete("/v1/workflows/{workflow_id}")
async def delete_workflow(workflow_id: str):
	store.delete_workflow(workflow_id)
	return {"ok": True}


@app.get("/v1/activity")
async def get_activity():
	return store.activity()


@app.delete("/v1/activity")
async def clear_activity():
	store.clear_activity()
	return {"ok": True}


@app.get("/v1/audit")
async def get_audit(limit: int = Query(200, ge=1, le=1000)):
	"""Every tool Yuna ran: its name, permission level, outcome and argument names (values only where a tool marks them safe)."""
	return store.audit(limit)


@app.get("/v1/export")
async def export():
	return store.export_all()


@app.websocket("/ws")
async def websocket(socket: WebSocket):
	if socket.headers.get("origin") or not ALLOWED_HOSTS.match(socket.headers.get("host", "")):
		await socket.close(code=4403)
		return
	await socket.accept()
	try:
		first = json.loads(await asyncio.wait_for(socket.receive_text(), 5))
	except (asyncio.TimeoutError, json.JSONDecodeError, WebSocketDisconnect):
		await socket.close(code=4401)
		return
	if first.get("type") != "auth" or not _authorized(first.get("token")):
		await socket.close(code=4401)
		return
	global live_session
	subscriber_id, queue = bus.subscribe(first.get("last_sequence"))
	live: LiveBridge | None = None
	said_hello = False

	async def pump():
		while True:
			event = await queue.get()
			await socket.send_text(event.model_dump_json())

	pump_task = asyncio.create_task(pump())
	bus.emit(
		EventType.hello,
		{
			"mode": brain.config()["mode"],
			"ai": brain.status,
			"gemini": gemini.status,
			"task": controller.task.model_dump(mode="json") if controller.task else None,
		},
		source="system",
	)
	try:
		while True:
			raw = await socket.receive_text()
			try:
				command = ClientCommand.model_validate_json(raw)
			except ValidationError:
				await socket.send_text(json.dumps({"event_type": "error", "payload": {"message": "invalid command"}}))
				continue
			if live is not None and live_session is not live:
				live = None  # closed elsewhere (e.g. the voice job was switched off in Settings)
			if command.type == "live_audio":
				if live is not None and command.audio_b64 and brain.allows_cloud("voice"):
					import base64

					await live.send_audio(base64.b64decode(command.audio_b64))
			elif command.type == "desktop_result":
				desktop.resolve(command.request_id or "", bool(command.ok), command.result, command.error)
			elif command.type == "desktop_hello":
				said_hello = True
				desktop.hello(command.text or "unknown", (command.result or {}).get("commands"))
				assistant.organizer.publish()
			elif command.type == "desktop_windows":
				desktop.update_windows((command.result or {}).get("windows") or [], int((command.result or {}).get("foreground") or 0))
				assistant.follow(desktop.current_window())
				if assistant.organizer.data["focus"]:
					spawn(assistant.organizer.guard(desktop.current_window()))
			elif command.type == "cloud_consent":
				consents.resolve(command.consent_id or "", bool(command.approve))
			elif command.type == "confirm":
				confirmations.resolve(command.confirm_id or "", bool(command.approve))
			elif command.type == "reading_progress":
				if command.doc_id and command.index is not None and command.state in ("spoken", "interrupted"):
					assistant.browse.reader.progress(command.doc_id, command.index, command.state)
			elif command.type == "live_start":
				if not brain.allows_cloud("voice"):
					bus.emit(EventType.live_state, {"state": "unavailable", "detail": "Voice conversation with Gemini is off. Yuna listens with local Whisper."}, source="system")
				elif live is None:
					live = LiveBridge(gemini, controller, assistant)
					live_session = live
					try:
						await live.start(voice=command.voice or "", greet=bool(command.greet), text=command.text or "")
					except Exception as error:
						live = live_session = None
						bus.emit(EventType.live_state, {"state": "unavailable", "detail": str(error)[:200]}, source="gemini")
				elif command.text:
					await live.send_user_text(command.text)
			elif command.type == "live_stop":
				if live is not None:
					await live.stop()
					live = live_session = None
					bus.emit(EventType.live_state, {"state": "closed"}, source="gemini")
			else:
				spawn(controller.handle_command(command))
	except WebSocketDisconnect:
		pass
	finally:
		pump_task.cancel()
		bus.unsubscribe(subscriber_id)
		if said_hello:
			desktop.gone()
		if live is not None:
			await live.stop()
			if live_session is live:
				live_session = None
