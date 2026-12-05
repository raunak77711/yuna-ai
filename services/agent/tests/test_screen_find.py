"""Finding a named thing on screen: OCR text first (local, exact), the vision model only when OCR can't place it."""

from fakes import FakeBrowser
from yuna_agent.config import Settings
from yuna_agent.contracts import EventType
from yuna_agent.controller import Controller
from yuna_agent.events import EventBus
from yuna_agent.permissions import PermissionGate
from yuna_agent.screen_find import ocr_match
from yuna_agent.store import Store

LINES = [
	{"text": "File Edit View Help", "x": 10, "y": 5, "w": 200, "h": 18},
	{"text": "Save changes", "x": 400, "y": 600, "w": 110, "h": 24},
	{"text": "Saved searches", "x": 40, "y": 300, "w": 120, "h": 20},
	{"text": "Cancel", "x": 520, "y": 600, "w": 60, "h": 24},
]


def test_ocr_match_ignores_filler_words():
	found = ocr_match("the save changes button", LINES)
	assert found and found["text"] == "Save changes"


def test_ocr_match_prefers_the_closest_line():
	assert ocr_match("cancel", LINES)["text"] == "Cancel"


def test_ocr_match_none_when_nothing_is_close():
	assert ocr_match("upload photo", LINES) is None
	assert ocr_match("", LINES) is None


class FakeDesktop:
	available = True

	def __init__(self, lines):
		self.lines = lines
		self.calls = []

	async def call(self, cmd, timeout=12.0, **args):
		self.calls.append((cmd, args))
		return {"lines": self.lines, "display": {"x": 0, "y": 0}}


class FakeAssistant:
	def __init__(self, desktop):
		self.desktop = desktop
		self.context = type("C", (), {"foreground": {"hwnd": 4242}})()

	def cancel_all(self):
		pass


class VisionBrain:
	available = True
	unavailable_reason = ""

	def __init__(self):
		self.located = []

	def ready(self, role):
		return True, ""

	async def locate(self, image, query):
		self.located.append(query)
		return None


def controller_with(tmp_path, lines):
	bus = EventBus()
	settings = Settings(local_token="t", allowed_domains=["localhost"], data_dir=str(tmp_path))
	brain = VisionBrain()
	controller = Controller(bus, FakeBrowser([[]]), PermissionGate(["localhost"]), Store(str(tmp_path), ""), settings, brain)
	desktop = FakeDesktop(lines)
	controller.assistant = FakeAssistant(desktop)
	_, queue = bus.subscribe()
	return controller, desktop, brain, queue


def events(queue):
	out = []
	while not queue.empty():
		out.append(queue.get_nowait())
	return out


async def test_locate_prefers_ocr_match_before_vision(tmp_path):
	controller, desktop, brain, queue = controller_with(tmp_path, LINES)
	await controller.where_is("the Save changes button")
	emitted = events(queue)
	highlight = next(e for e in emitted if e.event_type == EventType.highlight)
	assert highlight.payload["screen_rect"] == {"x": 400, "y": 600, "w": 110, "h": 24}
	assert desktop.calls == [("ocr.read", {"hwnd": 4242})]
	assert not any(e.event_type == EventType.notice and e.payload.get("kind") == "need_screen" for e in emitted)
	assert brain.located == []


async def test_vision_is_asked_only_when_ocr_cannot_place_it(tmp_path):
	controller, desktop, brain, queue = controller_with(tmp_path, LINES)
	await controller.where_is("the profile picture")
	emitted = events(queue)
	assert any(e.event_type == EventType.notice and e.payload.get("kind") == "need_screen" for e in emitted)
	assert not any(e.event_type == EventType.highlight for e in emitted)
