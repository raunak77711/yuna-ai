"""Compare Whisper models on this machine: load time, seconds per clip, memory and word error, with clips Yuna's own voice made.

    python tests/bench/asr_bench.py <clips-dir> small DontHash/neptrans-v4-ct2 ...        (run with the speech service's Python)

<clips-dir> holds WAVs written by tts_bench.py (names like af_heart_en-us_0.wav, hf_alpha_ne_0.wav). The reference
sentences below are the ones tts_bench.py speaks. Synthetic speech is a weak stand-in for people: it says whether a model
can read clear speech, not how it copes with accents, noise or a real Nepali speaker. Models download on first use (up to 1.6 GB).
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf
from faster_whisper import WhisperModel
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).parent))
from tts_bench import ENGLISH, NEPALI  # noqa: E402


def words(text: str) -> list[str]:
	return re.findall(r"[\w\u0900-\u097f']+", text.lower())


def wer(reference: str, heard: str) -> float:
	a, b = words(reference), words(heard)
	d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
	for i in range(len(a) + 1):
		d[i][0] = i
	for j in range(len(b) + 1):
		d[0][j] = j
	for i in range(1, len(a) + 1):
		for j in range(1, len(b) + 1):
			d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
	return d[-1][-1] / max(1, len(a))


def clip(path: Path) -> np.ndarray:
	audio, rate = sf.read(path)
	return resample_poly(audio, 16000, rate).astype(np.float32)


def main() -> None:
	folder, models = Path(sys.argv[1]), sys.argv[2:]
	process = psutil.Process()
	for name in models:
		started = time.perf_counter()
		model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=4)
		load = time.perf_counter() - started
		model.transcribe(np.zeros(16000, dtype=np.float32), language="en")
		for label, language, voice, texts in (("English", "en", "af_heart_en-us", ENGLISH), ("Nepali", "ne", "hf_alpha_ne", NEPALI)):
			if name.endswith(".en") and language != "en":
				continue
			seconds, errors = [], []
			for index, reference in enumerate(texts):
				audio = clip(folder / f"{voice}_{index}.wav")
				started = time.perf_counter()
				segments, _ = model.transcribe(audio, language=language, beam_size=5, vad_filter=False, chunk_length=10)
				heard = " ".join(s.text for s in segments)
				seconds.append(time.perf_counter() - started)
				errors.append(wer(reference, heard))
			print(f"{name:45s} {label:8s} load {load:5.1f}s  {np.mean(seconds):5.1f} s per clip  WER {np.mean(errors):.2f}  rss {process.memory_info().rss / 1e6:.0f} MB", flush=True)
		del model


if __name__ == "__main__":
	main()
