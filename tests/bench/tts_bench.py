"""Measure Yuna's offline voice on this machine: speed (real-time factor), memory, and how well Whisper reads it back.

    python tests/bench/tts_bench.py <models-dir> <out-dir> [voice ...]         (run with the speech service's Python)

<models-dir> holds kokoro/kokoro-v1.0.int8.onnx and kokoro/voices-v1.0.bin (the speech service downloads them there on
first use). Writes the WAVs to <out-dir> for asr_bench.py and for listening. Word error here only says the speech is
intelligible; whether it sounds warm and natural is a judgement for ears.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "stt"))
import tts  # noqa: E402

ENGLISH = [
	"Okay, I've opened your project in VS Code. Anything else you'd like me to do?",
	"Playing Blinding Lights by The Weeknd.",
	"I couldn't find that file on your desktop, but there is a similar one in Documents. Want me to open it?",
]
NEPALI = ["नमस्ते, म युना हुँ। म तपाईंलाई कसरी मद्दत गर्न सक्छु?", "स्पोटिफाइमा गीत बजाउँदै छु।"]


def main() -> None:
	models, out = Path(sys.argv[1]), Path(sys.argv[2])
	voices = sys.argv[3:] or list(tts.VOICES)
	out.mkdir(parents=True, exist_ok=True)
	process = psutil.Process()
	before = process.memory_info().rss
	voice = tts.LocalVoice(str(models))
	started = time.perf_counter()
	voice.get()
	print(f"load {time.perf_counter() - started:.1f}s, +{(process.memory_info().rss - before) / 1e6:.0f} MB")
	for name in [*voices, tts.NEPALI_VOICE]:
		texts = NEPALI if name == tts.NEPALI_VOICE else ENGLISH
		lang = tts.NEPALI_LANG if name == tts.NEPALI_VOICE else tts.VOICES[name][2]
		made = spoken = 0.0
		for index, text in enumerate(texts):
			started = time.perf_counter()
			samples, rate = voice.engine.create(tts.clean(text), voice=name, speed=1.0, lang=lang)
			made += time.perf_counter() - started
			spoken += len(samples) / rate
			sf.write(out / f"{name}_{lang}_{index}.wav", np.asarray(samples), rate)
		print(f"{name:10s} {lang:6s} real-time factor {made / spoken:.2f}  ({made:.1f}s to make {spoken:.1f}s of speech)")


if __name__ == "__main__":
	main()
