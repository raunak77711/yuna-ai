"""Local speech-to-text for Yuna's fallback path and wake-phrase check (faster-whisper, CPU, int8).

Internal to the compose network: only the agent service calls it. Audio is transcribed in memory and never stored.
Two models, each with its own lock, so a wake check never waits behind a command transcription:
  command  WHISPER_MODEL       (default small)    what you say to Yuna, in English or Nepali
  wake     WHISPER_WAKE_MODEL  (default base.en)  only "is this 'Hey Yuna'?" on short segments
Measured on real Indian-accented English (docs/validation.md): base.en gets 27% of words wrong, small with beam search 13%.
The command model is dropped from memory after WHISPER_IDLE_MINUTES without speech and loads again in about 1.5 s.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import io
import logging
import os
import threading
import time
import wave

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from faster_whisper import WhisperModel
from fastapi.responses import Response
from pydantic import BaseModel, Field

import hardware
import tts

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s stt: %(message)s")
log = logging.getLogger("stt")

COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "int8")
THREADS = int(os.environ.get("WHISPER_THREADS") or str(max(2, min(6, (os.cpu_count() or 4) // 2))))
# "auto" picks between LANGUAGES for each utterance; a fixed code ("en") skips that. English-only models ignore it.
LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "auto") or "auto"
LANGUAGES = tuple(x.strip() for x in os.environ.get("WHISPER_LANGUAGES", "en,ne").split(",") if x.strip())
BEAM = int(os.environ.get("WHISPER_BEAM", "5"))
IDLE_S = float(os.environ.get("WHISPER_IDLE_MINUTES", "15")) * 60
# Whisper pads every input to 30 s; commands and wake phrases are a few seconds, so encode a shorter window.
MODELS_DIR = os.environ.get("WHISPER_MODELS_DIR", "/models")
CHUNK_SECONDS = int(os.environ.get("WHISPER_CHUNK_SECONDS", "10"))


class Slot:
	def __init__(self, role: str, name: str, device: str = "cpu", compute_type: str = ""):
		self.role, self.name = role, name
		self.device, self.compute_type = device, compute_type or COMPUTE_TYPE
		self.model: WhisperModel | None = None
		self.lock = threading.Lock()  # one transcription per model instance at a time
		self.load_ms = 0
		self.used = time.monotonic()

	def rest(self) -> None:
		"""Free the memory when nobody has spoken for a while. Never while a transcription is running."""
		if self.model is not None and time.monotonic() - self.used > IDLE_S and self.lock.acquire(blocking=False):
			try:
				self.model = None
				log.info("%s model %s unloaded while idle", self.role, self.name)
			finally:
				self.lock.release()

	def get(self) -> WhisperModel:
		if self.model is None:
			with self.lock:
				if self.model is None:
					started = time.perf_counter()
					try:
						model = WhisperModel(self.name, device=self.device, compute_type=self.compute_type, cpu_threads=THREADS, download_root=MODELS_DIR)
					except Exception as error:  # noqa: BLE001 - a model WHISPER_MODEL=auto picked that isn't downloaded or can't run here
						if self.name == hardware.FALLBACK and self.device == "cpu":
							raise
						log.warning("%s model %s (%s) couldn't load (%s); using %s on the CPU", self.role, self.name, self.device, str(error)[:120], hardware.FALLBACK)
						self.name, self.device, self.compute_type = hardware.FALLBACK, "cpu", COMPUTE_TYPE
						model = WhisperModel(self.name, device="cpu", compute_type=COMPUTE_TYPE, cpu_threads=THREADS, download_root=MODELS_DIR)
					self.load_ms = round((time.perf_counter() - started) * 1000)
					# Warm up so the first real utterance isn't slow.
					list(model.transcribe(np.zeros(16000, dtype=np.float32), language="en", chunk_length=CHUNK_SECONDS)[0])
					self.model = model
					log.info("%s model %s (%s, %s) loaded in %d ms", self.role, self.name, self.device, self.compute_type, self.load_ms)
		return self.model


_WANTED = os.environ.get("WHISPER_MODEL", "small")
CHOICE = hardware.choose(hardware.probe()) if _WANTED == "auto" else hardware.fixed(_WANTED, COMPUTE_TYPE)
SLOTS = {
	"command": Slot("command", CHOICE.model, CHOICE.device, CHOICE.compute_type),
	"wake": Slot("wake", os.environ.get("WHISPER_WAKE_MODEL", "base.en")),
}


VOICE = tts.LocalVoice(MODELS_DIR)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
	for slot in SLOTS.values():
		threading.Thread(target=slot.get, daemon=True).start()  # warm in the background; /health reports readiness

	async def tidy() -> None:
		while IDLE_S > 0:
			await asyncio.sleep(60)
			SLOTS["command"].rest()  # the small wake model stays: it has to answer at once
			VOICE.rest()

	task = asyncio.create_task(tidy())
	yield
	task.cancel()


app = FastAPI(title="Yuna STT", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


KEY = os.environ.get("YUNA_STT_KEY", "")  # shared with the agent by the app that starts both; empty inside the compose network
MAX_BYTES = 8_000_000  # what the desktop app may send; about four minutes
MAX_SECONDS = 240


async def _guarded_body(request: Request) -> bytes:
	"""Only Yuna's agent may use this: web pages (which always send Origin) and other programs are turned away."""
	if "origin" in request.headers or not hmac.compare_digest(request.headers.get("x-yuna-key", "").encode(), KEY.encode()):
		raise HTTPException(403, "not for you")
	body = bytearray()
	async for part in request.stream():
		body += part
		if len(body) > MAX_BYTES:
			raise HTTPException(413, "too long")
	return bytes(body)


