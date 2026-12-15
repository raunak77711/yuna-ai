"""The local voice's decisions that don't need the model: which voice speaks what, what is safe to say, the audio it makes."""

import importlib.util
import io
import wave
from pathlib import Path

import numpy as np

spec = importlib.util.spec_from_file_location("stt_tts", Path(__file__).resolve().parents[2] / "stt" / "tts.py")
tts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tts)


def test_english_keeps_the_chosen_voice_and_an_unknown_voice_falls_back():
	assert tts.plan("Playing Blinding Lights.", "af_nicole") == ("af_nicole", "en-us")
	assert tts.plan("Of course.", "bf_emma") == ("bf_emma", "en-gb")
	assert tts.plan("Of course.", "am_adam") == ("af_heart", "en-us")  # only the voices listed here, all women


def test_nepali_text_is_read_by_the_nepali_setup_whatever_voice_was_chosen():
	assert tts.plan("नमस्ते, म युना हुँ।", "af_heart") == (tts.NEPALI_VOICE, tts.NEPALI_LANG)
	assert tts.plan("Playing Sade by Pearls. ठीक छ।", "af_heart")[0] == "af_heart"  # mostly English with one Nepali word


def test_what_is_spoken_has_no_markup_links_or_code():
	said = tts.clean("**Done.** See https://example.com/a?b=1 and `code`.\n```py\nprint(1)\n```\nBye")
	assert "http" not in said and "*" not in said and "print" not in said and "`" not in said
	assert said.startswith("Done.") and said.endswith("Bye")
	assert len(tts.clean("word " * 1000)) <= tts.MAX_CHARS


