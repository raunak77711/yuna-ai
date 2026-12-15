"""Which Whisper model an ordinary or weak computer, or one with a big GPU, is given."""

import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("stt_hardware", Path(__file__).resolve().parents[2] / "stt" / "hardware.py")
hw = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = hw  # dataclasses look their module up here
spec.loader.exec_module(hw)


def test_an_ordinary_laptop_gets_small_on_the_cpu():
	choice = hw.choose(hw.Hardware(ram_gb=19.8, cores=8, gpu_gb=0))
	assert (choice.model, choice.device, choice.compute_type) == ("small", "cpu", "int8")


def test_a_weak_computer_gets_a_smaller_model_so_commands_still_answer_in_time():
	assert hw.choose(hw.Hardware(ram_gb=4, cores=2, gpu_gb=0)).model == "base"
	assert hw.choose(hw.Hardware(ram_gb=4, cores=8, gpu_gb=0)).model == "base"
	assert hw.choose(hw.Hardware(ram_gb=2, cores=2, gpu_gb=0)).model == "tiny"


def test_only_a_gpu_with_enough_memory_gets_the_large_nepali_model():
	big = hw.choose(hw.Hardware(ram_gb=16, cores=8, gpu_gb=8))
	assert (big.model, big.device, big.compute_type) == (hw.NEPALI_LARGE, "cuda", "float16")
	assert hw.choose(hw.Hardware(ram_gb=16, cores=8, gpu_gb=2)).model == "small"  # a 2 GB MX450 is not enough


def test_an_unknown_amount_of_memory_does_not_downgrade_the_model():
	assert hw.choose(hw.Hardware(ram_gb=0, cores=8, gpu_gb=0)).model == "small"


def test_a_model_named_in_settings_is_used_as_it_is():
	choice = hw.fixed("DontHash/neptrans-v4-ct2")
	assert (choice.model, choice.device) == ("DontHash/neptrans-v4-ct2", "cpu") and "WHISPER_MODEL" in choice.reason


def test_this_computer_can_be_probed_without_error():
	probed = hw.probe()
	assert probed.cores >= 1 and probed.ram_gb >= 0 and probed.gpu_gb >= 0