@app.get("/health")
def health():
	command, wake = SLOTS["command"], SLOTS["wake"]
	return {
		"ok": command.load_ms > 0 and wake.load_ms > 0,  # loaded at least once: a resting model comes back by itself
		"model": command.name,
		"model_choice": CHOICE.reason,
		"device": command.device,
		"wake_model": wake.name,
		"compute_type": COMPUTE_TYPE,
		"language": LANGUAGE,
		"chunk_seconds": CHUNK_SECONDS,
		"load_ms": command.load_ms,
		"wake_load_ms": wake.load_ms,
	}


class Speak(BaseModel):
	text: str = Field(max_length=4000)
	voice: str = Field(default=tts.DEFAULT_VOICE, max_length=40)
	speed: float = Field(default=1.0, ge=0.5, le=2.0)


@app.get("/tts/status")
def tts_status(request: Request):
	_guard(request)
	return VOICE.status()


@app.post("/tts/warm")
async def tts_warm(request: Request):
	"""Load the offline voice in the background (idempotent), so the first reply isn't spoken by the Windows voice."""
	_guard(request)
	if not VOICE.ready() and not VOICE.busy:
		threading.Thread(target=lambda: _quiet(VOICE.get), daemon=True).start()
	return VOICE.status()


@app.post("/tts/speak")
async def tts_speak(request: Request, body: Speak):
	"""One short piece of text (the shell sends a sentence at a time) -> a WAV. 503 while the voice is still loading."""
	_guard(request)
	if not VOICE.ready():
		threading.Thread(target=lambda: _quiet(VOICE.get), daemon=True).start()  # start loading; the shell uses the Windows voice meanwhile
		raise HTTPException(503, "the local voice is loading" if not VOICE.error else VOICE.error)
	try:
		audio = await asyncio.to_thread(VOICE.speak, body.text, body.voice, body.speed)
	except Exception as error:  # noqa: BLE001
		log.warning("speak failed: %s", error)
		raise HTTPException(500, "the local voice failed") from error
	return Response(content=audio, media_type="audio/wav")


def _quiet(call) -> None:
	with contextlib.suppress(Exception):
		call()


def _guard(request: Request) -> None:
	if "origin" in request.headers or not hmac.compare_digest(request.headers.get("x-yuna-key", "").encode(), KEY.encode()):
		raise HTTPException(403, "not for you")