def test_the_wav_is_16_bit_mono_and_fades_so_sentences_join_without_a_click():
	loud = np.ones(24000, dtype=np.float32) * 0.9
	data = tts.to_wav(loud)
	with wave.open(io.BytesIO(data)) as reader:
		assert (reader.getnchannels(), reader.getsampwidth(), reader.getframerate(), reader.getnframes()) == (1, 2, 24000, 24000)
		samples = np.frombuffer(reader.readframes(reader.getnframes()), dtype=np.int16)
	assert samples[0] == 0 and samples[-1] == 0 and samples[len(samples) // 2] > 25000


def test_every_listed_voice_is_a_known_female_kokoro_voice():
	assert all(v.startswith(("af_", "bf_")) for v in tts.VOICES) and tts.DEFAULT_VOICE in tts.VOICES


def test_a_model_file_that_fails_its_checksum_is_refused(tmp_path, monkeypatch):
	voice = tts.LocalVoice(str(tmp_path))
	bad = b"not the model"

	class Response:
		def __init__(self): self.data = io.BytesIO(bad)
		def __enter__(self): return self
		def __exit__(self, *a): return False
		def read(self, n): return self.data.read(n)

	monkeypatch.setattr(tts.urllib.request, "urlopen", lambda *a, **k: Response())
	try:
		voice._fetch()
		raised = False
	except RuntimeError as error:
		raised = "checksum" in str(error)
	assert raised and not list((tmp_path / "kokoro").glob("*.onnx")) and not list((tmp_path / "kokoro").glob("*.part"))


# ---- the agent's two routes to the voice -----------------------------------------------------------------------------

def _client(monkeypatch, reply):
	import httpx
	from fastapi.testclient import TestClient
	from yuna_agent import app as agent_app

	seen = {}

	async def handler(request: httpx.Request):
		seen["path"], seen["body"] = request.url.path, request.content
		return reply(request)

	monkeypatch.setattr(agent_app, "stt_client", httpx.AsyncClient(base_url="http://stt", transport=httpx.MockTransport(handler)))
	return TestClient(agent_app.app, base_url="http://127.0.0.1:8765"), seen


AUTH = {"Authorization": "Bearer test-token"}


def test_speak_returns_the_wav_from_the_speech_service(monkeypatch):
	import httpx
	client, seen = _client(monkeypatch, lambda r: httpx.Response(200, content=b"RIFFxxxx", headers={"content-type": "audio/wav"}))
	reply = client.post("/v1/voice/speak", json={"text": "Hello there.", "voice": "af_nicole", "speed": 5}, headers=AUTH)
	assert reply.status_code == 200 and reply.content == b"RIFFxxxx" and reply.headers["content-type"] == "audio/wav"
	assert seen["path"] == "/tts/speak" and b'"af_nicole"' in seen["body"] and b'"speed":1.4' in seen["body"].replace(b" ", b"")  # speed is clamped


def test_speak_says_503_while_the_voice_is_loading_so_the_shell_uses_the_windows_voice(monkeypatch):
	import httpx
	client, _ = _client(monkeypatch, lambda r: httpx.Response(503, json={"detail": "loading"}))
	assert client.post("/v1/voice/speak", json={"text": "Hello."}, headers=AUTH).status_code == 503


def test_speak_needs_the_token_and_something_to_say(monkeypatch):
	import httpx
	client, _ = _client(monkeypatch, lambda r: httpx.Response(200, content=b"x"))
	assert client.post("/v1/voice/speak", json={"text": "Hi"}).status_code == 401
	assert client.post("/v1/voice/speak", json={"text": "  "}, headers=AUTH).status_code == 400


def test_local_voice_status_is_reported_even_when_the_speech_service_is_down(monkeypatch):
	import httpx
	client, _ = _client(monkeypatch, lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")))
	status = client.get("/v1/voice/local", headers=AUTH).json()
	assert status["ready"] is False and "isn't running" in status["error"]


def test_written_forms_are_said_the_way_a_person_says_them():
	said = tts.clean("I opened VS Code, e.g. your project (100%), see report.docx & main.py — the PDF and the GPU etc.")
	assert "V S Code" in said and "for example" in said and "100 percent" in said
	assert "report dot docx" in said and "main dot py" in said and " and " in said
	assert "P D F" in said and "G P U" in said and "and so on" in said


def test_emoji_and_symbols_are_not_read_out_but_words_next_to_them_are_kept():
	assert tts.clean("Done 🎉 Playing it ✅ now") == "Done Playing it now"
	assert tts.clean("Pause. It's a vs. b") == "Pause. It's a versus b"


class CountingEngine:
	def __init__(self):
		self.made = []

	def create(self, text, voice, speed, lang):
		self.made.append((text, voice, speed, lang))
		return np.ones(2400, dtype=np.float32) * 0.1, 24000


def voice_with(engine, tmp_path):
	v = tts.LocalVoice(str(tmp_path))
	v.engine = engine
	return v


def test_a_short_reply_said_twice_is_made_once(tmp_path):
	engine = CountingEngine()
	v = voice_with(engine, tmp_path)
	first = v.speak("Done.", "af_heart", 1.0)
	assert v.speak("Done.", "af_heart", 1.0) == first and len(engine.made) == 1 and v.hits == 1
	v.speak("Done.", "af_nicole", 1.0)  # another voice, another recording
	v.speak("Done.", "af_heart", 1.2)  # another speed too
	assert len(engine.made) == 3


def test_long_text_is_not_cached_and_the_cache_is_bounded(tmp_path):
	engine = CountingEngine()
	v = voice_with(engine, tmp_path)
	long = "word " * 40
	v.speak(long, "af_heart", 1.0)
	v.speak(long, "af_heart", 1.0)
	assert len(engine.made) == 2 and not v.cache
	for i in range(tts.CACHE_ENTRIES + 10):
		v.speak(f"Reply number {i}.", "af_heart", 1.0)
	assert len(v.cache) == tts.CACHE_ENTRIES


def test_asking_for_the_voice_with_warm_starts_loading_it(monkeypatch):
	import httpx
	client, seen = _client(monkeypatch, lambda r: httpx.Response(200, json={"ready": False, "loading": True, "error": "", "voices": []}))
	assert client.get("/v1/voice/local?warm=true", headers=AUTH).json()["loading"] is True and seen["path"] == "/tts/warm"
	client.get("/v1/voice/local", headers=AUTH)
	assert seen["path"] == "/tts/status"  # looking never loads it


def test_speak_refuses_a_malformed_request_with_400_not_a_crash_or_a_false_outage(monkeypatch):
	import httpx
	client, seen = _client(monkeypatch, lambda r: httpx.Response(200, content=b"x"))
	for bad in ({"content": b"not json"}, {"json": ["a list"]}, {"json": {"text": "Hi", "speed": "fast"}}, {"json": {"text": "Hi", "voice": ["x"]}}):
		reply = client.post("/v1/voice/speak", headers=AUTH, **bad)
		assert reply.status_code == 400, (bad, reply.status_code)
	assert "path" not in seen  # none of them reached the speech service
