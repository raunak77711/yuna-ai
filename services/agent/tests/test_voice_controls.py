"""Phase 2: speech mute/unmute, visibility commands and generic confirmations. Speech output, the microphone, one
utterance and the task are separate things: muting Yuna's voice never cancels a task, and Stop never mutes her."""

import asyncio

import pytest

from fakes import FakeBrowser
from yuna_agent.config import Settings
from yuna_agent.confirm import Confirmations
from yuna_agent.contracts import ClientCommand, EventType
from yuna_agent.controller import Controller
from yuna_agent.events import EventBus
from yuna_agent.intents import classify
from yuna_agent.permissions import PermissionGate
from yuna_agent.store import Store


@pytest.mark.parametrize(
	("said", "kind"),
	[
		("Mute yourself.", "speech_mute"),
		("Yuna, be quiet", "speech_mute"),
		("stop talking", "speech_mute"),
		("shut up", "speech_mute"),
		("quiet please", "speech_mute"),
		("Unmute.", "speech_unmute"),
		("unmute yourself", "speech_unmute"),
		("speak again", "speech_unmute"),
		("you can talk now", "speech_unmute"),
		("Hide.", "ui_hide"),
		("invisible", "ui_hide"),
		("hide yourself", "ui_hide"),
		("Go into the shadows.", "ui_shadow"),
		("Arise!", "ui_arise"),
		("show yourself", "ui_arise"),
		("Stop.", "stop"),
		("cancel", "stop"),
		("never mind", "stop"),
	],
)
def test_voice_control_words(said, kind):
	assert classify(said, question_pending=False, approval_pending=False).kind == kind


def test_voice_controls_win_over_a_pending_question():
	# "Be quiet" while Yuna waits for a form answer must not be typed into the form.
	assert classify("be quiet", question_pending=True, approval_pending=False).kind == "speech_mute"
	assert classify("arise", question_pending=True, approval_pending=True).kind == "ui_arise"


def test_muting_the_system_sound_is_not_muting_yuna():
	assert classify("mute the volume", question_pending=False, approval_pending=False).kind == "open"


def make(tmp_path):
	bus = EventBus()
	settings = Settings(local_token="t", allowed_domains=["localhost"], data_dir=str(tmp_path))
	controller = Controller(bus, FakeBrowser([[]]), PermissionGate(["localhost"]), Store(str(tmp_path), ""), settings, None)
	controller.confirmations = Confirmations(bus, ttl_s=2)
	_, queue = bus.subscribe()
	return controller, queue


def drain(queue):
	events = []
	while not queue.empty():
		events.append(queue.get_nowait())
	return events


async def test_mute_and_unmute_tell_the_shell(tmp_path):
	controller, queue = make(tmp_path)
	await controller.utterance("mute yourself", "voice")
	ui = [e.payload for e in drain(queue) if e.event_type == EventType.ui]
	assert {"action": "speech_mute"} in ui
	await controller.utterance("unmute", "voice")
	ui = [e.payload for e in drain(queue) if e.event_type == EventType.ui]
	assert {"action": "speech_unmute"} in ui


async def test_visibility_words_tell_the_shell(tmp_path):
	controller, queue = make(tmp_path)
	for said, expected in (("invisible", {"action": "hide", "to": "hidden"}), ("go into the shadows", {"action": "hide", "to": "tiny"}), ("arise", {"action": "show"})):
		await controller.utterance(said, "voice")
		assert expected in [e.payload for e in drain(queue) if e.event_type == EventType.ui]


async def test_stop_cuts_speech_without_muting(tmp_path):
	controller, queue = make(tmp_path)
	await controller.utterance("stop", "voice")
	ui = [e.payload for e in drain(queue) if e.event_type == EventType.ui]
	assert {"action": "stop_speech"} in ui
	assert {"action": "speech_mute"} not in ui


async def test_confirmation_card_then_spoken_yes(tmp_path):
	controller, queue = make(tmp_path)
	asking = asyncio.create_task(controller.confirmations.ask("recycle", "Move this file to the Recycle Bin?", [("File", "report.docx"), ("Folder", "C:\\Users\\me\\Documents")]))
	await asyncio.sleep(0.01)
	event = next(e for e in drain(queue) if e.event_type == EventType.confirm)
	assert event.payload["state"] == "pending"
	assert event.payload["details"] == [["File", "report.docx"], ["Folder", "C:\\Users\\me\\Documents"]]
	await controller.utterance("yes", "voice")
	assert await asking is True


async def test_confirmation_anything_else_or_stop_is_no(tmp_path):
	controller, _ = make(tmp_path)
	asking = asyncio.create_task(controller.confirmations.ask("cart", "Add this to your Daraz cart?", []))
	await asyncio.sleep(0.01)
	await controller.utterance("what's the weather", "voice")
	assert await asking is False
	asking = asyncio.create_task(controller.confirmations.ask("cart", "Add this to your Daraz cart?", []))
	await asyncio.sleep(0.01)
	await controller.stop()
	assert await asking is False


async def test_confirmation_button_and_timeout():
	bus = EventBus()
	confirmations = Confirmations(bus, ttl_s=0.2)
	_, queue = bus.subscribe()
	asking = asyncio.create_task(confirmations.ask("clipboard", "Read your clipboard?", []))
	await asyncio.sleep(0.01)
	event = next(e for e in drain(queue) if e.event_type == EventType.confirm)
	assert confirmations.resolve(event.payload["confirm_id"], True) is True
	assert await asking is True
	assert await confirmations.ask("clipboard", "Read your clipboard?", []) is False  # silence is never a yes


def test_confirm_command_is_accepted():
	command = ClientCommand.model_validate({"type": "confirm", "confirm_id": "confirm_0123456789ab", "approve": False})
	assert command.confirm_id == "confirm_0123456789ab"