def _pcm_from_wav(data: bytes) -> np.ndarray:
	with wave.open(io.BytesIO(data)) as reader:
		if reader.getsampwidth() != 2:
			raise ValueError("expected 16-bit PCM WAV")
		rate, channels = reader.getframerate(), reader.getnchannels()
		if not 8000 <= rate <= 48000 or channels > 2 or reader.getnframes() / rate > MAX_SECONDS:
			raise ValueError("unexpected sample rate, channels or length")
		samples = np.frombuffer(reader.readframes(reader.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
	if channels > 1:
		samples = samples.reshape(-1, channels).mean(axis=1)
	if rate != 16000:  # linear resample; the shell already sends 16 kHz, this is a safety net
		target = int(len(samples) * 16000 / rate)
		samples = np.interp(np.linspace(0, len(samples), target, endpoint=False), np.arange(len(samples)), samples).astype(np.float32)
	return samples


def _language(model: WhisperModel, audio: np.ndarray) -> str:
	"""The likelier of the owner's languages. Whisper often calls Nepali Hindi (same script), so Hindi counts as Nepali."""
	if not model.model.is_multilingual:
		return "en"
	if LANGUAGE != "auto":
		return LANGUAGE
	# The library's own detection pads to 30 s, which costs more than the transcription: look at the first few seconds.
	features = model.feature_extractor(audio[: 16000 * CHUNK_SECONDS], chunk_length=CHUNK_SECONDS)
	likely = {token.strip("<|>"): p for token, p in model.model.detect_language(model.encode(features))[0]}
	if "ne" in LANGUAGES:
		likely["ne"] = max(likely.get("ne", 0), likely.get("hi", 0))
	return max(LANGUAGES, key=lambda code: likely.get(code, 0))


def _run(slot: Slot, audio: np.ndarray, prompt: str) -> tuple[list, object, int]:
	slot.used = time.monotonic()
	model = slot.get()
	with slot.lock:
		started = time.perf_counter()
		language = _language(model, audio)
		segments, info = model.transcribe(
			audio,
			language=language,
			beam_size=BEAM if slot.role == "command" else 1,
			# Nepali speakers mix English names in; an English prompt would pull Nepali speech into English.

			vad_filter=True,
			vad_parameters={"min_silence_duration_ms": 300},
			initial_prompt=(prompt or None) if language == "en" else None,
			condition_on_previous_text=False,
			without_timestamps=True,
			chunk_length=CHUNK_SECONDS,
			# Unclear speech can make Whisper repeat itself, retrying for half a minute: one try, no loops, a length limit.
			temperature=0.0,
			no_repeat_ngram_size=4,
			max_new_tokens=120,
		)
		segments = list(segments)
	return segments, info, round((time.perf_counter() - started) * 1000)


@app.post("/transcribe")
async def transcribe(request: Request, prompt: str = "", role: str = "command"):
	slot = SLOTS.get(role)
	if slot is None:
		raise HTTPException(400, "role must be command or wake")
	data = await _guarded_body(request)
	try:
		audio = _pcm_from_wav(data)
	except (wave.Error, ValueError, EOFError) as error:
		raise HTTPException(400, f"bad audio: {error}") from error
	duration = len(audio) / 16000
	if duration < 0.25:
		return {"text": "", "duration": duration, "no_speech_prob": 1.0, "avg_logprob": 0.0, "latency_ms": 0, "model": slot.name}
	# Off the event loop: health checks and the other model keep answering while this one works.
	segments, info, latency = await asyncio.to_thread(_run, slot, audio, prompt)
	text = " ".join(segment.text.strip() for segment in segments).strip()
	return {
		"text": text,
		"language": info.language,
		"duration": round(duration, 2),
		"no_speech_prob": max((s.no_speech_prob for s in segments), default=1.0),
		"avg_logprob": min((s.avg_logprob for s in segments), default=0.0),
		"latency_ms": latency,
		"model": slot.name,
	}
