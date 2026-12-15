"""Which Whisper model this computer can run well, for WHISPER_MODEL=auto.

The thresholds come from what was measured on a laptop without a GPU (docs/voice-models.md, 2026-12-16): `small` reads
a few seconds of speech in about 2.6 s and needs 0.5 GB; the large models (turbo, NepTrans v4) took 8-25 s per clip on
the CPU and 1.1-1.9 GB, which is too slow to answer a command. They are only chosen when a GPU with enough memory is
there. The GPU branch has NOT been run on a GPU yet: if the model can't load, the service falls back to the CPU model.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
from dataclasses import dataclass

NEPALI_LARGE = "DontHash/neptrans-v4-ct2"  # Whisper large-v3 fine-tuned for Nepali; Apache-2.0; 1.55 GB
FALLBACK = "small"


@dataclass(frozen=True)
class Hardware:
	ram_gb: float
	cores: int
	gpu_gb: float  # 0 when there is no usable CUDA GPU


@dataclass(frozen=True)
class Choice:
	model: str
	device: str
	compute_type: str
	reason: str


def ram_gb() -> float:
	try:
		if os.name == "nt":
			class Status(ctypes.Structure):
				_fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong)] + [(f"f{i}", ctypes.c_ulonglong) for i in range(5)] + [("ext", ctypes.c_ulonglong)]

			status = Status()
			status.length = ctypes.sizeof(Status)
			ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
			return status.total / 2**30
		with open("/proc/meminfo", encoding="ascii") as meminfo:
			return int(next(line for line in meminfo if line.startswith("MemTotal")).split()[1]) / 2**20
	except (OSError, StopIteration, ValueError, AttributeError):
		return 0.0


def gpu_gb() -> float:
	"""CUDA GPU memory in GB, or 0 when CTranslate2 can't use a GPU here."""
	try:
		import ctranslate2

		if ctranslate2.get_cuda_device_count() < 1:
			return 0.0
		out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4, check=True).stdout  # noqa: S603, S607
		return max(float(line) for line in out.split()) / 1024
	except Exception:  # noqa: BLE001 - no GPU, no driver, no tool: CPU
		return 0.0


def probe() -> Hardware:
	return Hardware(ram_gb(), os.cpu_count() or 1, gpu_gb())


def choose(hw: Hardware) -> Choice:
	if hw.gpu_gb >= 6:
		return Choice(NEPALI_LARGE, "cuda", "float16", f"{hw.gpu_gb:.0f} GB GPU: the Nepali large model (not yet run on a GPU)")
	if hw.ram_gb and hw.ram_gb < 3:
		return Choice("tiny", "cpu", "int8", f"{hw.ram_gb:.1f} GB of memory: the smallest model")
	if hw.cores < 4 or (hw.ram_gb and hw.ram_gb < 6):
		return Choice("base", "cpu", "int8", f"{hw.cores} cores, {hw.ram_gb:.1f} GB: a model that answers in time")
	return Choice(FALLBACK, "cpu", "int8", f"{hw.cores} cores, {hw.ram_gb:.1f} GB, no GPU: small (about 2.6 s for a command, 0.5 GB)")


def fixed(model: str, compute_type: str = "int8") -> Choice:
	return Choice(model, "cpu", compute_type, "set by WHISPER_MODEL")
