"""Yuna's local voice: Kokoro-82M (Apache-2.0) on onnxruntime, CPU, int8. Used when Gemini Live isn't (offline, or by choice).

Why Kokoro: of the open models tried on this class of laptop (docs/voice-models.md) it is the only one that is natural,
soft and expressive in an adult female voice, Apache-licensed (Piper's engine is GPL-3, Meta's MMS voices are
CC-BY-NC), 92 MB quantised, and fast enough to speak sentence by sentence (about 0.6x real time on 8 threads).
Nepali has no Nepali-trained voice in Kokoro: Devanagari text is read by its Hindi female voice with Nepali phonemes
from espeak-ng. It is understandable, with a Hindi-leaning accent; Gemini Live is the proper Nepali voice.

The weights are not in the repository: they are downloaded once (about 120 MB) to the models folder and checked against
the SHA-256 below, so a swapped or truncated file is refused.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import threading
import time
from collections import OrderedDict
import urllib.request
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("stt.tts")

BASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = {
	"kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
	"voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
SAMPLE_RATE = 24000
MAX_CHARS = 600
CACHE_ENTRIES = 40  # short, repeated replies ("Done.", "Okay, opening it.") are made once
CACHE_CHARS = 90
IDLE_S = float(os.environ.get("YUNA_TTS_IDLE_MINUTES", "10")) * 60
THREADS = int(os.environ.get("YUNA_TTS_THREADS") or min(8, os.cpu_count() or 4))

# id -> (name, how it sounds, espeak language). All adult women.
VOICES: dict[str, tuple[str, str, str]] = {
	"af_heart": ("Heart", "warm and soft", "en-us"),
	"af_nicole": ("Nicole", "calm and hushed", "en-us"),
	"af_sarah": ("Sarah", "gentle and friendly", "en-us"),
	"af_bella": ("Bella", "bright and expressive", "en-us"),
	"bf_emma": ("Emma", "British, composed", "en-gb"),
	"af_aoede": ("Aoede", "light and musical", "en-us"),
	"af_sky": ("Sky", "young and airy", "en-us"),
	"bf_lily": ("Lily", "British, delicate", "en-gb"),
}
DEFAULT_VOICE = "af_bella"
NEPALI_VOICE, NEPALI_LANG = "hf_alpha", "ne"
DEVANAGARI = re.compile(r"[\u0900-\u097f]")


def plan(text: str, voice: str) -> tuple[str, str]:
	"""The voice and espeak language that will actually speak this text. Devanagari is always read by the Nepali setup:
	an English voice reading it would spell it out letter by letter."""
	if len(DEVANAGARI.findall(text)) > len(re.findall(r"[A-Za-z]", text)) / 2:
		return NEPALI_VOICE, NEPALI_LANG
	voice = voice if voice in VOICES else DEFAULT_VOICE
	return voice, VOICES[voice][2]


# Written forms a voice reads badly, and how a person would say them. Whole words only; case-insensitive for the spelled-out ones.
SAY = (
	(re.compile(r"\bVS ?Code\b", re.I), "V S Code"),
	(re.compile(r"\bi\.e\.", re.I), "that is"),
	(re.compile(r"\be\.g\.", re.I), "for example"),
	(re.compile(r"\betc\.", re.I), "and so on"),
	(re.compile(r"\bvs\.?(?=\s)", re.I), "versus"),
	(re.compile(r"\b(UI|PDF|USB|CPU|GPU|RAM|API|URL|NPR|SMS|OTP|PIN|AI|PC)\b"), lambda m: " ".join(m.group(1))),
	(re.compile(r"(\d)\s*%"), r"\1 percent"),
	(re.compile(r"\s&\s"), " and "),
	(re.compile(r"\b(\w+)\.(py|js|ts|tsx|json|txt|md|docx?|xlsx?|pptx?|pdf|png|jpe?g|mp3|mp4|exe)\b", re.I), r"\1 dot \2"),
)
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]")


def clean(text: str) -> str:
	"""What is safe and sensible to say: no markup, links, code fences or emoji read out, and written forms said the way a
	person says them ("VS Code" -> "V S Code", "report.docx" -> "report dot docx"). Bounded length."""
	text = re.sub(r"```.*?```", " ", text, flags=re.S)
	text = re.sub(r"https?://\S+", " link ", text)
	text = EMOJI.sub("", text)
	text = re.sub(r"[*_`#>~|]+", "", text)
	for pattern, spoken in SAY:
		text = pattern.sub(spoken, text)
	text = re.sub(r"\s+", " ", text).strip()
	return text[:MAX_CHARS]


def to_wav(samples: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
	"""16-bit mono WAV, with a few milliseconds of fade at both ends so sentences join without a click."""
	data = np.clip(samples.astype(np.float32), -1.0, 1.0)
	fade = min(len(data) // 2, int(rate * 0.008))
	if fade:
		ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
		data[:fade] *= ramp
		data[-fade:] *= ramp[::-1]
	out = io.BytesIO()
	with wave.open(out, "wb") as writer:
		writer.setnchannels(1)
		writer.setsampwidth(2)
		writer.setframerate(rate)
		writer.writeframes((data * 32767).astype(np.int16).tobytes())
	return out.getvalue()


def sha256(path: Path) -> str:
	digest = hashlib.sha256()
	with path.open("rb") as handle:
		for block in iter(lambda: handle.read(1 << 20), b""):
			digest.update(block)
	return digest.hexdigest()


class LocalVoice:
	def __init__(self, models_dir: str) -> None:
		self.dir = Path(models_dir) / "kokoro"
		self.engine = None
		self.lock = threading.Lock()
		self.used = time.monotonic()
		self.load_ms = 0
		self.error = ""
		self.busy = False
		self.cache: OrderedDict[tuple[str, str, float], bytes] = OrderedDict()
		self.hits = 0

	def _fetch(self) -> None:
		self.dir.mkdir(parents=True, exist_ok=True)
		for name, expected in FILES.items():
			path = self.dir / name
			if path.exists() and sha256(path) == expected:
				continue
			log.info("downloading %s", name)
			part = path.with_suffix(path.suffix + ".part")
			with urllib.request.urlopen(BASE_URL + name, timeout=60) as response, part.open("wb") as handle:  # noqa: S310 - fixed https URL
				while block := response.read(1 << 20):
					handle.write(block)
			if sha256(part) != expected:
				part.unlink(missing_ok=True)
				raise RuntimeError(f"{name} did not match its checksum; refusing to use it")
			part.replace(path)

	def ready(self) -> bool:
		return self.engine is not None

	def get(self):
		if self.engine is None:
			with self.lock:
				if self.engine is None:
					self.busy = True
					try:
						started = time.perf_counter()
						self._fetch()
						import onnxruntime as ort
						from kokoro_onnx import Kokoro

						options = ort.SessionOptions()
						options.intra_op_num_threads = THREADS
						options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
						session = ort.InferenceSession(str(self.dir / "kokoro-v1.0.int8.onnx"), sess_options=options, providers=["CPUExecutionProvider"])
						engine = Kokoro.from_session(session, str(self.dir / "voices-v1.0.bin"))
						engine.create("Hello.", voice=DEFAULT_VOICE, lang="en-us")  # warm up: the first call is slow
						self.engine, self.error = engine, ""
						self.load_ms = round((time.perf_counter() - started) * 1000)
						log.info("kokoro loaded in %d ms (%d threads)", self.load_ms, THREADS)
					except Exception as error:  # noqa: BLE001 - reported through /health, the shell falls back to the Windows voice
						self.error = str(error)[:200]
						log.warning("local voice unavailable: %s", error)
						raise
					finally:
						self.busy = False
		return self.engine

	def rest(self) -> None:
		if self.engine is not None and time.monotonic() - self.used > IDLE_S and self.lock.acquire(blocking=False):
			try:
				self.engine = None
				self.cache.clear()
				log.info("kokoro unloaded while idle")
			finally:
				self.lock.release()

	def speak(self, text: str, voice: str = DEFAULT_VOICE, speed: float = 1.0) -> bytes:
		text = clean(text)
		if not text:
			return b""
		engine = self.get()
		voice, lang = plan(text, voice)
		speed = round(max(0.7, min(1.4, float(speed))), 2)
		key = (text, voice, speed)
		if key in self.cache:
			self.cache.move_to_end(key)
			self.hits += 1
			return self.cache[key]
		self.used = time.monotonic()
		with self.lock:
			samples, rate = engine.create(text, voice=voice, speed=speed, lang=lang)
		self.used = time.monotonic()
		wav = to_wav(samples, rate)
		if len(text) <= CACHE_CHARS:
			self.cache[key] = wav
			while len(self.cache) > CACHE_ENTRIES:
				self.cache.popitem(last=False)
		return wav

	def status(self) -> dict:
		return {"ready": self.ready(), "loading": self.busy, "error": self.error, "load_ms": self.load_ms, "voices": [{"id": k, "name": v[0], "tone": v[1]} for k, v in VOICES.items()]}
