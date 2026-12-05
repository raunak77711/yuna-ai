"""Local speech-to-text for Yuna's fallback path and wake-phrase check (faster-whisper, CPU, int8).

Internal to the compose network: only the agent service calls it. Audio is transcribed in memory and never stored.
Two models, each with its own lock, so a wake check never waits behind a command transcription:
  command  WHISPER_MODEL       (default base.en)  what you say to Yuna
  wake     WHISPER_WAKE_MODEL  (default tiny.en)  only "is this 'Hey Yuna'?" on short segments
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import os
import threading
import time
import wave

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from faster_whisper import WhisperModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s stt: %(message)s")
log = logging.getLogger("stt")

COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "int8")
THREADS = int(os.environ.get("WHISPER_THREADS", "4"))
LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "en") or None
# Whisper pads every input to 30 s; commands and wake phrases are a few seconds, so encode a shorter window.
CHUNK_SECONDS = int(os.environ.get("WHISPER_CHUNK_SECONDS", "10"))


class Slot:
	def __init__(self, role: str, name: str):
		self.role, self.name = role, name
		self.model: WhisperModel | None = None
		self.lock = threading.Lock()  # one transcription per model instance at a time
		self.load_ms = 0

	def get(self) -> WhisperModel:
		if self.model is None:
			with self.lock:
				if self.model is None:
					started = time.perf_counter()
					model = WhisperModel(self.name, device="cpu", compute_type=COMPUTE_TYPE, cpu_threads=THREADS, download_root="/models")
					self.load_ms = round((time.perf_counter() - started) * 1000)
					# Warm up so the first real utterance isn't slow.
					list(model.transcribe(np.zeros(16000, dtype=np.float32), language=LANGUAGE, chunk_length=CHUNK_SECONDS)[0])
					self.model = model
					log.info("%s model %s (%s) loaded in %d ms", self.role, self.name, COMPUTE_TYPE, self.load_ms)
		return self.model


SLOTS = {
	"command": Slot("command", os.environ.get("WHISPER_MODEL", "base.en")),
	"wake": Slot("wake", os.environ.get("WHISPER_WAKE_MODEL", "tiny.en")),
}


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
	for slot in SLOTS.values():
		threading.Thread(target=slot.get, daemon=True).start()  # warm in the background; /health reports readiness
	yield


app = FastAPI(title="Yuna STT", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.get("/health")
def health():
	command, wake = SLOTS["command"], SLOTS["wake"]
	return {
		"ok": command.model is not None and wake.model is not None,
		"model": command.name,
		"wake_model": wake.name,
		"compute_type": COMPUTE_TYPE,
		"language": LANGUAGE,
		"chunk_seconds": CHUNK_SECONDS,
		"load_ms": command.load_ms,
		"wake_load_ms": wake.load_ms,
	}


def _pcm_from_wav(data: bytes) -> np.ndarray:
	with wave.open(io.BytesIO(data)) as reader:
		if reader.getsampwidth() != 2:
			raise ValueError("expected 16-bit PCM WAV")
		rate, channels = reader.getframerate(), reader.getnchannels()
		samples = np.frombuffer(reader.readframes(reader.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
	if channels > 1:
		samples = samples.reshape(-1, channels).mean(axis=1)
	if rate != 16000:  # linear resample; the shell already sends 16 kHz, this is a safety net
		target = int(len(samples) * 16000 / rate)
		samples = np.interp(np.linspace(0, len(samples), target, endpoint=False), np.arange(len(samples)), samples).astype(np.float32)
	return samples


def _run(slot: Slot, audio: np.ndarray, prompt: str) -> tuple[list, object, int]:
	model = slot.get()
	with slot.lock:
		started = time.perf_counter()
		segments, info = model.transcribe(
			audio,
			language=LANGUAGE,
			beam_size=1,  # greedy: fastest, accurate enough for short commands
			vad_filter=True,
			vad_parameters={"min_silence_duration_ms": 300},
			initial_prompt=prompt or None,
			condition_on_previous_text=False,
			without_timestamps=True,
			chunk_length=CHUNK_SECONDS,
		)
		segments = list(segments)
	return segments, info, round((time.perf_counter() - started) * 1000)


@app.post("/transcribe")
async def transcribe(request: Request, prompt: str = "", role: str = "command"):
	slot = SLOTS.get(role)
	if slot is None:
		raise HTTPException(400, "role must be command or wake")
	data = await request.body()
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
