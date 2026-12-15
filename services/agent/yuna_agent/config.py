"""Runtime configuration read from the environment. Secret values are never logged or returned by diagnostics."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
	return os.environ.get(name, default).strip()


def _env_list(name: str, default: str) -> list[str]:
	return [item.strip() for item in _env(name, default).split(",") if item.strip()]


def _gemini_keys() -> tuple[tuple[str, str], ...]:
	"""GEMINI_API_KEY, then GEMINI_API_KEY_1 … _9: tried in order; the next one takes over on quota/auth errors.
	Returned as (variable name, value). Only the name is ever shown in diagnostics or logs."""
	keys: list[tuple[str, str]] = []
	for name in ["GEMINI_API_KEY", *(f"GEMINI_API_KEY_{i}" for i in range(1, 10))]:
		value = _env(name).strip("\"'").strip()
		if value and value not in (v for _, v in keys):
			keys.append((name, value))
	return tuple(keys)


@dataclass(frozen=True)
class Settings:
	# Shared secret the desktop shell presents on every request. Generated into .env by scripts/setup.ps1.
	local_token: str = field(default_factory=lambda: _env("YUNA_LOCAL_TOKEN"))
	gemini_keys: tuple[tuple[str, str], ...] = field(default_factory=_gemini_keys)
	# Model ids are configuration, not code. A set model is used as given; empty means "first of the preference list
	# that this key can use and that answers a smoke test". Preferences were chosen by measurement (docs/validation.md).
	gemini_live_model: str = field(default_factory=lambda: _env("GEMINI_LIVE_MODEL"))
	gemini_reasoning_model: str = field(default_factory=lambda: _env("GEMINI_REASONING_MODEL"))
	gemini_vision_model: str = field(default_factory=lambda: _env("GEMINI_VISION_MODEL"))
	gemini_live_preferences: list[str] = field(
		default_factory=lambda: _env_list(
			"GEMINI_LIVE_PREFERENCES", "gemini-3.8-live,gemini-4-live,gemini-3.1-flash-live-preview,gemini-2.5-flash-native-audio-latest"
		)
	)
	gemini_reasoning_preferences: list[str] = field(
		default_factory=lambda: _env_list("GEMINI_REASONING_PREFERENCES", "gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-3.1-flash-lite")
	)
	# Push-to-talk dictation and Nepali speech: a dedicated transcription model (lists ne-NP); empty = reasoning model.
	gemini_transcribe_model: str = field(default_factory=lambda: _env("GEMINI_TRANSCRIBE_MODEL", "gemini-3.5-transcribe"))
	# Yuna's voice in Gemini Live (prebuilt voice name). The shell can override it per session from Settings.
	gemini_live_voice: str = field(default_factory=lambda: _env("GEMINI_LIVE_VOICE", "Sulafat"))
	# Short, structured decisions need little thinking; MINIMAL roughly halves latency. Models that reject it run without.
	gemini_thinking_level: str = field(default_factory=lambda: _env("GEMINI_THINKING_LEVEL", "MINIMAL").upper())
	# Every Gemini call is bounded: a slow model must never stall the task controller.
	gemini_timeout_s: float = field(default_factory=lambda: float(_env("GEMINI_TIMEOUT_SECONDS", "10")))
	# Where the managed Chrome's DevTools endpoint is reachable from this container.
	browser_cdp_host: str = field(default_factory=lambda: _env("YUNA_BROWSER_CDP_HOST", "host.docker.internal"))
	browser_cdp_port: int = field(default_factory=lambda: int(_env("YUNA_BROWSER_CDP_PORT", "9333")))
	# Origins Yuna may act on. Typing profile data or submitting is refused anywhere else.
	allowed_domains: list[str] = field(
		default_factory=lambda: _env_list("YUNA_ALLOWED_DOMAINS", "localhost,127.0.0.1,host.docker.internal")
	)
	# Reasoning: "local" (default; no AI request leaves this PC) or "hybrid" (Gemini only for jobs switched on in Settings).
	# Settings saved from the app override these defaults at runtime.
	ai_mode: str = field(default_factory=lambda: _env("YUNA_AI_MODE", "local").lower())
	# Ollama runs natively on the Windows host (GPU); from inside this container the host is host.docker.internal.
	ollama_url: str = field(default_factory=lambda: _env("OLLAMA_URL", "http://host.docker.internal:11434"))
	ollama_timeout_s: float = field(default_factory=lambda: float(_env("OLLAMA_TIMEOUT_SECONDS", "60")))
	# Local model per job. Empty = not chosen yet (Settings → AI shows the choices; nothing downloads by itself).
	model_main: str = field(default_factory=lambda: _env("YUNA_MODEL_MAIN"))
	model_fast: str = field(default_factory=lambda: _env("YUNA_MODEL_FAST"))
	model_vision: str = field(default_factory=lambda: _env("YUNA_MODEL_VISION"))
	model_embedding: str = field(default_factory=lambda: _env("YUNA_MODEL_EMBEDDING"))
	# Graphics memory of this PC in MB, told by the desktop app when it starts the agent; 0 = unknown.
	vram_mb: int = field(default_factory=lambda: int(_env("YUNA_VRAM_MB", "0") or 0))
	stt_key: str = field(default_factory=lambda: _env("YUNA_STT_KEY", ""), repr=False)  # made by the app for the two services it starts
	stt_url: str = field(default_factory=lambda: _env("YUNA_STT_URL", "http://stt:8790"))
	data_dir: str = field(default_factory=lambda: _env("YUNA_DATA_DIR", "/data"))
	# Reminders are understood and delivered in this time zone (IANA name).
	timezone: str = field(default_factory=lambda: _env("YUNA_TIMEZONE", "Asia/Kathmandu"))
	approval_ttl_seconds: int = field(default_factory=lambda: int(_env("YUNA_APPROVAL_TTL_SECONDS", "120")))
	max_task_steps: int = field(default_factory=lambda: int(_env("YUNA_MAX_TASK_STEPS", "80")))

	@property
	def gemini_configured(self) -> bool:
		return bool(self.gemini_keys)


settings = Settings()
